"""Offline cross-parser check for the cleared public fixtures.

Compares the server digest (``parse_replay(..., game_events="off")``, the
worker path that stores a match) with the overlapping fields of the vendored
heroprotocol decode. Stock Blizzard ``build()`` does not decode a body whose
protocol file is missing; the vendored copy falls back, and those fields are
reported as fallback rather than exact support.

Heroes.StormReplayParser 2.4.0 is not executed. The pack checks the mode
names, winner colors, and missing-slot rule published with that tag, on
these fixtures and on made-up rows. ARAM, an unrecorded result, a missing
working-set slot, and a team that all left are not in the cleared set.

The report has no player names, BattleTags, toon handles, replay ids, chat,
or replay bytes.

    python scripts/crossparse.py

Exit 0 when every overlap agrees. A disagreement is an unexpected difference.

Proposed smoke, not enabled: a later workflow, approved on its own, can run
this command on the cleared fixtures. It should stay off the pull-request
pytest job. It does not decode game events and it does not fetch replays.
"""

import json
import os
import sys
from pathlib import Path

import heroprotocol
import heroprotocol.versions as protocol_versions

from stormmeta_parser import __version__ as PARSER_VERSION
from stormmeta_parser import parse_replay
from stormmeta_parser._archive import ReplaySource
from stormmeta_parser.maps import map_fields, map_token_from_events
from stormmeta_parser.parse import (
    EXTRA_STAT_KEYS,
    GAME_LOOPS_PER_SECOND,
    GAME_MODES,
    STAT_KEYS,
    _draft_attr,
    mode_is_confirmed,
    text,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
REPLAY_DIR = FIXTURES / "replays"
CATALOG_PATH = FIXTURES / "results.json"

# Heroes.StormReplayParser v2.4.0 StormGameMode names for the amm ids that
# tag's tests and enum actually name. Other queues stay a Storm Meta rule.
HTC_PIN = "2.4.0"
HTC_MODES = {
    50001: "QuickMatch",
    50091: "StormLeague",
    50101: "ARAM",
}
MODE_TO_HTC = {
    "Quick Match": "QuickMatch",
    "Storm League": "StormLeague",
    "ARAM": "ARAM",
}
# StormTeam in that tag: Blue is team 0, Red is team 1.
HTC_TEAM = {0: "Blue", 1: "Red"}

_SCORE_EVENT = "NNet.Replay.Tracker.SScoreResultEvent"
_DRAFT_KIND = {
    "NNet.Replay.Tracker.SHeroBannedEvent": "ban",
    "NNet.Replay.Tracker.SHeroPickedEvent": "pick",
    "NNet.Replay.Tracker.SHeroSwappedEvent": "swap",
}
SCORE_KEYS = STAT_KEYS + EXTRA_STAT_KEYS

# Header fields use the newest protocol, which stock Blizzard also uses.
EXACT_FIELDS = ("header.build", "header.game_build", "header.duration_s")
# Body fields use protocol{baseBuild}, or the newest file when that one is absent.
FALLBACK_FIELDS = (
    "amm_id",
    "game_mode",
    "map",
    "players",
    "score",
    "draft",
    "working_set_slot",
)

COMPARED_FIELDS = EXACT_FIELDS + FALLBACK_FIELDS + (
    "server.duration_sec",
    "server.map",
    "winner_team",
    "mode_confirmed",
    "heroes_toolchest.mode",
    "heroes_toolchest.winner",
    "heroes_toolchest.missing_working_set_slot",
)

SMOKE_PROPOSAL = (
    "Not enabled. A later workflow, approved separately, can run "
    "`python scripts/crossparse.py` on the cleared fixtures. Keep it off "
    "the pull-request pytest job. Do not decode game events and do not "
    "fetch replays."
)

_RESULT = {1: "win", 2: "loss"}


def blizzard_version():
    version = heroprotocol.__version__
    if isinstance(version, tuple):
        return ".".join(str(part) for part in version)
    return str(version)


def protocol_file_exists(build):
    base = os.path.dirname(protocol_versions.__file__)
    return os.path.isfile(os.path.join(base, "protocol%s.py" % int(build)))


def decoder_support(build):
    """Stock Blizzard versus the vendored fallback for one base build.

    The header is exact either way. A missing protocol file means stock
    Blizzard will not decode the body; the vendored decoder still does, and
    that result is fallback, not exact support.
    """

    header = "exact"
    if protocol_file_exists(build):
        return {
            "header": header,
            "stock_blizzard_body": "exact",
            "vendored_body": "exact",
        }
    return {
        "header": header,
        "stock_blizzard_body": "unsupported",
        "vendored_body": "fallback",
    }


def server_duration_sec(duration_s):
    """Integer seconds the server stores. Mirrors the adapter's rounding."""

    return int(round(float(duration_s)))


def server_accepts_map(map_name):
    """The server digest rejects a null or blank map."""

    return bool(map_name)


def support_buckets(build, map_resolution, result_codes):
    """Split fields into exact, fallback, and unknown.

    Unknown is a value the replay did not establish: an unverified map, or a
    result code other than win or loss. Fallback is a body field decoded with
    a protocol other than the replay's own. Those two are never exact.
    """

    decoded = decoder_support(build)
    exact = list(EXACT_FIELDS) if decoded["header"] == "exact" else []
    if decoded["vendored_body"] == "exact":
        fallback = []
        body = list(FALLBACK_FIELDS)
        exact.extend(body)
    else:
        body = []
        fallback = list(FALLBACK_FIELDS)
    unknown = []
    if map_resolution != "verified":
        _move(fallback, exact, "map", unknown)
    if any(code not in _RESULT for code in result_codes):
        _move(fallback, exact, "players", unknown)
    return {"exact": exact, "fallback": fallback, "unknown": unknown}


def _move(fallback, exact, field, unknown):
    if field in fallback:
        fallback.remove(field)
    if field in exact:
        exact.remove(field)
    unknown.append(field)


def outcome(result_codes, teams):
    """Winner and per-player labels from protocol result codes.

    Code 1 is a win and 2 is a loss. Anything else, including 0, is unknown
    and does not invent a winner. Disconnects are not result codes.
    """

    labels = [_RESULT.get(code, "unknown") for code in result_codes]
    winner = None
    for code, team in zip(result_codes, teams):
        if code == 1:
            winner = team
            break
    return {"results": labels, "winner_team": winner}


def missing_slot_rule(working_set_ids):
    """HeroesToolChest keeps the player and flags a null working-set slot.

    The digest slot stays the details index either way. That flag is a
    difference only when an id is missing. No cleared fixture has one.
    """

    missing = sum(1 for slot in working_set_ids if slot is None)
    return {
        "id": "missing-working-set-slot",
        "source": "heroes_toolchest",
        "pin": HTC_PIN,
        "kind": "deliberate" if missing else "agreement",
        "players_kept": len(working_set_ids),
        "missing_ids": missing,
        "digest_slots": list(range(len(working_set_ids))),
        "heroes_toolchest_flag": missing > 0,
        "support": "rule",
        "in_exact": False,
    }


def unverified_map_rule(title, token):
    fields = map_fields(title, token)
    return {
        "id": "map-" + fields["map_resolution"],
        "source": "map_resolution",
        "kind": "deliberate",
        "map": fields["map"],
        "map_resolution": fields["map_resolution"],
        "server_accepts_map": server_accepts_map(fields["map"]),
        "support": "unknown",
        "in_exact": False,
    }


def rule_records():
    """Made-up rows for cases the cleared fixtures do not contain."""

    codes = [0, 0]
    teams = [0, 1]
    ended = outcome(codes, teams)
    return [
        unverified_map_rule("Not A Real Battleground", "CursedHollow"),
        unverified_map_rule("Battlefield of Eternity", "Shrines"),
        missing_slot_rule([0, None, 2]),
        {
            "id": "unrecorded-result",
            "source": "stormmeta_rule",
            "kind": "deliberate",
            "results": ended["results"],
            "winner_team": ended["winner_team"],
            "support": "unknown",
            "in_exact": False,
        },
        {
            "id": "aram-mode-name",
            "source": "heroes_toolchest",
            "pin": HTC_PIN,
            "kind": "rule",
            "amm_id": 50101,
            "game_mode": GAME_MODES[50101],
            "heroes_toolchest_mode": HTC_MODES[50101],
            "mode_confirmed": mode_is_confirmed(GAME_MODES[50101], "stan"),
            "fixture": "deferred",
            "support": "rule",
            "in_exact": False,
        },
        {
            "id": "disconnects-are-not-a-result",
            "source": "stormmeta_rule",
            "kind": "rule",
            "fixture": "deferred",
            "winner_from_disconnects": None,
            "support": "unknown",
            "in_exact": False,
        },
    ]


def compare_scores(digest_players, protocol_rows):
    """Score overlap. Values are included only when they disagree."""

    found = []
    for index, (player, row) in enumerate(zip(digest_players, protocol_rows)):
        stats = player.get("stats") or {}
        for key in SCORE_KEYS:
            left = stats.get(key)
            right = row.get(key)
            if left != right:
                found.append(
                    {
                        "field": "score." + key,
                        "slot": index,
                        "kind": "unexpected",
                        "digest": left,
                        "protocol": right,
                    }
                )
    return found


def build_report(replay_dir=REPLAY_DIR, catalog_path=CATALOG_PATH):
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    cases = []
    unexpected = []
    for index, entry in enumerate(catalog["replays"]):
        case = _case(index, replay_dir / entry["file"])
        cases.append(case)
        for item in case["unexpected"]:
            unexpected.append({"case": case["id"], **item})
    report = {
        "pins": {
            "blizzard": {
                "product": "heroprotocol",
                "version": blizzard_version(),
                "vendored_fallback": True,
            },
            "heroes_toolchest": {
                "product": "Heroes.StormReplayParser",
                "version": HTC_PIN,
                "executed": False,
            },
            "stormmeta": PARSER_VERSION,
            "server_digest": "parse_replay(path, game_events='off')",
        },
        "compared_fields": list(COMPARED_FIELDS),
        "matrix": _matrix(cases),
        "cases": cases,
        "rules": rule_records(),
        "unexpected": unexpected,
        "smoke_proposal": SMOKE_PROPOSAL,
    }
    _reject_identity_keys(report)
    return report


def main(argv=None):
    report = build_report()
    json.dump(report, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 1 if report["unexpected"] else 0


def _case(index, path):
    protocol = _read_protocol(path)
    digest = parse_replay(path, game_events="off")
    case_id = "case-%02d" % index
    codes = [player["result_code"] for player in protocol["players"]]
    teams = [player["team"] for player in protocol["players"]]
    ended = outcome(codes, teams)
    resolution = protocol["map"]["map_resolution"]
    support = support_buckets(protocol["build"], resolution, codes)
    decoded = decoder_support(protocol["build"])
    differences = []
    unexpected = []

    _expect(unexpected, case_id, "header.build", digest["build"], protocol["build"])
    _expect(unexpected, case_id, "header.game_build", digest["game_build"], protocol["game_build"])
    _expect(unexpected, case_id, "header.duration_s", digest["duration_s"], protocol["duration_s"])
    _expect(unexpected, case_id, "protocol_used", digest["protocol_used"], protocol["protocol_used"])
    _expect(
        unexpected,
        case_id,
        "protocol_fallback",
        digest["protocol_fallback"],
        protocol["protocol_fallback"],
    )
    _expect(unexpected, case_id, "amm_id", digest["amm_id"], protocol["amm_id"])
    _expect(unexpected, case_id, "max_users", digest["max_users"], protocol["max_users"])
    _expect(unexpected, case_id, "draft_attr_4010", digest["draft_attr_4010"], protocol["draft_attr"])
    mode = GAME_MODES.get(protocol["amm_id"], "Custom/unknown")
    _expect(unexpected, case_id, "game_mode", digest["game_mode"], mode)
    confirmed = mode_is_confirmed(mode, protocol["draft_attr"])
    _expect(unexpected, case_id, "mode_confirmed", digest["mode_confirmed"], confirmed)
    _expect(unexpected, case_id, "map", digest["map"], protocol["map"]["map"])
    _expect(unexpected, case_id, "map_id", digest["map_id"], protocol["map"]["map_id"])
    _expect(
        unexpected,
        case_id,
        "map_resolution",
        digest["map_resolution"],
        resolution,
    )
    _expect(unexpected, case_id, "winner_team", digest["winner_team"], ended["winner_team"])

    htc_mode = HTC_MODES.get(protocol["amm_id"])
    if htc_mode is not None and MODE_TO_HTC.get(mode) != htc_mode:
        unexpected.append(
            {"field": "heroes_toolchest.mode", "kind": "unexpected", "case": case_id}
        )

    if len(digest["players"]) != len(protocol["players"]):
        unexpected.append({"field": "players", "kind": "unexpected", "case": case_id})
    else:
        for slot, (got, raw) in enumerate(zip(digest["players"], protocol["players"])):
            _expect(unexpected, case_id, "team", got["team"], raw["team"], slot=slot)
            _expect(unexpected, case_id, "result_code", got["result_code"], raw["result_code"], slot=slot)
            label = _RESULT.get(raw["result_code"], "unknown")
            _expect(unexpected, case_id, "result", got["result"], label, slot=slot)
            hero = raw["hero"]
            if isinstance(hero, str) and hero.isascii() and got["hero"] != hero:
                unexpected.append(
                    {"field": "hero", "slot": slot, "kind": "unexpected", "case": case_id}
                )
            working = raw["working_set_slot"]
            if working is not None and got["slot"] != working:
                unexpected.append(
                    {
                        "field": "working_set_slot",
                        "slot": slot,
                        "kind": "unexpected",
                        "case": case_id,
                    }
                )
    unexpected.extend(compare_scores(digest["players"], protocol["scores"]))
    for item in unexpected:
        item.setdefault("case", case_id)
    unexpected.extend(_draft_differences(case_id, digest["draft"], protocol["draft"]))

    stored = server_duration_sec(digest["duration_s"])
    if stored != server_duration_sec(protocol["duration_s"]):
        unexpected.append({"field": "server.duration_sec", "kind": "unexpected", "case": case_id})
    elif stored != digest["duration_s"]:
        differences.append(
            {
                "field": "server.duration_sec",
                "kind": "deliberate",
                "parser": digest["duration_s"],
                "server": stored,
            }
        )
    if decoded["stock_blizzard_body"] == "unsupported":
        differences.append(
            {
                "field": "stock_blizzard.body",
                "kind": "deliberate",
                "stock": "unsupported",
                "vendored": decoded["vendored_body"],
                "protocol_used": protocol["protocol_used"],
            }
        )
    if any(action["action"] == "ban" for action in digest["draft"]):
        differences.append(
            {
                "field": "draft.ban.team",
                "kind": "deliberate",
                "tracker": "1-based",
                "digest": "0-based",
            }
        )

    role = _role(digest)
    if role == "other":
        unexpected.append({"field": "matrix.role", "kind": "unexpected", "case": case_id})
    tier_sources = sorted(
        {
            pick.get("tier_source")
            for player in digest["players"]
            for pick in player.get("talents") or []
        }
    )
    return {
        "id": case_id,
        "role": role,
        "build": protocol["build"],
        "game_build": protocol["game_build"],
        "game_mode": digest["game_mode"],
        "heroes_toolchest_mode": htc_mode,
        "amm_id": protocol["amm_id"],
        "mode_confirmed": digest["mode_confirmed"],
        "map": digest["map"],
        "map_resolution": resolution,
        "server_accepts_map": server_accepts_map(digest["map"]),
        "duration_s": digest["duration_s"],
        "server_duration_sec": stored,
        "winner_team": digest["winner_team"],
        "heroes_toolchest_winner": HTC_TEAM.get(digest["winner_team"]),
        "player_count": len(digest["players"]),
        "draft_actions": len(digest["draft"]),
        "draft_clock": "none" if all(action["time_sec"] is None for action in digest["draft"]) else "timed",
        "talent_picks": sum(len(player.get("talents") or []) for player in digest["players"]),
        "tier_sources": tier_sources,
        "decoder": {
            "stock_blizzard_body": decoded["stock_blizzard_body"],
            "vendored_body": decoded["vendored_body"],
            "protocol_used": protocol["protocol_used"],
            "header": decoded["header"],
        },
        "support": support,
        "differences": differences,
        "unexpected": unexpected,
    }


def _role(digest):
    if digest["game_mode"] == "Quick Match" and not digest["draft"]:
        return "normal"
    if digest["game_mode"] == "Storm League" and digest["draft"]:
        return "draft"
    return "other"


def _matrix(cases):
    covered = {"normal": [], "draft": []}
    for case in cases:
        if case["role"] in covered:
            covered[case["role"]].append(case["id"])
    deferred = "No cleared public fixture. Not reported as exact support."
    return {
        "normal": {"status": "covered" if covered["normal"] else "missing", "cases": covered["normal"]},
        "draft": {"status": "covered" if covered["draft"] else "missing", "cases": covered["draft"]},
        "aram": {"status": "deferred", "reason": deferred},
        "incomplete": {"status": "deferred", "reason": deferred},
        "missing_slot": {"status": "deferred", "reason": deferred},
    }


def _read_protocol(path):
    with ReplaySource(path) as replay:
        details = replay.details()
        initdata = replay.initdata()
        attributes = replay.attributes()
        events = list(replay.tracker_events())
        description = initdata["m_syncLobbyState"]["m_gameDescription"]
        players = []
        for raw in details["m_playerList"]:
            players.append(
                {
                    "hero": text(raw.get("m_hero")),
                    "team": raw.get("m_teamId"),
                    "result_code": raw.get("m_result"),
                    "working_set_slot": raw.get("m_workingSetSlotId"),
                }
            )
        loops = replay.header["m_elapsedGameLoops"]
        title = text(details.get("m_title")) or ""
        return {
            "build": replay.build,
            "game_build": replay.game_build,
            "protocol_used": replay.protocol_used,
            "protocol_fallback": replay.protocol_fallback,
            "duration_s": round(loops / GAME_LOOPS_PER_SECOND, 1),
            "amm_id": description["m_gameOptions"].get("m_ammId"),
            "max_users": description.get("m_maxUsers"),
            "draft_attr": _draft_attr(attributes),
            "players": players,
            "scores": _score_rows(events, len(players)),
            "draft": _draft_rows(events),
            "map": map_fields(title, map_token_from_events(events)),
        }


def _score_rows(events, count):
    """Last score event, first sample. Independent of parse._score_rows."""

    rows = [{} for _ in range(count)]
    for event in events:
        if event.get("_event") != _SCORE_EVENT:
            continue
        columns = {}
        for item in event["m_instanceList"]:
            name = text(item.get("m_name"))
            if name not in SCORE_KEYS:
                continue
            series = []
            for samples in item["m_values"]:
                if samples:
                    series.append(samples[0]["m_value"])
                else:
                    series.append(None)
            columns[name] = series
        for index in range(count):
            rows[index] = {
                key: columns[key][index]
                for key in SCORE_KEYS
                if key in columns and index < len(columns[key])
            }
    return rows


def _draft_rows(events):
    rows = []
    for event in events:
        kind = _DRAFT_KIND.get(event.get("_event"))
        if kind is None:
            continue
        hero = text(event.get("m_hero"))
        if not hero or hero.upper() == "NONE":
            hero = None
        rows.append(
            {
                "action": kind,
                "hero": hero,
                "team": event.get("m_controllingTeam") if kind == "ban" else None,
            }
        )
    return rows


def _draft_differences(case_id, digest_draft, protocol_draft):
    found = []
    if len(digest_draft) != len(protocol_draft):
        return [{"field": "draft", "kind": "unexpected", "case": case_id}]
    for index, (got, raw) in enumerate(zip(digest_draft, protocol_draft)):
        if got["action"] != raw["action"] or got["hero"] != raw["hero"]:
            found.append({"field": "draft", "order": index, "kind": "unexpected", "case": case_id})
            continue
        if raw["action"] != "ban":
            continue
        tracker_team = raw["team"]
        if isinstance(tracker_team, int) and not isinstance(tracker_team, bool) and tracker_team >= 1:
            expected = tracker_team - 1
        elif isinstance(tracker_team, int) and not isinstance(tracker_team, bool):
            expected = tracker_team
        else:
            expected = None
        if got["team"] != expected:
            found.append(
                {"field": "draft.ban.team", "order": index, "kind": "unexpected", "case": case_id}
            )
    return found


def _expect(found, case_id, field, left, right, slot=None):
    if left != right:
        item = {"field": field, "kind": "unexpected", "case": case_id, "digest": left, "protocol": right}
        if slot is not None:
            item["slot"] = slot
        found.append(item)


def _reject_identity_keys(value, path=""):
    blocked = {
        "name",
        "battletag",
        "toon",
        "handle",
        "fingerprint",
        "file",
        "chat",
        "spatial",
        "text",
        "m_name",
    }
    if isinstance(value, dict):
        for key, item in value.items():
            if key in blocked:
                raise ValueError("report field %s%s is an identity" % (path, key))
            _reject_identity_keys(item, path + key + ".")
    elif isinstance(value, list):
        for item in value:
            _reject_identity_keys(item, path)


if __name__ == "__main__":
    sys.exit(main())
