"""English map names from the tracker id and the client-language catalog."""

import json
from pathlib import Path

from stormmeta_parser.maps import map_fields, resolve_map

_DATA = Path(__file__).resolve().parents[1] / "stormmeta_parser" / "data" / "maps.json"
_CATALOG = json.loads(_DATA.read_text(encoding="utf-8"))
_INFERNAL = next(item for item in _CATALOG["maps"] if item["name"] == "Infernal Shrines")
_SNOW = next(item for item in _CATALOG["maps"] if item["name"] == "Snow Brawl")
_ALTERAC = next(item for item in _CATALOG["maps"] if item["name"] == "Alterac Pass")
_UNRECOGNIZED = "Not A Real Battleground"


def _shared_tokens():
    grouped = {}
    for item in _CATALOG["maps"]:
        for token in item.get("tokens") or ():
            grouped.setdefault(token, []).append(item)
    return {
        token: items
        for token, items in grouped.items()
        if len({item["name"] for item in items}) > 1
    }


def test_chinese_infernal_shrines_uses_the_map_id():
    english, localized, map_id, resolution = resolve_map("炼狱圣坛", "Shrines")
    assert english == "Infernal Shrines"
    assert localized == "炼狱圣坛"
    assert map_id == "Shrines"
    assert resolution == "verified"


def test_every_client_language_of_infernal_shrines_resolves_without_an_id():
    assert _INFERNAL["names"]["zhCN"] == "炼狱圣坛"
    assert len(_INFERNAL["names"]) == 12
    for title in _INFERNAL["names"].values():
        english, localized, map_id, resolution = resolve_map(title, None)
        assert english == "Infernal Shrines"
        assert localized == title
        assert map_id == "Shrines"
        assert resolution == "verified"


def test_shared_map_id_uses_the_localized_title():
    title = _SNOW["names"]["zhCN"]
    english, localized, map_id, resolution = resolve_map(title, "CursedHollow")
    assert english == "Snow Brawl"
    assert localized == title
    assert map_id == "SnowBrawl"
    assert resolution == "verified"
    english, _, map_id, resolution = resolve_map("诅咒谷", "CursedHollow")
    assert english == "Cursed Hollow"
    assert map_id == "CursedHollow"
    assert resolution == "verified"


def test_shared_token_with_a_recognized_variant_stays_that_variant():
    shared = _shared_tokens()
    assert set(shared) == {"CursedHollow", "DeadmansHoldout", "HauntedWoods", "Volskaya"}
    for token, items in shared.items():
        for item in items:
            for title in (item["names"]["enUS"], item["names"]["zhCN"]):
                english, localized, map_id, resolution = resolve_map(title, token)
                assert english == item["name"]
                assert localized == title
                assert map_id == item["id"]
                assert resolution == "verified"


def test_shared_token_with_an_unrecognized_title_is_not_one_map():
    for token, items in _shared_tokens().items():
        names = {item["name"] for item in items}
        ids = {item["id"] for item in items}
        for title in (_UNRECOGNIZED, "", "   "):
            fields = map_fields(title, token)
            assert fields["map"] is None
            assert fields["map_id"] is None
            assert fields["map"] not in names
            assert fields["map_id"] not in ids
            assert fields["map_resolution"] == "ambiguous"
            assert fields["map_token"] == token
            assert fields["map"] != fields["map_localized"]


def test_conflicting_known_title_and_token_have_no_canonical_map():
    fields = map_fields(_ALTERAC["names"]["enUS"], "Shrines")
    assert fields["map"] is None
    assert fields["map_id"] is None
    assert fields["map_localized"] == "Alterac Pass"
    assert fields["map_token"] == "Shrines"
    assert fields["map_resolution"] == "conflict"
    assert fields["map"] != "Alterac Pass"
    assert fields["map"] != "Infernal Shrines"
    assert fields["map_id"] != "AlteracPass"
    assert fields["map_id"] != "Shrines"

    outside = map_fields(_ALTERAC["names"]["zhCN"], "CursedHollow")
    assert outside["map"] is None
    assert outside["map_id"] is None
    assert outside["map_localized"] == _ALTERAC["names"]["zhCN"]
    assert outside["map_token"] == "CursedHollow"
    assert outside["map_resolution"] == "conflict"
    assert outside["map"] != outside["map_localized"]


def test_unique_token_with_an_unrecognized_title_stays_that_map():
    english, localized, map_id, resolution = resolve_map(_UNRECOGNIZED, "Shrines")
    assert english == "Infernal Shrines"
    assert localized == _UNRECOGNIZED
    assert map_id == "Shrines"
    assert resolution == "verified"


def test_unknown_title_is_kept():
    assert resolve_map("Not A Map", None) == ("Not A Map", "Not A Map", None, "unknown")
    assert resolve_map("Not A Map", "CustomMap") == (
        "Not A Map",
        "Not A Map",
        "CustomMap",
        "unknown",
    )


def test_map_fields_do_not_substitute_a_catalog_map_from_the_display_label():
    ambiguous = map_fields(_UNRECOGNIZED, "Volskaya")
    conflict = map_fields("Alterac Pass", "Shrines")
    for fields in (ambiguous, conflict):
        assert fields["map"] is None
        assert fields["map_id"] is None
        assert fields["map"] != fields["map_localized"]
        assert fields["map_resolution"] in {"ambiguous", "conflict"}
