"""
bot.py — Main Telegram bot
Commands: /start /stop /status /btc /eth /sol /bnb /xrp /settings /context
"""

import asyncio
import ccxt
from datetime import datetime, timezone
from telegram import Update, Bot
from telegram.ext import Application, CommandHandler, ContextTypes
from telegram.constants import ParseMode

from config import (
    TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID,
    COINS, SCAN_INTERVAL_SECONDS, SIGNAL_COOLDOWN_MINUTES, MIN_CONFLUENCE
)
from signal_engine import evaluate_coin, format_signal_message, get_coin_watch
from market_context import (
    get_btc_market_context, get_session_info,
    build_market_context_message, fetch_ohlcv
)

# ── State ──────────────────────────────────────────────────────────────────
bot_active        = False
last_signals: dict = {}
# Bybit — no geo-restrictions, works from any Railway server region
exchange = ccxt.bybit({"enableRateLimit": True})


# ── Helpers ────────────────────────────────────────────────────────────────

def is_on_cooldown(symbol: str, direction: str) -> bool:
    key = f"{symbol}_{direction}"
    if key not in last_signals:
        return False
    elapsed = (datetime.now(timezone.utc) - last_signals[key]).total_seconds() / 60
    return elapsed < SIGNAL_COOLDOWN_MINUTES


def mark_signal_sent(symbol: str, direction: str):
    key = f"{symbol}_{direction}"
    last_signals[key] = datetime.now(timezone.utc)


async def send_message(bot: Bot, text: str):
    try:
        await bot.send_message(
            chat_id=TELEGRAM_CHAT_ID,
            text=text,
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as e:
        print(f"[ERROR] send_message: {e}")


# ── Signal Scanner Loop ────────────────────────────────────────────────────

async def run_scanner(bot: Bot):
    global bot_active
    print("[SCANNER] Started signal scanner loop")

    while True:
        if not bot_active:
            await asyncio.sleep(10)
            continue

        try:
            session        = get_session_info()
            market_context = get_btc_market_context(exchange)

            if market_context["mode"] == "suppressed":
                print(f"[SCANNER] Market suppressed — skipping scan")
                await send_message(bot,
                    f"⛔ *MARKET SUPPRESSED*\n"
                    f"Extreme volatility detected. Signals paused until conditions normalize.\n"
                    f"🕐 {datetime.now(timezone.utc).strftime('%H:%M UTC')}"
                )
                await asyncio.sleep(SCAN_INTERVAL_SECONDS)
                continue

            signals_sent = 0
            watch_rows   = []

            for symbol in COINS:
                try:
                    sig = evaluate_coin(exchange, symbol, market_context, session)

                    if sig and not is_on_cooldown(symbol, sig["direction"]):
                        msg = format_signal_message(sig)
                        await send_message(bot, msg)
                        mark_signal_sent(symbol, sig["direction"])
                        print(f"[SIGNAL] {symbol} {sig['direction']} {sig['score']}/6 — sent")
                        signals_sent += 1
                        await asyncio.sleep(1)
                    else:
                        # Collect watch data for this coin
                        watch = get_coin_watch(exchange, symbol, market_context)
                        watch_rows.append(watch)
                        print(f"[SCAN] {symbol} — {watch.get('score', 0)}/6")

                except Exception as coin_err:
                    print(f"[ERROR] {symbol}: {coin_err}")

            # Send market watch for coins that didn't signal
            if watch_rows:
                now_utc = datetime.now(timezone.utc).strftime("%H:%M UTC")
                lines = []
                for w in watch_rows:
                    if w.get("error"):
                        lines.append(f"⚪ {w['symbol'].replace('USDT','/USDT'):12s} — data unavailable")
                        continue
                    score     = w["score"]
                    bar       = "✅" * score + "⬜" * (6 - score)
                    vol_tag   = "🔥 Vol!" if w["vol_spike"] else "Vol ok"
                    close_tag = " ← *Watch*" if score >= 3 else ""
                    lines.append(
                        f"{w['ema_emoji']} `{w['symbol'].replace('USDT','/USDT'):<9}` "
                        f"RSI {w['rsi']:5.1f}  {w['ema_state']:<4}  {vol_tag}  "
                        f"{bar} {score}/6{close_tag}"
                    )

                mode_emoji = market_context.get("mode_emoji", "✅")
                mode_desc  = market_context.get("description", "")

                watch_msg = (
                    f"👁 *MARKET WATCH — {now_utc}*\n\n"
                    + "\n".join(lines)
                    + f"\n\n{mode_emoji} {mode_desc}"
                    + f"\nSession: {session['emoji']} {session['name']}"
                )
                await send_message(bot, watch_msg)

        except Exception as loop_err:
            print(f"[ERROR] Scanner loop: {loop_err}")

        await asyncio.sleep(SCAN_INTERVAL_SECONDS)


# ── Telegram Command Handlers ──────────────────────────────────────────────

async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    global bot_active
    bot_active = True
    await update.message.reply_text(
        "✅ *Signal Bot ACTIVATED*\n\n"
        "Scanning BTC, ETH, SOL, BNB, XRP every 5 minutes.\n"
        "Signals fire when 4+ confluence factors align.\n\n"
        "Commands:\n"
        "/stop — Pause signals\n"
        "/status — Current bot status\n"
        "/context — BTC market context\n"
        "/btc /eth /sol /bnb /xrp — Snapshot any coin\n"
        "/settings — View current settings",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_stop(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    global bot_active
    bot_active = False
    await update.message.reply_text(
        "⏸ *Signal Bot PAUSED*\n\nSend /start to reactivate.",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    status = "🟢 ACTIVE" if bot_active else "⏸ PAUSED"
    session = get_session_info()

    cooldown_lines = ""
    if last_signals:
        for key, ts in last_signals.items():
            elapsed = round((datetime.now(timezone.utc) - ts).total_seconds() / 60, 1)
            cooldown_lines += f"  • {key}: {elapsed}m ago\n"
    else:
        cooldown_lines = "  None yet\n"

    await update.message.reply_text(
        f"📊 *BOT STATUS*\n\n"
        f"State    : {status}\n"
        f"Session  : {session['emoji']} {session['name']}\n"
        f"Interval : Every 5 minutes\n"
        f"Coins    : {', '.join(COINS)}\n\n"
        f"*Recent Signals:*\n{cooldown_lines}",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_context(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    session        = get_session_info()
    market_context = get_btc_market_context(exchange)
    msg = build_market_context_message(market_context, session)
    await update.message.reply_text(msg, parse_mode=ParseMode.MARKDOWN)


async def cmd_snapshot(update: Update, ctx: ContextTypes.DEFAULT_TYPE, symbol: str):
    """On-demand indicator snapshot for a coin."""
    session        = get_session_info()
    market_context = get_btc_market_context(exchange)

    await update.message.reply_text(f"🔍 Scanning {symbol}...")

    sig = evaluate_coin(exchange, symbol, market_context, session)

    if sig:
        msg = format_signal_message(sig)
        await update.message.reply_text(
            f"📸 *SNAPSHOT (not live signal)*\n\n" + msg,
            parse_mode=ParseMode.MARKDOWN
        )
    else:
        from indicators import calculate_rsi, calculate_ema
        from market_context import fetch_ohlcv
        df = fetch_ohlcv(exchange, symbol.replace("USDT", "/USDT"), "5m", limit=50)
        rsi = calculate_rsi(df, 14)
        ema5 = calculate_ema(df, 5).iloc[-1]
        ema12 = calculate_ema(df, 12).iloc[-1]
        last_rsi = round(rsi.iloc[-1], 1) if rsi is not None else "N/A"
        price = df["close"].iloc[-1]

        await update.message.reply_text(
            f"📸 *{symbol.replace('USDT','/USDT')} Snapshot*\n\n"
            f"Price  : `{price}`\n"
            f"RSI    : `{last_rsi}`\n"
            f"EMA5   : `{round(ema5,4)}`\n"
            f"EMA12  : `{round(ema12,4)}`\n"
            f"Signal : ❌ No signal (confluence below {MIN_CONFLUENCE}/6)",
            parse_mode=ParseMode.MARKDOWN
        )


async def cmd_btc(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await cmd_snapshot(update, ctx, "BTCUSDT")

async def cmd_eth(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await cmd_snapshot(update, ctx, "ETHUSDT")

async def cmd_sol(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await cmd_snapshot(update, ctx, "SOLUSDT")

async def cmd_bnb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await cmd_snapshot(update, ctx, "BNBUSDT")

async def cmd_xrp(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await cmd_snapshot(update, ctx, "XRPUSDT")


async def cmd_settings(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    from config import (
        TIMEFRAME, HTF_TIMEFRAME, MIN_CONFLUENCE,
        RISK_PER_TRADE_PCT, SIGNAL_COOLDOWN_MINUTES, MAX_LEVERAGE_ABSOLUTE
    )
    await update.message.reply_text(
        f"⚙️ *CURRENT SETTINGS*\n\n"
        f"Timeframe        : {TIMEFRAME} (HTF: {HTF_TIMEFRAME})\n"
        f"Min Confluence   : {MIN_CONFLUENCE}/6\n"
        f"Risk Per Trade   : {RISK_PER_TRADE_PCT}%\n"
        f"Signal Cooldown  : {SIGNAL_COOLDOWN_MINUTES} mins\n"
        f"Max Leverage     : {MAX_LEVERAGE_ABSOLUTE}x\n"
        f"Tracked Coins    : {', '.join(COINS)}\n\n"
        f"_To change settings, edit config.py and redeploy._",
        parse_mode=ParseMode.MARKDOWN,
    )


# ── Entry Point ────────────────────────────────────────────────────────────

async def main():
    # First, forcefully clear any existing webhook/polling sessions
    import httpx
    try:
        async with httpx.AsyncClient() as client:
            await client.get(
                f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/deleteWebhook",
                params={"drop_pending_updates": "true"},
                timeout=10,
            )
            print("[INIT] Cleared existing Telegram sessions")
    except Exception as e:
        print(f"[INIT] Could not clear sessions (non-fatal): {e}")

    # Wait to ensure old polling sessions expire on Telegram's side
    await asyncio.sleep(5)

    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

    app.add_handler(CommandHandler("start",    cmd_start))
    app.add_handler(CommandHandler("stop",     cmd_stop))
    app.add_handler(CommandHandler("status",   cmd_status))
    app.add_handler(CommandHandler("context",  cmd_context))
    app.add_handler(CommandHandler("btc",      cmd_btc))
    app.add_handler(CommandHandler("eth",      cmd_eth))
    app.add_handler(CommandHandler("sol",      cmd_sol))
    app.add_handler(CommandHandler("bnb",      cmd_bnb))
    app.add_handler(CommandHandler("xrp",      cmd_xrp))
    app.add_handler(CommandHandler("settings", cmd_settings))

    await app.initialize()
    await app.start()
    await app.updater.start_polling(
        drop_pending_updates=True,
        allowed_updates=["message"],
    )

    print("[INIT] Bot polling started successfully")

    # Run scanner as a background task alongside polling
    scanner_task = asyncio.create_task(run_scanner(app.bot))

    try:
        await scanner_task
    except asyncio.CancelledError:
        pass
    finally:
        await app.updater.stop()
        await app.stop()
        await app.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
