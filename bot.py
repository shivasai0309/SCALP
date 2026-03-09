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
exchange       = None

# Dynamic watchlist — starts with defaults from config, editable via Telegram
active_coins   = list(COINS)

# Railway always injects PORT — must use exactly this, no fallback to 8443
PORT        = int(os.environ.get("PORT", 8080))
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "")


def normalize_coin(raw: str) -> str:
    """Convert any user input to standard XXXUSDT format."""
    s = raw.upper().strip()
    # Strip slashes and USDT/USD suffix then re-add USDT
    s = s.replace("/", "").replace("-", "")
    if s.endswith("USDT"):
        return s
    if s.endswith("USD"):
        return s[:-3] + "USDT"
    return s + "USDT"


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

            for symbol in list(active_coins):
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
        "⚡ *SCALPish Bot — ACTIVATED*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "🔍 Scanning your watchlist every 5 min\n"
        "📡 Signals fire at 4+/6 confluence\n\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "*📊 MARKET*\n"
        "/context — BTC trend & market mode\n"
        "/status — Bot state & recent signals\n"
        "/settings — View current config\n\n"
        "*📋 WATCHLIST*\n"
        "/coins — View current watchlist\n"
        "/add `BTC DOGE AVAX` — Add coins\n"
        "/remove `DOGE` — Remove a coin\n"
        "/reset — Restore default coins\n\n"
        "*🔎 SNAPSHOTS*\n"
        "/btc — BTC/USDT snapshot\n"
        "/eth — ETH/USDT snapshot\n"
        "/sol — SOL/USDT snapshot\n"
        "/bnb — BNB/USDT snapshot\n"
        "/xrp — XRP/USDT snapshot\n\n"
        "*⚙️ CONTROL*\n"
        "/stop — Pause all signals\n"
        "/start — Resume signals\n"
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "⚠️ _Always wait for candle CLOSE before entry_",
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


async def cmd_coins(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Show current watchlist."""
    coins_display = "\n".join(f"  • {c.replace('USDT', '/USDT')}" for c in active_coins)
    await update.message.reply_text(
        f"📋 *CURRENT WATCHLIST* ({len(active_coins)} coins)\n\n"
        f"{coins_display}\n\n"
        f"_Use /add BTC ETH DOGE to add coins_\n"
        f"_Use /remove DOGE to remove a coin_\n"
        f"_Use /reset to restore defaults_",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_add(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Add coins to watchlist. Usage: /add DOGE AVAX LINK"""
    global active_coins
    if not ctx.args:
        await update.message.reply_text(
            "Usage: `/add DOGE AVAX LINK`\nProvide at least one coin symbol.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    added, already, skipped = [], [], []
    for raw in ctx.args:
        coin = normalize_coin(raw)
        if coin in active_coins:
            already.append(coin.replace("USDT", "/USDT"))
        else:
            active_coins.append(coin)
            added.append(coin.replace("USDT", "/USDT"))

    lines = []
    if added:    lines.append(f"✅ Added: {', '.join(added)}")
    if already:  lines.append(f"⚠️ Already watching: {', '.join(already)}")

    all_coins = ", ".join(c.replace("USDT", "/USDT") for c in active_coins)
    await update.message.reply_text(
        "\n".join(lines) + f"\n\n📋 *Watchlist now:* {all_coins}",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_remove(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Remove a coin from watchlist. Usage: /remove DOGE"""
    global active_coins
    if not ctx.args:
        await update.message.reply_text(
            "Usage: `/remove DOGE`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    removed, not_found = [], []
    for raw in ctx.args:
        coin = normalize_coin(raw)
        if coin in active_coins:
            active_coins.remove(coin)
            removed.append(coin.replace("USDT", "/USDT"))
        else:
            not_found.append(coin.replace("USDT", "/USDT"))

    if not active_coins:
        active_coins = list(COINS)  # Safety: never allow empty list
        await update.message.reply_text(
            "⚠️ Can't remove all coins. Restored default watchlist.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    lines = []
    if removed:   lines.append(f"✅ Removed: {', '.join(removed)}")
    if not_found: lines.append(f"⚠️ Not in watchlist: {', '.join(not_found)}")

    all_coins = ", ".join(c.replace("USDT", "/USDT") for c in active_coins)
    await update.message.reply_text(
        "\n".join(lines) + f"\n\n📋 *Watchlist now:* {all_coins}",
        parse_mode=ParseMode.MARKDOWN,
    )


async def cmd_reset(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    """Reset watchlist to defaults."""
    global active_coins
    active_coins = list(COINS)
    coins_display = ", ".join(c.replace("USDT", "/USDT") for c in active_coins)
    await update.message.reply_text(
        f"🔄 *Watchlist reset to defaults*\n\n{coins_display}",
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
        ("coins", cmd_coins), ("add", cmd_add),
        ("remove", cmd_remove), ("reset", cmd_reset),
    ]:
        app.add_handler(CommandHandler(cmd, handler))

    app.add_error_handler(error_handler)

    await app.initialize()
    await app.start()

    # Register webhook URL with Telegram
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

    # Register bot commands
    try:
        await app.bot.set_my_commands([
            ("start",    "Activate bot and show commands"),
            ("stop",     "Pause all signals"),
            ("status",   "Bot state and recent signals"),
            ("context",  "BTC market context"),
            ("coins",    "View current watchlist"),
            ("add",      "Add coins - /add DOGE AVAX"),
            ("remove",   "Remove a coin - /remove DOGE"),
            ("reset",    "Restore default watchlist"),
            ("btc",      "BTC/USDT snapshot"),
            ("eth",      "ETH/USDT snapshot"),
            ("sol",      "SOL/USDT snapshot"),
            ("bnb",      "BNB/USDT snapshot"),
            ("xrp",      "XRP/USDT snapshot"),
            ("settings", "View current config"),
        ])
        print("[INIT] Bot commands registered")
    except Exception as e:
        print(f"[INIT] set_my_commands failed (non-fatal): {e}")

    # Custom aiohttp webhook server — bypasses PTB's internal server
    from aiohttp import web
    from telegram import Update

    async def handle_telegram(request):
        try:
            data = await request.json()
            print(f"[WEBHOOK] Received update: {list(data.keys())}")
            update = Update.de_json(data, app.bot)
            await app.process_update(update)
            return web.Response(text="OK", status=200)
        except Exception as e:
            print(f"[WEBHOOK] Error processing update: {e}")
            import traceback
            traceback.print_exc()
            return web.Response(text="OK", status=200)  # Always return 200 to Telegram

    async def handle_health(request):
        return web.Response(text="OK", status=200)

    aio_app = web.Application()
    aio_app.router.add_post("/telegram", handle_telegram)
    aio_app.router.add_get("/health", handle_health)

    print(f"[INIT] PORT env value: {os.environ.get('PORT', 'NOT SET')} → using {PORT}")
    print(f"[INIT] WEBHOOK_URL: {WEBHOOK_URL}")

    runner = web.AppRunner(aio_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    print(f"[INIT] Webhook server started on port {PORT}")

    # Self-test: confirm server is actually accepting connections
    try:
        import httpx
        async with httpx.AsyncClient() as client:
            r = await client.get(f"http://localhost:{PORT}/health", timeout=5)
            print(f"[INIT] Self-test: /health returned {r.status_code}")
    except Exception as e:
        print(f"[INIT] Self-test FAILED: {e}")

    # Run scanner as background task
    scanner_task = asyncio.create_task(run_scanner(app.bot))

    try:
        await scanner_task
    except asyncio.CancelledError:
        pass
    finally:
        await runner.cleanup()
        await app.stop()
        await app.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
