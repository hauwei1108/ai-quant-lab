#!/usr/bin/env python3
"""Bot CLI：一個策略一個 bot 的 dry run。

只做本機模擬：讀行情（唯讀）、照策略判斷、在自己的帳本記模擬成交。
沒有任何送單、查帳或 Live 能力。
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.bot.lib.book import Book  # noqa: E402
from tools.bot.lib.calendar import TradingCalendar  # noqa: E402
from tools.bot.lib.config import BotConfig, ConfigError, load_config  # noqa: E402
from tools.bot.lib.engine import Engine  # noqa: E402
from tools.bot.lib.market import ServiceMarket  # noqa: E402
from tools.bot.lib.strategies import load_strategy  # noqa: E402

TOOL_NAME = "bot"
TAIPEI = ZoneInfo("Asia/Taipei")
SAFETY = {"simulated": True, "broker_order_created": False, "account_queries": False, "order_effect": "none", "live_effect": "none"}


class CliError(Exception):
    def __init__(self, exit_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.exit_code, self.code, self.message = exit_code, code, message


def envelope(command: str, *, status: str = "ok", data: dict[str, Any] | None = None, error: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "schema_version": "1",
        "tool": TOOL_NAME,
        "command": command,
        "run_id": uuid.uuid4().hex,
        "timestamp": datetime.now(TAIPEI).isoformat(),
        "status": status,
        "data": data or {},
        "error": error,
    }


def parse_now(value: str | None) -> datetime:
    if not value:
        return datetime.now(TAIPEI)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise CliError(2, "now_invalid", "--now 必須是 ISO 時間") from exc
    return parsed.astimezone(TAIPEI) if parsed.tzinfo else parsed.replace(tzinfo=TAIPEI)


def build_engine(config: BotConfig, state_dir: Path, *, dry_run: bool, clock: Callable[[], datetime] | None = None) -> tuple[Engine, Book]:
    calendar = TradingCalendar(ROOT / "rules" / "calendars")
    strategy = load_strategy(config, calendar)
    book = Book(state_dir / "book.sqlite", dry_run=dry_run)
    return Engine(config, book, ServiceMarket(), strategy, calendar, state_dir, clock=clock), book


HEARTBEAT = "heartbeat.json"
# 常駐的 bot 每分鐘寫一次心跳；超過這麼久沒寫就當作沒在跑。
HEARTBEAT_ALIVE_SECONDS = 180


def write_heartbeat(state_dir: Path, at: datetime, action: str, reason: str) -> None:
    """心跳只是給 status 看 bot 還活著，寫不進去不影響交易判斷。"""
    try:
        staged = state_dir / (HEARTBEAT + ".tmp")
        staged.write_text(json.dumps({"at": at.isoformat(), "action": action, "reason": reason}, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(staged, state_dir / HEARTBEAT)
    except OSError:
        pass


def read_heartbeat(state_dir: Path, now: datetime) -> dict[str, Any]:
    try:
        raw = json.loads((state_dir / HEARTBEAT).read_text(encoding="utf-8"))
        at = datetime.fromisoformat(raw["at"])
        age = int((now - at).total_seconds())
    except (OSError, ValueError, KeyError, TypeError):
        return {"running": False, "last_tick_at": None}
    return {
        "running": 0 <= age <= HEARTBEAT_ALIVE_SECONDS,
        "last_tick_at": raw["at"],
        "last_tick_age_seconds": age,
        "last_tick": {"action": raw.get("action"), "reason": raw.get("reason")},
    }


def exit_summary(event: dict[str, Any]) -> dict[str, Any]:
    """一筆出場：進出場價、停損價、是哪一個條件看到停損，以及出場那一刻的報價。

    出場比停損價差很多時，靠這些分得出是行情真的跳過去，還是報價本身有問題。
    """
    payload = event["payload"]
    quote = payload.get("quote") if isinstance(payload.get("quote"), dict) else {}
    return {
        "at": event["at"],
        "trading_date": event["trading_date"],
        "reason": payload.get("reason"),
        "stop_seen_by": payload.get("stop_seen_by"),
        "entry_at": payload.get("entry_at"),
        "entry_price": payload.get("entry_price"),
        "stop_price": payload.get("stop_price"),
        "fill_price": payload.get("fill_price"),
        "points": payload.get("points"),
        "pnl_twd": payload.get("pnl_twd"),
        "quote": {name: quote.get(name) for name in ("last", "bid", "ask", "high", "low", "observed_at")},
    }


def summarize(config_name: str | None, state_dir: Path) -> dict[str, Any]:
    path = state_dir / "book.sqlite"
    heartbeat = read_heartbeat(state_dir, datetime.now(TAIPEI))
    if not path.exists():
        return {"name": config_name or state_dir.name, "book": "missing", "trades": 0, "pnl_twd": 0, "position": None, "stopped": (state_dir / "STOP").exists(), **heartbeat}
    book = Book(path, dry_run=True)
    try:
        trades = book.trades()
        stops = [trade for trade in trades if trade["payload"].get("reason") == "protective_stop"]
        position = book.position()
        judgments = book.events(kind="judgment", limit=5)
        skips = book.events(kind="skip", limit=1)
        errors = book.events(kind="error", limit=1)
        latest = book.events(limit=1)
        return {
            "name": config_name or state_dir.name,
            "book": "ok",
            "trades": len(trades),
            "wins": sum(1 for trade in trades if trade["payload"]["pnl_twd"] > 0),
            "pnl_twd": sum(trade["payload"]["pnl_twd"] for trade in trades),
            "position": None
            if position is None
            else {"side": position.side, "contract": position.contract, "entry_price": position.entry_price, "stop_price": position.stop_price, "entry_at": position.entry_at},
            "recent_judgments": [{"trading_date": item["trading_date"], "entered": item["payload"].get("entered"), "reason": item["payload"].get("reason")} for item in judgments],
            # 最近一次「行情讀不到」是什麼時候、什麼原因。
            "last_skip": {"at": skips[-1]["at"], "reason": skips[-1]["payload"].get("reason")} if skips else None,
            # 最近一次 tick 出錯（那一分鐘沒有看停損）是什麼時候、什麼例外。
            "last_error": {"at": errors[-1]["at"], "exception_type": errors[-1]["payload"].get("exception_type")} if errors else None,
            "last_exit": exit_summary(trades[-1]) if trades else None,
            # 最近一筆停損出場：之後又有別筆出場，停損那筆的價格與報價也還看得到。
            "last_stop_exit": exit_summary(stops[-1]) if stops else None,
            "last_event_at": latest[-1]["at"] if latest else None,
            "stopped": (state_dir / "STOP").exists(),
            **heartbeat,
        }
    finally:
        book.close()


def command_tick(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    config = load_config(args.config)
    now = parse_now(args.now)
    # 指定 --now 是重播：整個 tick 都活在那個時間，不混進現在的時鐘。
    engine, book = build_engine(config, Path(args.state_dir), dry_run=args.dry_run, clock=(lambda: now) if args.now else None)
    try:
        result = engine.tick(now)
        return envelope("tick", data={"name": config.name, "dry_run": args.dry_run, "result": result.as_dict(), "would_record": book.pending, **SAFETY}), 0
    finally:
        book.close()


def command_run(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    """常駐：每分鐘第 5 秒跑一次 tick。任何錯誤都記下來，下一分鐘照常跑。"""
    config = load_config(args.config)
    state_dir = Path(args.state_dir)
    # 在容器裡 bot 是 1 號行程，沒裝處理器的 SIGTERM 會被忽略；裝了才能在
    # `docker stop` 時跑完手上這個 tick 就結束。
    stopping = threading.Event()
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    ticks = 0
    while not stopping.is_set() and (args.max_ticks is None or ticks < args.max_ticks):
        now = datetime.now(TAIPEI)
        engine, book = None, None
        action, reason = "error", ""
        try:
            engine, book = build_engine(config, state_dir, dry_run=False)
            result = engine.tick(now)
            action, reason = result.action, result.reason
            if result.action not in ("idle", "holding"):
                print(json.dumps({"at": now.isoformat(), "name": config.name, **result.as_dict()}, ensure_ascii=False), flush=True)
        except Exception as exc:  # noqa: BLE001 - 一個 tick 出錯不能讓 bot 停下來
            reason = type(exc).__name__
            print(json.dumps({"at": now.isoformat(), "name": config.name, "action": "error", "reason": reason}, ensure_ascii=False), flush=True)
            try:
                if book is not None:
                    book.append(now, now.date().isoformat(), "error", {"exception_type": reason})
            except Exception:  # noqa: BLE001
                pass
        finally:
            if book is not None:
                book.close()
        write_heartbeat(state_dir, now, action, reason)
        ticks += 1
        if args.max_ticks is not None and ticks >= args.max_ticks:
            break
        upcoming = (datetime.now(TAIPEI) + timedelta(minutes=1)).replace(second=5, microsecond=0)
        stopping.wait(max(1.0, (upcoming - datetime.now(TAIPEI)).total_seconds()))
    return envelope("run", data={"name": config.name, "ticks": ticks, "stopped_by_signal": stopping.is_set(), **SAFETY}), 0


def command_status(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    return envelope("status", data={**summarize(None, Path(args.state_dir)), **SAFETY}), 0


def command_summary(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    root = Path(args.state_root)
    bots = [summarize(None, child) for child in sorted(root.iterdir()) if child.is_dir()] if root.is_dir() else []
    return envelope(
        "summary",
        data={
            "bots": bots,
            "total_trades": sum(item["trades"] for item in bots),
            # 各 bot 各自記帳再相加；不是同一個期貨帳戶的損益（真帳戶多空會互抵）。
            "total_pnl_twd_sum_of_bots": sum(item["pnl_twd"] for item in bots),
            **SAFETY,
        },
    ), 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bot", description="一個策略一個 bot 的 dry run（本機模擬成交）")
    commands = parser.add_subparsers(dest="command", required=True)
    tick = commands.add_parser("tick", help="跑一次判斷")
    tick.add_argument("--config", required=True)
    tick.add_argument("--state-dir", required=True)
    tick.add_argument("--now")
    tick.add_argument("--dry-run", action="store_true", help="只回報會做什麼，不寫帳本")
    tick.set_defaults(handler=command_tick)
    run = commands.add_parser("run", help="常駐，每分鐘跑一次")
    run.add_argument("--config", required=True)
    run.add_argument("--state-dir", required=True)
    run.add_argument("--max-ticks", type=int)
    run.set_defaults(handler=command_run)
    status = commands.add_parser("status", help="一個 bot 的現況")
    status.add_argument("--state-dir", required=True)
    status.set_defaults(handler=command_status)
    summary = commands.add_parser("summary", help="所有 bot 的總表")
    summary.add_argument("--state-root", required=True)
    summary.set_defaults(handler=command_summary)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result, code = args.handler(args)
    except (CliError, ConfigError) as exc:
        exit_code = getattr(exc, "exit_code", 2)
        result, code = envelope(args.command, status="error", error={"code": exc.code, "message": exc.message}), exit_code
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
