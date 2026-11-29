"""Readable HotS talent names.

The ids in a replay (``AbathurReinforcedCarapace``) are catalog links, not the
names a player sees. ``data/talent_names.json`` maps those links to the names
published by heroespatchnotes/heroes-talents (``talentTreeId``, with
``tooltipId`` as an alias). The file is generated from that repo's ``hero/*.json``
trees. An id that is not in the file is split into words so a new talent still
shows up as text instead of a raw catalog link.
"""

import json
import re
from pathlib import Path

_TIER_LEVEL = {1: 1, 2: 4, 3: 7, 4: 10, 5: 13, 6: 16, 7: 20}
_NOISE_PREFIXES = ("Mastery", "HeroicAbility", "Talent")
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def _load_names():
    path = Path(__file__).resolve().parent / "data" / "talent_names.json"
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return {}
    return payload


_NAMES = _load_names()


def tier_level(tier):
    """Talent tier 1..7 is selected at hero level 1, 4, 7, 10, 13, 16, 20."""

    if isinstance(tier, bool) or not isinstance(tier, int):
        return None
    return _TIER_LEVEL.get(tier)


def talent_display_name(talent_id, hero=None):
    """Return the player-facing name for a catalog talent id."""

    record = _NAMES.get(talent_id)
    if isinstance(record, dict):
        name = record.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
    return _humanize(talent_id, hero)


def _hero_link_prefixes():
    """Hyperlink ids, longest first, so an unknown talent still drops the hero."""

    path = Path(__file__).resolve().parent / "data" / "heroes.json"
    if not path.is_file():
        return ()
    payload = json.loads(path.read_text(encoding="utf-8"))
    links = payload.get("byLink") if isinstance(payload, dict) else None
    if not isinstance(links, dict):
        return ()
    return tuple(sorted((key for key in links if isinstance(key, str) and key), key=len, reverse=True))


_HERO_LINKS = _hero_link_prefixes()


def _humanize(talent_id, hero):
    rest = talent_id or ""
    prefixes = []
    compact = "".join(ch for ch in (hero or "") if ch.isalnum())
    if compact:
        prefixes.append(compact)
    prefixes.extend(_HERO_LINKS)
    for prefix in prefixes:
        if prefix and rest.startswith(prefix) and len(rest) > len(prefix):
            rest = rest[len(prefix) :]
            break
    for prefix in _NOISE_PREFIXES:
        if rest.startswith(prefix):
            rest = rest[len(prefix) :]
            break
    spaced = _CAMEL_BOUNDARY.sub(" ", rest).strip()
    return spaced or talent_id
