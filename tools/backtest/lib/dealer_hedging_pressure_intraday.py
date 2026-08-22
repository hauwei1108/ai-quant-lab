"""Research-only dealer TX/TXO hedging-pressure unwind evaluator."""

from __future__ import annotations

import math
import statistics
from datetime import date
from typing import Any


HYPOTHESIS_ID = "tx-dealer-hedging-pressure-unwind"


class DealerHedgingPressureError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise DealerHedgingPressureError(
            "dealer_hedging_date_invalid",
            "Dealer hedging research input contains an invalid date",
        ) from exc


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _drawdown(returns: list[float]) -> float:
    equity = 1.0
    peak = 1.0
    maximum = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        maximum = min(maximum, equity / peak - 1)
    return maximum


def _validated_parameters(
    config: dict[str, Any], hypothesis: dict[str, Any]
) -> dict[str, Any]:
    parameters = hypothesis.get("parameters")
    exact = {
        "participant": "dealer",
        "source_datasets": [
            "TaiwanFuturesInstitutionalInvestors",
            "TaiwanOptionInstitutionalInvestors",
        ],
        "futures_product": "TX",
        "options_product": "TXO",
        "futures_net_flow_formula": "long_deal_volume - short_deal_volume",
        "options_directional_flow_formula": "(call_long_deal_volume - call_short_deal_volume) - (put_long_deal_volume - put_short_deal_volume)",
        "require_opposite_nonzero_futures_options_signs": True,
        "require_signal_day_tx_return_opposite_regime": True,
        "maximum_round_trips_per_day": 1,
        "end_of_day_flat": True,
    }
    if (
        hypothesis.get("hypothesis_id") != HYPOTHESIS_ID
        or not isinstance(parameters, dict)
        or any(parameters.get(key) != value for key, value in exact.items())
    ):
        raise DealerHedgingPressureError(
            "dealer_hedging_parameters_invalid",
            "Dealer hedging hypothesis violates its frozen formula and day-flat contract",
        )
    try:
        values = {
            "evaluation_start_date": _day(config["evaluation_start_date"]),
            "evaluation_end_date": _day(config["evaluation_end_date"]),
            "reference_observations": int(config["reference_observations"]),
            "minimum_prior_observations": int(config["minimum_prior_observations"]),
            "absolute_futures_flow_percentile": float(
                config["absolute_futures_flow_percentile"]
            ),
            "maximum_calendar_gap_days": int(config["maximum_calendar_gap_days"]),
            "minimum_trading_days_to_expiry": int(
                config["minimum_trading_days_to_expiry"]
            ),
            "cost_points_per_side": float(config["cost_points_per_side"]),
            "annualization_periods": int(config["annualization_periods"]),
            "point_value_twd": float(config["point_value_twd"]),
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise DealerHedgingPressureError(
            "dealer_hedging_config_invalid",
            "Dealer hedging backtest config is incomplete",
        ) from exc
    frozen = {
        "reference_observations": 252,
        "minimum_prior_observations": 126,
        "absolute_futures_flow_percentile": 0.70,
        "maximum_calendar_gap_days": 4,
        "minimum_trading_days_to_expiry": 3,
    }
    if (
        values["evaluation_end_date"] < values["evaluation_start_date"]
        or any(values[key] != value for key, value in frozen.items())
        or values["cost_points_per_side"] < 0
        or values["annualization_periods"] != 252
        or values["point_value_twd"] <= 0
    ):
        raise DealerHedgingPressureError(
            "dealer_hedging_config_invalid",
            "Dealer hedging config does not preserve the frozen research contract",
        )
    return values


def _dealer_by_date(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    identities: dict[tuple[str, str, str | None], dict[str, Any]] = {}
    for source in rows:
        row = dict(source)
        day_text = str(row.get("date", ""))
        _day(day_text)
        identity = (day_text, str(row.get("market", "")), row.get("option_type"))
        try:
            long_volume = int(row["long_deal_volume"])
            short_volume = int(row["short_deal_volume"])
            long_oi = int(row["long_open_interest"])
            short_oi = int(row["short_open_interest"])
        except (KeyError, TypeError, ValueError) as exc:
            raise DealerHedgingPressureError(
                "dealer_hedging_market_invalid",
                "Dealer derivatives observation contains invalid values",
            ) from exc
        valid_identity = (
            (row.get("market"), row.get("product"), row.get("option_type"))
            in {
                ("futures", "TX", None),
                ("options", "TXO", "call"),
                ("options", "TXO", "put"),
            }
        )
        if (
            row.get("investor") != "dealer"
            or row.get("observation_status") != "complete"
            or not valid_identity
            or min(long_volume, short_volume, long_oi, short_oi) < 0
        ):
            raise DealerHedgingPressureError(
                "dealer_hedging_market_invalid",
                "Dealer derivatives observation violates the frozen identity contract",
            )
        normalized = {
            **row,
            "long_deal_volume": long_volume,
            "short_deal_volume": short_volume,
        }
        existing = identities.get(identity)
        if existing is not None and existing != normalized:
            raise DealerHedgingPressureError(
                "dealer_hedging_market_conflict",
                "Dealer derivatives observations conflict for one date and identity",
            )
        identities[identity] = normalized

    required = {("futures", None), ("options", "call"), ("options", "put")}
    grouped: dict[str, dict[tuple[str, str | None], dict[str, Any]]] = {}
    for (day_text, market, option_type), row in identities.items():
        grouped.setdefault(day_text, {})[(market, option_type)] = row
    observations: list[dict[str, Any]] = []
    for day_text, components in sorted(grouped.items()):
        if set(components) != required:
            raise DealerHedgingPressureError(
                "dealer_hedging_market_incomplete",
                "Dealer derivatives date is missing TX futures or TXO call/put",
            )
        futures = components[("futures", None)]
        call = components[("options", "call")]
        put = components[("options", "put")]
        observations.append(
            {
                "date": day_text,
                "futures_net_flow": futures["long_deal_volume"]
                - futures["short_deal_volume"],
                "options_directional_flow": (
                    call["long_deal_volume"] - call["short_deal_volume"]
                )
                - (put["long_deal_volume"] - put["short_deal_volume"]),
            }
        )
    return observations


def evaluate_dealer_hedging_pressure_intraday(
    prices: list[dict[str, Any]],
    dealer_rows: list[dict[str, Any]],
    regime_tags: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate the one frozen prior-only hedge-unwind rule."""

    parameters = _validated_parameters(config, hypothesis)
    if len(prices) != len(regime_tags):
        raise DealerHedgingPressureError(
            "dealer_hedging_regime_alignment_invalid",
            "Dealer hedging Regime tags do not align with TX observations",
        )
    observations = _dealer_by_date(dealer_rows)
    dealer_index = {item["date"]: index for index, item in enumerate(observations)}
    dealer_by_date = {item["date"]: item for item in observations}
    regimes = {str(row.get("date")): regime_tags[index] for index, row in enumerate(prices)}
    evaluation_indices = [
        index
        for index, row in enumerate(prices)
        if index > 0
        and parameters["evaluation_start_date"] <= _day(row["date"])
        <= parameters["evaluation_end_date"]
    ]
    if not evaluation_indices:
        raise DealerHedgingPressureError(
            "dealer_hedging_evaluation_empty",
            "No complete TX day is available in the evaluation period",
        )

    returns: list[float] = []
    gross_values: list[float] = []
    net_values: list[float] = []
    period_log: list[dict[str, Any]] = []
    trade_log: list[dict[str, Any]] = []
    warmup_cash = missing_cash = contract_cash = expiry_cash = gap_cash = 0
    regime_cash = sign_cash = threshold_cash = price_cash = 0

    for execution_index in evaluation_indices:
        execution = prices[execution_index]
        signal_price = prices[execution_index - 1]
        signal_date = str(signal_price["date"])
        signal = dealer_by_date.get(signal_date)
        tag = regimes.get(signal_date, {})
        position = 0
        reason = "cash"
        threshold = None
        if signal is None:
            missing_cash += 1
            reason = "missing_dealer_context_cash"
        elif tag.get("direction") not in {"Bull", "Bear"} or tag.get(
            "volatility"
        ) not in {"Low", "Normal", "High"}:
            regime_cash += 1
            reason = "ineligible_regime_cash"
        else:
            index = dealer_index[signal_date]
            prior = observations[
                max(0, index - parameters["reference_observations"]) : index
            ]
            if len(prior) < parameters["minimum_prior_observations"]:
                warmup_cash += 1
                reason = "reference_warmup_cash"
            else:
                threshold = _percentile(
                    [abs(float(item["futures_net_flow"])) for item in prior],
                    parameters["absolute_futures_flow_percentile"],
                )
                futures_flow = float(signal["futures_net_flow"])
                options_flow = float(signal["options_directional_flow"])
                signal_return = float(signal_price["close"]) - float(signal_price["open"])
                if (
                    futures_flow == 0
                    or options_flow == 0
                    or futures_flow * options_flow >= 0
                ):
                    sign_cash += 1
                    reason = "hedge_signs_not_opposite_cash"
                elif abs(futures_flow) < threshold:
                    threshold_cash += 1
                    reason = "futures_flow_not_extreme_cash"
                elif tag["direction"] == "Bull" and not (
                    futures_flow < 0 and options_flow > 0 and signal_return < 0
                ):
                    price_cash += 1
                    reason = "bull_hedge_package_incomplete_cash"
                elif tag["direction"] == "Bear" and not (
                    futures_flow > 0 and options_flow < 0 and signal_return > 0
                ):
                    price_cash += 1
                    reason = "bear_hedge_package_incomplete_cash"
                else:
                    position = 1 if tag["direction"] == "Bull" else -1
                    reason = "dealer_hedging_pressure_unwind"

        same_contract = signal_price.get("contract") == execution.get("contract")
        gap_days = (_day(execution["date"]) - _day(signal_price["date"])).days
        expiry_safe = all(
            row.get("verified_last_trading_day") is not None
            and row.get("trading_days_to_last_trading_day") is not None
            and int(row["trading_days_to_last_trading_day"])
            > parameters["minimum_trading_days_to_expiry"]
            for row in (signal_price, execution)
        )
        if position and not same_contract:
            position = 0
            contract_cash += 1
            reason = "contract_change_cash"
        if position and gap_days > parameters["maximum_calendar_gap_days"]:
            position = 0
            gap_cash += 1
            reason = "calendar_gap_cash"
        if position and not expiry_safe:
            position = 0
            expiry_cash += 1
            reason = "expiry_unsafe_cash"

        gross = position * (float(execution["close"]) - float(execution["open"]))
        net = gross - (2 * parameters["cost_points_per_side"] if position else 0.0)
        returns.append(net / float(execution["open"]))
        gross_values.append(gross)
        net_values.append(net)
        event = {
            "signal_date": signal_date,
            "execution_date": str(execution["date"]),
            "position": position,
            "end_of_day_position": 0,
            "round_trips": int(position != 0),
            "regime_direction": tag.get("direction"),
            "regime_volatility": tag.get("volatility"),
            "futures_net_flow": signal.get("futures_net_flow") if signal else None,
            "options_directional_flow": signal.get("options_directional_flow")
            if signal
            else None,
            "absolute_futures_flow_threshold": threshold,
            "gross_pnl_points": gross,
            "net_pnl_points": net,
            "event": reason,
        }
        period_log.append(event)
        if position:
            trade_log.append(
                {
                    **event,
                    "contract": str(execution["contract"]),
                    "direction": "long" if position > 0 else "short",
                    "entry_price": float(execution["open"]),
                    "exit_price": float(execution["close"]),
                    "exit_reason": "day_session_close",
                    "winning": net > 0,
                }
            )

    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0.0
    total_return = math.prod(1 + value for value in returns) - 1
    pnls = [float(item["net_pnl_points"]) for item in trade_log]
    mean_pnl = statistics.mean(pnls) if pnls else None
    pnl_deviation = statistics.stdev(pnls) if len(pnls) > 1 else None
    t_stat = (
        mean_pnl / (pnl_deviation / math.sqrt(len(pnls)))
        if mean_pnl is not None and pnl_deviation not in (None, 0)
        else None
    )
    wins = sum(max(value, 0.0) for value in pnls)
    losses = -sum(min(value, 0.0) for value in pnls)
    return {
        "sample": {
            "start": period_log[0]["execution_date"],
            "end": period_log[-1]["execution_date"],
            "observations": len(period_log),
        },
        "frozen_hypothesis_id": HYPOTHESIS_ID,
        "qualification_eligible": False,
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": (
                (1 + total_return)
                ** (parameters["annualization_periods"] / len(returns))
                - 1
                if total_return > -1
                else None
            ),
            "annualized_volatility": deviation
            * math.sqrt(parameters["annualization_periods"]),
            "sharpe_zero_rate": mean_return
            / deviation
            * math.sqrt(parameters["annualization_periods"])
            if deviation
            else None,
            "max_drawdown": _drawdown(returns),
            "total_gross_pnl_points": sum(gross_values),
            "total_pnl_points": sum(net_values),
            "total_pnl_twd_per_contract": sum(net_values)
            * parameters["point_value_twd"],
            "round_trips": len(trade_log),
            "long_round_trips": sum(item["direction"] == "long" for item in trade_log),
            "short_round_trips": sum(item["direction"] == "short" for item in trade_log),
            "win_rate": sum(item["winning"] for item in trade_log) / len(trade_log)
            if trade_log
            else None,
            "average_net_pnl_points_per_trade": mean_pnl,
            "profit_factor": wins / losses if losses else None,
            "trade_pnl_t_statistic": t_stat,
            "trade_pnl_two_sided_normal_p_value": math.erfc(
                abs(t_stat) / math.sqrt(2)
            )
            if t_stat is not None
            else None,
            "turnover_sides": len(trade_log) * 2,
            "market_exposure_ratio": len(trade_log) / len(period_log),
            "cash_ratio": 1 - len(trade_log) / len(period_log),
            "reference_warmup_cash_observations": warmup_cash,
            "missing_context_cash_observations": missing_cash,
            "ineligible_regime_cash_observations": regime_cash,
            "opposite_sign_cash_observations": sign_cash,
            "threshold_cash_observations": threshold_cash,
            "price_confirmation_cash_observations": price_cash,
            "contract_change_cash_observations": contract_cash,
            "calendar_gap_cash_observations": gap_cash,
            "unsafe_expiry_cash_observations": expiry_cash,
            "maximum_daily_round_trips_observed": max(
                item["round_trips"] for item in period_log
            ),
            "round_trip_limit_violations": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
        },
        "period_log": period_log,
        "trade_log": trade_log,
        "round_trip_log": trade_log,
        "warnings": [
            "Research-only exploratory engine; no Signal, Paper, Risk, Broker, Automation, deployment, or Live effect",
            "Only prior complete dealer TX/TXO observations and prior-completed Regime tags are used",
            "Every position is one explicit TX contract from the next complete day-session open to close",
        ],
    }
