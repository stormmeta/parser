"""Small conversions shared by the tracker extractors.

Tracker fixed-point fields are 20.12-style integers. Dividing by 4096 yields
world units, XP, and seconds that match the score screen. Unit born and died
coordinates are already world units in 0..255 and are not scaled here.
"""

from .parse import text

LOOPS_PER_SECOND = 16
FIXED_SCALE = 4096

# Battle.net region ids the Heroes client writes on the toon. Anything else
# stays a number with no name.
REGION_NAMES = {1: "US", 2: "EU", 3: "KR", 5: "CN"}


def seconds(loop, origin=0):
    """Whole seconds after ``origin`` loops. Gates-open is the in-game 0:00."""

    if isinstance(loop, bool) or not isinstance(loop, int):
        return None
    if isinstance(origin, bool) or not isinstance(origin, int):
        origin = 0
    return int(round((loop - origin) / LOOPS_PER_SECOND))


def split_unit_tag(tag):
    """Game-event unit tag. Index is ``tag >> 22``, recycle is the low 18 bits."""

    if isinstance(tag, bool) or not isinstance(tag, int):
        return None, None
    return tag >> 22, tag & 0x3FFFF


def fixed(value):
    """Decode one tracker fixed-point integer. None stays None."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    scaled = float(value) / FIXED_SCALE
    rounded = round(scaled, 2)
    if rounded == int(rounded):
        return int(rounded)
    return rounded


def number(value):
    """JSON number. Integrals stay ints."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    rounded = round(float(value), 2)
    if rounded == int(rounded):
        return int(rounded)
    return rounded


def pairs(event, field):
    raw = event.get(field)
    if not isinstance(raw, list):
        return []
    found = []
    for item in raw:
        if isinstance(item, dict):
            found.append((text(item.get("m_key")), item.get("m_value")))
    return found


def stat_parts(event):
    """Int, string, and fixed-point columns of one stat event."""

    ints = []
    for key, value in pairs(event, "m_intData"):
        if isinstance(value, bool) or not isinstance(value, int):
            continue
        ints.append((key, value))
    strings = [(key, text(value)) for key, value in pairs(event, "m_stringData")]
    fixes = []
    for key, value in pairs(event, "m_fixedData"):
        decoded = fixed(value)
        if decoded is not None:
            fixes.append((key, decoded))
    return ints, strings, fixes


def player_slot(player_id, player_count):
    """1-based tracker player id. 0 and ids past the roster are not players."""

    if isinstance(player_id, bool) or not isinstance(player_id, int):
        return None
    if player_id <= 0:
        return None
    slot = player_id - 1
    if slot >= player_count:
        return None
    return slot


def team_from_one_based(value):
    """Town and XP team ids are 1 and 2. Player ``m_teamId`` is already 0-based."""

    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 1:
        return None
    return value - 1


def team_from_fixed(value):
    """Camp ``TeamID`` is a 1-based team stored as fixed point."""

    decoded = value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    if decoded is None:
        return None
    # Callers pass an already-divided fixed value.
    team = int(round(float(decoded)))
    if team < 1:
        return None
    return team - 1
