"""批次 13 成交函式的單元測試（合成資料）。

執行：在這個資料夾跑 python -B -m unittest test_batch13_lib
"""
import random
import unittest

import batch13_lib as lib


def bar(day: str, label: str, opening: float, high: float, low: float, closing: float) -> dict:
    return {"timestamp": f"{day}T{label}:00+08:00", "open": opening, "high": high, "low": low, "close": closing}


def flat_day(day: str, price: float, labels: list[str]) -> list[dict]:
    return [bar(day, label, price, price, price, price) for label in labels]


DAY_LABELS = ["08:46", "08:47", "08:48", "08:49", "13:42", "13:43", "13:44", "13:45"]
NIGHT_LABELS = ["15:01", "15:02", "23:59", "00:01", "04:51", "05:00"]


class EngineDayFlat(unittest.TestCase):
    def test_time_exit_long(self):
        bars = flat_day("2026-01-05", 100.0, DAY_LABELS)
        bars[4] = bar("2026-01-05", "13:42", 100, 130, 100, 125)
        fill = lib.engine_day_flat(bars, "long", "08:48", "13:42", 380, 6)
        self.assertEqual(fill["exit_reason"], "time")
        self.assertEqual(fill["net_pnl_points"], 25 - 12)

    def test_stop_at_stop_price_and_gap_at_open(self):
        bars = flat_day("2026-01-05", 1000.0, DAY_LABELS)
        bars[3] = bar("2026-01-05", "08:49", 990, 990, 600, 700)
        fill = lib.engine_day_flat(bars, "long", "08:48", "13:42", 380, 6)
        self.assertEqual((fill["exit_reason"], fill["exit_price"]), ("stop", 620.0))
        bars[3] = bar("2026-01-05", "08:49", 500, 510, 480, 500)
        fill = lib.engine_day_flat(bars, "long", "08:48", "13:42", 380, 6)
        self.assertEqual(fill["exit_price"], 500.0)

    def test_short_stop_and_missing_bar(self):
        bars = flat_day("2026-01-05", 1000.0, DAY_LABELS)
        bars[3] = bar("2026-01-05", "08:49", 1000, 1400, 1000, 1390)
        fill = lib.engine_day_flat(bars, "short", "08:48", "13:42", 380, 6)
        self.assertEqual((fill["exit_reason"], fill["exit_price"], fill["net_pnl_points"]), ("stop", 1380.0, -392.0))
        self.assertIsNone(lib.engine_day_flat(bars, "short", "09:01", "13:42", 380, 6))


class BotPath(unittest.TestCase):
    def sessions(self):
        return [
            ("2026-01-05 day", flat_day("2026-01-05", 1000.0, DAY_LABELS)),
            ("2026-01-05 night", flat_day("2026-01-05", 1000.0, NIGHT_LABELS[:3]) + flat_day("2026-01-06", 1000.0, NIGHT_LABELS[3:])),
            ("2026-01-06 day", flat_day("2026-01-06", 1000.0, DAY_LABELS)),
            ("2026-01-06 night", flat_day("2026-01-06", 1000.0, NIGHT_LABELS[:3]) + flat_day("2026-01-07", 1000.0, NIGHT_LABELS[3:])),
        ]

    def test_time_exit_pays_slippage_both_ways_and_fees(self):
        fill = lib.bot_path(self.sessions(), "long", "08:48", 3, "15:01", 380, entry_phase_sessions=2)
        self.assertEqual((fill["entry_price"], fill["exit_price"], fill["exit_reason"]), (1002.0, 998.0, "time"))
        self.assertEqual(fill["net_pnl_points"], -4.0 - 8.0)

    def test_bars_before_entry_are_ignored(self):
        sessions = self.sessions()
        sessions[0][1][0] = bar("2026-01-05", "08:46", 1000, 1000, 100, 1000)
        fill = lib.bot_path(sessions, "long", "08:48", 3, "15:01", 380, entry_phase_sessions=2)
        self.assertEqual(fill["exit_reason"], "time")

    def test_entry_phase_uses_low_and_fills_no_better_than_stop(self):
        sessions = self.sessions()
        sessions[1][1][1] = bar("2026-01-05", "15:02", 1000, 1000, 600, 900)
        fill = lib.bot_path(sessions, "long", "08:48", 3, "15:01", 380, entry_phase_sessions=2)
        self.assertEqual((fill["exit_reason"], fill["stop_price"], fill["exit_price"]), ("stop", 622.0, 620.0))
        sessions[1][1][1] = bar("2026-01-05", "15:02", 1000, 1000, 500, 550)
        fill = lib.bot_path(sessions, "long", "08:48", 3, "15:01", 380, entry_phase_sessions=2)
        self.assertEqual(fill["exit_price"], 548.0)

    def test_night_after_midnight_is_still_after_entry(self):
        sessions = self.sessions()[1:]
        sessions[0][1][3] = bar("2026-01-06", "00:01", 1000, 1400, 1000, 1395)
        fill = lib.bot_path(sessions, "short", "15:01", 0, "04:51", 384, entry_phase_sessions=1)
        self.assertEqual((fill["exit_reason"], fill["entry_price"], fill["stop_price"], fill["exit_price"]), ("stop", 998.0, 1382.0, 1397.0))

    def test_later_phase_ignores_low_and_sees_only_the_tick_price(self):
        sessions = self.sessions()
        sessions[2][1][2] = bar("2026-01-06", "08:48", 1000, 1000, 500, 990)
        fill = lib.bot_path(sessions, "long", "08:48", 3, "15:01", 380, entry_phase_sessions=2)
        self.assertEqual(fill["exit_reason"], "time")
        sessions[2][1][2] = bar("2026-01-06", "08:48", 1000, 1000, 500, 560)
        fill = lib.bot_path(sessions, "long", "08:48", 3, "15:01", 380, entry_phase_sessions=2)
        self.assertEqual((fill["exit_reason"], fill["exit_price"]), ("stop", 558.0))

    def test_session_gap_open_check_exits_at_the_open(self):
        sessions = self.sessions()
        sessions[2] = ("2026-01-06 day", flat_day("2026-01-06", 400.0, DAY_LABELS))
        by_close = lib.bot_path(sessions, "long", "08:48", 3, "15:01", 380, entry_phase_sessions=2, later_check="close")
        by_open = lib.bot_path(sessions, "long", "08:48", 3, "15:01", 380, entry_phase_sessions=2, later_check="open")
        self.assertEqual((by_close["exit_price"], by_open["exit_price"]), (398.0, 398.0))
        self.assertEqual(by_open["exit_label"], "08:46")

    def test_missing_entry_or_exit_bar(self):
        self.assertIsNone(lib.bot_path(self.sessions(), "long", "09:30", 3, "15:01", 380, entry_phase_sessions=2))
        self.assertIsNone(lib.bot_path(self.sessions(), "long", "08:48", 3, "15:30", 380, entry_phase_sessions=2))
        self.assertIsNone(lib.bot_path(self.sessions(), "long", "08:48", 4, "15:01", 380, entry_phase_sessions=2))


    def test_without_time_exit_only_a_stop_gives_a_result(self):
        sessions = self.sessions()[:2]
        self.assertIsNone(lib.bot_path(sessions, "long", "08:48", None, None, 380, entry_phase_sessions=2))
        sessions[1][1][1] = bar("2026-01-05", "15:02", 1000, 1000, 600, 900)
        fill = lib.bot_path(sessions, "long", "08:48", None, None, 380, entry_phase_sessions=2)
        self.assertEqual((fill["exit_reason"], fill["exit_price"]), ("stop", 620.0))


class Statistics(unittest.TestCase):
    def test_percentile_and_reading(self):
        self.assertEqual(lib.percentile_of(5, [1, 2, 3, 4]), 100.0)
        self.assertEqual(lib.percentile_of(2, [1, 2, 3, 4]), 37.5)
        self.assertEqual([lib.reading(value) for value in (95, 94.9, 50, 49.9)], ["高於隨機", "分不出", "分不出", "不如隨機"])

    def test_random_sums_are_reproducible_and_without_replacement(self):
        pool = [1.0, 2.0, 3.0]
        self.assertEqual(lib.random_sums(pool, 3, 5, random.Random(1)), [6.0] * 5)
        self.assertEqual(lib.random_sums(pool, 2, 20, random.Random(7)), lib.random_sums(pool, 2, 20, random.Random(7)))
        with self.assertRaises(ValueError):
            lib.random_sums(pool, 4, 1, random.Random(1))

    def test_drawdown_window_and_correlation(self):
        self.assertEqual(lib.max_drawdown([10, -4, -3, 5, -9]), 11)
        self.assertEqual(lib.worst_window([1, -5, -6, 2, 3], 2), -11)
        self.assertAlmostEqual(lib.correlation([1, 2, 3], [2, 4, 6]), 1.0)
        self.assertIsNone(lib.correlation([1, 1, 1], [2, 4, 6]))


if __name__ == "__main__":
    unittest.main()
