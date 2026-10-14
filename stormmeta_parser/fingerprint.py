"""Match fingerprints from lobby identity, without game or tracker events."""

import hashlib

from ._archive import ReplaySource


# .NET Guid layout: little-endian Data1/Data2/Data3, then Data4 in stored order.
_GUID_BYTE_INDEXES = (
    (3, 2, 1, 0),
    (5, 4),
    (7, 6),
    (8, 9),
    (10, 11, 12, 13, 14, 15),
)


def fingerprint_from_values(toon_ids, random_value):
    """Heroes Profile fingerprint as a lowercase .NET GUID.

    Toon ids are sorted as integers, ascending. Their decimal strings are
    concatenated with no separator, then ``str(random_value)`` is appended
    with no separator. Those UTF-8 bytes are MD5-hashed. The digest is
    written ``8-4-4-4-12`` from bytes ``[3,2,1,0]-[5,4]-[7,6]-[8,9]-[10..15]``.
    """
    ordered = sorted(int(toon_id) for toon_id in toon_ids)
    payload = "".join(str(toon_id) for toon_id in ordered) + str(random_value)
    return _md5_dotnet_guid(payload.encode("utf-8"))


def _md5_dotnet_guid(data):
    digest = hashlib.md5(data).digest()
    ordered = bytes(digest[index] for group in _GUID_BYTE_INDEXES for index in group)
    hexed = ordered.hex()
    return "%s-%s-%s-%s-%s" % (
        hexed[0:8],
        hexed[8:12],
        hexed[12:16],
        hexed[16:20],
        hexed[20:32],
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
