"""
indicators.py — All technical indicator calculations
Pure pandas + numpy implementation. No external TA library needed.
"""

import pandas as pd
import numpy as np


def calculate_ema(df: pd.DataFrame, period: int) -> pd.Series:
    return df["close"].ewm(span=period, adjust=False).mean()


def calculate_rsi(df: pd.DataFrame, period: int = 14) -> pd.Series:
    delta = df["close"].diff()
    gain  = delta.clip(lower=0)
    loss  = -delta.clip(upper=0)
    avg_gain = gain.ewm(com=period - 1, min_periods=period).mean()
    avg_loss = loss.ewm(com=period - 1, min_periods=period).mean()
    rs  = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return rsi.fillna(50)


def calculate_macd(df: pd.DataFrame):
    ema12  = df["close"].ewm(span=12, adjust=False).mean()
    ema26  = df["close"].ewm(span=26, adjust=False).mean()
    macd   = ema12 - ema26
    signal = macd.ewm(span=9, adjust=False).mean()
    hist   = macd - signal
    result = pd.DataFrame({
        "MACD_12_26_9":  macd,
        "MACDs_12_26_9": signal,
        "MACDh_12_26_9": hist,
    })
    return result


def calculate_vwap(df: pd.DataFrame) -> pd.Series:
    typical_price = (df["high"] + df["low"] + df["close"]) / 3
    cum_tp_vol    = (typical_price * df["volume"]).cumsum()
    cum_vol       = df["volume"].cumsum()
    return cum_tp_vol / cum_vol.replace(0, np.nan)


def calculate_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high       = df["high"]
    low        = df["low"]
    prev_close = df["close"].shift(1)
    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low  - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.ewm(com=period - 1, min_periods=period).mean()


def calculate_volume_ma(df: pd.DataFrame, period: int = 20) -> pd.Series:
    return df["volume"].rolling(window=period).mean()


def detect_support_resistance(df: pd.DataFrame, lookback: int = 50) -> dict:
    recent = df.tail(lookback).reset_index(drop=True)
    highs  = []
    lows   = []

    for i in range(2, len(recent) - 2):
        h = recent["high"].iloc
        l = recent["low"].iloc

        if h[i] > h[i-1] and h[i] > h[i-2] and h[i] > h[i+1] and h[i] > h[i+2]:
            highs.append(h[i])

        if l[i] < l[i-1] and l[i] < l[i-2] and l[i] < l[i+1] and l[i] < l[i+2]:
            lows.append(l[i])

    return {"resistance": highs, "support": lows}


def is_near_level(price: float, levels: list, zone_pct: float = 0.3) -> bool:
    for level in levels:
        if abs(price - level) / level * 100 <= zone_pct:
            return True
    return False


def detect_macd_divergence(df: pd.DataFrame, macd_col: str = "MACDh_12_26_9") -> str:
    if len(df) < 5 or macd_col not in df.columns:
        return "none"

    prices = df["close"].values[-5:]
    hist   = df[macd_col].values[-5:]

    if prices[-1] < prices[-3] and hist[-1] > hist[-3]:
        return "bullish"

    if prices[-1] > prices[-3] and hist[-1] < hist[-3]:
        return "bearish"

    return "none"
