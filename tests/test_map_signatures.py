"""Catalog integrity and audit-only map inference.

Parser output is not under test here except to show this step does not emit
``inferred``. Committed replays are the public fixtures already in the tree.
"""

import json
import subprocess
import sys
from pathlib import Path

from stormmeta_parser.map_signatures import (
    SIGNATURES,
    audit_observation,
    audit_parsed,
    audit_replay,
    catalog_ids,
    infer_map,
)
from stormmeta_parser.parse import parse_replay

REPLAY_DIR = Path(__file__).resolve().parent / "fixtures" / "replays"

# Maps with no proven unique marker. Adding one fails until this number changes.
NOT_INFERABLE = 18


def test_every_catalog_id_has_one_signature():
    ids = catalog_ids()
    assert len(ids) == 35
    found = [entry.map_id for entry in SIGNATURES]
    assert found == list(ids)
    assert len(found) == len(set(found))


def test_inferable_entries_have_markers_and_the_rest_have_reasons():
    for entry in SIGNATURES:
        for marker in entry.markers:
            assert marker.startswith(("stat:", "unit:"))
            assert marker != "stat:EndOfGameRegenMasterStacks"
        if entry.inferable:
            assert entry.markers
            assert entry.reason == ""
        else:
            assert entry.reason.strip()


def test_no_marker_is_shared_by_two_inferable_entries():
    seen = {}
    for entry in SIGNATURES:
        if not entry.inferable:
            continue
        for marker in entry.markers:
            assert marker not in seen, marker
            seen[marker] = entry.map_id


def test_no_two_inferable_entries_share_size_and_markers():
    seen = set()
    for entry in SIGNATURES:
        if not entry.inferable:
            continue
        key = (entry.map_size, entry.markers)
        assert key not in seen
        seen.add(key)


def test_each_inferable_entry_matches_its_own_markers():
    for entry in SIGNATURES:
        if not entry.inferable:
            continue
        assert infer_map(entry.map_size, entry.markers) is entry
        for marker in entry.markers:
            assert infer_map(entry.map_size, {marker}).map_id == entry.map_id
            assert infer_map(None, {marker}).map_id == entry.map_id
        assert infer_map((0, 0), entry.markers) is None


def test_inferable_false_count_is_pinned():
    assert sum(1 for entry in SIGNATURES if not entry.inferable) == NOT_INFERABLE


def test_infer_map_returns_none_unless_one_entry_matches():
    assert infer_map(None, ()) is None
    assert infer_map((256, 216), {"stat:EndOfGameRegenMasterStacks"}) is None
    assert infer_map((1, 1), {"stat:TributeCollected"}) is None
    both = {"stat:TributeCollected", "stat:Altar Captured"}
    assert infer_map((256, 216), both) is None
    assert infer_map(None, both) is None
    cursed = infer_map({"x": 256, "y": 216}, ["stat:TributeCollected"])
    assert cursed.map_id == "CursedHollow"


def test_audit_reports_resolve_and_infer_without_new_output_fields():
    report = audit_observation(
        "Not A Real Battleground",
        "CursedHollow",
        (256, 216),
        {"stat:TributeCollected"},
    )
    assert report["resolve_map"]["map_resolution"] == "ambiguous"
    assert report["resolve_map"]["map"] is None
    assert report["infer_map"] == "CursedHollow"
    assert report["infer_name"] == "Cursed Hollow"
    assert report["disagreement"] is False
    assert report["matched_markers"] == ["stat:TributeCollected"]
    assert "map_inferred_from" not in report
    assert "inferred" not in report["resolve_map"].values()


def test_stored_row_uses_events_mapSize():
    """Stored matches keep the size at events.mapSize. Ignoring it leaves size unknown."""

    payload = {
        "map_name": "Cursed Hollow",
        "map_id": "CursedHollow",
        "events": {
            "mapSize": {"x": 1, "y": 1},
            "objectives": [{"name": "TributeCollected"}],
        },
    }
    report = audit_parsed(payload)
    assert report["map_size"] == [1, 1]
    assert report["infer_map"] is None

    matching = {
        "map_name": "Cursed Hollow",
        "map_id": "CursedHollow",
        "events": {
            "mapSize": {"x": 256, "y": 216},
            "map_size": {"x": 1, "y": 1},
            "objectives": [{"name": "TributeCollected"}],
        },
    }
    preferred = audit_parsed(matching)
    assert preferred["map_size"] == [256, 216]
    assert preferred["infer_map"] == "CursedHollow"


def test_stored_parse_without_players_audits():
    payload = {
        "map_localized": "Cursed Hollow",
        "map_token": "CursedHollow",
        "events": {
            "map_size": {"x": 256, "y": 216},
            "objectives": [
                {"name": "TributeCollected"},
                {"name": "EndOfGameRegenMasterStacks"},
            ],
        },
    }
    report = audit_parsed(payload)
    assert report["resolve_map"]["map_resolution"] == "verified"
    assert report["resolve_map"]["map_id"] == "CursedHollow"
    assert report["infer_map"] == "CursedHollow"
    assert report["disagreement"] is False
    assert "players" not in report


def test_parse_output_is_unchanged():
    path = next(REPLAY_DIR.glob("*.stormreplay"))
    parsed = parse_replay(path, game_events="off")
    assert parsed["map_resolution"] in {"verified", "unknown", "ambiguous", "conflict"}
    assert parsed["map_resolution"] != "inferred"
    assert "map_inferred_from" not in parsed
    assert "infer_map" not in parsed


def test_committed_fixtures_infer_the_verified_map_or_nothing():
    paths = sorted(REPLAY_DIR.glob("*.stormreplay"))
    assert len(paths) == 10
    for path in paths:
        report = audit_replay(path)
        resolved = report["resolve_map"]
        inferred = report["infer_map"]
        assert resolved["map_resolution"] == "verified"
        assert inferred is None or inferred == resolved["map_id"]
        assert report["disagreement"] is False
        # Each committed replay carries the stat marker for its map.
        assert inferred == resolved["map_id"]
        assert "players" not in report
        assert "toon" not in json.dumps(report)


def test_audit_cli_on_a_stored_parse(tmp_path):
    payload = {
        "map": "Towers of Doom",
        "map_id": "TowersOfDoom",
        "events": {
            "map_size": {"x": 256, "y": 216},
            "objectives": [{"name": "Altar Captured"}],
        },
    }
    path = tmp_path / "match.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "stormmeta_parser.map_signatures", "audit", str(path)],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    reports = json.loads(proc.stdout)
    assert reports[0]["file"] == "match.json"
    assert reports[0]["infer_map"] == "TowersOfDoom"
    assert reports[0]["resolve_map"]["map_resolution"] == "verified"
    assert reports[0]["disagreement"] is False
    assert str(tmp_path) not in proc.stdout
