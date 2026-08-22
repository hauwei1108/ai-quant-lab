"""Research-only evaluator for the two frozen TWSE stock-breadth hypotheses."""

from __future__ import annotations

import math
import statistics
from datetime import date
from typing import Any


class TwseBreadthIntradayError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _day(value: Any) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise TwseBreadthIntradayError(
            "twse_breadth_date_invalid", "TWSE breadth input contains an invalid date"
        ) from exc


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _max_drawdown(returns: list[float]) -> float:
    equity = peak = 1.0
    drawdown = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1)
    return drawdown


def _regime_evidence(
    period_log: list[dict[str, Any]],
    round_trips: list[dict[str, Any]],
) -> dict[str, Any]:
    buckets: dict[str, dict[str, Any]] = {}
    for period in period_log:
        key = f"{period.get('regime_direction')}|{period.get('regime_volatility')}"
        bucket = buckets.setdefault(
            key,
            {
                "observations": 0,
                "round_trips": 0,
                "long_round_trips": 0,
                "short_round_trips": 0,
                "net_pnl_points": 0.0,
                "win_rate": None,
                "best_trade_pnl_points": None,
                "pnl_without_best_trade_points": None,
            },
        )
        bucket["observations"] += 1
    for trade in round_trips:
        key = f"{trade.get('regime_direction')}|{trade.get('regime_volatility')}"
        bucket = buckets[key]
        bucket["round_trips"] += 1
        bucket[f"{trade['direction']}_round_trips"] += 1
        bucket["net_pnl_points"] += float(trade["net_pnl_points"])
    for key, bucket in buckets.items():
        trade_points = [
            float(trade["net_pnl_points"])
            for trade in round_trips
            if f"{trade.get('regime_direction')}|{trade.get('regime_volatility')}" == key
        ]
        if trade_points:
            best = max(trade_points)
            bucket["win_rate"] = sum(value > 0 for value in trade_points) / len(trade_points)
            bucket["best_trade_pnl_points"] = best
            bucket["pnl_without_best_trade_points"] = bucket["net_pnl_points"] - best
    return {"by_regime": dict(sorted(buckets.items()))}


def _parameters(config: dict[str, Any], hypothesis: dict[str, Any]) -> dict[str, Any]:
    frozen = hypothesis.get("parameters")
    if not isinstance(frozen, dict):
        raise TwseBreadthIntradayError(
            "twse_breadth_parameters_invalid", "TWSE breadth hypothesis has no frozen parameters"
        )
    hypothesis_id = str(hypothesis.get("hypothesis_id", ""))
    total_margin = hypothesis_id.startswith("taiwan-total-margin-countertrend-crowding-")
    down_turnover = hypothesis_id.startswith("taiwan-down-turnover-capitulation-")
    turnover_concentration = hypothesis_id.startswith("taiwan-top10-turnover-concentration-")
    day_trading_breadth = hypothesis_id.startswith("taiwan-day-trading-breadth-overheat-")
    sbl_short_pressure = hypothesis_id.startswith("taiwan-sbl-short-pressure-")
    upper_only = total_margin or down_turnover or turnover_concentration or day_trading_breadth or sbl_short_pressure
    names = (
        (
            "reference_observations",
            "minimum_prior_observations",
            "upper_percentile",
            "minimum_trading_days_to_expiry",
        )
        if upper_only
        else (
            "reference_observations",
            "minimum_prior_observations",
            "lower_percentile",
            "upper_percentile",
            "minimum_trading_days_to_expiry",
        )
    )
    if turnover_concentration:
        names = ("top_security_count", *names)
    if any(config.get(name) != frozen.get(name) for name in names):
        raise TwseBreadthIntradayError(
            "twse_breadth_parameters_changed", "TWSE breadth config changed a frozen parameter"
        )
    values = {name: frozen.get(name) for name in names}
    price_breadth = hypothesis_id.startswith("taiwan-four-digit-breadth-")
    foreign_breadth = hypothesis_id.startswith("taiwan-foreign-buy-breadth-")
    agreement_breadth = hypothesis_id.startswith(
        "taiwan-foreign-trust-agreement-breadth-"
    )
    agreement_close_value = hypothesis_id.startswith(
        "taiwan-foreign-trust-agreement-close-value-"
    )
    mixed_market = price_breadth or foreign_breadth or agreement_breadth or agreement_close_value or total_margin or down_turnover or turnover_concentration or day_trading_breadth or sbl_short_pressure
    expected_scope = (
        "numeric_four_digit_sbl_short_pressure"
        if sbl_short_pressure
        else "numeric_four_digit_day_trading_participation_breadth"
        if day_trading_breadth
        else "numeric_four_digit_turnover_concentration"
        if turnover_concentration
        else "numeric_four_digit_directional_turnover"
        if down_turnover
        else "total_margin_purchase_money"
        if total_margin
        else "taiwan_numeric_four_digit_foreign_trust_agreement_close_value"
        if agreement_close_value
        else "taiwan_numeric_four_digit_foreign_trust_agreement_flow"
        if agreement_breadth
        else "taiwan_numeric_four_digit_foreign_investor_flow"
        if foreign_breadth
        else "taiwan_numeric_four_digit_equity_like"
        if price_breadth
        else "stocks"
    )
    if (
        frozen.get("signal_field" if upper_only else "signal_scope" if agreement_close_value else "breadth_scope")
        != (
            "sbl_short_pressure_ratio"
            if sbl_short_pressure
            else "day_trading_participation_breadth"
            if day_trading_breadth
            else "top_10_turnover_share"
            if turnover_concentration
            else "down_turnover_share"
            if down_turnover
            else "daily_margin_growth"
            if total_margin
            else expected_scope
        )
        or frozen.get("maximum_round_trips_per_day") != 1
        or frozen.get("end_of_day_flat") is not True
        or (
            not 0 < float(values["upper_percentile"]) < 1
            if upper_only
            else not 0 < float(values["lower_percentile"]) < float(values["upper_percentile"]) < 1
        )
        or int(values["minimum_prior_observations"]) < 1
        or int(values["reference_observations"]) < int(values["minimum_prior_observations"])
        or int(values["minimum_trading_days_to_expiry"]) < 1
        or (turnover_concentration and int(values["top_security_count"]) != 10)
    ):
        raise TwseBreadthIntradayError(
            "twse_breadth_parameters_invalid", "TWSE breadth frozen parameters are invalid"
        )
    if mixed_market and (
        (not total_margin and not day_trading_breadth and frozen.get("stock_id_pattern") != "^[1-9][0-9]{3}$")
        or frozen.get("regime_gate_enabled") is not True
        or frozen.get("regime_attribution_lag") != "prior_completed_day"
    ):
        raise TwseBreadthIntradayError(
            "twse_breadth_parameters_invalid",
            "Mixed-market breadth frozen universe or Regime gate is invalid",
        )
    if foreign_breadth and frozen.get("investor_name") != "Foreign_Investor":
        raise TwseBreadthIntradayError(
            "twse_breadth_parameters_invalid",
            "Foreign breadth investor identity is invalid",
        )
    if (agreement_breadth or agreement_close_value) and frozen.get("investor_names") != [
        "Foreign_Investor",
        "Investment_Trust",
    ]:
        raise TwseBreadthIntradayError(
            "twse_breadth_parameters_invalid",
            "Agreement breadth investor identities are invalid",
        )
    if agreement_close_value and frozen.get("valuation_price") != "same_day_close":
        raise TwseBreadthIntradayError(
            "twse_breadth_parameters_invalid",
            "Agreement close-value valuation price is invalid",
        )
    if total_margin and (
        frozen.get("source_dataset") != "TaiwanStockTotalMarginPurchaseShortSale"
        or frozen.get("source_name") != "MarginPurchaseMoney"
        or frozen.get("accounting_identity_tolerance_twd") != 2000
        or frozen.get("require_negative_tx_signal_day_return") is not True
    ):
        raise TwseBreadthIntradayError(
            "twse_breadth_parameters_invalid",
            "Total-margin source identity or TX confirmation is invalid",
        )
    if sbl_short_pressure and (
        frozen.get("source_dataset") != "TaiwanDailyShortSaleBalances"
        or frozen.get("minimum_eligible_security_count") != 100
        or frozen.get("margin_short_fields_used") is not False
        or frozen.get("previous_balance_used") is not False
        or frozen.get("require_negative_tx_signal_day_return") is not True
    ):
        raise TwseBreadthIntradayError(
            "twse_breadth_parameters_invalid",
            "SBL source identity, exclusions, or TX confirmation is invalid",
        )
    if down_turnover and (
        frozen.get("source_dataset") != "TaiwanStockPrice"
        or frozen.get("denominator") != "up_turnover_money_twd + down_turnover_money_twd"
        or frozen.get("flat_turnover_treatment") != "excluded"
        or frozen.get("minimum_directional_security_count") != 100
        or frozen.get("require_negative_tx_signal_day_return") is not True
    ):
        raise TwseBreadthIntradayError(
            "twse_breadth_parameters_invalid",
            "Down-turnover source identity, denominator, or TX confirmation is invalid",
        )
    if turnover_concentration and (
        frozen.get("source_dataset") != "TaiwanStockPrice"
        or frozen.get("diagnostic_field") != "turnover_hhi"
        or frozen.get("top_security_count") != 10
        or frozen.get("minimum_positive_turnover_security_count") != 100
        or frozen.get("require_regime_aligned_tx_signal_day_return") is not True
    ):
        raise TwseBreadthIntradayError(
            "twse_breadth_parameters_invalid",
            "Turnover-concentration source identity or Regime alignment is invalid",
        )
    if day_trading_breadth and (
        frozen.get("source_product") != "TAIWAN-DAY-TRADING-BREADTH"
        or frozen.get("numerator") != "positive_day_trading_four_digit_security_count"
        or frozen.get("denominator") != "positive_turnover_four_digit_security_count"
        or frozen.get("require_regime_aligned_tx_signal_day_return") is not True
    ):
        raise TwseBreadthIntradayError(
            "twse_breadth_parameters_invalid",
            "Day-trading breadth source identity or Regime alignment is invalid",
        )
    return values


def evaluate_twse_breadth_intraday(
    series: list[dict[str, Any]],
    breadth_rows: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
    *,
    regime_tags: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Use completed breadth and TX sessions to trade only the next TX day open-to-close."""

    hypothesis_id = hypothesis.get("hypothesis_id")
    if hypothesis_id not in {
        "twse-breadth-thrust-continuation",
        "twse-breadth-index-divergence-reversal",
        "taiwan-four-digit-breadth-regime-continuation",
        "taiwan-four-digit-breadth-sideway-divergence-reversal",
        "taiwan-foreign-buy-breadth-regime-continuation",
        "taiwan-foreign-trust-agreement-breadth-regime-continuation",
        "taiwan-foreign-trust-agreement-close-value-regime-continuation",
        "taiwan-total-margin-countertrend-crowding-bear-continuation",
        "taiwan-down-turnover-capitulation-bear-reversal",
        "taiwan-top10-turnover-concentration-regime-continuation",
        "taiwan-day-trading-breadth-overheat-recent-replication",
        "taiwan-sbl-short-pressure-bear-high-continuation",
    }:
        raise TwseBreadthIntradayError(
            "twse_breadth_hypothesis_unsupported", "Only frozen research hypotheses are supported"
        )
    parameters = _parameters(config, hypothesis)
    reference_count = int(parameters["reference_observations"])
    minimum_prior = int(parameters["minimum_prior_observations"])
    lower_fraction = (
        float(parameters["lower_percentile"])
        if parameters.get("lower_percentile") is not None
        else None
    )
    upper_fraction = float(parameters["upper_percentile"])
    minimum_expiry = int(parameters["minimum_trading_days_to_expiry"])
    total_margin_accounting_tolerance = (
        int(hypothesis["parameters"]["accounting_identity_tolerance_twd"])
        if str(hypothesis_id).startswith("taiwan-total-margin-countertrend-crowding-")
        else 0
    )
    cost_per_side = float(config.get("cost_points_per_side", -1))
    annualization = int(config.get("annualization_periods", 0))
    point_value = float(config.get("point_value_twd", 0))
    if cost_per_side < 0 or annualization <= 0 or point_value <= 0:
        raise TwseBreadthIntradayError(
            "twse_breadth_config_invalid", "TWSE breadth reporting or cost config is invalid"
        )

    price_breadth = str(hypothesis_id).startswith("taiwan-four-digit-breadth-")
    foreign_breadth = str(hypothesis_id).startswith("taiwan-foreign-buy-breadth-")
    agreement_breadth = str(hypothesis_id).startswith(
        "taiwan-foreign-trust-agreement-breadth-"
    )
    agreement_close_value = str(hypothesis_id).startswith(
        "taiwan-foreign-trust-agreement-close-value-"
    )
    total_margin = str(hypothesis_id).startswith(
        "taiwan-total-margin-countertrend-crowding-"
    )
    down_turnover = str(hypothesis_id).startswith(
        "taiwan-down-turnover-capitulation-"
    )
    turnover_concentration = str(hypothesis_id).startswith(
        "taiwan-top10-turnover-concentration-"
    )
    day_trading_breadth = str(hypothesis_id).startswith(
        "taiwan-day-trading-breadth-overheat-"
    )
    sbl_short_pressure = str(hypothesis_id).startswith("taiwan-sbl-short-pressure-")
    mixed_market = price_breadth or foreign_breadth or agreement_breadth or agreement_close_value or total_margin or down_turnover or turnover_concentration or day_trading_breadth or sbl_short_pressure
    expected_market = "TAIWAN_TOTAL" if total_margin else "TAIWAN_MIXED" if mixed_market else "TWSE"
    expected_scope = (
        "numeric_four_digit_sbl_short_pressure"
        if sbl_short_pressure
        else "numeric_four_digit_day_trading_participation_breadth"
        if day_trading_breadth
        else "numeric_four_digit_turnover_concentration"
        if turnover_concentration
        else "numeric_four_digit_directional_turnover"
        if down_turnover
        else "total_margin_purchase_money"
        if total_margin
        else "numeric_four_digit_foreign_trust_agreement_close_value"
        if agreement_close_value
        else "numeric_four_digit_foreign_trust_agreement_flow"
        if agreement_breadth
        else "numeric_four_digit_foreign_investor_flow"
        if foreign_breadth
        else "numeric_four_digit_equity_like"
        if price_breadth
        else "stocks"
    )
    breadth_by_date: dict[str, float] = {}
    for row in breadth_rows:
        day_text = str(row.get("date"))
        if (
            row.get("market") != expected_market
            or row.get("scope") != expected_scope
            or (foreign_breadth and row.get("investor_name") != "Foreign_Investor")
            or (
                (agreement_breadth or agreement_close_value)
                and row.get("investor_names")
                != ["Foreign_Investor", "Investment_Trust"]
            )
            or (total_margin and row.get("name") != "MarginPurchaseMoney")
            or row.get("observation_status") != "complete"
            or row.get("decision_usable_from") != "next_trading_day_only"
        ):
            raise TwseBreadthIntradayError(
                "twse_breadth_scope_invalid", "TWSE breadth row violates the stock-only contract"
            )
        if day_text in breadth_by_date:
            raise TwseBreadthIntradayError(
                "twse_breadth_duplicate", "TWSE breadth contains a duplicate date"
            )
        try:
            if sbl_short_pressure:
                eligible_count = int(row["eligible_security_count"])
                sales = int(row["sbl_short_sales_shares"])
                returns = int(row["sbl_returns_shares"])
                adjustments = int(row["sbl_adjustments_shares"])
                inventory_change = int(row["sbl_inventory_change_shares"])
                current_balance = int(row["sbl_current_balance_shares"])
                net_flow = int(row["net_sbl_flow_shares"])
                pressure = float(row["sbl_short_pressure_ratio"])
                expected_net_flow = sales - returns + adjustments + inventory_change
                if (
                    eligible_count < 100
                    or min(sales, returns, current_balance) < 0
                    or current_balance <= 0
                    or net_flow != expected_net_flow
                    or not math.isfinite(pressure)
                    or not math.isclose(
                        pressure,
                        net_flow / current_balance,
                        rel_tol=1e-12,
                        abs_tol=1e-15,
                    )
                ):
                    raise ValueError("invalid SBL short pressure")
                observation_value = pressure
            elif day_trading_breadth:
                day_trading_count = int(row["day_trading_security_count"])
                positive_turnover_count = int(row["positive_turnover_security_count"])
                participation = float(row["day_trading_participation_breadth"])
                if (
                    day_trading_count < 100
                    or positive_turnover_count < 500
                    or day_trading_count > positive_turnover_count
                    or not math.isfinite(participation)
                    or not math.isclose(
                        participation,
                        day_trading_count / positive_turnover_count,
                        rel_tol=1e-12,
                        abs_tol=1e-15,
                    )
                ):
                    raise ValueError("invalid day-trading breadth")
                observation_value = participation
            elif turnover_concentration:
                total_money = int(row["total_turnover_money_twd"])
                top_money = int(row["top_10_turnover_money_twd"])
                top_count = int(row["top_security_count"])
                positive_count = int(row["positive_turnover_security_count"])
                valid_count = int(row["valid_four_digit_security_count"])
                top_share = float(row["top_10_turnover_share"])
                hhi = float(row["turnover_hhi"])
                if (
                    total_money <= 0
                    or top_money <= 0
                    or top_money > total_money
                    or top_count != 10
                    or positive_count < 100
                    or valid_count < positive_count
                    or not math.isfinite(top_share)
                    or not math.isclose(top_share, top_money / total_money, rel_tol=1e-12, abs_tol=1e-15)
                    or not math.isfinite(hhi)
                    or not (1 / positive_count <= hhi <= 1)
                    or hhi + 1e-15 < (top_share * top_share / top_count)
                ):
                    raise ValueError("invalid turnover concentration")
                observation_value = top_share
            elif down_turnover:
                up_money = int(row["up_turnover_money_twd"])
                down_money = int(row["down_turnover_money_twd"])
                flat_money = int(row["flat_turnover_money_twd"])
                up_count = int(row["up_security_count"])
                down_count = int(row["down_security_count"])
                flat_count = int(row["flat_security_count"])
                directional_count = int(row["directional_security_count"])
                down_share = float(row["down_turnover_share"])
                directional_money = up_money + down_money
                if (
                    min(up_money, down_money, flat_money, up_count, down_count, flat_count) < 0
                    or directional_count != up_count + down_count
                    or directional_count < 100
                    or directional_money <= 0
                    or not math.isfinite(down_share)
                    or not math.isclose(
                        down_share,
                        down_money / directional_money,
                        rel_tol=1e-12,
                        abs_tol=1e-15,
                    )
                ):
                    raise ValueError("invalid down turnover")
                observation_value = down_share
            elif total_margin:
                today = int(row["today_balance_twd"])
                yesterday = int(row["yesterday_balance_twd"])
                buy = int(row["buy_twd"])
                sell = int(row["sell_twd"])
                cash_repayment = int(row["cash_repayment_twd"])
                accounting_difference = int(row["accounting_difference_twd"])
                growth = float(row["daily_margin_growth"])
                expected_growth = (today - yesterday) / yesterday if yesterday > 0 else math.nan
                expected_today = yesterday + buy - sell - cash_repayment
                if (
                    min(today, yesterday, buy, sell, cash_repayment) < 0
                    or yesterday <= 0
                    or accounting_difference != today - expected_today
                    or abs(accounting_difference) > total_margin_accounting_tolerance
                    or not math.isfinite(growth)
                    or not math.isclose(growth, expected_growth, rel_tol=1e-12, abs_tol=1e-15)
                ):
                    raise ValueError("invalid total margin")
                observation_value = growth
            elif agreement_close_value:
                joint_buy_value = float(row["joint_buy_close_value_twd"])
                joint_sell_value = float(row["joint_sell_close_value_twd"])
                signed_value = float(row["signed_close_value_twd"])
                agreed_stock_count = int(row["agreed_stock_count"])
                if (
                    not all(math.isfinite(value) for value in (joint_buy_value, joint_sell_value, signed_value))
                    or joint_buy_value < 0
                    or joint_sell_value < 0
                    or agreed_stock_count <= 0
                    or not math.isclose(signed_value, joint_buy_value - joint_sell_value, rel_tol=1e-12, abs_tol=0.01)
                    or row.get("valuation_price") != "same_day_close"
                    or row.get("interpretation") != "closing_price_equivalent_not_execution_money"
                ):
                    raise ValueError("invalid agreement close value")
                observation_value = signed_value
            else:
                advances = int(row["advances"])
                declines = int(row["declines"])
                if advances < 0 or declines < 0 or advances + declines <= 0:
                    raise ValueError("invalid breadth denominator")
                observation_value = advances / (advances + declines)
        except (KeyError, TypeError, ValueError) as exc:
            raise TwseBreadthIntradayError(
                "twse_breadth_row_invalid", "TWSE breadth row is invalid"
            ) from exc
        _day(day_text)
        breadth_by_date[day_text] = observation_value

    regime_by_date: dict[str, tuple[str, str, str | None]] = {}
    if mixed_market:
        if not isinstance(regime_tags, list):
            raise TwseBreadthIntradayError(
                "twse_breadth_regime_missing",
                "Mixed-market breadth requires prior-complete Regime tags",
            )
        raw_regime_by_date: dict[str, dict[str, Any]] = {}
        for tag in regime_tags:
            day_text = str(tag.get("date"))
            if day_text in raw_regime_by_date:
                raise TwseBreadthIntradayError(
                    "twse_breadth_regime_duplicate",
                    "Mixed-market breadth contains duplicate Regime dates",
                )
            raw_regime_by_date[day_text] = tag
        for index, observation in enumerate(series):
            signal_date = str(observation.get("date"))
            if day_trading_breadth:
                if index == 0:
                    regime_by_date[signal_date] = ("uncertain", "uncertain", None)
                    continue
                information_date = str(series[index - 1].get("date"))
            else:
                information_date = signal_date
            tag = raw_regime_by_date.get(information_date, {})
            regime_by_date[signal_date] = (
                str(tag.get("direction", "uncertain")),
                str(tag.get("volatility", "uncertain")),
                information_date,
            )

    evaluation_start = _day(config.get("evaluation_start_date", config.get("start_date")))
    evaluation_end = _day(config.get("evaluation_end_date", config.get("end_date")))
    if evaluation_end < evaluation_start:
        raise TwseBreadthIntradayError(
            "twse_breadth_evaluation_invalid", "TWSE breadth evaluation range is invalid"
        )

    history: list[float] = []
    round_trips: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    daily_returns: list[float] = []
    reference_ready = 0
    missing_breadth = 0
    contract_change_cash = 0
    calendar_gap_cash = 0
    expiry_cash = 0
    regime_gate_cash = 0
    for index, signal in enumerate(series[:-1]):
        signal_date = str(signal.get("date"))
        ratio = breadth_by_date.get(signal_date)
        if ratio is None:
            missing_breadth += 1
            continue
        prior = history[-reference_count:]
        history.append(ratio)
        execution = series[index + 1]
        execution_date = str(execution.get("date"))
        if not (evaluation_start <= _day(signal_date) and _day(execution_date) <= evaluation_end):
            continue
        position = 0
        reason = "reference_not_ready"
        lower = upper = None
        if len(prior) >= minimum_prior:
            reference_ready += 1
            lower = _percentile(prior, lower_fraction) if lower_fraction is not None else None
            upper = _percentile(prior, upper_fraction)
            signal_return = float(signal["close"]) - float(signal["open"])
            if sbl_short_pressure:
                if ratio >= upper and signal_return < 0:
                    position, reason = -1, "upper_sbl_short_pressure_confirmed_by_negative_tx"
                else:
                    reason = "no_bear_high_sbl_short_pressure"
            elif day_trading_breadth:
                if ratio >= upper and signal_return > 0:
                    position, reason = -1, "upper_day_trading_breadth_positive_tx_reversal"
                elif ratio >= upper and signal_return < 0:
                    position, reason = 1, "upper_day_trading_breadth_negative_tx_reversal"
                else:
                    reason = "no_regime_aligned_day_trading_breadth_overheat"
            elif turnover_concentration:
                if ratio >= upper and signal_return > 0:
                    position, reason = 1, "upper_turnover_concentration_positive_tx"
                elif ratio >= upper and signal_return < 0:
                    position, reason = -1, "upper_turnover_concentration_negative_tx"
                else:
                    reason = "no_regime_aligned_turnover_concentration"
            elif down_turnover:
                if ratio >= upper and signal_return < 0:
                    position, reason = 1, "upper_down_turnover_capitulation_negative_tx"
                else:
                    reason = "no_bear_capitulation_reversal"
            elif total_margin:
                if ratio >= upper and signal_return < 0:
                    position, reason = -1, "upper_margin_growth_confirmed_by_negative_tx"
                else:
                    reason = "no_countertrend_margin_crowding"
            elif hypothesis_id in {
                "twse-breadth-thrust-continuation",
                "taiwan-four-digit-breadth-regime-continuation",
                "taiwan-foreign-buy-breadth-regime-continuation",
                "taiwan-foreign-trust-agreement-breadth-regime-continuation",
                "taiwan-foreign-trust-agreement-close-value-regime-continuation",
            }:
                if ratio >= upper and signal_return > 0:
                    position, reason = 1, "upper_breadth_confirmed_by_positive_tx"
                elif ratio <= lower and signal_return < 0:
                    position, reason = -1, "lower_breadth_confirmed_by_negative_tx"
                else:
                    reason = "no_confirmed_breadth_thrust"
            else:
                if ratio <= lower and signal_return > 0:
                    position, reason = -1, "weak_breadth_positive_tx_divergence"
                elif ratio >= upper and signal_return < 0:
                    position, reason = 1, "strong_breadth_negative_tx_divergence"
                else:
                    reason = "no_breadth_tx_divergence"

        regime_direction = regime_volatility = regime_information_date = None
        if mixed_market:
            regime_direction, regime_volatility, regime_information_date = regime_by_date.get(
                signal_date,
                ("uncertain", "uncertain", None),
            )
            allowed = False
            if sbl_short_pressure:
                allowed = (
                    position == -1
                    and regime_direction == "Bear"
                    and regime_volatility == "High"
                )
            elif day_trading_breadth:
                allowed = (
                    (
                        position == -1
                        and regime_direction == "Bull"
                    )
                    or (
                        position == 1
                        and regime_direction == "Bear"
                    )
                ) and regime_volatility in {"Low", "Normal", "High"}
            elif turnover_concentration:
                allowed = (
                    (
                        position == 1
                        and regime_direction == "Bull"
                    )
                    or (
                        position == -1
                        and regime_direction == "Bear"
                    )
                ) and regime_volatility in {"Low", "Normal", "High"}
            elif down_turnover:
                allowed = (
                    position == 1
                    and regime_direction == "Bear"
                    and regime_volatility in {"Low", "Normal", "High"}
                )
            elif total_margin:
                allowed = (
                    position == -1
                    and regime_direction == "Bear"
                    and regime_volatility in {"Low", "Normal", "High"}
                )
            elif hypothesis_id in {
                "taiwan-four-digit-breadth-regime-continuation",
                "taiwan-foreign-buy-breadth-regime-continuation",
                "taiwan-foreign-trust-agreement-breadth-regime-continuation",
                "taiwan-foreign-trust-agreement-close-value-regime-continuation",
            }:
                allowed = (
                    (position == 1 and regime_direction == "Bull")
                    or (position == -1 and regime_direction == "Bear")
                ) and regime_volatility in {"Low", "Normal", "High"}
            else:
                allowed = (
                    position != 0
                    and regime_direction == "Sideway"
                    and regime_volatility in {"Low", "Normal"}
                )
            if position and not allowed:
                position, reason = 0, "regime_gate_cash"
                regime_gate_cash += 1

        signal_contract = str(signal.get("contract"))
        if (
            position
            and day_trading_breadth
            and (_day(execution_date) - _day(signal_date)).days > 4
        ):
            position, reason = 0, "calendar_gap_before_execution"
            calendar_gap_cash += 1
        if position and signal_contract != str(execution.get("contract")):
            position, reason = 0, "contract_changed_before_execution"
            contract_change_cash += 1
        expiry_distance = signal.get("trading_days_to_last_trading_day")
        execution_expiry_distance = execution.get("trading_days_to_last_trading_day")
        if position and (
            signal.get("verified_last_trading_day") is None
            or expiry_distance is None
            or int(expiry_distance) <= minimum_expiry
            or (
                day_trading_breadth
                and (
                    execution.get("verified_last_trading_day") is None
                    or execution_expiry_distance is None
                    or int(execution_expiry_distance) <= minimum_expiry
                )
            )
        ):
            position, reason = 0, "expiry_not_safe"
            expiry_cash += 1

        gross = net = normalized_return = 0.0
        if position:
            if execution.get("open") is None or execution.get("close") is None:
                raise TwseBreadthIntradayError(
                    "intraday_contract_price_missing", "Execution-day open or close is missing"
                )
            gross = position * (float(execution["close"]) - float(execution["open"]))
            net = gross - 2 * cost_per_side
            normalized_return = net / float(execution["open"])
            round_trips.append(
                {
                    "signal_date": signal_date,
                    "entry_date": execution_date,
                    "exit_date": execution_date,
                    "contract": signal_contract,
                    "direction": "long" if position > 0 else "short",
                    "entry_price": float(execution["open"]),
                    "exit_price": float(execution["close"]),
                    "gross_pnl_points": gross,
                    "total_cost_points": 2 * cost_per_side,
                    "net_pnl_points": net,
                    "entry_reason": reason,
                    "exit_reason": "end_of_day_flat",
                    "regime_direction": regime_direction,
                    "regime_volatility": regime_volatility,
                    "regime_information_date": regime_information_date,
                }
            )
        daily_returns.append(normalized_return)
        period_log.append(
            {
                "signal_date": signal_date,
                "execution_date": execution_date,
                "breadth_ratio": None if agreement_close_value or total_margin or down_turnover or turnover_concentration or sbl_short_pressure else ratio,
                "signal_value": ratio,
                "lower_threshold": lower,
                "upper_threshold": upper,
                "position": position,
                "reason": reason,
                "regime_direction": regime_direction,
                "regime_volatility": regime_volatility,
                "regime_information_date": regime_information_date,
                "gross_pnl_points": gross,
                "net_pnl_points": net,
                "end_of_day_position": 0,
            }
        )

    net_values = [float(item["net_pnl_points"]) for item in round_trips]
    gross_values = [float(item["gross_pnl_points"]) for item in round_trips]
    mean_return = statistics.mean(daily_returns) if daily_returns else 0.0
    stdev = statistics.stdev(daily_returns) if len(daily_returns) > 1 else 0.0
    return {
        "metrics": {
            "round_trips": len(round_trips),
            "long_round_trips": sum(item["direction"] == "long" for item in round_trips),
            "short_round_trips": sum(item["direction"] == "short" for item in round_trips),
            "gross_pnl_points": sum(gross_values),
            "net_pnl_points": sum(net_values),
            "total_cost_points": len(round_trips) * 2 * cost_per_side,
            "win_rate": (sum(value > 0 for value in net_values) / len(net_values)) if net_values else None,
            "total_return_price_normalized": sum(daily_returns),
            "sharpe_zero_rate": (mean_return / stdev * math.sqrt(annualization)) if stdev > 0 else None,
            "max_drawdown": _max_drawdown(daily_returns),
            "reference_ready_observations": reference_ready,
            "contract_change_cash_observations": contract_change_cash,
            "calendar_gap_cash_observations": calendar_gap_cash,
            "expiry_cash_observations": expiry_cash,
            "regime_gate_cash_observations": regime_gate_cash,
            "missing_breadth_observations": missing_breadth,
            "end_of_day_open_positions": 0,
        },
        "round_trip_log": round_trips,
        "period_log": period_log,
        "regime_evidence": _regime_evidence(period_log, round_trips),
        "integrity": {
            "future_breadth_observations_used": 0,
            "non_stock_breadth_observations_used": 0,
            "duplicate_breadth_dates": 0,
            "held_contract_substitutions": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_positions": 0,
            "forbidden_regime_exposures": 0,
        },
        "warnings": [
            (
                "Research-only SBL short-pressure result; it cannot authorize Signal, Paper, Risk, Broker, or Live"
                if sbl_short_pressure
                else "Research-only day-trading breadth result; it cannot authorize Signal, Paper, Risk, Broker, or Live"
                if day_trading_breadth
                else "Research-only institutional agreement close-value result; it cannot authorize Signal, Paper, Risk, Broker, or Live"
                if agreement_close_value
                else "Research-only top-ten turnover-concentration result; it cannot authorize Signal, Paper, Risk, Broker, or Live"
                if turnover_concentration
                else "Research-only cash-equity down-turnover result; it cannot authorize Signal, Paper, Risk, Broker, or Live"
                if down_turnover
                else "Research-only total-margin crowding result; it cannot authorize Signal, Paper, Risk, Broker, or Live"
                if total_margin
                else
                "Research-only mixed-market breadth result; it cannot authorize Signal, Paper, Risk, Broker, or Live"
                if mixed_market
                else "Research-only TWSE breadth result; it cannot authorize Signal, Paper, Risk, Broker, or Live"
            ),
            (
                "FinMind SBL short pressure uses only SBL-prefixed fields from the completed day; margin-short and previous-balance fields are excluded"
                if sbl_short_pressure
                else "FinMind day-trading participation breadth is used only from the next trading day and has unknown exact daily finalization time"
                if day_trading_breadth
                else "Institutional net shares are valued at the same-day close and used only from the next trading day; this is not execution money"
                if agreement_close_value
                else "Top-ten cash-equity turnover concentration is used only from the next trading day and has unknown exact daily finalization time"
                if turnover_concentration
                else "Cash-equity directional turnover is used only from the next trading day and has unknown exact daily finalization time"
                if down_turnover
                else "Total-market margin money is used only from the next trading day and has unknown exact daily finalization time"
                if total_margin
                else
                "FinMind mixed-market breadth is used only from the next trading day and is not TWSE stock-only breadth"
                if mixed_market
                else "Official breadth is used only from the next trading day"
            ),
        ],
    }
