"""Talent picks, draft, battletags, and unsupported-build failures."""

import pytest

from stormmeta_parser import UnsupportedBuildError, parse_replay
from stormmeta_parser._archive import ReplaySource
from stormmeta_parser.parse import _winner_team
from stormmeta_parser.talents import talent_display_name, tier_level

from test_parse import REPLAY_CASES, REPLAY_DIR

_TIER_LEVEL = {1: 1, 2: 4, 3: 7, 4: 10, 5: 13, 6: 16, 7: 20}
# Battlefield of Eternity, the same public replay the server talents test used.
_BOE = "096b2f244a96c5a5001fcc8e47a973361804d98ace3a1d740ea0e7656dd08787.stormreplay"
# Haunted Mines. Storm League with a draft, a party, and a bogus protocol map size.
_HAUNTED = "8a082bfc1f61fd978704d7db4d436e289ad1b84a2501be6df3f1843c2ca2612c.stormreplay"


def test_unknown_talent_ids_stay_readable():
    assert talent_display_name("AbathurReinforcedCarapace", "Abathur") == "Reinforced Carapace"
    assert talent_display_name("NotARealTalent", "Abathur") == "Not A Real Talent"
    assert tier_level(4) == 10
    assert tier_level(9) is None


def test_storm_league_talents_draft_party_and_battletags():
    parsed = parse_replay(REPLAY_DIR / _HAUNTED)
    assert parsed["protocol_fallback"] is True
    assert parsed["winner_team"] == 0
    assert parsed["draft"]
    bans = [action for action in parsed["draft"] if action["action"] == "ban" and action["hero"]]
    assert {action["hero"] for action in bans} == {
        "Crusader",
        "FaerieDragon",
        "Garrosh",
        "L90ETC",
        "NexusHunter",
        "Stitches",
    }
    assert all(action["team"] in (0, 1) for action in bans)

    abathur = next(player for player in parsed["players"] if player["hero"] == "Abathur")
    assert abathur["account_hero_level"] == 4
    assert abathur["party"] == 1
    assert abathur["stats"]["StructureDamage"] is not None
    assert abathur["stats"]["SelfHealing"] is not None
    _assert_talent_build(abathur["talents"], hero="Abathur")
    assert any(pick["talent_name"] == "Envenomed Nest" for pick in abathur["talents"])
    assert any(pick["talent_name"] == "Ultimate Evolution" for pick in abathur["talents"])

    parties = {}
    for player in parsed["players"]:
        assert player["battletag"] and "#" in player["battletag"]
        assert isinstance(player["account_hero_level"], int)
        _assert_talent_build(player["talents"], hero=player["hero"])
        if player["party"] is not None:
            parties.setdefault(player["party"], []).append(player["slot"])
    assert parties == {1: [1, 2]}


def test_public_fixtures_cover_several_modes_and_builds():
    """Approved public replays cover Storm League and Quick Match on two builds.

    ARAM and Versus AI were covered by server-only replays that are not part
    of this fixture set.
    """

    seen_modes = set()
    seen_builds = set()
    for expected in REPLAY_CASES:
        path = REPLAY_DIR / expected["file"]
        parsed = parse_replay(path)
        assert parsed["game_mode"] == expected["game_mode"]
        assert parsed["map"]
        assert parsed["players"]
        seen_modes.add(parsed["game_mode"])
        seen_builds.add(parsed["build"])
        humans = [player for player in parsed["players"] if not str(player["name"]).startswith("Player ")]
        assert humans
        for player in humans:
            assert player["battletag"] and "#" in player["battletag"]
            assert player["talents"], player["slot"]
            _assert_talent_build(player["talents"], hero=player["hero"])
    assert seen_modes >= {"Storm League", "Quick Match"}
    assert seen_builds >= {98025, 98348}


def test_quick_match_has_no_draft_and_unrecorded_result_has_no_winner():
    quick = next(case for case in REPLAY_CASES if case["game_mode"] == "Quick Match")
    parsed = parse_replay(REPLAY_DIR / quick["file"])
    assert parsed["draft"] == []
    assert parsed["winner_team"] in (0, 1)

    # Silver City was an ARAM whose players had no recorded result. No approved
    # replay is that case, so the winner rule is checked on made-up rows.
    assert _winner_team([{"result_code": 0, "team": 0}, {"result_code": 0, "team": 1}]) is None
    assert _winner_team([{"result_code": 1, "team": 1}, {"result_code": 2, "team": 0}]) == 1


def test_include_stats_false_skips_tracker_fields():
    full = parse_replay(REPLAY_DIR / _HAUNTED, game_events="off")
    parsed = parse_replay(REPLAY_DIR / _HAUNTED, include_stats=False)
    assert parsed["draft"] == []
    assert parsed["players"][0]["talents"] == []
    assert "stats" not in parsed["players"][0]
    assert parsed["players"][0]["battletag"] == full["players"][0]["battletag"]
    assert parsed["players"][0]["account_hero_level"] == full["players"][0]["account_hero_level"] == 12


def test_protocol_fallback_decode_error_names_the_build(monkeypatch):
    expected = next(case for case in REPLAY_CASES if not case["protocol_exists"])
    path = REPLAY_DIR / expected["file"]

    def broken(self):
        raise ValueError("protocol mismatch")

    monkeypatch.setattr(ReplaySource, "details", broken)
    with pytest.raises(UnsupportedBuildError) as caught:
        parse_replay(path)
    assert str(caught.value) == "unsupported game build %s" % expected["build"]
    assert caught.value.build == expected["build"]


def test_known_protocol_decode_error_is_not_relabeled(monkeypatch):
    """A matching protocol keeps the original decode error.

    Every approved public fixture falls back to the newest protocol, so the
    opener is told this build's protocol exists before details() fails.
    """

    def broken(self):
        raise ValueError("corrupt details")

    real_select = ReplaySource._select_protocol

    def select_known(self):
        real_select(self)
        self.protocol_fallback = False

    monkeypatch.setattr(ReplaySource, "details", broken)
    monkeypatch.setattr(ReplaySource, "_select_protocol", select_known)
    with pytest.raises(ValueError, match="corrupt details"):
        parse_replay(REPLAY_DIR / _BOE)


def _assert_talent_build(picks, hero):
    tiers = []
    for pick in picks:
        assert pick["talent_id"]
        assert pick["talent_name"]
        assert pick["talent_name"] != pick["talent_id"]
        assert "  " not in pick["talent_name"]
        assert isinstance(pick["tier"], int) and 1 <= pick["tier"] <= 7
        assert pick["level"] == _TIER_LEVEL[pick["tier"]]
        if pick["chosen_at_sec"] is not None:
            # Negative times are before GatesOpen, which is in-game 0:00.
            assert isinstance(pick["chosen_at_sec"], int)
            assert pick["chosen_at_sec"] >= -180
        tiers.append(pick["tier"])
    assert tiers == sorted(tiers)
    assert len(tiers) == len(set(tiers))
    assert hero


def test_scoreboard_tiers_are_observed_and_order_tiers_are_inferred():
    """``tier_source`` follows where the tier came from, not the decoder fallback."""

    for case in REPLAY_CASES:
        parsed = parse_replay(REPLAY_DIR / case["file"], game_events="off")
        assert parsed["protocol_fallback"] is True
        for player in parsed["players"]:
            assert player["talents"]
            assert {pick["tier_source"] for pick in player["talents"]} == {"observed"}
            if case["file"] == _BOE:
                assert [pick["tier"] for pick in player["talents"]] == [1, 2, 3, 4, 5, 6, 7]


def test_order_fallback_is_inferred_and_scoreboard_wins_when_present():
    from stormmeta_parser.events import _picks_for_slot

    chosen = [("HeroTalentA", 10), ("HeroTalentB", 200), ("HeroTalentA", 210)]
    inferred = _picks_for_slot(0, chosen, None, "Hero")
    assert [(pick["tier"], pick["talent_id"], pick["tier_source"]) for pick in inferred] == [
        (1, "HeroTalentA", "inferred"),
        (2, "HeroTalentB", "inferred"),
    ]
    observed = _picks_for_slot(0, chosen, {2: "HeroTalentB", 1: "HeroTalentA"}, "Hero")
    assert [(pick["tier"], pick["tier_source"]) for pick in observed] == [
        (1, "observed"),
        (2, "observed"),
    ]


def test_game_build_is_the_header_build_and_base_build_stays_build():
    for case in REPLAY_CASES:
        path = REPLAY_DIR / case["file"]
        parsed = parse_replay(path, include_stats=False)
        with ReplaySource(path) as replay:
            version = replay.header["m_version"]
        assert parsed["build"] == version["m_baseBuild"] == case["build"]
        assert parsed["game_build"] == version["m_build"]
        assert isinstance(parsed["game_build"], int)
