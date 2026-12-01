"""Timelines, the spatial blob, and protocol-fallback streams."""

import json
from pathlib import Path

from stormmeta_parser import parse_replay
from stormmeta_parser._archive import ReplaySource
from stormmeta_parser.profile import apply_identity, english_hero_name
from stormmeta_parser.talents import talent_display_name

FIXTURES = Path(__file__).resolve().parent / "fixtures"
REPLAY_DIR = FIXTURES / "replays"
CATALOG = json.loads((FIXTURES / "results.json").read_text(encoding="utf-8"))
# Haunted Mines stands in for the server-only Hanamura replay: the protocol
# map size is 0, the parsed map is 256, and the gates open at loop 610.
_HAUNTED = REPLAY_DIR / "8a082bfc1f61fd978704d7db4d436e289ad1b84a2501be6df3f1843c2ca2612c.stormreplay"
# Approved public fixtures are fallback builds 98025 and 98348. Build 97039
# existed only on the server-only Silver City replay.
FALLBACK_BUILDS = {98025, 98348}


def test_chinese_display_name_uses_the_hero_id_not_the_letters():
    assert english_hero_name("希尔瓦娜斯", "Sylv", "Sylvanas") == "Sylvanas"
    assert english_hero_name("Abathur", "Abat", "Abathur") == "Abathur"
    assert english_hero_name("Kael'thas", "Kael", "Kaelthas") == "Kael'thas"
    assert talent_display_name("SylvanasUnrelentingTorment", "希尔瓦娜斯") == "Unrelenting Torment"


def test_haunted_mines_clock_map_size_and_scoreboard():
    parsed = parse_replay(_HAUNTED)
    spatial = parsed["spatial"]
    assert spatial["gatesOpenLoop"] == 610
    assert spatial["mapSize"] == {"x": 256, "y": 256}
    with ReplaySource(_HAUNTED) as replay:
        description = replay.initdata()["m_syncLobbyState"]["m_gameDescription"]
        assert description["m_mapSizeX"] == 0 or description["m_mapSizeX"] > 100000
    assert parsed["events"]["map_size"]["x"] == 256
    player = parsed["players"][0]
    assert player["talents"][0]["chosen_at_sec"] == 0
    assert player["talents"][0]["pick_latency_sec"] == 35
    assert len(player["extras"]["scoreboard"]) >= 130
    assert "Takedowns" in player["extras"]["scoreboard"]
    assert player["extras"]["bans"]
    assert player["extras"]["has_boost"] is False
    assert parsed["events"]["first_blood"]["killer_slot"] is not None
    assert parsed["events"]["xp_samples"]
    assert all("text" not in row for row in parsed["events"]["chat"])
    assert any(row.get("text") for row in spatial["chat"])
    assert spatial["commands"]
    assert spatial["camera"]
    assert spatial["paths"]
    assert isinstance(spatial["pathMedianError"], (int, float))
    assert {row["name"] for row in spatial["statEvents"]} >= {
        "LevelUp",
        "PlayerDeath",
        "PeriodicXPBreakdown",
        "GatesOpen",
        "GameStart",
    }


def test_fallback_builds_decode_tracker_game_and_message_streams():
    seen = set()
    paths = []
    for case in CATALOG["replays"]:
        if case["build"] in FALLBACK_BUILDS and case["build"] not in seen:
            paths.append(REPLAY_DIR / case["file"])
            seen.add(case["build"])
    assert seen == FALLBACK_BUILDS
    for path in paths:
        parsed = parse_replay(path)
        assert parsed["protocol_fallback"] is True
        assert parsed["protocol_used"] == CATALOG["latest_protocol"]
        spatial = parsed["spatial"]
        assert spatial["statEvents"]
        assert spatial["unitEvents"]
        assert spatial["commands"]
        assert spatial["mapSize"]["x"] not in (None, 0)
        assert isinstance(spatial["gatesOpenLoop"], int) and spatial["gatesOpenLoop"] > 0


def test_queued_hero_attribute_can_differ_from_the_spawned_hero():
    """ARAM can leave attribute 4002 on the hero the player queued as.

    Silver City was that replay (Azmodan spawned, attribute Illidan). No
    approved fixture does this, so the lobby here is made up.
    """

    players = [{"slot": 0, "hero": "Azmodan", "toon": {"region": 1}}]
    attributes = {"scopes": {1: {4002: [{"value": "Illi"}]}}}
    initdata = {
        "m_syncLobbyState": {
            "m_lobbyState": {
                "m_slots": [
                    {
                        "m_workingSetSlotId": 0,
                        "m_hero": "Illidan",
                        "m_userId": 0,
                        "m_hasActiveBoost": False,
                    }
                ]
            },
            "m_userInitialData": [{}],
        }
    }
    apply_identity(players, attributes, initdata)
    assert players[0]["hero"] == "Azmodan"
    assert players[0]["hero_id"] == "Azmo"
    assert players[0]["extras"]["attribute_hero_id"] == "Illi"
    assert players[0]["extras"]["hero_link"] == "Illidan"
