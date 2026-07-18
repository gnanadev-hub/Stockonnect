"""
app.py — OptionKings Flask + Socket.IO backend.

Endpoints:
  GET  /api/auth/login          → Returns Kite login URL
  GET  /api/auth/callback       → Handles Kite redirect, exchanges token
  POST /api/auth/set-token      → Manually set an access_token
  GET  /api/auth/status         → Check if logged in
  GET  /api/symbols             → Full F&O symbol list
  GET  /api/chain               → Option chain data (query: symbol, expiry)
  GET  /api/expiries            → Available expiries for a symbol
  GET  /api/market-status       → Market open/closed + holiday info
  GET  /api/holidays            → All market holidays in DB
  POST /api/holidays            → Add a custom holiday
  DELETE /api/holidays/<date>   → Remove a holiday

Socket.IO events:
  Client→Server: subscribe  {symbol, expiry}
  Server→Client: chain_data  {chain object}
  Server→Client: error       {message}
"""

import logging
import threading
import time
import os
from datetime import date, datetime, time as dt_time

import eventlet
eventlet.monkey_patch()

from flask import Flask, request, jsonify, redirect
from flask_socketio import SocketIO, emit
from flask_cors import CORS

import config
import db
import kite_manager as km
import market_utils

# ─── Logging ─────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

# ─── App Bootstrap ────────────────────────────────────────────────────────────
app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "optionkings-secret-2024")

# Frontend origin — set FRONTEND_URL env var on server (e.g. https://optionkings.in)
# Falls back to localhost for local development.
FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://localhost:5173")

CORS(app, origins="*")
socketio = SocketIO(app, cors_allowed_origins="*", async_mode="eventlet")

# ─── DB Init ─────────────────────────────────────────────────────────────────
db.init_db()

# ─── Seed Market Holidays ─────────────────────────────────────────────────────
# Seeds 2025 + 2026 NSE holidays on every startup (idempotent — INSERT OR IGNORE)
market_utils.seed_holidays()
# Best-effort: try to sync live holiday data from NSE API
try:
    market_utils.sync_nse_holidays()
except Exception:
    pass

# ─── Restore Session ─────────────────────────────────────────────────────────
if km.restore_session_from_db():
    km.load_prev_oi_baseline()

# ─── Active Subscriptions ────────────────────────────────────────────────────
# Track what symbol/expiry each connected client wants
_client_subs: dict = {}   # sid → {symbol, expiry}
_subs_lock = threading.Lock()

# ─── Alerts Scanner State ─────────────────────────────────────────────────────
# Shared in-memory cache populated by the background alerts scanner greenlet.
_alerts_cache: list = []
_alerts_cache_lock = threading.Lock()
_alerts_last_updated: datetime | None = None
_alerts_scan_in_progress: bool = False
_alerts_batch_progress: str = ""       # e.g. "Batch 3/8 (KOTAKBANK…)"

# ─── Alerts Scanner Tuning ────────────────────────────────────────────────────
#
# Kite Connect REST API limit: ~350 requests/minute.
# Each batch uses 2 API calls (1 spot quote + 1 option quote).
# With 20 symbols/batch and a 25s delay between batches:
#   • 8 batches × 2 calls = 16 calls per full cycle
#   • Full cycle time: 7 delays × 25s = 175s ≈ 3 minutes
#   • Alert API rate: 16 / 175 ≈ 0.09 calls/s = 5.5 calls/min
#   • Plenty of headroom for the main option chain's spot-price calls.
#
ALERT_BATCH_SIZE    = 20     # Symbols per batch (smaller = more rate-limit friendly)
ALERT_BATCH_DELAY   = 25     # Seconds to wait between consecutive batches
ALERT_CYCLE_PAUSE   = 30     # Extra seconds to pause after completing a full cycle
ALERT_ATM_DEPTH     = 10     # Must match config.ATM_DEPTH (21 strikes) for accurate volume totals

# Index → Kite quote key mapping
_INDEX_MAP = {
    "NIFTY":      "NSE:NIFTY 50",
    "BANKNIFTY":  "NSE:NIFTY BANK",
    "FINNIFTY":   "NSE:NIFTY FIN SERVICE",
    "MIDCPNIFTY": "NSE:NIFTY MID SELECT",
    "SENSEX":     "BSE:SENSEX",
}

# ─── Stock Symbol List ───────────────────────────────────────────────────────
STOCK_SYMBOLS = [
    # Major Indices
    "NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX",
    # F&O Stocks
    "ABB", "ADANIENSOL", "ADANIENT", "ADANIGREEN", "ADANIPORTS",
    "ALKEM", "AMBER", "AMBUJACEM", "ANGELONE", "APLAPOLLO", "APOLLOHOSP",
    "ASIANPAINT", "ASTRAL", "AUBANK", "AUROPHARMA", "AXISBANK",
    "BAJAJ-AUTO", "BAJAJFINSV", "BAJFINANCE", "BDL", "BEL", "BHARATFORG",
    "BHARTIARTL", "BLUESTARCO", "BPCL", "BRITANNIA", "CAMS", "CDSL",
    "CGPOWER", "CHOLAFIN", "CIPLA", "COALINDIA", "COFORGE", "COLPAL",
    "CONCOR", "CUMMINSIND", "CYIENT", "DABUR", "DALBHARAT", "DELHIVERY",
    "DIVISLAB", "DLF", "DMART", "DRREDDY", "EICHERMOT", "EXIDEIND",
    "FORTIS", "GLENMARK", "GODREJCP", "GODREJPROP", "GRASIM", "HAL",
    "HAVELLS", "HCLTECH", "HDFCAMC", "HDFCBANK", "HDFCLIFE", "HEROMOTOCO",
    "HINDALCO", "HINDPETRO", "HINDUNILVR", "HINDZINC", "ICICIBANK",
    "ICICIGI", "ICICIPRULI", "IIFL", "INDHOTEL", "INDIANB", "INDIGO",
    "INDUSINDBK", "INDUSTOWER", "INFY", "IRCTC", "ITC", "JINDALSTEL",
    "JIOFIN", "JSWSTEEL", "JSWENERGY", "JUBLFOOD", "KALYANKJIL", "KAYNES",
    "KEI", "KFINTECH", "KOTAKBANK", "KPITTECH", "LAURUSLABS", "LICHSGFIN",
    "LICI", "LODHA", "LT", "LTIM", "LUPIN", "M&M", "MANKIND", "MARICO",
    "MAXHEALTH", "MAZDOCK", "MFSL", "MPHASIS", "MUTHOOTFIN", "NAUKRI",
    "NESTLEIND", "NTPC", "OBEROIRLTY", "OIL", "PATANJALI", "PAYTM",
    "PERSISTENT", "PFC", "PGEL", "PHOENIXLTD", "PIDILITIND", "PIIND",
    "PNBHOUSING", "POLICYBZR", "POLYCAB", "PRESTIGE", "RECLTD",
    "RELIANCE", "RVNL", "SBICARD", "SBILIFE", "SBIN", "SHRIRAMFIN",
    "SIEMENS", "SONACOMS", "SRF", "SUNPHARMA", "SUPREMEIND", "SYNGENE",
    "TATACHEM", "TATAELXSI", "TATAMOTORS", "TATAPOWER", "TATATECH",
    "TCS", "TECHM", "TIINDIA", "TITAGARH", "TITAN", "TORNTPHARM",
    "TORNTPOWER", "TRENT", "TVSMOTOR", "UNITDSPR", "UNOMINDA", "UPL",
    "VBL", "VEDL", "VOLTAS", "ZYDUSLIFE",
]


# ─── REST Endpoints ───────────────────────────────────────────────────────────

@app.route("/api/auth/login")
def auth_login():
    """Return Kite login URL for the frontend to redirect user."""
    url = km.get_login_url()
    return jsonify({"login_url": url})


@app.route("/api/auth/callback")
def auth_callback():
    """
    Kite redirects here after login with ?request_token=xxx&status=success
    We exchange it for an access_token and redirect to the frontend.
    """
    request_token = request.args.get("request_token")
    status = request.args.get("status", "")

    if status != "success" or not request_token:
        return redirect(f"{FRONTEND_URL}/?auth=failed")

    try:
        data = km.exchange_token(request_token)
        km.load_prev_oi_baseline()
        logger.info("[Auth] Login successful.")
        return redirect(f"{FRONTEND_URL}/?auth=success")
    except Exception as e:
        logger.error(f"[Auth] Token exchange failed: {e}")
        return redirect(f"{FRONTEND_URL}/?auth=failed&reason={str(e)}")


@app.route("/api/auth/set-token", methods=["POST"])
def auth_set_token():
    """Manually set an access token (paste from Kite developer console)."""
    body = request.get_json(force=True)
    access_token = body.get("access_token", "").strip()
    if not access_token:
        return jsonify({"error": "access_token required"}), 400
    try:
        km.init_kite(access_token)
        db.save_session(config.API_KEY, access_token)
        km.load_prev_oi_baseline()
        return jsonify({"status": "ok", "message": "Token set successfully."})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/auth/set-request-token", methods=["POST"])
def auth_set_request_token():
    """Manually exchange a request token for an access token."""
    body = request.get_json(force=True)
    request_token = body.get("request_token", "").strip()
    if not request_token:
        return jsonify({"error": "request_token required"}), 400
    try:
        data = km.exchange_token(request_token)
        km.load_prev_oi_baseline()
        return jsonify({
            "status": "ok", 
            "message": "Request token exchanged successfully."
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/auth/status")
def auth_status():
    kite = km.get_kite()
    if kite:
        try:
            profile = kite.profile()
            return jsonify({
                "logged_in": True,
                "user_name": profile.get("user_name", ""),
                "email": profile.get("email", ""),
            })
        except Exception:
            pass
    return jsonify({"logged_in": False})


@app.route("/api/symbols")
def get_symbols():
    return jsonify({"symbols": STOCK_SYMBOLS})


@app.route("/api/expiries")
def get_expiries():
    symbol = request.args.get("symbol", "NIFTY").upper()
    try:
        _, expiries = km.load_instruments(symbol)
        return jsonify({"expiries": expiries})
    except Exception as e:
        logger.error(f"[API] /api/expiries error: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/api/chain")
def get_chain():
    symbol = request.args.get("symbol", "NIFTY").upper()
    expiry = request.args.get("expiry", None)
    try:
        chain = km.build_chain(symbol, expiry)
        return jsonify(chain)
    except Exception as e:
        logger.error(f"[API] /api/chain error: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/api/market-status")
def get_market_status():
    """Returns current market status including holiday info and prev/next trading day."""
    return jsonify(market_utils.market_status())


@app.route("/api/holidays", methods=["GET"])
def get_holidays():
    """Return all stored NSE trading holidays."""
    year = request.args.get("year", None)
    if year:
        return jsonify({"holidays": db.get_holidays_for_year(int(year))})
    return jsonify({"holidays": db.get_all_holidays()})


@app.route("/api/holidays", methods=["POST"])
def add_holiday():
    """
    Manually add a trading holiday.
    Body: {"date": "YYYY-MM-DD", "name": "Holiday Name"}
    """
    body = request.get_json(force=True)
    hdate = body.get("date", "").strip()
    hname = body.get("name", "Manual Holiday").strip()
    if not hdate:
        return jsonify({"error": "date required (YYYY-MM-DD)"}), 400
    try:
        db.add_holiday(hdate, hname, source="MANUAL")
        market_utils._invalidate_cache()   # clear in-memory cache
        return jsonify({"status": "ok", "date": hdate, "name": hname})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/holidays/<string:holiday_date>", methods=["DELETE"])
def delete_holiday(holiday_date: str):
    """Remove a holiday by date (YYYY-MM-DD)."""
    db.remove_holiday(holiday_date)
    market_utils._invalidate_cache()
    return jsonify({"status": "ok", "removed": holiday_date})


@app.route("/api/eod-dates")
def get_eod_dates():
    """Return all dates for which EOD OI data is stored (for debugging)."""
    return jsonify({"dates": db.get_eod_dates_available()})


def _scan_alert_batch(batch_symbols: list):
    """
    Scan a small batch of symbols:
      1. Fetch live spot prices (1 API call for the batch).
      2. Resolve ATM option instruments from the DB cache.
      3. Fetch live option quotes (1-2 API calls depending on count).
      4. Build chains and update only those rows in _alerts_cache.

    Cache is updated INCREMENTALLY so the frontend sees rolling updates
    as each batch completes, rather than waiting for all 151 stocks.
    """
    global _alerts_cache, _alerts_last_updated

    kite = km.get_kite()
    if not kite or not batch_symbols:
        return

    # ── 1. Spot prices (1 REST call) ──────────────────────────────────────────
    spot_symbols = [_INDEX_MAP.get(s, f"NSE:{s}") for s in batch_symbols]
    spot_quotes = {}
    try:
        spot_quotes = kite.quote(spot_symbols)
    except Exception as e:
        logger.warning(f"[AlertsScanner] Spot quote error (batch {batch_symbols[:2]}): {e}")
        return  # Skip this batch; it will be retried next cycle

    # ── 2. Resolve ATM instruments ──────────────────────────────────────────
    symbol_info: dict = {}
    option_keys: list = []

    for symbol in batch_symbols:
        try:
            spot_key = _INDEX_MAP.get(symbol, f"NSE:{symbol}")
            spot = spot_quotes.get(spot_key, {}).get("last_price", 0.0)
            if not spot:
                continue
            instruments, expiries = km.load_instruments(symbol, None)
            if not expiries:
                continue
            atm_insts = km.select_atm_strikes(spot, instruments, symbol, ALERT_ATM_DEPTH)
            for inst in atm_insts:
                option_keys.append(f"{inst['exchange']}:{inst['tradingsymbol']}")
            symbol_info[symbol] = {"spot": spot, "expiry": expiries[0]}
        except Exception as e:
            logger.warning(f"[AlertsScanner] Instrument error for {symbol}: {e}")

    # ── 3. Option quotes (1-2 REST calls; batch has ~280 instruments) ──────────
    if option_keys:
        km.fetch_quotes_and_update_ticks(option_keys)

    # ── 4. Build chains & update cache incrementally ───────────────────────────
    with _alerts_cache_lock:
        cache_map = {row["symbol"]: row for row in _alerts_cache}

        for symbol in batch_symbols:
            info = symbol_info.get(symbol)
            if not info:
                cache_map.pop(symbol, None)   # Remove stale entry if spot failed
                continue
            try:
                chain = km.build_chain(
                    symbol=symbol,
                    expiry=info["expiry"],
                    spot=info["spot"],
                    depth=ALERT_ATM_DEPTH,
                    update_subs=False,
                )
                totals  = chain.get("totals", {})
                ce_vol  = totals.get("ce_vol", 0) or 0
                pe_vol  = totals.get("pe_vol", 0) or 0

                if ce_vol == 0 and pe_vol == 0:
                    cache_map.pop(symbol, None)   # Hide zero-volume rows
                    continue

                cache_map[symbol] = {
                    "symbol":            symbol,
                    "ce_vol":            ce_vol,
                    "pe_vol":            pe_vol,
                    "alert_1_3":         (ce_vol > 0) and (pe_vol < ce_vol / 3),
                    "alert_put_gt_call": pe_vol > ce_vol,
                }
            except Exception as e:
                logger.warning(f"[AlertsScanner] Chain error for {symbol}: {e}")

        # Preserve original STOCK_SYMBOLS order
        order = {s: i for i, s in enumerate(STOCK_SYMBOLS)}
        _alerts_cache = sorted(cache_map.values(), key=lambda r: order.get(r["symbol"], 9999))
        _alerts_last_updated = datetime.now()


def _alerts_scanner_loop():
    """
    Background greenlet: scans all F&O symbols using small staggered batches
    to stay well within Kite Connect rate limits.

    Timing (with defaults ALERT_BATCH_SIZE=20, ALERT_BATCH_DELAY=25s):
      • 151 symbols ÷ 20 per batch = 8 batches
      • 7 inter-batch delays × 25s  = 175s ≈ 3 min
      • Plus 30s pause after cycle  = ~3.5 min total cycle
      • API calls: 2 per batch × 8 = 16 calls / cycle ≈ 0.08 calls/s = 4.6 calls/min
    """
    global _alerts_scan_in_progress, _alerts_batch_progress

    logger.info("[AlertsScanner] Rate-limited staggered batch scanner started.")

    while True:
        kite = km.get_kite()
        if not kite:
            logger.info("[AlertsScanner] No Kite session yet — waiting 10s...")
            eventlet.sleep(10)
            continue

        batches = [
            STOCK_SYMBOLS[i : i + ALERT_BATCH_SIZE]
            for i in range(0, len(STOCK_SYMBOLS), ALERT_BATCH_SIZE)
        ]
        total = len(batches)
        _alerts_scan_in_progress = True
        logger.info(f"[AlertsScanner] Starting cycle: {len(STOCK_SYMBOLS)} symbols in {total} batches.")

        for idx, batch in enumerate(batches):
            if not km.get_kite():
                break   # Session expired mid-cycle; abort and retry

            _alerts_batch_progress = f"Batch {idx+1}/{total} ({batch[0]}…)"
            try:
                _scan_alert_batch(batch)
                logger.info(
                    f"[AlertsScanner] {_alerts_batch_progress} done —"
                    f" {len(_alerts_cache)} active symbols so far."
                )
            except Exception as e:
                logger.error(f"[AlertsScanner] Batch {idx+1} failed: {e}")

            # Wait between batches (skip delay after the last one)
            if idx < total - 1:
                eventlet.sleep(ALERT_BATCH_DELAY)

        _alerts_scan_in_progress = False
        _alerts_batch_progress = ""
        logger.info(
            f"[AlertsScanner] Full cycle complete — {len(_alerts_cache)} active symbols."
            f" Pausing {ALERT_CYCLE_PAUSE}s before next cycle."
        )
        eventlet.sleep(ALERT_CYCLE_PAUSE)


@app.route("/api/alerts")
def get_alerts():
    """
    Returns the latest pre-computed volume alert data (served instantly from cache).
    The cache is populated incrementally by _alerts_scanner_loop, which processes
    20 symbols at a time every 25s — completing all 151 stocks in ~3.3 minutes.
    """
    with _alerts_cache_lock:
        data = list(_alerts_cache)
        last_updated = _alerts_last_updated
        scanning     = _alerts_scan_in_progress
        progress     = _alerts_batch_progress

    if not km.get_kite():
        return jsonify({"error": "No active Kite session. Please login first."}), 401

    return jsonify({
        "alerts":        data,
        "count":         len(data),
        "scanning":      scanning,
        "progress":      progress,
        "last_updated":  last_updated.isoformat() if last_updated else None,
        "cycle_seconds": ALERT_BATCH_DELAY * (len(STOCK_SYMBOLS) // ALERT_BATCH_SIZE),
    })


# ─── Socket.IO Events ─────────────────────────────────────────────────────────

@socketio.on("connect")
def on_connect():
    sid = request.sid
    logger.info(f"[WS] Client connected: {sid}")
    emit("connected", {"status": "ok"})


@socketio.on("disconnect")
def on_disconnect():
    sid = request.sid
    with _subs_lock:
        _client_subs.pop(sid, None)
    logger.info(f"[WS] Client disconnected: {sid}")


@socketio.on("subscribe")
def on_subscribe(data):
    """Client sends {symbol: 'NIFTY', expiry: '2024-07-25'} to subscribe."""
    sid = request.sid
    symbol = data.get("symbol", "NIFTY").upper()
    expiry = data.get("expiry", None)

    with _subs_lock:
        _client_subs[sid] = {"symbol": symbol, "expiry": expiry}

    logger.info(f"[WS] {sid} subscribed to {symbol} {expiry or 'nearest'}")

    # Send initial chain immediately
    try:
        chain = km.build_chain(symbol, expiry)
        emit("chain_data", chain)
    except Exception as e:
        emit("error", {"message": str(e)})


# ─── Background Broadcaster ──────────────────────────────────────────────────

def _broadcast_loop():
    """
    Background thread: every BROADCAST_INTERVAL seconds:
    1. Checks if today is a trading day (skips broadcasts on holidays/weekends).
    2. Pushes fresh chain data to all connected Socket.IO clients.
    3. At 15:30 IST on a trading day, saves EOD OI snapshot to DB.
    4. At midnight resets the EOD flag and reloads the OI baseline.
    """
    eod_saved_date: str = ""
    baseline_loaded_date: str = ""

    while True:
        eventlet.sleep(config.BROADCAST_INTERVAL)

        now = datetime.now()
        today_str = now.date().isoformat()
        current_time = now.time()
        market_open = dt_time(9, 15)
        market_close = dt_time(15, 30)

        # ── Reload OI baseline on new calendar day ──────────────────────────
        if baseline_loaded_date != today_str:
            baseline_loaded_date = today_str
            if market_utils.is_trading_day(now.date()):
                km.load_prev_oi_baseline()
                logger.info(f"[App] New trading day {today_str}: OI baseline reloaded.")
            else:
                status = market_utils.market_status()
                reason = f"holiday ({status['holiday_name']})" if status['is_holiday'] else "weekend"
                logger.info(f"[App] {today_str} is a {reason}. No OI baseline reload needed.")

        # ── EOD Snapshot at 15:30 IST (only on trading days) ────────────────
        if (current_time >= market_close
                and eod_saved_date != today_str
                and market_utils.is_trading_day(now.date())):
            eod_saved_date = today_str
            logger.info("[EOD] Market closed. Saving EOD OI snapshot...")
            try:
                saved = km.save_eod_snapshot()
                logger.info(f"[EOD] Snapshot complete: {saved} instruments saved for {today_str}.")
            except Exception as e:
                logger.error(f"[EOD] Snapshot failed: {e}")

        # ── Skip broadcasting outside market hours ──────────────────────────
        # Still emit to connected clients so they can see the market-closed state
        # but avoid hammering the chain builder unnecessarily.
        is_open = (market_utils.is_trading_day(now.date())
                   and market_open <= current_time <= market_close)

        # Build and broadcast chains for unique symbol/expiry combos
        with _subs_lock:
            subs = dict(_client_subs)

        if not subs:
            continue  # no clients connected

        seen: dict = {}
        for sid, sub in subs.items():
            key = (sub["symbol"], sub.get("expiry"))
            if key not in seen:
                try:
                    chain = km.build_chain(sub["symbol"], sub.get("expiry"))
                    chain["market_open"] = is_open
                    chain["market_status"] = market_utils.market_status()
                    seen[key] = chain
                except Exception as e:
                    seen[key] = {"error": str(e)}

        # Emit to each client
        for sid, sub in subs.items():
            key = (sub["symbol"], sub.get("expiry"))
            data = seen.get(key)
            if data:
                if "error" in data:
                    socketio.emit("error", data, to=sid)
                else:
                    socketio.emit("chain_data", data, to=sid)


# ─── Register KiteTicker Callback ─────────────────────────────────────────────

def _on_tick_update():
    """Called by kite_manager on every tick batch — we let the broadcast loop handle sending."""
    pass  # broadcast loop already polls every second; no extra action needed


km.register_on_tick(_on_tick_update)

# ─── Start Background Thread ──────────────────────────────────────────────────

eventlet.spawn(_broadcast_loop)
eventlet.spawn(_alerts_scanner_loop)

# ─── Entry Point ──────────────────────────────────────────────────────────────
if __name__ == "__main__":
    logger.info(f"[App] Starting OptionKings backend on port {config.FLASK_PORT}...")
    socketio.run(
        app,
        host=config.FLASK_HOST,
        port=config.FLASK_PORT,
        debug=config.FLASK_DEBUG,
        use_reloader=False,
    )
