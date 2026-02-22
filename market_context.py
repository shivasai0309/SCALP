"""
market_context.py — Overall market health layer
Checks BTC trend, volatility state, and session before any signal is evaluated.
This is Layer 0 of the CFL Model.
"""

import ccxt
import pandas as pd
from datetime import datetime, timezone
from indicators import calculate_ema, calculate_rsi, calculate_atr, calculate_volume_ma
from config import HIGH_LIQUIDITY_SESSIONS, LOW_LIQUIDITY_SESSIONS, ATR_PERIOD

# Bybit has no geo-restrictions — works from Railway US servers
def create_exchange():
    return ccxt.bybit({"enableRateLimit": True})


def fetch_ohlcv(exchange, symbol: str, timeframe: str, limit: int = 100) -> pd.DataFrame:
    """Fetch OHLCV candles from Binance and return as DataFrame."""
    try:
        raw = exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
        df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
        return df
    except Exception as e:
        print(f"[ERROR] fetch_ohlcv {symbol} {timeframe}: {e}")
        return pd.DataFrame()


def get_session_info() -> dict:
    """Return current session name and liquidity level."""
    hour = datetime.now(timezone.utc).hour

    for start, end in HIGH_LIQUIDITY_SESSIONS:
        if start <= hour < end:
            return {"name": "🔴 US/EU Overlap", "liquidity": "high", "emoji": "🔴"}

    for start, end in LOW_LIQUIDITY_SESSIONS:
        if start <= hour < end:
            return {"name": "🔵 Asian Session", "liquidity": "low", "emoji": "🔵"}

    return {"name": "🟡 Standard Session", "liquidity": "medium", "emoji": "🟡"}


def get_volatility_state(df: pd.DataFrame) -> str:
    """
    Classify ATR as low / medium / high relative to its own 50-period average.
    """
    if df.empty or len(df) < 20:
        return "unknown"

    atr = calculate_atr(df, ATR_PERIOD)
    if atr is None or atr.isna().all():
        return "unknown"

    current_atr = atr.iloc[-1]
    avg_atr     = atr.tail(50).mean()

    ratio = current_atr / avg_atr if avg_atr > 0 else 1.0

    if ratio < 0.8:
        return "low"
    elif ratio < 1.4:
        return "medium"
    else:
        return "high"


def get_btc_market_context(exchange) -> dict:
    """
    Fetch BTC 15m data and return full market context.
    Returns dict with trend, rsi, volatility, mode, and description.
    """
    df = fetch_ohlcv(exchange, "BTC/USDT", "15m", limit=100)

    if df.empty:
        return {
            "trend": "unknown",
            "rsi": None,
            "volatility": "unknown",
            "mode": "caution",
            "emoji": "⚠️",
            "description": "BTC data unavailable — signals paused"
        }

    ema_fast = calculate_ema(df, 5)
    ema_slow = calculate_ema(df, 12)
    rsi      = calculate_rsi(df, 14)
    volatility = get_volatility_state(df)

    last_price  = df["close"].iloc[-1]
    last_fast   = ema_fast.iloc[-1]
    last_slow   = ema_slow.iloc[-1]
    prev_fast   = ema_fast.iloc[-2]
    prev_slow   = ema_slow.iloc[-2]
    last_rsi    = rsi.iloc[-1] if rsi is not None else 50

    # Trend detection
    if last_fast > last_slow and last_rsi > 52:
        trend = "uptrend"
        trend_emoji = "📈"
    elif last_fast < last_slow and last_rsi < 48:
        trend = "downtrend"
        trend_emoji = "📉"
    else:
        trend = "ranging"
        trend_emoji = "↔️"

    # Market mode
    if volatility == "high":
        mode = "suppressed"
        mode_emoji = "🔴"
        mode_desc = "HIGH VOLATILITY — Signals suppressed"
    elif trend == "ranging" and volatility == "low":
        mode = "favorable"
        mode_emoji = "✅"
        mode_desc = "FAVORABLE — Range conditions, both directions valid"
    elif trend in ("uptrend", "downtrend"):
        mode = "favorable"
        mode_emoji = "✅"
        mode_desc = f"FAVORABLE — {trend.capitalize()} active"
    else:
        mode = "caution"
        mode_emoji = "🟡"
        mode_desc = "CAUTION — Mixed signals, only high-confluence trades"

    return {
        "trend": trend,
        "trend_emoji": trend_emoji,
        "rsi": round(last_rsi, 1),
        "volatility": volatility,
        "mode": mode,
        "mode_emoji": mode_emoji,
        "description": mode_desc,
        "price": last_price,
    }


def build_market_context_message(context: dict, session: dict) -> str:
    """Format the market context block for Telegram."""
    vol_emoji = {"low": "🟢", "medium": "🟡", "high": "🔴"}.get(context["volatility"], "⚪")

    return (
        f"🌐 *MARKET CONTEXT*\n"
        f"BTC Trend   : {context['trend_emoji']} {context['trend'].capitalize()}\n"
        f"BTC RSI     : {context['rsi']}\n"
        f"Volatility  : {vol_emoji} {context['volatility'].capitalize()}\n"
        f"Session     : {session['emoji']} {session['name']}\n"
        f"Mode        : {context['mode_emoji']} {context['description']}"
    )
