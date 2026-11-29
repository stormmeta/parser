"""Match fingerprints from lobby identity, without game or tracker events."""

import hashlib

from ._archive import ReplaySource


def fingerprint_from_values(toon_ids, random_value):
    """Heroes Profile fingerprint as a lowercase .NET GUID.

    Toon ids are sorted as integers. Their decimal strings are concatenated
    with no separator, then ``str(random_value)`` is appended with no separator.
    The MD5 of those UTF-8 bytes is rendered as
    ``bytes[3,2,1,0]-[5,4]-[7,6]-[8,9]-[10..15]``.
    """
    ordered = sorted(int(toon_id) for toon_id in toon_ids)
    payload = "".join(str(toon_id) for toon_id in ordered) + str(random_value)
    digest = hashlib.md5(payload.encode("utf-8")).digest()
    return _dotnet_guid(digest)


def _dotnet_guid(digest):
    def group(indexes):
        return "".join("%02x" % digest[index] for index in indexes)

    return "%s-%s-%s-%s-%s" % (
        group((3, 2, 1, 0)),
        group((5, 4)),
        group((7, 6)),
        group((8, 9)),
        group(range(10, 16)),
    )


def _player_toon_ids(details):
    return [player["m_toon"]["m_id"] for player in details["m_playerList"]]


def _init_random_value(initdata):
    description = initdata["m_syncLobbyState"]["m_gameDescription"]
    return description["m_randomValue"]


def fingerprint(path):
    """Fingerprint one replay from the header, details, and initdata.

    Game events and tracker events are not decoded.
    """
    with ReplaySource(path) as replay:
        details = replay.details()
        initdata = replay.initdata()
    return fingerprint_from_values(_player_toon_ids(details), _init_random_value(initdata))
