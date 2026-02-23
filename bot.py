"""
bot.py — Telegram bot using WEBHOOK mode (no polling conflict possible)
"""

import asyncio
import os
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
bot_active     = False
last_signals   = {}
exchange       = None  # Data fetched via Kraken in market_context.py

# Railway always injects PORT — must use exactly this, no fallback to 8443
PORT        = int(os.environ.get("PORT", 8080))
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "")


# ── Helpers ────────────────────────────────────────────────────────────────

def is_on_cooldown(symbol, direction):
    key = f"{symbol}_{direction}"
    if key not in last_signals:
        return False
    elapsed = (datetime.now(timezone.utc) - last_signals[key]).total_seconds() / 60
    return elapsed < SIGNAL_COOLDOWN_MINUTES


def mark_signal_sent(symbol, direction):
    last_signals[f"{symbol}_{direction}"] = datetime.now(timezone.utc)


async def send_message(bot, text):
    try:
        await bot.send_message(
            chat_id=TELEGRAM_CHAT_ID,
            text=text,
            parse_mode=ParseMode.MARKDOWN,
        )
    except Exception as e:
        print(f"[ERROR] send_message: {e}")


# ── Scanner ────────────────────────────────────────────────────────────────

async def run_scanner(bot):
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
                await send_message(bot,
                    f"⛔ *MARKET SUPPRESSED*\n"
                    f"Extreme volatility detected. Signals paused.\n"
                    f"🕐 {datetime.now(timezone.utc).strftime('%H:%M UTC')}"
                )
                await asyncio.sleep(SCAN_INTERVAL_SECONDS)
                continue

            watch_rows = []

            for symbol in COINS:
                try:
                    sig = evaluate_coin(exchange, symbol, market_context, session)
                    if sig and not is_on_cooldown(symbol, sig["direction"]):
                        await send_message(bot, format_signal_message(sig))
                        mark_signal_sent(symbol, sig["direction"])
                        print(f"[SIGNAL] {symbol} {sig['direction']} {sig['score']}/6")
                        await asyncio.sleep(1)
                    else:
                        watch = get_coin_watch(exchange, symbol, market_context)
                        watch_rows.append(watch)
                        print(f"[SCAN] {symbol} — {watch.get('score', 0)}/6")
                except Exception as e:
                    print(f"[ERROR] {symbol}: {e}")

            if watch_rows:
                now_utc = datetime.now(timezone.utc).strftime("%H:%M UTC")
                lines = []
                for w in watch_rows:
                    if w.get("error"):
                        lines.append(f"⚪ {w['symbol'].replace('USDT','/USDT')} — unavailable")
                        continue
                    score    = w["score"]
                    bar      = "✅" * score + "⬜" * (6 - score)
                    vol_tag  = "🔥 Vol!" if w["vol_spike"] else "Vol ok"
                    watch_tag = " ← *Watch*" if score >= 3 else ""
                    lines.append(
                        f"{w['ema_emoji']} `{w['symbol'].replace('USDT','/USDT'):<9}` "
                        f"RSI {w['rsi']:5.1f}  {w['ema_state']:<4}  {vol_tag}  "
                        f"{bar} {score}/6{watch_tag}"
                    )
                mode_emoji = market_context.get("mode_emoji", "✅")
                mode_desc  = market_context.get("description", "")
                session_info = get_session_info()
                watch_msg = (
                    f"👁 *MARKET WATCH — {now_utc}*\n\n"
                    + "\n".join(lines)
                    + f"\n\n{mode_emoji} {mode_desc}"
                    + f"\nSession: {session_info['emoji']} {session_info['name']}"
                )
                await send_message(bot, watch_msg)

        except Exception as e:
            print(f"[ERROR] Scanner: {e}")

        await asyncio.sleep(SCAN_INTERVAL_SECONDS)


# ── Commands ───────────────────────────────────────────────────────────────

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
    await update.message.reply_text("⏸ *Signal Bot PAUSED*\n\nSend /start to reactivate.", parse_mode=ParseMode.MARKDOWN)

async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    status  = "🟢 ACTIVE" if bot_active else "⏸ PAUSED"
    session = get_session_info()
    cooldown_lines = ""
    if last_signals:
        for key, ts in last_signals.items():
            elapsed = round((datetime.now(timezone.utc) - ts).total_seconds() / 60, 1)
            cooldown_lines += f"  • {key}: {elapsed}m ago\n"
    else:
        cooldown_lines = "  None yet\n"
    await update.message.reply_text(
        f"📊 *BOT STATUS*\n\nState   : {status}\nSession : {session['emoji']} {session['name']}\n\n*Recent Signals:*\n{cooldown_lines}",
        parse_mode=ParseMode.MARKDOWN,
    )

async def cmd_context(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    session = get_session_info()
    mc      = get_btc_market_context(exchange)
    await update.message.reply_text(build_market_context_message(mc, session), parse_mode=ParseMode.MARKDOWN)

async def cmd_snapshot(update: Update, ctx: ContextTypes.DEFAULT_TYPE, symbol: str):
    session = get_session_info()
    mc      = get_btc_market_context(exchange)
    await update.message.reply_text(f"🔍 Scanning {symbol}...")
    sig = evaluate_coin(exchange, symbol, mc, session)
    if sig:
        await update.message.reply_text(f"📸 *SNAPSHOT*\n\n" + format_signal_message(sig), parse_mode=ParseMode.MARKDOWN)
    else:
        from indicators import calculate_rsi, calculate_ema
        df    = fetch_ohlcv(exchange, symbol.replace("USDT", "/USDT"), "5m", limit=50)
        rsi   = calculate_rsi(df, 14)
        ema5  = calculate_ema(df, 5).iloc[-1]
        ema12 = calculate_ema(df, 12).iloc[-1]
        price = df["close"].iloc[-1]
        await update.message.reply_text(
            f"📸 *{symbol.replace('USDT','/USDT')} Snapshot*\n\n"
            f"Price : `{price}`\nRSI   : `{round(rsi.iloc[-1],1)}`\n"
            f"EMA5  : `{round(ema5,4)}`\nEMA12 : `{round(ema12,4)}`\n"
            f"Signal: ❌ No signal ({MIN_CONFLUENCE}/6 required)",
            parse_mode=ParseMode.MARKDOWN,
        )

async def cmd_btc(update, ctx): await cmd_snapshot(update, ctx, "BTCUSDT")
async def cmd_eth(update, ctx): await cmd_snapshot(update, ctx, "ETHUSDT")
async def cmd_sol(update, ctx): await cmd_snapshot(update, ctx, "SOLUSDT")
async def cmd_bnb(update, ctx): await cmd_snapshot(update, ctx, "BNBUSDT")
async def cmd_xrp(update, ctx): await cmd_snapshot(update, ctx, "XRPUSDT")

async def cmd_settings(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    from config import TIMEFRAME, HTF_TIMEFRAME, RISK_PER_TRADE_PCT, MAX_LEVERAGE_ABSOLUTE
    await update.message.reply_text(
        f"⚙️ *CURRENT SETTINGS*\n\n"
        f"Timeframe      : {TIMEFRAME} (HTF: {HTF_TIMEFRAME})\n"
        f"Min Confluence : {MIN_CONFLUENCE}/6\n"
        f"Risk Per Trade : {RISK_PER_TRADE_PCT}%\n"
        f"Max Leverage   : {MAX_LEVERAGE_ABSOLUTE}x\n"
        f"Cooldown       : {SIGNAL_COOLDOWN_MINUTES} mins\n"
        f"Coins          : {', '.join(COINS)}",
        parse_mode=ParseMode.MARKDOWN,
    )


async def error_handler(update, context):
    print(f"[ERROR] Unhandled exception: {context.error}")
    import traceback
    traceback.print_exc()


# ── Entry Point ────────────────────────────────────────────────────────────

async def main():
    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

    for cmd, handler in [
        ("start", cmd_start), ("stop", cmd_stop), ("status", cmd_status),
        ("context", cmd_context), ("btc", cmd_btc), ("eth", cmd_eth),
        ("sol", cmd_sol), ("bnb", cmd_bnb), ("xrp", cmd_xrp),
        ("settings", cmd_settings),
    ]:
        app.add_handler(CommandHandler(cmd, handler))

    app.add_error_handler(error_handler)

    await app.initialize()
    await app.start()

    if WEBHOOK_URL:
        # First explicitly register webhook with Telegram
        import httpx
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(
                    f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/setWebhook",
                    params={
                        "url": WEBHOOK_URL,
                        "allowed_updates": '["message"]',
                        "drop_pending_updates": "true",
                    },
                    timeout=10,
                )
                print(f"[INIT] setWebhook response: {resp.json()}")
        except Exception as e:
            print(f"[INIT] setWebhook error: {e}")

        print(f"[INIT] Starting webhook on port {PORT}")
        await app.updater.start_webhook(
            listen="0.0.0.0",
            port=PORT,
            url_path="/telegram",
            webhook_url=WEBHOOK_URL,
            drop_pending_updates=True,
        )
        print("[INIT] Webhook started successfully")
    else:
        # Fallback: polling (local dev only)
        print("[INIT] No WEBHOOK_URL set — using polling (dev mode)")
        await app.updater.start_polling(drop_pending_updates=True)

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
