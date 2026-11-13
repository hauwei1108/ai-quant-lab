"""D1 開盤弱勢放空（tmf-day-session-opening-weakness-short）。

規則本身不寫在這裡：訊號由回測用的同一份 Signal Runtime
（`backtest signal`）依凍結設定算出，這個檔只負責在 09:01 把當天的 TX
開盤區間取回來交給它，並照凍結的時間出場。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, time
from pathlib import Path
from typing import Any, Callable

from ..book import Position
from ..config import BotConfig, ConfigError
from ..market import Market, MarketUnavailable, front_contract
from . import EntryDecision

ROOT = Path(os.environ.get("AIQL_REPOSITORY_ROOT") or Path(__file__).resolve().parents[4])

FLAT_REASONS = {
    "prior_close_not_below_ma",
    "opening_not_weak",
    "previous_completed_session_missing",
    "lookback_history_insufficient",
    "signal_bar_missing",
    "signal_contract_changed",
    "market_closed",
}

SignalRunner = Callable[[list[str]], tuple[int, str]]


def _run_signal(arguments: list[str]) -> tuple[int, str]:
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


def _clock(settings: dict[str, Any], key: str) -> time:
    try:
        return datetime.strptime(str(settings[key]), "%H:%M").time()
    except (KeyError, ValueError) as exc:
        raise ConfigError("bot_config_invalid", f"plugin_settings.{key} 必須是 HH:MM") from exc


class OpeningWeakness:
    def __init__(self, config: BotConfig, *, signal_runner: SignalRunner | None = None) -> None:
        settings = config.plugin_settings
        self.config = config
        self.entry_time = _clock(settings, "entry_time")
        self.exit_time = _clock(settings, "exit_time")
        self.settlement_exit_time = _clock(settings, "settlement_exit_time")
        self.through = str(settings.get("through", ""))
        self.signal_config = str(settings.get("signal_config", ""))
        if not self.through or not self.signal_config:
            raise ConfigError("bot_config_invalid", "plugin_settings 缺少 through 或 signal_config")
        self._run = signal_runner or _run_signal

    def entry_due(self, now: datetime) -> bool:
        # 只在進場那一分鐘判斷；晚了就是今天不做，不補單。
        return now.hour == self.entry_time.hour and now.minute == self.entry_time.minute

    def decide_entry(self, now: datetime, market: Market) -> EntryDecision:
        day = now.date()
        try:
            tmf = front_contract(market.contracts("TMF", day), day)
            tx = front_contract(market.contracts("TX", day), day)
        except MarketUnavailable as exc:
            return EntryDecision(None, f"contracts_unavailable:{exc.code}")
        if tx.delivery_month != tmf.delivery_month:
            return EntryDecision(None, "signal_contract_changed")
        try:
            window = market.opening_window(tx.code, day, self.through, f"bot-{self.config.name}-opening-window-{day.isoformat()}.json")
        except MarketUnavailable as exc:
            return EntryDecision(None, f"opening_window_unavailable:{exc.code}")
        code, stdout = self._run(
            [
                "signal",
                "--strategy", self.config.strategy_id,
                "--version", self.config.strategy_version,
                "--data", "TMF",
                "--config", self.signal_config,
                "--as-of", day.isoformat(),
                "--allow-prospective-as-of",
                "--opening-window", str(window),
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
            try:
                candidate = json.loads(stdout)
                envelope = candidate if isinstance(candidate, dict) else None
            except ValueError:
                envelope = None
        if envelope is None:
            return EntryDecision(None, "signal_failed")
        if code != 0 or envelope.get("status") != "ok":
            error = envelope.get("error") if isinstance(envelope.get("error"), dict) else {}
            detail = error.get("code") if isinstance(error.get("code"), str) else "unknown"
            return EntryDecision(None, f"signal_failed:{detail}")
        data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
        signal = data.get("signal") if isinstance(data.get("signal"), dict) else {}
        if (
            data.get("strategy_id") != self.config.strategy_id
            or data.get("strategy_version") != self.config.strategy_version
            or signal.get("as_of") != day.isoformat()
        ):
            return EntryDecision(None, "signal_invalid")
        evidence = {"raw_signal": signal.get("raw_signal"), "decision_reason": signal.get("decision_reason"), "signal_contract": signal.get("signal_contract")}
        if signal.get("raw_signal") == "flat":
            reason = signal.get("decision_reason")
            return EntryDecision(None, reason if reason in FLAT_REASONS else "signal_invalid", evidence=evidence)
        if signal.get("raw_signal") != "short" or signal.get("decision_reason") != "signal_short" or signal.get("signal_contract") != "TXF" + tmf.delivery_month:
            return EntryDecision(None, "signal_invalid", evidence=evidence)
        return EntryDecision("short", "signal_short", contract=tmf.code, last_trading_date=tmf.last_trading_date.replace("/", "-"), evidence=evidence)

    def exit_reason(self, now: datetime, position: Position) -> str | None:
        day = now.date().isoformat()
        if position.trading_date != day:
            # 日內策略不留倉；bot 在出場時間沒醒著，醒來第一件事就是出場。
            return "late_exit"
        settlement = position.last_trading_date == day
        due = self.settlement_exit_time if settlement else self.exit_time
        if now.time().replace(second=0, microsecond=0) >= due:
            return "settlement_exit" if settlement else "strategy_exit"
        return None
