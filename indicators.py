"""
indicators.py — All technical indicator calculations
Uses pandas + pandas_ta for reliability
"""

import pandas as pd
import pandas_ta as ta
import numpy as np


def calculate_ema(df: pd.DataFrame, period: int) -> pd.Series:
    return df["close"].ewm(span=period, adjust=False).mean()


def calculate_rsi(df: pd.DataFrame, period: int = 14) -> pd.Series:
    return ta.rsi(df["close"], length=period)


def calculate_macd(df: pd.DataFrame):
    macd = ta.macd(df["close"], fast=12, slow=26, signal=9)
    return macd  # Returns DataFrame with MACD_12_26_9, MACDh_12_26_9, MACDs_12_26_9


def calculate_vwap(df: pd.DataFrame) -> pd.Series:
    """VWAP — typical price * volume / cumulative volume"""
    typical_price = (df["high"] + df["low"] + df["close"]) / 3
    cumulative_tp_vol = (typical_price * df["volume"]).cumsum()
    cumulative_vol = df["volume"].cumsum()
    return cumulative_tp_vol / cumulative_vol


def calculate_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    return ta.atr(df["high"], df["low"], df["close"], length=period)


def calculate_volume_ma(df: pd.DataFrame, period: int = 20) -> pd.Series:
    return df["volume"].rolling(window=period).mean()


def detect_support_resistance(df: pd.DataFrame, lookback: int = 50) -> dict:
    """
    Simple S/R detection using recent swing highs and lows.
    Returns dict with lists of support and resistance price levels.
    """
    recent = df.tail(lookback)
    highs = []
    lows  = []

    for i in range(2, len(recent) - 2):
        # Swing high
        if (recent["high"].iloc[i] > recent["high"].iloc[i-1] and
            recent["high"].iloc[i] > recent["high"].iloc[i-2] and
            recent["high"].iloc[i] > recent["high"].iloc[i+1] and
            recent["high"].iloc[i] > recent["high"].iloc[i+2]):
            highs.append(recent["high"].iloc[i])

        # Swing low
        if (recent["low"].iloc[i] < recent["low"].iloc[i-1] and
            recent["low"].iloc[i] < recent["low"].iloc[i-2] and
            recent["low"].iloc[i] < recent["low"].iloc[i+1] and
            recent["low"].iloc[i] < recent["low"].iloc[i+2]):
            lows.append(recent["low"].iloc[i])

    return {"resistance": highs, "support": lows}


def is_near_level(price: float, levels: list, zone_pct: float = 0.3) -> bool:
    """Check if price is within zone_pct% of any level in the list."""
    for level in levels:
        if abs(price - level) / level * 100 <= zone_pct:
            return True
    return False


def detect_macd_divergence(df: pd.DataFrame, macd_col: str = "MACDh_12_26_9") -> str:
    """
    Simple divergence check on last 3 candles.
    Returns 'bullish', 'bearish', or 'none'
    """
    if len(df) < 5:
        return "none"

    prices = df["close"].values[-5:]
    hist   = df[macd_col].values[-5:]

    # Bullish: price lower low, MACD higher low
    if prices[-1] < prices[-3] and hist[-1] > hist[-3]:
        return "bullish"

    # Bearish: price higher high, MACD lower high
    if prices[-1] > prices[-3] and hist[-1] < hist[-3]:
        return "bearish"

    return "none"
