"""Lobby identity that the tracker does not carry.

Hero display names in ``replay.details`` follow the client's language. The
English name comes from attribute 4002 (the 4-character hero id) or the lobby
hyperlink, and only replaces the details string when that string is not
already ASCII. English fixtures keep the details spelling, including
``Kael'thas`` and ``Butcher``.

Account level is not a verified attribute. 3012 is the same padded number on
every slot, including AI, so it is not stored. Attribute 4008 stays the
account hero level even when ARAM writes 1. The lobby mastery tier is a
separate 1-based tier for the hero, not that level.
"""

import json
import re
from pathlib import Path

from .codec import REGION_NAMES
from .parse import text

_ATTR_HERO = 4002
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_COSMETIC_FIELDS = (
    ("m_skin", "skin"),
    ("m_mount", "mount"),
    ("m_banner", "banner"),
    ("m_spray", "spray"),
    ("m_voiceLine", "voiceLine"),
    ("m_announcerPack", "announcer"),
)


def _catalog():
    path = Path(__file__).resolve().parent / "data" / "heroes.json"
    if not path.is_file():
        return {}, {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return {}, {}
    by_attribute = payload.get("byAttribute") if isinstance(payload.get("byAttribute"), dict) else {}
    by_link = payload.get("byLink") if isinstance(payload.get("byLink"), dict) else {}
    return by_attribute, by_link


_BY_ATTRIBUTE, _BY_LINK = _catalog()


def english_hero_name(details_name, hero_id, hero_link):
    """Keep an ASCII details name. Map anything else through the catalog."""

    if isinstance(details_name, str) and details_name.strip() and details_name.isascii():
        return details_name
    record = _BY_ATTRIBUTE.get(hero_id) if isinstance(hero_id, str) else None
    if isinstance(record, dict):
        name = record.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
    linked = _BY_LINK.get(hero_link) if isinstance(hero_link, str) else None
    if isinstance(linked, str) and linked.strip():
        return linked.strip()
    return details_name


def humanize_cosmetic(raw, hero_link):
    rest = raw or ""
    if hero_link and rest.startswith(hero_link) and len(rest) > len(hero_link):
        rest = rest[len(hero_link) :]
    rest = rest.replace("_", " ")
    spaced = _CAMEL_BOUNDARY.sub(" ", rest).strip()
    return " ".join(spaced.split()) or raw


def apply_identity(players, attributes, initdata):
    """Fill hero ids, region, clan, cosmetics, and the mastery tier."""

    slots = _lobby_slots(initdata)
    users = _user_initial(initdata)
    scopes = (attributes or {}).get("scopes") or {}
    for player in players:
        slot = player.get("slot")
        if not isinstance(slot, int):
            continue
        original = player.get("hero")
        raw_hero_id = _attribute(scopes, slot + 1, _ATTR_HERO)
        lobby = _slot_for(slots, slot)
        hero_link = text(lobby.get("m_hero")) if lobby else None
        if hero_link == "":
            hero_link = None
        hero_id = _played_hero_id(raw_hero_id, original, hero_link)
        player["hero_localized"] = original
        player["hero_id"] = hero_id
        player["hero_link"] = hero_link
        renamed = english_hero_name(original, hero_id, hero_link)
        if isinstance(renamed, str) and renamed.strip():
            player["hero"] = renamed
        region = (player.get("toon") or {}).get("region")
        if isinstance(region, bool) or not isinstance(region, int):
            region = None
        clan = _clan_tag(users, lobby)
        player["extras"] = {
            "hero_id": hero_id,
            "attribute_hero_id": raw_hero_id,
            "hero_link": hero_link,
            "hero_localized": original,
            "hero_mastery_tier": _mastery_tier(lobby, hero_id),
            "mastery_tiers": _mastery_tiers(lobby),
            "region": region,
            "region_name": REGION_NAMES.get(region),
            "clan_tag": clan,
            "account_level": None,
            "has_boost": bool(lobby.get("m_hasActiveBoost")) if lobby else None,
            "silence_penalty": bool(lobby.get("m_hasSilencePenalty")) if lobby else None,
            "voice_silence_penalty": bool(lobby.get("m_hasVoiceSilencePenalty")) if lobby else None,
            "cosmetics": _cosmetics(lobby, hero_link),
            "bans": _attribute_bans(scopes),
            "awards": {},
            "score": {},
            "scoreboard": {},
            "ping_count": 0,
            "chat_count": 0,
            "ping_types": {},
        }


def _attribute(scopes, scope_id, attr_id):
    scope = scopes.get(scope_id) or {}
    entries = scope.get(attr_id) or []
    if not entries:
        return None
    raw = text(entries[0].get("value"))
    if not raw or not str(raw).strip():
        return None
    return str(raw).strip()


def _lobby_slots(initdata):
    if not isinstance(initdata, dict):
        return []
    sync = initdata.get("m_syncLobbyState") or {}
    lobby = sync.get("m_lobbyState") or {}
    slots = lobby.get("m_slots")
    return slots if isinstance(slots, list) else []


def _user_initial(initdata):
    if not isinstance(initdata, dict):
        return []
    sync = initdata.get("m_syncLobbyState") or {}
    users = sync.get("m_userInitialData")
    return users if isinstance(users, list) else []


def _slot_for(slots, slot_index):
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        working = slot.get("m_workingSetSlotId")
        if working == slot_index:
            return slot
    if 0 <= slot_index < len(slots) and isinstance(slots[slot_index], dict):
        return slots[slot_index]
    return None


def _clan_tag(users, lobby):
    if not lobby:
        return None
    user_id = lobby.get("m_userId")
    if isinstance(user_id, bool) or not isinstance(user_id, int):
        return None
    if user_id < 0 or user_id >= len(users) or not isinstance(users[user_id], dict):
        return None
    tag = text(users[user_id].get("m_clanTag"))
    if not tag or not str(tag).strip():
        return None
    return str(tag).strip()


def _played_hero_id(raw_hero_id, details_name, hero_link):
    """Id of the hero that spawned.

    The details name is that hero when the client wrote an English catalog
    name. ARAM can leave attribute 4002 and the lobby hyperlink on the hero
    the player queued as, which is not the one that spawned. A non-English
    details string is not in the catalog, so 4002 is kept when it matches the
    lobby link, and otherwise the lobby link is mapped back to an id.
    """

    if details_name:
        for attr, record in _BY_ATTRIBUTE.items():
            if isinstance(record, dict) and record.get("name") == details_name:
                return attr
    if _link_matches(raw_hero_id, hero_link):
        return raw_hero_id
    for attr, record in _BY_ATTRIBUTE.items():
        if isinstance(record, dict) and hero_link and record.get("link") == hero_link:
            return attr
    return raw_hero_id


def _link_matches(hero_id, hero_link):
    record = _BY_ATTRIBUTE.get(hero_id) if isinstance(hero_id, str) else None
    if not isinstance(record, dict) or not hero_link:
        return False
    return record.get("link") == hero_link


def _mastery_tiers(lobby):
    if not lobby:
        return []
    tiers = lobby.get("m_heroMasteryTiers")
    if not isinstance(tiers, list):
        return []
    found = []
    for item in tiers:
        if not isinstance(item, dict):
            continue
        hero = text(item.get("m_hero"))
        tier = item.get("m_tier")
        if not hero or isinstance(tier, bool) or not isinstance(tier, int):
            continue
        found.append({"hero_id": hero, "tier": tier})
    return found


def _attribute_bans(scopes):
    """Draft ban slots. Global attributes hold 4-letter hero codes in id order."""

    scope = scopes.get(16) or {}
    bans = []
    for attr_id in sorted(scope):
        if not isinstance(attr_id, int) or attr_id < 4020 or attr_id > 4060:
            continue
        raw = _attribute(scopes, 16, attr_id)
        if not raw or len(raw) != 4 or not raw.isascii():
            continue
        record = _BY_ATTRIBUTE.get(raw)
        if not isinstance(record, dict):
            continue
        bans.append({"code": raw, "hero": record.get("name") or raw, "attribute": attr_id})
    return bans


def _mastery_tier(lobby, hero_id):
    if not lobby or not hero_id:
        return None
    tiers = lobby.get("m_heroMasteryTiers")
    if not isinstance(tiers, list):
        return None
    for item in tiers:
        if not isinstance(item, dict):
            continue
        if text(item.get("m_hero")) != hero_id:
            continue
        tier = item.get("m_tier")
        if isinstance(tier, bool) or not isinstance(tier, int):
            return None
        return tier
    return None


def _cosmetics(lobby, hero_link):
    if not lobby:
        return {}
    found = {}
    for field, name in _COSMETIC_FIELDS:
        raw = text(lobby.get(field))
        if not raw or not str(raw).strip():
            continue
        raw = str(raw).strip()
        found[name] = {"id": raw, "name": humanize_cosmetic(raw, hero_link)}
    return found
