"""Battletag and party from ``replay.server.battlelobby``.

Heroes.ReplayParser walks this blob as a build-specific bitstream. The part
that stays stable on current retail builds is a length-prefixed ``Name#1234``
string. Immediately before that length byte:

- ``0x20`` means the player queued alone
- ``0x10`` followed by 8 bytes means the player queued in a party; everyone
  who shares those 8 bytes was in the same party

``m_tandemLeaderUserId`` on initdata is empty on these replays, so the
battlelobby flag is the source Heroes Profile and Heroes.ReplayParser use.
"""

import re

_DIGITS = re.compile(rb"#(\d{3,10})")
_SOLO_FLAG = 0x20
_PARTY_FLAG = 0x10
_PARTY_KEY_LEN = 8


def battletag_matches(blob, name):
    """Every length-prefixed ``name#digits`` record, in blob order.

    Each item is ``(battletag, party_key)``. An empty list means the name
    is absent. More than one item means the display name is ambiguous.
    """

    if not blob or not name:
        return []
    needle = (name + "#").encode("utf-8")
    name_len = len(name.encode("utf-8"))
    found = []
    start = 0
    while True:
        index = blob.find(needle, start)
        if index < 0:
            return found
        matched = _DIGITS.match(blob, index + name_len)
        if matched is None:
            start = index + 1
            continue
        tag = "%s#%s" % (name, matched.group(1).decode("ascii"))
        encoded_len = len(tag.encode("utf-8"))
        if index == 0 or blob[index - 1] != encoded_len:
            start = index + 1
            continue
        found.append((tag, _party_key(blob, index - 1)))
        start = index + 1


def battletag_and_party(blob, name):
    """Return ``(battletag, party_key)`` for one unambiguous lobby record.

    ``party_key`` is an opaque 8-byte token shared by party members, or
    ``None`` when the player is solo or the lobby layout is not recognized.
    Both values are ``None`` when ``name`` is absent or when two or more
    length-prefixed records use it. The first record is not a guess.
    """

    matches = battletag_matches(blob, name)
    if len(matches) != 1:
        return None, None
    return matches[0]


def assign_party_ids(party_keys):
    """Number each multi-player party 1..n in first-seen order. Solos are None."""

    counts = {}
    for key in party_keys:
        if key:
            counts[key] = counts.get(key, 0) + 1
    numbers = {}
    next_id = 1
    assigned = []
    for key in party_keys:
        if not key or counts.get(key, 0) < 2:
            assigned.append(None)
            continue
        if key not in numbers:
            numbers[key] = next_id
            next_id += 1
        assigned.append(numbers[key])
    return assigned


def _party_key(blob, length_pos):
    if length_pos >= 1 and blob[length_pos - 1] == _SOLO_FLAG:
        return None
    flag_pos = length_pos - 1 - _PARTY_KEY_LEN
    if flag_pos < 0 or blob[flag_pos] != _PARTY_FLAG:
        return None
    key = bytes(blob[flag_pos + 1 : length_pos])
    if key == b"\x00" * _PARTY_KEY_LEN:
        return None
    return key
