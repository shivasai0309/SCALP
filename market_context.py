"""
market_context.py — Market health layer using yfinance
yfinance works from any server — no geo-restrictions, no API key needed.
"""

import yfinance as yf
import pandas as pd
from datetime import datetime, timezone
from indicators import calculate_ema, calculate_rsi, calculate_atr, calculate_volume_ma
from config import HIGH_LIQUIDITY_SESSIONS, LOW_LIQUIDITY_SESSIONS, ATR_PERIOD

# Symbol mapping: our format → yfinance format
YF_SYMBOLS = {
    "BTC/USDT":  "BTC-USD",
    "ETH/USDT":  "ETH-USD",
    "SOL/USDT":  "SOL-USD",
    "BNB/USDT":  "BNB-USD",
    "XRP/USDT":  "XRP-USD",
}

# Timeframe mapping: our format → yfinance interval
YF_INTERVALS = {
    "5m":  "5m",
    "15m": "15m",
    "1h":  "1h",
}

# Limit → period mapping for yfinance
def _limit_to_period(timeframe: str, limit: int) -> str:
    """Convert candle limit to yfinance period string."""
    minutes = {"5m": 5, "15m": 15, "1h": 60}.get(timeframe, 5)
    total_minutes = minutes * limit
    if total_minutes <= 60 * 24:
        return "1d"
    elif total_minutes <= 60 * 24 * 5:
        return "5d"
    elif total_minutes <= 60 * 24 * 30:
        return "1mo"
    return "3mo"


def fetch_ohlcv(exchange, symbol: str, timeframe: str, limit: int = 100) -> pd.DataFrame:
    """
    Fetch OHLCV data using yfinance.
    The `exchange` parameter is kept for API compatibility but not used.
    """
    try:
        yf_symbol   = YF_SYMBOLS.get(symbol, symbol.replace("/", "-").replace("USDT", "-USD"))
        yf_interval = YF_INTERVALS.get(timeframe, timeframe)
        period      = _limit_to_period(timeframe, limit)

        ticker = yf.Ticker(yf_symbol)
        raw    = ticker.history(period=period, interval=yf_interval)

        if raw.empty:
            print(f"[ERROR] fetch_ohlcv {symbol}: empty response from yfinance")
            return pd.DataFrame()

        df = raw.reset_index()
        df = df.rename(columns={
            "Datetime":  "timestamp",
            "Date":      "timestamp",
            "Open":      "open",
            "High":      "high",
            "Low":       "low",
            "Close":     "close",
            "Volume":    "volume",
        })

        df = df[["timestamp", "open", "high", "low", "close", "volume"]].copy()
        df = df.tail(limit).reset_index(drop=True)
        print(f"[DATA] {symbol} {timeframe}: {len(df)} candles fetched")
        return df

    except Exception as e:
        print(f"[ERROR] fetch_ohlcv {symbol} {timeframe}: {e}")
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

    last_fast = ema_fast.iloc[-1]
    last_slow = ema_slow.iloc[-1]
    last_rsi  = rsi.iloc[-1] if rsi is not None else 50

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
