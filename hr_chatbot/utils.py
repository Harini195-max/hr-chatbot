
from __future__ import annotations

import calendar
from datetime import date, timedelta


def is_working_day(d: date, holidays=()) -> bool:
    return d.weekday() < 5 and d not in holidays


def working_days(start: date, end: date, holidays=()) -> int:
    
    days, d = 0, start
    while d <= end:
        days += is_working_day(d, holidays)
        d += timedelta(days=1)
    return days


def add_working_days(start: date, n: int, holidays=()) -> date:
    
    if n <= 0:
        return start
    d, count = start, 0
    while True:
        if is_working_day(d, holidays):
            count += 1
            if count >= n:
                return d
        d += timedelta(days=1)


def last_working_day(year: int, month: int, holidays=()) -> date:
    d = date(year, month, calendar.monthrange(year, month)[1])
    while not is_working_day(d, holidays):
        d -= timedelta(days=1)
    return d


def fmt_date(d: date | str) -> str:
    if isinstance(d, str):
        d = date.fromisoformat(d)
    return d.strftime("%a %d %b %Y")


def fmt_month(ym: str) -> str:
    year, month = map(int, ym.split("-"))
    return date(year, month, 1).strftime("%B %Y")


def money(amount: float) -> str:
    return f"₹{amount:,.2f}"
