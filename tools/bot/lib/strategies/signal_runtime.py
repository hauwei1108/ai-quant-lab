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
from typing import Any, Callable, Sequence

from ..config import BotConfig, ConfigError

ROOT = Path(os.environ.get("AIQL_REPOSITORY_ROOT") or Path(__file__).resolve().parents[4])
# 訊號程式的原因碼與錯誤碼都是這個樣子；不是的不寫進帳本。
CODE = re.compile(r"[a-z][a-z0-9_]{1,63}")

SignalRunner = Callable[[list[str]], tuple[int, str]]


def signal_settings(settings: dict[str, Any]) -> tuple[str, dict[str, str]]:
    """設定檔裡和訊號有關的兩項：凍結的訊號設定在哪裡，以及哪一個方向配哪一個訊號原因才進場。"""
    signal_config = settings.get("signal_config")
    if not isinstance(signal_config, str) or not signal_config:
        raise ConfigError("bot_config_invalid", "plugin_settings 缺少 signal_config")
    entries = settings.get("entry_signals")
    if (
        not isinstance(entries, dict)
        or not entries
        or any(side not in ("long", "short") or not isinstance(reason, str) or not CODE.fullmatch(reason) for side, reason in entries.items())
    ):
        raise ConfigError("bot_config_invalid", "plugin_settings.entry_signals 必須寫明進場的方向（long 或 short）與訊號原因")
    return signal_config, dict(entries)


def configured_entry(signal: dict[str, Any], entry_signals: dict[str, str]) -> tuple[str | None, str]:
    """訊號程式的答案是不是設定檔寫明要進場的那一組。回傳（方向, 原因）；不進場時方向是 None。"""
    raw, reason = signal.get("raw_signal"), signal.get("decision_reason")
    if raw == "flat":
        # 訊號程式自己的原因照記：之後才分得出是規則沒觸發，還是前一天的資料沒到。
        return None, reason if isinstance(reason, str) and CODE.fullmatch(reason) else "signal_invalid"
    if not isinstance(raw, str) or not isinstance(reason, str) or entry_signals.get(raw) != reason:
        return None, "signal_invalid"
    return raw, reason


def run_tool(tool: str, arguments: list[str], timeout: int) -> tuple[int, str]:
    """在 repo 根目錄用子行程執行一個登錄的 CLI；起不來或逾時回 (124, "")。"""
    try:
        completed = subprocess.run(
            [sys.executable, "-B", str(ROOT / "tools" / tool / "bin" / f"{tool}.py"), *arguments],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 124, ""
    return completed.returncode, completed.stdout


def run_signal(arguments: list[str]) -> tuple[int, str]:
    return run_tool("backtest", arguments, 50)


def last_envelope(stdout: str) -> dict[str, Any] | None:
    """CLI 的答案是 stdout 最後一行 JSON 物件；前面可能有別的輸出。"""
    for line in reversed(stdout.strip().splitlines()):
        try:
            candidate = json.loads(line)
        except ValueError:
            continue
        if isinstance(candidate, dict):
            return candidate
    return None


def ask_envelope(
    runner: SignalRunner, config: BotConfig, signal_config: str, day: date, extra: Sequence[str] = ()
) -> tuple[dict[str, Any] | None, str]:
    """回傳（整份答案, 原因）。沒有可用的答案時答案是 None，原因就是當天空手要記下的那一個。

    回來的答案已經確認是這個策略、這個版本、當天的，裡面的 `data.signal` 一定是對照表。
    extra 是這個策略的訊號程式另外要收的參數（例如夜盤策略的日盤 K 棒證據檔）。
    """
    code, stdout = runner(
        [
            "signal",
            "--strategy", config.strategy_id,
            "--version", config.strategy_version,
            "--data", config.product,
            "--config", signal_config,
            "--as-of", day.isoformat(),
            "--allow-prospective-as-of",
            *extra,
        ]
    )
    envelope = last_envelope(stdout)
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
    return envelope, ""


def ask(runner: SignalRunner, config: BotConfig, signal_config: str, day: date) -> tuple[dict[str, Any] | None, str]:
    """回傳（訊號, 原因）。沒有可用的訊號時訊號是 None，原因就是當天空手要記下的那一個。"""
    envelope, failure = ask_envelope(runner, config, signal_config, day)
    return (None, failure) if envelope is None else (envelope["data"]["signal"], "")
