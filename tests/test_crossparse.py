"""Cleared-fixture cross-parser pack. See scripts/crossparse.py."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "crossparse.py"
# The server wheel test installs the package and runs pytest on tests/ with
# only tests/ and stormmeta_parser/data mounted. scripts/ is not in that
# tree. Missing the script has to skip collection, not raise FileNotFoundError.
if not SCRIPT.is_file():
    pytest.skip("scripts/crossparse.py is not in this tree", allow_module_level=True)
_SPEC = importlib.util.spec_from_file_location("crossparse", SCRIPT)
crossparse = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(crossparse)

CATALOG = json.loads((ROOT / "tests" / "fixtures" / "results.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def report():
    return crossparse.build_report()


def test_matrix_covers_normal_and_draft_and_records_the_gaps(report):
    matrix = report["matrix"]
    assert matrix["normal"]["status"] == "covered"
    assert matrix["draft"]["status"] == "covered"
    assert len(matrix["normal"]["cases"]) == 4
    assert len(matrix["draft"]["cases"]) == 6
    for role in ("aram", "incomplete", "missing_slot"):
        assert matrix[role]["status"] == "deferred"
        assert "cases" not in matrix[role]
    roles = {case["role"] for case in report["cases"]}
    assert roles == {"normal", "draft"}
    assert all(case["unexpected"] == [] for case in report["cases"])
    assert report["unexpected"] == []
    assert all(case["tier_sources"] == ["observed"] for case in report["cases"])
    assert all(case["talent_picks"] > 0 for case in report["cases"])


def test_body_fallback_is_not_labeled_exact(report):
    exact_build = crossparse.decoder_support(96477)
    assert exact_build == {
        "header": "exact",
        "stock_blizzard_body": "exact",
        "vendored_body": "exact",
    }
    missing = crossparse.decoder_support(98025)
    assert missing["stock_blizzard_body"] == "unsupported"
    assert missing["vendored_body"] == "fallback"
    assert missing["header"] == "exact"

    assert report["cases"]
    for case in report["cases"]:
        assert case["decoder"]["vendored_body"] == "fallback"
        assert case["decoder"]["stock_blizzard_body"] == "unsupported"
        assert case["decoder"]["header"] == "exact"
        support = case["support"]
        assert set(support["exact"]) == set(crossparse.EXACT_FIELDS)
        assert "map" in support["fallback"]
        assert "score" in support["fallback"]
        assert set(support["exact"]).isdisjoint(support["fallback"])
        assert set(support["exact"]).isdisjoint(support["unknown"])
        assert case["map_resolution"] == "verified"
        assert case["server_accepts_map"] is True
        assert any(item["field"] == "stock_blizzard.body" for item in case["differences"])


def test_server_duration_rounding_is_a_recorded_difference(report):
    rounded = [case for case in report["cases"] if case["server_duration_sec"] != case["duration_s"]]
    assert rounded
    for case in rounded:
        assert case["server_duration_sec"] == crossparse.server_duration_sec(case["duration_s"])
        assert any(item["field"] == "server.duration_sec" and item["kind"] == "deliberate" for item in case["differences"])
    assert any(case["role"] == "draft" and case["draft_actions"] > 0 for case in report["cases"])
    assert all(case["draft_actions"] == 0 for case in report["cases"] if case["role"] == "normal")


def test_planted_score_disagreement_is_caught():
    digest = [{"stats": {"Takedowns": 1, "Deaths": 0}}]
    protocol = [{"Takedowns": 2, "Deaths": 0}]
    found = crossparse.compare_scores(digest, protocol)
    assert len(found) == 1
    assert found[0]["field"] == "score.Takedowns"
    assert found[0]["kind"] == "unexpected"
    assert found[0]["slot"] == 0
    assert crossparse.compare_scores(digest, [{"Takedowns": 1, "Deaths": 0}]) == []


def test_unverified_maps_and_missing_slots_are_not_exact_support():
    rules = {item["id"]: item for item in crossparse.rule_records()}
    ambiguous = rules["map-ambiguous"]
    assert ambiguous["map"] is None
    assert ambiguous["support"] == "unknown"
    assert ambiguous["server_accepts_map"] is False
    assert ambiguous["in_exact"] is False
    conflict = rules["map-conflict"]
    assert conflict["map"] is None
    assert conflict["map_resolution"] == "conflict"
    assert conflict["support"] == "unknown"

    missing = rules["missing-working-set-slot"]
    assert missing["heroes_toolchest_flag"] is True
    assert missing["players_kept"] == 3
    assert missing["digest_slots"] == [0, 1, 2]
    assert missing["in_exact"] is False
    assert missing["kind"] == "deliberate"

    unrecorded = rules["unrecorded-result"]
    assert unrecorded["results"] == ["unknown", "unknown"]
    assert unrecorded["winner_team"] is None
    assert unrecorded["support"] == "unknown"

    aram = rules["aram-mode-name"]
    assert aram["game_mode"] == "ARAM"
    assert aram["heroes_toolchest_mode"] == "ARAM"
    assert aram["mode_confirmed"] is False
    assert aram["fixture"] == "deferred"
    assert rules["disconnects-are-not-a-result"]["winner_from_disconnects"] is None


def test_report_leaves_out_identities(report):
    blob = json.dumps(report)
    forbidden = []
    for entry in CATALOG["replays"]:
        forbidden.append(entry["file"])
        forbidden.append(entry["fingerprint"])
        for player in entry["players"]:
            forbidden.append(player["name"])
            forbidden.append(player["handle"])
            # Short ids would match unrelated digits. The long ones are account ids.
            if player["toon"]["id"] >= 10000:
                forbidden.append(str(player["toon"]["id"]))
    for secret in forbidden:
        assert secret not in blob
    assert "#" not in blob
    for key in ("battletag", "fingerprint", "chat", "spatial"):
        assert key not in blob
    assert report["pins"]["heroes_toolchest"]["executed"] is False
    assert "pull-request pytest job" in report["smoke_proposal"]


def test_cli_prints_the_redacted_report_and_exits_zero():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "crossparse.py")],
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
        cwd=ROOT,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["unexpected"] == []
    assert payload["pins"]["stormmeta"]
    assert CATALOG["replays"][0]["players"][0]["name"] not in proc.stdout


def test_collection_skips_when_the_script_is_not_mounted(tmp_path):
    """tests/ and the package, without scripts/, skip this file instead of erroring.

    The neighbor test is only there so pytest collects something else. The
    server runs the whole tests directory. Pytest 9 exits 5 when a skipped
    module is the only file it was given, which is not how that run works.
    """
    stage = tmp_path / "stage"
    shutil.copytree(
        ROOT / "stormmeta_parser",
        stage / "stormmeta_parser",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    copied_tests = stage / "tests"
    copied_tests.mkdir()
    shutil.copy2(Path(__file__), copied_tests / "test_crossparse.py")
    (copied_tests / "test_neighbor.py").write_text(
        "def test_neighbor():\n    assert True\n",
        encoding="utf-8",
    )
    assert (stage / "stormmeta_parser" / "__init__.py").is_file()
    assert not (stage / "scripts" / "crossparse.py").exists()

    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("PYTEST_ADDOPTS", None)
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "-q",
            "-rs",
            str(copied_tests),
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
        cwd=stage,
        env=env,
    )
    output = f"{proc.stdout}\n{proc.stderr}"
    assert proc.returncode == 0, output
    assert "scripts/crossparse.py is not in this tree" in output
    assert "1 passed, 1 skipped" in output
    assert "ERROR" not in output
