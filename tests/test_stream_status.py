"""Optional event streams say whether a read finished.

Truncation is built from an approved fixture's own bytes, or from synthetic
events that carry no player identity.
"""

from pathlib import Path

import pytest

from stormmeta_parser._archive import ReplaySource
from stormmeta_parser.game_stream import collect_game_events
from stormmeta_parser.parse import parse_replay

REPLAYS = Path(__file__).resolve().parent / "fixtures" / "replays"
_STATUSES = {"not_requested", "absent", "decoded", "partial", "error"}


def _command():
    return {
        "_event": "NNet.Game.SCmdEvent",
        "_gameloop": 16,
        "_userid": {"m_userId": 0},
    }


def _bounded(streams):
    assert set(streams) == {"game", "messages"}
    for item in streams.values():
        assert set(item) <= {"status", "error"}
        assert item["status"] in _STATUSES
        if item["status"] in ("partial", "error"):
            assert item["error"].isidentifier()
            assert len(item["error"]) < 80
        else:
            assert "error" not in item


def _scoreboard(parsed):
    return [(player.get("stats"), player.get("talents")) for player in parsed["players"]]


@pytest.fixture(scope="module")
def replay_path():
    found = sorted(REPLAYS.glob("*.stormreplay"))
    assert found
    return found[0]


@pytest.fixture(scope="module")
def full_parse(replay_path):
    parsed = parse_replay(replay_path)
    assert parsed["streams"]["game"]["status"] == "decoded"
    assert parsed["streams"]["messages"]["status"] == "decoded"
    return parsed


def _prefix(path, name, size):
    with ReplaySource(path) as replay:
        data = replay.optional_file(name)
    assert isinstance(data, bytes) and len(data) > size
    return data[:size]


def _replace_files(monkeypatch, **files):
    original = ReplaySource.read_optional

    def read_optional(self, name):
        if name in files:
            return files[name], None
        return original(self, name)

    monkeypatch.setattr(ReplaySource, "read_optional", read_optional)


def test_partial_prefix_matches_a_clean_read_of_the_same_event():
    def clean():
        yield _command()

    def partial():
        yield _command()
        raise RuntimeError("decoder stopped")

    finished = collect_game_events(clean(), iter(()), 1)
    stopped = collect_game_events(partial(), iter(()), 1)
    assert finished["commands"] == stopped["commands"]
    assert len(finished["commands"]) == 1
    assert finished["streams"]["game"] == {"status": "decoded"}
    assert stopped["streams"]["game"] == {"status": "partial", "error": "RuntimeError"}
    assert "decoder" not in repr(stopped["streams"])
    _bounded(finished["streams"])
    _bounded(stopped["streams"])


def test_clean_empty_absent_and_error_before_the_first_event_differ():
    empty = collect_game_events(iter(()), iter(()), 1)
    absent = collect_game_events(None, None, 1)

    def fail():
        raise RuntimeError("not an event")
        yield _command()

    failed = collect_game_events(fail(), iter(()), 1)
    assert empty["commands"] == absent["commands"] == failed["commands"] == []
    assert empty["streams"]["game"] == {"status": "decoded"}
    assert empty["streams"]["messages"] == {"status": "decoded"}
    assert absent["streams"]["game"]["status"] == "absent"
    assert absent["streams"]["messages"]["status"] == "absent"
    assert failed["streams"]["game"] == {"status": "error", "error": "RuntimeError"}
    assert "not an event" not in repr(failed["streams"])


def test_opted_out_is_not_a_measured_zero(replay_path, full_parse):
    parsed = parse_replay(replay_path, game_events="off")
    assert parsed["streams"] == {
        "game": {"status": "not_requested"},
        "messages": {"status": "not_requested"},
    }
    assert parsed["events"]["streams"] is parsed["streams"]
    assert parsed["spatial"] is None
    assert parsed["events"]["pings"] == []
    assert parsed["events"]["chat"] == []
    assert _scoreboard(parsed) == _scoreboard(full_parse)
    derived = parsed["players"][0]["extras"]["derived"]
    assert derived == {key: None for key in full_parse["players"][0]["extras"]["derived"]}
    assert parsed["players"][0]["extras"]["ping_count"] is None
    assert parsed["players"][0]["extras"]["chat_count"] is None
    assert parsed["players"][0]["extras"]["ping_types"] is None
    _bounded(parsed["streams"])


def test_include_stats_false_does_not_request_streams(replay_path):
    parsed = parse_replay(replay_path, include_stats=False)
    assert parsed["streams"]["game"]["status"] == "not_requested"
    assert parsed["streams"]["messages"]["status"] == "not_requested"
    assert parsed["events"]["streams"] is parsed["streams"]
    assert parsed["spatial"] is None
    assert "stats" not in parsed["players"][0]
    assert parsed["players"][0]["extras"]["ping_count"] is None
    assert "derived" not in parsed["players"][0]["extras"]


def test_absent_files_are_not_decoded_empty(replay_path, full_parse, monkeypatch):
    _replace_files(monkeypatch, **{"replay.game.events": None, "replay.message.events": None})
    parsed = parse_replay(replay_path)
    assert parsed["streams"]["game"]["status"] == "absent"
    assert parsed["streams"]["messages"]["status"] == "absent"
    assert parsed["spatial"]["commands"] == []
    assert parsed["spatial"]["streams"] is parsed["streams"]
    assert parsed["players"][0]["extras"]["derived"]["apm"] is None
    assert parsed["players"][0]["extras"]["ping_count"] is None
    assert _scoreboard(parsed) == _scoreboard(full_parse)
    _bounded(parsed["streams"])


def test_clean_empty_bytes_are_a_real_zero(replay_path, full_parse, monkeypatch):
    _replace_files(monkeypatch, **{"replay.game.events": b"", "replay.message.events": b""})
    parsed = parse_replay(replay_path)
    assert parsed["streams"] == {
        "game": {"status": "decoded"},
        "messages": {"status": "decoded"},
    }
    assert parsed["spatial"]["commands"] == []
    assert parsed["events"]["pings"] == []
    assert parsed["players"][0]["extras"]["ping_count"] == 0
    assert parsed["players"][0]["extras"]["chat_count"] == 0
    assert parsed["players"][0]["extras"]["ping_types"] == {}
    assert parsed["players"][0]["extras"]["derived"]["apm"] == 0
    assert parsed["players"][0]["extras"]["derived"]["left"] is False
    assert _scoreboard(parsed) == _scoreboard(full_parse)


def test_game_bytes_that_fail_immediately_are_an_error(replay_path, full_parse, monkeypatch):
    _replace_files(monkeypatch, **{"replay.game.events": b"\xff"})
    parsed = parse_replay(replay_path)
    assert parsed["streams"]["game"] == {"status": "error", "error": "TruncatedError"}
    assert parsed["streams"]["messages"]["status"] == "decoded"
    assert parsed["spatial"]["commands"] == []
    assert parsed["spatial"]["pathMedianError"] is None
    assert parsed["events"]["path_median_error"] is None
    assert parsed["players"][0]["extras"]["derived"]["apm"] is None
    assert parsed["players"][0]["extras"]["derived"]["left"] is None
    assert parsed["players"][0]["extras"]["ping_count"] is None
    assert _scoreboard(parsed) == _scoreboard(full_parse)
    _bounded(parsed["streams"])


def test_truncated_game_bytes_keep_a_prefix_and_are_not_complete(replay_path, full_parse, monkeypatch):
    _replace_files(monkeypatch, **{"replay.game.events": _prefix(replay_path, "replay.game.events", 128)})
    parsed = parse_replay(replay_path, game_events="needed")
    assert parsed["streams"]["game"]["status"] == "partial"
    assert parsed["streams"]["game"]["error"] == "TruncatedError"
    assert parsed["streams"]["messages"]["status"] == "decoded"
    assert parsed["spatial"]["streams"] is parsed["events"]["streams"] is parsed["streams"]

    def _setting(row):
        return (row.get("loop"), row.get("slot"), row.get("build"))

    got = [_setting(row) for row in parsed["spatial"]["settings"]]
    expected = [_setting(row) for row in full_parse["spatial"]["settings"]]
    assert got
    assert got == expected[: len(got)]
    assert len(got) < len(expected)
    assert parsed["players"][0]["extras"]["derived"]["left"] is None
    assert parsed["players"][0]["extras"]["ping_count"] is None
    assert parsed["spatial"]["pathMedianError"] is None
    assert isinstance(full_parse["players"][0]["extras"]["derived"]["apm"], int)
    assert isinstance(full_parse["players"][0]["extras"]["ping_count"], int)
    assert _scoreboard(parsed) == _scoreboard(full_parse)
    _bounded(parsed["streams"])


def test_full_decode_of_a_short_game_prefix_is_partial(replay_path, full_parse, monkeypatch):
    _replace_files(monkeypatch, **{"replay.game.events": _prefix(replay_path, "replay.game.events", 64)})
    parsed = parse_replay(replay_path)
    assert parsed["streams"]["game"] == {"status": "partial", "error": "TruncatedError"}
    assert parsed["players"][0]["extras"]["derived"]["apm"] is None
    assert _scoreboard(parsed) == _scoreboard(full_parse)
    _bounded(parsed["streams"])


def _raise_archive_read(monkeypatch, names):
    import zlib

    from mpyq import MPQArchive

    original = MPQArchive.read_file
    failed = set(names)

    def read_file(self, filename, force_decompress=False):
        if filename in failed:
            raise zlib.error("compressed data ended")
        return original(self, filename, force_decompress)

    monkeypatch.setattr(MPQArchive, "read_file", read_file)
    return zlib.error.__name__


def test_corrupt_game_archive_is_an_error_not_a_missing_file(replay_path, full_parse, monkeypatch):
    error_name = _raise_archive_read(monkeypatch, {"replay.game.events"})
    parsed = parse_replay(replay_path)
    assert parsed["streams"]["game"] == {"status": "error", "error": error_name}
    assert parsed["streams"]["messages"]["status"] == "decoded"
    assert "compressed" not in repr(parsed["streams"])
    assert parsed["spatial"]["commands"] == []
    assert parsed["players"][0]["extras"]["derived"]["apm"] is None
    assert parsed["players"][0]["extras"]["ping_count"] is None
    assert _scoreboard(parsed) == _scoreboard(full_parse)
    _bounded(parsed["streams"])


def test_corrupt_message_archive_is_an_error_not_a_missing_file(replay_path, full_parse, monkeypatch):
    error_name = _raise_archive_read(monkeypatch, {"replay.message.events"})
    parsed = parse_replay(replay_path)
    assert parsed["streams"]["messages"] == {"status": "error", "error": error_name}
    assert parsed["streams"]["game"]["status"] == "decoded"
    assert "compressed" not in repr(parsed["streams"])
    assert isinstance(parsed["players"][0]["extras"]["derived"]["apm"], int)
    assert parsed["players"][0]["extras"]["ping_count"] is None
    assert parsed["players"][0]["extras"]["chat_count"] is None
    assert _scoreboard(parsed) == _scoreboard(full_parse)
    _bounded(parsed["streams"])


def test_truncated_message_bytes_do_not_count_as_zero_pings(replay_path, full_parse, monkeypatch):
    _replace_files(
        monkeypatch,
        **{"replay.message.events": _prefix(replay_path, "replay.message.events", 16)},
    )
    parsed = parse_replay(replay_path)
    assert parsed["streams"]["messages"] == {"status": "partial", "error": "TruncatedError"}
    assert parsed["streams"]["game"]["status"] == "decoded"
    assert isinstance(parsed["players"][0]["extras"]["derived"]["apm"], int)
    assert parsed["players"][0]["extras"]["ping_count"] is None
    assert parsed["players"][0]["extras"]["chat_count"] is None
    assert parsed["players"][0]["extras"]["ping_types"] is None
    assert _scoreboard(parsed) == _scoreboard(full_parse)
    _bounded(parsed["streams"])
