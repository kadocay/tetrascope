"""TraderAudit — vet the trader, not the token.

Given a Solana wallet address, Tetrascope pulls its PnL, trade history, balances
and transfers from CoinGecko and scores whether the wallet is worth copying.
Every figure in the report comes from a live API call.
"""

from __future__ import annotations

from .client import CoinGeckoClient, NotFound
from .scoring import median, pair_hold_times, trader_score

WSOL = "So11111111111111111111111111111111111111112"


async def audit_wallet(client: CoinGeckoClient, wallet: str) -> dict:
    """Run a full TraderAudit on one wallet address."""
    try:
        pnl = await client.wallet_pnl(wallet)
    except NotFound:
        # New/empty wallet: no PnL record yet. Score the empty record
        # ("no track record") instead of crashing the whole audit.
        pnl = {}
    try:
        trades = await client.wallet_trades(wallet)
    except NotFound:
        trades = []
    try:
        balances = await client.wallet_balances(wallet)
    except NotFound:
        balances = {}
    try:
        transfers = await client.wallet_transfers(wallet)
    except NotFound:
        transfers = []

    result = trader_score(pnl, transfers)

    holds = pair_hold_times(trades)
    median_hold = median(holds)

    balance_list = balances.get("balances", []) or []
    total_value = _f(balances.get("total_value_usd")) or 0.0
    top_holding = None
    if balance_list and total_value > 0:
        top = max(balance_list, key=lambda b: _f(b.get("value_usd")) or 0.0)
        top_value = _f(top.get("value_usd")) or 0.0
        top_holding = {
            "symbol": top.get("symbol"),
            "name": top.get("name"),
            "value_usd": top_value,
            "share_pct": top_value / total_value * 100,
        }
        if top_holding["share_pct"] > 50:
            result["reasons"].append(
                f"One holding ({top.get('symbol')}) is {top_holding['share_pct']:.0f}% "
                "of the portfolio, so the wallet is concentrated in a single token."
            )
            result["score"] = max(0, result["score"] - 10)
            result["verdict"] = _verdict(result["score"])

    token_stats = pnl.get("token_stats") or []
    best = None
    if token_stats:
        ranked = sorted(
            token_stats, key=lambda t: _f(t.get("realized_pnl_usd")) or 0.0, reverse=True
        )
        top = ranked[0]
        best = {
            "symbol": top.get("symbol"),
            "name": top.get("name"),
            "realized_pnl_usd": _f(top.get("realized_pnl_usd")),
        }

    return {
        "module": "TraderAudit",
        "wallet": wallet,
        "score": result["score"],
        "verdict": result["verdict"],
        "reasons": result["reasons"],
        "win_rate_pct": result["win_rate"],
        "closed_tokens": result["closed_tokens"],
        "realized_pnl_usd": result["realized_pnl_usd"],
        "unrealized_pnl_usd": result["unrealized_pnl_usd"],
        "total_tokens_held": pnl.get("total_tokens"),
        "portfolio_value_usd": total_value,
        "top_holding": top_holding,
        "best_token": best,
        "median_hold_minutes": median_hold,
        "paired_trades": len(holds),
        "trades_seen": len(trades),
        "transfers_seen": len(transfers),
        "wash_flags": result["wash_flags"],
        "sources": {
            "pnl": f"https://www.geckoterminal.com/solana/wallets/{wallet}",
            "trades": "CoinGecko /onchain/networks/solana/wallets/{address}/trades",
            "balances": "CoinGecko /onchain/wallets/{address}/balances",
            "transfers": "CoinGecko /onchain/networks/solana/wallets/{address}/transfers",
        },
    }


def _verdict(score: int) -> str:
    if score >= 70:
        return "TRUSTWORTHY"
    if score >= 40:
        return "MIXED"
    return "DO NOT COPY"


def _f(value) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def to_markdown(report: dict) -> str:
    """Render a TraderAudit report as a Markdown memo."""
    lines = [
        f"# TraderAudit: {report['wallet'][:8]}...{report['wallet'][-4:]}",
        "",
        f"**Verdict: {report['verdict']}** (Tetrascope score {report['score']}/100)",
        "",
        f"- Realized PnL: ${report['realized_pnl_usd']:,.2f}"
        if report["realized_pnl_usd"] is not None
        else "- Realized PnL: n/a",
        f"- Unrealized PnL: ${report['unrealized_pnl_usd']:,.2f}"
        if report["unrealized_pnl_usd"] is not None
        else "- Unrealized PnL: n/a",
        f"- Win rate: {report['win_rate_pct']:.0f}% across {report['closed_tokens']} closed tokens"
        if report["win_rate_pct"] is not None
        else "- Win rate: n/a (no closed trades)",
        f"- Portfolio value: ${report['portfolio_value_usd']:,.2f} "
        f"across {report['total_tokens_held'] if report['total_tokens_held'] is not None else 'n/a'} tokens",
        f"- Median hold time: {report['median_hold_minutes']:.0f} minutes "
        f"({report['paired_trades']} paired buy/sell)"
        if report["median_hold_minutes"] is not None
        else "- Median hold time: n/a (not enough paired trades)",
        "",
        "## Why",
        "",
    ]
    for reason in report["reasons"]:
        lines.append(f"- {reason}")
    if not report["reasons"]:
        lines.append("- No red flags found in the data pulled.")
    lines += [
        "",
        "## Sources",
        "",
        "- CoinGecko wallet PnL, trades, balances and transfers endpoints.",
        f"- Wallet page: {report['sources']['pnl']}",
        "",
        "_Scores and verdicts are Tetrascope's own computation, not CoinGecko data._",
    ]
    return "\n".join(lines)
