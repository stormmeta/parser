"""Match fingerprints from lobby identity, without game or tracker events."""

import hashlib

from ._archive import ReplaySource


def fingerprint_from_values(toon_ids, random_value):
    """MD5 hex of sorted toon ids joined with the lobby random value.

    The payload is ``",".join(sorted(str(i) for i in toon_ids)) + "|" + str(random_value)``.
    Ids are sorted as strings, matching the reference extractor.
    """
    joined = ",".join(sorted(str(toon_id) for toon_id in toon_ids))
    payload = "%s|%s" % (joined, random_value)
    return hashlib.md5(payload.encode()).hexdigest()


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
