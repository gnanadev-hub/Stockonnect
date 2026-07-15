"""
market_utils.py — NSE/BSE Market Calendar & Trading Day Logic

Responsibilities:
  - Maintain a database of NSE trading holidays (govt, festivals, special)
  - Determine if a given date is a trading day
  - Find the previous / next trading day (skipping weekends + holidays)
  - Determine if market is currently open (9:15 AM – 3:30 PM IST on trading days)
  - Fetch and refresh holiday list from NSE API
"""

import logging
import requests
from datetime import date, datetime, timedelta, timezone, time as dt_time

import db

logger = logging.getLogger(__name__)

# IST = UTC+5:30
try:
    # Prefer zoneinfo (Python 3.9+, needs tzdata on Windows)
    from zoneinfo import ZoneInfo
    IST = ZoneInfo("Asia/Kolkata")
except Exception:
    # Fallback: use pytz
    try:
        import pytz
        IST = pytz.timezone("Asia/Kolkata")
    except ImportError:
        # Ultimate fallback: fixed UTC+5:30 offset
        from datetime import timezone, timedelta
        IST = timezone(timedelta(hours=5, minutes=30))

# ─── Seed Holiday Data ────────────────────────────────────────────────────────
# Source: NSE official holiday list (updated for 2025 & 2026)
# Format: (YYYY-MM-DD, "Holiday Name", "NSE")
#
# 2025 NSE Holidays (Equity Segment)
_SEED_HOLIDAYS_2025 = [
    ("2025-01-26", "Republic Day"),
    ("2025-02-26", "Mahashivratri"),
    ("2025-03-14", "Holi"),
    ("2025-03-31", "Id-Ul-Fitr (Ramzan Id)"),
    ("2025-04-14", "Dr. Baba Saheb Ambedkar Jayanti"),
    ("2025-04-18", "Good Friday"),
    ("2025-05-01", "Maharashtra Day"),
    ("2025-08-15", "Independence Day"),
    ("2025-08-27", "Ganesh Chaturthi"),
    ("2025-10-02", "Mahatma Gandhi Jayanti"),
    ("2025-10-20", "Diwali Laxmi Puja"),   # Muhurat Trading only (market closes early)
    ("2025-10-21", "Diwali (Balipratipada)"),
    ("2025-11-05", "Prakash Gurpurb Sri Guru Nanak Dev Ji"),
    ("2025-12-25", "Christmas"),
]

# 2026 NSE Holidays (Equity Segment) — Preliminary; update when NSE publishes official list
_SEED_HOLIDAYS_2026 = [
    ("2026-01-26", "Republic Day"),
    ("2026-03-03", "Holi (Dhuleti)"),
    ("2026-03-20", "Gudi Padwa / Ugadi"),
    ("2026-04-03", "Good Friday"),
    ("2026-04-14", "Dr. Baba Saheb Ambedkar Jayanti"),
    ("2026-04-15", "Ram Navami"),
    ("2026-05-01", "Maharashtra Day"),
    ("2026-08-15", "Independence Day"),
    ("2026-09-17", "Ganesh Chaturthi"),
    ("2026-10-02", "Mahatma Gandhi Jayanti"),
    ("2026-10-08", "Dussehra (Vijaya Dashami)"),
    ("2026-11-09", "Diwali Laxmi Puja"),
    ("2026-11-10", "Diwali (Balipratipada)"),
    ("2026-11-24", "Guru Nanak Jayanti"),
    ("2026-12-25", "Christmas"),
]

ALL_SEED_HOLIDAYS = _SEED_HOLIDAYS_2025 + _SEED_HOLIDAYS_2026

# In-memory cache {date_str: True}
_holiday_cache: dict[str, bool] = {}
_cache_loaded_for_years: set[int] = set()


# ─── DB Operations ────────────────────────────────────────────────────────────

def seed_holidays():
    """Insert all seed holidays into DB (idempotent — uses INSERT OR IGNORE)."""
    for date_str, name in ALL_SEED_HOLIDAYS:
        db.add_holiday(date_str, name, source="SEED")
    logger.info(f"[Holidays] Seeded {len(ALL_SEED_HOLIDAYS)} holidays into DB.")
    _invalidate_cache()


def _load_cache_for_year(year: int):
    """Load holidays for a year from DB into in-memory cache."""
    if year in _cache_loaded_for_years:
        return
    rows = db.get_holidays_for_year(year)
    for row in rows:
        _holiday_cache[row["holiday_date"]] = True
    _cache_loaded_for_years.add(year)
    logger.debug(f"[Holidays] Loaded {len(rows)} holidays for {year} into cache.")


def _invalidate_cache():
    """Clear in-memory cache so it reloads from DB."""
    global _holiday_cache, _cache_loaded_for_years
    _holiday_cache.clear()
    _cache_loaded_for_years.clear()


# ─── Core Calendar Logic ──────────────────────────────────────────────────────

def is_weekend(d: date) -> bool:
    """Returns True if d is Saturday (5) or Sunday (6)."""
    return d.weekday() >= 5


def is_nse_holiday(d: date) -> bool:
    """Returns True if d is an NSE trading holiday (not weekend, not trading)."""
    _load_cache_for_year(d.year)
    return d.isoformat() in _holiday_cache


def is_trading_day(d: date) -> bool:
    """Returns True if NSE market trades on this date."""
    return not is_weekend(d) and not is_nse_holiday(d)


def get_prev_trading_day(from_date: date = None) -> date:
    """
    Returns the most recent trading day strictly before from_date.
    Skips weekends and NSE holidays.
    Defaults from_date to today.
    """
    if from_date is None:
        from_date = date.today()
    d = from_date - timedelta(days=1)
    for _ in range(20):       # safety cap — never more than 20 non-trading days in a row
        if is_trading_day(d):
            return d
        d -= timedelta(days=1)
    return d   # fallback (should never hit this)


def get_next_trading_day(from_date: date = None) -> date:
    """Returns the next trading day after from_date."""
    if from_date is None:
        from_date = date.today()
    d = from_date + timedelta(days=1)
    for _ in range(20):
        if is_trading_day(d):
            return d
        d += timedelta(days=1)
    return d


def ist_now() -> datetime:
    """Current time in IST."""
    return datetime.now(IST)


def is_market_open() -> bool:
    """
    Returns True if NSE market is currently open:
      - Today is a trading day
      - Current IST time is between 09:15 and 15:30
    """
    now = ist_now()
    today = now.date()
    if not is_trading_day(today):
        return False
    current = now.time().replace(tzinfo=None)
    from datetime import time as dt_time
    open_t  = dt_time(9, 15)
    close_t = dt_time(15, 30)
    return open_t <= current <= close_t


def market_status() -> dict:
    """Return a dict with current market status info."""
    now = ist_now()
    today = now.date()
    from datetime import time as dt_time
    current = now.time().replace(tzinfo=None)
    open_t  = dt_time(9, 15)
    close_t = dt_time(15, 30)

    weekend   = is_weekend(today)
    holiday   = is_nse_holiday(today)
    in_hours  = open_t <= current <= close_t
    is_open   = not weekend and not holiday and in_hours

    holiday_name = None
    if holiday:
        rows = db.get_holidays_for_year(today.year)
        for r in rows:
            if r["holiday_date"] == today.isoformat():
                holiday_name = r["holiday_name"]
                break

    prev_td = get_prev_trading_day(today)
    next_td = get_next_trading_day(today)

    return {
        "is_open": is_open,
        "is_trading_day": is_trading_day(today),
        "is_weekend": weekend,
        "is_holiday": holiday,
        "holiday_name": holiday_name,
        "current_time_ist": now.strftime("%H:%M:%S"),
        "today": today.isoformat(),
        "prev_trading_day": prev_td.isoformat(),
        "next_trading_day": next_td.isoformat(),
    }


# ─── NSE Holiday Sync (optional, best-effort) ────────────────────────────────

def sync_nse_holidays():
    """
    Try to fetch the current year's holiday list from NSE website.
    Falls back silently if network/parse fails — seed data covers known holidays.
    """
    url = "https://www.nseindia.com/api/holiday-master?type=trading"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "application/json",
        "Referer": "https://www.nseindia.com/",
    }
    try:
        session = requests.Session()
        # First hit the main page to get cookies
        session.get("https://www.nseindia.com", headers=headers, timeout=10)
        resp = session.get(url, headers=headers, timeout=10)
        resp.raise_for_status()
        data = resp.json()

        # NSE returns {"CM": [...], "FO": [...], ...}
        # We use "FO" (Futures & Options) segment holidays
        fo_holidays = data.get("FO", data.get("CM", []))
        count = 0
        for item in fo_holidays:
            # Fields: tradingDate, weekDay, description, Sr_no
            raw_date = item.get("tradingDate", "")
            name = item.get("description", "NSE Holiday")
            try:
                # NSE format is typically "DD-MMM-YYYY"
                parsed = datetime.strptime(raw_date.strip(), "%d-%b-%Y").date()
                db.add_holiday(parsed.isoformat(), name, source="NSE_API")
                count += 1
            except Exception:
                pass

        if count:
            _invalidate_cache()
            logger.info(f"[Holidays] Synced {count} holidays from NSE API.")
        return count

    except Exception as e:
        logger.warning(f"[Holidays] NSE sync failed (using seed data): {e}")
        return 0
