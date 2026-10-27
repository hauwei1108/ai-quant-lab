"""Shared strategy interface: one causal decision for backtest and Paper signal.

A strategy answers only "what to do on this trading day" from data visible at
its decision time.  It has no sizing, Risk, Broker or order authority; the
Runtime executes the declarative ExecutionContract.  `backtest run` and
`backtest signal` call the same `decide`, so the two cannot drift apart.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import math
from typing import Any, Mapping, Protocol, Sequence
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")
SIDES = {"long", "short", "cash"}


class StrategyApiError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class Intent:
    """A raw entry intent; Regime gate, Portfolio, Risk and Broker stay outside."""

    side: str
    reason: str
    detail: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.side not in SIDES or not self.reason or {"side", "reason"} & set(self.detail):
            raise StrategyApiError("intent_invalid", "Intent needs a known side, a reason and no duplicated keys")

    def record(self) -> dict[str, Any]:
        return {"side": self.side, "reason": self.reason, **self.detail}


@dataclass(frozen=True)
class ExecutionContract:
    """The frozen execution rules that the Go Runtime also reads from YAML."""

    product: str
    session: str
    maximum_contracts: int
    protective_stop_points: float
    entry_at: str
    entry_price_bar_label: str
    exit_at: str
    maximum_planned_loss_twd: float
    minimum_trading_days_to_expiry: int

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "ExecutionContract":
        try:
            contract = cls(
                product=str(value["product"]),
                session=str(value["session"]),
                maximum_contracts=value["maximum_contracts"],
                protective_stop_points=value["protective_stop_points"],
                entry_at=str(value["entry_at"]),
                entry_price_bar_label=str(value["entry_price_bar_label"]),
                exit_at=str(value["exit_at"]),
                maximum_planned_loss_twd=value["maximum_planned_loss_twd"],
                minimum_trading_days_to_expiry=value["minimum_trading_days_to_expiry"],
            )
            for label in (contract.entry_at, contract.entry_price_bar_label, contract.exit_at):
                datetime.strptime(label, "%H:%M")
        except (KeyError, TypeError, ValueError) as exc:
            raise StrategyApiError("execution_contract_invalid", "Execution contract is incomplete") from exc
        numbers = (contract.protective_stop_points, contract.maximum_planned_loss_twd)
        if (type(contract.maximum_contracts) is not int or contract.maximum_contracts < 1
                or type(contract.minimum_trading_days_to_expiry) is not int
                or any(isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item) or item <= 0 for item in numbers)):
            raise StrategyApiError("execution_contract_invalid", "Execution contract values are invalid")
        return contract

    def decision_at(self, trading_day: date) -> datetime:
        return datetime.combine(trading_day, datetime.strptime(self.entry_at, "%H:%M").time(), tzinfo=TAIPEI)

    @property
    def last_bar_label(self) -> str:
        """Scheduled flatten uses the close of the bar ending one minute before exit_at."""
        return (datetime.strptime(self.exit_at, "%H:%M") - timedelta(minutes=1)).strftime("%H:%M")


class CausalView:
    """Data as it existed at `decision_at`; later observations are never returned.

    Daily-style rows (prices, regime tags, auxiliary facts) need an ISO `date`
    and count only when their session completed before the trading day.
    Minute sessions are keyed by ISO date and keep bars labelled at or before
    `decision_at`.
    """

    def __init__(
        self,
        decision_at: datetime,
        *,
        daily: Mapping[str, Sequence[Mapping[str, Any]]],
        minutes: Mapping[str, Mapping[str, Mapping[str, Any] | None]] | None = None,
    ):
        if decision_at.tzinfo is None:
            raise StrategyApiError("decision_time_invalid", "Decision time needs an explicit timezone")
        self.decision_at = decision_at
        self.trading_day = decision_at.astimezone(TAIPEI).date()
        self._daily = daily
        self._minutes = minutes or {}

    def daily(self, name: str) -> list[Mapping[str, Any]]:
        cutoff = self.trading_day.isoformat()
        return [row for row in self._daily[name] if str(row.get("date")) < cutoff]

    def minutes(self, name: str) -> dict[str, Any] | None:
        session = self._minutes.get(name, {}).get(self.trading_day.isoformat())
        if session is None:
            return None
        visible = []
        for bar in session.get("bars", []):
            try:
                at = datetime.fromisoformat(str(bar["timestamp"]))
            except (KeyError, ValueError) as exc:
                raise StrategyApiError("minute_date_invalid", "Minute evidence has no explicit timestamp") from exc
            if at.tzinfo is None:
                raise StrategyApiError("minute_date_invalid", "Minute evidence has no explicit timezone")
            if at <= self.decision_at:
                visible.append(bar)
        return {**session, "bars": visible}


class FrozenStrategy(Protocol):
    engine_id: str

    def validate(self, strategy: Mapping[str, Any], config: Mapping[str, Any]) -> None: ...

    def execution(self) -> ExecutionContract: ...

    def decide(self, view: CausalView) -> Intent: ...


_REGISTRY: dict[str, FrozenStrategy] = {}


def register(strategy: FrozenStrategy) -> FrozenStrategy:
    if strategy.engine_id in _REGISTRY:
        raise StrategyApiError("strategy_duplicate", "Engine is already registered")
    _REGISTRY[strategy.engine_id] = strategy
    return strategy


def lookup(engine_id: str) -> FrozenStrategy | None:
    return _REGISTRY.get(engine_id)


def _bars_by_label(day: str, session: Mapping[str, Any] | None) -> dict[str, Mapping[str, Any]]:
    result: dict[str, Mapping[str, Any]] = {}
    for bar in (session or {}).get("bars", []):
        at = datetime.fromisoformat(str(bar["timestamp"]))
        if at.tzinfo is None or at.second or at.microsecond or at.astimezone(TAIPEI).date().isoformat() != day:
            raise StrategyApiError("minute_date_invalid", "Minute evidence has no matching explicit trading date/timezone")
        label = at.astimezone(TAIPEI).strftime("%H:%M")
        if label in result:
            raise StrategyApiError("minute_duplicate", "Duplicate minute evidence")
        result[label] = bar
    return result


def day_flat_fixed_stop_fill(
    day: str,
    session: Mapping[str, Any] | None,
    side: str,
    contract: ExecutionContract,
    cost_points_per_side: float,
    *,
    point_value_twd: float,
) -> dict[str, Any] | None:
    """Simulate one day-flat trade with a fixed protective stop; None when bars are missing.

    Entry is the open of the entry bar.  A bar touching the stop exits at the
    stop, or at the bar open when it gapped through.  Otherwise the position
    is flattened at the close of the bar before `exit_at`.
    """
    bars = _bars_by_label(day, session)
    first, last = contract.entry_price_bar_label, contract.last_bar_label
    labels = sorted(label for label in bars if first <= label <= last)
    expected_count = int((datetime.strptime(last, "%H:%M") - datetime.strptime(first, "%H:%M")).total_seconds() // 60) + 1
    if not labels or labels[0] != first or labels[-1] != last or len(labels) != expected_count:
        return None
    entry = float(bars[first]["open"])
    sign = 1 if side == "long" else -1
    stop = entry - sign * contract.protective_stop_points
    exit_price, reason, exit_label = float(bars[last]["close"]), "scheduled_flatten_price_proxy", last
    for label in labels:
        bar = bars[label]
        opening, high, low, closing = (float(bar[name]) for name in ("open", "high", "low", "close"))
        if any(not math.isfinite(value) or value <= 0 for value in (opening, high, low, closing)) or high < max(opening, closing) or low > min(opening, closing):
            raise StrategyApiError("execution_price_invalid", "Execution OHLC is invalid")
        if (sign == 1 and low <= stop) or (sign == -1 and high >= stop):
            exit_price = min(opening, stop) if sign == 1 else max(opening, stop)
            reason, exit_label = "protective_stop", label
            break
    gross = sign * (exit_price - entry)
    net = gross - cost_points_per_side * 2
    return {"entry_date": day, "exit_date": day, "direction": side, "entry_price": entry, "exit_price": exit_price, "entry_at": contract.entry_at, "entry_source_bar_label": first, "exit_source_bar_label": exit_label, "exit_reason": reason, "gross_pnl_points": gross, "cost_points": cost_points_per_side * 2, "net_pnl_points": net, "planned_loss_overrun_twd": max(0, -net * point_value_twd - contract.maximum_planned_loss_twd), "end_of_day_position": 0}
