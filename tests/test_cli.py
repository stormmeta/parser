"""CLI smoke tests through the console script and python -m."""

import json
import subprocess
import sys
from pathlib import Path

from stormmeta_parser import fingerprint, parse_replay

REPLAY_DIR = Path(__file__).resolve().parent / "fixtures" / "replays"


def _replays():
    found = sorted(REPLAY_DIR.glob("*.stormreplay"))
    assert found, "fixture replays are missing"
    return found


def _run(args):
    return subprocess.run(
        args,
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_module_pretty_matches_library():
    replay = _replays()[0]
    proc = _run([sys.executable, "-m", "stormmeta_parser", str(replay), "--pretty"])
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("{\n")
    expected = parse_replay(replay)
    expected.pop("timings", None)
    assert json.loads(proc.stdout) == expected


def test_no_stats_and_fingerprint_flags():
    replay = _replays()[0]
    script = Path(sys.executable).with_name("stormmeta-parse")
    assert script.is_file()

    finger = _run([str(script), str(replay), "--fingerprint-only"])
    assert finger.returncode == 0, finger.stderr
    line = finger.stdout.strip()
    assert "\n" not in line
    payload = json.loads(line)
    assert payload == {"file": replay.name, "fingerprint": fingerprint(replay)}

    quiet = _run(
        [sys.executable, "-m", "stormmeta_parser", str(replay), "--no-stats", "--pretty"]
    )
    assert quiet.returncode == 0, quiet.stderr
    parsed = json.loads(quiet.stdout)
    expected = parse_replay(replay, include_stats=False)
    expected.pop("timings", None)
    assert parsed == expected
    assert "stats" not in parsed["players"][0]


def test_jsonl_for_multiple_files_and_per_file_errors():
    good, other = _replays()[:2]
    missing = REPLAY_DIR / "missing.stormreplay"
    proc = _run(
        [
            sys.executable,
            "-m",
            "stormmeta_parser",
            str(good),
            str(missing),
            str(other),
            "--fingerprint-only",
            "--pretty",
        ]
    )
    assert proc.returncode != 0
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == 3
    assert lines[0] == {"file": good.name, "fingerprint": fingerprint(good)}
    assert lines[1]["file"] == missing.name
    assert "error" in lines[1] and set(lines[1]) == {"file", "error"}
    assert lines[2] == {"file": other.name, "fingerprint": fingerprint(other)}
