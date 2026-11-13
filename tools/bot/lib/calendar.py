"""交易日：只認 rules/calendars 的官方休市表；沒有那一年的表就當作不知道。"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path


class CalendarUnknown(Exception):
    pass


class TradingCalendar:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self._years: dict[int, set[str]] = {}

    def _closed(self, year: int) -> set[str]:
        if year not in self._years:
            path = self.root / f"taifex-{year}.json"
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                closed = set(raw["scheduled_non_trading_dates"])
                closed.update(item["date"] for item in raw.get("extraordinary_non_trading_dates", []))
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise CalendarUnknown(str(year)) from exc
            self._years[year] = closed
        return self._years[year]

    def is_trading_day(self, day: date) -> bool:
        if day.weekday() >= 5:
            return False
        return day.isoformat() not in self._closed(day.year)
