"""Exact frozen post-expiry response research behind one small interface."""

from __future__ import annotations

import math
import statistics
from datetime import date, timedelta
from typing import Any


CONTINUATION_ID = "tx-post-expiry-directional-continuation"
REVERSAL_ID = "tx-post-expiry-directional-reversal"
SUPPORTED_IDS = {CONTINUATION_ID, REVERSAL_ID}


class PostExpiryResetError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise PostExpiryResetError(
            "post_expiry_date_invalid",
            "Post-expiry input contains an invalid date",
        ) from exc


def _next_month(value: date) -> str:
    if value.month == 12:
        return f"{value.year + 1:04d}01"
    return f"{value.year:04d}{value.month + 1:02d}"


def _third_wednesday(value: date) -> date:
    first = value.replace(day=1)
    return first.replace(day=1 + (2 - first.weekday()) % 7 + 14)


def _drawdown(returns: list[float]) -> float:
    equity = 1.0
    peak = 1.0
    maximum = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        maximum = min(maximum, equity / peak - 1)
    return maximum


def _parameters(config: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, Any]:
    hypothesis_id = str(hypothesis.get("hypothesis_id", ""))
    if hypothesis_id not in SUPPORTED_IDS:
        raise PostExpiryResetError(
            "post_expiry_hypothesis_unsupported",
            "Only the two frozen post-expiry hypotheses are supported",
        )
    expected = {
        "event": "official_monthly_last_trading_day",
        "signal_price_change": "expiry_contract_close_minus_open",
        "response": "continuation" if hypothesis_id == CONTINUATION_ID else "reversal",
        "execution_day": "next_complete_trading_day",
        "execution_contract": "newly_active_explicit_r1_month",
        "entry": "day_session_open",
        "exit": "day_session_close",
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    supplied = hypothesis.get("parameters")
    if not isinstance(supplied, dict) or any(
        supplied.get(key) != value for key, value in expected.items()
    ):
        raise PostExpiryResetError(
            "post_expiry_parameters_invalid",
            "Post-expiry parameters differ from the frozen rule",
        )
    try:
        values = {
            "hypothesis_id": hypothesis_id,
            "evaluation_start": _day(config["evaluation_start_date"]),
            "evaluation_end": _day(config["evaluation_end_date"]),
            "cost_per_side": float(config["cost_points_per_side"]),
            "annualization": int(config["annualization_periods"]),
            "point_value": float(config["point_value_twd"]),
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise PostExpiryResetError(
            "post_expiry_config_invalid",
            "Post-expiry config is incomplete",
        ) from exc
    if (
        values["evaluation_end"] < values["evaluation_start"]
        or not math.isclose(values["cost_per_side"], 6.0, abs_tol=1e-12)
        or values["annualization"] != 252
        or values["point_value"] <= 0
    ):
        raise PostExpiryResetError(
            "post_expiry_config_invalid",
            "Post-expiry config must preserve frozen cost and annualization",
        )
    return values


def evaluate_post_expiry_reset(
    day_rows: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Replay the frozen event rule using explicit monthly contracts only."""

    parameters = _parameters(config, hypothesis)
    rows: dict[tuple[date, str], dict[str, Any]] = {}
    trading_days: set[date] = set()
    for source in day_rows:
        current = _day(source.get("date"))
        contract = str(source.get("contract", ""))
        try:
            opening = float(source["open"])
            closing = float(source["close"])
            volume = float(source.get("volume") or 0)
        except (KeyError, TypeError, ValueError) as exc:
            raise PostExpiryResetError(
                "post_expiry_daily_invalid",
                "TX daily row contains invalid prices",
            ) from exc
        if len(contract) != 6 or not contract.isdigit() or volume < 0:
            raise PostExpiryResetError(
                "post_expiry_daily_invalid",
                "TX daily row violates the explicit-contract contract",
            )
        if volume == 0 and opening == 0 and closing == 0:
            continue
        if min(opening, closing) <= 0:
            raise PostExpiryResetError(
                "post_expiry_daily_invalid",
                "A traded TX row contains a non-positive price",
            )
        key = (current, contract)
        normalized = {
            "date": current,
            "contract": contract,
            "open": opening,
            "close": closing,
            "volume": volume,
        }
        if key in rows and rows[key] != normalized:
            raise PostExpiryResetError(
                "post_expiry_daily_conflict",
                "TX daily rows conflict for one explicit contract and date",
            )
        rows[key] = normalized
        trading_days.add(current)

    ordered_days = sorted(trading_days)
    day_index = {value: index for index, value in enumerate(ordered_days)}
    trades: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    contract_mismatch_cash = 0
    zero_signal_cash = 0
    for year in range(parameters["evaluation_start"].year, parameters["evaluation_end"].year + 1):
        for month in range(1, 13):
            nominal = _third_wednesday(date(year, month, 1))
            expiry = next(
                (item for item in ordered_days if nominal <= item <= nominal + timedelta(days=14)),
                None,
            )
            if expiry is None or expiry not in day_index or day_index[expiry] + 1 >= len(ordered_days):
                continue
            execution_day = ordered_days[day_index[expiry] + 1]
            if not parameters["evaluation_start"] <= execution_day <= parameters["evaluation_end"]:
                continue
            signal_contract = f"{year:04d}{month:02d}"
            execution_contract = _next_month(date(year, month, 1))
            signal_row = rows.get((expiry, signal_contract))
            execution_row = rows.get((execution_day, execution_contract))
            if signal_row is None or execution_row is None:
                contract_mismatch_cash += 1
                events.append(
                    {
                        "signal_date": expiry.isoformat(),
                        "execution_date": execution_day.isoformat(),
                        "signal_contract": signal_contract,
                        "execution_contract": execution_contract,
                        "position": 0,
                        "event": "contract_mismatch_cash",
                        "net_pnl_points": 0.0,
                        "end_of_day_position": 0,
                    }
                )
                continue
            signal_move = signal_row["close"] - signal_row["open"]
            if signal_move == 0:
                zero_signal_cash += 1
                events.append(
                    {
                        "signal_date": expiry.isoformat(),
                        "execution_date": execution_day.isoformat(),
                        "signal_contract": signal_contract,
                        "execution_contract": execution_contract,
                        "position": 0,
                        "event": "zero_expiry_move_cash",
                        "net_pnl_points": 0.0,
                        "end_of_day_position": 0,
                    }
                )
                continue
            position = 1 if signal_move > 0 else -1
            if parameters["hypothesis_id"] == REVERSAL_ID:
                position *= -1
            gross = position * (execution_row["close"] - execution_row["open"])
            net = gross - parameters["cost_per_side"] * 2
            trade = {
                    "signal_date": expiry.isoformat(),
                    "execution_date": execution_day.isoformat(),
                    "signal_contract": signal_contract,
                    "execution_contract": execution_contract,
                    "signal_move_points": signal_move,
                    "direction": "long" if position > 0 else "short",
                    "position": position,
                    "entry_price": execution_row["open"],
                    "exit_price": execution_row["close"],
                    "gross_pnl_points": gross,
                    "net_pnl_points": net,
                    "end_of_day_position": 0,
                    "exit_reason": "day_session_close",
                    "event": "post_expiry_trade",
                }
            trades.append(trade)
            events.append(trade)

    evaluation_days = [
        item
        for item in ordered_days
        if parameters["evaluation_start"] <= item <= parameters["evaluation_end"]
    ]
    if not evaluation_days:
        raise PostExpiryResetError(
            "post_expiry_evaluation_empty",
            "No TX trading day is available in the evaluation window",
        )
    trade_by_day = {_day(item["execution_date"]): item for item in trades}
    period_log: list[dict[str, Any]] = []
    daily_returns: list[float] = []
    for current in evaluation_days:
        trade = trade_by_day.get(current)
        net = float(trade["net_pnl_points"]) if trade is not None else 0.0
        normalization = float(trade["entry_price"]) if trade is not None else 1.0
        daily_returns.append(net / normalization if trade is not None else 0.0)
        period_log.append(
            {
                "execution_date": current.isoformat(),
                "position": int(trade["position"]) if trade is not None else 0,
                "net_pnl_points": net,
                "end_of_day_position": 0,
                "event": trade["event"] if trade is not None else "cash",
            }
        )
    total_return = math.prod(1 + value for value in daily_returns) - 1
    mean_return = statistics.mean(daily_returns)
    deviation = statistics.stdev(daily_returns) if len(daily_returns) > 1 else 0.0
    trade_pnls = [float(item["net_pnl_points"]) for item in trades]
    trade_mean = statistics.mean(trade_pnls) if trade_pnls else None
    trade_deviation = statistics.stdev(trade_pnls) if len(trade_pnls) > 1 else None
    trade_t = (
        trade_mean / (trade_deviation / math.sqrt(len(trade_pnls)))
        if trade_mean is not None and trade_deviation not in (None, 0)
        else None
    )
    gross_wins = sum(max(value, 0.0) for value in trade_pnls)
    gross_losses = -sum(min(value, 0.0) for value in trade_pnls)
    return {
        "sample": {
            "start": evaluation_days[0].isoformat(),
            "end": evaluation_days[-1].isoformat(),
            "observations": len(evaluation_days),
        },
        "frozen_hypothesis_id": parameters["hypothesis_id"],
        "period_log": period_log,
        "event_log": events,
        "round_trip_log": trades,
        "trade_log": trades,
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": (
                (1 + total_return) ** (parameters["annualization"] / len(daily_returns)) - 1
                if total_return > -1
                else None
            ),
            "annualized_volatility": deviation * math.sqrt(parameters["annualization"]),
            "sharpe_zero_rate": (
                mean_return / deviation * math.sqrt(parameters["annualization"])
                if deviation
                else None
            ),
            "max_drawdown": _drawdown(daily_returns),
            "round_trips": len(trades),
            "long_round_trips": sum(item["direction"] == "long" for item in trades),
            "short_round_trips": sum(item["direction"] == "short" for item in trades),
            "total_gross_pnl_points": sum(item["gross_pnl_points"] for item in trades),
            "total_pnl_points": sum(item["net_pnl_points"] for item in trades),
            "total_pnl_twd_per_contract": (
                sum(item["net_pnl_points"] for item in trades) * parameters["point_value"]
            ),
            "win_rate": (
                sum(item["net_pnl_points"] > 0 for item in trades) / len(trades)
                if trades
                else None
            ),
            "average_net_pnl_points_per_trade": trade_mean,
            "profit_factor": gross_wins / gross_losses if gross_losses else None,
            "trade_pnl_t_statistic": trade_t,
            "trade_pnl_two_sided_normal_p_value": (
                math.erfc(abs(trade_t) / math.sqrt(2)) if trade_t is not None else None
            ),
            "eligible_expiry_events": len(events),
            "contract_mismatch_cash_observations": contract_mismatch_cash,
            "zero_expiry_move_cash_observations": zero_signal_cash,
            "maximum_daily_round_trips_observed": 1 if trades else 0,
            "round_trip_limit_violations": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
        },
        "calendar_integrity_evidence": {
            "last_trading_day_rule": "third_wednesday_adjusted_to_next_verified_tx_trading_day",
            "signal_uses_completed_expiry_day": True,
            "execution_uses_next_complete_trading_day": True,
            "explicit_contract_substitution_allowed": False,
            "future_execution_price_in_signal": False,
            "position_after_day_close": 0,
        },
        "warnings": [
            "Research-only engine; no Agent Signal, Go Runtime, Paper, Risk, Broker, Automation, deployment, or Live effect",
            "The signal uses the completed expiring monthly contract and executes only on the next verified trading day in the explicit next-month contract",
        ],
    }
