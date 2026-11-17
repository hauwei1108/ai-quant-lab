"""日盤收盤後才有訊號、當晚夜盤進場、隔天清晨夜盤收盤前出場的策略。夜盤價格衝擊用。

訊號本身不寫在這裡：由回測用的同一份 Signal Runtime（`backtest signal`）依
凍結設定算出。它要當天完整的日盤分鐘 K 棒（近月與次月）當證據。bot 不自己向
永豐抓這一份：主機把它寫在行情資料夾的 session-evidence/<商品>-<日期>-<來源>.json，
bot 唯讀看得到，就讀當天最新寫的那一份。寫的有兩邊：主機的資料工作收盤後向行情
服務要來的（來源是 bot-data；workspace/decisions/2026-11-17-bot-data-sync.md），
以及舊 Paper 每天 15:00 夜盤開盤那一步自己抓的（來源是它的 release；和 B1 讀
14:00 的期現價差檔同一種做法，workspace/plans/2026-11-13-one-bot-per-strategy.md）。
兩邊那天都沒抓到就沒有檔，bot 當天空手並記下原因。

這個檔只做凍結規則裡屬於執行的部分。對訊號答案的檢查照舊 Paper 收夜盤訊號時
的那幾項（internal/papercontrol/capability_night.go 的 nightSignalValid，以及
internal/agentpaper/night_signal_evidence.go 對進場訊號的要求）：

- 證據：只用當天的、不是換版演練留下的那一份；訊號程式回報它讀的檔，必須就是
  bot 看過的那一份（中間被換掉就下一分鐘再問）。
- 答案：必須是「當晚夜盤進場、清晨 05:00 前歸零」的那一種，沒有讀未來的成交價，
  也不帶任何風控或下單的核准。
- 方向：只有設定檔寫明的方向與訊號原因才進場，其他答案一律當天空手。
- 市場狀態：訊號程式自己照日線算（答案裡的 regime_*_evidence）。有方向時，它
  必須是凍結的策略版本寫明可以進場的狀態與方向，衝擊、波幅、參考樣本與到期
  那幾個旗標也都要成立，不然就是訊號無效。
- 契約：訊號綁的近月必須是當晚夜盤的近月（結算日當天起是次月）。
- 進場：進場時間起的時段內，等到證據檔出現就判斷一次；過了時段就是當天空手，
  不補單。
- 出場：隔天清晨的出場時間。那一盤 05:00 收盤後還有部位只會是 bot 沒醒著，
  下一次有盤時醒來就出場。
- 停損由引擎每分鐘檢查。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from ..book import Position
from ..calendar import NIGHT_CLOSES, NIGHT_OPENS, CalendarUnknown, TradingCalendar
from ..config import BotConfig, ConfigError, clock_setting, grace_setting
from ..market import Market
from . import EntryDecision
from .regime import load_eligibility
from .signal_runtime import ROOT, SignalRunner, ask_envelope, configured_entry, run_tool, signal_settings

TAIPEI = ZoneInfo("Asia/Taipei")
_MONTH = re.compile(r"[0-9]{6}")
_RELEASE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}")
# 訊號程式讀證據檔時的這幾種錯誤，是檔還沒寫完或剛被換掉重抓：時段內下一分鐘再問。
_EVIDENCE_NOT_READY = frozenset(
    f"signal_failed:operational_session_evidence_{kind}" for kind in ("missing", "invalid", "incomplete", "hash_mismatch", "aggregate_mismatch")
)
_REGIME_DIRECTIONS = ("Bull", "Bear", "Sideway", "uncertain")
_EFFECTIVE_SESSION = "next_exchange_trading_date_night_session_1500_to_0500"
_CONTRACT_RULE = "same_explicit_near_contract_if_still_near_and_expiry_safe"
# 有方向的答案裡，這幾個旗標都要是 true：到期夠遠、參考樣本夠、衝擊成立、波幅成立。
_ENTRY_FLAGS = ("signal_contract_eligible", "reference_ready", "shock_triggered", "true_range_filter_passed")
# 訊號程式的答案裡，除了方向、原因、契約與市場狀態之外，連同判斷一起記進帳本的數字（有才記）。
_SIGNAL_DETAIL = ("intraday_return", "shock_boundary", "true_range_atr_ratio", "signal_contract_eligible", "shock_triggered", "true_range_filter_passed")


def run_night_signal(arguments: list[str]) -> tuple[int, str]:
    # 舊 Paper 給這一支訊號 170 秒；進場時段有十分鐘，等得起。
    return run_tool("backtest", arguments, 170)


def todays_evidence(folder: Path, product: str, day: date) -> tuple[Path | None, str, str]:
    """舊 Paper 當天抓好的日盤 K 棒檔。

    回傳（路徑, 內容的 SHA-256, ""）；還沒有能用的就回（None, "", 原因）。檔名帶
    release，同一天有好幾份時用最新寫的那一份。換版的夜盤演練也會寫這一天的檔
    （historical_rehearsal 是 true），舊 Paper 自己不拿它進場，bot 也不拿。
    """
    prefix, found = f"{product.lower()}-{day.isoformat()}-", []
    try:
        for path in folder.iterdir():
            name = path.name
            if not name.startswith(prefix) or not name.endswith(".json") or not _RELEASE.fullmatch(name[len(prefix) : -len(".json")]):
                continue
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                found.append((path.stat().st_mtime_ns, name))
            except OSError:
                continue
    except OSError:
        return None, "", "session_evidence_unavailable"
    if not found:
        return None, "", "session_evidence_unavailable"
    for _, name in sorted(found, reverse=True):
        path = folder / name
        try:
            raw = path.read_bytes()
            envelope = json.loads(raw)
        except (OSError, ValueError):
            continue
        data = envelope.get("data") if isinstance(envelope, dict) else None
        if isinstance(data, dict) and data.get("historical_rehearsal") is False:
            return path, hashlib.sha256(raw).hexdigest(), ""
    # 有檔但都還不能用：正在寫（讀不出來），或只有換版演練留下的。
    return None, "", "session_evidence_not_ready"


class NightSession:
    def __init__(
        self,
        config: BotConfig,
        calendar: TradingCalendar,
        *,
        signal_runner: SignalRunner | None = None,
        evidence_dir: str | Path | None = None,
    ) -> None:
        settings = config.plugin_settings
        self.config, self.calendar = config, calendar
        self.entry_time = clock_setting(settings, "entry_time")
        self.exit_time = clock_setting(settings, "exit_time")
        if self.entry_time < NIGHT_OPENS or self.exit_time >= NIGHT_CLOSES:
            raise ConfigError("bot_config_invalid", "plugin_settings.entry_time 要在夜盤開盤（15:00）之後，exit_time 要在隔天清晨夜盤收盤（05:00）之前")
        self.entry_grace = grace_setting(settings)
        if (datetime.combine(date.min, self.entry_time) + self.entry_grace).date() != date.min:
            # 引擎一個日曆日記一筆判斷；時段跨到隔天，沒等到檔的那一天就不會有紀錄。
            raise ConfigError("bot_config_invalid", "plugin_settings.entry_time 加上 entry_grace_seconds 不能跨過午夜")
        self.signal_config, self.entry_signals = signal_settings(settings)
        self.eligibility = load_eligibility(config)
        # 訊號程式只收受治理的 session-evidence 目錄裡的檔；主機上是舊 Paper 的行情資料夾（唯讀）。
        self.evidence_dir = Path(evidence_dir or ROOT / "workspace" / "data" / "market" / "session-evidence")
        self._run = signal_runner or run_night_signal

    def entry_window(self, day: date) -> tuple[datetime, datetime]:
        opens = datetime.combine(day, self.entry_time, tzinfo=TAIPEI)
        return opens, opens + self.entry_grace

    def decide_entry(self, now: datetime, market: Market) -> EntryDecision:
        day = now.date()
        try:
            month = self.calendar.front_delivery_month(day)
        except CalendarUnknown:
            return EntryDecision(None, "expiry_unverified")
        path, digest, missing = todays_evidence(self.evidence_dir, self.config.product, day)
        if path is None:
            return EntryDecision(None, missing, retry=True)
        evidence: dict[str, Any] = {"front_delivery_month": month, "session_evidence": path.name, "session_evidence_sha256": digest}
        envelope, failure = ask_envelope(self._run, self.config, self.signal_config, day, ["--session-evidence", str(path)])
        if envelope is None:
            return EntryDecision(None, failure, retry=failure in _EVIDENCE_NOT_READY, evidence=evidence)
        data, signal, listed = envelope["data"], envelope["data"]["signal"], envelope.get("evidence")
        used = [item.get("sha256") for item in listed if isinstance(item, dict) and item.get("type") == "operational_session_evidence"] if isinstance(listed, list) else []
        if len(used) == 1 and used[0] != digest:
            # 訊號程式讀到的不是 bot 看過的那一份（舊 Paper 剛好在這中間重抓）：下一分鐘再問。
            return EntryDecision(None, "session_evidence_changed", retry=True)
        direction, volatility, near = signal.get("regime_direction_evidence"), signal.get("regime_volatility_evidence"), signal.get("signal_near_contract")
        evidence.update(
            raw_signal=signal.get("raw_signal"),
            decision_reason=signal.get("decision_reason"),
            signal_near_contract=near,
            regime_direction=direction,
            regime_volatility=volatility,
            regime_applicable=signal.get("regime_applicable_evidence"),
        )
        evidence.update({key: signal[key] for key in _SIGNAL_DETAIL if signal.get(key) is not None})
        if (
            len(used) != 1
            or direction not in _REGIME_DIRECTIONS
            or signal.get("effective_session") != _EFFECTIVE_SESSION
            or signal.get("execution_contract_rule") != _CONTRACT_RULE
            or signal.get("future_execution_prices_read") is not False
            or data.get("risk_approved") is not False
            or data.get("execution_authorized") is not False
        ):
            return EntryDecision(None, "signal_invalid", evidence=evidence)
        side, reason = configured_entry(signal, self.entry_signals)
        if side is None:
            return EntryDecision(None, reason, evidence=evidence)
        if (
            not isinstance(near, str)
            or not _MONTH.fullmatch(near)
            or signal.get("regime_applicable_evidence") is not True
            or self.eligibility.refusal(direction, volatility, side) is not None
            or any(signal.get(flag) is not True for flag in _ENTRY_FLAGS)
            or signal.get("ohlc_complete") is False
        ):
            return EntryDecision(None, "signal_invalid", evidence=evidence)
        if near != month:
            return EntryDecision(None, "signal_contract_not_front_month", evidence=evidence)
        return EntryDecision(side, reason, delivery_month=month, evidence=evidence)

    def exit_reason(self, now: datetime, position: Position) -> str | None:
        # 這一筆是進場那一天開的夜盤，收在隔一個日曆日的清晨（週五的夜盤收在週六清晨）。
        morning = date.fromisoformat(position.trading_date) + timedelta(days=1)
        if now >= datetime.combine(morning, NIGHT_CLOSES, tzinfo=TAIPEI):
            # 這一型不留到下一盤；bot 在出場時間沒醒著，醒來第一件事就是出場。
            return "late_exit"
        if now >= datetime.combine(morning, self.exit_time, tzinfo=TAIPEI):
            return "strategy_exit"
        return None
