"""Frozen strategy data shared by candidate, Paper and decision containers.

This file also ships in the trusted Host bundle. It uses only the standard
library and never loads code, policy, secrets or arbitrary repository overlays.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path, PurePosixPath
import re


def checksum(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def regular_file(path: Path, *, maximum: int = 131072) -> bytes:
    if any(parent.is_symlink() for parent in (path, *path.parents)) or not path.is_file():
        raise ValueError("configuration requires a regular file: " + str(path))
    raw = path.read_bytes()
    if not 0 < len(raw) <= maximum:
        raise ValueError("configuration file size is invalid")
    return raw


def data_path(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"workspace/[A-Za-z0-9_./-]+[.](?:json|yaml)", value):
        raise ValueError("invalid strategy data path")
    path = PurePosixPath(value)
    if str(path) != value or ".." in path.parts or not value.startswith("workspace/research/cycles/"):
        raise ValueError("only frozen research data can be overlaid")
    return value


def files(request: dict, *, complete: bool = False) -> list[tuple[str, bytes]]:
    """Validate the exact data closure; three-file legacy candidates remain readable."""
    assets = request.get("strategy_assets", [])
    if not assets and not complete:
        return []
    context = request["runtime_context"]
    strategy, version = context["eligible_strategy_id"], context["eligible_strategy_version"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", strategy) or not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", version):
        raise ValueError("invalid configuration strategy identity")
    admission = f"workspace/validation/provisional-paper/{strategy}-{version}.json"
    expected = {f"strategies/library/{strategy}/{version}.yaml", f"strategies/state/{strategy}/{version}.json", admission}
    if context["qualification_reference"]["path"] != admission:
        raise ValueError("configuration admission differs from Context")
    result = {}
    if not isinstance(assets, list) or len(assets) not in (3, 5):
        raise ValueError("strategy data requires definition, state, admission, signal and data contract")
    for asset in assets:
        path = asset["path"]
        raw = base64.b64decode(asset["content_base64"], validate=True)
        if path in result or not 0 < len(raw) <= 32768 or checksum(raw) != asset["sha256"]:
            raise ValueError("duplicate, oversized or changed strategy data")
        result[path] = raw
    if admission not in result or checksum(result[admission]) != context["qualification_reference"]["sha256"]:
        raise ValueError("admission bytes differ from Context")
    assessment = json.loads(result[admission])["assessment"]
    if assessment["strategy_id"] != strategy or assessment["version"] != version:
        raise ValueError("admission belongs to another strategy")
    if len(assets) == 5:
        references = (context["paper_signal_config_reference"], assessment["data_contract_reference"])
        if context["paper_signal_config_reference"] != assessment["paper_signal_config_reference"]:
            raise ValueError("admission signal differs from Context")
        for ref in references:
            expected.add(data_path(ref["path"]))
            if ref["path"] not in result or checksum(result[ref["path"]]) != ref["sha256"]:
                raise ValueError("frozen signal or data contract bytes differ")
    elif complete:
        raise ValueError("candidate lacks its frozen signal and data contract; prepare a complete configuration")
    if set(result) != expected:
        raise ValueError("configuration includes data outside this strategy")
    return sorted(result.items())


def mounts(directory: Path, *, complete: bool = False, materialize: bool = False) -> list[tuple[Path, str]]:
    request = json.loads(regular_file(directory / "request.json"))
    selected = files(request, complete=complete)
    result = []
    for relative, raw in selected:
        legacy_name = "definition" if relative.startswith("strategies/library/") else "state" if relative.startswith("strategies/state/") else "admission"
        target = directory / "assets" / (legacy_name if len(selected) == 3 else checksum(raw) + ".data")
        if materialize:
            target.parent.mkdir(exist_ok=True, mode=0o750)
            if not target.exists():
                with target.open("xb") as output:
                    output.write(raw)
                target.chmod(0o440)
        if regular_file(target) != raw:
            raise ValueError("installed configuration bytes differ")
        result.append((target, "/opt/aiql/" + relative))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--complete", action="store_true")
    parser.add_argument("--materialize", action="store_true")
    args = parser.parse_args()
    for source, target in mounts(args.directory, complete=args.complete, materialize=args.materialize):
        print(str(source) + "|" + target)
