"""Ability link ids that are the same on the builds these replays use.

Per-build hero ability tables are not in the replay. HotSixors
(https://hots.epixors.com/replay/, Apache-2.0) resolves those from game data
we cannot vendor from here, so unknown links fall back to the hotkey pressed
with the command. ``A`` is 13 through ``Z`` at 38, and space is 39.
"""

_KNOWN = {
    23: "Stop",
    26: "Attack",
    110: "Dismount",
    111: "Mount",
    115: "Hearth",
    172: "Spray",
    270: "Mount",  # Brightwing
}


def key_name(code):
    if isinstance(code, bool) or not isinstance(code, int):
        return None
    if code == 39:
        return "Space"
    if 13 <= code <= 38:
        return chr(ord("A") + code - 13)
    return None


def ability_names(commands, keys):
    """Map each ability link to a known name, or the hotkey used beside it."""

    votes = {}
    key_at = {}
    for loop, slot, code, _flags in keys:
        if not isinstance(loop, int) or not isinstance(slot, int):
            continue
        name = key_name(code)
        if name is None:
            continue
        key_at.setdefault(slot, []).append((loop, name))
    for presses in key_at.values():
        presses.sort()
    names = {}
    for loop, slot, link, _index, _flags, _x, _y, _ti, _tr in commands:
        if not isinstance(link, int) or isinstance(link, bool):
            continue
        if link in _KNOWN:
            names[str(link)] = _KNOWN[link]
            continue
        if str(link) in names:
            continue
        pressed = _nearest_key(key_at.get(slot) or [], loop)
        if pressed is None:
            continue
        bucket = votes.setdefault(link, {})
        bucket[pressed] = bucket.get(pressed, 0) + 1
    for link, bucket in votes.items():
        winner = max(bucket.items(), key=lambda item: item[1])[0]
        names[str(link)] = winner
    return names


def _nearest_key(presses, loop):
    if not isinstance(loop, int):
        return None
    best = None
    best_gap = None
    for pressed_loop, name in presses:
        gap = pressed_loop - loop
        if gap < -8 or gap > 4:
            continue
        absolute = abs(gap)
        if best_gap is None or absolute < best_gap:
            best = name
            best_gap = absolute
    return best
