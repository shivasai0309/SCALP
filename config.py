# ============================================================
#  SCALP SIGNAL BOT — CONFIG
#  Fill in your details here before deploying
# ============================================================

# --- TELEGRAM ---
TELEGRAM_BOT_TOKEN = "8583307212:AAEaVOCk7ZjgOebx1TwYPoyaz1b1_ssXiag"
TELEGRAM_CHAT_ID   = "1008718714"                     # Shiva sai — @Shivasai300

# --- TRADING PAIRS (Binance symbols) ---
COINS = [
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "XRPUSDT",
]

# --- SIGNAL ENGINE SETTINGS ---
TIMEFRAME          = "5m"          # Primary scalp timeframe
HTF_TIMEFRAME      = "15m"         # Higher timeframe bias
MIN_CONFLUENCE     = 4             # Minimum out of 6 factors to fire signal (4 = standard)
RISK_PER_TRADE_PCT = 1.0           # % of capital to risk per trade

# --- EMA SETTINGS ---
EMA_FAST = 5
EMA_SLOW = 12

# --- RSI SETTINGS ---
RSI_PERIOD     = 14
RSI_OVERSOLD   = 30
RSI_OVERBOUGHT = 70
RSI_MIDLINE    = 50

# --- VOLUME FILTER ---
VOLUME_SPIKE_MULTIPLIER = 1.5   # Volume must be this many times the 20-period average

# --- ATR SETTINGS ---
ATR_PERIOD = 14

# --- SUPPORT/RESISTANCE ZONE PROXIMITY ---
SR_ZONE_PCT = 0.3   # % proximity to SR zone to count as "near level"

# --- LEVERAGE CAPS BY CONFLUENCE ---
LEVERAGE_CAPS = {
    6: {"low": 10, "medium": 7,  "high": 2},
    5: {"low": 7,  "medium": 5,  "high": 2},
    4: {"low": 3,  "medium": 3,  "high": 2},
}
MAX_LEVERAGE_ABSOLUTE = 10

# --- SESSION FILTER (UTC hours) ---
# US/EU overlap = 13:00–17:00 UTC (high liquidity)
# Asian session = 00:00–08:00 UTC (low liquidity)
HIGH_LIQUIDITY_SESSIONS = [(13, 17)]   # List of (start_hour, end_hour) UTC
LOW_LIQUIDITY_SESSIONS  = [(0, 8)]

# --- SIGNAL COOLDOWN ---
SIGNAL_COOLDOWN_MINUTES = 15   # Don't re-signal same coin+direction within this window

# --- SCAN INTERVAL ---
SCAN_INTERVAL_SECONDS = 300    # 5 minutes
