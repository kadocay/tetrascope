"""NewsFront — pre-news accumulation detector.

Tetrascope polls CoinGecko news and AI insights, takes items with related coins,
resolves each coin to its Solana mint, then compares the token's trading
volume and price in the 6 hours BEFORE the news broke against the 24 hours
before that. A volume spike plus a sharp move before the news is a possible
pre-announcement accumulation signal. Every signal carries the news item,
the evidence numbers and the timestamps.
"""

from __future__ import annotations

import asyncio

from .client import CoinGeckoClient, NotFound
from .scoring import parse_iso, pre_news_signal
from .store import JsonStore

PRE_WINDOW_HOURS = 6
BASELINE_HOURS = 24
MAX_ITEMS_PER_RUN = 6


async def scan(
    client: CoinGeckoClient,
    store: JsonStore,
    volume_ratio: float = 2.0,
    price_move_pct: float = 2.0,
) -> dict:
    """Run one NewsFront scan over the latest news and insights."""
    items: list[dict] = []
    for entry in await client.news(per_page=10):
        items.append(
            {
                "title": entry.get("title"),
                "url": entry.get("url"),
                "source": entry.get("source_name"),
                "posted_at": entry.get("posted_at"),
                "related_coin_ids": entry.get("related_coin_ids") or [],
                "kind": "news",
            }
        )
    for entry in await client.insights(per_page=10):
        items.append(
            {
                "title": entry.get("title"),
                "url": None,
                "source": "CoinGecko AI Insights",
                "posted_at": entry.get("posted_at"),
                "related_coin_ids": entry.get("related_coin_ids") or [],
                "kind": "insight",
            }
        )

    cache: dict = store.load("coin_mint_cache.json", {})
    signals: list[dict] = []
    checked = 0

    for item in items:
        if checked >= MAX_ITEMS_PER_RUN:
            break
        news_ts = parse_iso(item["posted_at"] or "")
        if news_ts is None:
            continue
        coin_ids = [c for c in item["related_coin_ids"] if c]
        if not coin_ids:
            continue
        checked += 1
        for coin_id in coin_ids[:2]:
            mint = cache.get(coin_id)
            if mint is None:
                mint = await client.resolve_solana_mint(coin_id)
                cache[coin_id] = mint  # may be None; cached to avoid re-calls
            if not mint:
                continue
            try:
                signal = await _analyze_token(
                    client, mint, coin_id, item, news_ts, volume_ratio, price_move_pct
                )
            except (NotFound, Exception):  # noqa: BLE001 - one token must not kill the scan
                continue
            if signal is not None:
                signals.append(signal)

    store.save("coin_mint_cache.json", cache)
    signals.sort(key=lambda s: s.get("score") or 0, reverse=True)
    return {
        "module": "NewsFront",
        "signals": signals,
        "items_checked": checked,
        "flagged": [s for s in signals if s.get("flagged")],
    }


async def _analyze_token(
    client: CoinGeckoClient,
    mint: str,
    coin_id: str,
    item: dict,
    news_ts: float,
    volume_ratio: float,
    price_move_pct: float,
) -> dict | None:
    """Analyze one token around one news timestamp."""
    data = await client.token_data(mint)
    pools = data.get("_top_pools") or []
    if not pools:
        return None
    pool_address = pools[0]["address"]
    candles = await client.pool_ohlcv(pool_address, timeframe="hour", limit=30)
    if not candles:
        return None
    result = pre_news_signal(candles, news_ts, volume_ratio, price_move_pct)
    if result is None:
        return None

    top_traders_note = None
    try:
        traders = await client.top_traders(mint)
        top_traders_note = f"{len(traders)} top traders on record"
    except NotFound:
        top_traders_note = "top traders unavailable (token created before Sep 2023)"

    return {
        "coin_id": coin_id,
        "mint": mint,
        "token_name": data.get("name"),
        "token_symbol": data.get("symbol"),
        "pool_address": pool_address,
        "news_title": item["title"],
        "news_url": item.get("url"),
        "news_source": item.get("source"),
        "news_posted_at": item["posted_at"],
        "news_kind": item["kind"],
        "volume_ratio": result["volume_ratio"],
        "pre_volume_usd": result["pre_volume_usd"],
        "baseline_hourly_volume_usd": result["baseline_hourly_volume_usd"],
        "price_move_pct": result["price_move_pct"],
        "flagged": result["flagged"],
        "score": result["score"],
        "top_traders_note": top_traders_note,
        "geckoterminal_url": f"https://www.geckoterminal.com/solana/pools/{pool_address}",
    }


def to_markdown(report: dict) -> str:
    lines = ["# NewsFront: pre-news accumulation signals", ""]
    if not report["signals"]:
        lines.append("No tokens with enough pre-news data in this scan.")
    for sig in report["signals"]:
        mark = "FLAGGED" if sig["flagged"] else "noted"
        lines.append(
            f"- **{sig['token_symbol']}** ({sig['token_name']}) [{mark}]: "
            f"volume {sig['volume_ratio']:.1f}x baseline in the 6h before "
            f"\"{sig['news_title']}\" ({sig['news_source']}, {sig['news_posted_at']}), "
            f"price moved {sig['price_move_pct']:+.1f}% in that window. "
            f"{sig['top_traders_note']}."
        )
    lines += ["", "_Signals are Tetrascope's own computation from CoinGecko data._"]
    return "\n".join(lines)
