"""Draft pick timing from tracker events.

Retail replays stamp every pick and ban at game loop 0, so those events do
not say when during the draft the action happened. Tests use made-up
tracker events and the approved public fixtures.
"""

from stormmeta_parser.events import extract_tracker
from stormmeta_parser.parse import parse_replay

from test_parse import REPLAY_CASES, REPLAY_DIR

_BAN = "NNet.Replay.Tracker.SHeroBannedEvent"
_PICK = "NNet.Replay.Tracker.SHeroPickedEvent"
_SWAP = "NNet.Replay.Tracker.SHeroSwappedEvent"
_STAT = "NNet.Replay.Tracker.SStatGameEvent"

_GATES_LOOP = 610


def _ban(hero, team, loop):
    return {
        "_event": _BAN,
        "_gameloop": loop,
        "m_hero": hero,
        "m_controllingTeam": team,
    }


def _pick(hero, player, loop):
    return {
        "_event": _PICK,
        "_gameloop": loop,
        "m_hero": hero,
        "m_controllingPlayer": player,
    }


def _swap(hero, player, loop):
    return {
        "_event": _SWAP,
        "_gameloop": loop,
        "m_hero": hero,
        "m_newControllingPlayer": player,
    }


def _talent_chosen(player_id, talent_id, loop):
    return {
        "_event": _STAT,
        "_gameloop": loop,
        "m_eventName": "TalentChosen",
        "m_intData": [{"m_key": "PlayerID", "m_value": player_id}],
        "m_stringData": [{"m_key": "PurchaseName", "m_value": talent_id}],
    }


def test_retail_draft_events_at_loop_zero_have_no_time():
    """A shared loop 0 is the match start, not a pick clock."""

    events = [
        _ban("HeroOne", 1, 0),
        _ban("HeroTwo", 2, 0),
        _pick("HeroThree", 0, 0),
        _pick("HeroFour", 1, 0),
        _swap("HeroThree", 1, 0),
    ]
    _talents, draft = extract_tracker(events, player_count=2, heroes=["HeroThree", "HeroFour"], gates_loop=_GATES_LOOP)
    assert [action["action"] for action in draft] == ["ban", "ban", "pick", "pick", "swap"]
    assert [action["hero"] for action in draft] == [
        "HeroOne",
        "HeroTwo",
        "HeroThree",
        "HeroFour",
        "HeroThree",
    ]
    assert all(action["time_sec"] is None for action in draft)
    assert all("_loop" not in action for action in draft)


def test_same_nonzero_loop_is_also_not_a_pick_clock():
    events = [_ban("HeroOne", 1, 16), _pick("HeroTwo", 0, 16)]
    _talents, draft = extract_tracker(events, player_count=1, heroes=["HeroTwo"], gates_loop=_GATES_LOOP)
    assert all(action["time_sec"] is None for action in draft)


def test_distinct_draft_loops_are_seconds_from_the_first_action():
    events = [
        _ban("HeroOne", 1, 16),
        _ban("HeroTwo", 2, 48),
        _pick("HeroThree", 0, 80),
        _pick("HeroFour", 1, 112),
    ]
    _talents, draft = extract_tracker(events, player_count=2, heroes=["HeroThree", "HeroFour"], gates_loop=_GATES_LOOP)
    assert [action["time_sec"] for action in draft] == [0, 2, 4, 6]
    assert all("_loop" not in action for action in draft)


def test_talent_times_stay_relative_to_gates_open():
    events = [
        _ban("HeroOne", 1, 0),
        _pick("HeroThree", 0, 0),
        _talent_chosen(1, "PlaceholderTalent", _GATES_LOOP + 160),
    ]
    talents, draft = extract_tracker(events, player_count=1, heroes=["HeroThree"], gates_loop=_GATES_LOOP)
    assert draft[0]["time_sec"] is None
    assert talents[0][0]["talent_id"] == "PlaceholderTalent"
    assert talents[0][0]["chosen_at_sec"] == 10
    assert talents[0][0]["tier_source"] == "inferred"


def test_fixture_storm_league_drafts_have_no_pick_clock():
    paths = [REPLAY_DIR / case["file"] for case in REPLAY_CASES if case["game_mode"] == "Storm League"]
    seen = 0
    for path in paths:
        parsed = parse_replay(path)
        assert parsed["draft"]
        seen += 1
        assert all(action["time_sec"] is None for action in parsed["draft"]), path.name
        assert [action["order"] for action in parsed["draft"]] == list(range(len(parsed["draft"])))
    assert seen >= 2
