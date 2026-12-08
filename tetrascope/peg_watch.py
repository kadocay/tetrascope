"""PegWatch — RWA peg watchdog.

Tokenized stocks on Solana (xStocks) should track the underlying stock.
Tetrascope resolves each xStock to its Solana mint from the issuer endpoint
(no hardcoded mints), reads the underlying price from the RWA market chart
and the Solana token price from the onchain price endpoint, then ranks the
tokens by how tightly they hold the peg.

RWA mapping, verified live 2026-12-09:
  /rwas/issuers/xstocks-ecosystem -> tokens[].platforms.solana (the mint)
  /rwas/{rwa-id}/market_chart?days=1 -> tokenized_prices, last point is the
  current underlying price (e.g. AAPL $352.50 at 2026-12-08 18:05 UTC)
  /onchain/simple/networks/solana/token_price/{mint} -> Solana token price
  (e.g. AAPLx $352.70 at the same time, deviation +0.06%)
The RWA id is the xStock token id minus the "-xstock" suffix
("apple-xstock" -> "apple"), validated with a /rwas/{id} call.
"""

from __future__ import annotations

from .client import CoinGeckoClient, NotFound
from .config import PEG_SYMBOLS
from .scoring import peg_deviation, peg_status

ISSUER_ID = "xstocks-ecosystem"

# The RWA id is usually the xStock token id minus "-xstock", but a few
# underlyings have different ids in the RWA catalogue. These overrides were
# resolved against the live /rwas/list on 2026-12-09.
RWA_ID_OVERRIDES = {
    "alphabet-xstock": "alphabet-class-c",  # GOOGLX tracks Alphabet Class C (GOOG)
    "meta-xstock": "meta-platforms",
    "sp500-xstock": "spdr-s-p-500-etf-trust",  # SPYX tracks the SPDR S&P 500 ETF (SPY)
}


async def resolve_universe(client: CoinGeckoClient) -> dict:
    """Resolve the xStocks universe to Solana mints, live.

    Returns {symbol: {"mint": ..., "coin_id": ..., "rwa_id": ..., "name": ...}}.
    Symbols that cannot be resolved are skipped and reported.
    """
    issuer = await client.rwa_issuer(ISSUER_ID)
    by_symbol = {}
    for token in issuer.get("tokens", []):
        platforms = token.get("platforms") or {}
        mint = platforms.get("solana")
        if not mint:
            continue
        by_symbol[(token.get("symbol") or "").upper()] = {
            "mint": mint,
            "coin_id": token.get("id"),
            "name": token.get("name"),
        }

    universe: dict[str, dict] = {}
    skipped: list[dict] = []
    for symbol in PEG_SYMBOLS:
        entry = by_symbol.get(symbol)
        if entry is None:
            skipped.append({"symbol": symbol, "reason": "not in xStocks issuer list"})
            continue
        rwa_id = RWA_ID_OVERRIDES.get(entry["coin_id"]) or (entry["coin_id"] or "").removesuffix("-xstock")
        try:
            await client.rwa(rwa_id)
        except NotFound:
            skipped.append({"symbol": symbol, "reason": f"RWA id {rwa_id} not found"})
            continue
        entry["rwa_id"] = rwa_id
        universe[symbol] = entry
    return {"universe": universe, "skipped": skipped}


async def underlying_price(client: CoinGeckoClient, rwa_id: str) -> tuple[float | None, str | None]:
    """Current underlying stock price from the RWA market chart (last point)."""
    chart = await client.rwa_market_chart(rwa_id, days=1)
    points = chart.get("tokenized_prices") or []
    if not points:
        return None, None
    ts_ms, price = points[-1]
    return float(price), _iso_from_ms(ts_ms)


async def check_pegs(client: CoinGeckoClient, alert_pct: float = 1.0, watch_pct: float = 0.5) -> dict:
    """Check every tracked tokenized stock and rank by peg deviation."""
    resolved = await resolve_universe(client)
    universe = resolved["universe"]
    rows: list[dict] = []

    if universe:
        mints = [entry["mint"] for entry in universe.values()]
        prices = await client.token_price(mints)
        for symbol, entry in universe.items():
            raw_price = prices.get(entry["mint"])
            if isinstance(raw_price, dict):
                sol_price = _f(raw_price.get("value") or raw_price.get("price"))
            else:
                # token_price returns {mint: "352.69"} — a plain string.
                sol_price = _f(raw_price)
            under, under_ts = await underlying_price(client, entry["rwa_id"])
            # Stock markets close on weekends/holidays: a "current" underlying
            # price from Friday is stale on Monday, and comparing it against
            # a live Solana price would raise a false DEPEG.
            stale = under is not None and _is_stale(under_ts)
            if sol_price is None or under is None or stale:
                rows.append(
                    {
                        "symbol": symbol,
                        "name": entry["name"],
                        "mint": entry["mint"],
                        "status": "STALE_UNDERLYING" if stale else "NO_DATA",
                        "sol_price_usd": sol_price,
                        "underlying_price_usd": under,
                        "underlying_at": under_ts,
                        "deviation_pct": None,
                    }
                )
                continue
            dev = peg_deviation(sol_price, under)
            rows.append(
                {
                    "symbol": symbol,
                    "name": entry["name"],
                    "mint": entry["mint"],
                    "status": peg_status(dev, alert_pct, watch_pct),
                    "sol_price_usd": sol_price,
                    "underlying_price_usd": under,
                    "underlying_at": under_ts,
                    "deviation_pct": dev,
                    "geckoterminal_url": f"https://www.geckoterminal.com/solana/pools/{entry['mint']}",
                }
            )

    rows.sort(key=lambda r: abs(r["deviation_pct"] or 0), reverse=True)
    alerts = [r for r in rows if r["status"] == "DEPEG"]
    return {
        "module": "PegWatch",
        "rows": rows,
        "alerts": alerts,
        "skipped": resolved["skipped"],
        "issuer": ISSUER_ID,
    }


def _f(value) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _iso_from_ms(ts_ms: int) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).isoformat(timespec="seconds")


def _is_stale(iso_ts: str | None, max_age_hours: float = 36.0) -> bool:
    """True when an underlying-price timestamp is older than ~1 trading day.

    36h covers a normal weekend gap (Friday close -> Monday morning is ~60h,
    so that still counts stale) without flagging a price from yesterday.
    """
    if not iso_ts:
        return True
    from datetime import datetime, timezone

    try:
        ts = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    except ValueError:
        return True
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    age = (datetime.now(timezone.utc) - ts).total_seconds() / 3600
    return age > max_age_hours


def _fmt_usd(value) -> str:
    return f"${value:,.2f}" if value is not None else "n/a"


def to_markdown(report: dict) -> str:
    lines = ["# PegWatch: tokenized stocks vs their underlying", ""]
    for row in report["rows"]:
        if row["deviation_pct"] is None:
            lines.append(f"- **{row['symbol']}**: no data (Solana {_fmt_usd(row['sol_price_usd'])}, underlying {_fmt_usd(row['underlying_price_usd'])})")
        else:
            lines.append(
                f"- **{row['symbol']}** ({row['name']}): Solana ${row['sol_price_usd']:,.2f} "
                f"vs underlying ${row['underlying_price_usd']:,.2f} "
                f"-> deviation {row['deviation_pct']:+.2f}% [{row['status']}]"
            )
    if report["skipped"]:
        lines += ["", "Skipped (could not resolve):"]
        for s in report["skipped"]:
            lines.append(f"- {s['symbol']}: {s['reason']}")
    lines += ["", "_Deviation is Tetrascope's own computation from CoinGecko data._"]
    return "\n".join(lines)
