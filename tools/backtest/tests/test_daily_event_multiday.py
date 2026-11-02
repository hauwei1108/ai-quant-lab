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


def pre_holiday_parameters(**overrides):
    parameters = {
        "event_family": "pre_holiday",
        "direction": "long",
        "entry_day": "last_trading_day_before_weekday_closure",
        "exit_trading_days_after_reopen": 1,
        "protective_stop_points": 380,
        "minimum_trading_days_to_expiry": 3,
    }
    parameters.update(overrides)
    return parameters


def night_burst_parameters(**overrides):
    parameters = {
        "event_family": "night_volume_burst",
        "direction": "short",
        "lookback_sessions": 4,
        "volume_percentile": 0.9,
        "price_filter": "close_below_open",
        "holding_trading_days": 1,
        "protective_stop_points": 380,
        "minimum_trading_days_to_expiry": 3,
    }
    parameters.update(overrides)
    return parameters


def basis_parameters(**overrides):
    parameters = {
        "event_family": "basis_deviation",
        "direction": "long",
        "basis_price_time": "13:30",
        "baseline_sessions": 2,
        "lookback_signals": 4,
        "deviation_percentile": 0.10,
        "holding_trading_days": 3,
        "protective_stop_points": 380,
        "minimum_trading_days_to_expiry": 3,
    }
    parameters.update(overrides)
    return parameters


def iv_parameters(**overrides):
    parameters = {
        "event_family": "option_iv_spread",
        "directions": ["long", "short"],
        "option_contract": "nearest_monthly",
        "minimum_option_calendar_days": 3,
        "maximum_option_calendar_days": 60,
        "moneyness_band": 0.05,
        "minimum_leg_volume": 1,
        "minimum_pairs": 3,
        "risk_free_rate": 0.015,
        "lookback_sessions": 4,
        "z_threshold": 2.0,
        "holding_trading_days": 1,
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


class PreHolidayTests(unittest.TestCase):
    def test_ordinary_weeks_stay_cash_and_weekend_is_not_a_closure(self):
        days = weekdays(date(2026, 3, 2), 15)
        result = engine.evaluate(day_series=flat_series(days), config=config(), hypothesis=hypothesis(pre_holiday_parameters()))
        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["events_detected"], 0)
        self.assertEqual(result["metrics"]["events_skipped"], {})
        self.assertTrue(result["period_log"][-1]["undecidable_at_data_end"])

    def test_enters_before_a_midweek_closure_and_exits_at_the_first_reopen_close(self):
        # 2026-04-01 (Wednesday) is closed: Tuesday open → Thursday close.
        days = weekdays(date(2026, 3, 23), 12, skip={date(2026, 4, 1)})
        series = flat_series(days)
        entry = days.index(date(2026, 3, 31))
        series[entry]["open"] = 20000.0
        series[entry + 1]["close"] = 20120.0
        series[entry + 1]["high"] = 20150.0
        result = engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(pre_holiday_parameters()))
        self.assertEqual(result["metrics"]["round_trips"], 1)
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["entry_date"], "2026-03-31")
        self.assertEqual(trade["exit_date"], "2026-04-02")
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["holding_sessions"], 2)
        self.assertEqual(trade["closure_weekdays"], 1)
        self.assertEqual(trade["reopen_date"], "2026-04-02")
        self.assertEqual(trade["gross_pnl_points"], 120.0)
        self.assertEqual(result["integrity"]["overnight_exposure"], True)

    def test_friday_before_a_closed_monday_and_a_multi_day_closure_count_once(self):
        # Monday 2026-04-06 closed: Friday 04-03 open → Tuesday 04-07 close.
        # Thursday 04-16 and Friday 04-17 both closed: one event on 04-15, exit 04-20.
        skip = {date(2026, 4, 6), date(2026, 4, 16), date(2026, 4, 17)}
        days = weekdays(date(2026, 3, 30), 18, skip=skip)
        result = engine.evaluate(day_series=flat_series(days), config=config(), hypothesis=hypothesis(pre_holiday_parameters()))
        trades = [(trade["entry_date"], trade["exit_date"], trade["closure_weekdays"]) for trade in result["round_trip_log"]]
        self.assertEqual(trades, [("2026-04-03", "2026-04-07", 1), ("2026-04-15", "2026-04-20", 2)])
        self.assertEqual(result["metrics"]["events_detected"], 2)

    def test_stop_exits_at_stop_price_or_at_a_gapped_reopen(self):
        days = weekdays(date(2026, 3, 23), 12, skip={date(2026, 4, 1)})
        entry = days.index(date(2026, 3, 31))
        touched = flat_series(days)
        touched[entry]["low"] = 19600.0
        result = engine.evaluate(day_series=touched, config=config(), hypothesis=hypothesis(pre_holiday_parameters()))
        self.assertEqual(result["round_trip_log"][0]["exit_reason"], "stop_loss")
        self.assertEqual(result["round_trip_log"][0]["exit_price"], 19620.0)
        self.assertEqual(result["round_trip_log"][0]["exit_date"], "2026-03-31")
        gapped = flat_series(days)
        gapped[entry + 1].update({"open": 19500.0, "high": 19550.0, "low": 19400.0, "close": 19500.0})
        result = engine.evaluate(day_series=gapped, config=config(), hypothesis=hypothesis(pre_holiday_parameters()))
        self.assertEqual(result["round_trip_log"][0]["exit_reason"], "stop_loss")
        self.assertEqual(result["round_trip_log"][0]["exit_price"], 19500.0)
        self.assertEqual(result["round_trip_log"][0]["exit_date"], "2026-04-02")

    def test_skips_roll_inside_window_and_expiry_too_close(self):
        days = weekdays(date(2026, 3, 23), 12, skip={date(2026, 4, 1)})
        entry = days.index(date(2026, 3, 31))
        rolled = flat_series(days)
        rolled[entry + 1]["contract"] = "202604"
        result = engine.evaluate(day_series=rolled, config=config(), hypothesis=hypothesis(pre_holiday_parameters()))
        self.assertEqual(result["metrics"]["events_skipped"], {"contract_roll_inside_window": 1})
        result = engine.evaluate(day_series=flat_series(days, expiry=3), config=config(), hypothesis=hypothesis(pre_holiday_parameters()))
        self.assertEqual(result["metrics"]["events_skipped"], {"expiry_too_close": 1})

    def test_rejects_short_direction_or_foreign_keys(self):
        days = weekdays(date(2026, 3, 23), 6)
        for parameters in (pre_holiday_parameters(direction="short"), pre_holiday_parameters(exit_trading_days_after_reopen=0), pre_holiday_parameters(holding_trading_days=1)):
            with self.assertRaises(engine.DailyEventMultidayError) as caught:
                engine.evaluate(day_series=flat_series(days), config=config(), hypothesis=hypothesis(parameters))
            self.assertEqual(caught.exception.code, "daily_event_parameters_invalid")


class NightVolumeBurstTests(unittest.TestCase):
    def nights(self, days, volumes, *, open_price=20000.0, close_price=19900.0, contract="202603"):
        return [
            {"date": day.isoformat(), "contract": contract, "open": open_price, "close": close_price, "volume": volume}
            for day, volume in zip(days, volumes)
        ]

    def test_extreme_volume_night_that_closed_down_shorts_the_next_day_open_to_close(self):
        days = weekdays(date(2026, 3, 2), 8)
        series = flat_series(days)
        series[5]["open"] = 20000.0
        series[5]["close"] = 19880.0
        series[5]["low"] = 19850.0
        nights = self.nights(days, [100, 110, 90, 105, 300, 100, 100, 100])
        result = engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(night_burst_parameters()), night_series=nights)
        self.assertEqual(result["metrics"]["round_trips"], 1)
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["signal_date"], days[4].isoformat())
        self.assertEqual(trade["entry_date"], days[5].isoformat())
        self.assertEqual(trade["exit_date"], days[5].isoformat())
        self.assertEqual(trade["holding_sessions"], 1)
        self.assertEqual(trade["percentile_rank"], 1.0)
        self.assertEqual(trade["gross_pnl_points"], 120.0)
        self.assertEqual(trade["exit_reason"], "fixed_window_close")
        self.assertEqual(result["integrity"]["overnight_exposure"], False)
        self.assertEqual(result["metrics"]["night_sessions_available"], 8)

    def test_volume_below_percentile_or_night_up_close_or_contract_mismatch_stay_cash(self):
        days = weekdays(date(2026, 3, 2), 8)
        series = flat_series(days)
        quiet = self.nights(days, [100, 110, 90, 105, 104, 100, 100, 100])
        result = engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(night_burst_parameters()), night_series=quiet)
        reasons = {period["date"]: period["reason"] for period in result["period_log"]}
        self.assertEqual(reasons[days[5].isoformat()], "volume_not_extreme")
        self.assertEqual(result["metrics"]["events_skipped"], {"lookback_history_insufficient": 4, "signal_history_missing": 1})
        up = self.nights(days, [100, 110, 90, 105, 300, 100, 100, 100], close_price=20050.0)
        result = engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(night_burst_parameters()), night_series=up)
        self.assertEqual({period["date"]: period["reason"] for period in result["period_log"]}[days[5].isoformat()], "night_close_not_below_open")
        self.assertEqual(result["metrics"]["round_trips"], 0)
        rolled = self.nights(days, [100, 110, 90, 105, 300, 100, 100, 100], contract="202604")
        result = engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(night_burst_parameters()), night_series=rolled)
        self.assertEqual(result["metrics"]["events_skipped"]["night_contract_mismatch"], 1)

    def test_percentile_uses_only_the_prior_nights_and_a_missing_night_is_recorded(self):
        days = weekdays(date(2026, 3, 2), 8)
        series = flat_series(days)
        nights = self.nights(days, [100, 110, 90, 105, 300, 100, 100, 100])
        # The signal night equals a prior night's volume → strictly-less share below 0.9.
        tied = self.nights(days, [100, 110, 300, 105, 300, 100, 100, 100])
        result = engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(night_burst_parameters()), night_series=tied)
        self.assertEqual(result["metrics"]["round_trips"], 0)
        missing = [night for night in nights if night["date"] != days[4].isoformat()]
        result = engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(night_burst_parameters()), night_series=missing)
        self.assertEqual({period["date"]: period["reason"] for period in result["period_log"]}[days[5].isoformat()], "night_session_missing")
        self.assertEqual(result["metrics"]["events_skipped"]["night_session_missing"], 1)

    def test_stop_on_the_day_high_and_dropped_incomplete_nights(self):
        days = weekdays(date(2026, 3, 2), 8)
        series = flat_series(days)
        series[5]["high"] = 20400.0
        nights = self.nights(days, [100, 110, 90, 105, 300, 100, 100, 100])
        nights[0]["open"] = None
        result = engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(night_burst_parameters(lookback_sessions=3)), night_series=nights)
        self.assertEqual(result["metrics"]["night_rows_dropped"], 1)
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["exit_reason"], "stop_loss")
        self.assertEqual(trade["exit_price"], 20380.0)
        self.assertEqual(trade["gross_pnl_points"], -380.0)

    def test_requires_night_rows_and_rejects_long_or_foreign_filters(self):
        days = weekdays(date(2026, 3, 2), 6)
        with self.assertRaises(engine.DailyEventMultidayError) as caught:
            engine.evaluate(day_series=flat_series(days), config=config(), hypothesis=hypothesis(night_burst_parameters()), night_series=[])
        self.assertEqual(caught.exception.code, "daily_event_night_missing")
        for parameters in (night_burst_parameters(direction="long"), night_burst_parameters(price_filter="any"), night_burst_parameters(volume_percentile=1.0)):
            with self.assertRaises(engine.DailyEventMultidayError) as caught:
                engine.evaluate(day_series=flat_series(days), config=config(), hypothesis=hypothesis(parameters), night_series=self.nights(days, [1] * 6))
            self.assertEqual(caught.exception.code, "daily_event_parameters_invalid")


BASES = [50.0, 50.0, 52.0, 48.0, 51.0, 49.0, 10.0, 50.0, 50.0, 50.0, 50.0, 50.0]


def basis_inputs(days, bases, *, index=20000.0, contract="202603"):
    return [
        {"date": day.isoformat(), "futures_contract": contract, "futures_price": index + basis, "index_close": index}
        for day, basis in zip(days, bases)
    ]


class BasisDeviationTests(unittest.TestCase):
    def run_basis(self, series, inputs, **overrides):
        return engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis(basis_parameters(**overrides)), basis_inputs=inputs)

    def reasons(self, result):
        return {period["date"]: period["reason"] for period in result["period_log"]}

    def test_lowest_decile_deviation_goes_long_next_open_and_exits_at_the_third_close(self):
        days = weekdays(date(2026, 2, 2), 12)
        series = flat_series(days)
        series[9].update({"close": 20100.0, "high": 20150.0})
        result = self.run_basis(series, basis_inputs(days, BASES))
        self.assertEqual(result["metrics"]["round_trips"], 1)
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["signal_date"], days[6].isoformat())
        self.assertEqual(trade["entry_date"], days[7].isoformat())
        self.assertEqual(trade["exit_date"], days[9].isoformat())
        self.assertEqual(trade["holding_sessions"], 3)
        self.assertEqual(trade["basis_points"], 10.0)
        self.assertEqual(trade["basis_deviation_points"], -40.0)
        self.assertEqual(trade["percentile_rank"], 0.0)
        self.assertEqual(trade["gross_pnl_points"], 100.0)
        self.assertEqual(result["metrics"]["basis_signal_days"], 12)
        self.assertEqual(result["integrity"]["overnight_exposure"], True)

    def test_deviation_outside_the_lowest_decile_stays_cash_and_ties_use_strictly_less(self):
        days = weekdays(date(2026, 2, 2), 12)
        series = flat_series(days)
        quiet = list(BASES)
        quiet[6] = 49.0  # deviation -0.5; one prior deviation (-3) is lower → 0.25
        result = self.run_basis(series, basis_inputs(days, quiet))
        self.assertEqual(self.reasons(result)[days[7].isoformat()], "deviation_not_extreme")
        self.assertEqual(result["metrics"]["round_trips"], 0)
        tied = list(BASES)
        tied[6] = 47.0  # deviation -3 equals the prior minimum → strictly-less share 0
        result = self.run_basis(series, basis_inputs(days, tied))
        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["round_trip_log"][0]["percentile_rank"], 0.0)

    def test_contract_change_inside_the_baseline_or_against_the_execution_contract(self):
        days = weekdays(date(2026, 2, 2), 12)
        inputs = basis_inputs(days, BASES)
        inputs[5]["futures_contract"] = "202604"
        result = self.run_basis(flat_series(days), inputs)
        self.assertEqual(self.reasons(result)[days[7].isoformat()], "basis_contract_mismatch")
        self.assertEqual(result["metrics"]["round_trips"], 0)
        result = self.run_basis(flat_series(days, contract="202604"), basis_inputs(days, BASES))
        self.assertEqual(self.reasons(result)[days[7].isoformat()], "basis_contract_mismatch")
        self.assertEqual(result["metrics"]["round_trips"], 0)

    def test_short_history_and_missing_inputs_are_recorded(self):
        days = weekdays(date(2026, 2, 2), 12)
        series = flat_series(days)
        result = self.run_basis(series, basis_inputs(days, BASES), lookback_signals=5)
        self.assertEqual(self.reasons(result)[days[7].isoformat()], "lookback_history_insufficient")
        missing = basis_inputs(days, BASES)
        missing[6]["index_close"] = None
        result = self.run_basis(series, missing)
        self.assertEqual(self.reasons(result)[days[7].isoformat()], "basis_input_missing")
        baseline_gap = basis_inputs(days, BASES)
        baseline_gap[5]["futures_price"] = None
        result = self.run_basis(series, baseline_gap)
        self.assertEqual(self.reasons(result)[days[7].isoformat()], "basis_input_missing")
        self.assertGreaterEqual(result["metrics"]["events_skipped"]["basis_input_missing"], 2)
        absent = [item for item in basis_inputs(days, BASES) if item["date"] != days[6].isoformat()]
        result = self.run_basis(series, absent)
        self.assertEqual(self.reasons(result)[days[7].isoformat()], "signal_session_missing")

    def test_stop_at_stop_price_or_gapped_open_and_no_re_entry_while_holding(self):
        days = weekdays(date(2026, 2, 2), 12)
        series = flat_series(days)
        series[8]["low"] = 19600.0
        result = self.run_basis(series, basis_inputs(days, BASES))
        trade = result["round_trip_log"][0]
        self.assertEqual((trade["exit_reason"], trade["exit_price"], trade["exit_date"]), ("stop_loss", 19620.0, days[8].isoformat()))
        gapped = flat_series(days)
        gapped[8].update({"open": 19500.0, "low": 19400.0, "close": 19500.0})
        result = self.run_basis(gapped, basis_inputs(days, BASES))
        self.assertEqual(result["round_trip_log"][0]["exit_price"], 19500.0)
        repeated = list(BASES)
        repeated[7] = -100.0  # a second extreme deviation while the first trip is held
        result = self.run_basis(flat_series(days), basis_inputs(days, repeated))
        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["metrics"]["events_detected"], 1)
        self.assertEqual(self.reasons(result)[days[8].isoformat()], "holding")

    def test_roll_inside_the_holding_window_is_not_entered(self):
        days = weekdays(date(2026, 2, 2), 12)
        series = flat_series(days)
        for row in series[9:]:
            row["contract"] = "202604"
        result = self.run_basis(series, basis_inputs(days, BASES))
        self.assertEqual(self.reasons(result)[days[7].isoformat()], "contract_roll_inside_window")
        self.assertEqual(result["metrics"]["round_trips"], 0)

    def test_requires_inputs_and_rejects_short_or_other_price_times(self):
        days = weekdays(date(2026, 2, 2), 6)
        with self.assertRaises(engine.DailyEventMultidayError) as caught:
            self.run_basis(flat_series(days), [])
        self.assertEqual(caught.exception.code, "daily_event_basis_missing")
        for overrides in ({"direction": "short"}, {"basis_price_time": "13:45"}, {"deviation_percentile": 0.0}):
            with self.assertRaises(engine.DailyEventMultidayError) as caught:
                self.run_basis(flat_series(days), basis_inputs(days, BASES), **overrides)
            self.assertEqual(caught.exception.code, "daily_event_parameters_invalid")


SPREADS = [0.001, -0.001, 0.002, -0.002, 0.05, 0.0, 0.0, 0.0]
EXPIRY = date(2026, 3, 18)
STRIKES = (19500.0, 20000.0, 20500.0, 21500.0)


def option_rows(days, spreads, *, forward=20000.0, base_vol=0.2, rate=0.015, contract="202603", volume=10):
    rows = []
    for day, spread in zip(days, spreads):
        years = (EXPIRY - day).days / 365.0
        for strike in STRIKES:
            for side, vol in (("call", base_vol + spread), ("put", base_vol)):
                price = engine.black76_price(forward=forward, strike=strike, years=years, rate=rate, volatility=vol, call_put=side)
                rows.append({"date": day.isoformat(), "contract_date": contract, "expiry_date": EXPIRY.isoformat(), "strike_price": strike, "call_put": side, "close": price, "volume": volume})
        rows.append({"date": day.isoformat(), "contract_date": "202602W4", "expiry_date": "2026-02-25", "strike_price": 20000.0, "call_put": "call", "close": 999.0, "volume": 5})
    return rows


def futures_closes(days, *, close=20000.0, contract="202603"):
    return [{"date": day.isoformat(), "contract": contract, "close": close} for day in days]


class OptionIvSpreadTests(unittest.TestCase):
    def run_iv(self, series, options, closes, **overrides):
        return engine.evaluate(
            day_series=series,
            config=config(),
            hypothesis=hypothesis(iv_parameters(**overrides)),
            option_rows=options,
            futures_closes=closes,
        )

    def reasons(self, result):
        return {period["date"]: period["reason"] for period in result["period_log"]}

    def test_black76_inversion_recovers_the_volatility_and_rejects_prices_below_intrinsic(self):
        years = 30 / 365.0
        for strike in (18000.0, 20000.0, 22000.0):
            for side in ("call", "put"):
                price = engine.black76_price(forward=20000.0, strike=strike, years=years, rate=0.015, volatility=0.27, call_put=side)
                solved = engine.black76_implied_volatility(price=price, forward=20000.0, strike=strike, years=years, rate=0.015, call_put=side)
                self.assertAlmostEqual(solved, 0.27, places=5)
        self.assertIsNone(engine.black76_implied_volatility(price=500.0, forward=20000.0, strike=19000.0, years=years, rate=0.015, call_put="call"))
        self.assertIsNone(engine.black76_implied_volatility(price=0.0, forward=20000.0, strike=19000.0, years=years, rate=0.015, call_put="put"))

    def test_parity_gives_zero_spread_and_a_richer_call_gives_a_positive_spread(self):
        days = weekdays(date(2026, 2, 2), 8)
        result = self.run_iv(flat_series(days), option_rows(days, [0.0] * 8), futures_closes(days))
        spreads = [period.get("iv_spread") for period in result["period_log"] if "iv_spread" in period]
        self.assertTrue(spreads)
        self.assertTrue(all(abs(value) < 1e-7 for value in spreads))
        result = self.run_iv(flat_series(days), option_rows(days, SPREADS), futures_closes(days))
        trade = result["round_trip_log"][0]
        self.assertAlmostEqual(trade["iv_spread"], 0.05, places=6)
        self.assertEqual(trade["option_pairs"], 3)  # 21500 lies outside the 5% band
        self.assertEqual(trade["option_contract"], "202603")
        self.assertEqual(result["metrics"]["weekly_option_rows_excluded"], 8)

    def test_high_z_goes_long_low_z_goes_short_and_middle_stays_cash(self):
        days = weekdays(date(2026, 2, 2), 8)
        series = flat_series(days)
        series[5].update({"close": 20100.0, "high": 20150.0})
        result = self.run_iv(series, option_rows(days, SPREADS), futures_closes(days))
        self.assertEqual(result["metrics"]["round_trips"], 1)
        trade = result["round_trip_log"][0]
        self.assertEqual((trade["direction"], trade["signal_date"], trade["entry_date"], trade["exit_date"]), ("long", days[4].isoformat(), days[5].isoformat(), days[5].isoformat()))
        self.assertGreaterEqual(trade["z_score"], 2.0)
        self.assertEqual(trade["gross_pnl_points"], 100.0)
        self.assertEqual(result["integrity"]["overnight_exposure"], False)
        low = list(SPREADS)
        low[4] = -0.05
        result = self.run_iv(series, option_rows(days, low), futures_closes(days))
        self.assertEqual(result["round_trip_log"][0]["direction"], "short")
        self.assertEqual(result["round_trip_log"][0]["gross_pnl_points"], -100.0)
        middle = list(SPREADS)
        middle[4] = 0.001
        result = self.run_iv(series, option_rows(days, middle), futures_closes(days))
        self.assertEqual(self.reasons(result)[days[5].isoformat()], "spread_not_extreme")

    def test_insufficient_pairs_zero_volume_leg_and_short_history(self):
        days = weekdays(date(2026, 2, 2), 8)
        series = flat_series(days)
        result = self.run_iv(series, option_rows(days, SPREADS), futures_closes(days), minimum_pairs=4)
        self.assertEqual(self.reasons(result)[days[5].isoformat()], "option_pairs_insufficient")
        thin = option_rows(days, SPREADS)
        for row in thin:
            if row["strike_price"] == 19500.0 and row["call_put"] == "put":
                row["volume"] = 0
        result = self.run_iv(series, thin, futures_closes(days))
        self.assertEqual(self.reasons(result)[days[5].isoformat()], "option_pairs_insufficient")
        result = self.run_iv(series, option_rows(days, SPREADS), futures_closes(days), lookback_sessions=5)
        self.assertEqual(self.reasons(result)[days[5].isoformat()], "lookback_history_insufficient")

    def test_missing_underlying_unsolvable_legs_and_option_window(self):
        days = weekdays(date(2026, 2, 2), 8)
        series = flat_series(days)
        result = self.run_iv(series, option_rows(days, SPREADS), futures_closes(days, contract="202604"))
        self.assertEqual(self.reasons(result)[days[5].isoformat()], "option_underlying_missing")
        broken = option_rows(days, SPREADS)
        for row in broken:
            if row["date"] == days[4].isoformat() and row["call_put"] == "call" and row["contract_date"] == "202603":
                row["close"] = 1.0  # below the in-the-money call's intrinsic value or bounds
        result = self.run_iv(series, broken, futures_closes(days))
        self.assertGreater(result["metrics"]["iv_unsolvable_legs"], 0)
        result = self.run_iv(series, option_rows(days, SPREADS), futures_closes(days), maximum_option_calendar_days=20)
        self.assertEqual(self.reasons(result)[days[5].isoformat()], "option_contract_unavailable")

    def test_same_day_stop_first_and_expiry_too_close(self):
        days = weekdays(date(2026, 2, 2), 8)
        series = flat_series(days)
        series[5].update({"low": 19600.0, "close": 20100.0, "high": 20150.0})
        result = self.run_iv(series, option_rows(days, SPREADS), futures_closes(days))
        trade = result["round_trip_log"][0]
        self.assertEqual((trade["exit_reason"], trade["exit_price"]), ("stop_loss", 19620.0))
        result = self.run_iv(flat_series(days, expiry=2), option_rows(days, SPREADS), futures_closes(days))
        self.assertEqual(self.reasons(result)[days[5].isoformat()], "expiry_too_close")

    def test_rejects_one_sided_or_weekly_or_foreign_parameters(self):
        days = weekdays(date(2026, 2, 2), 6)
        for overrides in ({"directions": ["long"]}, {"option_contract": "nearest_weekly"}, {"lookback_sessions": 1}, {"z_threshold": 0}):
            with self.assertRaises(engine.DailyEventMultidayError) as caught:
                self.run_iv(flat_series(days), option_rows(days, SPREADS), futures_closes(days), **overrides)
            self.assertEqual(caught.exception.code, "daily_event_parameters_invalid")
        with self.assertRaises(engine.DailyEventMultidayError) as caught:
            self.run_iv(flat_series(days), [], [])
        self.assertEqual(caught.exception.code, "daily_event_option_missing")


if __name__ == "__main__":
    unittest.main()


def channel_parameters(**overrides):
    parameters = {
        "event_family": "channel_breakout",
        "direction": "long",
        "entry_channel_sessions": 3,
        "exit_channel_sessions": 2,
        "maximum_holding_trading_days": 5,
        "protective_stop_points": 380,
        "minimum_trading_days_to_expiry": 3,
    }
    parameters.update(overrides)
    return parameters


class ChannelBreakoutTests(unittest.TestCase):
    def run_channel(self, series, *, cfg=None, channel_series=None, **overrides):
        return engine.evaluate(
            day_series=series,
            config=cfg or config(),
            hypothesis=hypothesis(channel_parameters(**overrides)),
            channel_series=channel_series,
        )

    def reasons(self, result):
        return {period["date"]: period["reason"] for period in result["period_log"]}

    def breakout_series(self, count=12, **kwargs):
        days = weekdays(date(2026, 2, 2), count)
        series = flat_series(days, **kwargs)
        series[3].update({"close": 20060.0, "high": 20070.0})
        return days, series

    def test_close_above_the_prior_high_enters_next_open_and_channel_exit_fills_next_open(self):
        days, series = self.breakout_series()
        series[6].update({"close": 19940.0, "low": 19930.0})
        series[7].update({"open": 20020.0})
        result = self.run_channel(series)
        self.assertEqual(result["metrics"]["round_trips"], 1)
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["signal_date"], days[3].isoformat())
        self.assertEqual(trade["entry_channel_high"], 20050.0)
        self.assertEqual(trade["entry_date"], days[4].isoformat())
        self.assertEqual(trade["exit_date"], days[7].isoformat())
        self.assertEqual(trade["exit_reason"], "channel_exit")
        self.assertEqual(trade["exit_price"], 20020.0)
        self.assertEqual(trade["gross_pnl_points"], 20.0)
        self.assertEqual(trade["holding_sessions"], 4)
        self.assertEqual(self.reasons(result)[days[5].isoformat()], "holding")
        self.assertEqual(result["metrics"]["breakout_signal_days"], 1)
        self.assertEqual(result["integrity"]["overnight_exposure"], True)

    def test_close_equal_to_the_channel_high_is_not_a_breakout_and_short_history_is_recorded(self):
        days = weekdays(date(2026, 2, 2), 8)
        series = flat_series(days)
        series[1].update({"close": 20100.0, "high": 20100.0})
        series[4].update({"close": 20100.0, "high": 20100.0})
        result = self.run_channel(series)
        reasons = self.reasons(result)
        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(reasons[days[2].isoformat()], "lookback_history_insufficient")
        self.assertEqual(reasons[days[5].isoformat()], "no_breakout")
        self.assertEqual(result["metrics"]["events_skipped"].get("lookback_history_insufficient"), 3)
        self.assertNotIn("no_breakout", result["metrics"]["events_skipped"])

    def test_maximum_holding_exits_at_the_close_of_the_last_allowed_session(self):
        days, series = self.breakout_series()
        series[8].update({"close": 20030.0})
        trade = self.run_channel(series)["round_trip_log"][0]
        self.assertEqual(trade["exit_reason"], "max_holding_exit")
        self.assertEqual(trade["exit_date"], days[8].isoformat())
        self.assertEqual(trade["holding_sessions"], 5)
        self.assertEqual(trade["gross_pnl_points"], 30.0)

    def test_expiry_safety_exit_and_entry_too_close_to_expiry(self):
        days, series = self.breakout_series()
        for offset, row in enumerate(series):
            row["trading_days_to_last_trading_day"] = 9 - offset if offset <= 9 else 20
        trade = self.run_channel(series)["round_trip_log"][0]
        self.assertEqual(trade["exit_reason"], "expiry_safety_exit")
        self.assertEqual(trade["exit_date"], days[6].isoformat())
        days, series = self.breakout_series()
        series[4]["trading_days_to_last_trading_day"] = 3
        result = self.run_channel(series)
        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(self.reasons(result)[days[4].isoformat()], "expiry_too_close")
        days, series = self.breakout_series()
        series[4]["trading_days_to_last_trading_day"] = None
        self.assertEqual(self.reasons(self.run_channel(series))[days[4].isoformat()], "expiry_unverified")

    def test_stop_fills_at_the_stop_or_the_gapped_open_and_stop_wins_the_same_day(self):
        days, series = self.breakout_series()
        series[5].update({"low": 19600.0})
        trade = self.run_channel(series)["round_trip_log"][0]
        self.assertEqual((trade["exit_reason"], trade["exit_price"]), ("stop_loss", 19620.0))
        days, series = self.breakout_series()
        series[5].update({"open": 19500.0, "low": 19400.0, "close": 19500.0})
        trade = self.run_channel(series)["round_trip_log"][0]
        self.assertEqual((trade["exit_reason"], trade["exit_price"], trade["exit_date"]), ("stop_loss", 19500.0, days[5].isoformat()))
        days, series = self.breakout_series()
        series[8].update({"low": 19600.0})
        trade = self.run_channel(series)["round_trip_log"][0]
        self.assertEqual(trade["exit_reason"], "stop_loss")

    def test_new_breakout_while_holding_is_not_counted_and_re_entry_needs_a_new_breakout(self):
        days, series = self.breakout_series(count=18)
        series[5].update({"close": 20080.0, "high": 20090.0})
        series[6].update({"close": 19940.0, "low": 19930.0})
        series[10].update({"close": 20100.0, "high": 20110.0})
        result = self.run_channel(series)
        trades = result["round_trip_log"]
        self.assertEqual([trade["entry_date"] for trade in trades], [days[4].isoformat(), days[11].isoformat()])
        self.assertEqual(self.reasons(result)[days[6].isoformat()], "holding")

    def test_open_position_at_evaluation_end_is_truncated_and_excluded(self):
        days, series = self.breakout_series()
        result = self.run_channel(series, cfg=config(end=days[6].isoformat()))
        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["truncated_round_trips"], 1)
        self.assertEqual(result["truncated_round_trip_log"][0]["exit_reason"], "evaluation_window_truncated")

    def test_separate_signal_series_drives_entry_and_exit_and_gaps_are_recorded(self):
        days = weekdays(date(2026, 2, 2), 12)
        execution = flat_series(days, price=21000.0)
        signal = flat_series(days)
        signal[3].update({"close": 20060.0, "high": 20070.0})
        signal[6].update({"close": 19940.0, "low": 19930.0})
        trade = self.run_channel(execution, channel_series=signal)["round_trip_log"][0]
        self.assertEqual((trade["entry_date"], trade["exit_date"], trade["entry_price"]), (days[4].isoformat(), days[7].isoformat(), 21000.0))
        gapped = [row for k, row in enumerate(signal) if k != 8]
        result = self.run_channel(flat_series(days), channel_series=gapped)
        self.assertEqual(self.reasons(result)[days[9].isoformat()], "signal_session_missing")

    def test_rejects_short_extra_keys_and_regime(self):
        series = flat_series(weekdays(date(2026, 2, 2), 8))
        with self.assertRaises(engine.DailyEventMultidayError):
            self.run_channel(series, direction="short")
        with self.assertRaises(engine.DailyEventMultidayError) as caught:
            engine.evaluate(day_series=series, config=config(), hypothesis=hypothesis({**channel_parameters(), "holding_trading_days": 3}))
        self.assertEqual(caught.exception.code, "daily_event_parameters_invalid")
        with self.assertRaises(engine.DailyEventMultidayError) as caught:
            engine.evaluate(day_series=series, config=config(), hypothesis={**hypothesis(channel_parameters()), "regime_spec": {"id": "x"}})
        self.assertEqual(caught.exception.code, "daily_event_regime_forbidden")


class ChannelBreakoutProspectiveSignalTests(unittest.TestCase):
    """The Paper signal applies the study's breakout rule to completed rows only."""

    def series(self):
        days = weekdays(date(2026, 2, 2), 6)
        rows = flat_series(days)
        rows[4].update({"close": 20060.0, "high": 20070.0})
        return days, rows

    def test_breakout_on_the_previous_trading_date_is_long_and_later_rows_are_ignored(self):
        days, rows = self.series()
        signal = engine.channel_breakout_signal(rows, channel_parameters(), days[5], days[4])
        self.assertEqual((signal["raw_signal"], signal["decision_reason"], signal["signal_date"]), ("long", "signal_long", days[4].isoformat()))
        self.assertEqual(signal["entry_channel_high"], 20050.0)
        self.assertFalse(signal["end_of_day_flat"])
        # The as-of row itself (if present) never changes the answer.
        rows[5].update({"close": 1.0, "low": 1.0, "open": 1.0})
        self.assertEqual(engine.channel_breakout_signal(rows, channel_parameters(), days[5], days[4])["raw_signal"], "long")

    def test_no_breakout_short_history_or_missing_previous_session_is_flat(self):
        days, rows = self.series()
        self.assertEqual(engine.channel_breakout_signal(rows, channel_parameters(), days[4], days[3])["decision_reason"], "no_breakout")
        self.assertEqual(engine.channel_breakout_signal(rows, channel_parameters(), days[2], days[1])["decision_reason"], "lookback_history_insufficient")
        missing = engine.channel_breakout_signal(rows[:4], channel_parameters(), days[5], days[4])
        self.assertEqual((missing["raw_signal"], missing["decision_reason"]), ("flat", "previous_completed_session_missing"))

    def test_other_families_have_no_prospective_signal(self):
        days, rows = self.series()
        with self.assertRaises(engine.DailyEventMultidayError):
            engine.channel_breakout_signal(rows, {**channel_parameters(), "direction": "short"}, days[5], days[4])


class BasisDeviationProspectiveSignalTests(unittest.TestCase):
    """The Paper signal applies the study's basis rule to completed sessions only."""

    def test_lowest_decile_on_the_previous_date_is_long_with_its_contract(self):
        days = weekdays(date(2026, 2, 2), 8)
        inputs = basis_inputs(days, BASES[:8])
        signal = engine.basis_deviation_signal(inputs, basis_parameters(), days[7], days[6])
        self.assertEqual((signal["raw_signal"], signal["decision_reason"], signal["signal_date"]), ("long", "signal_long", days[6].isoformat()))
        self.assertEqual((signal["basis_futures_contract"], signal["basis_points"], signal["basis_deviation_points"], signal["percentile_rank"]), ("202603", 10.0, -40.0, 0.0))
        self.assertFalse(signal["end_of_day_flat"])
        # The as-of session itself never changes the answer.
        inputs[7].update({"futures_price": 1.0})
        self.assertEqual(engine.basis_deviation_signal(inputs, basis_parameters(), days[7], days[6])["raw_signal"], "long")

    def test_ordinary_short_or_missing_history_is_flat(self):
        days = weekdays(date(2026, 2, 2), 9)
        inputs = basis_inputs(days, BASES[:9])
        self.assertEqual(engine.basis_deviation_signal(inputs, basis_parameters(), days[8], days[7])["raw_signal"], "flat")
        self.assertEqual(engine.basis_deviation_signal(inputs, basis_parameters(), days[2], days[1])["decision_reason"], "lookback_history_insufficient")
        missing = engine.basis_deviation_signal(inputs[:6], basis_parameters(), days[7], days[6])
        self.assertEqual((missing["raw_signal"], missing["decision_reason"]), ("flat", "previous_completed_session_missing"))
        gap = basis_inputs(days, BASES[:9])
        gap[6]["index_close"] = None
        self.assertEqual(engine.basis_deviation_signal(gap, basis_parameters(), days[7], days[6])["decision_reason"], "basis_input_missing")

    def test_other_families_have_no_basis_signal(self):
        days = weekdays(date(2026, 2, 2), 8)
        with self.assertRaises(engine.DailyEventMultidayError):
            engine.basis_deviation_signal(basis_inputs(days, BASES[:8]), channel_parameters(), days[7], days[6])
