"""Protocol import cache and newest-protocol fallback."""

import os
import sys
import threading

import pytest

import heroprotocol.versions as versions


def _pop(name):
    sys.modules.pop(name, None)


def test_failed_import_is_not_cached(tmp_path):
    build_no = 900000003
    name = "protocol%s" % build_no
    path = tmp_path / ("%s.py" % name)
    path.write_text(
        "import sys\n"
        "sys.modules[__name__] = 'broken'\n"
        "raise RuntimeError('boom')\n",
        encoding="utf-8",
    )
    _pop(name)
    try:
        for _ in range(2):
            with pytest.raises(RuntimeError, match="boom"):
                versions.build(build_no, base_path=str(tmp_path))
            assert name not in sys.modules
            assert sys.modules.get(name) != "broken"

        path.write_text("MARKER = 'ok'\n", encoding="utf-8")
        module = versions.build(build_no, base_path=str(tmp_path))
        assert module.MARKER == "ok"
        assert sys.modules[name] is module
    finally:
        _pop(name)


def test_fallback_when_protocol_file_is_missing(tmp_path):
    newest_build = 900000001
    older_build = 900000000
    missing_build = 900000099
    newest_name = "protocol%s" % newest_build
    older_name = "protocol%s" % older_build
    (tmp_path / ("%s.py" % older_name)).write_text("MARKER = 'older'\n", encoding="utf-8")
    (tmp_path / ("%s.py" % newest_name)).write_text("MARKER = 'newest'\n", encoding="utf-8")
    _pop(newest_name)
    _pop(older_name)
    try:
        module, used, fell_back = versions.build_or_latest(missing_build, base_path=str(tmp_path))
        assert fell_back is True
        assert used == newest_build
        assert module.MARKER == "newest"
        assert versions.build(missing_build, base_path=str(tmp_path)) is module
        assert ("protocol%s" % missing_build) not in sys.modules

        present, used_present, fell_present = versions.build_or_latest(
            newest_build, base_path=str(tmp_path)
        )
        assert fell_present is False
        assert used_present == newest_build
        assert present is module

        older, used_older, fell_older = versions.build_or_latest(
            older_build, base_path=str(tmp_path)
        )
        assert fell_older is False
        assert used_older == older_build
        assert older.MARKER == "older"
    finally:
        _pop(newest_name)
        _pop(older_name)


def test_vendored_tree_falls_back_to_newest():
    newest = versions.latest()
    missing = newest + 1
    base = os.path.dirname(versions.__file__)
    assert not os.path.isfile(os.path.join(base, "protocol%s.py" % missing))
    module, used, fell_back = versions.build_or_latest(missing)
    assert module is versions.build(newest)
    assert used == newest
    assert fell_back is True
    assert ("protocol%s" % missing) not in sys.modules


def test_concurrent_imports_share_one_module(tmp_path):
    build_no = 900000010
    name = "protocol%s" % build_no
    (tmp_path / ("%s.py" % name)).write_text("VALUE = 1\n", encoding="utf-8")
    _pop(name)
    results = []
    errors = []

    def load():
        try:
            results.append(versions.build(build_no, base_path=str(tmp_path)))
        except Exception as exc:  # pragma: no cover - asserted below
            errors.append(exc)

    threads = [threading.Thread(target=load) for _ in range(8)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert errors == []
        assert len(results) == 8
        assert all(module is results[0] for module in results)
        assert results[0].VALUE == 1
    finally:
        _pop(name)
