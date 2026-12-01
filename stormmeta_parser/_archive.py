"""Open a .StormReplay MPQ and choose a heroprotocol build."""

from pathlib import Path

from mpyq import MPQArchive

try:
    import heroprotocol.versions as versions
except ImportError as exc:  # pragma: no cover - install hint for a missing vendor dep
    raise ImportError(
        "heroprotocol is not installed; run: pip install -e vendor/heroprotocol"
    ) from exc


class ReplaySource:
    """Header plus the protocol selected for the rest of the replay.

    The header is decoded with the newest protocol. heroprotocol can read
    every replay header that way. The body uses protocol{baseBuild} when
    that file exists, otherwise the newest protocol.
    """

    def __init__(self, path):
        self.path = Path(path)
        self.archive = MPQArchive(str(self.path))
        try:
            self._select_protocol()
        except BaseException:
            self.close()
            raise

    def _select_protocol(self):
        newest = versions.latest()
        header_module, _, _ = versions.build_or_latest(newest)
        content = self.archive.header["user_data_header"]["content"]
        self.header = header_module.decode_replay_header(content)
        version = self.header["m_version"]
        self.build = version["m_baseBuild"]
        # m_build is the game build that recorded the replay. m_baseBuild is the
        # protocol family. They are equal on most retail replays, not all.
        self.game_build = version.get("m_build")
        (
            self.protocol,
            self.protocol_used,
            self.protocol_fallback,
        ) = versions.build_or_latest(self.build)

    def close(self):
        fileobj = getattr(self.archive, "file", None)
        if fileobj is not None and not getattr(fileobj, "closed", False):
            fileobj.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def _read(self, name):
        data = self.archive.read_file(name)
        if data is None:
            raise ValueError("replay is missing %s" % name)
        return data

    def details(self):
        return self.protocol.decode_replay_details(self._read("replay.details"))

    def initdata(self):
        return self.protocol.decode_replay_initdata(self._read("replay.initData"))

    def attributes(self):
        return self.protocol.decode_replay_attributes_events(
            self._read("replay.attributes.events")
        )

    def tracker_events(self, only=None):
        """Tracker stream. ``only`` skips event types the match digest does not use."""

        data = self._read("replay.tracker.events")
        if only is None:
            return self.protocol.decode_replay_tracker_events(data)
        from .game_decode import iter_tracker_events

        return iter_tracker_events(self.protocol, data, only)

    def message_events(self):
        """Chat and pings. Empty when the replay has no message file."""

        data = self.optional_file("replay.message.events")
        if not data:
            return iter(())
        return self.protocol.decode_replay_message_events(data)

    def game_events(self, only=None):
        """Command stream. ``only`` is a set of ``_event`` names to decode.

        Other event types are walked with ``skip_instance`` so the bit cursor
        stays aligned without building those structs.
        """

        data = self.optional_file("replay.game.events")
        if not data:
            return iter(())
        if only is None:
            return self.protocol.decode_replay_game_events(data)
        from .game_decode import iter_game_events

        return iter_game_events(self.protocol, data, only)

    def read_optional(self, name):
        """Bytes of one optional MPQ file, and the archive error class.

        ``(None, None)`` means the replay has no such file. ``(data, None)``
        is a successful read. ``(None, error)`` means the file could not be
        read; ``error`` is the exception class only, with no message.
        """

        try:
            return self.archive.read_file(name), None
        except Exception as exc:
            return None, type(exc).__name__

    def optional_file(self, name):
        """Raw MPQ file bytes, or None when the file is missing or unreadable.

        A failed read and a missing file both return None. Stream status uses
        ``read_optional`` so those two outcomes stay distinct.
        """

        data, error = self.read_optional(name)
        if error is not None:
            return None
        return data
