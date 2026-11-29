"""English battleground names from a language-independent map id.

``replay.details`` ``m_title`` follows the client language (炼狱圣坛 on a
Chinese Infernal Shrines replay). Tracker stat events write ``Map`` on
``EndOfGameTalentChoices`` and ``MapID`` on spray, voice-line, and wheel
events. Those strings are the battleground id (``Shrines``), not the title.

The catalog is the Heroes of the Storm map gamestrings for all 12 client
languages (deDE, enUS, esES, esMX, frFR, itIT, koKR, plPL, ptBR, ruRU, zhCN,
zhTW), keyed by that id and by ``mapLink``. A title is used when the id is
missing or shared by more than one battleground (Snow Brawl reuses
``CursedHollow``). An unknown title is kept as written.
"""

import json
from pathlib import Path


def _catalog():
    path = Path(__file__).resolve().parent / "data" / "maps.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    by_token = {}
    by_localized = {}
    id_by_name = {}
    primary = {}
    for item in payload["maps"]:
        name = item["name"]
        ident = item["id"]
        id_by_name[name] = ident
        if item.get("primary"):
            primary[ident] = name
        for token in item.get("tokens") or ():
            if not token:
                continue
            names = by_token.setdefault(token, [])
            if name in names:
                continue
            if item.get("primary"):
                names.insert(0, name)
            else:
                names.append(name)
        for local in (item.get("names") or {}).values():
            if isinstance(local, str) and local:
                by_localized[local] = name
    return by_token, by_localized, id_by_name, primary


_BY_TOKEN, _BY_LOCALIZED, _ID_BY_NAME, _PRIMARY = _catalog()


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
    """Return ``(english_name, localized_title, map_id)``.

    ``map_id`` is the catalog id when the battleground is known, the raw
    tracker token when it is not, and ``None`` when neither is present.
    """

    localized = title.strip() if isinstance(title, str) else ""
    token = map_token.strip() if isinstance(map_token, str) else ""
    names = tuple(_BY_TOKEN.get(token, ()))
    if len(names) == 1:
        english = names[0]
    elif names:
        from_title = _BY_LOCALIZED.get(localized)
        english = from_title if from_title in names else _PRIMARY.get(token, names[0])
    else:
        english = _BY_LOCALIZED.get(localized) or localized
    ident = _ID_BY_NAME.get(english)
    if ident is None and token and english == localized:
        ident = token
    return english, localized, ident or None
