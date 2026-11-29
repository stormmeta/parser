"""English map names from the tracker id and the client-language catalog."""

import json
from pathlib import Path

from stormmeta_parser.maps import resolve_map

_DATA = Path(__file__).resolve().parents[1] / "stormmeta_parser" / "data" / "maps.json"
_CATALOG = json.loads(_DATA.read_text(encoding="utf-8"))
_INFERNAL = next(item for item in _CATALOG["maps"] if item["name"] == "Infernal Shrines")
_SNOW = next(item for item in _CATALOG["maps"] if item["name"] == "Snow Brawl")


def test_chinese_infernal_shrines_uses_the_map_id():
    english, localized, map_id = resolve_map("炼狱圣坛", "Shrines")
    assert english == "Infernal Shrines"
    assert localized == "炼狱圣坛"
    assert map_id == "Shrines"


def test_every_client_language_of_infernal_shrines_resolves_without_an_id():
    assert _INFERNAL["names"]["zhCN"] == "炼狱圣坛"
    assert len(_INFERNAL["names"]) == 12
    for title in _INFERNAL["names"].values():
        english, localized, map_id = resolve_map(title, None)
        assert english == "Infernal Shrines"
        assert localized == title
        assert map_id == "Shrines"


def test_shared_map_id_uses_the_localized_title():
    title = _SNOW["names"]["zhCN"]
    english, localized, map_id = resolve_map(title, "CursedHollow")
    assert english == "Snow Brawl"
    assert localized == title
    assert map_id == "SnowBrawl"
    english, _, map_id = resolve_map("诅咒谷", "CursedHollow")
    assert english == "Cursed Hollow"
    assert map_id == "CursedHollow"


def test_unknown_title_is_kept():
    assert resolve_map("Not A Map", None) == ("Not A Map", "Not A Map", None)
    assert resolve_map("Not A Map", "CustomMap") == ("Not A Map", "Not A Map", "CustomMap")
