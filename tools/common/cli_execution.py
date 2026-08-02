"""Deterministic JSON CLI-to-CLI execution seam。"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence


class CliExecutionError(Exception):
    """下游 CLI 沒有提供可驗證 JSON payload。"""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message


@dataclass(frozen=True)
class JsonCliResult:
    """保留下游 exit code 與 envelope，讓上層決定政策性錯誤轉譯。"""

    returncode: int
    payload: dict[str, Any]
    stdout: str
    stderr: str


def run_json_cli(
    command: Sequence[str],
    *,
    cwd: str | Path,
    runner: Callable[..., Any] = subprocess.run,
) -> JsonCliResult:
    """以固定 UTF-8、無 shell 的方式執行一個 JSON CLI。"""

    completed = runner(
        list(command),
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        shell=False,
    )
    stdout = str(getattr(completed, "stdout", ""))
    stderr = str(getattr(completed, "stderr", ""))
    try:
        payload = json.loads(stdout)
    except (TypeError, json.JSONDecodeError) as exc:
        raise CliExecutionError("invalid_json", "下游 CLI 輸出不是有效 JSON") from exc
    if not isinstance(payload, dict):
        raise CliExecutionError("invalid_envelope", "下游 CLI 輸出不是 JSON object")
    return JsonCliResult(
        returncode=int(getattr(completed, "returncode", 1)),
        payload=payload,
        stdout=stdout,
        stderr=stderr,
    )
