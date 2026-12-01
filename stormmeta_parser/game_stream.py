"""Compact game-event rows for the spatial blob.

Game events are most of a replay. They stay out of Postgres. Points are
fixed-point divided by 4096. Camera targets are divided by 256. Unit tags
join to the tracker with ``tag >> 22`` and ``tag & 0x3FFFF``.
"""

from .abilities import ability_names
from .codec import fixed, split_unit_tag

# Event names the spatial blob reads. Anything else is skipped while decoding.
SPATIAL_EVENT_NAMES = frozenset(
    {
        "NNet.Game.SCmdEvent",
        "NNet.Game.SCmdUpdateTargetPointEvent",
        "NNet.Game.SCmdUpdateTargetUnitEvent",
        "NNet.Game.SCameraUpdateEvent",
        "NNet.Game.STriggerKeyPressedEvent",
        "NNet.Game.STriggerPingEvent",
        "NNet.Game.STriggerChatMessageEvent",
        "NNet.Game.SGameUserLeaveEvent",
        "NNet.Game.SGameUserJoinEvent",
        "NNet.Game.SUserOptionsEvent",
        "NNet.Game.SSelectionDeltaEvent",
        "NNet.Game.SHeroTalentTreeSelectedEvent",
        "NNet.Game.SUnitClickEvent",
    }
)

_CMD = "NNet.Game.SCmdEvent"
_TARGET = "NNet.Game.SCmdUpdateTargetPointEvent"
_TARGET_UNIT = "NNet.Game.SCmdUpdateTargetUnitEvent"
_CAMERA = "NNet.Game.SCameraUpdateEvent"
_KEY = "NNet.Game.STriggerKeyPressedEvent"
_PING = "NNet.Game.STriggerPingEvent"
_CHAT = "NNet.Game.STriggerChatMessageEvent"
_LEAVE = "NNet.Game.SGameUserLeaveEvent"
_JOIN = "NNet.Game.SGameUserJoinEvent"
_OPTIONS = "NNet.Game.SUserOptionsEvent"
_SELECT = "NNet.Game.SSelectionDeltaEvent"
_TALENT = "NNet.Game.SHeroTalentTreeSelectedEvent"
_CLICK = "NNet.Game.SUnitClickEvent"
_MESSAGE_CHAT = "NNet.Game.SChatMessage"
_MESSAGE_PING = "NNet.Game.SPingMessage"

# Stop and hearth end a move. Mount and attack do not.
_STOP_LINKS = {23, 115}


def collect_game_events(game_events, message_events, player_count, streams=None):
    commands = []
    target_points = []
    target_units = []
    camera = []
    keys = []
    pings = []
    chat = []
    leaves = []
    joins = []
    settings = []
    selections = []
    talent_clicks = []
    clicks = []
    orders = {slot: [] for slot in range(player_count)}
    if streams is None:
        streams = {}
    game_rows, streams["game"] = read_stream(game_events, streams.get("game"))
    message_rows, streams["messages"] = read_stream(message_events, streams.get("messages"))
    for event in game_rows:
        kind = event.get("_event")
        loop = _loop(event)
        slot = _slot(event, player_count)
        if kind == _CMD:
            _command(event, loop, slot, commands, orders, player_count)
        elif kind == _TARGET:
            point = _xyz(event.get("m_target"))
            target_points.append([loop, slot, point[0], point[1]])
            if slot is not None and point[0] is not None:
                orders[slot].append((loop, point[0], point[1]))
        elif kind == _TARGET_UNIT:
            target = event.get("m_target")
            tag = target.get("m_tag") if isinstance(target, dict) else None
            index, recycle = split_unit_tag(tag)
            target_units.append([loop, slot, index, recycle])
        elif kind == _CAMERA:
            camera.append(_camera_row(event, loop, slot))
        elif kind == _KEY:
            keys.append([loop, slot, _int(event.get("m_key")), _int(event.get("m_flags"))])
        elif kind == _PING:
            point = _xyz(event.get("m_point"))
            pings.append(
                [
                    loop,
                    slot,
                    _int(event.get("m_option")),
                    point[0],
                    point[1],
                    1 if event.get("m_pingedMinimap") else 0,
                ]
            )
        elif kind == _CHAT:
            chat.append({"loop": loop, "slot": slot, "text": _text(event.get("m_chatMessage"))})
        elif kind == _LEAVE:
            leaves.append([loop, slot, _int(event.get("m_leaveReason"))])
        elif kind == _JOIN:
            joins.append([loop, slot])
        elif kind == _OPTIONS:
            settings.append(
                {
                    "loop": loop,
                    "slot": slot,
                    "cameraFollow": bool(event.get("m_cameraFollow")),
                    "build": _int(event.get("m_baseBuildNum")),
                    "hotkeyProfile": _text(event.get("m_hotkeyProfile")) or None,
                }
            )
        elif kind == _SELECT:
            index, recycle = _selection_tag(event)
            selections.append([loop, slot, index, recycle])
        elif kind == _TALENT:
            talent_clicks.append([loop, slot, _int(event.get("m_index"))])
        elif kind == _CLICK:
            index, recycle = split_unit_tag(event.get("m_unitTag"))
            clicks.append([loop, slot, index, recycle])
    for event in message_rows:
        kind = event.get("_event")
        loop = _loop(event)
        slot = _slot(event, player_count)
        if kind == _MESSAGE_CHAT:
            chat.append({"loop": loop, "slot": slot, "text": _text(event.get("m_string"))})
        elif kind == _MESSAGE_PING:
            point = _xyz(event.get("m_point"))
            if not _ping_covered(pings, loop, slot):
                pings.append([loop, slot, None, point[0], point[1], 0])
    return {
        "commands": commands,
        "targetPoints": target_points,
        "targetUnits": target_units,
        "camera": camera,
        "keys": keys,
        "pings": pings,
        "chat": _dedupe_chat(chat),
        "leaves": leaves,
        "joins": joins,
        "settings": settings,
        "selections": selections,
        "talentClicks": talent_clicks,
        "clicks": clicks,
        "abilityNames": ability_names(commands, keys),
        "streams": streams,
        "_orders": orders,
    }


def _command(event, loop, slot, commands, orders, player_count):
    del player_count
    link, index = _ability(event.get("m_abil"))
    point = _ground_point(event.get("m_data"))
    target = _command_tag(event.get("m_data"))
    commands.append(
        [
            loop,
            slot,
            link,
            index,
            _int(event.get("m_cmdFlags")),
            None if point is None else point[0],
            None if point is None else point[1],
            None if target is None else target[0],
            None if target is None else target[1],
        ]
    )
    if slot is None or not isinstance(loop, int):
        return
    if link in _STOP_LINKS:
        orders[slot].append((loop, None, None))
    elif point is not None:
        orders[slot].append((loop, point[0], point[1]))


def _camera_row(event, loop, slot):
    target = event.get("m_target")
    x = y = None
    if isinstance(target, dict):
        x = _camera_axis(target.get("x"))
        y = _camera_axis(target.get("y"))
    follow = event.get("m_follow")
    return [loop, slot, x, y, _int(event.get("m_distance")), 1 if follow else 0]


def _camera_axis(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    scaled = round(float(value) / 256, 2)
    if scaled == int(scaled):
        return int(scaled)
    return scaled


def _ability(value):
    if not isinstance(value, dict):
        return None, None
    return _int(value.get("m_abilLink")), _int(value.get("m_abilCmdIndex"))


def _ground_point(data):
    """Right-click and attack-move points. Unit clicks are not a move order."""

    if not isinstance(data, dict):
        return None
    point = data.get("TargetPoint")
    if isinstance(point, dict) and point.get("x") is not None:
        return _xyz(point)
    return None


def _command_tag(data):
    if not isinstance(data, dict):
        return None
    unit = data.get("TargetUnit")
    if not isinstance(unit, dict):
        return None
    index, recycle = split_unit_tag(unit.get("m_tag"))
    if index is None:
        return None
    return index, recycle


def _selection_tag(event):
    delta = event.get("m_delta")
    if not isinstance(delta, dict):
        return None, None
    tags = delta.get("m_addUnitTags")
    if not isinstance(tags, list) or not tags:
        return None, None
    return split_unit_tag(tags[0])


def _xyz(point):
    if not isinstance(point, dict):
        return None, None
    return fixed(point.get("x")), fixed(point.get("y"))


def _ping_covered(pings, loop, slot):
    if not isinstance(loop, int):
        return False
    for row in pings:
        if row[1] != slot or not isinstance(row[0], int):
            continue
        if abs(row[0] - loop) <= 16:
            return True
    return False


def _dedupe_chat(rows):
    kept = []
    for row in rows:
        if any(
            item.get("slot") == row.get("slot")
            and item.get("text") == row.get("text")
            and isinstance(item.get("loop"), int)
            and isinstance(row.get("loop"), int)
            and abs(item["loop"] - row["loop"]) <= 16
            for item in kept
        ):
            continue
        kept.append(row)
    return kept


def read_stream(events, preset=None):
    """Iterate one optional event stream and record whether the read finished.

    The status dict is complete once the returned iterator is exhausted.
    ``preset`` is used when the caller already knows the outcome, such as a
    missing file. It is not a second read. ``partial`` means at least one
    event was produced and then the decoder raised. ``error`` means it raised
    before the first event. The ``error`` value is the exception class name
    only.
    """

    status = {}

    def _iterate():
        if preset is not None:
            status.update(preset)
            if events:
                yield from events
            return
        if events is None:
            status.update({"status": "absent"})
            return
        saw = False
        try:
            for event in events:
                saw = True
                yield event
        except Exception as exc:
            failed = {"status": "partial" if saw else "error", "error": type(exc).__name__}
            status.update(failed)
            return
        status.update({"status": "decoded"})

    return _iterate(), status


def _loop(event):
    loop = event.get("_gameloop")
    if isinstance(loop, bool) or not isinstance(loop, int):
        return None
    return loop


def _slot(event, player_count):
    user = event.get("_userid") or {}
    user_id = user.get("m_userId") if isinstance(user, dict) else None
    if isinstance(user_id, bool) or not isinstance(user_id, int):
        return None
    if user_id < 0 or (player_count and user_id >= player_count):
        return None
    return user_id


def _int(value):
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _text(value):
    from .parse import text

    raw = text(value)
    if not raw:
        return ""
    return str(raw)
