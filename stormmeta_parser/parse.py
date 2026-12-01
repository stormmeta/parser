"""Decode a .StormReplay into a JSON-safe match dict."""

import datetime
import re
import time

from .fingerprint import _init_random_value, _player_toon_ids, fingerprint_from_values
from ._archive import ReplaySource
from .battlelobby import assign_party_ids, battletag_matches
from .errors import UnsupportedBuildError

# HotS simulates 16 game loops per second. Duration is that length, 1 decimal.
GAME_LOOPS_PER_SECOND = 16

# Windows FILETIME epoch used by replay.details m_timeUTC.
_FILETIME_EPOCH = datetime.datetime(1601, 1, 1)

# m_ammId values from the reference extractor. 50101 is ARAM. Unknown ids
# stay custom games. The server applies the same list before stats.
GAME_MODES = {
    50001: "Quick Match",
    50021: "Versus AI",
    50031: "Brawl",
    50041: "Practice",
    50051: "Unranked Draft",
    50061: "Hero League",
    50071: "Team League",
    50091: "Storm League",
    50101: "ARAM",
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

# Score columns a stats site wants beyond the original board. Missing on a
# replay means the key is omitted, same as STAT_KEYS.
EXTRA_STAT_KEYS = (
    "HighestKillStreak",
    "PhysicalDamage",
    "SpellDamage",
    "CreepDamage",
    "EndOfMatchAwardMVPBoolean",
)

_EXTRACTED_STAT_KEYS = STAT_KEYS + EXTRA_STAT_KEYS

# Attribute 4008 on a player's scope is the account hero level (mastery),
# right-aligned in four characters. Scope id is the 1-based tracker player id.
_ATTR_HERO_LEVEL = 4008
_HERO_LEVEL_TEXT = re.compile(r"-?[0-9]+")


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
                for key in _EXTRACTED_STAT_KEYS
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
            # 1 is a win and 2 is a loss. 0 means the replay never recorded a
            # result (seen on an ARAM that has no end-of-game digest).
            "result": {1: "win", 2: "loss"}.get(code, "unknown"),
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


def parse_replay(path, include_stats=True, game_events="full"):
    """Parse one replay into a JSON-safe dict.

    Tracker events are decoded only when ``include_stats`` is true.
    ``game_events`` is ``"full"`` (every command), ``"needed"`` (only the
    types the spatial blob keeps), or ``"off"`` (scoreboard, talents, and
    draft, with no spatial blob). Message events and the game-event stream
    are stored on ``spatial`` when they are decoded. ``result`` is
    ``"win"``, ``"loss"``, or ``"unknown"`` and ``result_code`` is the
    protocol integer (1 win, 2 loss, anything else unknown).

    Talent picks, the draft, and score columns come from tracker events.
    Timelines and the spatial blob come from tracker plus game events.
    Battletags and party come from the battlelobby blob. A display name
    with more than one lobby record, or shared by more than one player
    when a record exists, leaves both unknown. Account hero level is
    attribute 4008. A build whose protocol file is missing fails with
    ``UnsupportedBuildError`` when the newest protocol cannot decode the body.

    ``timings`` maps stage names to milliseconds.

    ``streams`` describes the optional game-event and message-event files.
    The same object is stored on the result, on ``events``, and on
    ``spatial`` when that blob is built. Each entry's ``status`` is:

    - ``not_requested`` — ``include_stats`` is false, or ``game_events`` is ``off``
    - ``absent`` — that file is not in the replay
    - ``decoded`` — the stream was read to the end, including a genuinely empty one
    - ``partial`` — at least one event was read, then decoding raised
    - ``error`` — the archive could not read the file, or decoding raised before the first event

    ``partial`` and ``error`` also set ``error`` to the exception class name.
    The value does not include the message, chat, player identity, or replay
    bytes. ``extras.derived`` is null unless the game stream is ``decoded``.
    ``ping_count``, ``chat_count``, and ``ping_types`` are null unless both
    streams are ``decoded``. ``pathMedianError`` and ``events.path_median_error``
    are null unless the game stream is ``decoded``. A decoded empty stream is
    a real zero. Empty command, ping, and chat lists are a measured zero only
    in that case; otherwise they are a missing read or a retained prefix.
    Tracker stats and talents are still returned when an optional stream fails.
    """

    if game_events not in ("full", "needed", "off"):
        raise ValueError("game_events must be full, needed, or off")
    timings = {}
    with ReplaySource(path) as replay:
        try:
            started = time.perf_counter()
            details = replay.details()
            initdata = replay.initdata()
            attributes = replay.attributes()
            timings["header_details"] = _elapsed_ms(started)
            started = time.perf_counter()
            if not include_stats:
                events = None
            elif game_events == "off":
                from .game_decode import DIGEST_TRACKER_EVENTS

                events = list(replay.tracker_events(only=DIGEST_TRACKER_EVENTS))
            else:
                events = list(replay.tracker_events())
            timings["tracker"] = _elapsed_ms(started) if include_stats else 0
        except UnsupportedBuildError:
            raise
        except Exception as exc:
            if replay.protocol_fallback:
                raise UnsupportedBuildError(replay.build) from exc
            raise
        raw_players = details["m_playerList"]
        if events is not None:
            stats_rows = _score_rows(events, len(raw_players))
        else:
            stats_rows = None
        players = _players(details, stats_rows)
        _attach_profile(players, attributes, replay.optional_file("replay.server.battlelobby"))
        from .profile import apply_identity

        apply_identity(players, attributes, initdata)
        draft = []
        match_events = {}
        spatial = None
        timings["messages"] = 0
        timings["game_events"] = 0
        timings["spatial_extract"] = 0
        if events is not None:
            # Imported lazily so events.py can use parse.text without a cycle.
            from .detail import build_detail
            from .events import extract_tracker

            gates_loop = _gates_loop(events)
            talents, draft = extract_tracker(
                events,
                len(players),
                [player.get("hero_link") or player.get("hero") for player in players],
                gates_loop=gates_loop,
            )
            for player, picks in zip(players, talents):
                player["talents"] = picks
            _attach_draft_teams(draft, players)
            if game_events == "off":
                messages = []
                decoded = ()
                streams = _streams_not_requested()
            else:
                from .game_stream import read_stream

                started = time.perf_counter()
                message_bytes, message_read_error = replay.read_optional("replay.message.events")
                message_source, message_preset = _start_optional(
                    message_bytes,
                    replay.protocol.decode_replay_message_events,
                    message_read_error,
                )
                message_rows, message_status = read_stream(message_source, message_preset)
                messages = list(message_rows)
                timings["messages"] = _elapsed_ms(started)
                if game_events == "needed":
                    from .game_decode import iter_game_events
                    from .game_stream import SPATIAL_EVENT_NAMES

                    def _decode_game(data, protocol=replay.protocol):
                        return iter_game_events(protocol, data, SPATIAL_EVENT_NAMES)
                else:
                    _decode_game = replay.protocol.decode_replay_game_events
                game_bytes, game_read_error = replay.read_optional("replay.game.events")
                decoded, game_preset = _start_optional(
                    game_bytes,
                    _decode_game,
                    game_read_error,
                )
                streams = {"game": game_preset, "messages": message_status}
            timed = _TimedEvents(decoded)
            started = time.perf_counter()
            match_events, spatial = build_detail(
                events,
                players,
                messages,
                timed,
                gates_loop=gates_loop,
                include_spatial=game_events != "off",
                streams=streams,
            )
            spent = _elapsed_ms(started)
            timings["game_events"] = timed.milliseconds
            timings["spatial_extract"] = max(0, spent - timed.milliseconds)
        else:
            streams = _streams_not_requested()
            match_events = {"streams": streams}
            for player in players:
                player["talents"] = []
                extras = player.setdefault("extras", {})
                extras["ping_count"] = None
                extras["chat_count"] = None
                extras["ping_types"] = None
        random_value = _init_random_value(initdata)
        description = initdata["m_syncLobbyState"]["m_gameDescription"]
        amm_id = description["m_gameOptions"].get("m_ammId")
        game_mode = GAME_MODES.get(amm_id, "Custom/unknown")
        draft_attr = _draft_attr(attributes)
        from .map_signatures import apply_inferred_map, detail_observation
        from .maps import map_fields, map_token_from_events

        fields = map_fields(
            text(details["m_title"]) or "",
            map_token_from_events(events),
        )
        if fields["map_resolution"] in ("unknown", "ambiguous"):
            size, markers = detail_observation(match_events, spatial)
            fields = apply_inferred_map(fields, size, markers)
        result = {
            "file": replay.path.name,
            "fingerprint": fingerprint_from_values(_player_toon_ids(details), random_value),
            "map": fields["map"],
            "map_localized": fields["map_localized"],
            "map_id": fields["map_id"],
            "map_token": fields["map_token"],
            "map_resolution": fields["map_resolution"],
            "date_utc": filetime_to_utc(details["m_timeUTC"]),
            "build": replay.build,
            "game_build": replay.game_build,
            "version": _version_string(replay.header, replay.build),
            "protocol_used": replay.protocol_used,
            "protocol_fallback": replay.protocol_fallback,
            "game_mode": game_mode,
            "amm_id": amm_id,
            "max_users": description.get("m_maxUsers"),
            "draft_attr_4010": draft_attr,
            "mode_confirmed": mode_is_confirmed(game_mode, draft_attr),
            "duration_s": _duration_s(replay.header),
            "winner_team": _winner_team(players),
            "draft": draft,
            "streams": streams,
            "events": match_events,
            "spatial": spatial,
            "players": players,
            "timings": timings,
        }
        if "map_inferred_from" in fields:
            result["map_inferred_from"] = fields["map_inferred_from"]
        return result


def _elapsed_ms(started):
    return int((time.perf_counter() - started) * 1000)


def _streams_not_requested():
    return {
        "game": {"status": "not_requested"},
        "messages": {"status": "not_requested"},
    }


def _start_optional(data, decode, read_error=None):
    """Open one optional file that was already read.

    ``read_error`` is the exception class name when the archive read failed.
    ``None`` data with no read error means the archive has no such file. A
    decoder that raises while it is being constructed failed before any
    event. A live iterator's status is decided later, while it is consumed.
    """

    if read_error is not None:
        return [], {"status": "error", "error": read_error}
    if data is None:
        return [], {"status": "absent"}
    try:
        return decode(data), None
    except Exception as exc:
        return [], {"status": "error", "error": type(exc).__name__}


class _TimedEvents:
    """Iterator that records how long pulling the next event takes."""

    def __init__(self, events):
        self._events = iter(events)
        self._seconds = 0.0

    def __iter__(self):
        return self

    def __next__(self):
        started = time.perf_counter()
        try:
            return next(self._events)
        finally:
            self._seconds += time.perf_counter() - started

    @property
    def milliseconds(self):
        return int(self._seconds * 1000)


def _attach_profile(players, attributes, battlelobby):
    """Account hero level, battletag, and party.

    One lobby record for one player is unchanged, including the display
    name stored when the lobby has no tag. Two or more records for a name,
    or one record shared by two or more players, leaves battletag and party
    ``None`` instead of copying the first hit onto every player.
    """

    levels = _account_hero_levels(attributes, len(players))
    names = [player.get("name") or "" for player in players]
    counts = {}
    for name in names:
        if name:
            counts[name] = counts.get(name, 0) + 1
    party_keys = []
    for index, player in enumerate(players):
        name = names[index]
        matches = battletag_matches(battlelobby, name)
        player["account_hero_level"] = levels[index]
        if len(matches) == 1 and counts.get(name, 0) == 1:
            tag, party_key = matches[0]
            player["battletag"] = tag or player.get("name")
        elif matches:
            player["battletag"] = None
            party_key = None
        else:
            player["battletag"] = player.get("name")
            party_key = None
        party_keys.append(party_key)
    for player, party in zip(players, assign_party_ids(party_keys)):
        player["party"] = party


def _account_hero_levels(attributes, count):
    """Attribute 4008 per player as an int, or None when missing or malformed.

    Only an optionally signed run of ASCII digits is a level. ``str.isdigit``
    also accepts strings ``int`` rejects (``"--5"``, ``"²"``), which used to
    fail the whole parse; those now give None for that player.
    """
    scopes = attributes.get("scopes") or {}
    levels = []
    for index in range(count):
        scope = scopes.get(index + 1) or {}
        entries = scope.get(_ATTR_HERO_LEVEL) or []
        level = None
        if entries:
            raw = text(entries[0].get("value"))
            if raw is not None and _HERO_LEVEL_TEXT.fullmatch(raw.strip()):
                level = int(raw.strip())
        levels.append(level)
    return levels


def _gates_loop(events):
    """Tracker loop where the gates open. That loop is in-game 0:00."""

    for event in events or ():
        if text(event.get("m_eventName")) != "GatesOpen":
            continue
        loop = event.get("_gameloop")
        if isinstance(loop, int) and not isinstance(loop, bool):
            return loop
    return 0


def _attach_draft_teams(draft, players):
    for action in draft:
        slot = action.get("slot")
        if action.get("team") is None and isinstance(slot, int) and 0 <= slot < len(players):
            action["team"] = players[slot]["team"]
