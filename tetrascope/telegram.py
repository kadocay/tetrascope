"""Optional Telegram alerts for Tetrascope.

Only active when TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are both set.
Failures are swallowed and logged, never crash the watcher loop.
"""

from __future__ import annotations

import logging

import httpx

from .client import http_client_kwargs

logger = logging.getLogger("tetrascope.telegram")


async def send_alert(bot_token: str, chat_id: str, text: str) -> bool:
    if not bot_token or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=15, **http_client_kwargs()) as client:
            resp = await client.post(
                url, json={"chat_id": chat_id, "text": text, "parse_mode": "Markdown"}
            )
            if resp.status_code != 200:
                logger.warning("Telegram send failed: HTTP %s", resp.status_code)
                return False
            return True
    except httpx.HTTPError as exc:
        logger.warning("Telegram send failed: %s", exc)
        return False


def format_drift_alert(alert: dict) -> str:
    return (
        f"👁 *Tetrascope DriftWatch — {alert['severity']}*\n"
        f"{alert['title']}\n"
        f"Mint: `{alert['mint'][:8]}...{alert['mint'][-4:]}`\n"
        f"{alert['detail']}"
    )


def format_peg_alert(row: dict) -> str:
    return (
        "👁 *Tetrascope PegWatch — DEPEG*\n"
        f"{row['symbol']}: Solana ${row['sol_price_usd']:,.2f} vs underlying "
        f"${row['underlying_price_usd']:,.2f} "
        f"(deviation {row['deviation_pct']:+.2f}%)"
    )
