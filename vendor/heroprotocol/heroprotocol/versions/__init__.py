#!/usr/bin/env python
#
# Copyright 2015-2020 Blizzard Entertainment. Subject to the MIT license.
# See the included LICENSE file for more information.
#
# Local StormMeta patch:
# - replace removed stdlib `imp` with importlib for Python 3.12+
# - publish a protocol module in sys.modules only after a successful load,
#   and drop it on failure so a broken module is not cached
# - serialize protocol imports with a lock
# - build() falls back to the newest protocol when protocol{N}.py is missing;
#   build_or_latest() returns (module, used_build, fell_back)

import importlib.util
import os
import re
import sys
import threading


_IMPORT_LOCK = threading.RLock()


def _import_protocol(base_path, protocol_module_name):
    """
    Import a module from a base path, used to import protocol modules.

    The module object is inserted into sys.modules only after exec_module
    returns. On failure any entry recorded during exec is removed, so the
    next call retries instead of reusing a half-initialized module.
    """

    with _IMPORT_LOCK:
        existing = sys.modules.get(protocol_module_name)
        if existing is not None:
            return existing

        pathname = os.path.join(base_path, protocol_module_name + '.py')
        spec = importlib.util.spec_from_file_location(protocol_module_name, pathname)
        if spec is None or spec.loader is None:
            raise ImportError(
                'Cannot load protocol module %s from %s' % (protocol_module_name, pathname)
            )
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(protocol_module_name, None)
            raise
        sys.modules[protocol_module_name] = module
        return module


def list_all(base_path=None):
    """
    Returns a list of current protocol version file names in the versions module sorted by name.
    """
    if base_path is None:
        base_path = os.path.dirname(__file__)
    pattern = re.compile(r'^protocol[0-9]+\.py$')
    protocols = [m for m in os.listdir(base_path) if pattern.match(m)]
    protocols.sort(key=lambda x: int(re.search(r'[0-9]+', x).group(0)))
    return protocols


def latest(base_path=None):
    """
    Returns the latest protocol version number as an integer.
    """
    if base_path is None:
        base_path = os.path.dirname(__file__)
    protocols = list_all(base_path)
    if not protocols:
        raise ValueError('No protocol modules found')
    latest_name = protocols[-1]
    return int(re.search(r'[0-9]+', latest_name).group(0))


def build_or_latest(build_number, base_path=None):
    """
    Load protocol{build_number}, or the newest protocol if that file is missing.

    StormMeta patch. Returns (module, used_build, fell_back). fell_back is
    True only when protocol{N}.py is not on disk. A file that exists but fails
    to import still raises, and the failed module is not cached.
    """
    if base_path is None:
        base_path = os.path.dirname(__file__)
    build_number = int(build_number)
    filename = 'protocol%s.py' % build_number
    if os.path.isfile(os.path.join(base_path, filename)):
        module = _import_protocol(base_path, 'protocol%s' % build_number)
        return module, build_number, False
    used_build = latest(base_path)
    module = _import_protocol(base_path, 'protocol%s' % used_build)
    return module, used_build, True


def build(build_number, base_path=None):
    """
    Get a protocol module for the given build number.

    StormMeta patch: when protocol{N}.py is missing, return the newest
    protocol (the same module latest() names) instead of raising.
    """
    module, _used_build, _fell_back = build_or_latest(build_number, base_path)
    return module
