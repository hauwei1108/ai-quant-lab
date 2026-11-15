"""向凍結的 Signal Runtime（`backtest signal`）問當天的訊號。

bot 不另寫一份策略規則：訊號由回測用的同一支程式、同一份凍結設定算出。
這裡只執行它，並確認回來的是這個策略、這個版本、當天的答案。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any, Callable

from ..config import BotConfig

ROOT = Path(os.environ.get("AIQL_REPOSITORY_ROOT") or Path(__file__).resolve().parents[4])
# 訊號程式的原因碼與錯誤碼都是這個樣子；不是的不寫進帳本。
CODE = re.compile(r"[a-z][a-z0-9_]{1,63}")

SignalRunner = Callable[[list[str]], tuple[int, str]]


def run_signal(arguments: list[str]) -> tuple[int, str]:
    try:
        completed = subprocess.run(
            [sys.executable, "-B", str(ROOT / "tools" / "backtest" / "bin" / "backtest.py"), *arguments],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=50,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 124, ""
    return completed.returncode, completed.stdout


def ask(runner: SignalRunner, config: BotConfig, signal_config: str, day: date) -> tuple[dict[str, Any] | None, str]:
    """回傳（訊號, 原因）。沒有可用的訊號時訊號是 None，原因就是當天空手要記下的那一個。"""
    code, stdout = runner(
        [
            "signal",
            "--strategy", config.strategy_id,
            "--version", config.strategy_version,
            "--data", config.product,
            "--config", signal_config,
            "--as-of", day.isoformat(),
            "--allow-prospective-as-of",
        ]
    )
    envelope: dict[str, Any] | None = None
    for line in reversed(stdout.strip().splitlines()):
        try:
            candidate = json.loads(line)
        except ValueError:
            continue
        if isinstance(candidate, dict):
            envelope = candidate
            break
    if envelope is None:
        return None, "signal_failed"
    if code != 0 or envelope.get("status") != "ok":
        error = envelope.get("error") if isinstance(envelope.get("error"), dict) else {}
        detail = error.get("code")
        return None, f"signal_failed:{detail if isinstance(detail, str) and CODE.fullmatch(detail) else 'unknown'}"
    data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
    signal = data.get("signal") if isinstance(data.get("signal"), dict) else {}
    if (
        data.get("strategy_id") != config.strategy_id
        or data.get("strategy_version") != config.strategy_version
        or signal.get("as_of") != day.isoformat()
    ):
        return None, "signal_invalid"
    return signal, ""
