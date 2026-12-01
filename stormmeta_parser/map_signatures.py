"""Typed map signatures, and the lookup ``parse_replay`` uses for them.

``resolve_map`` still decides ``verified`` and ``conflict``. When its result
is ``unknown`` or ``ambiguous`` and ``infer_map`` returns one catalog map,
``apply_inferred_map`` emits that map with ``map_resolution`` ``inferred``
and ``map_inferred_from`` set to the sorted markers that matched. No match
leaves the result exactly as ``resolve_map`` wrote it.

``infer_map`` is a pure lookup: one catalog map, or none.

Sizes are ``GameStart`` ``MapSizeX`` / ``MapSizeY``. On every committed
fixture they match heroes-data2 ``mapSize`` for gamestrings 2.55.16.97039,
so maps with no fixture use that ``mapSize`` too.

Stat markers for the twelve maps that had objective events in production
are those event names. ``EndOfGameRegenMasterStacks`` is not a marker: it
is a hero talent stat and was seen on more than one map.

Unit markers are used only for maps with no replay in the production table
or the committed fixtures. They are heroes-data2 2.55.16.97039 unit ids
that no other map adds. Those entries are marked in comments as
game-data-sourced and unconfirmed by replay.

Audit a stored parse (no replay bytes) with::

    python -m stormmeta_parser.map_signatures audit match.json

``match.json`` is a ``parse_replay`` object, or the same map and event
fields without the player list. Stored match rows keep the size at
``events.mapSize``. The parser digest emits ``events.map_size``; that key
is still accepted. The server can call ``audit_parsed`` or
``audit_observation``. A ``.StormReplay`` path works too; it reads the
tracker stream and does not write parser output.
"""

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from .maps import resolve_map

_DATA = Path(__file__).resolve().parent / "data" / "maps.json"


@dataclass(frozen=True)
class MapSignature:
    """One catalog battleground, identified by its ``maps.json`` id."""

    map_id: str
    map_size: tuple[int, int] | None
    markers: frozenset[str]
    inferable: bool = True
    reason: str = ""


# Replay-confirmed stat markers. Sizes for maps that have a committed
# fixture were checked against that fixture; the other sizes are the
# heroes-data2 mapSize for the same build.
SIGNATURES: tuple[MapSignature, ...] = (
    MapSignature(
        "AlteracPass",
        (256, 216),
        frozenset(),
        inferable=False,
        reason=(
            "No objective stat in production. Shares 256x216 with Garden of "
            "Terror, and no replay has confirmed a unit marker."
        ),
    ),
    MapSignature(
        "BattlefieldOfEternity",
        (248, 208),
        frozenset({"stat:Boss Duel Started", "stat:Immortal Defeated"}),
    ),
    MapSignature(
        "BlackheartsBay",
        (256, 232),
        frozenset({"stat:GhostShipCaptured"}),
    ),
    # game-data-sourced, unconfirmed by replay
    MapSignature(
        "DockEscort",
        (256, 232),
        frozenset({"unit:AmmoCache", "unit:Boat", "unit:Cannon"}),
    ),
    MapSignature(
        "BraxisHoldout",
        (256, 216),
        frozenset({"stat:BraxisHoldoutMapEventComplete"}),
    ),
    MapSignature(
        "BraxisOutpost",
        (248, 216),
        frozenset(),
        inferable=False,
        reason="No replay of this map, and game data has no unit id unique to it.",
    ),
    # game-data-sourced, unconfirmed by replay
    MapSignature(
        "HanamuraPayloadPush",
        (248, 232),
        frozenset({"unit:Payload", "unit:PayloadCheckpointUnit"}),
    ),
    MapSignature(
        "CursedHollow",
        (256, 216),
        frozenset({"stat:RavenCurseActivated", "stat:TributeCollected"}),
    ),
    MapSignature(
        "DMSN",
        (256, 240),
        frozenset(),
        inferable=False,
        reason=(
            "No replay of this map. Game data shares its objective units with "
            "Deadman's Stand (Heroic)."
        ),
    ),
    MapSignature(
        "DMSH",
        (256, 240),
        frozenset(),
        inferable=False,
        reason=(
            "No replay of this map. Game data shares its objective units with "
            "Deadman's Stand."
        ),
    ),
    MapSignature(
        "DragonShire",
        (248, 208),
        frozenset({"stat:DragonKnightActivated"}),
    ),
    MapSignature(
        "EFB",
        (192, 232),
        frozenset(),
        inferable=False,
        reason=(
            "No replay of this map. Game data shares its objective units with "
            "Escape From Braxis (Heroic)."
        ),
    ),
    MapSignature(
        "EFBH",
        (192, 232),
        frozenset(),
        inferable=False,
        reason=(
            "No replay of this map. Game data shares its objective units with "
            "Escape From Braxis."
        ),
    ),
    MapSignature(
        "ArenaModeGardenTerror",
        (256, 256),
        frozenset(),
        inferable=False,
        reason=(
            "No replay of this map. Game data shares its plant units with "
            "Garden of Terror Classic."
        ),
    ),
    MapSignature(
        "GardenOfTerror",
        (256, 216),
        frozenset(),
        inferable=False,
        reason=(
            "No objective stat in production. Shares 256x216 with Alterac "
            "Pass, and no replay has confirmed a unit marker."
        ),
    ),
    MapSignature(
        "GardenOfTerror2",
        (256, 216),
        frozenset(),
        inferable=False,
        reason=(
            "No replay of this map. Game data shares its plant units with "
            "Garden Arena and has no unit id of its own."
        ),
    ),
    MapSignature(
        "Hanamura",
        (256, 256),
        frozenset(),
        inferable=False,
        reason=(
            "No objective stat in production, and no replay has confirmed a "
            "unit marker."
        ),
    ),
    MapSignature(
        "HauntedMines",
        (256, 256),
        frozenset({"stat:GolemLanes", "stat:HauntedMinesGolemsSpawned"}),
    ),
    MapSignature(
        "IndustrialDistrict",
        (216, 248),
        frozenset(),
        inferable=False,
        reason=(
            "Seen only in ARAM, with no objective stat and no replay-confirmed "
            "unit marker."
        ),
    ),
    MapSignature(
        "Shrines",
        (248, 208),
        frozenset({"stat:Infernal Shrine Captured", "stat:Punisher Killed"}),
    ),
    MapSignature(
        "LostCavern",
        (248, 216),
        frozenset(),
        inferable=False,
        reason="No replay of this map, and game data has no unit id unique to it.",
    ),
    # game-data-sourced, unconfirmed by replay
    MapSignature(
        "LunarFestival",
        (256, 256),
        frozenset(
            {
                "unit:LunarFestivalEnvelope",
                "unit:LunarFestivalFirecracker",
                "unit:LunarFestivalGreenRocket",
            }
        ),
    ),
    # game-data-sourced, unconfirmed by replay.
    # These are the only unit ids game data adds for this map.
    MapSignature(
        "PullParty",
        (72, 56),
        frozenset({"unit:TracerDummy", "unit:TychusDummy"}),
    ),
    MapSignature(
        "ArenaModePunisher",
        (256, 256),
        frozenset(),
        inferable=False,
        reason=(
            "No replay of this map. Game data shares its shrine units with "
            "Infernal Shrines."
        ),
    ),
    MapSignature(
        "CursedHollowSandbox",
        (256, 216),
        frozenset(),
        inferable=False,
        reason=(
            "No replay of this map. Same size as Cursed Hollow and no unit id "
            "distinct from it."
        ),
    ),
    MapSignature(
        "VolskayaSandbox",
        (248, 208),
        frozenset(),
        inferable=False,
        reason=(
            "No replay of this map. Same size as Volskaya Foundry and no unit "
            "id distinct from it."
        ),
    ),
    MapSignature(
        "SilverCity",
        (248, 216),
        frozenset(),
        inferable=False,
        reason=(
            "Seen only in ARAM, with no objective stat and no replay-confirmed "
            "unit marker."
        ),
    ),
    MapSignature(
        "ControlPoints",
        (248, 216),
        frozenset(
            {
                "stat:SkyTempleActivated",
                "stat:SkyTempleCaptured",
                "stat:SkyTempleShotsFired",
            }
        ),
    ),
    MapSignature(
        "SnowBrawl",
        (256, 216),
        frozenset(),
        inferable=False,
        reason=(
            "No replay of this map. Same size as Cursed Hollow and no unit id "
            "distinct from it."
        ),
    ),
    MapSignature(
        "ArenaModeSkyTemple",
        (256, 256),
        frozenset(),
        inferable=False,
        reason=(
            "No replay of this map. Game data shares its temple units with "
            "Sky Temple."
        ),
    ),
    MapSignature(
        "Crypts",
        (248, 216),
        frozenset({"stat:SoulEatersSpawned"}),
    ),
    MapSignature(
        "TowersOfDoom",
        (256, 216),
        frozenset(
            {
                "stat:Altar Captured",
                "stat:Six Town Event Start",
                "stat:Town Captured",
            }
        ),
    ),
    # game-data-sourced, unconfirmed by replay
    MapSignature(
        "TrialGrounds",
        (136, 80),
        frozenset(
            {
                "unit:Artifact",
                "unit:SafeZoneMapUnit",
                "unit:TrGrRavenLordTribute",
            }
        ),
    ),
    MapSignature(
        "Volskaya",
        (248, 208),
        frozenset(
            {
                "stat:VolskayaCapturePointComplete",
                "stat:VolskayaCapturePointSpawned",
            }
        ),
    ),
    MapSignature(
        "Warhead Junction",
        (256, 248),
        frozenset(
            {
                "stat:WarheadJunctionNukeCollected",
                "stat:WarheadJunctionNukeDropped",
                "stat:WarheadJunctionNukeFired",
                "stat:WarheadJunctionNukesSpawned",
            }
        ),
    ),
)


def _names_by_id():
    payload = json.loads(_DATA.read_text(encoding="utf-8"))
    return {item["id"]: item["name"] for item in payload["maps"]}


_NAMES = _names_by_id()


def catalog_ids():
    """Ids in ``data/maps.json``, in catalog order."""

    payload = json.loads(_DATA.read_text(encoding="utf-8"))
    return tuple(item["id"] for item in payload["maps"])


def _as_size(map_size):
    """Return ``(x, y)`` or ``None`` when the size is missing."""

    if isinstance(map_size, dict):
        raw_x = map_size.get("x")
        raw_y = map_size.get("y")
    elif isinstance(map_size, (tuple, list)) and len(map_size) == 2:
        raw_x, raw_y = map_size
    else:
        return None
    if isinstance(raw_x, bool) or isinstance(raw_y, bool):
        return None
    if isinstance(raw_x, int) and isinstance(raw_y, int):
        return (raw_x, raw_y)
    return None


def _as_markers(markers):
    if not markers:
        return frozenset()
    return frozenset(item for item in markers if isinstance(item, str) and item)


def _size_compatible(expected, observed):
    if expected is None or observed is None:
        return True
    return expected == observed


def matching_signatures(map_size, markers):
    """Inferable entries whose size fits and that own an observed marker."""

    observed_size = _as_size(map_size)
    observed = _as_markers(markers)
    if not observed:
        return ()
    found = []
    for entry in SIGNATURES:
        if not entry.inferable:
            continue
        if not _size_compatible(entry.map_size, observed_size):
            continue
        if entry.markers.isdisjoint(observed):
            continue
        found.append(entry)
    return tuple(found)


def infer_map(map_size, markers):
    """Return the one matching signature, or ``None``.

    A signature matches when it is inferable, its size equals ``map_size``
    or either size is unknown, and at least one of its markers was observed.
    Zero matches and two or more matches return ``None``.
    """

    found = matching_signatures(map_size, markers)
    if len(found) == 1:
        return found[0]
    return None


def _inferred_from(entry, map_size, markers):
    """Sorted markers that selected ``entry``.

    The list is the signature markers that were observed (``stat:`` and
    ``unit:``). ``size:WxH`` is included when the observed size equals the
    signature size. The server stores this list as ``map_inferred_from``.
    """

    matched = list(entry.markers & _as_markers(markers))
    observed = _as_size(map_size)
    if entry.map_size is not None and observed == entry.map_size:
        matched.append("size:%dx%d" % (observed[0], observed[1]))
    matched.sort()
    return matched


# Resolutions ``resolve_map`` leaves without one catalog map. ``verified``
# and ``conflict`` are never replaced.
_UNRESOLVED = frozenset({"unknown", "ambiguous"})


def apply_inferred_map(fields, map_size, markers):
    """Fill one catalog map when ``resolve_map`` did not.

    ``verified`` and ``conflict`` are returned as given. Zero matches and
    two or more matches are returned as given, with no ``map_inferred_from``
    key. One match sets the catalog name and id, ``map_resolution`` to
    ``inferred``, and ``map_inferred_from`` to the sorted matched markers.
    ``map_localized`` and ``map_token`` stay as ``resolve_map`` left them.
    """

    if fields.get("map_resolution") not in _UNRESOLVED:
        return fields
    inferred = infer_map(map_size, markers)
    if inferred is None:
        return fields
    name = _NAMES.get(inferred.map_id)
    if not isinstance(name, str) or not name:
        return fields
    evidence = _inferred_from(inferred, map_size, markers)
    if not evidence:
        return fields
    updated = dict(fields)
    updated["map"] = name
    updated["map_id"] = inferred.map_id
    updated["map_resolution"] = "inferred"
    updated["map_inferred_from"] = evidence
    return updated


def _objective_names(events):
    names = []
    for row in events.get("objectives") or ():
        if not isinstance(row, dict):
            continue
        name = row.get("name")
        if isinstance(name, str) and name:
            names.append(name)
    return names


def _unit_names(spatial):
    names = []
    if not isinstance(spatial, dict):
        return names
    for row in spatial.get("unitEvents") or ():
        if not isinstance(row, dict):
            continue
        name = row.get("type")
        if isinstance(name, str) and name:
            names.append(name)
    return names


def detail_observation(events, spatial):
    """``(map_size, markers)`` from a ``parse_replay`` digest.

    ``events`` is the match digest (``objectives`` and ``map_size``).
    ``spatial`` is the unit log, or ``None`` when game events were not
    read. A missing size or an empty marker set stays unknown.
    """

    event_obj = events if isinstance(events, dict) else {}
    return (
        _size_value(event_obj),
        markers_from_parts(
            _objective_names(event_obj),
            _unit_names(spatial if isinstance(spatial, dict) else None),
        ),
    )


def markers_from_parts(objective_names, unit_names):
    """``stat:`` and ``unit:`` tokens for one match. Talent stats stay in the set.

    ``EndOfGameRegenMasterStacks`` may be present. No signature lists it, so
    it cannot select a map.
    """

    markers = set()
    for name in objective_names or ():
        if isinstance(name, str) and name:
            markers.add("stat:" + name)
    for name in unit_names or ():
        if isinstance(name, str) and name:
            markers.add("unit:" + name)
    return frozenset(markers)


def _events_of(payload):
    events = payload.get("events")
    if isinstance(events, dict):
        return events
    return payload


def _spatial_of(payload):
    spatial = payload.get("spatial")
    if isinstance(spatial, dict):
        return spatial
    return None


def _size_value(source):
    """Size from one object.

    Stored rows use ``mapSize``. The parser digest emits ``map_size``
    (``build_detail`` copies the spatial ``mapSize`` onto that key), so
    that name is the fallback.
    """

    if not isinstance(source, dict):
        return None
    if source.get("mapSize") is not None:
        return source.get("mapSize")
    return source.get("map_size")


def observation_from_parsed(payload):
    """Title, tracker token, size, and markers from a stored parse.

    Prefer ``map_localized`` and ``map_token``. ``map`` / ``map_name`` and
    ``map_id`` fill in when a stored row omitted the raw title or token.
    Size prefers ``mapSize``, then the parser's ``map_size``.
    """

    if not isinstance(payload, dict):
        raise TypeError("parsed match must be an object")
    title = payload.get("map_localized")
    if not isinstance(title, str) or not title:
        title = payload.get("map")
    if not isinstance(title, str) or not title:
        title = payload.get("map_name")
    if not isinstance(title, str):
        title = payload.get("title") if isinstance(payload.get("title"), str) else ""
    token = payload.get("map_token")
    if not isinstance(token, str) or not token:
        token = payload.get("map_id") if isinstance(payload.get("map_id"), str) else ""
    events = _events_of(payload)
    size = _size_value(events)
    if size is None and events is not payload:
        size = _size_value(payload)
    markers = markers_from_parts(_objective_names(events), _unit_names(_spatial_of(payload)))
    return title, token, size, markers


def _report(title, map_token, map_size, markers):
    english, localized, map_id, resolution = resolve_map(title, map_token)
    matches = matching_signatures(map_size, markers)
    inferred = matches[0] if len(matches) == 1 else None
    observed = _as_markers(markers)
    matched = ()
    if inferred is not None:
        matched = tuple(sorted(inferred.markers & observed))
    inferred_id = None if inferred is None else inferred.map_id
    disagreement = (
        resolution == "verified" and inferred_id is not None and inferred_id != map_id
    )
    size = _as_size(map_size)
    return {
        "resolve_map": {
            "map": english,
            "map_localized": localized,
            "map_id": map_id,
            "map_resolution": resolution,
        },
        "infer_map": inferred_id,
        "infer_name": None if inferred_id is None else _NAMES.get(inferred_id),
        "matches": [entry.map_id for entry in matches],
        "disagreement": disagreement,
        "map_size": None if size is None else [size[0], size[1]],
        "observed_markers": sorted(observed),
        "matched_markers": list(matched),
    }


def audit_observation(title, map_token, map_size, markers):
    """Report ``resolve_map`` beside ``infer_map`` for one observation.

    The return value is not a parse result. Parser output is unchanged.
    """

    return _report(title, map_token, map_size, markers)


def audit_parsed(payload):
    """Audit one stored parse object. Players are not read or returned."""

    title, token, size, markers = observation_from_parsed(payload)
    return _report(title, token, size, markers)


def _unit_names_from_replay(path):
    from .parse import text
    from ._archive import ReplaySource

    names = set()
    with ReplaySource(path) as replay:
        for event in replay.tracker_events():
            raw = event.get("m_unitTypeName")
            if not isinstance(raw, (str, bytes)):
                continue
            name = text(raw)
            if isinstance(name, str) and name:
                names.add(name)
    return names


def audit_replay(path):
    """Audit one replay file. Does not add fields to the parse result."""

    from .parse import parse_replay

    parsed = parse_replay(path, game_events="off")
    title, token, size, markers = observation_from_parsed(parsed)
    markers = markers | markers_from_parts((), _unit_names_from_replay(path))
    return _report(title, token, size, markers)


def _load_parsed(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        return [data]
    raise ValueError("parsed match JSON must be an object or a list")


def _looks_like_json(path):
    if path.suffix.lower() == ".json":
        return True
    if path.suffix.lower() == ".stormreplay":
        return False
    try:
        with path.open("rb") as handle:
            start = handle.read(64).lstrip()
    except OSError:
        return False
    return start.startswith((b"{", b"["))


def audit_path(path):
    """Audit a replay file or a stored parse JSON file."""

    file_path = Path(path)
    name = file_path.name
    try:
        if _looks_like_json(file_path):
            reports = []
            for payload in _load_parsed(file_path):
                report = audit_parsed(payload)
                report["file"] = name
                reports.append(report)
            return reports
        report = audit_replay(file_path)
    except Exception as exc:
        return [{"file": name, "error": type(exc).__name__, "disagreement": False}]
    report["file"] = name
    return [report]


def _parser():
    parser = argparse.ArgumentParser(
        prog="python -m stormmeta_parser.map_signatures",
        description="Audit map inference without changing parser output.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    audit = sub.add_parser(
        "audit",
        help="compare infer_map with resolve_map for a replay or parsed JSON",
    )
    audit.add_argument(
        "paths",
        nargs="+",
        metavar="PATH",
        help="a .StormReplay or a stored parse JSON object",
    )
    return parser


def main(argv=None):
    """Print audit JSON. Return 1 when a file fails or a verified map disagrees."""

    args = _parser().parse_args(argv)
    reports = []
    for raw in args.paths:
        reports.extend(audit_path(raw))
    json.dump(reports, sys.stdout, indent=2, ensure_ascii=False, allow_nan=False)
    sys.stdout.write("\n")
    failed = any(item.get("error") or item.get("disagreement") for item in reports)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
