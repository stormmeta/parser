"""Straight-line hero paths between tracker samples.

Unit positions arrive about every 15 seconds. Between those anchors the hero
is moved toward each move-command point at the standard 100% move speed, then
snapped back onto the next tracker sample. The median gap at those snaps was
about 2.5 world units on the Hanamura fixture. Raw commands and samples stay
in the blob so a later replayer can replace this.
"""

import math

# HotS 100% move speed, world units per second.
HERO_SPEED = 4.8398
_STEP_LOOPS = 8


def rebuild_paths(anchors_by_slot, orders_by_slot, gates_loop):
    """Return path documents and the snap errors used to check the model."""

    paths = []
    errors = []
    for slot, anchors in anchors_by_slot.items():
        samples, slot_errors = _simulate(anchors, orders_by_slot.get(slot) or [], gates_loop)
        if not samples:
            continue
        median = _median(slot_errors)
        paths.append(
            {
                "slot": slot,
                "speed": HERO_SPEED,
                "medianError": median,
                "samples": samples,
            }
        )
        errors.extend(slot_errors)
    return paths, errors


def _simulate(anchors, orders, gates_loop):
    points = sorted((loop, x, y) for loop, x, y in anchors if isinstance(loop, int))
    if not points:
        return [], []
    moves = sorted(orders, key=lambda item: item[0])
    samples = [[_sec(points[0][0], gates_loop), _round(points[0][1]), _round(points[0][2])]]
    if len(points) == 1:
        return samples, []
    position = (float(points[0][1]), float(points[0][2]))
    destination = None
    order_index = 0
    errors = []
    loop = points[0][0]
    for anchor_loop, anchor_x, anchor_y in points[1:]:
        while loop < anchor_loop:
            while order_index < len(moves) and moves[order_index][0] <= loop:
                _x, _y = moves[order_index][1], moves[order_index][2]
                destination = None if _x is None or _y is None else (float(_x), float(_y))
                order_index += 1
            remaining = anchor_loop - loop
            step = remaining if remaining < _STEP_LOOPS else _STEP_LOOPS
            position = _advance(position, destination, step / 16)
            loop += step
            if loop < anchor_loop:
                samples.append([_sec(loop, gates_loop), _round(position[0]), _round(position[1])])
        errors.append(math.hypot(position[0] - anchor_x, position[1] - anchor_y))
        position = (float(anchor_x), float(anchor_y))
        loop = anchor_loop
        samples.append([_sec(loop, gates_loop), _round(anchor_x), _round(anchor_y)])
    return samples, errors


def _advance(position, destination, dt):
    if destination is None or dt <= 0:
        return position
    dx = destination[0] - position[0]
    dy = destination[1] - position[1]
    distance = math.hypot(dx, dy)
    if distance <= 0.01:
        return destination
    travel = min(distance, HERO_SPEED * dt)
    scale = travel / distance
    return (position[0] + dx * scale, position[1] + dy * scale)


def _sec(loop, gates_loop):
    origin = gates_loop if isinstance(gates_loop, int) else 0
    return round((loop - origin) / 16, 2)


def _round(value):
    return round(float(value), 2)


def _median(values):
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return round(ordered[mid], 2)
    return round((ordered[mid - 1] + ordered[mid]) / 2, 2)
