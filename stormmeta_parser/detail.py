"""Match digest: timelines, takedowns, objectives, awards, and derived context.

Positions used for "who was nearby" come from the spatial blob. Tracker unit
positions are about 15 seconds apart, so a player counts as nearby when their
closest sample in that window is within ``NEARBY_RADIUS`` world units. Missing
samples stay null instead of a guess.
"""

import math

from .codec import (
    player_slot,
    seconds,
    stat_parts,
    team_from_fixed,
    team_from_one_based,
)
from .parse import EXTRA_STAT_KEYS, STAT_KEYS, text
from .spatial import build_spatial
from .talents import tier_level

_STAT = "NNet.Replay.Tracker.SStatGameEvent"
_SCORE = "NNet.Replay.Tracker.SScoreResultEvent"

# Stat events that are stored on their own lists, or are not map objectives.
_HANDLED_STATS = {
    "LevelUp",
    "RegenGlobePickedUp",
    "TalentChosen",
    "PlayerDeath",
    "PeriodicXPBreakdown",
    "PlayerInit",
    "PlayerSpawned",
    "EndOfGameXPBreakdown",
    "EndOfGameTimeSpentDead",
    "EndOfGameTalentChoices",
    "EndOfGameUpVotesCollected",
    "GameStart",
    "GatesOpen",
    "LootSprayUsed",
    "LootWheelUsed",
    "TownStructureInit",
    "TownStructureDeath",
    "JungleCampInit",
    "JungleCampCapture",
}

# Score columns that describe this match. Profile counters (Plays*, Wins*,
# TeamWins*, Lunar*, Starcraft*, and the rest) are left out.
_THIS_MATCH_SCORE = {
    "MetaExperience",
    "TeamTakedowns",
    "WatchTowerCaptures",
    "TimeCCdEnemyHeroes",
    "SummonDamage",
    "Role",
    "KilledTreasureGoblin",
    "GameScore",
    "TeamLevel",
    "ProtectionGivenToAllies",
    "TimeSilencingEnemyHeroes",
    "TimeRootingEnemyHeroes",
    "TimeStunningEnemyHeroes",
    "ClutchHealsPerformed",
    "EscapesPerformed",
    "VengeancesPerformed",
    "TeamfightEscapesPerformed",
    "OutnumberedDeaths",
    "TeamfightHealingDone",
    "TeamfightDamageTaken",
    "TeamfightHeroDamage",
    "OnFireTimeOnFire",
    "TimeOnPoint",
    "CageUnlocksInterrupted",
    "GardenSeedsCollectedByPlayer",
    "TimeOnPayload",
    "Multikill",
    "MinionKills",
    "RegenGlobes",
    "MinesSkullsCollected",
}

_SCORE_ALREADY_STORED = set(STAT_KEYS) | set(EXTRA_STAT_KEYS)
NEARBY_RADIUS = 12
POSITION_WINDOW_SEC = 16


def build_detail(
    tracker_events,
    players,
    message_events,
    game_events,
    gates_loop=0,
    include_spatial=True,
    streams=None,
):
    """Return ``(events, spatial)`` and fill awards, score, and talent latency.

    Times are seconds after ``gates_loop``. Score ``GameTime`` is already on
    that clock, so XP samples keep it. ``include_spatial`` false skips position
    tracks and the game-event stream. Deaths, spawns, and the scoreboard still
    come from tracker stats. ``spatial`` is ``None`` in that case.
    """

    player_count = len(players)
    teams = [player.get("team") if isinstance(player.get("team"), int) else 0 for player in players]
    if streams is None:
        streams = {}
    if include_spatial:
        spatial = build_spatial(
            tracker_events,
            message_events,
            game_events,
            player_count,
            gates_loop=gates_loop,
            streams=streams,
        )
    else:
        spatial = _digest_without_tracks()
        for name in ("game", "messages"):
            if not streams.get(name):
                streams[name] = {"status": "not_requested"}
    levels = {}
    slot_levels = {}
    xp_rows = []
    deaths = []
    structures_init = {}
    structures = []
    camp_points = {}
    camps = []
    objectives = []
    globes = []
    sprays = []
    voices = []
    upvotes = []
    time_dead = []
    for event in tracker_events:
        if event.get("_event") != _STAT:
            continue
        name = text(event.get("m_eventName"))
        when = seconds(event.get("_gameloop"), gates_loop)
        ints, strings, fixes = stat_parts(event)
        if name == "LevelUp":
            _read_level(ints, when, teams, player_count, levels, slot_levels)
        elif name == "PeriodicXPBreakdown":
            row = _read_xp(ints, fixes, when)
            if row is not None:
                xp_rows.append(row)
        elif name == "PlayerDeath":
            deaths.append(_read_death(ints, fixes, when, player_count))
        elif name == "RegenGlobePickedUp":
            globes.append({"time_sec": when, "slot": player_slot(_only(ints, "PlayerID"), player_count)})
        elif name in ("LootSprayUsed", "LootVoiceLineUsed", "LootWheelUsed"):
            _read_loot(name, ints, strings, fixes, when, player_count, sprays, voices)
        elif name == "EndOfGameUpVotesCollected":
            upvotes.append(
                {
                    "player_slot": player_slot(_only(ints, "Player"), player_count),
                    "voter_slot": player_slot(_only(ints, "Voter"), player_count),
                    "votes": _only(ints, "UpVotesReceived"),
                }
            )
        elif name == "GameStart" and not include_spatial:
            from .spatial import _map_size

            _map_size(event, spatial["mapSize"])
        elif name == "EndOfGameTimeSpentDead":
            clock = {key: value for key, value in fixes}.get("Time")
            time_dead.append(
                {"slot": player_slot(_only(ints, "PlayerID"), player_count), "seconds": clock}
            )
        elif name == "TownStructureInit":
            _read_structure_init(ints, fixes, structures_init)
        elif name == "TownStructureDeath":
            structures.append(
                _read_structure_death(ints, strings, fixes, when, structures_init, player_count)
            )
        elif name == "JungleCampInit":
            _read_camp_init(ints, fixes, camp_points)
        elif name == "JungleCampCapture":
            camps.append(_read_camp(ints, strings, fixes, when, camp_points))
        elif name not in _HANDLED_STATS:
            objectives.append(_read_objective(name, ints, strings, fixes, when))
    _apply_score(tracker_events, players)
    _apply_latency(players, slot_levels)
    _apply_message_counts(players, spatial["messages"], _messages_measured(streams))
    _apply_derived(players, spatial, gates_loop, _game_measured(streams))
    hero_tracks = _hero_tracks(spatial["heroPositions"])
    objective_times = _objective_clock(objectives, camps, structures)
    takedowns = [_with_context(death, teams, hero_tracks, objective_times) for death in deaths]
    takedowns.sort(key=lambda item: (item["time_sec"] is None, item["time_sec"] or 0))
    first_blood = next((item for item in takedowns if item["killer_slot"] is not None), None)
    if first_blood is not None:
        first_blood["first_blood"] = True
    _mark_presence(objectives, hero_tracks, teams)
    _mark_presence(camps, hero_tracks, teams)
    bosses = [camp for camp in camps if camp.get("boss")]
    if include_spatial and not _game_measured(streams):
        # A prefix of move orders is not a finished path, so the summary
        # number would look like a complete match.
        spatial["pathMedianError"] = None
    team_levels = _team_level_list(levels, xp_rows)
    swings = _xp_swings(xp_rows, _winner(players))
    events = {
        "team_levels": team_levels,
        "xp_samples": xp_rows,
        "first_to_10": _first_to(team_levels, 10),
        "first_to_20": _first_to(team_levels, 20),
        "xp_swings": swings,
        "takedowns": takedowns,
        "first_blood": None
        if first_blood is None
        else {
            "time_sec": first_blood["time_sec"],
            "victim_slot": first_blood["victim_slot"],
            "killer_slot": first_blood["killer_slot"],
        },
        "objectives": objectives,
        "camps": camps,
        "bosses": bosses,
        "structures": structures,
        "pings": [_public_ping(item) for item in spatial["messages"] if item.get("kind") == "ping"],
        "chat": [_public_chat(item) for item in spatial["messages"] if item.get("kind") == "chat"],
        "globes": globes,
        "sprays": sprays,
        "voice_lines": voices,
        "upvotes": upvotes,
        "time_dead": time_dead,
        "gates_open_loop": gates_loop,
        "map_size": spatial.get("mapSize"),
        "path_median_error": spatial.get("pathMedianError"),
        "streams": streams,
    }
    return events, spatial if include_spatial else None


def _digest_without_tracks():
    """Stand-in so the tracker digest can run without position or command data."""

    return {
        "messages": [],
        "heroPositions": [],
        "mapSize": {"x": None, "y": None},
        "pathMedianError": None,
        "commands": [],
        "keys": [],
        "camera": [],
        "talentClicks": [],
        "leaves": [],
        "joins": [],
        "settings": [],
    }


def _read_level(ints, when, teams, player_count, levels, slot_levels):
    player_id = _only(ints, "PlayerID")
    level = _only(ints, "Level")
    slot = player_slot(player_id, player_count)
    if slot is None or not isinstance(level, int) or level <= 0 or when is None:
        return
    slot_levels[(slot, level)] = min(when, slot_levels.get((slot, level), when))
    team = teams[slot]
    key = (team, level)
    levels[key] = min(when, levels.get(key, when))


def _read_xp(ints, fixes, when):
    team = team_from_one_based(_only(ints, "Team"))
    if team is None:
        return None
    parts = {key: value for key, value in fixes}
    total = 0
    for key in ("MinionXP", "CreepXP", "StructureXP", "HeroXP", "TrickleXP"):
        value = parts.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            total += value
    clock = parts.get("GameTime")
    return {
        "time_sec": clock if isinstance(clock, (int, float)) else when,
        "team": team,
        "level": _only(ints, "TeamLevel"),
        "minion": parts.get("MinionXP"),
        "creep": parts.get("CreepXP"),
        "structure": parts.get("StructureXP"),
        "hero": parts.get("HeroXP"),
        "trickle": parts.get("TrickleXP"),
        "total": round(total, 2) if total != int(total) else int(total),
    }


def _read_death(ints, fixes, when, player_count):
    victim = player_slot(_only(ints, "PlayerID"), player_count)
    killers = [player_slot(value, player_count) for key, value in ints if key == "KillingPlayer"]
    killer = next((slot for slot in killers if slot is not None), None)
    assists = []
    seen_killer = False
    for slot in killers:
        if slot is None:
            continue
        if not seen_killer and slot == killer:
            seen_killer = True
            continue
        if slot != victim and slot not in assists:
            assists.append(slot)
    point = {key: value for key, value in fixes}
    return {
        "time_sec": when,
        "victim_slot": victim,
        "killer_slot": killer,
        "assist_slots": assists,
        "x": point.get("PositionX"),
        "y": point.get("PositionY"),
        "first_blood": False,
    }


def _read_structure_init(ints, fixes, structures_init):
    town_id = _only(ints, "TownID")
    if not isinstance(town_id, int):
        return
    point = {key: value for key, value in fixes}
    structures_init[town_id] = {
        "team": team_from_one_based(_only(ints, "Team")),
        "lane": _only(ints, "Lane"),
        "x": point.get("PositionX"),
        "y": point.get("PositionY"),
    }


def _read_structure_death(ints, strings, fixes, when, structures_init, player_count):
    town_id = _only(ints, "TownID")
    info = structures_init.get(town_id) or {}
    unit_type = _only_text(strings, "UnitType")
    clock = {key: value for key, value in fixes}.get("GameTime")
    return {
        "time_sec": when if when is not None else clock,
        "town_id": town_id,
        "unit_type": unit_type,
        "kind": structure_kind(unit_type),
        "team": info.get("team"),
        "lane": info.get("lane"),
        "x": info.get("x"),
        "y": info.get("y"),
        "killer_slot": player_slot(_only(ints, "KillingPlayer"), player_count),
    }


def _read_camp_init(ints, fixes, camp_points):
    camp_id = _only(ints, "CampID")
    if not isinstance(camp_id, int):
        return
    point = {key: value for key, value in fixes}
    camp_points[camp_id] = {"x": point.get("PositionX"), "y": point.get("PositionY")}


def _read_camp(ints, strings, fixes, when, camp_points):
    camp_id = _only(ints, "CampID")
    point = camp_points.get(camp_id) or {}
    fixed_map = {key: value for key, value in fixes}
    camp_type = _only_text(strings, "CampType") or ""
    boss = "boss" in camp_type.lower()
    return {
        "time_sec": when if when is not None else fixed_map.get("GameTime"),
        "camp_id": camp_id,
        "camp_type": camp_type or None,
        "team": team_from_fixed(fixed_map.get("TeamID")),
        "x": point.get("x"),
        "y": point.get("y"),
        "boss": boss,
    }


def _read_objective(name, ints, strings, fixes, when):
    team = team_from_one_based(_only(ints, "Team"))
    if team is None:
        team = team_from_fixed(_value(fixes, "TeamID"))
    point = {key: value for key, value in fixes}
    x = point.get("PositionX", point.get("XLoc"))
    y = point.get("PositionY", point.get("YLoc"))
    fields = {}
    for key, value in ints:
        if key not in ("Team",):
            fields[key] = value
    for key, value in strings:
        fields[key] = value
    boss = "boss" in (name or "").lower()
    return {
        "name": name,
        "time_sec": when if when is not None else point.get("GameTime"),
        "team": team,
        "x": x,
        "y": y,
        "boss": boss,
        "fields": fields,
    }


def _apply_score(tracker_events, players):
    rows = None
    for event in tracker_events:
        if event.get("_event") != _SCORE:
            continue
        rows = _score_columns(event)
    if not rows:
        return
    for index, player in enumerate(players):
        if index >= len(rows):
            break
        columns = rows[index]
        awards = {}
        score = {}
        board = {}
        for key, value in columns.items():
            if isinstance(value, (int, float, str)) or value is None:
                board[key] = value
            if key.startswith("EndOfMatchAward"):
                awards[_award_name(key)] = _award_value(key, value)
            elif key in _THIS_MATCH_SCORE and key not in _SCORE_ALREADY_STORED:
                if isinstance(value, bool) or isinstance(value, (int, float)):
                    score[key] = int(value) if isinstance(value, int) and not isinstance(value, bool) else value
        extras = player.setdefault("extras", {})
        extras["awards"] = awards
        extras["score"] = score
        extras["scoreboard"] = board


def _score_columns(event):
    columns = {}
    for item in event.get("m_instanceList") or []:
        name = text(item.get("m_name"))
        series = []
        for samples in item.get("m_values") or []:
            if samples:
                series.append(samples[0].get("m_value"))
            else:
                series.append(None)
        columns[name] = series
    width = max((len(series) for series in columns.values()), default=0)
    return [{key: series[index] for key, series in columns.items() if index < len(series)} for index in range(width)]


def _award_name(key):
    rest = key[len("EndOfMatchAward") :] if key.startswith("EndOfMatchAward") else key
    if rest.endswith("Boolean"):
        rest = rest[: -len("Boolean")]
    return rest or key


def _award_value(key, value):
    if key.endswith("Boolean") and isinstance(value, int) and not isinstance(value, bool):
        return value != 0
    if isinstance(value, bool):
        return value
    return value


def _apply_latency(players, slot_levels):
    for slot, player in enumerate(players):
        for pick in player.get("talents") or []:
            level = pick.get("level")
            if not isinstance(level, int):
                level = tier_level(pick.get("tier"))
            chosen = pick.get("chosen_at_sec")
            ready = slot_levels.get((slot, level)) if isinstance(level, int) else None
            if ready is None or not isinstance(chosen, int) or isinstance(chosen, bool) or chosen < ready:
                pick["pick_latency_sec"] = None
            else:
                pick["pick_latency_sec"] = chosen - ready


def _stream_status(streams, name):
    item = streams.get(name) if isinstance(streams, dict) else None
    if not isinstance(item, dict):
        return None
    return item.get("status")


def _messages_measured(streams):
    """Pings and chat are complete only when both source streams finished."""

    return _stream_status(streams, "game") == "decoded" and _stream_status(streams, "messages") == "decoded"


def _game_measured(streams):
    return _stream_status(streams, "game") == "decoded"


def _unknown_derived():
    return {
        "apm": None,
        "camera_lock_share": None,
        "mounts": None,
        "hearths": None,
        "left": None,
        "leave_reason": None,
        "rejoined": None,
        "afk": None,
    }


def _apply_message_counts(players, messages, measured=True):
    if not measured:
        for player in players:
            extras = player.setdefault("extras", {})
            extras["ping_count"] = None
            extras["chat_count"] = None
            extras["ping_types"] = None
        return
    for player in players:
        extras = player.setdefault("extras", {})
        extras["ping_count"] = 0
        extras["chat_count"] = 0
        extras["ping_types"] = {}
    for message in messages:
        slot = message.get("slot")
        if not isinstance(slot, int) or slot < 0 or slot >= len(players):
            continue
        extras = players[slot].setdefault("extras", {})
        if message.get("kind") == "chat":
            extras["chat_count"] = extras.get("chat_count", 0) + 1
        elif message.get("kind") == "ping":
            extras["ping_count"] = extras.get("ping_count", 0) + 1
            label = message.get("type") or "ping"
            counts = extras.setdefault("ping_types", {})
            counts[label] = counts.get(label, 0) + 1


def _hero_tracks(samples):
    tracks = {}
    for sample in samples:
        slot = sample.get("slot")
        when = sample.get("timeSec")
        if not isinstance(slot, int) or not isinstance(when, (int, float)):
            continue
        if sample.get("x") is None or sample.get("y") is None:
            continue
        tracks.setdefault(slot, []).append((float(when), float(sample["x"]), float(sample["y"])))
    for track in tracks.values():
        track.sort()
    return tracks


def _with_context(death, teams, tracks, objective_times):
    victim = death["victim_slot"]
    when = death["time_sec"]
    allies = []
    enemies = []
    known = False
    victim_team = teams[victim] if isinstance(victim, int) and victim < len(teams) else None
    if when is not None:
        for slot, track in tracks.items():
            if slot == victim:
                continue
            point = _sample_at(track, when)
            if point is None:
                continue
            known = True
            if death["x"] is None or death["y"] is None:
                continue
            if math.hypot(point[0] - death["x"], point[1] - death["y"]) > NEARBY_RADIUS:
                continue
            team = teams[slot] if slot < len(teams) else None
            if victim_team is not None and team == victim_team:
                allies.append(slot)
            else:
                enemies.append(slot)
    death["nearby_allies"] = allies
    death["nearby_enemies"] = enemies
    if not known or death["x"] is None:
        death["outnumbered"] = None
        death["alone"] = None
    else:
        death["alone"] = len(allies) == 0
        death["outnumbered"] = len(enemies) > len(allies) + 1
    death["seconds_to_next_objective"] = _next_objective(when, objective_times)
    return death


def _mark_presence(events, tracks, teams):
    for event in events:
        when = event.get("time_sec")
        x = event.get("x")
        y = event.get("y")
        if when is None or x is None or y is None:
            event["nearby_slots"] = None
            event["rotation_sec"] = None
            continue
        nearby = []
        rotation = {}
        for slot, track in tracks.items():
            point = _sample_at(track, when)
            if point is None:
                continue
            if math.hypot(point[0] - x, point[1] - y) > NEARBY_RADIUS:
                continue
            nearby.append(slot)
            arrived = _arrival(track, when, x, y)
            if arrived is not None:
                rotation[str(slot)] = max(0, int(round(when - arrived)))
        event["nearby_slots"] = nearby
        event["rotation_sec"] = rotation


def _sample_at(track, when):
    best = None
    best_gap = None
    for sample_time, x, y in track:
        gap = abs(sample_time - when)
        if gap > POSITION_WINDOW_SEC:
            continue
        if best_gap is None or gap < best_gap:
            best = (x, y)
            best_gap = gap
    return best


def _arrival(track, when, x, y):
    """Time of the first in-range sample of the stay that covers ``when``.

    None when every earlier sample is also in range, because the replay does
    not show when the player rotated in.
    """

    inside = [(sample_time, sx, sy) for sample_time, sx, sy in track if sample_time <= when + 0.01]
    if not inside:
        return None
    run_start = None
    saw_outside = False
    for sample_time, sx, sy in inside:
        if math.hypot(sx - x, sy - y) <= NEARBY_RADIUS:
            if run_start is None:
                run_start = sample_time
        else:
            run_start = None
            saw_outside = True
    if run_start is None or not saw_outside:
        return None
    return run_start


def _objective_clock(objectives, camps, structures):
    times = []
    for bucket in (objectives, camps, structures):
        for event in bucket:
            when = event.get("time_sec")
            if isinstance(when, (int, float)) and not isinstance(when, bool):
                times.append(float(when))
    times.sort()
    return times


def _next_objective(when, times):
    if when is None:
        return None
    for clock in times:
        if clock > when:
            return int(round(clock - when))
    return None


def _team_level_list(levels, xp_rows):
    found = {}
    for (team, level), when in levels.items():
        found[(team, level)] = {"team": team, "level": level, "time_sec": when, "source": "levelup"}
    for row in xp_rows:
        level = row.get("level")
        team = row.get("team")
        when = row.get("time_sec")
        if not isinstance(level, int) or not isinstance(team, int) or not isinstance(when, (int, float)):
            continue
        key = (team, level)
        if key not in found:
            found[key] = {"team": team, "level": level, "time_sec": int(when), "source": "xp"}
    return [found[key] for key in sorted(found)]


def _first_to(team_levels, level):
    hits = [row for row in team_levels if row["level"] == level]
    if not hits:
        return None
    earliest = min(row["time_sec"] for row in hits)
    teams = [row["team"] for row in hits if row["time_sec"] == earliest]
    return {"team": teams[0], "time_sec": earliest, "tied": len(teams) > 1}


def _xp_swings(xp_rows, winner):
    by_time = {}
    for row in xp_rows:
        when = row.get("time_sec")
        team = row.get("team")
        total = row.get("total")
        if not isinstance(when, (int, float)) or not isinstance(team, int):
            continue
        if not isinstance(total, (int, float)) or isinstance(total, bool):
            continue
        by_time.setdefault(when, {})[team] = total
    stamps = sorted(by_time)
    series = []
    for when in stamps:
        teams = by_time[when]
        if 0 not in teams or 1 not in teams:
            continue
        diff = teams[0] - teams[1]
        series.append({"time_sec": when, "diff": diff if diff == int(diff) else round(diff, 2)})
    per_minute = []
    if series:
        last = series[-1]["time_sec"]
        minute = 1
        while minute * 60 <= last + 0.01:
            chosen = None
            for sample in series:
                if sample["time_sec"] <= minute * 60:
                    chosen = sample
            if chosen is not None:
                per_minute.append({"minute": minute, "diff": chosen["diff"]})
            minute += 1
    largest = []
    if series:
        lead0 = max(series, key=lambda sample: sample["diff"])
        lead1 = min(series, key=lambda sample: sample["diff"])
        largest = [
            {"team": 0, "xp": max(lead0["diff"], 0), "time_sec": lead0["time_sec"]},
            {"team": 1, "xp": max(-lead1["diff"], 0), "time_sec": lead1["time_sec"]},
        ]
    comeback = None
    if winner in (0, 1) and series:
        comeback = any((sample["diff"] if winner == 0 else -sample["diff"]) < -0.5 for sample in series)
    return {"per_minute": per_minute, "largest_lead": largest, "comeback": comeback}


def _winner(players):
    for player in players:
        if player.get("result_code") == 1:
            team = player.get("team")
            if isinstance(team, int):
                return team
    return None


def _read_loot(name, ints, strings, fixes, when, player_count, sprays, voices):
    point = {key: value for key, value in fixes}
    slot = player_slot(_only(ints, "PlayerID"), player_count)
    row = {
        "time_sec": when,
        "slot": slot,
        "x": point.get("XLoc"),
        "y": point.get("YLoc"),
    }
    if name == "LootSprayUsed":
        row["spray_id"] = _only_text(strings, "SprayID")
        sprays.append(row)
    else:
        row["kind"] = "taunt" if name == "LootWheelUsed" else "voice"
        row["id"] = _only_text(strings, "WheelAction") or _only_text(strings, "VoiceLineID")
        voices.append(row)


def _apply_derived(players, spatial, gates_loop, measured=True):
    """APM, camera lock, mount and hearth counts, and leave or AFK flags."""

    if not measured:
        for player in players:
            player.setdefault("extras", {})["derived"] = _unknown_derived()
        return
    commands = spatial.get("commands") or []
    keys = spatial.get("keys") or []
    talent_clicks = spatial.get("talentClicks") or []
    leaves = spatial.get("leaves") or []
    joins = spatial.get("joins") or []
    camera = spatial.get("camera") or []
    settings = spatial.get("settings") or []
    last_loop = 0
    for row in commands + keys + camera:
        loop = row[0] if row else None
        if isinstance(loop, int) and loop > last_loop:
            last_loop = loop
    minutes = max((last_loop - gates_loop) / 16 / 60, 1 / 60)
    counts = {slot: {"commands": 0, "mounts": 0, "hearths": 0} for slot in range(len(players))}
    last_input = {slot: gates_loop for slot in range(len(players))}
    afk_gap = {slot: 0 for slot in range(len(players))}
    for row in commands:
        slot = row[1]
        if not isinstance(slot, int) or slot not in counts:
            continue
        counts[slot]["commands"] += 1
        link = row[2]
        if link in (111, 270):
            counts[slot]["mounts"] += 1
        elif link == 115:
            counts[slot]["hearths"] += 1
        _note_input(last_input, afk_gap, slot, row[0], gates_loop)
    for row in keys + talent_clicks:
        slot = row[1]
        if isinstance(slot, int) and slot in counts:
            counts[slot]["commands"] += 1
            _note_input(last_input, afk_gap, slot, row[0], gates_loop)
    left = {}
    left_at = {}
    for row in leaves:
        if isinstance(row[1], int):
            left[row[1]] = row[2]
            if isinstance(row[0], int):
                left_at[row[1]] = row[0]
    for slot in list(counts):
        horizon = left_at.get(slot, last_loop)
        end_gap = horizon - last_input.get(slot, gates_loop)
        afk_gap[slot] = max(afk_gap.get(slot, 0), max(0, end_gap))
    lock_time = {slot: 0 for slot in range(len(players))}
    free_time = {slot: 0 for slot in range(len(players))}
    state = {}
    for item in settings:
        slot = item.get("slot")
        if isinstance(slot, int):
            state[slot] = (item.get("loop") or gates_loop, bool(item.get("cameraFollow")))
    for row in camera:
        slot = row[1]
        loop = row[0]
        if not isinstance(slot, int) or slot >= len(players) or not isinstance(loop, int):
            continue
        previous = state.get(slot)
        if previous is not None:
            span = max(0, loop - previous[0])
            bucket = lock_time if previous[1] else free_time
            bucket[slot] = bucket.get(slot, 0) + span
        state[slot] = (loop, bool(row[5]))
    rejoined = {row[1] for row in joins if isinstance(row[1], int) and row[0] and row[0] > gates_loop}
    for slot, player in enumerate(players):
        extras = player.setdefault("extras", {})
        info = counts.get(slot) or {"commands": 0, "mounts": 0, "hearths": 0}
        locked = lock_time.get(slot, 0)
        free = free_time.get(slot, 0)
        share = None if locked + free == 0 else round(locked / (locked + free), 3)
        extras["derived"] = {
            "apm": int(round(info["commands"] / minutes)),
            "camera_lock_share": share,
            "mounts": info["mounts"],
            "hearths": info["hearths"],
            "left": slot in left,
            "leave_reason": left.get(slot),
            "rejoined": slot in rejoined,
            "afk": afk_gap.get(slot, 0) >= 60 * 16,
        }


def _note_input(last_input, afk_gap, slot, loop, gates_loop):
    if not isinstance(loop, int) or loop < gates_loop:
        return
    previous = last_input.get(slot, gates_loop)
    afk_gap[slot] = max(afk_gap.get(slot, 0), loop - previous)
    last_input[slot] = loop


def _public_ping(item):
    return {
        "time_sec": item.get("timeSec"),
        "slot": item.get("slot"),
        "type": item.get("type") or "ping",
        "option": item.get("option"),
        "x": item.get("x"),
        "y": item.get("y"),
    }


def _public_chat(item):
    return {"time_sec": item.get("timeSec"), "slot": item.get("slot")}


def structure_kind(unit_type):
    name = (unit_type or "").lower()
    if "core" in name:
        return "core"
    if "keep" in name:
        return "keep"
    if "townhall" in name or "fort" in name:
        return "fort"
    if "moonwell" in name or "well" in name:
        return "well"
    if "wall" in name or "gate" in name:
        return "wall"
    return "structure"


def _only(pairs, key):
    for name, value in pairs:
        if name == key:
            return value
    return None


def _only_text(pairs, key):
    for name, value in pairs:
        if name == key:
            return value
    return None


def _value(pairs, key):
    for name, value in pairs:
        if name == key:
            return value
    return None
