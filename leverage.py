"""
leverage.py — Calculates safe leverage based on:
  - Stop loss distance
  - Signal confidence score
  - Market volatility
  - Session liquidity
"""

from config import RISK_PER_TRADE_PCT, LEVERAGE_CAPS, MAX_LEVERAGE_ABSOLUTE


def calculate_leverage(
    entry_price: float,
    stop_loss: float,
    confidence: int,
    volatility: str,
    session_liquidity: str,
) -> dict:
    """
    Returns suggested and conservative leverage with full reasoning.

    Args:
        entry_price:       Proposed entry price
        stop_loss:         Proposed stop loss price
        confidence:        Number of confluence factors met (1–6)
        volatility:        'low' | 'medium' | 'high'
        session_liquidity: 'low' | 'medium' | 'high'

    Returns dict with:
        suggested, conservative, max_allowed, sl_pct, capital_at_risk_pct, reasoning
    """

    # Step 1: Calculate SL distance as %
    sl_pct = abs(entry_price - stop_loss) / entry_price * 100
    if sl_pct == 0:
        sl_pct = 0.5  # fallback to avoid division by zero

    # Step 2: Math-based leverage from risk tolerance
    # If SL is X% away and we risk R% of capital: Leverage = R / X
    math_leverage = RISK_PER_TRADE_PCT / sl_pct

    # Step 3: Cap by confidence level
    conf_key = min(max(confidence, 4), 6)  # clamp to 4-6
    vol_key  = volatility if volatility in ("low", "medium", "high") else "medium"
    confidence_cap = LEVERAGE_CAPS.get(conf_key, {}).get(vol_key, 2)

    # Step 4: Session cap — reduce leverage in low liquidity
    if session_liquidity == "low":
        session_cap = 3
    else:
        session_cap = MAX_LEVERAGE_ABSOLUTE

    # Step 5: Final suggested = minimum of all caps
    suggested = min(math_leverage, confidence_cap, session_cap, MAX_LEVERAGE_ABSOLUTE)
    suggested = max(1, round(suggested))  # at least 1x, rounded

    # Conservative = one step lower
    conservative = max(1, suggested - 1)
    if suggested <= 2:
        conservative = 1

    capital_at_risk_suggested     = round(sl_pct * suggested, 2)
    capital_at_risk_conservative  = round(sl_pct * conservative, 2)

    reasoning = (
        f"1% risk ÷ {sl_pct:.2f}% SL = {math_leverage:.1f}x base\n"
        f"             Confidence {confidence}/6 → cap {confidence_cap}x\n"
        f"             Volatility [{vol_key}] applied\n"
        f"             Session [{session_liquidity}] cap = {session_cap}x"
    )

    return {
        "suggested":    suggested,
        "conservative": conservative,
        "max_allowed":  confidence_cap,
        "sl_pct":       round(sl_pct, 3),
        "capital_at_risk_suggested":    capital_at_risk_suggested,
        "capital_at_risk_conservative": capital_at_risk_conservative,
        "reasoning":    reasoning,
    }


def format_leverage_block(lev: dict) -> str:
    """Format leverage info for Telegram signal message."""
    return (
        f"\n📐 *LEVERAGE GUIDANCE*\n"
        f"Suggested    : `{lev['suggested']}x`\n"
        f"Conservative : `{lev['conservative']}x`\n"
        f"Basis        : {lev['reasoning']}\n"
        f"⚠️ At {lev['suggested']}x — risking ~{lev['capital_at_risk_suggested']}% capital if SL hit\n"
        f"   At {lev['conservative']}x — risking ~{lev['capital_at_risk_conservative']}% capital"
    )
