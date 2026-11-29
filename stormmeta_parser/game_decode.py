"""Decode replay event streams, optionally skipping types a caller does not use.

The stream is bit-packed and each event is byte-aligned after it, but an
event has no length prefix. Unused types still have to be walked. ``skip``
reads those bits without allocating the struct.
"""

from heroprotocol.decoders import BitPackedDecoder, CorruptedError, VersionedDecoder


def iter_game_events(protocol, contents, only_names):
    """Yield game events whose ``_event`` name is in ``only_names``."""

    needed = (
        "game_event_types",
        "svaruint32_typeid",
        "replay_userid_typeid",
        "game_eventid_typeid",
    )
    if not all(hasattr(protocol, name) for name in needed):
        yield from protocol.decode_replay_game_events(contents)
        return
    decoder = BitPackedDecoder(contents, protocol.typeinfos)
    types = protocol.game_event_types
    keep = {
        event_id
        for event_id, (_typeid, name) in types.items()
        if name in only_names
    }
    gameloop = 0
    while not decoder.done():
        delta = _varuint32_value(decoder.instance(protocol.svaruint32_typeid))
        gameloop += delta
        userid = decoder.instance(protocol.replay_userid_typeid)
        event_id = decoder.instance(protocol.game_eventid_typeid)
        typeid, typename = types.get(event_id, (None, None))
        if typeid is None:
            raise CorruptedError("eventid(%s) at %s" % (event_id, decoder))
        if event_id not in keep:
            decoder.skip_instance(typeid)
            decoder.byte_align()
            continue
        event = decoder.instance(typeid)
        event["_event"] = typename
        event["_eventid"] = event_id
        event["_gameloop"] = gameloop
        event["_userid"] = userid
        decoder.byte_align()
        yield event


# Tracker rows the match digest needs. Unit birth, death, and position samples
# are only for the spatial blob.
DIGEST_TRACKER_EVENTS = frozenset(
    {
        "NNet.Replay.Tracker.SPlayerSetupEvent",
        "NNet.Replay.Tracker.SStatGameEvent",
        "NNet.Replay.Tracker.SScoreResultEvent",
        "NNet.Replay.Tracker.SHeroBannedEvent",
        "NNet.Replay.Tracker.SHeroPickedEvent",
        "NNet.Replay.Tracker.SHeroSwappedEvent",
    }
)


def iter_tracker_events(protocol, contents, only_names):
    """Yield tracker events whose ``_event`` name is in ``only_names``.

    Tracker data is self-describing, so other events are skipped without
    building their structs.
    """

    if not all(
        hasattr(protocol, name)
        for name in ("tracker_event_types", "svaruint32_typeid", "tracker_eventid_typeid")
    ):
        yield from protocol.decode_replay_tracker_events(contents)
        return
    decoder = VersionedDecoder(contents, protocol.typeinfos)
    types = protocol.tracker_event_types
    keep = {event_id for event_id, (_typeid, name) in types.items() if name in only_names}
    gameloop = 0
    while not decoder.done():
        delta = _varuint32_value(decoder.instance(protocol.svaruint32_typeid))
        gameloop += delta
        event_id = decoder.instance(protocol.tracker_eventid_typeid)
        typeid, typename = types.get(event_id, (None, None))
        if typeid is None:
            raise CorruptedError("eventid(%s) at %s" % (event_id, decoder))
        if event_id not in keep:
            decoder._skip_instance()
            decoder.byte_align()
            continue
        event = decoder.instance(typeid)
        event["_event"] = typename
        event["_eventid"] = event_id
        event["_gameloop"] = gameloop
        decoder.byte_align()
        yield event


def _varuint32_value(value):
    if isinstance(value, dict):
        for item in value.values():
            return item
    return 0
