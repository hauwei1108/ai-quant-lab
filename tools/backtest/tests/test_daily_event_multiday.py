from __future__ import annotations

from datetime import date, timedelta
import unittest

from tools.backtest.lib import daily_event_multiday as engine


def turn_of_month_parameters(**overrides):
    parameters = {
        "event_family": "turn_of_month",
        "direction": "long",
        "entry_day": "last_trading_day_of_month",
        "exit_trading_day_of_next_month": 3,
        "protective_stop_points": 380,
        "minimum_trading_days_to_expiry": 3,
    }
    parameters.update(overrides)
    return parameters


def put_call_parameters(**overrides):
    parameters = {
        "event_family": "put_call_oi_ratio_extreme",
        "direction": "contrarian",
        "ratio_field": "put_call_open_interest_ratio",
        "lookback_observations": 4,
        "upper_percentile": 0.8,
        "lower_percentile": 0.2,
        "holding_trading_days": 2,
        "protective_stop_points": 380,
        "minimum_trading_days_to_expiry": 3,
    }
    parameters.update(overrides)
    return parameters


def hypothesis(parameters):
    return {"engine_id": engine.ENGINE_ID, "parameters": parameters}


def config(start="2026-01-01", end="2026-12-31", cost=6, point_value=200):
    return {
        "evaluation_start_date": start,
        "evaluation_end_date": end,
        "cost_points_per_side": cost,
        "point_value_twd": point_value,
    }


def weekdays(start: date, count: int, skip: set[date] = frozenset()):
    days = []
    current = start
    while len(days) < count:
        if current.weekday() < 5 and current not in skip:
            days.append(current)
        current += timedelta(days=1)
    return days


def flat_series(days, *, price=20000.0, contract="202603", expiry=20):
    return [
        {
            "date": day.isoformat(),
            "contract": contract,
            "open": price,
            "high": price + 50,
            "low": price - 50,
            "close": price,
            "trading_days_to_last_trading_day": expiry,
        }
        for day in days
    ]


class TurnOfMonthTests(unittest.TestCase):
    def test_trades_from_last_trading_day_open_to_third_trading_day_close(self):
        days = weekdays(date(2026, 1, 19), 30)
        series = flat_series(days)
        last_jan = max(day for day in days if day.month == 1)
        feb = [day for day in days if day.month == 2]
        last_index = days.index(last_jan)
        series[last_index]["open"] = 20000.0
        series[last_index + 3]["close"] = 20150.0
        series[last_index + 3]["high"] = 20200.0
        result = engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(turn_of_month_parameters()))
        self.assertEqual(result["metrics"]["round_trips"], 1)
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["entry_date"], last_jan.isoformat())
        self.assertEqual(trade["exit_date"], feb[2].isoformat())
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["exit_reason"], "fixed_window_close")
        self.assertEqual(trade["gross_pnl_points"], 150.0)
        self.assertEqual(trade["net_pnl_points"], 138.0)
        self.assertEqual(trade["holding_sessions"], 4)
        cash_days = [period["date"] for period in result["period_log"] if period["position"] == "cash"]
        self.assertNotIn(last_jan.isoformat(), cash_days)
        self.assertNotIn(feb[0].isoformat(), cash_days)
        self.assertIn(feb[3].isoformat(), cash_days)
        self.assertEqual(result["metrics"]["events_detected"], 1)
        self.assertEqual(result["integrity"]["regime_gate_configured"], False)

    def test_stop_exits_at_stop_price_or_at_a_gapped_open(self):
        days = weekdays(date(2026, 1, 19), 30)
        last_jan = max(day for day in days if day.month == 1)
        last_index = days.index(last_jan)
        series = flat_series(days)
        series[last_index + 1]["low"] = 19600.0
        result = engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(turn_of_month_parameters()))
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["exit_reason"], "stop_loss")
        self.assertEqual(trade["exit_price"], 19620.0)
        self.assertEqual(trade["exit_date"], days[last_index + 1].isoformat())
        gapped = flat_series(days)
        gapped[last_index + 2]["open"] = 19500.0
        gapped[last_index + 2]["high"] = 19550.0
        gapped[last_index + 2]["low"] = 19400.0
        gapped[last_index + 2]["close"] = 19500.0
        result = engine.evaluate(day_series=gapped, config=config(), hypothesis=hypothesis(turn_of_month_parameters()))
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["exit_reason"], "stop_loss")
        self.assertEqual(trade["exit_price"], 19500.0)
        self.assertEqual(trade["gross_pnl_points"], -500.0)

    def test_uses_the_last_present_trading_day_when_month_end_is_closed(self):
        skip = {date(2026, 1, 29), date(2026, 1, 30)}
        days = weekdays(date(2026, 1, 19), 30, skip)
        series = flat_series(days)
        result = engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(turn_of_month_parameters()))
        self.assertEqual(result["round_trip_log"][0]["entry_date"], "2026-01-28")

    def test_skips_events_too_close_to_expiry_or_crossing_a_contract_roll(self):
        days = weekdays(date(2026, 1, 19), 30)
        last_jan = max(day for day in days if day.month == 1)
        last_index = days.index(last_jan)
        series = flat_series(days, expiry=5)
        result = engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(turn_of_month_parameters()))
        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["events_skipped"], {"expiry_too_close": 1})
        rolled = flat_series(days)
        rolled[last_index + 2]["contract"] = "202604"
        result = engine.evaluate(day_series=rolled, config=config(), hypothesis=hypothesis(turn_of_month_parameters()))
        self.assertEqual(result["metrics"]["events_skipped"], {"contract_roll_inside_window": 1})

    def test_window_beyond_evaluation_end_is_entered_held_and_excluded_from_metrics(self):
        days = weekdays(date(2026, 1, 19), 30)
        series = flat_series(days)
        last_jan = max(day for day in days if day.month == 1)
        result = engine.evaluate(day_series=series, config=config(end="2026-02-02"), hypothesis=hypothesis(turn_of_month_parameters()))
        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["truncated_round_trips"], 1)
        self.assertEqual(result["metrics"]["events_skipped"], {})
        self.assertEqual(result["metrics"]["end_of_window_open_positions"], 0)
        truncated = result["truncated_round_trip_log"][0]
        self.assertEqual(truncated["exit_reason"], "evaluation_window_truncated")
        self.assertEqual(truncated["exit_date"], "2026-02-02")
        self.assertIsNone(truncated["planned_exit_date"])
        self.assertTrue(truncated["truncated_at_evaluation_end"])
        positions = {period["date"]: period for period in result["period_log"]}
        self.assertEqual(positions[last_jan.isoformat()]["position"], "long")
        self.assertTrue(positions[last_jan.isoformat()]["truncated_at_evaluation_end"])
        self.assertEqual(positions["2026-02-02"]["position"], "long")
        self.assertEqual(result["round_trip_log"], [])

    def test_truncation_keeps_the_full_window_metrics_unchanged(self):
        days = weekdays(date(2026, 1, 19), 30)
        series = flat_series(days)
        full = engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(turn_of_month_parameters()))
        cut = engine.evaluate(day_series=series[: days.index(max(day for day in days if day.month == 1)) + 1], config=config(), hypothesis=hypothesis(turn_of_month_parameters()))
        self.assertEqual(full["metrics"]["round_trips"], 1)
        self.assertEqual(full["metrics"]["truncated_round_trips"], 0)
        last_row = cut["period_log"][-1]
        self.assertEqual(last_row["reason"], "calendar_end_unknown")
        self.assertTrue(last_row["undecidable_at_data_end"])
        self.assertNotIn("undecidable_at_data_end", full["period_log"][0])
        self.assertEqual(cut["metrics"]["round_trips"], 0)


class PutCallExtremeTests(unittest.TestCase):
    def ratio_rows(self, days, ratios):
        return [
            {"date": day.isoformat(), "put_call_open_interest_ratio": ratio}
            for day, ratio in zip(days, ratios)
        ]

    def test_top_decile_ratio_goes_long_next_open_and_exits_after_the_holding_sessions(self):
        days = weekdays(date(2026, 3, 2), 10)
        series = flat_series(days, contract="202604")
        ratios = [1.0, 1.1, 1.2, 1.3, 1.9, 1.5, 1.55, 1.6, 1.65, 1.7]
        series[6]["close"] = 20080.0
        series[6]["high"] = 20100.0
        result = engine.evaluate(
            day_series=series,
            config=config(),
            hypothesis=hypothesis(put_call_parameters()),
            put_call_rows=self.ratio_rows(days, ratios),
        )
        self.assertEqual(result["metrics"]["round_trips"], 1)
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["signal_date"], days[4].isoformat())
        self.assertEqual(trade["entry_date"], days[5].isoformat())
        self.assertEqual(trade["exit_date"], days[6].isoformat())
        self.assertEqual(trade["percentile_rank"], 1.0)
        self.assertEqual(trade["gross_pnl_points"], 80.0)

    def test_bottom_decile_goes_short_and_no_re_entry_while_holding(self):
        days = weekdays(date(2026, 3, 2), 10)
        series = flat_series(days, contract="202604")
        ratios = [1.5, 1.4, 1.3, 1.2, 0.5, 0.4, 1.3, 1.3, 1.3, 1.3]
        result = engine.evaluate(
            day_series=series,
            config=config(),
            hypothesis=hypothesis(put_call_parameters()),
            put_call_rows=self.ratio_rows(days, ratios),
        )
        self.assertEqual([trade["direction"] for trade in result["round_trip_log"]], ["short"])
        self.assertEqual(result["round_trip_log"][0]["entry_date"], days[5].isoformat())
        holding = [period for period in result["period_log"] if period["reason"] == "holding"]
        self.assertEqual([period["date"] for period in holding], [days[6].isoformat()])
        self.assertEqual(result["metrics"]["events_detected"], 1)

    def test_middle_ratios_stay_cash_and_short_history_or_missing_reports_are_recorded(self):
        days = weekdays(date(2026, 3, 2), 8)
        series = flat_series(days, contract="202604")
        rows = self.ratio_rows(days, [1.0, 1.1, 1.2, 1.3, 1.15, 1.2, 1.2, 1.0])
        rows = [row for row in rows if row["date"] != days[5].isoformat()]
        result = engine.evaluate(
            day_series=series,
            config=config(),
            hypothesis=hypothesis(put_call_parameters()),
            put_call_rows=rows,
        )
        self.assertEqual(result["metrics"]["round_trips"], 0)
        reasons = {period["date"]: period["reason"] for period in result["period_log"]}
        self.assertEqual(reasons[days[0].isoformat()], "signal_history_missing")
        self.assertEqual(reasons[days[1].isoformat()], "lookback_history_insufficient")
        self.assertEqual(reasons[days[5].isoformat()], "ratio_not_extreme")
        self.assertEqual(reasons[days[6].isoformat()], "report_missing_for_prior_trading_day")
        self.assertEqual(result["metrics"]["events_skipped"]["report_missing_for_prior_trading_day"], 1)

    def test_percentile_uses_only_prior_reports(self):
        self.assertEqual(engine._percentile_rank([1.0, 2.0, 3.0, 4.0], 2.5), 0.5)
        self.assertEqual(engine._percentile_rank([1.0, 2.0, 3.0, 4.0], 0.5), 0.0)

    def test_requires_ratio_rows_and_rejects_regime_or_foreign_parameters(self):
        days = weekdays(date(2026, 3, 2), 6)
        series = flat_series(days)
        with self.assertRaises(engine.DailyEventMultidayError) as caught:
            engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(put_call_parameters()), put_call_rows=[])
        self.assertEqual(caught.exception.code, "daily_event_put_call_missing")
        with self.assertRaises(engine.DailyEventMultidayError) as caught:
            engine.evaluate(day_series=series, config=config(), hypothesis={**hypothesis(turn_of_month_parameters()), "regime_spec": {}})
        self.assertEqual(caught.exception.code, "daily_event_regime_forbidden")
        with self.assertRaises(engine.DailyEventMultidayError) as caught:
            engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(turn_of_month_parameters(extra_knob=1)))
        self.assertEqual(caught.exception.code, "daily_event_parameters_invalid")
        with self.assertRaises(engine.DailyEventMultidayError) as caught:
            engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(put_call_parameters(upper_percentile=0.2)))
        self.assertEqual(caught.exception.code, "daily_event_parameters_invalid")


if __name__ == "__main__":
    unittest.main()
