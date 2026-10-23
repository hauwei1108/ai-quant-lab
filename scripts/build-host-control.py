"""Build the reproducible Linux Host control bundle for amd64 or arm64; no trading effects.

The bundle is the tar.gz the Owner unpacks on the Paper host and installs with
`install-control`. Its identity is the SHA-256 of the archive; the binary's
`source_revision` is the content address of the Go build inputs, never the git
commit, so a docs-only commit keeps the same bundle SHA.
"""
from __future__ import annotations
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import re
import struct
import subprocess
import tarfile
import tempfile
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
BINARY = "aiql-agent-paper"
BUILD = "host-control-build.json"
DAILY_PLAN = "paper-day-plan-3.0.0.yaml"
TRIAL_PLAN = "qualified-single-day-paper-trial-day-plan-1.0.0.yaml"
FILES = ("aiql-host", BINARY, "aiql-paper-tools", "market_input_diagnostics.py",
         "paper_configuration.py", "paper_candidate.py", "historical_market.py",
         "paper_signal_evidence.py", "aiql-watchdog", "aiql-watchdog.service",
         "aiql-watchdog.timer", "aiql-daily-review.service", "aiql-daily-review.timer", "aiql-boot-secrets.service", "aiql-host-broker.service",
         DAILY_PLAN, TRIAL_PLAN, BUILD, "install-control")
# ELF e_machine of the two Linux architectures a Paper host may have.
MACHINES = {"amd64": 62, "arm64": 183}

class CompiledBinary(NamedTuple):
    """source_revision is the SHA-256 content address of the Go build inputs,
    never the git commit, so docs-only commits keep the same bundle SHA."""
    content: bytes
    source_revision: str

def host_arch() -> str:
    machine = platform.machine().lower()
    if machine in {"x86_64", "amd64"}:
        return "amd64"
    if machine in {"aarch64", "arm64"}:
        return "arm64"
    raise ValueError("unsupported host architecture: " + machine)

def source_path(root: Path, name: str) -> Path:
    if name == "paper_configuration.py":
        return root / "tools/ops/lib/paper_configuration.py"
    if name in {DAILY_PLAN, TRIAL_PLAN}:
        return root / "workspace/automation/definitions" / name
    if name in {BINARY, BUILD}:
        raise ValueError("compiled artifacts have no text source path")
    return root / "deploy/host" / name

def binary_arch(raw: bytes) -> str:
    """The Go architecture of a Linux ELF executable, or ValueError."""
    if (not isinstance(raw, bytes) or len(raw) < 64 or len(raw) > 64 * 1024 * 1024
            or raw[:7] != b"\x7fELF\x02\x01\x01"
            or struct.unpack_from("<H", raw, 16)[0] not in {2, 3}):
        raise ValueError("Host control binary must be a 64-bit little-endian Linux ELF executable")
    machine = struct.unpack_from("<H", raw, 18)[0]
    for arch, code in MACHINES.items():
        if machine == code:
            return arch
    raise ValueError("Host control binary must target linux/amd64 or linux/arm64")

def validate_binary(value: CompiledBinary) -> None:
    binary_arch(value.content)
    if not isinstance(value.source_revision, str) or re.fullmatch(r"[a-f0-9]{64}", value.source_revision) is None:
        raise ValueError("Host control binary must be source-bound by a SHA-256 content address")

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

def go_environment(arch: str) -> dict[str, str]:
    """The reproducible cross-compilation environment for one target architecture."""
    return dict(os.environ, GOOS="linux", GOARCH=arch, CGO_ENABLED="0", GOWORK="off", GOFLAGS="", GOTOOLCHAIN="local")

def compile_binary(root: Path = ROOT, arch: str | None = None) -> CompiledBinary:
    root = root.resolve()
    arch = host_arch() if arch is None else arch
    if arch not in MACHINES:
        raise ValueError("arch must be amd64 or arm64")
    environment = go_environment(arch)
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
    if binary_arch(value.content) != arch:
        raise ValueError("the Go toolchain produced a binary for another architecture")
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
    manifest = {"host_control_build_schema_version": 1, "target": "linux/" + binary_arch(binary.content),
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
    parser = argparse.ArgumentParser(description="Build the Host control bundle for a Linux Paper host.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--arch", choices=sorted(MACHINES), default=None, help="target architecture (default: this machine)")
    args = parser.parse_args()
    binary = compile_binary(arch=args.arch)
    raw = build_bundle(binary=binary)
    with args.output.open("xb") as output:
        output.write(raw)
    checksum = hashlib.sha256(raw).hexdigest()
    print(json.dumps({"sha256": checksum, "bytes": len(raw), "target": "linux/" + binary_arch(binary.content),
                      "source_revision": binary.source_revision}))

if __name__ == "__main__":
    main()
