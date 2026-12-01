"""Replay fixtures compared with tests/fixtures/results.json."""

import json
from pathlib import Path

import pytest

from stormmeta_parser import fingerprint, fingerprint_from_values, parse_replay
from stormmeta_parser.parse import EXTRA_STAT_KEYS, GAME_MODES, STAT_KEYS, mode_is_confirmed

FIXTURES = Path(__file__).resolve().parent / "fixtures"
REPLAY_DIR = FIXTURES / "replays"
CATALOG = json.loads((FIXTURES / "results.json").read_text(encoding="utf-8"))
REPLAY_CASES = CATALOG["replays"]
_MAP_IDS = {
    "Battlefield of Eternity": "BattlefieldOfEternity",
    "Blackheart's Bay": "BlackheartsBay",
    "Cursed Hollow": "CursedHollow",
    "Dragon Shire": "DragonShire",
    "Haunted Mines": "HauntedMines",
    "Infernal Shrines": "Shrines",
    "Tomb of the Spider Queen": "Crypts",
    "Towers of Doom": "TowersOfDoom",
}


def _case_id(expected):
    return expected["file"][:12]


def test_fixture_count():
    files = {path.name for path in REPLAY_DIR.glob("*.stormreplay")}
    assert len(REPLAY_CASES) == 10
    assert files == {case["file"] for case in REPLAY_CASES}


def test_game_mode_table():
    assert GAME_MODES == {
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
    assert mode_is_confirmed("Quick Match", "stan") is True
    assert mode_is_confirmed("Storm League", "drft") is True
    assert mode_is_confirmed("Quick Match", "drft") is False
    assert mode_is_confirmed("Storm League", "stan") is False
    assert mode_is_confirmed("Versus AI", "stan") is False
    assert mode_is_confirmed("Custom/unknown", None) is False


def test_fingerprint_matches_uploader_guid():
    assert fingerprint_from_values([20, 1], 7) == "aa534e4e-0208-bc47-31d0-eb4e7aeb07a0"


@pytest.mark.parametrize("expected", REPLAY_CASES, ids=_case_id)
def test_fingerprint_formula_matches_fixture(expected):
    ids = [player["toon"]["id"] for player in expected["players"]]
    assert fingerprint_from_values(ids, expected["random_value"]) == expected["fingerprint"]


@pytest.mark.parametrize("expected", REPLAY_CASES, ids=_case_id)
def test_parse_replay_matches_fixture(expected):
    path = REPLAY_DIR / expected["file"]
    parsed = parse_replay(path)

    assert parsed["file"] == expected["file"]
    assert parsed["map"] == expected["map"]
    assert parsed["map_localized"] == expected["map"]
    assert parsed["map_id"] == _MAP_IDS[expected["map"]]
    assert parsed["date_utc"] == expected["date_utc"]
    assert parsed["build"] == expected["build"]
    assert parsed["version"] == expected["version"]
    assert parsed["game_mode"] == expected["game_mode"]
    assert parsed["amm_id"] == expected["amm_id"]
    assert parsed["max_users"] == 10
    assert parsed["draft_attr_4010"] == expected["draft_attr_4010"]
    assert parsed["duration_s"] == expected["length_s"]
    assert parsed["winner_team"] == expected["winner_team"]
    assert parsed["fingerprint"] == expected["fingerprint"]
    assert parsed["mode_confirmed"] is True
    if parsed["game_mode"] == "Quick Match":
        assert parsed["draft_attr_4010"] == "stan"
    elif parsed["game_mode"] == "Storm League":
        assert parsed["draft_attr_4010"] == "drft"

    if expected["protocol_exists"]:
        assert parsed["protocol_fallback"] is False
        assert parsed["protocol_used"] == expected["build"]
    else:
        assert parsed["protocol_fallback"] is True
        assert parsed["protocol_used"] == CATALOG["latest_protocol"]

    assert len(parsed["players"]) == len(expected["players"])
    for got, exp in zip(parsed["players"], expected["players"]):
        assert got["slot"] == exp["slot"]
        assert got["name"] == exp["name"]
        assert got["hero"] == exp["hero"]
        assert got["team"] == exp["team"]
        assert got["result_code"] == exp["result"]
        assert got["result"] == {1: "win", 2: "loss"}.get(exp["result"], "unknown")
        assert got["toon"]["id"] == exp["toon"]["id"]
        assert got["toon"] == exp["toon"]
        assert got["handle"] == exp["handle"]
        stats = got["stats"]
        assert set(stats) <= set(STAT_KEYS) | set(EXTRA_STAT_KEYS)
        for key in STAT_KEYS:
            assert stats.get(key) == exp["stats"].get(key)


def test_fast_fingerprints_match_and_are_unique():
    digests = []
    for expected in REPLAY_CASES:
        digest = fingerprint(REPLAY_DIR / expected["file"])
        assert digest == expected["fingerprint"]
        digests.append(digest)
    assert len(digests) == len(set(digests)) == 10


def test_include_stats_false_omits_stats():
    expected = REPLAY_CASES[0]
    parsed = parse_replay(REPLAY_DIR / expected["file"], include_stats=False)
    assert parsed["fingerprint"] == expected["fingerprint"]
    assert parsed["map"] == expected["map"]
    assert parsed["map_localized"] == expected["map"]
    assert parsed["map_id"] == _MAP_IDS[expected["map"]]
    assert parsed["players"]
    assert all("stats" not in player for player in parsed["players"])


def _hero_level_attributes(*values):
    """Attribute 4008 on player scopes 1..n, shaped like replay.attributes."""
    return {"scopes": {index + 1: {4008: [{"value": value}]} for index, value in enumerate(values)}}


def test_account_hero_level_reads_padded_digits():
    from stormmeta_parser.parse import _account_hero_levels

    attributes = _hero_level_attributes(b"  42", "1234", b"   0", "-3")
    assert _account_hero_levels(attributes, 5) == [42, 1234, 0, -3, None]


@pytest.mark.parametrize("value", [b"--5", "--5", "\u00b2", b"\xc2\xb2", "4 2", "+7", "", b"\xff\xff"])
def test_malformed_account_hero_level_is_none_not_a_crash(value):
    from stormmeta_parser.parse import _account_hero_levels

    assert _account_hero_levels(_hero_level_attributes(value, "17"), 2) == [None, 17]
