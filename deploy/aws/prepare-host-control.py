"""Build reproducible Linux ARM64 Host control; no AWS or trading effects."""
from __future__ import annotations
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tarfile
import tempfile
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
BINARY = "aiql-agent-paper"
BUILD = "host-control-build.json"
DAILY_PLAN = "paper-day-plan-3.0.0.yaml"
TRIAL_PLAN = "qualified-single-day-paper-trial-day-plan-1.0.0.yaml"
FILES = ("aiql-host", BINARY, "aiql-paper-tools", "market_input_diagnostics.py",
         "paper_configuration.py", "paper_candidate.py", "historical_market.py",
         "paper_signal_evidence.py", "agent_paper_log_uploader.py", "aiql-watchdog", "aiql-watchdog.service",
         "aiql-watchdog.timer", "aiql-daily-review.service", "aiql-daily-review.timer", "aiql-boot-secrets.service",
         DAILY_PLAN, TRIAL_PLAN, BUILD, "install-control")

class CompiledBinary(NamedTuple):
    """source_revision is the SHA-256 content address of the Go build inputs,
    never the git commit, so docs-only commits keep the same bundle SHA."""
    content: bytes
    source_revision: str

def source_path(root: Path, name: str) -> Path:
    if name == "paper_configuration.py":
        return root / "tools/ops/lib/paper_configuration.py"
    if name in {DAILY_PLAN, TRIAL_PLAN}:
        return root / "workspace/automation/definitions" / name
    if name in {BINARY, BUILD}:
        raise ValueError("compiled artifacts have no text source path")
    return root / "deploy/host" / name

def validate_binary(value: CompiledBinary) -> None:
    raw = value.content
    if (not isinstance(raw, bytes) or len(raw) < 64 or len(raw) > 64 * 1024 * 1024
            or raw[:7] != b"\x7fELF\x02\x01\x01"
            or struct.unpack_from("<H", raw, 16)[0] not in {2, 3}
            or struct.unpack_from("<H", raw, 18)[0] != 183
            or not isinstance(value.source_revision, str)
            or re.fullmatch(r"[a-f0-9]{64}", value.source_revision) is None):
        raise ValueError("Host control binary must be a source-bound Linux ARM64 ELF")

def _package_objects(raw: str):
    decoder = json.JSONDecoder()
    position = 0
    while position < len(raw):
        while position < len(raw) and raw[position].isspace():
            position += 1
        if position == len(raw):
            return
        value, position = decoder.raw_decode(raw, position)
        yield value

def compile_binary(root: Path = ROOT) -> CompiledBinary:
    root = root.resolve()
    environment = dict(os.environ, GOOS="linux", GOARCH="arm64", CGO_ENABLED="0", GOWORK="off", GOFLAGS="", GOTOOLCHAIN="local")
    packages = subprocess.check_output(["go", "list", "-mod=readonly", "-deps", "-json", "./cmd/quant-paper-control"],
                                      cwd=root, env=environment, text=True, encoding="utf-8")
    sources = {"go.mod", "go.sum"}
    for package in _package_objects(packages):
        directory = Path(package.get("Dir", "")).resolve()
        if not directory.is_relative_to(root):
            continue
        for key in ("GoFiles", "CgoFiles", "EmbedFiles", "SFiles", "HFiles"):
            for name in package.get(key, []):
                sources.add((directory / name).relative_to(root).as_posix())
    def source_digest():
        digest = hashlib.sha256()
        for name in sorted(sources):
            path = root / name
            if path.is_symlink() or not path.is_file():
                raise ValueError("Go build source must be a regular file")
            digest.update(name.encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
        return digest.hexdigest()
    # The content address of the build inputs is the only source identity; a
    # git commit would change the bundle SHA on every docs or Runtime commit.
    revision = source_digest()
    with tempfile.TemporaryDirectory(prefix="aiql-host-build-") as directory:
        output = Path(directory) / BINARY
        subprocess.run(["go", "build", "-mod=readonly", "-trimpath", "-buildvcs=false",
                        "-ldflags=-X main.sourceRevision=" + revision, "-o", str(output),
                        "./cmd/quant-paper-control"], cwd=root, env=environment, check=True)
        if source_digest() != revision:
            raise ValueError("source changed while building Host control")
        value = CompiledBinary(output.read_bytes(), revision)
    validate_binary(value)
    return value

def build_bundle(root: Path = ROOT, *, binary: CompiledBinary | None = None) -> bytes:
    binary = compile_binary(root) if binary is None else binary
    if not isinstance(binary, CompiledBinary):
        raise TypeError("inject a CompiledBinary, not an untyped path or string")
    validate_binary(binary)
    contents = {BINARY: binary.content}
    for name in FILES:
        if name in {BINARY, BUILD}:
            continue
        path = source_path(root, name)
        if path.is_symlink() or not path.is_file():
            raise ValueError("Host artifact source must be a regular file: " + name)
        contents[name] = path.read_bytes().replace(b"\r\n", b"\n")
    manifest = {"host_control_build_schema_version": 1, "target": "linux/arm64",
                "source_revision": binary.source_revision,
                "binary_sha256": hashlib.sha256(binary.content).hexdigest(),
                "files": {name: hashlib.sha256(contents[name]).hexdigest()
                          for name in FILES if name not in {BUILD, "install-control"}}}
    contents[BUILD] = (json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n").encode()
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w", format=tarfile.USTAR_FORMAT) as target:
        for name in FILES:
            content = contents[name]
            member = tarfile.TarInfo(name)
            member.size = len(content)
            member.mode = 0o644 if name.endswith((".service", ".timer", ".yaml", ".json")) else 0o755
            member.mtime = member.uid = member.gid = 0
            target.addfile(member, io.BytesIO(content))
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as target:
        target.write(archive.getvalue())
    return output.getvalue()

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    binary = compile_binary()
    raw = build_bundle(binary=binary)
    with args.output.open("xb") as output:
        output.write(raw)
    checksum = hashlib.sha256(raw).hexdigest()
    print(json.dumps({"sha256": checksum, "bytes": len(raw), "target": "linux/arm64",
                      "source_revision": binary.source_revision,
                      "object_key": "infrastructure/host-control/" + checksum + ".tar.gz"}))

if __name__ == "__main__":
    main()
