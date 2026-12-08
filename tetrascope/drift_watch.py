"""DriftWatch — security drift monitor.

Tetrascope re-checks every token on its watchlist on a schedule, diffs each new
snapshot against the previous one, and raises an alert when the token's
security posture changes: mint/freeze authority flipped, liquidity drained,
top holders piling in. This is the agent acting on its own over time, not a
one-shot check.
"""

from __future__ import annotations

from .client import CoinGeckoClient, NotFound
from .config import DEFAULT_WATCHLIST
from .scoring import drift_diff
from .store import JsonStore, utcnow_iso


def snapshot_from(token_info: dict, token_data: dict) -> dict:
    """Flatten the API responses into one comparable snapshot."""
    holders = (token_info.get("holders") or {}).get("distribution_percentage") or {}
    return {
        "mint_authority": token_info.get("mint_authority"),
        "freeze_authority": token_info.get("freeze_authority"),
        "gt_score": _f(token_info.get("gt_score")),
        "top10_share": _f(holders.get("top_10")),
        "holders_count": (token_info.get("holders") or {}).get("count"),
        "liquidity_usd": _f(token_data.get("total_reserve_in_usd")),
        "volume_h24": _f((token_data.get("volume_usd") or {}).get("h24")),
        "fdv_usd": _f(token_data.get("fdv_usd")),
        "price_usd": _f(token_data.get("base_token_price_usd")),
        "name": token_info.get("name"),
        "symbol": token_info.get("symbol"),
    }


async def check_token(client: CoinGeckoClient, mint: str) -> dict:
    """Fetch one fresh snapshot for a mint."""
    info = await client.token_info(mint)
    data = await client.token_data(mint)
    snap = snapshot_from(info, data)
    snap["mint"] = mint
    snap["checked_at"] = utcnow_iso()
    return snap


async def check_watchlist(
    client: CoinGeckoClient,
    store: JsonStore,
    thresholds: dict,
    watchlist: list[str] | None = None,
) -> dict:
    """Check every watchlist token, diff against the last snapshot, alert on change.

    Returns the run summary: per-token status plus any alerts raised.
    """
    watchlist = watchlist if watchlist is not None else store.load("watchlist.json", DEFAULT_WATCHLIST)
    snapshots = store.load("snapshots.json", {})
    raised: list[dict] = []
    results: list[dict] = []

    for mint in watchlist:
        try:
            snap = await check_token(client, mint)
        except NotFound:
            results.append({"mint": mint, "status": "not_found", "error": "token not found on CoinGecko"})
            continue
        except Exception as exc:  # noqa: BLE001 - one bad token must not kill the run
            results.append({"mint": mint, "status": "error", "error": str(exc)})
            continue
        previous = snapshots.get(mint)
        if previous is not None:
            for alert in drift_diff(previous, snap, thresholds):
                alert["checked_at"] = snap["checked_at"]
                store.add_alert(alert)
                raised.append(alert)
        snapshots[mint] = snap
        results.append({"mint": mint, "status": "ok", "snapshot": snap})

    store.save("snapshots.json", snapshots)
    return {"checked_at": utcnow_iso(), "results": results, "alerts_raised": raised}


def watchlist_status(store: JsonStore) -> dict:
    """Current watchlist state for the dashboard."""
    watchlist = store.load("watchlist.json", DEFAULT_WATCHLIST)
    snapshots = store.load("snapshots.json", {})
    return {
        "watchlist": watchlist,
        "snapshots": {mint: snapshots.get(mint) for mint in watchlist},
        "alerts": store.alerts(),
    }


def add_to_watchlist(store: JsonStore, mint: str) -> list[str]:
    watchlist = store.load("watchlist.json", DEFAULT_WATCHLIST)
    if mint not in watchlist:
        watchlist.append(mint)
        store.save("watchlist.json", watchlist)
    return watchlist


def remove_from_watchlist(store: JsonStore, mint: str) -> list[str]:
    watchlist = store.load("watchlist.json", DEFAULT_WATCHLIST)
    if mint in watchlist:
        watchlist.remove(mint)
        store.save("watchlist.json", watchlist)
    return watchlist


def _f(value) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None
