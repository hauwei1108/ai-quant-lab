"""One read-only market-data session shared over a Unix socket.

Every Market CLI call opens its own Shioaji login. The broker allows one
person five connections and 1000 logins a day, a quota shared with everything
else the Owner runs, so the strategy bots ask this service instead of the CLI.
It keeps one production market-data session, logs out when nobody asks,
counts its logins against a daily limit kept on disk, and answers only the
fixed read-only requests the Market Tool hands it. It never queries an account
and never sends an order.

The day's opening window is not a broker query. At 09:01 the broker's same-day
minute bars did not come back within 30 seconds on any trading day from
2026-11-12 to 11-18, and its own usage rules ask for subscriptions, not
historical queries, during the session. A bot asks before the open for the
window to be watched; the service then subscribes to that contract's trades on
the session it already holds, builds the minute bars from them as they arrive,
and answers the window from those bars. A window that was not watched from
before the open, or whose stream broke, is refused: it is never filled in from
anything else (workspace/decisions/2026-11-18-opening-window-from-ticks.md).

The SDK, the Tool's envelopes and its commands stay in ``market.py``; this
module owns the session lifetime, the login limit, the request shape and the
socket, and is tested without the SDK.
"""

from __future__ import annotations

import contextlib
import faulthandler
import json
import os
import re
import signal
import stat
import socketserver
import hashlib
import math
import sys
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterator
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")
SCHEMA_VERSION = 1
MAX_REQUEST_BYTES = 4096
CLIENT_TIMEOUT_SECONDS = 5.0
# A failed login is not retried at once: 30 s, then doubling up to ten minutes.
BACKOFF_FIRST_SECONDS = 30.0
BACKOFF_LONGEST_SECONDS = 600.0
# The broker can answer a dead or throttled session with nothing instead of an
# error. After this many empty answers in a row the session is dropped, so the
# next request logs in afresh (after the pause above).
EMPTY_ANSWERS_BEFORE_NEW_SESSION = 3
EMPTY_ANSWER_CODES = frozenset({"quote_unavailable"})
# The process ends itself once a day at this Taipei hour, after the night
# session's close (05:00) and before the day session's open (08:45), and its
# supervisor starts a fresh one. Nothing the SDK keeps (its memory, its log
# file) then grows without bound, and no bot is waiting on a price at that hour.
DAILY_RESTART_HOUR = 6


class ServiceError(Exception):
    """A refusal the service decides itself, in the Tool's error shape."""

    def __init__(self, error_code: str, message: str, details: dict[str, Any] | None = None, exit_code: int = 4) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.details = details or {}
        self.exit_code = exit_code


_CODE = re.compile(r"[a-z][a-z0-9_]{1,63}")
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")


def error_code_of(exc: BaseException) -> str | None:
    """The exception's error code when it has the Tool's shape, otherwise None."""
    code = getattr(exc, "error_code", None)
    return code if isinstance(code, str) and _CODE.fullmatch(code) is not None else None


def taipei_now() -> datetime:
    return datetime.now(TAIPEI)


def taipei_today() -> date:
    return taipei_now().date()


def next_daily_restart(started: datetime) -> datetime:
    """The first daily restart hour strictly after the moment the process started."""
    due = started.astimezone(TAIPEI).replace(hour=DAILY_RESTART_HOUR, minute=0, second=0, microsecond=0)
    return due if due > started else due + timedelta(days=1)


def _log(event: str, **fields: Any) -> None:
    """One JSON line for the journal: an event name and bounded facts, never a request body or a secret."""
    print(json.dumps({"event": event, **fields}, ensure_ascii=False, separators=(",", ":")), file=sys.stderr, flush=True)


@contextlib.contextmanager
def hang_guard(seconds: float | None) -> Iterator[None]:
    """End the process when the block does not return in time.

    A broker call that never returns would hold every caller. The watchdog
    needs no cooperation from the stuck call: it writes where each thread is
    (file names and lines, no values) and exits, and the supervisor starts a
    fresh process. The login that process then needs is already counted.
    Not re-entrant: there is one watchdog per process.
    """
    if not seconds:
        yield
        return
    faulthandler.dump_traceback_later(seconds, exit=True, file=sys.stderr)
    try:
        yield
    finally:
        faulthandler.cancel_dump_traceback_later()


# The day session opens at 08:45; a minute bar is named by its end, so the
# first bar of the session is the one stamped 08:46 ([08:45, 08:46)).
SESSION_OPENS = "08:45"
# A window may be put under watch from 08:30 and must be by 08:44: a
# subscription made in the last minute before the open could miss the opening
# trade, and the window's first price is that trade.
WATCH_OPENS = "08:30"
WATCH_CLOSES = "08:44"
# Windows watched at once (one per product is all the strategies need), and
# how often a day a watch may be tried when the login or the lookup fails.
WATCH_LIMIT = 2
WATCH_ATTEMPTS_PER_DAY = 12
# The session is kept this long past the window's last bar, so the answer at
# one minute past it never needs a new login.
WATCH_HOLD_AFTER_SECONDS = 120.0
# The subscription must be live this long before the open: a login that took
# so long that the opening trade may already have gone by is not a watch.
WATCH_LIVE_BEFORE_OPEN_SECONDS = 30.0
# The contracts watched trade many times a second at the open. A stretch this
# long without a trade inside the window (from the open to the first trade,
# between two trades, from the last trade to the window's end) is taken as
# trades that never arrived, a reconnect the SDK did not report for one.
WATCH_LONGEST_GAP_SECONDS = 30.0
# A subscription is ended once a trade from after the window's end has shown
# that every trade of the window has been pushed, or this long after the end.
WATCH_RELEASE_AFTER_SECONDS = 60
WATCH_RELEASE_GRACE_SECONDS = 5.0


def _minute(day: date, value: str) -> datetime:
    return datetime.combine(day, datetime.strptime(value, "%H:%M").time(), tzinfo=TAIPEI)


class OpeningWindowCollector:
    """The opening minute bars of one contract, built from its trades as they arrive.

    ``add`` is called from the SDK's own thread for every trade pushed and must
    never raise. A trade belongs to the bar that ends at the next whole minute
    ([08:45:00, 08:46:00) is the bar stamped 08:46), the labelling of the
    broker's minute bars and of the history the research engines read. Trial
    matches before the open and trades from the window's last label on are not
    part of it. A value that cannot be a trade, or a stream reported broken
    before the window's end, makes the whole window unusable for the day.

    Trades are pushed in order, so the window is known to be whole only once a
    trade stamped at or after its end has arrived: until then one of its own
    may still be on the way, and a stream that died quietly looks the same as
    a quiet market. A window without that later trade, or with a stretch of
    WATCH_LONGEST_GAP_SECONDS without any trade, is refused.
    """

    def __init__(self, day: date, through: str) -> None:
        self.opens = _minute(day, SESSION_OPENS)
        self.closes = _minute(day, through)
        self._lock = threading.Lock()
        self._bars: dict[datetime, dict[str, Any]] = {}
        self._ticks = 0
        self._lost = ""
        self._latest = self.opens
        self._ended = False
        self._before_open = 0

    @property
    def ended(self) -> bool:
        """A trade from after the window's end has arrived: nothing of the window is still on the way."""
        with self._lock:
            return self._ended

    def add(self, when: datetime, price: Any, volume: Any, amount: Any = None, *, simulated: Any) -> None:
        try:
            with self._lock:
                if self._lost:
                    return
                if not isinstance(simulated, (bool, int)) or not isinstance(when, datetime):
                    self._lost = "tick_invalid"
                    return
                if simulated:
                    return
                at = when.replace(tzinfo=TAIPEI) if when.tzinfo is None else when.astimezone(TAIPEI)
                if at < self.opens:
                    self._before_open += at.date() == self.opens.date()
                    return
                traded, lots = float(price), float(volume)
                if not (math.isfinite(traded) and traded > 0 and math.isfinite(lots) and lots > 0 and lots.is_integer()):
                    self._lost = "tick_invalid"
                    return
                if at.date() != self.opens.date():
                    # A trade stamped another day cannot say that today's window is over.
                    self._lost = "tick_invalid"
                    return
                if self._ended:
                    # Pushed after a later trade: the window answered without it would be wrong.
                    if at < self.closes:
                        self._lost = "trade_out_of_order"
                    return
                if (min(at, self.closes) - self._latest).total_seconds() > WATCH_LONGEST_GAP_SECONDS:
                    self._lost = "trade_gap"
                    return
                self._latest = max(self._latest, at)
                if at >= self.closes:
                    self._ended = True
                    return
                try:
                    value = float(amount)
                except (TypeError, ValueError):
                    value = float("nan")
                if not (math.isfinite(value) and value > 0):
                    value = traded * lots
                label = at.replace(second=0, microsecond=0) + timedelta(minutes=1)
                self._ticks += 1
                bar = self._bars.get(label)
                if bar is None:
                    self._bars[label] = {
                        "open": traded, "high": traded, "low": traded, "close": traded, "volume": lots, "amount": value,
                        "first": at, "last": at,
                    }
                    return
                bar["high"], bar["low"] = max(bar["high"], traded), min(bar["low"], traded)
                bar["volume"] += lots
                bar["amount"] += value
                # Trades arrive in order; one that does not still lands where its own time puts it.
                if at < bar["first"]:
                    bar["open"], bar["first"] = traded, at
                if at >= bar["last"]:
                    bar["close"], bar["last"] = traded, at
        except Exception:  # noqa: BLE001 - the SDK's thread must not see an error from here
            self._lost = "tick_invalid"

    def lose(self, reason: str, at: datetime) -> None:
        """The stream cannot be trusted from ``at`` on; it matters until the window is known to be whole."""
        with self._lock:
            if not self._lost and not self._ended:
                self._lost = reason if _CODE.fullmatch(reason) else "stream_lost"

    def lost(self) -> str:
        with self._lock:
            return self._lost

    def _expected(self) -> list[datetime]:
        first = self.opens + timedelta(minutes=1)
        return [first + timedelta(minutes=index) for index in range(int((self.closes - first).total_seconds() // 60) + 1)]

    def state(self, now: datetime) -> str:
        with self._lock:
            if self._lost:
                return "lost"
            if now.astimezone(TAIPEI) < self.closes:
                return "collecting"
            return "complete" if self._ended and all(label in self._bars for label in self._expected()) else "incomplete"

    def window(self, now: datetime) -> dict[str, Any]:
        """Every bar of the window, or the refusal that says why there is none."""
        if now.astimezone(TAIPEI) < self.closes + timedelta(minutes=1):
            raise ServiceError("opening_window_incomplete", "開盤區間最後一根一分鐘 K 棒尚未完成")
        with self._lock:
            lost, ticks, ended, before_open = self._lost, self._ticks, self._ended, self._before_open
            held = {label: dict(bar) for label, bar in self._bars.items()}
        if lost:
            raise ServiceError("opening_window_watch_lost", "開盤區間的逐筆成交中途不可信，今天不提供", {"reason": lost})
        if not ended:
            raise ServiceError("opening_window_end_not_seen", "還沒收到區間結束之後的成交，無法確認區間內的成交都到了")
        expected = self._expected()
        missing = [label.strftime("%H:%M") for label in expected if label not in held]
        if missing:
            raise ServiceError("opening_window_bar_missing", "開盤區間缺少一分鐘 K 棒", {"missing_bars": missing})
        bars = [
            {"timestamp": label.isoformat(), **{name: held[label][name] for name in ("open", "high", "low", "close", "volume", "amount")}}
            for label in expected
        ]
        return {
            "first_bar_at": bars[0]["timestamp"],
            "last_bar_at": bars[-1]["timestamp"],
            "bar_label": "minute_end",
            "bar_count": len(bars),
            "timestamp_normalization": "exchange_trade_time_minute_end",
            "bars_basis": "realtime_trades",
            "trade_count": ticks,
            # Pushes (trial matches) received before the open: evidence that the stream was live by then.
            "pushes_before_open": before_open,
            "bars": bars,
            "bars_sha256": hashlib.sha256(json.dumps(bars, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")).hexdigest(),
        }


def compare_opening_window(window: dict[str, Any], reference_bars: Any) -> dict[str, Any]:
    """Set the bars built from trades against the broker's own bars of the same minutes.

    ``reference_bars`` are the completed day session's bars, stamped by their
    start (the day-session evidence's ``*_bar_end`` normalisation). Only prices
    are compared: they are what a signal reads. ``signal_prices`` says whether
    the first bar's open and the last bar's close, the two a signal uses, agree.
    """
    reference: dict[str, dict[str, Any]] = {}
    for bar in reference_bars if isinstance(reference_bars, list) else []:
        if not isinstance(bar, dict) or not str(bar.get("timestamp_normalization", "")).endswith("_bar_end"):
            return {"result": "not_compared"}
        try:
            label = datetime.fromisoformat(str(bar.get("timestamp"))) + timedelta(minutes=1)
        except ValueError:
            return {"result": "not_compared"}
        reference[label.isoformat()] = bar
    bars = window["bars"]
    if any(bar["timestamp"] not in reference for bar in bars):
        return {"result": "not_compared"}

    def same(bar: dict[str, Any], field: str) -> bool:
        value = reference[bar["timestamp"]].get(field)
        return isinstance(value, (int, float)) and not isinstance(value, bool) and float(value) == float(bar[field])

    differing = sum(1 for bar in bars if not all(same(bar, field) for field in ("open", "high", "low", "close")))
    signal = same(bars[0], "open") and same(bars[-1], "close")
    return {"result": "match" if differing == 0 else "mismatch", "differing_bars": differing, "signal_prices": "match" if signal else "mismatch"}


class LoginBudget:
    """Logins per Taipei date, kept in one file so a restart cannot forget them."""

    def __init__(
        self,
        path: Path,
        limit: int,
        *,
        today: Callable[[], date] = taipei_today,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if limit < 1:
            raise ValueError("login limit must be positive")
        self.path = Path(path)
        self.limit = limit
        self._today = today
        self._clock = clock
        self._failures = 0
        self._retry_at = 0.0
        self._counted: tuple[str, int] = ("", 0)

    def used(self) -> int:
        """Logins already counted for today.

        The file is what a restart reads. A missing or unreadable file counts
        as none, but never as fewer than this process has itself counted.
        """
        day = self._today().isoformat()
        floor = self._counted[1] if self._counted[0] == day else 0
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return floor
        if not isinstance(value, dict) or value.get("date") != day:
            return floor
        count = value.get("count")
        return max(floor, count) if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else floor

    def admit(self) -> int:
        """Count one login before it is tried, or refuse it.

        The count is written first: a login that then crashes the process is
        still counted. A count that cannot be written is a refusal, because an
        uncounted login could repeat without bound.
        """
        wait = self._retry_at - self._clock()
        if wait > 0:
            raise ServiceError("market_login_backoff", "上次登入失敗，暫時不重試", {"retry_after_seconds": int(wait) + 1}, 6)
        used = self.used()
        if used >= self.limit:
            raise ServiceError("market_login_limit_reached", "今天的行情登入次數已達上限", {"limit": self.limit}, 5)
        staged = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            staged.write_text(json.dumps({"date": self._today().isoformat(), "count": used + 1}) + "\n", encoding="utf-8")
            os.replace(staged, self.path)
        except OSError as exc:
            raise ServiceError("market_login_count_unwritable", "無法記錄登入次數，不登入", {}, 3) from exc
        self._counted = (self._today().isoformat(), used + 1)
        return used + 1

    def failed(self) -> None:
        """A login failed or a session had to be dropped: wait longer before the next login."""
        self._failures += 1
        pause = min(BACKOFF_LONGEST_SECONDS, BACKOFF_FIRST_SECONDS * 2 ** (self._failures - 1))
        self._retry_at = self._clock() + pause

    def answered(self) -> None:
        """The broker answered a request: the next login, when needed, is not delayed."""
        self._failures = 0
        self._retry_at = 0.0

    def failures(self) -> int:
        """Failures in a row so far: what the next pause is counted from."""
        return self._failures

    def recount(self, failures: int) -> None:
        """Count that many failures in a row again. A pause that is running still runs."""
        self._failures = failures


class MarketSession:
    """The one session: opened when asked, closed when idle, old, failing or the day turns."""

    def __init__(
        self,
        factory: Callable[[], Any],
        budget: LoginBudget,
        *,
        keeps_session: Callable[[BaseException], bool],
        login_approved: bool = True,
        idle_seconds: float = 600.0,
        max_age_seconds: float = 8 * 3600.0,
        today: Callable[[], date] = taipei_today,
        clock: Callable[[], float] = time.monotonic,
        log: Callable[..., None] = _log,
    ) -> None:
        self._factory = factory
        self._budget = budget
        self._keeps_session = keeps_session
        # False while the Context does not record that the Owner's other
        # programs leave this service a broker connection: then nothing logs in.
        self.login_approved = login_approved is True
        self._idle_seconds = idle_seconds
        self._max_age_seconds = max_age_seconds
        self._today = today
        self._clock = clock
        self._log = log
        self._manager: Any = None
        self._value: Any = None
        self._opened_at = 0.0
        self._opened_day: date | None = None
        self._last_used = 0.0
        # Counts logins: something tied to one session (a subscription) knows by
        # this number whether the session it was made on is still the one open.
        self.generation = 0
        # Until this moment on the monotonic clock an idle or old session is
        # kept: a watched opening window needs every trade of its minutes.
        self._held_until = 0.0
        # Told, with the reason, whenever an open session ends.
        self.on_close: Callable[[str], None] | None = None

    @property
    def is_open(self) -> bool:
        return self._manager is not None

    def close(self, reason: str) -> None:
        manager, self._manager, self._value = self._manager, None, None
        if manager is None:
            return
        with contextlib.suppress(Exception):
            manager.__exit__(None, None, None)
        self._held_until = 0.0
        self._log("logout", reason=reason)
        if self.on_close is not None:
            with contextlib.suppress(Exception):
                self.on_close(reason)

    def hold(self, seconds: float) -> None:
        """Keep the open session at least this much longer, however idle or old it gets."""
        self._held_until = max(self._held_until, self._clock() + seconds)

    def drop(self, reason: str) -> None:
        """Close a session that stopped answering and delay the login that replaces it."""
        if self._manager is not None:
            self._budget.failed()
        self.close(reason)

    def expire(self) -> None:
        if self._manager is None:
            return
        now = self._clock()
        if now < self._held_until:
            return
        if now - self._last_used >= self._idle_seconds:
            self.close("idle")
        elif now - self._opened_at >= self._max_age_seconds:
            self.close("max_age")
        elif self._today() != self._opened_day:
            self.close("new_day")

    def _open(self) -> None:
        if not self.login_approved:
            raise ServiceError("market_login_not_approved", "Context 沒有記錄 Owner 確認的永豐連線數，行情服務不登入", {}, 5)
        count = self._budget.admit()
        try:
            manager = self._factory()
            value = manager.__enter__()
        except BaseException as exc:
            self._budget.failed()
            self._log("login_failed", logins_today=count, error=error_code_of(exc) or type(exc).__name__)
            raise
        self._manager, self._value = manager, value
        self._opened_at = self._last_used = self._clock()
        self._opened_day = self._today()
        self.generation += 1
        self._log("login", logins_today=count)

    @contextlib.contextmanager
    def acquire(self) -> Iterator[Any]:
        """Yield the live session, logging in only when there is none.

        Safe to enter again while already held. An error the Tool raised on
        purpose keeps the session; anything else, or a Tool error that names
        the data service itself, drops it so the next request logs in afresh.
        """
        self.expire()
        if self._manager is None:
            self._open()
        self._last_used = self._clock()
        try:
            yield self._value
        except BaseException as exc:
            if not self._keeps_session(exc):
                self.drop("request_failed")
            raise
        finally:
            self._last_used = self._clock()


_PRODUCTS = ("TX", "TMF")
# The requests that are one broker query each, run through the Tool's own command.
BROKER_QUERIES = frozenset({"quote", "session-evidence"})


def _is_month(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"20\d{2}(0[1-9]|1[0-2])", value) is not None


def _is_date(value: Any) -> bool:
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_minute(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value) is not None


# An opening window runs from 08:46 through 09:15 at the latest, the bounds of
# the Market Tool's own command (OPENING_WINDOW_FIRST_BAR,
# OPENING_WINDOW_LATEST_THROUGH in market.py).
OPENING_WINDOW_FIRST_THROUGH = "08:46"
OPENING_WINDOW_LATEST_THROUGH = "09:15"


def _is_opening_through(value: Any) -> bool:
    return _is_minute(value) and OPENING_WINDOW_FIRST_THROUGH <= value <= OPENING_WINDOW_LATEST_THROUGH


def _is_age(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 300


# Every request is exactly these fields; anything else is refused before the
# session is touched. The fourth one, the completed day session's minute bars
# of a near and a next contract, is the Owner's decision of 2026-11-17
# (workspace/decisions/2026-11-17-bot-data-sync.md); the fifth, putting an
# opening window under watch before the open, his decision of 2026-11-18
# (workspace/decisions/2026-11-18-opening-window-from-ticks.md); one more is
# his again.
_WINDOW_FIELDS: dict[str, Callable[[Any], bool]] = {
    "product": _PRODUCTS.__contains__, "delivery_month": _is_month, "date": _is_date, "through": _is_opening_through,
}
REQUEST_FIELDS: dict[str, dict[str, Callable[[Any], bool]]] = {
    "quote": {"product": _PRODUCTS.__contains__, "delivery_month": _is_month, "max_age_seconds": _is_age},
    "opening-window": _WINDOW_FIELDS,
    "opening-window-watch": _WINDOW_FIELDS,
    "session-evidence": {"product": _PRODUCTS.__contains__, "date": _is_date, "near_month": _is_month, "next_month": _is_month},
    "status": {},
}
# A quote asked again within this many seconds is answered from memory, so
# several bots ticking in the same second cost one broker query.
QUOTE_REUSE_SECONDS = 2.0
# The day session's bars exist once it has closed (13:45). They are read
# before the night session opens (15:00): one such request holds the single
# session for two whole-day kbars queries, up to a minute when the broker is
# slow, and from 15:00 the bots need it for prices.
SESSION_EVIDENCE_OPENS = "13:45"
SESSION_EVIDENCE_CLOSES = "14:55"
# One request is two kbars queries (near and next) and is not retried here: a
# failing one may be asked this many times a day, and all of them together this
# many, whatever product or months they name.
SESSION_EVIDENCE_ATTEMPTS_PER_DAY = 3
SESSION_EVIDENCE_ATTEMPTS_PER_DAY_ALL = 6


class MarketService:
    """Validate one request, answer it from the session, and never raise."""

    def __init__(
        self,
        session: MarketSession,
        budget: LoginBudget,
        handlers: dict[str, Callable[[dict[str, Any], Callable[[], Any]], tuple[dict[str, Any], int]]],
        *,
        watch: Callable[[dict[str, Any], Callable[[], Any], OpeningWindowCollector], dict[str, Any]],
        window_envelope: Callable[[dict[str, Any], dict[str, Any], dict[str, Any], datetime], dict[str, Any]],
        envelope: Callable[..., dict[str, Any]],
        tool_errors: tuple[type[BaseException], ...] = (),
        requests_per_minute: int = 30,
        guard_seconds: float | None = 120.0,
        today: Callable[[], date] = taipei_today,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = taipei_now,
        log: Callable[..., None] = _log,
        check_path: Path | None = None,
    ) -> None:
        if set(handlers) != BROKER_QUERIES:
            raise ValueError("handlers must cover exactly the service's broker queries")
        self._session = session
        self._budget = budget
        self._handlers = handlers
        # ``watch`` subscribes one contract's trades on the session and hands
        # them to the collector; it returns what the answer needs to name the
        # contract and a ``release`` that ends the subscription.
        # ``window_envelope`` wraps the finished bars as the Tool's answer.
        self._watch = watch
        self._window_envelope = window_envelope
        self._envelope = envelope
        # Only these (and the service's own refusals) are answered with their
        # code, message and details; anything else is an unexpected failure.
        self._tool_errors = (ServiceError, *tool_errors)
        self._requests_per_minute = requests_per_minute
        self.guard_seconds = guard_seconds
        self._today = today
        self._clock = clock
        self._now = now
        self._log = log
        self._started = clock()
        self._recent: deque[float] = deque()
        self._quotes: dict[str, tuple[float, dict[str, Any]]] = {}
        self._windows: dict[str, dict[str, Any]] = {}
        self._watches: dict[str, dict[str, Any]] = {}
        self._watch_attempts = 0
        # What the afternoon's comparison with the broker's own bars found. It
        # is kept in a file too, so a restart later that day still reports it.
        self._check_path = check_path
        session.on_close = self._session_closed
        self._sessions: dict[str, dict[str, Any]] = {}
        self._session_attempts: dict[str, int] = {}
        self._day = today()
        self._window_check: dict[str, Any] = self._load_window_check()
        self._empty_answers = 0
        self._served = 0
        self._failed = 0
        self._last_error = ""
        # Which request the last failure was and, when it said so, at which step.
        self._last_failure: dict[str, str] = {}

    def _session_closed(self, _reason: str) -> None:
        """The session ended: a window still being collected lost trades it cannot get back."""
        now = self._now()
        for held in self._watches.values():
            held["collector"].lose("session_closed", now)
            held["released"] = True

    def _release_finished_watches(self) -> None:
        """End the subscription of every window whose last bar is complete."""
        now = self._now()
        for held in self._watches.values():
            collector = held["collector"]
            # Not at the window's end itself: a trade of its last second may still be on the way.
            past = (now - collector.closes).total_seconds()
            # With the later trade a few seconds more, so one of the window pushed out of order is still seen.
            if held["released"] or not ((collector.ended and past >= WATCH_RELEASE_GRACE_SECONDS) or past >= WATCH_RELEASE_AFTER_SECONDS):
                continue
            held["released"] = True
            if self._session.is_open and self._session.generation == held["generation"]:
                with contextlib.suppress(Exception), hang_guard(self.guard_seconds):
                    held["info"]["release"]()

    def _watch_state(self) -> str:
        if not self._watches:
            return "none"
        states = {held["collector"].state(self._now()) for held in self._watches.values()}
        return next(state for state in ("lost", "incomplete", "collecting", "complete") if state in states)

    def tick(self) -> None:
        """Between requests: end finished subscriptions, let an idle or old session go and forget yesterday."""
        self._release_finished_watches()
        if self._session.is_open:
            with hang_guard(self.guard_seconds):
                self._session.expire()
        if self._today() != self._day:
            self._day = self._today()
            self._windows.clear()
            self._watches.clear()
            self._watch_attempts = 0
            self._window_check = {"result": "not_compared"}
            self._sessions.clear()
            self._session_attempts.clear()
            self._quotes.clear()

    def _error(self, command: str, code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._envelope(command, status="error", error={"code": code, "message": message, "details": details or {}})

    def _parse(self, raw: bytes) -> dict[str, Any]:
        if not raw.endswith(b"\n") or len(raw) > MAX_REQUEST_BYTES:
            raise ServiceError("request_invalid", "請求必須是一行不超過上限的 JSON", exit_code=2)
        try:
            request = json.loads(raw)
        except (UnicodeDecodeError, ValueError) as exc:
            raise ServiceError("request_invalid", "請求不是 JSON", exit_code=2) from exc
        if not isinstance(request, dict) or request.get("schema_version") != SCHEMA_VERSION or isinstance(request.get("schema_version"), bool):
            raise ServiceError("request_invalid", "請求的 schema_version 不支援", exit_code=2)
        command = request.get("command")
        fields = REQUEST_FIELDS.get(command) if isinstance(command, str) else None
        if fields is None:
            raise ServiceError("request_command_not_allowed", "行情服務不提供這個請求", exit_code=2)
        if set(request) != {"schema_version", "command", *fields}:
            raise ServiceError("request_invalid", "請求欄位與這個指令不符", exit_code=2)
        for name, accepts in fields.items():
            if not accepts(request[name]):
                raise ServiceError("request_invalid", "請求欄位的值無效", {"field": name}, 2)
        return request

    def _status(self) -> dict[str, Any]:
        return self._envelope(
            "serve-status",
            data={
                "session_open": self._session.is_open,
                "login_approved": self._session.login_approved,
                "logins_today": self._budget.used(),
                "daily_login_limit": self._budget.limit,
                "uptime_seconds": int(self._clock() - self._started),
                "requests_served": self._served,
                "requests_failed": self._failed,
                "last_error": self._last_error,
                "last_error_command": self._last_failure.get("command", ""),
                "last_error_stage": self._last_failure.get("failure_stage", ""),
                "last_error_exception": self._last_failure.get("exception_type", ""),
                # none, collecting, complete, incomplete or lost: today's watched opening windows.
                "opening_window_watch": self._watch_state(),
                # not_compared, match or mismatch: those bars against the broker's own, once the session has closed.
                "opening_window_check": self._window_check["result"],
                "opening_window_check_differing_bars": self._window_check.get("differing_bars", 0),
                "opening_window_check_signal_prices": self._window_check.get("signal_prices", ""),
                "read_only": True,
                "account_queries": False,
                "order_effect": "none",
            },
        )

    def _admit_broker_query(self) -> None:
        now = self._clock()
        while self._recent and now - self._recent[0] >= 60.0:
            self._recent.popleft()
        if len(self._recent) >= self._requests_per_minute:
            raise ServiceError("market_service_busy", "這一分鐘的行情請求已達上限", {"requests_per_minute": self._requests_per_minute}, 6)
        self._recent.append(now)

    def _answer(self, request: dict[str, Any]) -> dict[str, Any]:
        command = request["command"]
        if not self._session.login_approved:
            # Said before anything is counted; the session refuses the login itself too.
            raise ServiceError("market_login_not_approved", "Context 沒有記錄 Owner 確認的永豐連線數，行情服務不登入", {}, 5)
        key = json.dumps(request, sort_keys=True, separators=(",", ":"))
        if command == "quote":
            held = self._quotes.get(key)
            if held is not None and self._clock() - held[0] < QUOTE_REUSE_SECONDS:
                return held[1]
        if command in ("opening-window", "opening-window-watch"):
            if request["date"] != self._today().isoformat():
                raise ServiceError("opening_window_date_not_current", "開盤區間只接受當前台北交易日", exit_code=2)
            watched = json.dumps({name: request[name] for name in _WINDOW_FIELDS}, sort_keys=True, separators=(",", ":"))
            if command == "opening-window":
                return self._window(request, key, watched)
            return self._start_watch(request, watched)
        if command == "session-evidence":
            if request["date"] != self._today().isoformat():
                raise ServiceError("session_evidence_date_not_current", "日盤 K 棒只接受當前台北交易日", exit_code=2)
            if request["next_month"] <= request["near_month"]:
                raise ServiceError("request_invalid", "次月必須晚於近月", {"field": "next_month"}, 2)
            if key in self._sessions:
                return self._sessions[key]
            if not SESSION_EVIDENCE_OPENS <= self._now().astimezone(TAIPEI).strftime("%H:%M") < SESSION_EVIDENCE_CLOSES:
                raise ServiceError(
                    "session_evidence_window_closed",
                    "日盤 K 棒只在日盤收盤後、夜盤開盤前受理",
                    {"opens": SESSION_EVIDENCE_OPENS, "closes": SESSION_EVIDENCE_CLOSES},
                    6,
                )
            if self._session_attempts.get(key, 0) >= SESSION_EVIDENCE_ATTEMPTS_PER_DAY:
                raise ServiceError("session_evidence_attempts_exhausted", "今天這一份日盤 K 棒已問過上限次數", {"limit": SESSION_EVIDENCE_ATTEMPTS_PER_DAY}, 6)
            if sum(self._session_attempts.values()) >= SESSION_EVIDENCE_ATTEMPTS_PER_DAY_ALL:
                raise ServiceError(
                    "session_evidence_attempts_exhausted", "今天所有日盤 K 棒合計已問過上限次數", {"limit": SESSION_EVIDENCE_ATTEMPTS_PER_DAY_ALL}, 6
                )
        self._admit_broker_query()
        if command == "session-evidence":
            self._session_attempts[key] = self._session_attempts.get(key, 0) + 1
        failures = self._budget.failures()
        try:
            envelope, _ = self._handlers[command](request, self._session.acquire)
        except BaseException as exc:
            if error_code_of(exc) in EMPTY_ANSWER_CODES:
                self._empty_answers += 1
                if self._empty_answers >= EMPTY_ANSWERS_BEFORE_NEW_SESSION:
                    self._empty_answers = 0
                    self._session.drop("empty_answers")
            if command == "session-evidence":
                # This request comes a few times in an afternoon in which no bot
                # asks anything, so no answer in between clears the count of
                # failures. The pause its failure set still runs; the count is
                # put back, so the bots' own logins from the night open are
                # retried as they would be had it never come.
                self._budget.recount(failures)
            raise
        if not isinstance(envelope, dict) or envelope.get("status") not in ("ok", "stale"):
            raise ServiceError("market_service_response_invalid", "行情指令沒有回傳有效結果", exit_code=6)
        self._empty_answers = 0
        self._budget.answered()
        now = self._clock()
        if command == "quote":
            self._quotes = {name: held for name, held in self._quotes.items() if now - held[0] < QUOTE_REUSE_SECONDS}
            self._quotes[key] = (now, envelope)
        elif envelope["status"] == "ok":
            self._sessions[key] = envelope
            self._check_windows(request, envelope)
        return envelope

    def _window(self, request: dict[str, Any], key: str, watched: str) -> dict[str, Any]:
        """Answer an opening window from the bars built for it; the broker is not asked."""
        if key in self._windows:
            return self._windows[key]
        held = self._watches.get(watched)
        if held is None:
            raise ServiceError("opening_window_not_watched", "這個開盤區間今天沒有在開盤前預約", exit_code=4)
        now = self._now()
        envelope = self._window_envelope(request, held["info"], held["collector"].window(now), now)
        if not isinstance(envelope, dict) or envelope.get("status") != "ok":
            raise ServiceError("market_service_response_invalid", "行情指令沒有回傳有效結果", exit_code=6)
        self._windows[key] = envelope
        return envelope

    def _start_watch(self, request: dict[str, Any], watched: str) -> dict[str, Any]:
        """Subscribe the window's contract before the open; asked again, say it is already watched."""
        answer = self._envelope(
            "opening-window-watch",
            data={**{name: request[name] for name in _WINDOW_FIELDS}, "watching": True,
                  "read_only": True, "account_queries": False, "subscribe_trade": False, "order_effect": "none"},
        )
        if watched in self._watches:
            lost = self._watches[watched]["collector"].lost()
            if lost:
                # Said again every time: the opening trade cannot be had back, so it is not watched anew.
                raise ServiceError("opening_window_watch_lost", "開盤區間的逐筆成交中途不可信，今天不提供", {"reason": lost})
            return answer
        clock = self._now().astimezone(TAIPEI).strftime("%H:%M")
        if not WATCH_OPENS <= clock < WATCH_CLOSES:
            raise ServiceError(
                "opening_window_watch_closed", "開盤區間只在開盤前受理預約", {"opens": WATCH_OPENS, "closes": WATCH_CLOSES}, 6
            )
        same_contract = any(
            (asked["product"], asked["delivery_month"]) == (request["product"], request["delivery_month"])
            for asked in map(json.loads, self._watches)
        )
        if same_contract or len(self._watches) >= WATCH_LIMIT:
            # One window a contract: the SDK pushes a contract's trades to one place.
            raise ServiceError("opening_window_watch_limit", "今天預約的開盤區間已達上限", {"limit": WATCH_LIMIT}, 6)
        if self._watch_attempts >= WATCH_ATTEMPTS_PER_DAY:
            raise ServiceError("opening_window_watch_attempts_exhausted", "今天預約開盤區間已試過上限次數", {"limit": WATCH_ATTEMPTS_PER_DAY}, 6)
        self._admit_broker_query()
        self._watch_attempts += 1
        collector = OpeningWindowCollector(date.fromisoformat(request["date"]), request["through"])
        info = self._watch(request, self._session.acquire, collector)
        if not isinstance(info, dict) or not callable(info.get("release")) or not self._session.is_open:
            raise ServiceError("market_service_response_invalid", "行情指令沒有回傳有效結果", exit_code=6)
        self._budget.answered()
        if (collector.opens - self._now()).total_seconds() < WATCH_LIVE_BEFORE_OPEN_SECONDS:
            # The login or the lookup took so long that the opening trade may have gone by.
            with contextlib.suppress(Exception):
                info["release"]()
            raise ServiceError("opening_window_watch_late", "訂閱來不及在開盤前完成，今天不提供這個開盤區間", exit_code=6)
        self._watches[watched] = {"collector": collector, "info": info, "generation": self._session.generation, "released": False}
        self._session.hold(max(0.0, (collector.closes - self._now()).total_seconds()) + WATCH_HOLD_AFTER_SECONDS)
        return answer

    def _load_window_check(self) -> dict[str, Any]:
        """Today's comparison as an earlier run of the service wrote it, or none."""
        if self._check_path is None:
            return {"result": "not_compared"}
        try:
            # Only a small regular file the service wrote itself; anything else is no result.
            descriptor = os.open(self._check_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
            with os.fdopen(descriptor, "rb") as handle:
                if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    return {"result": "not_compared"}
                saved = json.loads(handle.read(1024).decode("utf-8"))
        except Exception:  # noqa: BLE001 - a file that cannot be read is no result, never a failed start
            return {"result": "not_compared"}
        if not isinstance(saved, dict) or saved.get("date") != self._day.isoformat():
            return {"result": "not_compared"}
        result, bars, prices = saved.get("result"), saved.get("differing_bars"), saved.get("signal_prices")
        if (
            result not in ("match", "mismatch")
            or isinstance(bars, bool)
            or not isinstance(bars, int)
            or not 0 <= bars <= 30
            or prices not in ("match", "mismatch")
        ):
            return {"result": "not_compared"}
        return {"result": result, "differing_bars": bars, "signal_prices": prices}

    def _save_window_check(self) -> None:
        if self._check_path is None or self._window_check["result"] == "not_compared":
            return
        staged = self._check_path.with_name(self._check_path.name + ".tmp")
        try:
            staged.write_text(json.dumps({"date": self._day.isoformat(), **self._window_check}, separators=(",", ":")) + "\n", encoding="utf-8")
            os.replace(staged, self._check_path)
        except OSError:
            # An older result left in the file would be reported after a restart
            # in place of this one: remove it, so a restart says not_compared.
            for leftover in (staged, self._check_path):
                with contextlib.suppress(OSError):
                    leftover.unlink()
            self._log("opening_window_check_unsaved")

    def _check_windows(self, request: dict[str, Any], evidence: dict[str, Any]) -> None:
        """The day session's own bars have arrived: compare the watched windows of that product with them."""
        data = evidence.get("data")
        contracts = data.get("contracts") if isinstance(data, dict) else None
        now = self._now()
        for watched, held in self._watches.items():
            asked = json.loads(watched)
            if asked["product"] != request["product"]:
                continue
            row = next(
                (item for item in contracts or [] if isinstance(item, dict) and item.get("delivery_month") == asked["delivery_month"]), None
            )
            if row is None:
                continue
            try:
                window = held["collector"].window(now)
            except ServiceError:
                continue
            try:
                found = compare_opening_window(window, row.get("bars"))
            except Exception:  # noqa: BLE001 - a comparison never fails the request that brought the bars
                found = {"result": "not_compared"}
            # One mismatch is not hidden by another window that agrees.
            if self._window_check["result"] != "mismatch":
                self._window_check = found if found["result"] != "not_compared" or self._window_check["result"] == "not_compared" else self._window_check
            self._log("opening_window_check", **{name: value for name, value in found.items()})
            self._save_window_check()

    def handle(self, raw: bytes) -> bytes:
        """One request line in, one response line out."""
        command = "serve"
        try:
            request = self._parse(raw)
            command = request["command"]
            if command == "status":
                envelope = self._status()
            else:
                with hang_guard(self.guard_seconds):
                    envelope = self._answer(request)
                self._served += 1
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            code = error_code_of(exc) if isinstance(exc, self._tool_errors) else None
            self._last_error = code or "internal_error"
            self._failed += 1
            details = getattr(exc, "details", None) if code is not None else {"exception_type": type(exc).__name__}
            details = details if isinstance(details, dict) else {}
            # Where it failed, when the failure says so: a step name and a class
            # name, each one word. Never a message, a request or a price.
            where = {name: details[name] for name in ("failure_stage", "exception_type") if isinstance(details.get(name), str) and _WORD.fullmatch(details[name])}
            self._last_failure = {"command": command, **where}
            self._log("request_failed", command=command, error=self._last_error, **where)
            if code is not None:
                envelope = self._error(command, code, str(getattr(exc, "message", "") or "行情請求失敗"), details)
            else:
                envelope = self._error(command, "internal_error", "行情服務發生未預期錯誤", details)
        return json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"


class _Handler(socketserver.StreamRequestHandler):
    timeout = CLIENT_TIMEOUT_SECONDS

    def handle(self) -> None:
        try:
            raw = self.rfile.readline(MAX_REQUEST_BYTES + 1)
        except OSError:
            return
        if not raw:
            return
        with contextlib.suppress(OSError):
            self.wfile.write(self.server.service.handle(raw))  # type: ignore[attr-defined]


if hasattr(socketserver, "UnixStreamServer"):

    class _Server(socketserver.UnixStreamServer):
        allow_reuse_address = True
        timeout = 1.0
        # One request is answered at a time; the rest wait here. A full queue
        # refuses a caller at once, so it is far larger than the bot count.
        request_queue_size = 64

else:  # pragma: no cover - the service runs only on Linux

    class _Server:  # type: ignore[no-redef]
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError("Unix domain sockets are unavailable")


def serve(
    service: MarketService,
    session: MarketSession,
    socket_path: Path,
    *,
    socket_gid: int | None = None,
    watched_link: Path | None = None,
    started_from: Path | None = None,
    should_stop: Callable[[], bool] | None = None,
    now: Callable[[], datetime] = taipei_now,
    log: Callable[..., None] = _log,
) -> str:
    """Answer requests until told to stop; returns why it stopped.

    ``watched_link`` is the release symlink this process was started from and
    ``started_from`` the release directory its code runs from (when not given:
    where the link points now). When the link points somewhere else the code
    on disk has been replaced, so the service ends and its supervisor starts
    the new one; a link that already moved while this process was starting is
    seen at once. It also ends at the next daily restart hour. Either way the
    request in hand is answered first and the session is logged out on the way.
    """
    stopping: list[str] = []
    previous = None
    if should_stop is None:
        previous = signal.signal(signal.SIGTERM, lambda *_: stopping.append("terminated"))
    baseline = os.path.realpath(started_from if started_from is not None else watched_link) if watched_link is not None else None
    restart_due = next_daily_restart(now())
    socket_path = Path(socket_path)
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(FileNotFoundError):
        socket_path.unlink()
    try:
        with _Server(str(socket_path), _Handler) as server:
            server.service = service  # type: ignore[attr-defined]
            os.chmod(socket_path, 0o660)
            if socket_gid is not None:
                os.chown(socket_path, -1, socket_gid)
            # Said once at the start, so the journal shows whether this process may log in at all.
            log("listening", login_approved=session.login_approved)
            while True:
                if stopping:
                    return stopping[0]
                if should_stop is not None and should_stop():
                    return "stopped"
                if baseline is not None and os.path.realpath(watched_link) != baseline:
                    return "release_changed"
                if now() >= restart_due:
                    return "daily_restart"
                server.handle_request()
                service.tick()
    finally:
        with hang_guard(service.guard_seconds):
            session.close("shutdown")
        with contextlib.suppress(OSError):
            socket_path.unlink()
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)
