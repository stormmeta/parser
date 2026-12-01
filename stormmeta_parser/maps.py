"""English battleground names from a language-independent map id.

``replay.details`` ``m_title`` follows the client language (炼狱圣坛 on a
Chinese Infernal Shrines replay). Tracker stat events write ``Map`` on
``EndOfGameTalentChoices`` and ``MapID`` on spray, voice-line, and wheel
events. Those strings are the battleground id (``Shrines``), not the title.

The catalog is the Heroes of the Storm map gamestrings for all 12 client
languages (deDE, enUS, esES, esMX, frFR, itIT, koKR, plPL, ptBR, ruRU, zhCN,
zhTW), keyed by that id and by ``mapLink``.

A catalog battleground is verified only in these cases:

- A tracker token that belongs to exactly one battleground selects it,
  unless the title is a different known battleground.
- A title that matches one localized catalog name selects it when the token
  is missing, unknown, or one of that same battleground's tokens.
- A token shared by several battlegrounds (``CursedHollow``, ``Volskaya``,
  ``HauntedWoods``, ``DeadmansHoldout``) selects a variant only when the
  title matches one of those variants. It does not fall back to a primary
  or first-registered map.

Game mode cannot establish a variant. ``m_ammId`` is the queue (Quick Match,
Brawl, Storm League, and the rest), not a battleground. Brawl is not Snow
Brawl, and a standard mode is not the primary map that shares a token.

Anything else is not a verified catalog battleground. The title stays in
``map_localized`` and the raw tracker token stays available as evidence.
``ambiguous`` means the shared token was not selected by the title, so
``map`` and ``map_id`` are null. ``conflict`` means the title and the token
identify two different known battlegrounds, so ``map`` and ``map_id`` are null.
``unknown`` means the title matched no catalog map; ``map`` stays that
title, and ``map_id`` is the raw token when one was present.

``map_fields`` is this decision only. ``parse_replay`` may replace
``unknown`` or ``ambiguous`` with ``inferred`` when one map signature
matches. ``verified`` and ``conflict`` stay as they are here.
"""

import json
from pathlib import Path


def _catalog():
    path = Path(__file__).resolve().parent / "data" / "maps.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    by_token = {}
    by_localized = {}
    id_by_name = {}
    for item in payload["maps"]:
        name = item["name"]
        ident = item["id"]
        id_by_name[name] = ident
        for token in item.get("tokens") or ():
            if not token:
                continue
            names = by_token.setdefault(token, [])
            if name not in names:
                names.append(name)
        for local in (item.get("names") or {}).values():
            if isinstance(local, str) and local:
                by_localized[local] = name
    return by_token, by_localized, id_by_name


_BY_TOKEN, _BY_LOCALIZED, _ID_BY_NAME = _catalog()


def map_token_from_events(events):
    """Return the tracker Map id, preferring ``Map`` over ``MapID``."""

    from .parse import text

    found_map = None
    found_id = None
    for event in events or ():
        for row in event.get("m_stringData") or ():
            key = text(row.get("m_key"))
            value = text(row.get("m_value"))
            if not value:
                continue
            if key == "Map" and found_map is None:
                found_map = value
            elif key == "MapID" and found_id is None:
                found_id = value
        if found_map is not None and found_id is not None:
            break
    return found_map or found_id


def resolve_map(title, map_token):
    """Return ``(english_name, localized_title, map_id, resolution)``.

    ``resolution`` is ``verified``, ``ambiguous``, ``conflict``, or
    ``unknown``. ``english_name`` and ``map_id`` are the catalog battleground
    only when ``resolution`` is ``verified``. Both are ``None`` for
    ``ambiguous`` and ``conflict``. For ``unknown``, ``english_name`` is the
    title as written and ``map_id`` is the raw tracker token, or ``None``
    when the replay had no token.
    """

    localized = title.strip() if isinstance(title, str) else ""
    token = map_token.strip() if isinstance(map_token, str) else ""
    names = tuple(_BY_TOKEN.get(token, ()))
    from_title = _BY_LOCALIZED.get(localized) if localized else None
    if len(names) == 1:
        english = names[0]
        if from_title is not None and from_title != english:
            return None, localized, None, "conflict"
        return english, localized, _ID_BY_NAME.get(english), "verified"
    if len(names) > 1:
        if from_title in names:
            return from_title, localized, _ID_BY_NAME.get(from_title), "verified"
        if from_title is not None:
            return None, localized, None, "conflict"
        return None, localized, None, "ambiguous"
    if from_title is not None:
        return from_title, localized, _ID_BY_NAME.get(from_title), "verified"
    return localized, localized, token or None, "unknown"


def map_fields(title, map_token):
    """Match fields for one replay title and tracker token.

    ``map`` and ``map_id`` are left null unless the battleground is verified.
    The display title stays in ``map_localized`` and is not copied into
    ``map`` for an ambiguous or conflicting replay. ``map_token`` keeps the
    raw tracker token either way.
    """

    english, localized, map_id, resolution = resolve_map(title, map_token)
    token = map_token.strip() if isinstance(map_token, str) else ""
    return {
        "map": english,
        "map_localized": localized,
        "map_id": map_id,
        "map_token": token or None,
        "map_resolution": resolution,
    }
