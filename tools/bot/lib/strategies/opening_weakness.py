"""D1 開盤弱勢放空（tmf-day-session-opening-weakness-short）。

訊號本身不寫在這裡：由回測用的同一份 Signal Runtime（`backtest signal`）依
凍結設定算出。這個檔只做凍結規則裡屬於執行的部分
（strategies/library/tmf-day-session-opening-weakness-short/0.1.0.yaml）：

- 契約：當天的近月，結算日當天起用次月；訊號用同一個月份的 TX。
- 開盤區間：行情服務從 08:45 起用逐筆成交組 K 棒，所以開盤前要先預約
  （08:35 到 08:43 每分鐘問一次）；沒預約到的那一天就是空手。
- 進場：09:01 起的進場時段內判斷一次；過了時段就是當天空手，不補單。
- 出場：13:40，月結算日 13:25；日內策略不留倉。
- 沒有 Regime 門檻（凍結規則：Regime 只記錄、不擋進場）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from ..book import Position
from ..calendar import CalendarUnknown, TradingCalendar
from ..config import BotConfig, ConfigError
from ..market import Market, MarketUnavailable
from . import EntryDecision

ROOT = Path(os.environ.get("AIQL_REPOSITORY_ROOT") or Path(__file__).resolve().parents[4])
TAIPEI = ZoneInfo("Asia/Taipei")

# 行情服務在 08:44 前受理預約（tools/market/lib/service.py 的 WATCH_CLOSES）；
# bot 每分鐘第 5 秒判斷一次，所以最後一次是 08:43:05。
WATCH_FROM = time(8, 35)
WATCH_UNTIL = time(8, 44)

FLAT_REASONS = {
    "prior_close_not_below_ma",
    "opening_not_weak",
    "previous_completed_session_missing",
    "lookback_history_insufficient",
    "signal_bar_missing",
    "signal_contract_changed",
    "market_closed",
}
_CODE = re.compile(r"[a-z][a-z0-9_]{1,63}")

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
    def __init__(
        self,
        config: BotConfig,
        calendar: TradingCalendar,
        *,
        realtime_dir: str | Path | None = None,
        signal_runner: SignalRunner | None = None,
    ) -> None:
        settings = config.plugin_settings
        self.config, self.calendar = config, calendar
        self.entry_time = _clock(settings, "entry_time")
        self.exit_time = _clock(settings, "exit_time")
        self.settlement_exit_time = _clock(settings, "settlement_exit_time")
        grace = settings.get("entry_grace_seconds")
        if isinstance(grace, bool) or not isinstance(grace, int) or not 1 <= grace <= 600:
            raise ConfigError("bot_config_invalid", "plugin_settings.entry_grace_seconds 必須是 1 至 600 的整數")
        self.entry_grace = timedelta(seconds=grace)
        self.through = str(settings.get("through", ""))
        self.signal_config = str(settings.get("signal_config", ""))
        if not self.through or not self.signal_config:
            raise ConfigError("bot_config_invalid", "plugin_settings 缺少 through 或 signal_config")
        # 訊號程式只收受治理的 realtime 目錄裡的開盤區間；bot 在主機上跑時，
        # 這個目錄是 bot 自己的（不是舊 Paper 的那一個）。
        self.realtime_dir = Path(realtime_dir or ROOT / "workspace" / "data" / "market" / "realtime")
        self._run = signal_runner or _run_signal

    def entry_window(self, day: date) -> tuple[datetime, datetime]:
        opens = datetime.combine(day, self.entry_time, tzinfo=TAIPEI)
        return opens, opens + self.entry_grace

    def _save_window(self, envelope: dict[str, Any], day: date) -> Path:
        path = self.realtime_dir / f"bot-{self.config.name}-opening-window-{day.isoformat()}.json"
        self.realtime_dir.mkdir(parents=True, exist_ok=True)
        staged = path.with_name(path.name + ".tmp")
        staged.write_text(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        os.replace(staged, path)
        return path

    def prepare_entry(self, now: datetime, market: Market) -> str | None:
        # bot 每分鐘重新載入一次，不記得上一分鐘預約過沒有；行情服務記得，
        # 同一個區間再問一次只是回「已經在收」，不會再問永豐。
        day = now.date()
        if not WATCH_FROM <= now.time() < WATCH_UNTIL:
            return None
        try:
            month = self.calendar.front_delivery_month(day)
        except CalendarUnknown:
            return "opening_window_watch_failed:expiry_unverified"
        try:
            market.watch_opening_window("TX", month, day, self.through)
        except MarketUnavailable as exc:
            return f"opening_window_watch_failed:{exc.code}"
        return "opening_window_watched"

    def decide_entry(self, now: datetime, market: Market) -> EntryDecision:
        day = now.date()
        try:
            month = self.calendar.front_delivery_month(day)
        except CalendarUnknown:
            return EntryDecision(None, "expiry_unverified")
        try:
            window = self._save_window(market.opening_window("TX", month, day, self.through), day)
        except MarketUnavailable as exc:
            return EntryDecision(None, f"opening_window_unavailable:{exc.code}", retry=True)
        except OSError:
            return EntryDecision(None, "opening_window_unwritable", retry=True)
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
            detail = error.get("code")
            return EntryDecision(None, f"signal_failed:{detail if isinstance(detail, str) and _CODE.fullmatch(detail) else 'unknown'}")
        data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
        signal = data.get("signal") if isinstance(data.get("signal"), dict) else {}
        if (
            data.get("strategy_id") != self.config.strategy_id
            or data.get("strategy_version") != self.config.strategy_version
            or signal.get("as_of") != day.isoformat()
        ):
            return EntryDecision(None, "signal_invalid")
        evidence = {
            "raw_signal": signal.get("raw_signal"),
            "decision_reason": signal.get("decision_reason"),
            "signal_contract": signal.get("signal_contract"),
            "front_delivery_month": month,
        }
        if signal.get("raw_signal") == "flat":
            reason = signal.get("decision_reason")
            return EntryDecision(None, reason if reason in FLAT_REASONS else "signal_invalid", evidence=evidence)
        # 訊號契約必須是近月那個月份的 TX；不是就當成訊號無效，不進場。
        if signal.get("raw_signal") != "short" or signal.get("decision_reason") != "signal_short" or signal.get("signal_contract") != "TXF" + month:
            return EntryDecision(None, "signal_invalid", evidence=evidence)
        return EntryDecision("short", "signal_short", delivery_month=month, evidence=evidence)

    def exit_reason(self, now: datetime, position: Position) -> str | None:
        day = now.date()
        if position.trading_date != day.isoformat():
            # 日內策略不留倉；bot 在出場時間沒醒著，醒來第一件事就是出場。
            return "late_exit"
        try:
            settlement = self.calendar.settlement_date(day.year, day.month) == day
        except CalendarUnknown:
            # 查不到是不是結算日時用較早的那個出場時間。
            settlement = True
        due = self.settlement_exit_time if settlement else self.exit_time
        if now.time().replace(second=0, microsecond=0) >= due:
            return "settlement_exit" if settlement else "strategy_exit"
        return None
