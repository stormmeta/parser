"""Catalog integrity and inferred map output.

Committed replays are the public fixtures already in the tree. Those
fixtures resolve to ``verified``, so their parse output does not gain
``inferred``.
"""

import json
import subprocess
import sys
from pathlib import Path

from stormmeta_parser.map_signatures import (
    SIGNATURES,
    apply_inferred_map,
    audit_observation,
    audit_parsed,
    audit_replay,
    catalog_ids,
    detail_observation,
    infer_map,
)
from stormmeta_parser.maps import map_fields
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


def test_unknown_with_one_signature_is_inferred():
    fields = map_fields("Not A Map", "CustomMap")
    assert fields["map_resolution"] == "unknown"
    got = apply_inferred_map(
        fields,
        (256, 216),
        {"stat:TributeCollected", "stat:EndOfGameRegenMasterStacks", "unit:NotAMarker"},
    )
    assert got is not fields
    assert fields["map_resolution"] == "unknown"
    assert got["map"] == "Cursed Hollow"
    assert got["map_id"] == "CursedHollow"
    assert got["map_resolution"] == "inferred"
    assert got["map_localized"] == "Not A Map"
    assert got["map_token"] == "CustomMap"
    assert got["map_inferred_from"] == ["size:256x216", "stat:TributeCollected"]


def test_unknown_with_a_unit_marker_is_inferred():
    fields = map_fields("Not A Map", None)
    got = apply_inferred_map(fields, {"x": 256, "y": 232}, ["unit:Boat", "unit:NotAMarker"])
    assert got["map"] == "Blackheart's Revenge"
    assert got["map_id"] == "DockEscort"
    assert got["map_resolution"] == "inferred"
    assert got["map_localized"] == "Not A Map"
    assert got["map_token"] is None
    assert got["map_inferred_from"] == ["size:256x232", "unit:Boat"]


def test_ambiguous_with_one_signature_is_inferred():
    fields = map_fields("Not A Real Battleground", "CursedHollow")
    assert fields["map"] is None
    assert fields["map_resolution"] == "ambiguous"
    got = apply_inferred_map(
        fields,
        {"x": 256, "y": 216},
        ["stat:RavenCurseActivated", "stat:TributeCollected"],
    )
    assert got["map"] == "Cursed Hollow"
    assert got["map_id"] == "CursedHollow"
    assert got["map_resolution"] == "inferred"
    assert got["map_localized"] == "Not A Real Battleground"
    assert got["map_token"] == "CursedHollow"
    assert got["map_inferred_from"] == [
        "size:256x216",
        "stat:RavenCurseActivated",
        "stat:TributeCollected",
    ]


def test_unknown_size_infers_from_the_marker_alone():
    fields = map_fields("Not A Map", None)
    got = apply_inferred_map(fields, None, {"stat:TributeCollected"})
    assert got["map_resolution"] == "inferred"
    assert got["map_id"] == "CursedHollow"
    assert got["map_inferred_from"] == ["stat:TributeCollected"]


def test_verified_and_conflict_are_not_overridden():
    verified = map_fields("Infernal Shrines", "Shrines")
    assert verified["map_resolution"] == "verified"
    got = apply_inferred_map(verified, (256, 216), {"stat:TributeCollected"})
    assert got is verified
    assert got["map"] == "Infernal Shrines"
    assert got["map_id"] == "Shrines"
    assert "map_inferred_from" not in got

    conflict = map_fields("Alterac Pass", "Shrines")
    assert conflict["map_resolution"] == "conflict"
    got = apply_inferred_map(
        conflict,
        (248, 208),
        {"stat:Infernal Shrine Captured", "stat:Punisher Killed"},
    )
    assert got is conflict
    assert got["map"] is None
    assert got["map_id"] is None
    assert got["map_resolution"] == "conflict"
    assert "map_inferred_from" not in got


def test_no_signature_match_leaves_the_result_unchanged():
    unknown = map_fields("Not A Map", "CustomMap")
    assert apply_inferred_map(unknown, (256, 216), ()) is unknown
    assert apply_inferred_map(unknown, (256, 216), {"stat:EndOfGameRegenMasterStacks"}) is unknown
    assert apply_inferred_map(unknown, (1, 1), {"stat:TributeCollected"}) is unknown
    both = {"stat:TributeCollected", "stat:Altar Captured"}
    assert apply_inferred_map(unknown, None, both) is unknown
    assert unknown["map"] == "Not A Map"
    assert unknown["map_id"] == "CustomMap"
    assert unknown["map_resolution"] == "unknown"
    assert "map_inferred_from" not in unknown

    ambiguous = map_fields("Not A Real Battleground", "CursedHollow")
    assert apply_inferred_map(ambiguous, (256, 216), ()) is ambiguous
    assert ambiguous["map"] is None
    assert ambiguous["map_id"] is None
    assert ambiguous["map_resolution"] == "ambiguous"
    assert "map_inferred_from" not in ambiguous


def test_detail_observation_reads_the_digest_shape():
    events = {
        "map_size": {"x": 256, "y": 216},
        "objectives": [
            {"name": "TributeCollected"},
            {"name": "EndOfGameRegenMasterStacks"},
        ],
    }
    spatial = {"unitEvents": [{"type": "SoulEater"}, {"type": ""}]}
    size, markers = detail_observation(events, spatial)
    assert size == {"x": 256, "y": 216}
    assert markers == {
        "stat:TributeCollected",
        "stat:EndOfGameRegenMasterStacks",
        "unit:SoulEater",
    }
    assert detail_observation({"streams": {}}, None) == (None, frozenset())


def test_committed_fixtures_do_not_emit_inferred():
    paths = sorted(REPLAY_DIR.glob("*.stormreplay"))
    assert len(paths) == 10
    for path in paths:
        parsed = parse_replay(path, game_events="off")
        assert parsed["map_resolution"] == "verified"
        assert "map_inferred_from" not in parsed
        assert "infer_map" not in parsed


def _cursed_hollow_replay():
    catalog = json.loads((REPLAY_DIR.parent / "results.json").read_text(encoding="utf-8"))
    case = next(item for item in catalog["replays"] if item["map"] == "Cursed Hollow")
    return REPLAY_DIR / case["file"]


def test_parse_infers_when_resolve_map_is_unknown_or_ambiguous(monkeypatch):
    from stormmeta_parser import maps

    path = _cursed_hollow_replay()
    baseline = parse_replay(path, game_events="off")
    assert baseline["map_resolution"] == "verified"
    assert baseline["map_id"] == "CursedHollow"
    assert "map_inferred_from" not in baseline

    real = maps.map_fields

    def as_resolution(resolution):
        def fake(title, token):
            fields = real(title, token)
            if resolution == "unknown":
                return {
                    **fields,
                    "map": fields["map_localized"],
                    "map_id": fields["map_token"],
                    "map_resolution": "unknown",
                }
            return {**fields, "map": None, "map_id": None, "map_resolution": resolution}

        return fake

    monkeypatch.setattr(maps, "map_fields", as_resolution("unknown"))
    unknown = parse_replay(path, game_events="off")
    assert unknown["map"] == "Cursed Hollow"
    assert unknown["map_id"] == "CursedHollow"
    assert unknown["map_resolution"] == "inferred"
    assert unknown["map_localized"] == baseline["map_localized"]
    assert unknown["map_token"] == baseline["map_token"]
    assert unknown["map_inferred_from"] == sorted(unknown["map_inferred_from"])
    assert "size:256x216" in unknown["map_inferred_from"]
    assert "stat:TributeCollected" in unknown["map_inferred_from"]
    assert "stat:EndOfGameRegenMasterStacks" not in unknown["map_inferred_from"]

    monkeypatch.setattr(maps, "map_fields", as_resolution("ambiguous"))
    ambiguous = parse_replay(path, game_events="off")
    assert ambiguous["map_resolution"] == "inferred"
    assert ambiguous["map_id"] == "CursedHollow"
    assert ambiguous["map"] == "Cursed Hollow"
    assert ambiguous["map_localized"] == baseline["map_localized"]
    assert ambiguous["map_token"] == baseline["map_token"]
    assert ambiguous["map_inferred_from"] == unknown["map_inferred_from"]

    monkeypatch.setattr(maps, "map_fields", as_resolution("conflict"))
    conflict = parse_replay(path, game_events="off")
    assert conflict["map"] is None
    assert conflict["map_id"] is None
    assert conflict["map_resolution"] == "conflict"
    assert conflict["map_localized"] == baseline["map_localized"]
    assert conflict["map_token"] == baseline["map_token"]
    assert "map_inferred_from" not in conflict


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
