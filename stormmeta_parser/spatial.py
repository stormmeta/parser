"""Unit positions and the unit log for a 2D replay and heatmaps.

``SUnitPositionsEvent`` is the position stream Blizzard records. On current
Heroes builds each ``m_items`` triple is ``(unit-index delta, x, y)`` already
in world units. The StarCraft note that multiplies x and y by 4 lands outside
the map (GameStart map size is about 256). Samples arrive about every 240
loops (15 seconds), mention at most 256 units, and only units that have dealt
or taken damage.

Game-event camera updates on the fixture replays have no target point, and
command points are clicks rather than unit positions, so they are not mixed
into this track.
"""

from .codec import LOOPS_PER_SECOND, seconds
from .parse import text

_BORN = "NNet.Replay.Tracker.SUnitBornEvent"
_INIT = "NNet.Replay.Tracker.SUnitInitEvent"
_DONE = "NNet.Replay.Tracker.SUnitDoneEvent"
_DIED = "NNet.Replay.Tracker.SUnitDiedEvent"
_OWNER = "NNet.Replay.Tracker.SUnitOwnerChangeEvent"
_TYPE = "NNet.Replay.Tracker.SUnitTypeChangeEvent"
_REVIVED = "NNet.Replay.Tracker.SUnitRevivedEvent"
_POSITIONS = "NNet.Replay.Tracker.SUnitPositionsEvent"
_STAT = "NNet.Replay.Tracker.SStatGameEvent"

_CHAT = "NNet.Game.SChatMessage"
_PING = "NNet.Game.SPingMessage"
_TRIGGER_CHAT = "NNet.Game.STriggerChatMessageEvent"
_TRIGGER_PING = "NNet.Game.STriggerPingEvent"

# Client ping-wheel ids are stored as the integer. -1 is a plain alert ping
# with no wheel choice. Names for 0..5 are the wheel labels the client shows;
# any other id stays the number.
_PING_NAMES = {
    -1: "alert",
    0: "retreat",
    1: "danger",
    2: "onMyWay",
    3: "assist",
    4: "defend",
    5: "missing",
}


def build_spatial(
    tracker_events, message_events, game_events, player_count, gates_loop=0, streams=None
):
    """Return the blob document. Chat text is included; the public API strips it.

    ``timeSec`` is seconds after ``gates_loop`` (the GatesOpen event). Loops
    in the game-event arrays are raw replay loops so a viewer can re-align.
    """

    units = {}
    log = []
    positions = []
    hero_positions = []
    anchors = {}
    stat_events = []
    map_size = {"x": None, "y": None}
    for event in tracker_events:
        kind = event.get("_event")
        loop = event.get("_gameloop") if isinstance(event.get("_gameloop"), int) else None
        when = seconds(loop, gates_loop)
        if kind in (_BORN, _INIT):
            _remember_unit(
                units, log, hero_positions, anchors, event, when, loop,
                "born" if kind == _BORN else "init", player_count,
            )
        elif kind == _DONE:
            _mark_done(units, log, event, when)
        elif kind == _DIED:
            _mark_died(units, log, hero_positions, anchors, event, when, loop, player_count)
        elif kind == _REVIVED:
            _mark_revived(units, log, hero_positions, anchors, event, when, loop)
        elif kind == _OWNER:
            _mark_owner(units, log, event, when, player_count)
        elif kind == _TYPE:
            _mark_type(units, log, event, when)
        elif kind == _POSITIONS:
            _mark_positions(units, positions, hero_positions, anchors, event, when, loop)
        elif kind == _STAT:
            stat_events.append(_stat_row(event, loop))
            if text(event.get("m_eventName")) == "GameStart":
                _map_size(event, map_size)
    from .game_stream import collect_game_events
    from .paths import rebuild_paths

    game = collect_game_events(game_events, message_events, player_count, streams=streams)
    paths, snap_errors = rebuild_paths(anchors, game.pop("_orders"), gates_loop)
    from .paths import _median

    return {
        "format": 1,
        "gatesOpenLoop": gates_loop,
        "loopsPerSecond": LOOPS_PER_SECOND,
        "clock": "timeSec = (loop - gatesOpenLoop) / 16; 0 is gates open",
        "coordinateSpace": "world",
        "positionScale": 1,
        "pointScale": 4096,
        "cameraScale": 256,
        "unitTag": "index = tag >> 22; recycle = tag & 0x3FFFF",
        "positionSource": "tracker-unit-positions",
        "nearbyRadius": 12,
        "mapSize": map_size,
        "pathMedianError": _median(snap_errors),
        "unitEvents": log,
        "positions": positions,
        "heroPositions": hero_positions,
        "paths": paths,
        "statEvents": stat_events,
        "commands": game["commands"],
        "targetPoints": game["targetPoints"],
        "targetUnits": game["targetUnits"],
        "camera": game["camera"],
        "keys": game["keys"],
        "pings": game["pings"],
        "chat": game["chat"],
        "leaves": game["leaves"],
        "joins": game["joins"],
        "settings": game["settings"],
        "selections": game["selections"],
        "talentClicks": game["talentClicks"],
        "clicks": game["clicks"],
        "abilityNames": game["abilityNames"],
        "messages": _message_view(game["chat"], game["pings"], gates_loop),
        "streams": game["streams"],
    }


def _stat_row(event, loop):
    from .codec import stat_parts

    ints, strings, fixes = stat_parts(event)
    return {
        "name": text(event.get("m_eventName")),
        "loop": loop,
        "int": {key: value for key, value in ints},
        "str": {key: value for key, value in strings},
        "fix": {key: value for key, value in fixes},
    }


def _message_view(chat, pings, gates_loop):
    """Digest shape used for counts. Chat text stays on ``chat``, not here."""

    rows = []
    for item in chat:
        rows.append(
            {
                "timeSec": seconds(item.get("loop"), gates_loop),
                "slot": item.get("slot"),
                "kind": "chat",
                "text": item.get("text") or "",
            }
        )
    for item in pings:
        option = item[2] if len(item) > 2 else None
        rows.append(
            {
                "timeSec": seconds(item[0], gates_loop),
                "slot": item[1],
                "kind": "ping",
                "text": None,
                "option": option,
                "type": _ping_type(option),
                "x": item[3] if len(item) > 3 else None,
                "y": item[4] if len(item) > 4 else None,
            }
        )
    return rows


def _anchor(anchors, slot, loop, x, y):
    if not isinstance(slot, int) or not isinstance(loop, int) or x is None or y is None:
        return
    anchors.setdefault(slot, []).append((loop, x, y))


def _remember_unit(units, log, hero_positions, anchors, event, when, loop, event_name, player_count):
    index, recycle = _tag_parts(event)
    if index is None:
        return
    type_name = text(event.get("m_unitTypeName")) or ""
    owner = _owner_slot(event.get("m_controlPlayerId"), player_count)
    point = _point(event.get("m_x"), event.get("m_y"))
    unit = {
        "index": index,
        "recycle": recycle,
        "type": type_name,
        "kind": unit_kind(type_name),
        "owner": owner,
        "alive": True,
    }
    units[index] = unit
    log.append(
        {
            "event": event_name,
            "timeSec": when,
            "tag": _tag(index, recycle),
            "type": type_name or None,
            "kind": unit["kind"],
            "ownerSlot": owner,
            "x": point[0],
            "y": point[1],
        }
    )
    if unit["kind"] == "hero" and owner is not None and point[0] is not None:
        hero_positions.append({"slot": owner, "timeSec": when, "loop": loop, "x": point[0], "y": point[1]})
        _anchor(anchors, owner, loop, point[0], point[1])


def _mark_done(units, log, event, when):
    index, recycle = _tag_parts(event)
    unit = _current(units, index, recycle)
    log.append(
        {
            "event": "done",
            "timeSec": when,
            "tag": _tag(index, recycle) if index is not None else None,
            "type": None if unit is None else unit["type"] or None,
            "kind": None if unit is None else unit["kind"],
            "ownerSlot": None if unit is None else unit["owner"],
            "x": None,
            "y": None,
        }
    )


def _mark_died(units, log, hero_positions, anchors, event, when, loop, player_count):
    index, recycle = _tag_parts(event)
    unit = _current(units, index, recycle)
    point = _point(event.get("m_x"), event.get("m_y"))
    killer = _owner_slot(event.get("m_killerPlayerId"), player_count)
    killer_index = event.get("m_killerUnitTagIndex")
    killer_recycle = event.get("m_killerUnitTagRecycle")
    killer_tag = None
    if isinstance(killer_index, int) and not isinstance(killer_index, bool):
        recycle_value = killer_recycle if isinstance(killer_recycle, int) and not isinstance(killer_recycle, bool) else 0
        killer_tag = _tag(killer_index, recycle_value)
    if unit is not None:
        unit["alive"] = False
    kind = None if unit is None else unit["kind"]
    owner = None if unit is None else unit["owner"]
    log.append(
        {
            "event": "died",
            "timeSec": when,
            "tag": _tag(index, recycle) if index is not None else None,
            "type": None if unit is None else unit["type"] or None,
            "kind": kind,
            "ownerSlot": owner,
            "x": point[0],
            "y": point[1],
            "killerSlot": killer,
            "killerTag": killer_tag,
        }
    )
    if kind == "hero" and owner is not None and point[0] is not None:
        hero_positions.append({"slot": owner, "timeSec": when, "loop": loop, "x": point[0], "y": point[1]})
        _anchor(anchors, owner, loop, point[0], point[1])


def _mark_revived(units, log, hero_positions, anchors, event, when, loop):
    index, recycle = _tag_parts(event)
    unit = _current(units, index, recycle)
    point = _point(event.get("m_x"), event.get("m_y"))
    if unit is not None:
        unit["alive"] = True
    owner = None if unit is None else unit["owner"]
    kind = None if unit is None else unit["kind"]
    log.append(
        {
            "event": "revived",
            "timeSec": when,
            "tag": _tag(index, recycle) if index is not None else None,
            "type": None if unit is None else unit["type"] or None,
            "kind": kind,
            "ownerSlot": owner,
            "x": point[0],
            "y": point[1],
        }
    )
    if kind == "hero" and owner is not None and point[0] is not None:
        hero_positions.append({"slot": owner, "timeSec": when, "loop": loop, "x": point[0], "y": point[1]})
        _anchor(anchors, owner, loop, point[0], point[1])


def _mark_owner(units, log, event, when, player_count):
    index, recycle = _tag_parts(event)
    unit = _current(units, index, recycle)
    owner = _owner_slot(event.get("m_controlPlayerId"), player_count)
    if unit is not None:
        unit["owner"] = owner
    log.append(
        {
            "event": "owner",
            "timeSec": when,
            "tag": _tag(index, recycle) if index is not None else None,
            "type": None if unit is None else unit["type"] or None,
            "kind": None if unit is None else unit["kind"],
            "ownerSlot": owner,
            "x": None,
            "y": None,
        }
    )


def _mark_type(units, log, event, when):
    index, recycle = _tag_parts(event)
    unit = _current(units, index, recycle)
    type_name = text(event.get("m_unitTypeName")) or ""
    if unit is not None and type_name:
        unit["type"] = type_name
        unit["kind"] = unit_kind(type_name)
    log.append(
        {
            "event": "type",
            "timeSec": when,
            "tag": _tag(index, recycle) if index is not None else None,
            "type": type_name or None,
            "kind": unit_kind(type_name) if type_name else None,
            "ownerSlot": None if unit is None else unit["owner"],
            "x": None,
            "y": None,
        }
    )


def _mark_positions(units, positions, hero_positions, anchors, event, when, loop):
    decoded = _decode_position_event(event)
    if not decoded:
        return
    sample = []
    for index, x, y in decoded:
        unit = units.get(index)
        recycle = 0 if unit is None else unit["recycle"]
        tag = _tag(index, recycle)
        sample.append({"tag": tag, "x": x, "y": y})
        if unit is not None and unit["kind"] == "hero" and unit["owner"] is not None:
            hero_positions.append({"slot": unit["owner"], "timeSec": when, "loop": loop, "x": x, "y": y})
            _anchor(anchors, unit["owner"], loop, x, y)
    positions.append({"timeSec": when, "units": sample})


def _decode_position_event(event):
    """Unit index plus world x/y. ``m_items`` is delta index, x, y, repeating."""

    items = event.get("m_items")
    first = event.get("m_firstUnitIndex")
    if not isinstance(items, list) or isinstance(first, bool) or not isinstance(first, int):
        return []
    unit_index = first
    found = []
    for offset in range(0, len(items) - 2, 3):
        delta, raw_x, raw_y = items[offset], items[offset + 1], items[offset + 2]
        if isinstance(delta, bool) or not isinstance(delta, int):
            continue
        if isinstance(raw_x, bool) or not isinstance(raw_x, int):
            continue
        if isinstance(raw_y, bool) or not isinstance(raw_y, int):
            continue
        unit_index += delta
        found.append((unit_index, raw_x, raw_y))
    return found


def _map_size(event, map_size):
    from .codec import stat_parts

    _, _, fixes = stat_parts(event)
    for key, value in fixes:
        if key == "MapSizeX":
            map_size["x"] = value
        elif key == "MapSizeY":
            map_size["y"] = value


def _drain(events):
    # Not used by parse_replay. A short read must not look finished; the
    # parse path records that on ``streams`` instead of dropping the error.
    if events is None:
        return
    yield from events


def _messages(message_events, game_events, player_count):
    chats = []
    pings = []
    for event in _drain(message_events):
        kind = event.get("_event")
        when = seconds(event.get("_gameloop"))
        slot = _user_slot(event, player_count)
        if kind == _CHAT:
            chats.append(
                {
                    "timeSec": when,
                    "slot": slot,
                    "kind": "chat",
                    "text": text(event.get("m_string")) or "",
                    "recipient": _plain_int(event.get("m_recipient")),
                    "option": None,
                    "x": None,
                    "y": None,
                }
            )
        elif kind == _PING:
            point = _fixed_point(event.get("m_point"))
            pings.append(
                {
                    "timeSec": when,
                    "slot": slot,
                    "kind": "ping",
                    "text": None,
                    "recipient": _plain_int(event.get("m_recipient")),
                    "option": None,
                    "type": "ping",
                    "x": point[0],
                    "y": point[1],
                    "source": "message",
                }
            )
    trigger_chats = []
    trigger_pings = []
    for event in _drain(game_events):
        kind = event.get("_event")
        if kind not in (_TRIGGER_CHAT, _TRIGGER_PING):
            continue
        when = seconds(event.get("_gameloop"))
        slot = _user_slot(event, player_count)
        if kind == _TRIGGER_CHAT:
            trigger_chats.append(
                {
                    "timeSec": when,
                    "slot": slot,
                    "kind": "chat",
                    "text": text(event.get("m_chatMessage")) or "",
                    "recipient": None,
                    "option": None,
                    "x": None,
                    "y": None,
                }
            )
        else:
            option = _plain_int(event.get("m_option"))
            point = _fixed_point(event.get("m_point"))
            trigger_pings.append(
                {
                    "timeSec": when,
                    "slot": slot,
                    "kind": "ping",
                    "text": None,
                    "recipient": None,
                    "option": option,
                    "type": _ping_type(option),
                    "x": point[0],
                    "y": point[1],
                    "minimap": bool(event.get("m_pingedMinimap")),
                    "source": "trigger",
                }
            )
    return _merge_messages(chats, trigger_chats, pings, trigger_pings)


def _merge_messages(chats, trigger_chats, pings, trigger_pings):
    """Message events are the chat record. Trigger chat fills lines they omit.

    Trigger pings carry the wheel option. A message ping with no wheel id is
    kept only when the same player did not ping within a second.
    """

    merged = list(chats)
    for extra in trigger_chats:
        if _near(chats, extra, window=2):
            continue
        merged.append(extra)
    typed = list(trigger_pings)
    for ping in pings:
        if _near(trigger_pings, ping, window=1):
            continue
        typed.append(ping)
    merged.extend(typed)
    merged.sort(key=lambda item: (item.get("timeSec") is None, item.get("timeSec") or 0))
    return merged


def _near(existing, candidate, window):
    when = candidate.get("timeSec")
    slot = candidate.get("slot")
    text_value = candidate.get("text")
    for item in existing:
        if item.get("slot") != slot:
            continue
        other = item.get("timeSec")
        if when is None or other is None or abs(other - when) > window:
            continue
        if text_value is None or item.get("text") == text_value:
            return True
    return False


def _ping_type(option):
    if option is None:
        return "ping"
    return _PING_NAMES.get(option, str(option))


def unit_kind(type_name):
    """Coarse kind for the viewer. The raw type string is always stored too."""

    name = type_name or ""
    lower = name.lower()
    if name.startswith("Hero"):
        return "hero"
    if any(token in lower for token in ("boss", "punisher", "immortal", "garden terror", "dragonknight", "triglav")):
        return "boss"
    if any(token in lower for token in ("minion", "footman", "catapult", "rangedminion")):
        return "minion"
    if any(token in lower for token in ("merc", "bruiser", "hellbat", "campdefender")):
        return "merc"
    if any(token in lower for token in ("core", "fort", "keep", "townhall", "moonwell", "wall", "gate", "tower", "well")):
        return "structure"
    if any(token in lower for token in ("tribute", "shrine", "altar", "payload", "nuke", "objective", "seed", "skull")):
        return "objective"
    return "summon"


def _tag_parts(event):
    index = event.get("m_unitTagIndex")
    recycle = event.get("m_unitTagRecycle")
    if isinstance(index, bool) or not isinstance(index, int):
        return None, None
    if isinstance(recycle, bool) or not isinstance(recycle, int):
        recycle = 0
    return index, recycle


def _current(units, index, recycle):
    if index is None:
        return None
    unit = units.get(index)
    if unit is None:
        return None
    if recycle is not None and unit["recycle"] != recycle:
        return None
    return unit


def _tag(index, recycle):
    return "%d.%d" % (index, recycle if isinstance(recycle, int) else 0)


def _point(raw_x, raw_y):
    return _coord(raw_x), _coord(raw_y)


def _coord(value):
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _owner_slot(player_id, player_count):
    if isinstance(player_id, bool) or not isinstance(player_id, int):
        return None
    if player_id <= 0:
        return None
    slot = player_id - 1
    if player_count and slot >= player_count:
        return None
    return slot


def _user_slot(event, player_count):
    user = event.get("_userid") or {}
    user_id = user.get("m_userId") if isinstance(user, dict) else None
    if isinstance(user_id, bool) or not isinstance(user_id, int):
        return None
    if user_id < 0 or (player_count and user_id >= player_count):
        return None
    return user_id


def _plain_int(value):
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _fixed_point(point):
    if not isinstance(point, dict):
        return None, None
    from .codec import fixed

    return fixed(point.get("x")), fixed(point.get("y"))
