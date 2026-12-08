"""Live smoke test for Tetrascope: one real input per module, real API calls.

Usage:
    cp .env.example .env   # paste your CoinGecko Analyst key
    .venv/bin/python scripts/smoke.py

Prints a short result per module and exits non-zero if any module errors.
No data is fabricated: every number comes from the live CoinGecko API.
"""

from __future__ import annotations

import asyncio
import sys

sys.path.insert(0, ".")

from tetrascope import drift_watch, news_front, peg_watch, trader_audit  # noqa: E402
from tetrascope.client import CoinGeckoClient  # noqa: E402
from tetrascope.config import SETTINGS  # noqa: E402
from tetrascope.store import JsonStore  # noqa: E402

# Real inputs used for the demo run.
DEMO_WALLET = "ERo5RiMfU5GcuWwmikUr6ZpcCGy79nmMrpmTak6DmDQG"  # BONK developer wallet
DEMO_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"  # BONK


async def main() -> int:
    store = JsonStore(SETTINGS.data_dir)
    failed = 0

    async with CoinGeckoClient(SETTINGS.coingecko_api_key, SETTINGS.coingecko_base_url) as client:
        print("== 0. ping ==")
        print(await client.ping())

        print("\n== 1. TraderAudit ==")
        try:
            report = await trader_audit.audit_wallet(client, DEMO_WALLET)
            print(trader_audit.to_markdown(report))
        except Exception as exc:  # noqa: BLE001 - smoke test reports, does not raise
            print(f"FAILED: {exc}")
            failed += 1

        print("\n== 2. DriftWatch ==")
        try:
            run = await drift_watch.check_watchlist(
                client,
                store,
                {
                    "liquidity_drop_pct": SETTINGS.drift_liquidity_drop_pct,
                    "top10_jump_pp": SETTINGS.drift_top10_jump_pp,
                    "gt_score_move": SETTINGS.drift_gt_score_move,
                },
                watchlist=[DEMO_MINT],
            )
            for result in run["results"]:
                snap = result.get("snapshot") or {}
                print(
                    f"{result['mint'][:8]}...: {result['status']} "
                    f"({snap.get('name')} GT {snap.get('gt_score')} "
                    f"liq ${snap.get('liquidity_usd') or 0:,.0f})"
                )
            print(f"alerts raised: {len(run['alerts_raised'])}")
        except Exception as exc:  # noqa: BLE001
            print(f"FAILED: {exc}")
            failed += 1

        print("\n== 3. PegWatch ==")
        try:
            report = await peg_watch.check_pegs(client, SETTINGS.peg_alert_pct, SETTINGS.peg_watch_pct)
            print(peg_watch.to_markdown(report))
        except Exception as exc:  # noqa: BLE001
            print(f"FAILED: {exc}")
            failed += 1

        print("\n== 4. NewsFront ==")
        try:
            report = await news_front.scan(
                client, store, SETTINGS.news_volume_ratio, SETTINGS.news_price_move_pct
            )
            print(news_front.to_markdown(report))
        except Exception as exc:  # noqa: BLE001
            print(f"FAILED: {exc}")
            failed += 1

    print(f"\nSmoke test done, {failed} module(s) failed.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
