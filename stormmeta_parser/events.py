"""Talents and draft from replay.tracker.events.

Heroes Profile, hots-parser, and the HotS data-mining script record talent
picks as tracker stat events, not as game-event button indexes:

- ``TalentChosen`` fires when a player locks a talent. ``PurchaseName`` is the
  catalog id and ``_gameloop`` is when they locked it (16 loops per second).
- ``EndOfGameTalentChoices`` is the scoreboard build: ``Tier N Choice`` (older
  replays) or ``TierNChoice`` (later builds) plus ``PlayerID``.

The end-of-game event is the build that actually counted. ``TalentChosen``
supplies the clock, and the tier order when the end-of-game event is missing
(``tier_source`` says which). Game events only carry a tier column index, which still
needs this catalog id to become a name, so they are not decoded.

Bans, picks, and swaps are tracker events too (``SHeroBannedEvent``,
``SHeroPickedEvent``, ``SHeroSwappedEvent``). Ban teams in the tracker are
1-based; player ``m_teamId`` is 0-based.
"""

import re

from .parse import text
from .talents import talent_display_name, tier_level

# HotS simulates 16 game loops per second. Same constant as parse.py.
_LOOPS_PER_SECOND = 16

_STAT_EVENT = "NNet.Replay.Tracker.SStatGameEvent"
_BAN_EVENT = "NNet.Replay.Tracker.SHeroBannedEvent"
_PICK_EVENT = "NNet.Replay.Tracker.SHeroPickedEvent"
_SWAP_EVENT = "NNet.Replay.Tracker.SHeroSwappedEvent"
_SETUP_EVENT = "NNet.Replay.Tracker.SPlayerSetupEvent"

_TIER_CHOICE = re.compile(r"^tier\s*(\d+)\s*choice$", re.IGNORECASE)
_MAX_TIER = 7

# ``tier_source`` on each pick. Observed: the tier is the ``TierNChoice`` key
# of the end-of-game scoreboard event. Inferred: that event is missing for the
# player, so tier N is the Nth distinct ``TalentChosen`` in game order.
TIER_OBSERVED = "observed"
TIER_INFERRED = "inferred"


def extract_tracker(events, player_count, heroes, gates_loop=0):
    """Return ``(talents_by_slot, draft)`` from an already-decoded tracker.

    ``gates_loop`` is the GatesOpen tracker loop. Talent times are seconds
    after that, which is the in-game clock (0:00 when the gates open).

    Draft tracker events on current retail replays all share loop 0, the
    start of the match, so they do not carry when each pick or ban happened.
    ``time_sec`` is set only when those events have distinct loops; it is
    then seconds after the first timed draft action. Otherwise it is
    ``None``.
    """

    chosen = [[] for _ in range(player_count)]
    final = {}
    draft = []
    setup = {}
    order = 0
    for event in events:
        kind = event.get("_event")
        if kind == _STAT_EVENT:
            _read_stat(event, player_count, chosen, final, gates_loop)
        elif kind == _SETUP_EVENT:
            _read_setup(event, setup)
        elif kind in (_BAN_EVENT, _PICK_EVENT, _SWAP_EVENT):
            action = _draft_action(event, kind, setup, player_count, order)
            if action is not None:
                draft.append(action)
                order += 1
    _apply_draft_times(draft)
    talents = [
        _picks_for_slot(slot, chosen[slot], final.get(slot), heroes[slot] if slot < len(heroes) else None)
        for slot in range(player_count)
    ]
    return talents, draft


def _read_stat(event, player_count, chosen, final, gates_loop):
    name = text(event.get("m_eventName"))
    if name == "TalentChosen":
        talent_id = None
        player_id = None
        for key, value in _pairs(event, "m_stringData"):
            if key == "PurchaseName":
                talent_id = text(value)
        for key, value in _pairs(event, "m_intData"):
            if key == "PlayerID" and isinstance(value, int) and not isinstance(value, bool):
                player_id = value
        slot = _slot(player_id, player_count)
        if slot is None or not talent_id:
            return
        chosen[slot].append((talent_id, _seconds(event, gates_loop)))
        return
    if name != "EndOfGameTalentChoices":
        return
    player_id = None
    tiers = {}
    for key, value in _pairs(event, "m_intData"):
        if key == "PlayerID" and isinstance(value, int) and not isinstance(value, bool):
            player_id = value
    for key, value in _pairs(event, "m_stringData"):
        matched = _TIER_CHOICE.match(key or "")
        talent_id = text(value)
        if matched and talent_id:
            tiers[int(matched.group(1))] = talent_id
    slot = _slot(player_id, player_count)
    if slot is not None and tiers:
        final[slot] = tiers


def _picks_for_slot(slot, chosen, final_tiers, hero):
    del slot
    times = {}
    ordered = []
    for talent_id, seconds in chosen:
        times[talent_id] = seconds
        if talent_id not in ordered:
            ordered.append(talent_id)
    if final_tiers:
        pairs = sorted(final_tiers.items())
        source = TIER_OBSERVED
    else:
        pairs = [(index + 1, talent_id) for index, talent_id in enumerate(ordered[:_MAX_TIER])]
        source = TIER_INFERRED
    picks = []
    for tier, talent_id in pairs:
        if not isinstance(tier, int) or tier <= 0 or not talent_id:
            continue
        picks.append(
            {
                "tier": tier,
                "level": tier_level(tier),
                "talent_id": talent_id,
                "talent_name": talent_display_name(talent_id, hero),
                "chosen_at_sec": times.get(talent_id),
                "tier_source": source,
            }
        )
    return picks


def _read_setup(event, setup):
    user_id = event.get("m_userId")
    slot_id = event.get("m_slotId")
    if isinstance(user_id, int) and not isinstance(user_id, bool):
        if isinstance(slot_id, int) and not isinstance(slot_id, bool):
            setup[user_id] = slot_id


def _draft_action(event, kind, setup, player_count, order):
    if kind == _BAN_EVENT:
        team = event.get("m_controllingTeam")
        if isinstance(team, int) and not isinstance(team, bool) and team >= 1:
            team = team - 1
        elif not isinstance(team, int) or isinstance(team, bool):
            team = None
        return {
            "order": order,
            "action": "ban",
            "hero": _hero(event.get("m_hero")),
            "team": team,
            "slot": None,
            "time_sec": None,
            "_loop": event.get("_gameloop"),
        }
    user_id = event.get("m_controllingPlayer") if kind == _PICK_EVENT else event.get("m_newControllingPlayer")
    slot = _user_slot(user_id, setup, player_count)
    return {
        "order": order,
        "action": "pick" if kind == _PICK_EVENT else "swap",
        "hero": _hero(event.get("m_hero")),
        "team": None,
        "slot": slot,
        "time_sec": None,
        "_loop": event.get("_gameloop"),
    }


def _apply_draft_times(draft):
    """Stamp ``time_sec`` only when draft events have distinct game loops.

    Retail tracker events record every pick and ban at loop 0, which is the
    start of the match, not the draft. Using GatesOpen as the origin turned
    that into the same negative number for every action. Distinct loops are
    treated as seconds after the first timed draft action.
    """

    loops = []
    for action in draft:
        loop = action.pop("_loop", None)
        loops.append(loop if isinstance(loop, int) and not isinstance(loop, bool) else None)
    unique = {loop for loop in loops if loop is not None}
    if len(unique) <= 1:
        for action in draft:
            action["time_sec"] = None
        return
    origin = min(unique)
    for action, loop in zip(draft, loops):
        if loop is None:
            action["time_sec"] = None
        else:
            action["time_sec"] = int(round((loop - origin) / _LOOPS_PER_SECOND))


def _user_slot(user_id, setup, player_count):
    if isinstance(user_id, bool) or not isinstance(user_id, int):
        return None
    if user_id in setup:
        slot = setup[user_id]
        if isinstance(slot, int) and 0 <= slot < player_count:
            return slot
    if 0 <= user_id < player_count:
        return user_id
    return _slot(user_id, player_count)


def _hero(value):
    name = text(value)
    if not name or name.upper() == "NONE":
        return None
    return name


def _slot(player_id, player_count):
    if isinstance(player_id, bool) or not isinstance(player_id, int):
        return None
    slot = player_id - 1
    if slot < 0 or slot >= player_count:
        return None
    return slot


def _seconds(event, gates_loop=0):
    loop = event.get("_gameloop")
    if isinstance(loop, bool) or not isinstance(loop, int):
        return None
    origin = gates_loop if isinstance(gates_loop, int) and not isinstance(gates_loop, bool) else 0
    return int(round((loop - origin) / _LOOPS_PER_SECOND))


def _pairs(event, field):
    raw = event.get(field)
    if not isinstance(raw, list):
        return []
    pairs = []
    for item in raw:
        if isinstance(item, dict):
            pairs.append((text(item.get("m_key")), item.get("m_value")))
    return pairs
