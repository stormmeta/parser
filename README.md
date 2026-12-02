![StormMeta replay parser](parser-social.png)

# parser
StormMeta Heroes of the Storm replay parser

Reads a `.StormReplay` file with the vendored [heroprotocol](vendor/heroprotocol) decoder and returns JSON-safe match metadata, a stable fingerprint, and end-of-game score stats.

## How the server uses this parser

This repository is the only source of the parser that the Storm Meta server ships. The server pins one released commit in its `requirements-parser.txt`, with wheel and archive hashes, and builds its image from that pin. A green release-worthy merge here opens the server bump PR automatically. See [Releases](#releases).

## Install

Python 3.10 or newer. `heroprotocol` is installed from this repo, not from PyPI.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e vendor/heroprotocol -e .
```

That pulls in `mpyq`. For the test extra, use `pip install -e vendor/heroprotocol -e ".[test]"`.

## Usage

### CLI

```bash
stormmeta-parse replay.stormreplay --pretty
stormmeta-parse replay.stormreplay --no-stats
stormmeta-parse *.stormreplay --fingerprint-only
python -m stormmeta_parser replay.stormreplay
```

Each replay is one JSON object. Several files are printed one object per line. `--pretty` indents the object when there is a single file. A file that fails is still one object, `{"file": "...", "error": "..."}`, and the process exits non-zero.

```text
stormmeta-parse tests/fixtures/replays/096b2f244a96c5a5001fcc8e47a973361804d98ace3a1d740ea0e7656dd08787.stormreplay --fingerprint-only
```

```json
{"file": "096b2f244a96c5a5001fcc8e47a973361804d98ace3a1d740ea0e7656dd08787.stormreplay", "fingerprint": "a33ef2ae-7fa3-3a02-9ac5-e04ba0494a1c"}
```

`--pretty` on that Storm League replay (10 players; the first is shown here):

```json
{
  "file": "096b2f244a96c5a5001fcc8e47a973361804d98ace3a1d740ea0e7656dd08787.stormreplay",
  "fingerprint": "a33ef2ae-7fa3-3a02-9ac5-e04ba0494a1c",
  "map": "Battlefield of Eternity",
  "date_utc": "2026-09-17T00:37:48.667362Z",
  "build": 98025,
  "version": "2.55.17.98025",
  "protocol_used": 96477,
  "protocol_fallback": true,
  "game_mode": "Storm League",
  "amm_id": 50091,
  "draft_attr_4010": "drft",
  "mode_confirmed": true,
  "duration_s": 1443.8,
  "winner_team": 0,
  "players": [
    {
      "slot": 0,
      "name": "HermisDermis",
      "hero": "Murky",
      "team": 0,
      "result": "win",
      "result_code": 1,
      "toon": {
        "region": 1,
        "program": "Hero",
        "realm": 1,
        "id": 1234567
      },
      "handle": "1-Hero-1-1234567",
      "stats": {
        "Takedowns": 8,
        "Deaths": 2,
        "SoloKill": 0,
        "Assists": 8,
        "Level": 24,
        "HeroDamage": 24850,
        "SiegeDamage": 167299,
        "StructureDamage": 57346,
        "MinionDamage": 106778,
        "Healing": 0,
        "SelfHealing": 15747,
        "DamageTaken": 51374,
        "DamageSoaked": 38168,
        "ExperienceContribution": 25895,
        "TimeSpentDead": 80,
        "MercCampCaptures": 9,
        "TownKills": 2
      }
    }
  ]
}
```

`duration_s` is header `m_elapsedGameLoops / 16`, rounded to one decimal. `result` is `"win"` or `"loss"`; `result_code` is the protocol value (`1` win, `2` loss). `winner_team` is the team of the first player with `result_code` 1.

Game mode comes from initdata `m_ammId`:

- `50001` Quick Match
- `50021` Versus AI
- `50031` Brawl
- `50041` Practice
- `50051` Unranked Draft
- `50061` Hero League
- `50071` Team League
- `50091` Storm League

Any other id, including a missing one, is `Custom/unknown`. Attribute 4010 is exposed as `draft_attr_4010` (`stan` standard, `drft` draft). `mode_confirmed` is true when Quick Match pairs with `stan`, or Storm League pairs with `drft`.

`map` is the English catalog name, and `map_id` is the catalog id, when `map_resolution` is `verified` or `inferred`. A tracker token shared by several battlegrounds (`CursedHollow`, `Volskaya`, `HauntedWoods`, `DeadmansHoldout`) is verified only when `m_title` matches one of those variants. Otherwise `map` and `map_id` are null and `map_resolution` is `ambiguous`. A title and a token that name two different catalog maps are `conflict`, also with null `map` and `map_id`. The replay title is always `map_localized`. The raw tracker token is `map_token`. Game mode does not choose a variant. `unknown` means the title matched no catalog map: `map` is that title, and `map_id` is the raw token or null, not a catalog id. When `unknown` or `ambiguous` has exactly one map signature, the result becomes `inferred`: `map` and `map_id` are that catalog battleground, and `map_inferred_from` is the sorted list of matched markers (`stat:` and `unit:`), plus `size:WxH` when the observed size equals the signature. `map_localized` and `map_token` stay as written. `verified` and `conflict` are never replaced. No signature match leaves the result unchanged. Stats that bucket by map use a `verified` or `inferred` result and must not treat `map_localized` as a catalog name.

Stats, when requested, are the score-result subset: Takedowns, Deaths, SoloKill, Assists, Level, HeroDamage, SiegeDamage, StructureDamage, MinionDamage, Healing, SelfHealing, DamageTaken, DamageSoaked, ExperienceContribution, TimeSpentDead, MercCampCaptures, TownKills. `--no-stats` leaves the `stats` object off each player and does not decode tracker events.

### Python API

```python
from stormmeta_parser import fingerprint, parse_replay

match = parse_replay("replay.stormreplay")
match = parse_replay("replay.stormreplay", include_stats=False)
digest = fingerprint("replay.stormreplay")
```

`parse_replay` returns the same object the CLI prints. `include_stats` defaults to true.

## Fingerprint

The fingerprint matches the Heroes Profile uploader. It is a lowercase .NET GUID, `8-4-4-4-12` with dashes.

Toon ids are sorted as integers, ascending. Their decimal strings are concatenated with no separator, and `str(m_randomValue)` is appended with no separator. The MD5 of those UTF-8 bytes is formatted from digest bytes `[3,2,1,0]-[5,4]-[7,6]-[8,9]-[10..15]`.

Toon ids `[20, 1]` and random value `7` produce `aa534e4e-0208-bc47-31d0-eb4e7aeb07a0`.

`m_randomValue` comes from initdata. `fingerprint(path)` reads the replay header, `replay.details`, and `replay.initData` only. `fingerprint_from_values(toon_ids, random_value)` hashes those values directly.

## Testing

```bash
pytest
```

`tests/fixtures/replays` holds 10 replays. `tests/fixtures/results.json` is the expected metadata, fingerprint, and score lines. GitHub Actions runs the same `pytest` on Python 3.12 after `pip install -e vendor/heroprotocol -e ".[test]"`, for every push to `main` and every pull request, including documentation-only changes, on a GitHub-hosted `ubuntu-24.04` runner.

Release tooling tests sit beside the script in `scripts/ci/test_release.py`, outside `tests/`, because the server's wheel build runs `tests/` against the installed package. Run them with `python -m pytest scripts/ci/test_release.py`. CI runs both.

`python scripts/crossparse.py` checks the same cleared replays offline. It compares the server digest (`parse_replay` with `game_events` off) to the vendored heroprotocol overlap, and it records stock Blizzard's missing-protocol refusal and the Heroes.StormReplayParser 2.4.0 rules that these files can support. The JSON report uses case ids. It does not print player names, BattleTags, toon handles, replay ids, chat, or replay bytes. Body fields decoded with a fallback protocol are not labeled exact. ARAM, a missing lobby slot, and an unrecorded result are not in this fixture set; the report says so.

A bounded smoke of that command, on these fixtures only, would be a separate workflow. It is not part of the pull-request pytest job.

## Releases

The version lives only in `stormmeta_parser/__init__.py` (`__version__`). `pyproject.toml` reads it from there.

`.github/workflows/release.yml` publishes releases after green CI on `main`. A release takes two green runs:

1. A commit that changes `stormmeta_parser/`, `vendor/heroprotocol/` or `pyproject.toml` since the latest `vX.Y.Z` tag gets a patch bump commit on top of it.
2. The bump commit gets tag `vX.Y.Z` and a published release. That release opens the server bump PR through `propose-server-release.yml`. If that workflow fails, it opens one issue in this repository, or comments on the issue already tracking that release, with a link to the failed run.

Changes to only Markdown, `tests/`, `.github/` or `scripts/` do not release. Writes run only when the repository variable `PARSER_AUTO_RELEASE_ENABLED` is `true`. To see what a commit would do, run `python3 scripts/ci/release.py decide --sha <full sha>` in a checkout with tags.

## Vendored heroprotocol

`vendor/heroprotocol` is Blizzard's MIT-licensed Heroes of the Storm replay decoder. StormMeta patches only `heroprotocol/versions/__init__.py`:

- Protocol modules load through `importlib` (`imp` is gone on Python 3.12+).
- A protocol is inserted into `sys.modules` only after it loads. A failed exec is removed, under a lock, so a broken module is not reused.
- `build(n)` returns the newest protocol when `protocol{n}.py` is missing. `build_or_latest(n)` returns `(module, used_build, fell_back)`. `latest()` is still the newest build number.

The replay header is always read with the newest protocol. The body uses the replay's `m_baseBuild` when that protocol file exists. Builds newer than the vendored set (newest here is 96477) set `protocol_fallback` and report the build that was actually used in `protocol_used`.
