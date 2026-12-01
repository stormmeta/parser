"""BattleTag and party binding when a display name is not unique.

Synthetic lobby bytes only. A length-prefixed ``Name#1234`` is the record
the parser already accepts: ``0x20`` queued alone, ``0x10`` plus 8 bytes
queued in a party.
"""

from stormmeta_parser.battlelobby import battletag_and_party
from stormmeta_parser.parse import _attach_profile

_PARTY_A = b"aaaaaaaa"
_PARTY_B = b"bbbbbbbb"


def _record(name, number, party=None):
    """One length-prefixed tag, solo or in ``party`` (8 bytes)."""

    tag = ("%s#%s" % (name, number)).encode("utf-8")
    prefixed = bytes([len(tag)]) + tag
    if party is None:
        return bytes([0x20]) + prefixed
    return bytes([0x10]) + party + prefixed


def _players(*names):
    return [{"slot": index, "name": name, "hero": "Tester"} for index, name in enumerate(names)]


def _levels(*values):
    return {"scopes": {index + 1: {4008: [{"value": value}]} for index, value in enumerate(values)}}


def test_two_lobby_records_for_one_name_are_not_guessed():
    blob = _record("Sam", 1001, _PARTY_A) + _record("Sam", 1002, _PARTY_B)
    assert battletag_and_party(blob, "Sam") == (None, None)


def test_repeated_identical_record_is_not_guessed():
    blob = _record("Sam", 1001, _PARTY_A) + _record("Sam", 1001, _PARTY_A)
    assert battletag_and_party(blob, "Sam") == (None, None)


def test_same_name_players_with_different_tags_and_parties_stay_unknown():
    blob = _record("Sam", 1001, _PARTY_A) + _record("Sam", 1002) + _record("Mira", 1003)
    players = _players("Sam", "Sam", "Mira")
    _attach_profile(players, _levels(b"  15", "7", "3"), blob)

    assert players[0]["battletag"] is None
    assert players[0]["party"] is None
    assert players[1]["battletag"] is None
    assert players[1]["party"] is None
    assert players[2]["battletag"] == "Mira#1003"
    assert players[2]["party"] is None
    assert [player["account_hero_level"] for player in players] == [15, 7, 3]
    assert [(player["slot"], player["name"], player["hero"]) for player in players] == [
        (0, "Sam", "Tester"),
        (1, "Sam", "Tester"),
        (2, "Mira", "Tester"),
    ]


def test_same_name_players_who_share_a_party_key_stay_unknown():
    blob = _record("Sam", 1001, _PARTY_A) + _record("Sam", 1002, _PARTY_A)
    players = _players("Sam", "Sam")
    _attach_profile(players, {}, blob)

    assert [player["battletag"] for player in players] == [None, None]
    assert [player["party"] for player in players] == [None, None]


def test_two_players_do_not_both_receive_the_only_lobby_record():
    blob = _record("Sam", 1001, _PARTY_A) + _record("Mira", 1002)
    assert battletag_and_party(blob, "Sam") == ("Sam#1001", _PARTY_A)

    players = _players("Sam", "Sam", "Mira")
    _attach_profile(players, {}, blob)
    assert [player["battletag"] for player in players] == [None, None, "Mira#1002"]
    assert [player["party"] for player in players] == [None, None, None]


def test_duplicate_lobby_record_leaves_other_players_unchanged():
    blob = (
        _record("Mira", 1001)
        + _record("Mira", 1002)
        + _record("Nova", 1003, _PARTY_B)
        + _record("Ivo", 1004, _PARTY_B)
    )
    players = _players("Mira", "Nova", "Ivo")
    _attach_profile(players, {}, blob)

    assert players[0]["battletag"] is None
    assert players[0]["party"] is None
    assert [player["battletag"] for player in players[1:]] == ["Nova#1003", "Ivo#1004"]
    assert [player["party"] for player in players[1:]] == [1, 1]


def test_unique_names_keep_tags_and_party_numbers():
    blob = (
        _record("Mira", 1001, _PARTY_A)
        + _record("Nova", 1002, _PARTY_A)
        + _record("Ivo", 1003, _PARTY_B)
        + _record("Rook", 1004, _PARTY_B)
        + _record("Æsa", 1005)
    )
    players = _players("Rook", "Ivo", "Nova", "Mira", "Æsa")
    _attach_profile(players, {}, blob)

    assert [player["battletag"] for player in players] == [
        "Rook#1004",
        "Ivo#1003",
        "Nova#1002",
        "Mira#1001",
        "Æsa#1005",
    ]
    # Party ids follow first-seen order in the player list, not the blob.
    assert [player["party"] for player in players] == [1, 1, 2, 2, None]


def test_missing_empty_and_invalid_tags_keep_the_display_name():
    players = _players("Ghost", "", None)
    _attach_profile(players, {}, _record("Mira", 1001))
    assert [player["battletag"] for player in players] == ["Ghost", "", None]
    assert [player["party"] for player in players] == [None, None, None]

    short = ("Sam#12").encode("utf-8")
    truncated = bytes([0x20, len(short)]) + short
    assert battletag_and_party(truncated, "Sam") == (None, None)
    assert battletag_and_party(b"", "Sam") == (None, None)
    assert battletag_and_party(None, "Sam") == (None, None)
    assert battletag_and_party(_record("Sam", 1001), "") == (None, None)

    players = _players("Sam")
    _attach_profile(players, {}, truncated)
    assert players[0]["battletag"] == "Sam"
    assert players[0]["party"] is None


def test_non_ascii_name_matches_once_and_is_unknown_when_repeated():
    assert battletag_and_party(_record("星野", 1001), "星野") == ("星野#1001", None)

    blob = _record("星野", 1001, _PARTY_A) + _record("星野", 1002, _PARTY_B)
    assert battletag_and_party(blob, "星野") == (None, None)
    players = _players("星野", "星野")
    _attach_profile(players, {}, blob)
    assert [player["battletag"] for player in players] == [None, None]
    assert [player["party"] for player in players] == [None, None]


def test_decoy_and_unrecognized_layout_do_not_invent_a_second_player():
    tag = "Mira#1001".encode("utf-8")
    decoy = bytes([0x00]) + tag
    blob = decoy + _record("Mira", 1002, _PARTY_A)
    assert battletag_and_party(blob, "Mira") == ("Mira#1002", _PARTY_A)

    unrecognized = bytes([0x99, len(tag)]) + tag
    assert battletag_and_party(unrecognized, "Mira") == ("Mira#1001", None)

    zero_party = bytes([0x10]) + (b"\x00" * 8) + bytes([len(tag)]) + tag
    assert battletag_and_party(zero_party, "Mira") == ("Mira#1001", None)

    three_digits = _record("Mira", 100)
    ten_digits = _record("Mira", 1234567890)
    assert battletag_and_party(three_digits, "Mira") == ("Mira#100", None)
    assert battletag_and_party(ten_digits, "Mira") == ("Mira#1234567890", None)


def test_shared_name_with_no_lobby_record_keeps_the_display_name():
    players = _players("Sam", "Sam")
    _attach_profile(players, {}, b"")
    assert [player["battletag"] for player in players] == ["Sam", "Sam"]
    assert [player["party"] for player in players] == [None, None]


def test_confirmed_parties_are_numbered_without_ambiguous_players():
    blob = (
        _record("Sam", 1001, _PARTY_A)
        + _record("Sam", 1002)
        + _record("Mira", 1003, _PARTY_B)
        + _record("Nova", 1004, _PARTY_B)
    )
    players = _players("Sam", "Sam", "Mira", "Nova")
    _attach_profile(players, {}, blob)

    assert [player["battletag"] for player in players] == [None, None, "Mira#1003", "Nova#1004"]
    assert [player["party"] for player in players] == [None, None, 1, 1]


def test_ambiguous_name_does_not_keep_a_party_with_its_only_partner():
    blob = _record("Mira", 1001, _PARTY_A) + _record("Sam", 1002, _PARTY_A) + _record("Sam", 1003)
    players = _players("Mira", "Sam", "Sam")
    _attach_profile(players, {}, blob)

    assert players[0]["battletag"] == "Mira#1001"
    assert players[0]["party"] is None
    assert [player["battletag"] for player in players[1:]] == [None, None]
    assert [player["party"] for player in players[1:]] == [None, None]
