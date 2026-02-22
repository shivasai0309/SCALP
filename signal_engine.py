"""
signal_engine.py — CFL Model (Confluence Filter Logic)
Evaluates all 6 confluence factors and scores each coin for LONG/SHORT signals.
Fires signal only when MIN_CONFLUENCE threshold is met.
"""

import pandas as pd
from indicators import (
    calculate_ema, calculate_rsi, calculate_macd,
    calculate_vwap, calculate_atr, calculate_volume_ma,
    detect_support_resistance, is_near_level, detect_macd_divergence,
)
from market_context import fetch_ohlcv, get_btc_market_context, get_session_info
from leverage import calculate_leverage, format_leverage_block
from config import (
    EMA_FAST, EMA_SLOW, RSI_PERIOD, RSI_MIDLINE,
    VOLUME_SPIKE_MULTIPLIER, SR_ZONE_PCT, MIN_CONFLUENCE,
    RISK_PER_TRADE_PCT, ATR_PERIOD,
)
from datetime import datetime, timezone


def evaluate_coin(exchange, symbol: str, market_context: dict, session: dict):
    """
    Run the full CFL model on a single coin.
    Returns a signal dict if threshold met, else None.
    """

    # Fetch 5m candles (primary)
    df = fetch_ohlcv(exchange, symbol.replace("USDT", "/USDT"), "5m", limit=150)
    if df.empty or len(df) < 50:
        return None

    # --- Indicator Calculations ---
    ema_fast  = calculate_ema(df, EMA_FAST)
    ema_slow  = calculate_ema(df, EMA_SLOW)
    rsi       = calculate_rsi(df, RSI_PERIOD)
    macd_df   = calculate_macd(df)
    vwap      = calculate_vwap(df)
    vol_ma    = calculate_volume_ma(df, 20)
    atr       = calculate_atr(df, ATR_PERIOD)
    sr        = detect_support_resistance(df, lookback=60)

    # Latest values
    last_close  = df["close"].iloc[-1]
    last_vol    = df["volume"].iloc[-1]
    last_ema_f  = ema_fast.iloc[-1]
    last_ema_s  = ema_slow.iloc[-1]
    prev_ema_f  = ema_fast.iloc[-2]
    prev_ema_s  = ema_slow.iloc[-2]
    last_rsi    = rsi.iloc[-1] if rsi is not None and not rsi.isna().all() else 50
    last_vwap   = vwap.iloc[-1]
    last_vol_ma = vol_ma.iloc[-1]
    last_atr    = atr.iloc[-1] if atr is not None and not atr.isna().all() else 0

    # MACD histogram
    macd_hist_col = [c for c in macd_df.columns if "MACDh" in c]
    macd_sig_col  = [c for c in macd_df.columns if c.startswith("MACD_") and "MACDh" not in c and "MACDs" not in c]

    last_macd_hist = macd_df[macd_hist_col[0]].iloc[-1] if macd_hist_col else 0
    prev_macd_hist = macd_df[macd_hist_col[0]].iloc[-2] if macd_hist_col else 0

    if macd_hist_col:
        merged_df = pd.concat([df, macd_df], axis=1)
        divergence = detect_macd_divergence(merged_df, macd_col=macd_hist_col[0])
    else:
        divergence = "none"

    volume_spike = last_vol >= (last_vol_ma * VOLUME_SPIKE_MULTIPLIER)

    # ================================================================
    # SCORE LONG CONDITIONS
    # ================================================================
    long_factors = {}

    # Factor 1: EMA crossover (fast crosses above slow) or fast above slow with upward slope
    ema_bullish = (
        (prev_ema_f <= prev_ema_s and last_ema_f > last_ema_s) or  # fresh crossover
        (last_ema_f > last_ema_s and last_ema_f > prev_ema_f)       # fast above, sloping up
    )
    long_factors["EMA 5/12 bullish cross"] = ema_bullish

    # Factor 2: RSI above midline and not overbought
    rsi_bullish = RSI_MIDLINE < last_rsi < 70
    long_factors[f"RSI {round(last_rsi,1)} — above midline"] = rsi_bullish

    # Factor 3: Price above VWAP
    above_vwap = last_close > last_vwap
    long_factors["Price above VWAP"] = above_vwap

    # Factor 4: MACD histogram turning positive or rising
    macd_bullish = last_macd_hist > 0 or (last_macd_hist > prev_macd_hist and divergence == "bullish")
    long_factors["MACD bullish / divergence"] = macd_bullish

    # Factor 5: Volume spike
    long_factors[f"Volume spike {round(last_vol/last_vol_ma,1)}x avg"] = volume_spike

    # Factor 6: Near support zone
    near_support = is_near_level(last_close, sr["support"], SR_ZONE_PCT)
    long_factors["Near support zone"] = near_support

    # ================================================================
    # SCORE SHORT CONDITIONS
    # ================================================================
    short_factors = {}

    ema_bearish = (
        (prev_ema_f >= prev_ema_s and last_ema_f < last_ema_s) or
        (last_ema_f < last_ema_s and last_ema_f < prev_ema_f)
    )
    short_factors["EMA 5/12 bearish cross"] = ema_bearish

    rsi_bearish = 30 < last_rsi < RSI_MIDLINE
    short_factors[f"RSI {round(last_rsi,1)} — below midline"] = rsi_bearish

    below_vwap = last_close < last_vwap
    short_factors["Price below VWAP"] = below_vwap

    macd_bearish = last_macd_hist < 0 or (last_macd_hist < prev_macd_hist and divergence == "bearish")
    short_factors["MACD bearish / divergence"] = macd_bearish

    short_factors[f"Volume spike {round(last_vol/last_vol_ma,1)}x avg"] = volume_spike

    near_resistance = is_near_level(last_close, sr["resistance"], SR_ZONE_PCT)
    short_factors["Near resistance zone"] = near_resistance

    # ================================================================
    # DETERMINE SIGNAL DIRECTION
    # ================================================================
    long_score  = sum(long_factors.values())
    short_score = sum(short_factors.values())

    # BTC alignment check for altcoins
    btc_trend = market_context.get("trend", "ranging")
    is_btc    = "BTC" in symbol

    if not is_btc:
        if btc_trend == "downtrend" and long_score >= short_score:
            long_score  = max(0, long_score - 1)   # penalise longs in BTC downtrend
        if btc_trend == "uptrend" and short_score >= long_score:
            short_score = max(0, short_score - 1)  # penalise shorts in BTC uptrend

    # Market mode suppression
    if market_context.get("mode") == "suppressed":
        return None  # No signals in extreme volatility

    required = MIN_CONFLUENCE
    if market_context.get("mode") == "caution":
        required = 5  # stricter in caution mode

    # Pick best direction
    if long_score >= required and long_score >= short_score:
        direction = "LONG"
        factors   = long_factors
        score     = long_score
    elif short_score >= required and short_score > long_score:
        direction = "SHORT"
        factors   = short_factors
        score     = short_score
    else:
        return None  # Not enough confluence

    # ================================================================
    # BUILD TRADE LEVELS
    # ================================================================
    atr_val = last_atr if last_atr > 0 else last_close * 0.003

    if direction == "LONG":
        entry_low  = round(last_close * 0.9998, 4)
        entry_high = round(last_close * 1.0002, 4)
        stop_loss  = round(last_close - (atr_val * 1.2), 4)
        tp1        = round(last_close + (atr_val * 1.5), 4)
        tp2        = round(last_close + (atr_val * 3.0), 4)
    else:
        entry_low  = round(last_close * 0.9998, 4)
        entry_high = round(last_close * 1.0002, 4)
        stop_loss  = round(last_close + (atr_val * 1.2), 4)
        tp1        = round(last_close - (atr_val * 1.5), 4)
        tp2        = round(last_close - (atr_val * 3.0), 4)

    tp1_pct = round(abs(tp1 - last_close) / last_close * 100, 2)
    tp2_pct = round(abs(tp2 - last_close) / last_close * 100, 2)
    sl_pct  = round(abs(stop_loss - last_close) / last_close * 100, 2)
    rr1     = round(tp1_pct / sl_pct, 1) if sl_pct > 0 else 0
    rr2     = round(tp2_pct / sl_pct, 1) if sl_pct > 0 else 0

    # Leverage
    lev = calculate_leverage(
        entry_price=last_close,
        stop_loss=stop_loss,
        confidence=score,
        volatility=market_context.get("volatility", "medium"),
        session_liquidity=session.get("liquidity", "medium"),
    )

    return {
        "symbol":      symbol,
        "direction":   direction,
        "score":       score,
        "factors":     factors,
        "entry_low":   entry_low,
        "entry_high":  entry_high,
        "stop_loss":   stop_loss,
        "tp1":         tp1,
        "tp2":         tp2,
        "tp1_pct":     tp1_pct,
        "tp2_pct":     tp2_pct,
        "sl_pct":      sl_pct,
        "rr1":         rr1,
        "rr2":         rr2,
        "leverage":    lev,
        "btc_trend":   btc_trend,
        "volatility":  market_context.get("volatility", "medium"),
        "session":     session,
        "market_mode": market_context.get("mode", "favorable"),
    }


def format_signal_message(sig: dict) -> str:
    """Format a signal dict into a clean Telegram message."""
    dir_emoji   = "🟢" if sig["direction"] == "LONG" else "🔴"
    score       = sig["score"]
    total       = 6
    conf_bar    = "✅" * score + "⬜" * (total - score)

    # Factor list
    factor_lines = ""
    for name, hit in sig["factors"].items():
        factor_lines += f"{'✅' if hit else '⬜'} {name}\n"

    # BTC alignment warning
    btc_warning = ""
    if "BTC" not in sig["symbol"]:
        if sig["direction"] == "LONG" and sig["btc_trend"] == "downtrend":
            btc_warning = "⚠️ BTC in downtrend — trade with extra caution\n"
        elif sig["direction"] == "SHORT" and sig["btc_trend"] == "uptrend":
            btc_warning = "⚠️ BTC in uptrend — trade with extra caution\n"

    lev_block = format_leverage_block(sig["leverage"])

    now_utc = datetime.now(timezone.utc).strftime("%H:%M UTC")

    vol_emoji = {"low": "🟢", "medium": "🟡", "high": "🔴"}.get(sig["volatility"], "⚪")

    coin_display = sig["symbol"].replace("USDT", "/USDT")

    msg = (
        f"⚡ *SCALP SIGNAL — {coin_display}*\n\n"
        f"Direction  : {dir_emoji} *{sig['direction']}*\n"
        f"Timeframe  : 5m\n"
        f"Confidence : {score}/{total}  {conf_bar}\n\n"
        f"Entry Zone : `{sig['entry_low']} – {sig['entry_high']}`\n"
        f"Target 1   : `{sig['tp1']}`  (+{sig['tp1_pct']}%)\n"
        f"Target 2   : `{sig['tp2']}`  (+{sig['tp2_pct']}%)\n"
        f"Stop Loss  : `{sig['stop_loss']}`  (-{sig['sl_pct']}%)\n"
        f"R:R        : 1:{sig['rr1']} → 1:{sig['rr2']}\n\n"
        f"*Confluence Factors:*\n"
        f"{factor_lines}\n"
        f"HTF Bias   : {'📈' if sig['btc_trend'] == 'uptrend' else '📉' if sig['btc_trend'] == 'downtrend' else '↔️'} BTC {sig['btc_trend'].capitalize()}\n"
        f"Volatility : {vol_emoji} {sig['volatility'].capitalize()}\n"
        f"Session    : {sig['session']['emoji']} {sig['session']['name']}\n"
        f"{btc_warning}"
        f"{lev_block}\n\n"
        f"⚠️ *Wait for candle CLOSE before entry*\n"
        f"🕐 Signal Time: {now_utc}"
    )
    return msg


def get_coin_watch(exchange, symbol: str, market_context: dict) -> dict:
    """
    Quick snapshot of a coin's current indicator state for Market Watch.
    Returns a lightweight dict — no full signal calculation needed.
    """
    from market_context import fetch_ohlcv

    df = fetch_ohlcv(exchange, symbol.replace("USDT", "/USDT"), "5m", limit=60)
    if df.empty or len(df) < 30:
        return {"symbol": symbol, "error": True}

    ema_fast   = calculate_ema(df, EMA_FAST)
    ema_slow   = calculate_ema(df, EMA_SLOW)
    rsi        = calculate_rsi(df, RSI_PERIOD)
    vol_ma     = calculate_volume_ma(df, 20)
    macd_df    = calculate_macd(df)
    vwap       = calculate_vwap(df)
    sr         = detect_support_resistance(df, lookback=60)

    last_close  = df["close"].iloc[-1]
    last_fast   = ema_fast.iloc[-1]
    last_slow   = ema_slow.iloc[-1]
    prev_fast   = ema_fast.iloc[-2]
    last_rsi    = round(rsi.iloc[-1], 1)
    last_vol    = df["volume"].iloc[-1]
    last_vol_ma = vol_ma.iloc[-1]
    last_vwap   = vwap.iloc[-1]

    macd_hist_col = [c for c in macd_df.columns if "MACDh" in c]
    last_macd_hist = macd_df[macd_hist_col[0]].iloc[-1] if macd_hist_col else 0
    prev_macd_hist = macd_df[macd_hist_col[0]].iloc[-2] if macd_hist_col else 0

    volume_spike = last_vol >= (last_vol_ma * VOLUME_SPIKE_MULTIPLIER)

    # EMA direction
    if last_fast > last_slow and last_fast > prev_fast:
        ema_state = "Bull"
        ema_emoji = "📈"
    elif last_fast < last_slow and last_fast < prev_fast:
        ema_state = "Bear"
        ema_emoji = "📉"
    else:
        ema_state = "Flat"
        ema_emoji = "↔️"

    # Quick confluence score (long biased)
    long_score = sum([
        last_fast > last_slow,
        RSI_MIDLINE < last_rsi < 70,
        last_close > last_vwap,
        last_macd_hist > 0,
        volume_spike,
        is_near_level(last_close, sr["support"], SR_ZONE_PCT),
    ])

    # Short confluence score
    short_score = sum([
        last_fast < last_slow,
        30 < last_rsi < RSI_MIDLINE,
        last_close < last_vwap,
        last_macd_hist < 0,
        volume_spike,
        is_near_level(last_close, sr["resistance"], SR_ZONE_PCT),
    ])

    best_score = max(long_score, short_score)
    bias = "LONG" if long_score >= short_score else "SHORT"

    return {
        "symbol":      symbol,
        "error":       False,
        "rsi":         last_rsi,
        "ema_state":   ema_state,
        "ema_emoji":   ema_emoji,
        "vol_spike":   volume_spike,
        "score":       best_score,
        "bias":        bias,
        "price":       round(last_close, 4),
    }
