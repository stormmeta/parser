"""Filtered game-event decode keeps the rows the spatial blob uses."""

from pathlib import Path

from stormmeta_parser._archive import ReplaySource
from stormmeta_parser.game_stream import SPATIAL_EVENT_NAMES, collect_game_events

REPLAYS = Path(__file__).resolve().parent / "fixtures" / "replays"


def test_needed_events_match_a_full_decode():
    paths = sorted(REPLAYS.glob("*.stormreplay"))
    assert paths
    for path in paths:
        with ReplaySource(path) as replay:
            full = collect_game_events(replay.game_events(), (), 10)
            needed = collect_game_events(
                replay.game_events(only=SPATIAL_EVENT_NAMES),
                (),
                10,
            )
        assert needed == full
