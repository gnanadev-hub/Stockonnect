import sqlite3
import os
from datetime import date, datetime
import threading

DB_PATH = os.path.join(os.path.dirname(__file__), "optionkings.db")
_lock = threading.Lock()


def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with _lock:
        conn = get_conn()
        c = conn.cursor()

        # Store Kite session tokens
        c.execute("""
            CREATE TABLE IF NOT EXISTS kite_session (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                api_key TEXT NOT NULL,
                access_token TEXT NOT NULL,
                public_token TEXT,
                login_time TEXT,
                created_at TEXT DEFAULT (datetime('now','localtime'))
            )
        """)

        # Previous-day EOD OI snapshot (used to calculate OI change)
        c.execute("""
            CREATE TABLE IF NOT EXISTS eod_oi (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_date TEXT NOT NULL,
                instrument_token INTEGER NOT NULL,
                tradingsymbol TEXT NOT NULL,
                oi INTEGER DEFAULT 0,
                volume INTEGER DEFAULT 0,
                close_price REAL DEFAULT 0,
                created_at TEXT DEFAULT (datetime('now','localtime')),
                UNIQUE(trade_date, instrument_token)
            )
        """)

        # Instruments cache metadata
        c.execute("""
            CREATE TABLE IF NOT EXISTS instruments_cache (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cache_date TEXT NOT NULL,
                symbol TEXT NOT NULL,
                expiry TEXT NOT NULL,
                instrument_token INTEGER NOT NULL,
                tradingsymbol TEXT NOT NULL,
                strike REAL NOT NULL,
                instrument_type TEXT NOT NULL,
                lot_size INTEGER DEFAULT 1,
                exchange TEXT NOT NULL,
                UNIQUE(cache_date, instrument_token)
            )
        """)

        # ── NSE/BSE Market Holidays ──────────────────────────────────────────
        # Stores official trading holidays: weekends excluded (handled in logic).
        # Sources: 'SEED' (hardcoded), 'NSE_API' (live sync), 'MANUAL' (user-added)
        c.execute("""
            CREATE TABLE IF NOT EXISTS market_holidays (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                holiday_date TEXT NOT NULL UNIQUE,
                holiday_name TEXT NOT NULL,
                source TEXT DEFAULT 'SEED',
                created_at TEXT DEFAULT (datetime('now','localtime'))
            )
        """)

        conn.commit()
        conn.close()
        print("[DB] Database initialized (tables: kite_session, eod_oi, instruments_cache, market_holidays).")


# ─── Kite Session ────────────────────────────────────────────────────────────

def save_session(api_key: str, access_token: str, public_token: str = "", login_time: str = ""):
    with _lock:
        conn = get_conn()
        conn.execute(
            "INSERT INTO kite_session (api_key, access_token, public_token, login_time) VALUES (?, ?, ?, ?)",
            (api_key, access_token, public_token, login_time)
        )
        conn.commit()
        conn.close()


def get_latest_session():
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM kite_session ORDER BY id DESC LIMIT 1"
    ).fetchone()
    conn.close()
    return dict(row) if row else None


# ─── EOD OI (Previous Day Baseline) ─────────────────────────────────────────

def save_eod_oi(trade_date: str, instrument_token: int, tradingsymbol: str,
                oi: int, volume: int, close_price: float):
    """Upsert EOD OI for a given date and instrument."""
    with _lock:
        conn = get_conn()
        conn.execute("""
            INSERT INTO eod_oi (trade_date, instrument_token, tradingsymbol, oi, volume, close_price)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(trade_date, instrument_token)
            DO UPDATE SET oi=excluded.oi, volume=excluded.volume, close_price=excluded.close_price
        """, (trade_date, instrument_token, tradingsymbol, oi, volume, close_price))
        conn.commit()
        conn.close()


def get_prev_day_oi(instrument_token: int, prev_trading_day: str) -> int:
    """
    Get EOD OI for a specific previous trading day.
    `prev_trading_day` should be computed by market_utils.get_prev_trading_day()
    so it properly skips weekends and NSE holidays.
    """
    conn = get_conn()
    row = conn.execute("""
        SELECT oi FROM eod_oi
        WHERE instrument_token = ? AND trade_date = ?
        LIMIT 1
    """, (instrument_token, prev_trading_day)).fetchone()
    conn.close()
    return row["oi"] if row else 0


def get_all_prev_day_oi(prev_trading_day: str) -> dict:
    """
    Return {instrument_token: oi} for ALL instruments on the given
    previous trading day.  `prev_trading_day` must be an ISO date string
    computed by market_utils.get_prev_trading_day() — NOT simply yesterday,
    so weekends and NSE holidays are correctly skipped.
    """
    conn = get_conn()
    rows = conn.execute("""
        SELECT instrument_token, oi FROM eod_oi
        WHERE trade_date = ?
    """, (prev_trading_day,)).fetchall()
    conn.close()
    return {row["instrument_token"]: row["oi"] for row in rows}


def get_eod_dates_available() -> list[str]:
    """Return all distinct trade_dates stored in eod_oi, sorted desc."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT DISTINCT trade_date FROM eod_oi ORDER BY trade_date DESC"
    ).fetchall()
    conn.close()
    return [r["trade_date"] for r in rows]


# ─── Instruments Cache ────────────────────────────────────────────────────────

def save_instruments(cache_date: str, symbol: str, expiry: str, instruments: list):
    """Bulk insert instruments for a symbol/expiry on a given date."""
    with _lock:
        conn = get_conn()
        conn.executemany("""
            INSERT OR IGNORE INTO instruments_cache
                (cache_date, symbol, expiry, instrument_token, tradingsymbol,
                 strike, instrument_type, lot_size, exchange)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [
            (cache_date, symbol, expiry,
             inst["instrument_token"], inst["tradingsymbol"],
             inst["strike"], inst["instrument_type"],
             inst.get("lot_size", 1), inst["exchange"])
            for inst in instruments
        ])
        conn.commit()
        conn.close()


def get_cached_instruments(cache_date: str, symbol: str, expiry: str) -> list:
    conn = get_conn()
    rows = conn.execute("""
        SELECT * FROM instruments_cache
        WHERE cache_date = ? AND symbol = ? AND expiry = ?
        ORDER BY strike ASC
    """, (cache_date, symbol, expiry)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_cached_expiries(cache_date: str, symbol: str) -> list:
    conn = get_conn()
    rows = conn.execute("""
        SELECT DISTINCT expiry FROM instruments_cache
        WHERE cache_date = ? AND symbol = ?
        ORDER BY expiry ASC
    """, (cache_date, symbol)).fetchall()
    conn.close()
    return [r["expiry"] for r in rows]


# ─── Market Holidays ──────────────────────────────────────────────────────────

def add_holiday(holiday_date: str, holiday_name: str, source: str = "SEED"):
    """
    Insert a market holiday. Uses INSERT OR IGNORE so seeding is safe
    to call multiple times (idempotent).
    """
    with _lock:
        conn = get_conn()
        conn.execute("""
            INSERT OR IGNORE INTO market_holidays (holiday_date, holiday_name, source)
            VALUES (?, ?, ?)
        """, (holiday_date, holiday_name, source))
        conn.commit()
        conn.close()


def remove_holiday(holiday_date: str):
    """Remove a holiday by date (for corrections / manual overrides)."""
    with _lock:
        conn = get_conn()
        conn.execute("DELETE FROM market_holidays WHERE holiday_date = ?", (holiday_date,))
        conn.commit()
        conn.close()


def get_holidays_for_year(year: int) -> list:
    """Return all holiday rows for a given calendar year."""
    conn = get_conn()
    rows = conn.execute("""
        SELECT holiday_date, holiday_name, source
        FROM market_holidays
        WHERE holiday_date LIKE ?
        ORDER BY holiday_date ASC
    """, (f"{year}-%",)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_all_holidays() -> list:
    """Return all stored holidays."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM market_holidays ORDER BY holiday_date ASC"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]
