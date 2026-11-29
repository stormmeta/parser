"""Command line: stormmeta-parse FILE..."""

import argparse
import json
import sys
from pathlib import Path

from .fingerprint import fingerprint
from .parse import parse_replay


def _parser():
    parser = argparse.ArgumentParser(
        prog="stormmeta-parse",
        description="Parse Heroes of the Storm replays into JSON.",
    )
    parser.add_argument("files", nargs="+", metavar="FILE", help=".StormReplay files")
    parser.add_argument(
        "--no-stats",
        action="store_true",
        help="do not decode tracker score stats",
    )
    parser.add_argument(
        "--fingerprint-only",
        action="store_true",
        help="print only file and fingerprint",
    )
    parser.add_argument(
        "--pretty",
        action="store_true",
        help="indent JSON when a single file is given",
    )
    return parser


def _emit(payloads, pretty):
    if len(payloads) == 1 and pretty:
        json.dump(payloads[0], sys.stdout, indent=2, ensure_ascii=False, allow_nan=False)
        sys.stdout.write("\n")
        return
    for payload in payloads:
        json.dump(payload, sys.stdout, ensure_ascii=False, allow_nan=False)
        sys.stdout.write("\n")


def main(argv=None):
    """Print one JSON object per replay. Return 0, or 1 if any file failed."""
    args = _parser().parse_args(argv)
    payloads = []
    failed = False
    for raw in args.files:
        path = Path(raw)
        try:
            if args.fingerprint_only:
                payload = {"file": path.name, "fingerprint": fingerprint(path)}
            else:
                payload = parse_replay(path, include_stats=not args.no_stats)
                payload.pop("timings", None)
        except Exception as exc:
            failed = True
            payload = {"file": path.name, "error": "%s: %s" % (type(exc).__name__, exc)}
        payloads.append(payload)
    _emit(payloads, args.pretty)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
