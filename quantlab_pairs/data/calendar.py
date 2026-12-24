"""NSE session calendar. Uses exchange_calendars' XBOM (Mumbai) regular sessions, which share the
NSE cash holiday list; special Saturday/Muhurat sessions are handled by the data validator."""
from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

import pandas as pd

IST = ZoneInfo("Asia/Kolkata")
CALENDAR_NAME = "XBOM regular sessions (exchange_calendars), used for NSE cash"


def regular_sessions(start, end) -> pd.DatetimeIndex:
    import exchange_calendars as xc

    c = xc.get_calendar("XBOM")
    lo = max(pd.Timestamp(start).normalize(), c.first_session)
    hi = min(pd.Timestamp(end).normalize(), c.last_session)
    return pd.DatetimeIndex(c.sessions_in_range(lo, hi)).tz_localize(None).as_unit("ns")


def latest_completed_session(now: datetime | None = None) -> pd.Timestamp:
    now = (now or datetime.now(IST)).astimezone(IST)
    day = pd.Timestamp(now.date())
    s = regular_sessions(day - pd.Timedelta(days=20), day)
    if len(s) and s[-1] == day and now.time() < time(16, 0):  # allow for the closing session
        s = s[:-1]
    return s[-1]
