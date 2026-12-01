# ⚡ Scalp Signal Bot — Deployment Guide

A Telegram bot that delivers high-probability crypto scalping signals 24/7,
hosted free on Railway. No laptop server needed.

---

## What You'll Need (5 minutes total)
- Telegram account
- GitHub account (free)
- Railway account (free) → railway.app

---

## Step 1 — Create Your Telegram Bot (2 min)

1. Open Telegram → search **@BotFather**
2. Send `/newbot`
3. Choose a name (e.g. "My Scalp Bot")
4. Choose a username ending in `bot` (e.g. `myscalp_signals_bot`)
5. BotFather gives you a **token** — copy it, looks like: `7123456789:AAF...`

---

## Step 2 — Find Your Chat ID (1 min)

1. Open `get_chat_id.py`
2. Paste your bot token where it says `PASTE_YOUR_BOT_TOKEN_HERE`
3. Send any message to your bot on Telegram
4. Run: `python get_chat_id.py`
5. Copy the Chat ID printed

> If you don't want to run Python locally, just message your bot once,
> then visit: `https://api.telegram.org/botYOUR_TOKEN/getUpdates`
> in your browser and find the `"id"` field inside `"chat"`.

---

## Step 3 — Fill In Your Config

Open `config.py` and fill in:

```python
TELEGRAM_BOT_TOKEN = "7123456789:AAF..."   # From BotFather
TELEGRAM_CHAT_ID   = "123456789"           # From get_chat_id.py
```

That's all you need to change. Everything else is pre-configured.

---

## Step 4 — Push to GitHub

1. Create a new **private** GitHub repository
2. Upload all files from this folder to it
3. Make sure `config.py` with your token is included

> ⚠️ Keep the repo PRIVATE — it contains your bot token.

---

## Step 5 — Deploy on Railway (2 min)

1. Go to **railway.app** → Sign up with GitHub
2. Click **"New Project"** → **"Deploy from GitHub repo"**
3. Select your repository
4. Railway auto-detects Python and deploys
5. That's it — your bot is live 24/7

To check logs: click your project → "View Logs"
To redeploy after config changes: push to GitHub again

---

## Using the Bot

Open Telegram and send these commands to your bot:

| Command | What it does |
|---------|-------------|
| `/start` | Activates signal scanning (24/7) |
| `/stop` | Pauses all signals |
| `/status` | Shows bot state and recent signals |
| `/context` | Shows BTC market health |
| `/btc` | On-demand BTC snapshot |
| `/eth` | On-demand ETH snapshot |
| `/sol` | On-demand SOL snapshot |
| `/bnb` | On-demand BNB snapshot |
| `/xrp` | On-demand XRP snapshot |
| `/settings` | View current configuration |

---

## Signal Logic Summary

**Layer 0 — Market Context**
BTC health check on 15m. If volatility is extreme, signals pause automatically.

**Layer 1 — HTF Bias**
15m trend sets direction filter. Longs suppressed in BTC downtrends.

**Layer 2 — 6 Confluence Factors (5m)**
1. EMA 5/12 crossover direction
2. RSI above/below midline (50)
3. Price above/below VWAP
4. MACD histogram direction + divergence
5. Volume spike (1.5x 20-period average)
6. Proximity to support/resistance zone

**Layer 3 — Confluence Gate**
Signal fires only when 4+ of 6 factors align.
In caution mode (BTC choppy): requires 5+.

**Leverage**
Calculated as: `1% risk ÷ SL distance %`
Then capped by confidence score and volatility.
Max suggested: 10x. Never exceeds this regardless of signal quality.

---

## Updating Settings

Edit `config.py`:
- `MIN_CONFLUENCE` → Change from 4 to 5 for stricter signals (fewer but higher quality)
- `RISK_PER_TRADE_PCT` → Change risk tolerance
- `COINS` → Add or remove pairs
- `SIGNAL_COOLDOWN_MINUTES` → Adjust how often same coin can signal

Push to GitHub → Railway auto-redeploys.

---

## Files Explained

```
bot.py              ← Telegram bot, commands, scanner loop
signal_engine.py    ← CFL model, all 6 factors, signal formatting
market_context.py   ← BTC health, volatility, session detection
indicators.py       ← EMA, RSI, MACD, VWAP, ATR, Volume, S/R
leverage.py         ← Leverage calculator with caps
config.py           ← All settings in one place
requirements.txt    ← Python dependencies
railway.toml        ← Railway deployment config
get_chat_id.py      ← One-time helper to find your Chat ID 
```
