#!/usr/bin/env python3
"""Build the immutable two-file Lambda broker package deterministically."""

from __future__ import annotations

import argparse
import pathlib
import zipfile


SOURCE_NAMES = (
    "classify_infrastructure_change.py",
    "infrastructure_change_broker.py",
)


def build(output: pathlib.Path) -> None:
    source_root = pathlib.Path(__file__).resolve().parent
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in SOURCE_NAMES:
            content = (source_root / name).read_bytes()
            entry = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o644 << 16
            archive.writestr(entry, content, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=pathlib.Path)
    args = parser.parse_args()
    build(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
