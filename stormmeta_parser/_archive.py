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
        self.build = self.header["m_version"]["m_baseBuild"]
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

    def tracker_events(self):
        return self.protocol.decode_replay_tracker_events(
            self._read("replay.tracker.events")
        )
