"""
kite_manager.py — All KiteConnect logic:
  - Session management (login URL, token exchange)
  - Instrument discovery and caching
  - ATM strike selection
  - Live data via KiteTicker WebSocket (MODE_FULL for OI + Volume)
  - OI Change calculation vs previous day close
"""

import os
import csv
import io
import queue
import threading
import time
import logging
from datetime import date, datetime
from collections import defaultdict

import requests
from kiteconnect import KiteConnect, KiteTicker

import config
import db
import market_utils

logger = logging.getLogger(__name__)

# ─── Shared In-Memory State ──────────────────────────────────────────────────

# {instrument_token: {oi, volume, last_price, ...}}
_tick_data: dict = {}
_tick_lock = threading.Lock()

# Instruments CSV file in-memory cache to prevent 429 errors from Kite
_instruments_csv_cache: dict = {}
_instruments_csv_lock = threading.Lock()

# {instrument_token: prev_day_oi}  populated at startup
_prev_oi: dict = {}

# The previous trading day used for OI-change baseline
_prev_trading_day: str = ""

# All instruments currently being tracked across ALL subscriptions
# {instrument_token: instrument_dict}
_tracked_instruments: dict = {}

# Kite objects (refreshed after login)
_kite: KiteConnect | None = None
_ticker: KiteTicker | None = None
_ticker_thread: threading.Thread | None = None

# Subscribed tokens for the current symbol/expiry
_subscribed_tokens: set = set()

# Callbacks registered by app.py for broadcasting
_on_tick_callbacks: list = []

# ─── Kite Session ────────────────────────────────────────────────────────────

def init_kite(access_token: str) -> KiteConnect:
    """Create a KiteConnect instance with the given access token."""
    global _kite
    _kite = KiteConnect(
        api_key=config.API_KEY,
        pool={"pool_connections": 50, "pool_maxsize": 50}
    )
    _kite.set_access_token(access_token)
    logger.info("[Kite] Session initialised with connection pool of 50.")
    return _kite


def get_kite() -> KiteConnect | None:
    return _kite


def get_login_url() -> str:
    """Return the Kite login URL for the user to authenticate."""
    kc = KiteConnect(api_key=config.API_KEY)
    return kc.login_url()


def exchange_token(request_token: str) -> dict:
    """
    Exchange a request_token for an access_token.
    Saves the session to DB and initialises _kite.
    Returns the session dict.
    """
    kc = KiteConnect(api_key=config.API_KEY)
    data = kc.generate_session(request_token, api_secret=config.API_SECRET)
    access_token = data["access_token"]
    public_token = data.get("public_token", "")
    login_time = str(data.get("login_time", ""))

    db.save_session(config.API_KEY, access_token, public_token, login_time)
    init_kite(access_token)

    logger.info("[Kite] Token exchanged, access_token saved.")
    return data


def restore_session_from_db() -> bool:
    """Try to restore the latest session from DB on startup."""
    session = db.get_latest_session()
    if session:
        try:
            init_kite(session["access_token"])
            # Quick ping to verify token is still valid
            _kite.profile()
            logger.info("[Kite] Restored session from DB.")
            return True
        except Exception as e:
            logger.warning(f"[Kite] Stored token invalid: {e}")
    return False


# ─── Instrument Discovery ─────────────────────────────────────────────────────

def _fetch_instruments_csv(exchange: str = "NFO") -> list[dict]:
    """Download and parse the KiteConnect instruments CSV for an exchange."""
    global _instruments_csv_cache
    with _instruments_csv_lock:
        if exchange in _instruments_csv_cache:
            logger.info(f"[Instruments] Using in-memory CSV cache for {exchange}.")
            return _instruments_csv_cache[exchange]

        logger.info(f"[Instruments] Cache miss. Downloading {exchange} instrument list from Kite...")
        url = f"https://api.kite.trade/instruments/{exchange}"
        headers = {
            "X-Kite-Version": "3",
            "Authorization": f"token {config.API_KEY}:{_kite.access_token}" if _kite else ""
        }
        resp = requests.get(url, headers=headers, timeout=30)
        resp.raise_for_status()
        reader = csv.DictReader(io.StringIO(resp.text))
        data = list(reader)
        _instruments_csv_cache[exchange] = data
        return data


def load_instruments(symbol: str, expiry: str | None = None) -> tuple[list[dict], list[str]]:
    """
    Load option instruments for a symbol.
    Returns (instruments_for_expiry, all_expiries_sorted).
    Caches in DB per day.
    """
    today = date.today().isoformat()
    exchange = config.get_exchange(symbol)

    # Check DB cache first
    cached_expiries = db.get_cached_expiries(today, symbol)

    if not cached_expiries:
        logger.info(f"[Instruments] Downloading {exchange} instrument list...")
        rows = _fetch_instruments_csv(exchange)

        # Filter for this symbol's options
        options = [
            r for r in rows
            if r.get("name", "").upper() == symbol.upper()
            and r.get("instrument_type", "") in ("CE", "PE")
        ]

        # Group by expiry and cache
        expiry_map = defaultdict(list)
        for o in options:
            exp = o.get("expiry", "")
            expiry_map[exp].append({
                "instrument_token": int(o["instrument_token"]),
                "tradingsymbol": o["tradingsymbol"],
                "strike": float(o["strike"]),
                "instrument_type": o["instrument_type"],
                "lot_size": int(o.get("lot_size", 1)),
                "exchange": exchange,
            })

        for exp, insts in expiry_map.items():
            db.save_instruments(today, symbol, exp, insts)

        cached_expiries = sorted(expiry_map.keys())

    else:
        logger.info(f"[Instruments] Using cached instruments for {symbol}.")

    # Sort expiries chronologically
    try:
        sorted_expiries = sorted(cached_expiries, key=lambda x: datetime.strptime(x, "%Y-%m-%d"))
    except Exception:
        sorted_expiries = sorted(cached_expiries)

    # Filter out expiries that have already passed (date strictly before today)
    today_date = date.today()
    future_expiries = [
        e for e in sorted_expiries
        if datetime.strptime(e, "%Y-%m-%d").date() >= today_date
    ]

    # Use filtered list for display; fall back to full list only if everything expired
    display_expiries = future_expiries if future_expiries else sorted_expiries

    # Nearest expiry as default (first upcoming, not first historical)
    if expiry:
        nearest_expiry = expiry
    else:
        nearest_expiry = display_expiries[0] if display_expiries else None

    instruments = db.get_cached_instruments(today, symbol, nearest_expiry) if nearest_expiry else []
    return instruments, display_expiries


# ─── ATM Strike Selection ─────────────────────────────────────────────────────

def _get_strike_step(symbol: str, instruments: list[dict]) -> float:
    """Determine strike step: use known map or auto-detect from instrument list."""
    if symbol in config.STRIKE_STEPS:
        return config.STRIKE_STEPS[symbol]

    strikes = sorted(set(inst["strike"] for inst in instruments))
    if len(strikes) >= 2:
        diffs = [strikes[i+1] - strikes[i] for i in range(len(strikes)-1)]
        # Mode of differences
        from collections import Counter
        return Counter(diffs).most_common(1)[0][0]
    return 50.0


def select_atm_strikes(spot: float, instruments: list[dict], symbol: str, depth: int = 10) -> list[dict]:
    """
    Select ATM ± depth strikes (total = depth*2 + 1 = 21 by default).
    Returns instruments sorted by strike ascending.
    """
    step = _get_strike_step(symbol, instruments)
    atm_strike = round(spot / step) * step

    # Unique sorted strikes
    all_strikes = sorted(set(inst["strike"] for inst in instruments))
    # Find ATM index
    try:
        atm_idx = min(range(len(all_strikes)), key=lambda i: abs(all_strikes[i] - atm_strike))
    except ValueError:
        return instruments

    lo = max(0, atm_idx - depth)
    hi = min(len(all_strikes) - 1, atm_idx + depth)
    selected_strikes = set(all_strikes[lo: hi+1])

    filtered = [inst for inst in instruments if inst["strike"] in selected_strikes]
    return sorted(filtered, key=lambda x: x["strike"])


# ─── Spot Price ───────────────────────────────────────────────────────────────

def get_spot_price(symbol: str) -> float:
    """Fetch the current spot/index price."""
    if not _kite:
        return 0.0
    exchange = config.get_exchange(symbol)
    # For indices use NSE:NIFTY 50 style; for stocks use NSE:SYMBOL
    index_map = {
        "NIFTY": "NSE:NIFTY 50",
        "BANKNIFTY": "NSE:NIFTY BANK",
        "FINNIFTY": "NSE:NIFTY FIN SERVICE",
        "MIDCPNIFTY": "NSE:NIFTY MID SELECT",
        "SENSEX": "BSE:SENSEX",
    }
    kite_sym = index_map.get(symbol, f"NSE:{symbol}")
    try:
        q = _kite.quote([kite_sym])
        return q[kite_sym]["last_price"]
    except Exception as e:
        logger.error(f"[Spot] Error fetching spot for {symbol}: {e}")
        return 0.0


# ─── KiteTicker WebSocket ─────────────────────────────────────────────────────

def register_on_tick(callback):
    """Register a callback to be called with updated tick data."""
    _on_tick_callbacks.append(callback)


def _on_ticks(ws, ticks):
    global _tick_data
    with _tick_lock:
        for tick in ticks:
            token = tick["instrument_token"]
            _tick_data[token] = {
                "oi": tick.get("oi", 0),
                "volume": tick.get("volume_traded", tick.get("volume", 0)),
                "last_price": tick.get("last_price", 0),
                "ohlc": tick.get("ohlc", {}),
            }
    # Notify registered callbacks (app.py will broadcast to Socket.IO)
    for cb in _on_tick_callbacks:
        try:
            cb()
        except Exception as e:
            logger.error(f"[Ticker] Callback error: {e}")


def _on_connect(ws, response):
    tokens = list(_subscribed_tokens)
    if tokens:
        ws.subscribe(tokens)
        ws.set_mode(ws.MODE_FULL, tokens)
        logger.info(f"[Ticker] Subscribed to {len(tokens)} tokens in FULL mode.")


def _on_reconnect(ws, attempts_count):
    logger.warning(f"[Ticker] Reconnecting... attempt {attempts_count}")


def _on_error(ws, code, reason):
    logger.error(f"[Ticker] Error {code}: {reason}")


def _on_close(ws, code, reason):
    logger.warning(f"[Ticker] Connection closed: {code} {reason}")


def start_ticker(tokens: list[int]):
    """Start (or restart) KiteTicker and subscribe to the given tokens."""
    global _ticker, _ticker_thread, _subscribed_tokens

    if not _kite:
        logger.warning("[Ticker] No active Kite session. Cannot start ticker.")
        return

    _subscribed_tokens = set(tokens)

    # Stop existing ticker
    stop_ticker()

    _ticker = KiteTicker(config.API_KEY, _kite.access_token)
    _ticker.on_ticks = _on_ticks
    _ticker.on_connect = _on_connect
    _ticker.on_reconnect = _on_reconnect
    _ticker.on_error = _on_error
    _ticker.on_close = _on_close

    def _run():
        logger.info(f"[Ticker] Starting KiteTicker for {len(tokens)} instruments...")
        _ticker.connect(threaded=False)

    _ticker_thread = threading.Thread(target=_run, daemon=True)
    _ticker_thread.start()
    logger.info("[Ticker] Ticker thread started.")


def stop_ticker():
    global _ticker
    if _ticker:
        try:
            _ticker.close()
        except Exception:
            pass
        _ticker = None


def update_subscriptions(new_tokens: list[int], new_instruments: list[dict] = None):
    """
    Update subscriptions without restarting the ticker if possible.
    Also keeps _tracked_instruments up to date for EOD snapshots.
    """
    global _subscribed_tokens, _tracked_instruments
    new_set = set(new_tokens)

    # Update tracked instruments map
    if new_instruments:
        for inst in new_instruments:
            _tracked_instruments[inst["instrument_token"]] = inst

    if _ticker and _ticker_thread and _ticker_thread.is_alive():
        to_add = new_set - _subscribed_tokens
        to_remove = _subscribed_tokens - new_set
        if to_remove:
            try:
                _ticker.unsubscribe(list(to_remove))
            except Exception:
                pass
        if to_add:
            try:
                _ticker.subscribe(list(to_add))
                _ticker.set_mode(_ticker.MODE_FULL, list(to_add))
            except Exception:
                pass
        _subscribed_tokens = new_set
    else:
        _subscribed_tokens = new_set
        start_ticker(new_tokens)


# ─── Tick Data Access ─────────────────────────────────────────────────────────

def get_tick(token: int) -> dict:
    with _tick_lock:
        return dict(_tick_data.get(token, {}))


def get_all_ticks() -> dict:
    with _tick_lock:
        return dict(_tick_data)


def fetch_quotes_and_update_ticks(instrument_keys: list[str]):
    """
    Fetch live quotes for a list of exchange:tradingsymbol strings in batches of 500,
    and update the in-memory _tick_data cache.
    """
    global _tick_data
    if not _kite or not instrument_keys:
        return

    batch_size = 500
    quotes = {}
    for i in range(0, len(instrument_keys), batch_size):
        batch = instrument_keys[i : i + batch_size]
        try:
            res = _kite.quote(batch)
            quotes.update(res)
        except Exception as e:
            logger.error(f"[Kite] Error fetching quote batch: {e}")

    with _tick_lock:
        for key, q in quotes.items():
            token = q.get("instrument_token")
            if token:
                _tick_data[token] = {
                    "oi": q.get("oi", 0),
                    "volume": q.get("volume", 0),
                    "last_price": q.get("last_price", 0),
                    "ohlc": q.get("ohlc", {}),
                }


def load_prev_oi_baseline():
    """
    Load previous-trading-day OI from DB into memory.
    Correctly skips weekends AND NSE holidays when finding 'yesterday'.
    """
    global _prev_oi, _prev_trading_day, _syncing_tokens
    prev_td = market_utils.get_prev_trading_day(date.today())
    _prev_trading_day = prev_td.isoformat()
    _prev_oi = db.get_all_prev_day_oi(_prev_trading_day)
    with _sync_lock:
        _syncing_tokens.clear()
    logger.info(
        f"[OI] Loaded prev-day OI baseline: {_prev_trading_day} "
        f"({len(_prev_oi)} instruments). Sync tracking state cleared."
        f" Market today is {'a trading day' if market_utils.is_trading_day(date.today()) else 'a holiday/weekend'}."
    )


def get_oi_change(token: int, current_oi: int) -> int:
    """
    OI Change = current OI − previous TRADING day close OI.
    If no baseline found (first run), returns 0.
    """
    prev = _prev_oi.get(token, 0)
    return current_oi - prev


# ─── On-Demand Historical Sync ────────────────────────────────────────────────

_syncing_tokens: set = set()
_sync_lock = threading.Lock()
_sync_queue = queue.Queue()
_sync_worker_thread: threading.Thread | None = None
_sync_worker_lock = threading.Lock()

def _sync_worker():
    global _prev_oi
    logger.info("[OI Sync Worker] Background worker thread started.")
    
    # Enforce safe space of 0.5s between calls to stay under historical limit of 3 reqs/sec
    RATE_LIMIT_DELAY = 0.5
    
    while True:
        try:
            token, symbol = _sync_queue.get()
        except Exception:
            break
            
        prev_date_str = _prev_trading_day
        if not prev_date_str or not _kite:
            _sync_queue.task_done()
            continue
            
        max_retries = 5
        retry_delay = 1.0
        success = False
        
        for attempt in range(max_retries):
            time.sleep(RATE_LIMIT_DELAY)
            try:
                records = _kite.historical_data(
                    instrument_token=token,
                    from_date=prev_date_str,
                    to_date=prev_date_str,
                    interval="day",
                    continuous=0,
                    oi=1
                )
                if records:
                    candle = records[-1]
                    oi_val = int(candle.get("oi", 0))
                    vol_val = int(candle.get("volume", 0))
                    close_val = float(candle.get("close", 0))
                    
                    db.save_eod_oi(
                        trade_date=prev_date_str,
                        instrument_token=token,
                        tradingsymbol=symbol,
                        oi=oi_val,
                        volume=vol_val,
                        close_price=close_val
                    )
                    _prev_oi[token] = oi_val
                    logger.info(f"[OI Sync Worker] Synced {symbol} ({token}): OI={oi_val}")
                else:
                    db.save_eod_oi(
                        trade_date=prev_date_str,
                        instrument_token=token,
                        tradingsymbol=symbol,
                        oi=0,
                        volume=0,
                        close_price=0.0
                    )
                    _prev_oi[token] = 0
                    logger.info(f"[OI Sync Worker] Synced {symbol} ({token}): No records returned, default to 0")
                success = True
                break
            except Exception as e:
                err_msg = str(e).lower()
                is_429 = "429" in err_msg or "too many requests" in err_msg
                if is_429:
                    logger.warning(
                        f"[OI Sync Worker] Rate limit (429) hit for {symbol} ({token}) on attempt {attempt+1}/{max_retries}."
                        f" Retrying in {retry_delay}s..."
                    )
                    time.sleep(retry_delay)
                    retry_delay *= 2.0
                else:
                    logger.error(f"[OI Sync Worker] Non-retryable error for {symbol} ({token}): {e}")
                    break
                    
        if not success:
            logger.warning(f"[OI Sync Worker] Failed to fetch baseline for {symbol} ({token}) after max retries. Fallback to 0.")
            db.save_eod_oi(
                trade_date=prev_date_str,
                instrument_token=token,
                tradingsymbol=symbol,
                oi=0,
                volume=0,
                close_price=0.0
            )
            _prev_oi[token] = 0
            
        _sync_queue.task_done()


def fetch_missing_baselines_async(missing_tokens_and_symbols: list[tuple[int, str]]):
    """
    Queue requests to fetch previous-day close OI from Kite historical data
    for tokens not present in local SQLite. Spawns the single queue consumer thread if not running.
    """
    global _sync_worker_thread
    if not _kite:
        return
    
    prev_date_str = _prev_trading_day
    if not prev_date_str:
        return
        
    to_queue = []
    with _sync_lock:
        for token, sym in missing_tokens_and_symbols:
            if token not in _syncing_tokens:
                _syncing_tokens.add(token)
                to_queue.append((token, sym))
                
    if not to_queue:
        return
        
    logger.info(f"[OI Sync] Queueing {len(to_queue)} tokens for baseline sync (Queue size: {_sync_queue.qsize() + len(to_queue)})...")
    for item in to_queue:
        _sync_queue.put(item)
        
    with _sync_worker_lock:
        if _sync_worker_thread is None or not _sync_worker_thread.is_alive():
            _sync_worker_thread = threading.Thread(target=_sync_worker, daemon=True)
            _sync_worker_thread.start()


# ─── EOD Snapshot ────────────────────────────────────────────────────────────

def save_eod_snapshot():
    """
    Called at/after market close (3:30 PM IST on a trading day) to persist
    today's OI as the prev-trading-day baseline for tomorrow.
    
    Saves ALL instruments currently being tracked in _tracked_instruments,
    not just those for one symbol — so every subscribed chain is saved.
    Skips if today is not a trading day (shouldn't happen, but safety check).
    """
    if not market_utils.is_trading_day(date.today()):
        logger.info("[EOD] Today is not a trading day. Skipping EOD snapshot.")
        return

    trade_date = date.today().isoformat()
    count = 0
    with _tick_lock:
        for token, inst in _tracked_instruments.items():
            tick = _tick_data.get(token, {})
            db.save_eod_oi(
                trade_date=trade_date,
                instrument_token=token,
                tradingsymbol=inst.get("tradingsymbol", str(token)),
                oi=tick.get("oi", 0),
                volume=tick.get("volume", 0),
                close_price=tick.get("last_price", 0),
            )
            count += 1
    logger.info(f"[EOD] Saved EOD snapshot for {count} instruments on {trade_date}.")
    return count


# ─── Option Chain Builder ─────────────────────────────────────────────────────

def build_chain(symbol: str, expiry: str | None = None, spot: float | None = None, depth: int | None = None, update_subs: bool = True) -> dict:
    """
    Assemble the full option chain for a symbol/expiry.
    Returns a dict consumed by the frontend.
    """
    instruments, expiries = load_instruments(symbol, expiry)

    if spot is None:
        spot = get_spot_price(symbol)

    if not expiry and expiries:
        expiry = expiries[0]  # nearest

    if depth is None:
        depth = config.ATM_DEPTH

    atm_instruments = select_atm_strikes(spot, instruments, symbol, depth)

    # Group by strike
    by_strike: dict[float, dict] = {}
    for inst in atm_instruments:
        strike = inst["strike"]
        if strike not in by_strike:
            by_strike[strike] = {"CE": None, "PE": None}
        by_strike[strike][inst["instrument_type"]] = inst

    if update_subs:
        # Ensure ticker subscribed to these tokens; also track for EOD snapshot
        tokens = [inst["instrument_token"] for inst in atm_instruments]
        update_subscriptions(tokens, new_instruments=atm_instruments)

    # Identify missing baselines to sync on demand (only if updating active user subscriptions)
    if update_subs and _kite:
        missing = []
        for inst in atm_instruments:
            token = inst["instrument_token"]
            if token not in _prev_oi:
                missing.append((token, inst["tradingsymbol"]))
        if missing:
            fetch_missing_baselines_async(missing)

    # Determine ATM strike
    step = _get_strike_step(symbol, instruments)
    atm_strike = round(spot / step) * step

    rows = []
    total_ce_oi = total_pe_oi = 0
    total_ce_vol = total_pe_vol = 0
    total_ce_oi_chg = total_pe_oi_chg = 0

    for strike in sorted(by_strike.keys()):
        ce_inst = by_strike[strike].get("CE")
        pe_inst = by_strike[strike].get("PE")

        ce_token = ce_inst["instrument_token"] if ce_inst else None
        pe_token = pe_inst["instrument_token"] if pe_inst else None

        ce_tick = get_tick(ce_token) if ce_token else {}
        pe_tick = get_tick(pe_token) if pe_token else {}

        ce_oi = ce_tick.get("oi", 0)
        pe_oi = pe_tick.get("oi", 0)
        ce_vol = ce_tick.get("volume", 0)
        pe_vol = pe_tick.get("volume", 0)
        ce_ltp = ce_tick.get("last_price", 0)
        pe_ltp = pe_tick.get("last_price", 0)

        ce_oi_chg = get_oi_change(ce_token, ce_oi) if ce_token else 0
        pe_oi_chg = get_oi_change(pe_token, pe_oi) if pe_token else 0

        total_ce_oi += ce_oi
        total_pe_oi += pe_oi
        total_ce_vol += ce_vol
        total_pe_vol += pe_vol
        total_ce_oi_chg += ce_oi_chg
        total_pe_oi_chg += pe_oi_chg

        rows.append({
            "strike": strike,
            "is_atm": abs(strike - atm_strike) < (step * 0.5),
            "ce": {
                "token": ce_token,
                "oi": ce_oi,
                "oi_chg": ce_oi_chg,
                "volume": ce_vol,
                "ltp": ce_ltp,
                "tradingsymbol": ce_inst["tradingsymbol"] if ce_inst else "",
            },
            "pe": {
                "token": pe_token,
                "oi": pe_oi,
                "oi_chg": pe_oi_chg,
                "volume": pe_vol,
                "ltp": pe_ltp,
                "tradingsymbol": pe_inst["tradingsymbol"] if pe_inst else "",
            },
        })

    # PCR
    pcr = round(total_pe_oi / total_ce_oi, 2) if total_ce_oi else 0

    return {
        "symbol": symbol,
        "spot": spot,
        "expiry": expiry,
        "expiries": expiries,
        "atm_strike": atm_strike,
        "rows": rows,
        "totals": {
            "ce_oi": total_ce_oi,
            "pe_oi": total_pe_oi,
            "ce_vol": total_ce_vol,
            "pe_vol": total_pe_vol,
            "ce_oi_chg": total_ce_oi_chg,
            "pe_oi_chg": total_pe_oi_chg,
            "pcr": pcr,
        },
        "timestamp": datetime.now().isoformat(),
    }
