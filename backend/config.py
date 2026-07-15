"""
config.py — Central configuration for OptionKings backend.
API credentials are set as defaults but NEVER hard-coded as the only source;
always prefer environment variables when set.
"""

import os
from dotenv import load_dotenv

# Load variables from .env file
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

# ─── KiteConnect Credentials ─────────────────────────────────────────────────
API_KEY = os.environ.get("KITE_API_KEY", os.environ.get("API_KEY", "tmp23p1tsmywqb5s"))
API_SECRET = os.environ.get("KITE_API_SECRET", os.environ.get("API_SECRET", "d1lkd7orpowxrdm4ff6l4fnctp0cjmh9"))

# KiteConnect redirect URI (must match what you set in your app's developer settings)
REDIRECT_URI = os.environ.get("KITE_REDIRECT_URI", "http://127.0.0.1:5000/api/auth/callback")

# ─── Market Hours (IST) ──────────────────────────────────────────────────────
MARKET_OPEN_HOUR = 9
MARKET_OPEN_MIN = 15
MARKET_CLOSE_HOUR = 21
MARKET_CLOSE_MIN = 30

# ─── Options Chain Settings ──────────────────────────────────────────────────
# Number of strikes above and below ATM to show (total = ATM_DEPTH*2 + 1)
ATM_DEPTH = 10

# Known strike step sizes; for unknown stocks we auto-detect from instruments list
STRIKE_STEPS = {
    "NIFTY": 50,
    "BANKNIFTY": 100,
    "FINNIFTY": 50,
    "MIDCPNIFTY": 25,
    "SENSEX": 100,
}

# Exchange mapping
EXCHANGE_MAP = {
    "NIFTY": "NFO",
    "BANKNIFTY": "NFO",
    "FINNIFTY": "NFO",
    "MIDCPNIFTY": "NFO",
    "SENSEX": "BFO",
}

def get_exchange(symbol: str) -> str:
    return EXCHANGE_MAP.get(symbol, "NFO")


# ─── Flask Settings ───────────────────────────────────────────────────────────
FLASK_HOST = "0.0.0.0"
FLASK_PORT = int(os.environ.get("PORT", 5000))
FLASK_DEBUG = os.environ.get("FLASK_DEBUG", "false").lower() == "true"

# How often (seconds) the backend re-broadcasts chain data via Socket.IO
BROADCAST_INTERVAL = 1.0

# How long (seconds) between REST quote refreshes when websocket is not available
QUOTE_REFRESH_INTERVAL = 2.0

# ─── Logging ─────────────────────────────────────────────────────────────────
LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
