"""Build the deterministic Host control artifact; no AWS or trading effects."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[2]
FILES = ("aiql-host", "aiql-agent-paper", "market_input_diagnostics.py", "portfolio_recovery.py", "portfolio_repair.py", "paper_configuration.py", "paper_switch.py", "daily_release.py", "historical_market.py", "paper_signal_evidence.py", "aiql-watchdog", "aiql-watchdog.service", "aiql-watchdog.timer", "aiql-daily-review.service", "aiql-daily-review.timer", "install-control")


def source_path(root: Path, name: str) -> Path:
    return root / ("tools/ops/lib/paper_configuration.py" if name == "paper_configuration.py" else "deploy/host/" + name)


def build_bundle(root: Path = ROOT) -> bytes:
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w", format=tarfile.USTAR_FORMAT) as target:
        for name in FILES:
            path = source_path(root, name)
            if path.is_symlink() or not path.is_file():
                raise ValueError("Host artifact source must be a regular file: " + name)
            content = path.read_bytes().replace(b"\r\n", b"\n")
            member = tarfile.TarInfo(name)
            member.size = len(content)
            member.mode = 0o644 if name.endswith((".service", ".timer")) else 0o755
            member.mtime = 0
            target.addfile(member, io.BytesIO(content))
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as target:
        target.write(archive.getvalue())
    return output.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = build_bundle()
    with args.output.open("xb") as output:
        output.write(raw)
    checksum = hashlib.sha256(raw).hexdigest()
    print(json.dumps({"sha256": checksum, "bytes": len(raw), "object_key": "infrastructure/host-control/" + checksum + ".tar.gz"}))


if __name__ == "__main__":
    main()
