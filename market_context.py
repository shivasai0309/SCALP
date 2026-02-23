"""
market_context.py — Market data with multi-exchange fallback
Tries exchanges in order until one works. Handles any geo-restriction.
"""

import ccxt
import pandas as pd
from datetime import datetime, timezone
from indicators import calculate_ema, calculate_rsi, calculate_atr, calculate_volume_ma
from config import HIGH_LIQUIDITY_SESSIONS, LOW_LIQUIDITY_SESSIONS, ATR_PERIOD

# Symbol mappings per exchange
SYMBOL_MAP = {
    "kraken":    {"BTC/USDT": "BTC/USD",  "ETH/USDT": "ETH/USD",  "SOL/USDT": "SOL/USD",  "BNB/USDT": "BNB/USD",  "XRP/USDT": "XRP/USD"},
    "okx":       {"BTC/USDT": "BTC/USDT", "ETH/USDT": "ETH/USDT", "SOL/USDT": "SOL/USDT", "BNB/USDT": "BNB/USDT", "XRP/USDT": "XRP/USDT"},
    "coinbase":  {"BTC/USDT": "BTC/USD",  "ETH/USDT": "ETH/USD",  "SOL/USDT": "SOL/USD",  "BNB/USDT": "BNB/USD",  "XRP/USDT": "XRP/USD"},
    "bitfinex":  {"BTC/USDT": "BTC/USD",  "ETH/USDT": "ETH/USD",  "SOL/USDT": "SOL/USD",  "BNB/USDT": "BNB/USD",  "XRP/USDT": "XRP/USD"},
    "gate":      {"BTC/USDT": "BTC/USDT", "ETH/USDT": "ETH/USDT", "SOL/USDT": "SOL/USDT", "BNB/USDT": "BNB/USDT", "XRP/USDT": "XRP/USDT"},
}

# Exchange instances — initialized lazily to prevent startup crashes
_EXCHANGE_CONFIGS = [
    ("okx",      lambda: ccxt.okx({"enableRateLimit": True})),
    ("kraken",   lambda: ccxt.kraken({"enableRateLimit": True})),
    ("gate",     lambda: ccxt.gate({"enableRateLimit": True})),
    ("coinbase", lambda: ccxt.coinbase({"enableRateLimit": True})),
    ("bitfinex", lambda: ccxt.bitfinex({"enableRateLimit": True})),
]

_exchanges = {}

def _get_exchange(name, factory):
    if name not in _exchanges:
        try:
            _exchanges[name] = factory()
        except Exception as e:
            print(f"[WARN] Could not init {name}: {e}")
            _exchanges[name] = None
    return _exchanges[name]


_working_exchange = None


def fetch_ohlcv(exchange, symbol: str, timeframe: str, limit: int = 100) -> pd.DataFrame:
    global _working_exchange

    ordered = _EXCHANGE_CONFIGS[:]
    if _working_exchange:
        ordered = [(n, f) for n, f in _EXCHANGE_CONFIGS if n == _working_exchange] + \
                  [(n, f) for n, f in _EXCHANGE_CONFIGS if n != _working_exchange]

    for name, factory in ordered:
        exch = _get_exchange(name, factory)
        if exch is None:
            continue
        try:
            sym = SYMBOL_MAP.get(name, {}).get(symbol, symbol)
            raw = exch.fetch_ohlcv(sym, timeframe=timeframe, limit=limit)
            if not raw or len(raw) < 10:
                continue
            df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume"])
            df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
            _working_exchange = name
            print(f"[DATA] {symbol} {timeframe}: {len(df)} candles via {name}")
            return df
        except Exception as e:
            print(f"[WARN] {name} failed for {symbol}: {e}")
            continue

    print(f"[ERROR] All exchanges failed for {symbol} {timeframe}")
    return pd.DataFrame()


def get_session_info() -> dict:
    hour = datetime.now(timezone.utc).hour
    for start, end in HIGH_LIQUIDITY_SESSIONS:
        if start <= hour < end:
            return {"name": "US/EU Overlap", "liquidity": "high", "emoji": "🔴"}
    for start, end in LOW_LIQUIDITY_SESSIONS:
        if start <= hour < end:
            return {"name": "Asian Session", "liquidity": "low", "emoji": "🔵"}
    return {"name": "Standard Session", "liquidity": "medium", "emoji": "🟡"}


def get_volatility_state(df: pd.DataFrame) -> str:
    if df.empty or len(df) < 20:
        return "unknown"
    atr = calculate_atr(df, ATR_PERIOD)
    if atr is None or atr.isna().all():
        return "unknown"
    current_atr = atr.iloc[-1]
    avg_atr     = atr.tail(50).mean()
    ratio = current_atr / avg_atr if avg_atr > 0 else 1.0
    if ratio < 0.8:   return "low"
    elif ratio < 1.4: return "medium"
    else:             return "high"


def get_btc_market_context(exchange=None) -> dict:
    df = fetch_ohlcv(None, "BTC/USDT", "15m", limit=100)
    if df.empty:
        return {
            "trend": "unknown", "rsi": None, "volatility": "unknown",
            "mode": "caution", "mode_emoji": "⚠️",
            "description": "BTC data unavailable — signals paused",
            "trend_emoji": "↔️", "price": 0,
        }
    ema_fast   = calculate_ema(df, 5)
    ema_slow   = calculate_ema(df, 12)
    rsi        = calculate_rsi(df, 14)
    volatility = get_volatility_state(df)
    last_fast  = ema_fast.iloc[-1]
    last_slow  = ema_slow.iloc[-1]
    last_rsi   = rsi.iloc[-1] if rsi is not None else 50

    if last_fast > last_slow and last_rsi > 52:
        trend, trend_emoji = "uptrend",   "📈"
    elif last_fast < last_slow and last_rsi < 48:
        trend, trend_emoji = "downtrend", "📉"
    else:
        trend, trend_emoji = "ranging",   "↔️"

    if volatility == "high":
        mode, mode_emoji, mode_desc = "suppressed", "🔴", "HIGH VOLATILITY — Signals suppressed"
    elif trend in ("uptrend", "downtrend"):
        mode, mode_emoji, mode_desc = "favorable",  "✅", f"FAVORABLE — {trend.capitalize()} active"
    else:
        mode, mode_emoji, mode_desc = "caution",    "🟡", "CAUTION — Mixed signals"

    return {
        "trend": trend, "trend_emoji": trend_emoji,
        "rsi": round(last_rsi, 1), "volatility": volatility,
        "mode": mode, "mode_emoji": mode_emoji, "description": mode_desc,
        "price": df["close"].iloc[-1],
    }


def build_market_context_message(context: dict, session: dict) -> str:
    vol_emoji = {"low": "🟢", "medium": "🟡", "high": "🔴"}.get(context["volatility"], "⚪")
    return (
        f"🌐 *MARKET CONTEXT*\n"
        f"BTC Trend  : {context['trend_emoji']} {context['trend'].capitalize()}\n"
        f"BTC RSI    : {context['rsi']}\n"
        f"Volatility : {vol_emoji} {context['volatility'].capitalize()}\n"
        f"Session    : {session['emoji']} {session['name']}\n"
        f"Mode       : {context['mode_emoji']} {context['description']}"
    )
