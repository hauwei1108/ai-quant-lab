"""One read-only market-data session shared over a Unix socket.

Every Market CLI call opens its own Shioaji login. The broker allows one
person five connections and 1000 logins a day, a quota shared with everything
else the Owner runs, so the strategy bots ask this service instead of the CLI.
It keeps one production market-data session, logs out when nobody asks,
counts its logins against a daily limit kept on disk, and answers only the
fixed read-only requests the Market Tool hands it. It never queries an account
and never sends an order.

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
import socketserver
import sys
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

    @property
    def is_open(self) -> bool:
        return self._manager is not None

    def close(self, reason: str) -> None:
        manager, self._manager, self._value = self._manager, None, None
        if manager is None:
            return
        with contextlib.suppress(Exception):
            manager.__exit__(None, None, None)
        self._log("logout", reason=reason)

    def drop(self, reason: str) -> None:
        """Close a session that stopped answering and delay the login that replaces it."""
        if self._manager is not None:
            self._budget.failed()
        self.close(reason)

    def expire(self) -> None:
        if self._manager is None:
            return
        now = self._clock()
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


# The Market Tool reads an opening window from 08:46 through 09:15 at the
# latest (OPENING_WINDOW_FIRST_BAR, OPENING_WINDOW_LATEST_THROUGH in market.py).
# The command only finds out after its kbars query, so the service refuses any
# other end here, before the broker is asked.
OPENING_WINDOW_FIRST_THROUGH = "08:46"
OPENING_WINDOW_LATEST_THROUGH = "09:15"


def _is_opening_through(value: Any) -> bool:
    return _is_minute(value) and OPENING_WINDOW_FIRST_THROUGH <= value <= OPENING_WINDOW_LATEST_THROUGH


def _is_age(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 300


# Every request is exactly these fields; anything else is refused before the
# session is touched. The fourth one, the completed day session's minute bars
# of a near and a next contract, is the Owner's decision of 2026-11-17
# (workspace/decisions/2026-11-17-bot-data-sync.md); one more is his again.
REQUEST_FIELDS: dict[str, dict[str, Callable[[Any], bool]]] = {
    "quote": {"product": _PRODUCTS.__contains__, "delivery_month": _is_month, "max_age_seconds": _is_age},
    "opening-window": {"product": _PRODUCTS.__contains__, "delivery_month": _is_month, "date": _is_date, "through": _is_opening_through},
    "session-evidence": {"product": _PRODUCTS.__contains__, "date": _is_date, "near_month": _is_month, "next_month": _is_month},
    "status": {},
}
# A quote asked again within this many seconds is answered from memory, so
# several bots ticking in the same second cost one broker query.
QUOTE_REUSE_SECONDS = 2.0
# One opening window is one kbars query when it works; a failing one may be
# asked this many times a day before the service stops asking the broker.
WINDOW_ATTEMPTS_PER_DAY = 6
# All opening windows together, whatever month or end they name: the broker
# counts kbars queries per person and day (270 during the session), a quota
# Paper's own opening window and the Owner's other programs draw on too.
WINDOW_ATTEMPTS_PER_DAY_ALL = 12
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
        envelope: Callable[..., dict[str, Any]],
        tool_errors: tuple[type[BaseException], ...] = (),
        requests_per_minute: int = 30,
        guard_seconds: float | None = 120.0,
        today: Callable[[], date] = taipei_today,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = taipei_now,
        log: Callable[..., None] = _log,
    ) -> None:
        if set(handlers) != set(REQUEST_FIELDS) - {"status"}:
            raise ValueError("handlers must cover exactly the service's broker requests")
        self._session = session
        self._budget = budget
        self._handlers = handlers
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
        self._window_attempts: dict[str, int] = {}
        self._sessions: dict[str, dict[str, Any]] = {}
        self._session_attempts: dict[str, int] = {}
        self._day = today()
        self._empty_answers = 0
        self._served = 0
        self._failed = 0
        self._last_error = ""
        # Which request the last failure was and, when it said so, at which step.
        self._last_failure: dict[str, str] = {}

    def tick(self) -> None:
        """Between requests: let an idle or old session go and forget yesterday."""
        if self._session.is_open:
            with hang_guard(self.guard_seconds):
                self._session.expire()
        if self._today() != self._day:
            self._day = self._today()
            self._windows.clear()
            self._window_attempts.clear()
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
        if command == "opening-window":
            if request["date"] != self._today().isoformat():
                raise ServiceError("opening_window_date_not_current", "開盤區間只接受當前台北交易日", exit_code=2)
            if key in self._windows:
                return self._windows[key]
            if self._window_attempts.get(key, 0) >= WINDOW_ATTEMPTS_PER_DAY:
                raise ServiceError("opening_window_attempts_exhausted", "今天這個開盤區間已問過上限次數", {"limit": WINDOW_ATTEMPTS_PER_DAY}, 6)
            if sum(self._window_attempts.values()) >= WINDOW_ATTEMPTS_PER_DAY_ALL:
                raise ServiceError("opening_window_attempts_exhausted", "今天所有開盤區間合計已問過上限次數", {"limit": WINDOW_ATTEMPTS_PER_DAY_ALL}, 6)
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
        if command == "opening-window":
            self._window_attempts[key] = self._window_attempts.get(key, 0) + 1
        elif command == "session-evidence":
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
            (self._windows if command == "opening-window" else self._sessions)[key] = envelope
        return envelope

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
