"""Decode a .StormReplay into a JSON-safe match dict."""

import datetime

from .fingerprint import _init_random_value, _player_toon_ids, fingerprint_from_values
from ._archive import ReplaySource

# HotS simulates 16 game loops per second. Duration is that length, 1 decimal.
GAME_LOOPS_PER_SECOND = 16

# Windows FILETIME epoch used by replay.details m_timeUTC.
_FILETIME_EPOCH = datetime.datetime(1601, 1, 1)

# m_ammId values from the reference extractor. Unknown ids are custom games.
GAME_MODES = {
    50001: "Quick Match",
    50021: "Versus AI",
    50031: "Brawl",
    50041: "Practice",
    50051: "Unranked Draft",
    50061: "Hero League",
    50071: "Team League",
    50091: "Storm League",
}

# Attribute 4010 on global scope 16: 'stan' standard, 'drft' draft.
_SCOPE_GLOBAL = 16
_ATTR_DRAFT = 4010
_CONFIRMED_DRAFT_ATTR = {
    "Quick Match": "stan",
    "Storm League": "drft",
}

_SCORE_EVENT = "NNet.Replay.Tracker.SScoreResultEvent"

STAT_KEYS = (
    "Takedowns",
    "Deaths",
    "SoloKill",
    "Assists",
    "Level",
    "HeroDamage",
    "SiegeDamage",
    "StructureDamage",
    "MinionDamage",
    "Healing",
    "SelfHealing",
    "DamageTaken",
    "DamageSoaked",
    "ExperienceContribution",
    "TimeSpentDead",
    "MercCampCaptures",
    "TownKills",
)


def text(value):
    """Decode protocol blobs to str. None stays None."""
    if value is None:
        return None
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, str):
        return value
    return str(value)


def filetime_to_utc(ticks):
    """Format a HotS FILETIME (100 ns ticks since 1601-01-01) as UTC ISO-8601."""
    moment = _FILETIME_EPOCH + datetime.timedelta(microseconds=int(ticks) // 10)
    return moment.isoformat() + "Z"


def mode_is_confirmed(game_mode, draft_attr):
    """True when Quick Match pairs with 'stan' or Storm League with 'drft'."""
    expected = _CONFIRMED_DRAFT_ATTR.get(game_mode)
    return expected is not None and draft_attr == expected


def _version_string(header, build):
    version = header["m_version"]
    return "%d.%d.%d.%d" % (
        version["m_major"],
        version["m_minor"],
        version["m_revision"],
        build,
    )


def _duration_s(header):
    return round(header["m_elapsedGameLoops"] / GAME_LOOPS_PER_SECOND, 1)


def _draft_attr(attributes):
    scopes = attributes.get("scopes") or {}
    scope = scopes.get(_SCOPE_GLOBAL) or {}
    entries = scope.get(_ATTR_DRAFT)
    if not entries:
        return None
    return text(entries[0].get("value"))


def _score_rows(events, count):
    """Last SScoreResultEvent wins. One value per player, first sample."""
    rows = [{} for _ in range(count)]
    for event in events:
        if event.get("_event") != _SCORE_EVENT:
            continue
        columns = {}
        for item in event["m_instanceList"]:
            series = []
            for samples in item["m_values"]:
                if samples:
                    series.append(samples[0]["m_value"])
                else:
                    series.append(None)
            columns[text(item["m_name"])] = series
        for index in range(count):
            rows[index] = {
                key: columns[key][index]
                for key in STAT_KEYS
                if key in columns and index < len(columns[key])
            }
    return rows


def _players(details, stats_rows):
    players = []
    for index, raw in enumerate(details["m_playerList"]):
        code = raw["m_result"]
        toon = raw["m_toon"]
        player = {
            "slot": index,
            "name": text(raw["m_name"]),
            "hero": text(raw["m_hero"]),
            "team": raw["m_teamId"],
            "result": "win" if code == 1 else "loss",
            "result_code": code,
            "toon": {
                "region": toon["m_region"],
                "program": text(toon["m_programId"]),
                "realm": toon["m_realm"],
                "id": toon["m_id"],
            },
            "handle": "%d-Hero-%d-%d" % (toon["m_region"], toon["m_realm"], toon["m_id"]),
        }
        if stats_rows is not None:
            player["stats"] = stats_rows[index]
        players.append(player)
    return players


def _winner_team(players):
    for player in players:
        if player["result_code"] == 1:
            return player["team"]
    return None


def parse_replay(path, include_stats=True):
    """Parse one replay into a JSON-safe dict.

    Tracker events are decoded only when ``include_stats`` is true. Game
    events are never decoded. ``result`` is ``"win"`` or ``"loss"`` and
    ``result_code`` is the protocol integer (1 win, 2 loss).
    """
    with ReplaySource(path) as replay:
        details = replay.details()
        initdata = replay.initdata()
        attributes = replay.attributes()
        raw_players = details["m_playerList"]
        if include_stats:
            stats_rows = _score_rows(replay.tracker_events(), len(raw_players))
        else:
            stats_rows = None
        players = _players(details, stats_rows)
        random_value = _init_random_value(initdata)
        description = initdata["m_syncLobbyState"]["m_gameDescription"]
        amm_id = description["m_gameOptions"].get("m_ammId")
        game_mode = GAME_MODES.get(amm_id, "Custom/unknown")
        draft_attr = _draft_attr(attributes)
        return {
            "file": replay.path.name,
            "fingerprint": fingerprint_from_values(_player_toon_ids(details), random_value),
            "map": text(details["m_title"]),
            "date_utc": filetime_to_utc(details["m_timeUTC"]),
            "build": replay.build,
            "version": _version_string(replay.header, replay.build),
            "protocol_used": replay.protocol_used,
            "protocol_fallback": replay.protocol_fallback,
            "game_mode": game_mode,
            "amm_id": amm_id,
            "draft_attr_4010": draft_attr,
            "mode_confirmed": mode_is_confirmed(game_mode, draft_attr),
            "duration_s": _duration_s(replay.header),
            "winner_team": _winner_team(players),
            "players": players,
        }
