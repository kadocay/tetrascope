"""Pure scoring and diff logic for Tetrascope.

These functions take plain data and return verdicts. They never touch the
network, so they are unit tested with fixtures. Every score and label Tetrascope
produces is its own computation, NOT a CoinGecko field.
"""

from __future__ import annotations

from datetime import datetime, timezone


# ---------------------------------------------------------------------------
# TraderAudit scoring
# ---------------------------------------------------------------------------

def trader_score(pnl: dict, transfers: list[dict]) -> dict:
    """Score a wallet from its PnL breakdown and transfer history.

    Returns a dict with score (0-100), verdict, and a list of reasons.
    Each reason names the exact figure behind it.
    """
    reasons: list[str] = []
    score = 100

    token_stats = pnl.get("token_stats") or []
    realized = _f(pnl.get("total_realized_pnl_usd"))
    unrealized = _f(pnl.get("total_unrealized_pnl_usd"))

    closed = [t for t in token_stats if _f(t.get("realized_pnl_usd")) != 0.0]
    winners = [t for t in closed if _f(t.get("realized_pnl_usd")) > 0]
    win_rate = (len(winners) / len(closed) * 100) if closed else None

    if not closed:
        score -= 15
        reasons.append("No closed trades on record, so there is no track record to judge.")
    elif realized is not None and realized < 0:
        score -= 25
        reasons.append(f"Total realized PnL is negative (${realized:,.2f}).")
    elif realized is not None and realized == 0:
        score -= 15
        reasons.append("Total realized PnL is $0 across all closed trades.")

    if win_rate is not None:
        if win_rate < 20:
            score -= 25
            reasons.append(f"Win rate is only {win_rate:.0f}% across {len(closed)} closed tokens.")
            if win_rate == 0 and len(closed) >= 5:
                score -= 15
                reasons.append("Never won a single closed trade.")
        elif win_rate < 40:
            score -= 15
            reasons.append(f"Win rate is only {win_rate:.0f}% across {len(closed)} closed tokens.")
        elif win_rate < 55:
            score -= 5
            reasons.append(f"Win rate is {win_rate:.0f}% across {len(closed)} closed tokens.")

    if closed and realized is not None and realized > 0:
        top_profit = max(_f(t.get("realized_pnl_usd")) for t in closed)
        share = top_profit / realized * 100 if realized else 0
        if share > 70:
            score -= 20
            reasons.append(
                f"One token made {share:.0f}% of all profit "
                f"(${top_profit:,.2f} of ${realized:,.2f}), so the record depends on a single lucky trade."
            )
            # A record that depends on one lucky trade can never be TRUSTWORTHY.
            score = min(score, 65)
        elif share > 50:
            score -= 10
            reasons.append(
                f"One token made {share:.0f}% of all profit, so the record is concentrated."
            )

    if 0 < len(closed) < 5:
        score -= 10
        reasons.append(f"Only {len(closed)} closed tokens, a thin track record.")

    if unrealized is not None and realized is not None and realized > 0:
        if unrealized < -0.5 * realized:
            score -= 5
            reasons.append(
                f"Unrealized PnL (${unrealized:,.2f}) wipes out more than half of realized profit, "
                "suggesting bags are being held."
            )

    wash = wash_trading_flags(transfers)
    for flag in wash:
        score -= flag["penalty"]
        reasons.append(flag["reason"])

    score = max(0, min(100, score))
    if not closed:
        # No track record at all: can never be TRUSTWORTHY.
        score = min(score, 55)
    if score >= 70:
        verdict = "TRUSTWORTHY"
    elif score >= 40:
        verdict = "MIXED"
    else:
        verdict = "DO NOT COPY"

    return {
        "score": score,
        "verdict": verdict,
        "reasons": reasons,
        "win_rate": win_rate,
        "closed_tokens": len(closed),
        "realized_pnl_usd": realized,
        "unrealized_pnl_usd": unrealized,
        "wash_flags": wash,
    }


def wash_trading_flags(transfers: list[dict]) -> list[dict]:
    """Heuristic wash-trading flags from a wallet's transfer history.

    Two checks: (1) a small set of counterparties dominates the transfers,
    (2) the same token goes back and forth between the wallet and one
    counterparty (round trips). Both are heuristics, not proof.
    """
    flags: list[dict] = []
    if len(transfers) < 10:
        return flags

    counterparties: dict[str, int] = {}
    for t in transfers:
        other = t.get("from_address") if t.get("direction") == "in" else t.get("to_address")
        if other:
            counterparties[other] = counterparties.get(other, 0) + 1

    top3 = sum(sorted(counterparties.values(), reverse=True)[:3])
    share = top3 / len(transfers) * 100
    if share >= 60 and len(counterparties) <= 5:
        flags.append(
            {
                "penalty": 20,
                "reason": (
                    f"{share:.0f}% of {len(transfers)} transfers involve just "
                    f"{len(counterparties)} counterparties, a concentration pattern "
                    "seen in wash trading."
                ),
            }
        )

    # Round trips: same token, same counterparty, both directions.
    # Order-independent: collect both directions first, then intersect, so
    # the flag does not depend on whether the API lists newest first.
    seen_out: set[tuple[str, str]] = set()
    seen_in: set[tuple[str, str]] = set()
    for t in transfers:
        token = t.get("token_address") or ""
        other = t.get("from_address") if t.get("direction") == "in" else t.get("to_address")
        if not token or not other:
            continue
        key = (token, other)
        if t.get("direction") == "out":
            seen_out.add(key)
        elif t.get("direction") == "in":
            seen_in.add(key)
    round_trips = {other for _, other in seen_out & seen_in}
    if round_trips:
        flags.append(
            {
                "penalty": 25,
                "reason": (
                    f"Round-trip transfers of the same token with {len(round_trips)} "
                    "counterpart" + ("ies" if len(round_trips) > 1 else "") +
                    ", tokens sent out and back in, a wash-trading pattern."
                ),
            }
        )
    return flags


def pair_hold_times(trades: list[dict]) -> list[float]:
    """Median hold times in minutes, pairing buys with later sells per token.

    Trades are sorted by block time; each buy is matched FIFO with the next
    sell of the same token. Returns hold durations in minutes.
    """
    buys: dict[str, list[float]] = {}
    holds: list[float] = []
    ordered = sorted(trades, key=lambda t: t.get("block_timestamp") or "")
    for t in ordered:
        kind = t.get("kind")
        ts = _parse_ts(t.get("block_timestamp"))
        if ts is None:
            continue
        if kind == "buy":
            token = t.get("to_token_address") or ""
            buys.setdefault(token, []).append(ts)
        elif kind == "sell":
            token = t.get("from_token_address") or ""
            queue = buys.get(token)
            if queue:
                buy_ts = queue.pop(0)
                holds.append((ts - buy_ts) / 60.0)
    return holds


def median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


# ---------------------------------------------------------------------------
# DriftWatch diff
# ---------------------------------------------------------------------------

def drift_diff(old: dict, new: dict, thresholds: dict) -> list[dict]:
    """Compare two DriftWatch snapshots and return alert dicts.

    Snapshot shape: mint_authority, freeze_authority, gt_score,
    top10_share, liquidity_usd, volume_h24, holders_count.
    """
    alerts: list[dict] = []
    mint = new.get("mint", "?")

    for field in ("mint_authority", "freeze_authority"):
        if old.get(field) != new.get(field):
            alerts.append(
                {
                    "module": "DriftWatch",
                    "severity": "CRITICAL",
                    "mint": mint,
                    "title": f"{field.replace('_', ' ')} flipped",
                    "detail": f"{field} changed from {old.get(field)} to {new.get(field)}.",
                }
            )

    gt_old, gt_new = _f(old.get("gt_score")), _f(new.get("gt_score"))
    if gt_old is not None and gt_new is not None:
        if abs(gt_new - gt_old) >= thresholds.get("gt_score_move", 10.0):
            alerts.append(
                {
                    "module": "DriftWatch",
                    "severity": "WARNING",
                    "mint": mint,
                    "title": "GT score moved sharply",
                    "detail": f"GT score moved from {gt_old:.1f} to {gt_new:.1f}.",
                }
            )

    top_old, top_new = _f(old.get("top10_share")), _f(new.get("top10_share"))
    if top_old is not None and top_new is not None:
        if top_new - top_old >= thresholds.get("top10_jump_pp", 5.0):
            alerts.append(
                {
                    "module": "DriftWatch",
                    "severity": "WARNING",
                    "mint": mint,
                    "title": "Top-10 holders increased their share",
                    "detail": f"Top-10 holder share rose from {top_old:.1f}% to {top_new:.1f}%.",
                }
            )

    liq_old, liq_new = _f(old.get("liquidity_usd")), _f(new.get("liquidity_usd"))
    if liq_old and liq_new:
        drop = (liq_old - liq_new) / liq_old * 100
        if drop >= thresholds.get("liquidity_drop_pct", 30.0):
            alerts.append(
                {
                    "module": "DriftWatch",
                    "severity": "WARNING",
                    "mint": mint,
                    "title": "Liquidity drained",
                    "detail": f"Pool liquidity fell {drop:.0f}% "
                    f"(${liq_old:,.0f} to ${liq_new:,.0f}).",
                }
            )

    vol_old, vol_new = _f(old.get("volume_h24")), _f(new.get("volume_h24"))
    if vol_old and vol_new and vol_new >= 5 * vol_old:
        alerts.append(
            {
                "module": "DriftWatch",
                "severity": "INFO",
                "mint": mint,
                "title": "Volume spiked",
                "detail": f"24h volume jumped {vol_new / vol_old:.1f}x "
                f"(${vol_old:,.0f} to ${vol_new:,.0f}).",
            }
        )
    return alerts


# ---------------------------------------------------------------------------
# PegWatch
# ---------------------------------------------------------------------------

def peg_deviation(sol_price: float, underlying_price: float) -> float:
    """Peg deviation in percent: positive means the Solana token trades rich."""
    if not underlying_price:
        raise ValueError("underlying price is missing")
    return (sol_price - underlying_price) / underlying_price * 100


def peg_status(deviation: float, alert_pct: float = 1.0, watch_pct: float = 0.5) -> str:
    if abs(deviation) >= alert_pct:
        return "DEPEG"
    if abs(deviation) >= watch_pct:
        return "WATCH"
    return "PEG_OK"


# ---------------------------------------------------------------------------
# NewsFront
# ---------------------------------------------------------------------------

def pre_news_signal(
    candles: list[list],
    news_ts: float,
    volume_ratio_threshold: float = 2.0,
    price_move_threshold: float = 2.0,
) -> dict | None:
    """Compare the 6h before a news item with the 24h before that.

    Candles are [timestamp, open, high, low, close, volume] (hourly).
    Returns None when there is not enough candle coverage.
    """
    if not candles:
        return None
    pre = [c for c in candles if news_ts - 6 * 3600 <= c[0] < news_ts]
    base = [c for c in candles if news_ts - 30 * 3600 <= c[0] < news_ts - 6 * 3600]
    if len(pre) < 3 or len(base) < 12:
        return None
    pre_vol = sum(c[5] for c in pre)
    base_hourly = sum(c[5] for c in base) / len(base)
    if base_hourly <= 0:
        return None
    ratio = (pre_vol / len(pre)) / base_hourly
    price_move = (pre[-1][4] - pre[0][1]) / pre[0][1] * 100 if pre[0][1] else 0.0
    flagged = ratio >= volume_ratio_threshold and abs(price_move) >= price_move_threshold
    score = ratio * (1 + abs(price_move) / 100)
    return {
        "volume_ratio": ratio,
        "pre_volume_usd": pre_vol,
        "baseline_hourly_volume_usd": base_hourly,
        "price_move_pct": price_move,
        "flagged": flagged,
        "score": score,
    }


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _f(value) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_ts(value) -> float | None:
    if not value:
        return None
    try:
        text = str(value).replace("Z", "+00:00")
        return datetime.fromisoformat(text).timestamp()
    except ValueError:
        return None


def parse_iso(value: str) -> float | None:
    return _parse_ts(value)
