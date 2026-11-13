"""交易日與換月：只認 rules/calendars 的官方休市表；沒有那一年的表就當作不知道。"""
from __future__ import annotations

import json
from datetime import date, timedelta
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

    def settlement_date(self, year: int, month: int) -> date:
        """月契約的最後交易日（結算日）：當月第三個週三，休市就順延到下一個交易日。"""
        first = date(year, month, 1)
        day = first + timedelta(days=(2 - first.weekday()) % 7 + 14)
        while not self.is_trading_day(day):
            day += timedelta(days=1)
        return day

    def front_delivery_month(self, day: date) -> str:
        """這一天的近月契約月份（YYYYMM）。

        和舊 Paper 的 `turnOfMonthContract` 同一條規則：結算日當天起，近月就是
        下一個月份。近月自己的結算日也要查得到（跨年時需要下一年的休市表），
        查不到就是 CalendarUnknown，由呼叫端當成當天空手。
        """
        year, month = day.year, day.month
        if day >= self.settlement_date(year, month):
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
            self.settlement_date(year, month)
        return f"{year}{month:02d}"
