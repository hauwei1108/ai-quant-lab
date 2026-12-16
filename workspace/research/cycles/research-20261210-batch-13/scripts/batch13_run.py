"""批次 13：C1 重現、C2 組合、C3 隨機進場對照、C4 照 bot 做法重跑、C5 試驗帳。

用法：python -B batch13_run.py <repo 根目錄> <輸出 results.json> [試驗帳 sqlite 路徑]
規則凍結在同資料夾上一層的 batch.yaml。只讀行情與回測工具，不碰交易路徑。
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import random
import sqlite3
import sys
from datetime import date
from pathlib import Path
from typing import Any

import batch13_lib as lib

SEED = 20261210
DRAWS = 1000
CYCLES = "workspace/research/cycles/"
SUBJECTS: dict[str, dict[str, Any]] = {
    "B1": {
        "hypothesis": CYCLES + "research-20261101-batch-6/hypotheses/tmf-basis-deviation-long-0.1.0.yaml",
        "config": CYCLES + "research-20261101-batch-6/configs/b1-tmf-transfer-baseline.yaml",
        "minute_source": "finmind-tick", "recorded": (29, 2897.0), "kind": "window", "holding": 3,
    },
    "T1": {
        "hypothesis": CYCLES + "research-20261101-batch-7/hypotheses/tmf-channel-breakout-long-0.1.0.yaml",
        "config": CYCLES + "research-20261101-batch-7/configs/t1-tmf-transfer-baseline.yaml",
        "minute_source": None, "recorded": (20, 4652.0), "kind": "channel", "holding": 20,
    },
    "E1": {
        "hypothesis": CYCLES + "research-20261031-batch-4/hypotheses/tmf-turn-of-month-long-0.1.0.yaml",
        "config": CYCLES + "research-20261031-batch-4/configs/e1-tmf-transfer-baseline.yaml",
        "minute_source": None, "recorded": (27, 4131.0), "kind": "window", "holding": 4,
    },
    "S3": {
        "hypothesis": CYCLES + "research-20261106-batch-12/s3/hypothesis-0.1.0.yaml",
        "config": CYCLES + "research-20261106-batch-12/s3/baseline-0.1.0.yaml",
        "minute_source": "finmind-tick", "recorded": (29, 5148.0), "kind": "intraday",
        "side": "long", "engine_entry": "08:48", "engine_exit": "13:42", "bot_entry": "08:48", "bot_exit": "13:44",
    },
    "D1": {
        "hypothesis": CYCLES + "research-20261104-batch-8/hypotheses/tmf-day-session-opening-weakness-short-0.1.0.yaml",
        "config": CYCLES + "research-20261104-batch-8/configs/d1-tmf-transfer-baseline.yaml",
        "minute_source": "finmind-tick", "recorded": (71, 4890.0), "kind": "intraday",
        "side": "short", "engine_entry": "09:01", "engine_exit": "13:40", "engine_exit_settlement": "13:25",
        "bot_entry": "09:02", "bot_exit": "13:41", "bot_exit_settlement": "13:26",
    },
}
NIGHT_STORED_RUN = "workspace/backtests/runs/bt-16d4a3a81851236b7494.json"
NIGHT_SUBJECT = {
    "strategy": "tmf-day-price-shock-night-reversal", "version": "0.2.0",
    "config": CYCLES + "research-20260815-tmf-night-price-shock-recovery/configs/baseline.yaml",
    "minute_source": None,
}
MINIMUM_EXPIRY = 3
STOP = 380.0
NIGHT_STOP = 384.0
COST = 6.0


def load_backtest(repo: Path):
    sys.path.insert(0, str(repo))
    spec = importlib.util.spec_from_file_location("aiql_backtest_b13", repo / "tools/backtest/bin/backtest.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["aiql_backtest_b13"] = module
    spec.loader.exec_module(module)
    return module


def run_frozen(bt, repo: Path, subject: dict[str, Any]) -> dict[str, Any]:
    """在本行程跑一次凍結回測；多日 Engine 的輸入列順手留下來。"""
    captured: dict[str, Any] = {}
    dem = bt.daily_event_multiday
    original = dem.evaluate

    def capture(**kwargs):
        captured["rows"] = dem._validate_series(kwargs["day_series"])
        captured["config"] = kwargs["config"]
        return original(**kwargs)

    if "hypothesis" in subject:
        argv = ["backtest", "run", "--hypothesis-file", subject["hypothesis"], "--data", "TMF", "--config", subject["config"]]
    else:
        argv = ["backtest", "run", "--strategy", subject["strategy"], "--version", subject["version"], "--data", "TMF", "--config", subject["config"]]
    if subject["minute_source"]:
        argv += ["--minute-source", subject["minute_source"]]
    saved_argv, buffer = sys.argv, io.StringIO()
    dem.evaluate = capture
    try:
        sys.argv = argv
        with contextlib.redirect_stdout(buffer):
            bt.main()
    finally:
        sys.argv = saved_argv
        dem.evaluate = original
    payload = json.loads(buffer.getvalue().strip().splitlines()[-1])
    if payload.get("status") != "ok":
        return {"status": "error", "error": payload.get("error")}
    run_id = payload["data"]["run_id"]
    artifact = json.loads((repo / "workspace/backtests/runs" / f"{run_id}.json").read_text(encoding="utf-8"))
    return {"status": "ok", "run_id": run_id, "artifact": artifact, **captured}


def month_key(day: str) -> str:
    return day[:7]


def down_months(rows: list[dict[str, Any]]) -> set[str]:
    """TMF 近月日盤月底收盤低於上月底的月份。"""
    last_close: dict[str, float] = {}
    for row in rows:
        last_close[row["date"].isoformat()[:7]] = row["close"]
    months = sorted(last_close)
    return {month for previous, month in zip(months, months[1:]) if last_close[month] < last_close[previous]}


def split_by_month(trades: list[dict[str, Any]], down: set[str]) -> dict[str, Any]:
    in_down = [trade["net_pnl_points"] for trade in trades if month_key(trade["entry_date"]) in down]
    others = [trade["net_pnl_points"] for trade in trades if month_key(trade["entry_date"]) not in down]
    return {"down_month_trades": len(in_down), "down_month_net": sum(in_down), "other_month_trades": len(others), "other_month_net": sum(others)}


def control(actual_nets: list[float], pool: list[float], rng: random.Random) -> dict[str, Any]:
    total = sum(actual_nets)
    sums = lib.random_sums(pool, len(actual_nets), DRAWS, rng)
    percentile = lib.percentile_of(total, sums)
    ordered = sorted(sums)
    return {
        "strategy_trades": len(actual_nets),
        "strategy_net": total,
        "strategy_mean_per_trade": total / len(actual_nets),
        "pool_size": len(pool),
        "pool_mean_per_trade": sum(pool) / len(pool),
        "pool_share_positive": sum(value > 0 for value in pool) / len(pool),
        "random_median": ordered[len(ordered) // 2],
        "random_p05": ordered[int(0.05 * len(ordered))],
        "random_p95": ordered[int(0.95 * len(ordered))],
        "percentile": percentile,
        "reading": lib.reading(percentile),
    }


def multiday_pool(bt, name: str, subject: dict[str, Any], run: dict[str, Any]) -> dict[str, Any]:
    dem = bt.daily_event_multiday
    rows, config = run["rows"], run["config"]
    start, end = dem._day(config["evaluation_start_date"]), dem._day(config["evaluation_end_date"])
    indices = [index for index, row in enumerate(rows) if start <= row["date"] <= end]
    last = indices[-1]
    by_date = {row["date"].isoformat(): index for index, row in enumerate(rows)}
    pool: dict[str, float] = {}
    for index in indices:
        if subject["kind"] == "channel":
            expiry = rows[index]["trading_days_to_last_trading_day"]
            if expiry is None or expiry <= MINIMUM_EXPIRY:
                continue
            trade, _, truncated = dem._fill_channel_trade(rows, index, last, {}, STOP, MINIMUM_EXPIRY, subject["holding"], COST, 10.0, {})
            if truncated:
                continue
        else:
            exit_index = index + subject["holding"] - 1
            if exit_index > last:
                continue
            if dem._window_eligibility(rows, index, exit_index, MINIMUM_EXPIRY, planned_sessions=exit_index - index) is not None:
                continue
            trade, _ = dem._fill_trade(rows, index, exit_index, "long", STOP, COST, 10.0, {})
        pool[rows[index]["date"].isoformat()] = trade["net_pnl_points"]
    actual = run["artifact"]["result"]["round_trip_log"]
    mismatches = [
        {"entry_date": trade["entry_date"], "run": trade["net_pnl_points"], "pool": pool.get(trade["entry_date"])}
        for trade in actual
        if pool.get(trade["entry_date"]) != trade["net_pnl_points"]
    ]
    return {"pool": pool, "actual": actual, "mismatches": mismatches, "rows": rows, "by_date": by_date, "last": last}


def intraday_pool(subject: dict[str, Any], run: dict[str, Any], minute_days: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    artifact = run["artifact"]
    config = artifact["config"]
    start, end = str(config["evaluation_start_date"]), str(config["evaluation_end_date"])
    actual = artifact["result"]["round_trip_log"]
    settlement = {trade["entry_date"] for trade in actual if trade.get("settlement_day")}
    # 結算日清單：Run 的 period_log 每天都有 settlement_day（D1）；S3 沒有這個欄位也不需要。
    for period in artifact["result"]["period_log"]:
        if period.get("settlement_day"):
            settlement.add(period["date"])
    pool: dict[str, float] = {}
    for day, bars in minute_days.items():
        if not start <= day <= end:
            continue
        exit_label = subject.get("engine_exit_settlement", subject["engine_exit"]) if day in settlement else subject["engine_exit"]
        fill = lib.engine_day_flat(bars, subject["side"], subject["engine_entry"], exit_label, STOP, COST)
        if fill is not None:
            pool[day] = fill["net_pnl_points"]
    mismatches = [
        {"entry_date": trade["entry_date"], "run": trade["net_pnl_points"], "pool": pool.get(trade["entry_date"])}
        for trade in actual
        if pool.get(trade["entry_date"]) != trade["net_pnl_points"]
    ]
    return {"pool": pool, "actual": actual, "mismatches": mismatches, "settlement": settlement}


def bot_multiday(name: str, subject: dict[str, Any], info: dict[str, Any], days: dict[str, list], nights: dict[str, list], later_check: str) -> dict[str, Any]:
    rows, by_date = info["rows"], info["by_date"]
    kept, flagged = [], []
    for trade in info["actual"]:
        index = by_date[trade["entry_date"]]
        expiry = rows[index]["trading_days_to_last_trading_day"]
        if subject["kind"] == "channel":
            holding = min(subject["holding"], expiry - MINIMUM_EXPIRY + 1)
            skipped_by_bot = expiry <= MINIMUM_EXPIRY
        else:
            holding = subject["holding"]
            skipped_by_bot = expiry - holding < MINIMUM_EXPIRY
        if skipped_by_bot:
            flagged.append({"entry_date": trade["entry_date"], "flag": "bot_expiry_rule_would_skip", "backtest_net": trade["net_pnl_points"]})
            continue
        exit_index = index + holding - 1
        if exit_index >= len(rows):
            flagged.append({"entry_date": trade["entry_date"], "flag": "exit_beyond_data", "backtest_net": trade["net_pnl_points"]})
            continue
        sessions, problem = [], None
        for k in range(index, exit_index + 1):
            day = rows[k]["date"].isoformat()
            if day not in days:
                problem = "day_minutes_missing"
                break
            if float(days[day][0]["open"]) != float(rows[k]["open"]):
                problem = "minute_open_differs_from_daily_contract"
                break
            sessions.append((f"{day} day", days[day]))
            if day in nights:
                sessions.append((f"{day} night", nights[day]))
            elif k == exit_index:
                problem = "exit_night_missing"
            else:
                problem = "night_minutes_missing_during_hold"
                break
        if problem is not None:
            # 缺的那一盤之前就已經停損出場的話，持有期間沒有碰到缺資料的盤，這一筆算數。
            fill = lib.bot_path(sessions, "long", "08:48", None, None, STOP, entry_phase_sessions=2, later_check=later_check) if sessions else None
            if fill is None:
                flagged.append({"entry_date": trade["entry_date"], "flag": problem, "backtest_net": trade["net_pnl_points"]})
                continue
            fill["note"] = f"stopped_before_{problem}"
        else:
            fill = lib.bot_path(sessions, "long", "08:48", len(sessions) - 1, "15:01", STOP, entry_phase_sessions=2, later_check=later_check)
            if fill is None:
                flagged.append({"entry_date": trade["entry_date"], "flag": "entry_or_exit_bar_missing", "backtest_net": trade["net_pnl_points"]})
                continue
        kept.append({"entry_date": trade["entry_date"], "backtest_net": trade["net_pnl_points"], "backtest_exit": trade["exit_reason"], **fill})
    return {"trades": kept, "flagged": flagged}


def bot_intraday(subject: dict[str, Any], info: dict[str, Any], days: dict[str, list]) -> dict[str, Any]:
    kept, flagged = [], []
    for trade in info["actual"]:
        day = trade["entry_date"]
        if day not in days:
            flagged.append({"entry_date": day, "flag": "day_minutes_missing", "backtest_net": trade["net_pnl_points"]})
            continue
        exit_label = subject.get("bot_exit_settlement", subject["bot_exit"]) if day in info["settlement"] else subject["bot_exit"]
        fill = lib.bot_path([(f"{day} day", days[day])], subject["side"], subject["bot_entry"], 0, exit_label, STOP, entry_phase_sessions=1)
        if fill is None:
            flagged.append({"entry_date": day, "flag": "entry_or_exit_bar_missing", "backtest_net": trade["net_pnl_points"]})
            continue
        kept.append({"entry_date": day, "backtest_net": trade["net_pnl_points"], "backtest_exit": trade["exit_reason"], **fill})
    return {"trades": kept, "flagged": flagged}


def summarize_bot(result: dict[str, Any]) -> dict[str, Any]:
    trades = result["trades"]
    nets = [trade["net_pnl_points"] for trade in trades]
    flags: dict[str, int] = {}
    for item in result["flagged"]:
        flags[item["flag"]] = flags.get(item["flag"], 0) + 1
    worst = min(trades, key=lambda trade: trade["net_pnl_points"]) if trades else None
    return {
        "trades": len(trades),
        "net": sum(nets),
        "backtest_net_same_trades": sum(trade["backtest_net"] for trade in trades),
        "stops": sum(trade["exit_reason"] == "stop" for trade in trades),
        "backtest_stops_same_trades": sum("stop" in str(trade["backtest_exit"]) for trade in trades),
        "worst_trade": None if worst is None else {"entry_date": worst["entry_date"], "net": worst["net_pnl_points"], "exit": worst["exit_reason"], "exit_session": worst["exit_session"], "exit_label": worst["exit_label"]},
        "net_without_largest": sum(nets) - max(nets) if nets else None,
        "flagged": flags,
        "flagged_backtest_net": sum(item["backtest_net"] for item in result["flagged"]),
        "flagged_detail": result["flagged"],
        "trades_detail": [
            {"entry_date": t["entry_date"], "backtest_net": t["backtest_net"], "backtest_exit": t["backtest_exit"], "bot_net": t["net_pnl_points"],
             "bot_entry": t["entry_price"], "bot_exit_price": t["exit_price"], "bot_exit": t["exit_reason"], "bot_exit_at": f"{t['exit_session']} {t['exit_label']}", **({"note": t["note"]} if "note" in t else {})}
            for t in trades
        ],
    }


def night_study(bt, repo: Path, nights: dict[str, list], calendar: list[str], rng: random.Random) -> dict[str, Any]:
    """夜盤價格衝擊。

    已入庫的 Run（2026-08-15）成交在哪一個夜盤先查清楚；對照與照 bot 重跑用現行 Engine 重跑的結果。
    分鐘夜盤以開盤那個日曆日為鍵：訊號日 D 的日盤收盤後，進場的是鍵為 D 的那一盤。
    """
    stored = json.loads((repo / NIGHT_STORED_RUN).read_text(encoding="utf-8"))
    index_of = {day: position for position, day in enumerate(calendar)}

    def session_prices(day: str | None) -> tuple[float, float] | None:
        bars = nights.get(day) if day else None
        return None if bars is None else (float(bars[0]["open"]), float(bars[-1]["close"]))

    before = after = neither = 0
    stored_log = stored["result"]["round_trip_log"]
    for trade in stored_log:
        position = index_of.get(trade["signal_date"])
        previous = calendar[position - 1] if position else None
        traded = (float(trade["entry_price"]), float(trade["exit_price"]))
        if session_prices(previous) == traded:
            before += 1
        elif session_prices(trade["signal_date"]) == traded:
            after += 1
        else:
            neither += 1
    result: dict[str, Any] = {
        "stored_run": {
            "run_file": NIGHT_STORED_RUN, "created_at": stored.get("created_at"), "engine_version": stored.get("engine_version"),
            "trades": len(stored_log), "net_cost4": sum(trade["net_pnl_points"] for trade in stored_log),
            "traded_session_opened_the_evening_before_the_signal_day": before,
            "traded_session_opened_after_the_signal_day_close": after,
            "traded_session_not_identified": neither,
        }
    }
    run = run_frozen(bt, repo, NIGHT_SUBJECT)
    if run["status"] != "ok":
        result["rerun"] = {"status": "error", "error": run["error"]}
        return result
    artifact = run["artifact"]
    config, actual = artifact["config"], artifact["result"]["round_trip_log"]
    cost = float(config["cost_points_per_side"])
    start, end = str(config["evaluation_start_date"]), str(config["end_date"])
    nets = [trade["net_pnl_points"] for trade in actual]
    mismatches, bot_trades, bot_flagged = [], [], []
    for trade in actual:
        prices = session_prices(trade["signal_date"])
        if prices is None:
            mismatches.append({"signal_date": trade["signal_date"], "reason": "night_minutes_missing"})
            bot_flagged.append({"entry_date": trade["signal_date"], "flag": "night_minutes_missing", "backtest_net": trade["net_pnl_points"]})
            continue
        sign = 1 if trade["direction"] == "long" else -1
        net = sign * (prices[1] - prices[0]) - 2 * cost
        if prices != (float(trade["entry_price"]), float(trade["exit_price"])) or net != trade["net_pnl_points"]:
            mismatches.append({"signal_date": trade["signal_date"], "run": [trade["entry_price"], trade["exit_price"], trade["net_pnl_points"]], "minute": [prices[0], prices[1], net]})
        fill = lib.bot_path([(f"{trade['signal_date']} night", nights[trade["signal_date"]])], trade["direction"], "15:01", 0, "04:51", NIGHT_STOP, entry_phase_sessions=1)
        if fill is None:
            bot_flagged.append({"entry_date": trade["signal_date"], "flag": "entry_or_exit_bar_missing", "backtest_net": trade["net_pnl_points"]})
        else:
            bot_trades.append({"entry_date": trade["signal_date"], "backtest_net": trade["net_pnl_points"], "backtest_exit": trade["exit_reason"], **fill})
    stored_signals = {(trade["signal_date"], trade["direction"]) for trade in stored_log}
    rerun_signals = {(trade["signal_date"], trade["direction"]) for trade in actual}
    result["rerun"] = {
        "status": "ok", "run_id": run["run_id"], "engine_version": artifact.get("engine_version"),
        "trades": len(actual), "long_trades": sum(trade["direction"] == "long" for trade in actual),
        "net_cost4": sum(nets), "mean_per_trade": sum(nets) / len(nets), "winning_trades": sum(value > 0 for value in nets),
        "largest_winner": max(nets), "net_without_largest": sum(nets) - max(nets), "worst_trade": min(nets),
        "entry_date_after_signal_date": sum(trade["entry_date"] > trade["signal_date"] for trade in actual),
        "signals_shared_with_stored_run": len(stored_signals & rerun_signals),
        "signals_only_in_stored_run": sorted(f"{day} {side}" for day, side in stored_signals - rerun_signals),
        "reproduce_mismatches": mismatches,
    }
    result["bot"] = summarize_bot({"trades": bot_trades, "flagged": bot_flagged})
    result["actual"] = [{"entry_date": trade["signal_date"], "direction": trade["direction"], "net_pnl_points": trade["net_pnl_points"]} for trade in actual]
    if mismatches:
        result["control"] = "not_run_reproduction_failed"
        return result
    longs = [trade["net_pnl_points"] for trade in actual if trade["direction"] == "long"]
    shorts = [trade["net_pnl_points"] for trade in actual if trade["direction"] == "short"]
    long_pool, short_pool = [], []
    for day, bars in nights.items():
        if start <= day < end:
            move = float(bars[-1]["close"]) - float(bars[0]["open"])
            long_pool.append(move - 2 * cost)
            short_pool.append(-move - 2 * cost)
    total = sum(nets)
    sums = [sum(rng.sample(long_pool, len(longs))) + sum(rng.sample(short_pool, len(shorts))) for _ in range(DRAWS)]
    percentile = lib.percentile_of(total, sums)
    ordered = sorted(sums)
    result["control"] = {
        "strategy_trades": len(actual), "long_trades": len(longs), "short_trades": len(shorts), "strategy_net": total,
        "pool_nights": len(long_pool), "pool_mean_long": sum(long_pool) / len(long_pool), "pool_mean_short": sum(short_pool) / len(short_pool),
        "random_median": ordered[len(ordered) // 2], "random_p05": ordered[int(0.05 * len(ordered))], "random_p95": ordered[int(0.95 * len(ordered))],
        "percentile": percentile, "reading": lib.reading(percentile),
    }
    return result


def portfolio(calendar: list[str], books: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """books：每個策略的逐筆，含 entry_date、exit_date、net_pnl_points、overnight（是否留倉）。"""
    position = {day: index for index, day in enumerate(calendar)}
    daily = {name: [0.0] * len(calendar) for name in books}
    held = {name: [False] * len(calendar) for name in books}
    outside: dict[str, int] = {}
    for name, trades in books.items():
        for trade in trades:
            book_day = trade["exit_date"] if trade["overnight"] else trade["entry_date"]
            if book_day not in position or trade["entry_date"] not in position:
                outside[name] = outside.get(name, 0) + 1
                continue
            daily[name][position[book_day]] += trade["net_pnl_points"]
            last = position[trade["exit_date"]] if trade["overnight"] else position[trade["entry_date"]]
            for index in range(position[trade["entry_date"]], last + 1):
                held[name][index] = True
    names = sorted(books)
    combined = [sum(daily[name][index] for name in names) for index in range(len(calendar))]
    concurrent = [sum(held[name][index] for name in names) for index in range(len(calendar))]
    worst_day_index = min(range(len(calendar)), key=lambda index: combined[index])
    correlations = {}
    for first_index, first in enumerate(names):
        for second in names[first_index + 1:]:
            value = lib.correlation(daily[first], daily[second])
            both = sum(held[first][index] and held[second][index] for index in range(len(calendar)))
            correlations[f"{first}|{second}"] = {"daily_pnl_correlation": None if value is None else round(value, 3), "days_both_in_position": both}
    return {
        "members": names,
        "calendar_days": len(calendar),
        "calendar_start": calendar[0],
        "calendar_end": calendar[-1],
        "trades_outside_calendar": outside,
        "total_by_member": {name: sum(daily[name]) for name in names},
        "total": sum(combined),
        "max_drawdown": lib.max_drawdown(combined),
        "worst_day": {"date": calendar[worst_day_index], "net": combined[worst_day_index], "by_member": {name: daily[name][worst_day_index] for name in names if daily[name][worst_day_index]}},
        "worst_5_day_window": lib.worst_window(combined, 5),
        "days_with_two_or_more_in_position": sum(value >= 2 for value in concurrent),
        "days_with_three_or_more_in_position": sum(value >= 3 for value in concurrent),
        "max_concurrent_positions": max(concurrent),
        "pairs": correlations,
    }


def trial_ledger(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"status": "missing", "path": str(path)}
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        tables = [row[0] for row in connection.execute("select name from sqlite_master where type='table' order by name")]
        summary: dict[str, Any] = {"status": "ok", "tables": {}}
        for table in tables:
            columns = [row[1] for row in connection.execute(f'pragma table_info("{table}")')]
            count = connection.execute(f'select count(*) from "{table}"').fetchone()[0]
            entry: dict[str, Any] = {"rows": count, "columns": columns}
            for column in ("family_id", "strategy_family", "family", "strategy_id", "engine_id", "status", "product"):
                if column in columns:
                    entry[f"by_{column}"] = dict(connection.execute(f'select coalesce("{column}", \'(null)\'), count(*) from "{table}" group by 1 order by 2 desc'))
            summary["tables"][table] = entry
        return summary
    finally:
        connection.close()


def main() -> int:
    repo, output = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
    ledger = Path(sys.argv[3]) if len(sys.argv) > 3 else repo / "workspace/data/trials/research-trials.sqlite3"
    os.chdir(repo)
    bt = load_backtest(repo)
    rng = random.Random(SEED)
    results: dict[str, Any] = {"seed": SEED, "draws": DRAWS, "C1": {}, "C3": {}, "C4": {}}

    runs: dict[str, dict[str, Any]] = {}
    for name, subject in SUBJECTS.items():
        run = run_frozen(bt, repo, subject)
        if run["status"] != "ok":
            results["C1"][name] = {"reproduced": False, "error": run["error"]}
            continue
        metrics = run["artifact"]["result"]["metrics"]
        got = (metrics["round_trips"], metrics["net_pnl_points"])
        results["C1"][name] = {"run_id": run["run_id"], "round_trips": got[0], "net": got[1], "recorded": list(subject["recorded"]), "reproduced": got == subject["recorded"]}
        if got == subject["recorded"]:
            runs[name] = run

    first, last = date(2024, 7, 29), date(2026, 10, 28)
    day_list, _ = bt.load_minute_market("TMF", first, last, source="finmind-tick")
    night_list, _ = bt.load_minute_market("TMF", first, last, session="night", source="finmind-tick")
    days = {item["date"]: item["bars"] for item in day_list}
    nights = {item["date"]: item["bars"] for item in night_list}
    results["minute_data"] = {"day_sessions": len(days), "night_sessions": len(nights), "source": "finmind-tick"}

    reference_rows = None
    infos: dict[str, dict[str, Any]] = {}
    for name in ("B1", "T1", "E1"):
        if name in runs:
            infos[name] = multiday_pool(bt, name, SUBJECTS[name], runs[name])
            reference_rows = reference_rows or infos[name]["rows"]
    for name in ("S3", "D1"):
        if name in runs:
            infos[name] = intraday_pool(SUBJECTS[name], runs[name], days)
    down = down_months(reference_rows) if reference_rows else set()
    results["down_months"] = sorted(down)

    for name, info in infos.items():
        if info["mismatches"]:
            results["C3"][name] = {"status": "stopped_reproduce_first_failed", "mismatches": info["mismatches"]}
            continue
        nets = [trade["net_pnl_points"] for trade in info["actual"]]
        results["C3"][name] = {"status": "ok", **control(nets, list(info["pool"].values()), rng), **split_by_month(info["actual"], down)}

    for name in ("B1", "T1", "E1"):
        if name in infos and not infos[name]["mismatches"]:
            results["C4"][name] = {
                "later_check_close": summarize_bot(bot_multiday(name, SUBJECTS[name], infos[name], days, nights, "close")),
                "later_check_open": summarize_bot(bot_multiday(name, SUBJECTS[name], infos[name], days, nights, "open")),
            }
    for name in ("S3", "D1"):
        if name in infos and not infos[name]["mismatches"]:
            results["C4"][name] = {"later_check_close": summarize_bot(bot_intraday(SUBJECTS[name], infos[name], days))}

    full_calendar = [row["date"].isoformat() for row in reference_rows] if reference_rows else []
    night = night_study(bt, repo, nights, full_calendar, rng)
    night_actual = night.pop("actual", None)
    results["NIGHT"] = night
    if night_actual is not None and isinstance(night.get("control"), dict):
        night["control"].update(split_by_month(night_actual, down))

    if reference_rows:
        calendar = [day for day in full_calendar if "2024-07-30" <= day <= "2026-10-28"]
        books: dict[str, list[dict[str, Any]]] = {}
        for name, info in infos.items():
            overnight = SUBJECTS[name]["kind"] != "intraday"
            books[name] = [{"entry_date": t["entry_date"], "exit_date": t["exit_date"], "net_pnl_points": t["net_pnl_points"], "overnight": overnight} for t in info["actual"]]
        results["C2"] = {"core_five": portfolio(calendar, books)}
        if night_actual is not None:
            books_with_night = dict(books)
            books_with_night["NIGHT"] = [{"entry_date": t["entry_date"], "exit_date": t["entry_date"], "net_pnl_points": t["net_pnl_points"], "overnight": False} for t in night_actual]
            results["C2"]["with_night"] = portfolio(calendar, books_with_night)
        m0_members = {name: books[name] for name in ("E1", "B1", "T1", "D1") if name in books}
        if len(m0_members) == 4:
            results["C2"]["e1_b1_t1_d1"] = portfolio(calendar, m0_members)

    results["C5"] = trial_ledger(ledger)
    output.write_text(json.dumps(results, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("written", output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
