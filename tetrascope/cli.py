"""Tetrascope CLI: run any single eye from the terminal.

Usage:
    python -m tetrascope.cli audit <wallet-address>
    python -m tetrascope.cli drift check
    python -m tetrascope.cli peg
    python -m tetrascope.cli news
    python -m tetrascope.cli serve

Reads COINGECKO_API_KEY from the environment (.env supported).
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from . import drift_watch, news_front, peg_watch, trader_audit
from .client import CoinGeckoClient, CoinGeckoError
from .config import SETTINGS
from .store import JsonStore


def _client() -> CoinGeckoClient:
    return CoinGeckoClient(SETTINGS.coingecko_api_key, SETTINGS.coingecko_base_url)


async def cmd_audit(wallet: str) -> int:
    try:
        async with _client() as client:
            report = await trader_audit.audit_wallet(client, wallet)
    except CoinGeckoError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(trader_audit.to_markdown(report))
    return 0


async def cmd_drift_check() -> int:
    store = JsonStore(SETTINGS.data_dir)
    thresholds = {
        "liquidity_drop_pct": SETTINGS.drift_liquidity_drop_pct,
        "top10_jump_pp": SETTINGS.drift_top10_jump_pp,
        "gt_score_move": SETTINGS.drift_gt_score_move,
    }
    try:
        async with _client() as client:
            run = await drift_watch.check_watchlist(client, store, thresholds)
    except CoinGeckoError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for result in run["results"]:
        snap = result.get("snapshot") or {}
        print(
            f"- {result['mint'][:8]}...{result['mint'][-4:]}: {result['status']} "
            f"({snap.get('name') or ''} GT {snap.get('gt_score')} "
            f"liq ${snap.get('liquidity_usd') or 0:,.0f})"
        )
    for alert in run["alerts_raised"]:
        print(f"ALERT [{alert['severity']}] {alert['title']}: {alert['detail']}")
    if not run["alerts_raised"]:
        print("No drift alerts.")
    return 0


async def cmd_peg() -> int:
    try:
        async with _client() as client:
            report = await peg_watch.check_pegs(client, SETTINGS.peg_alert_pct, SETTINGS.peg_watch_pct)
    except CoinGeckoError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(peg_watch.to_markdown(report))
    return 0


async def cmd_news() -> int:
    store = JsonStore(SETTINGS.data_dir)
    try:
        async with _client() as client:
            report = await news_front.scan(
                client, store, SETTINGS.news_volume_ratio, SETTINGS.news_price_move_pct
            )
    except CoinGeckoError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(news_front.to_markdown(report))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tetrascope", description="Tetrascope: four-eyed Solana intelligence agent")
    sub = parser.add_subparsers(dest="command", required=True)

    audit_p = sub.add_parser("audit", help="vet a Solana wallet for copy trading")
    audit_p.add_argument("wallet")

    sub.add_parser("drift", help="run one DriftWatch check over the watchlist")
    sub.add_parser("peg", help="check tokenized-stock pegs")
    sub.add_parser("news", help="run one NewsFront scan")
    sub.add_parser("serve", help="start the dashboard server")

    args = parser.parse_args(argv)
    if args.command == "audit":
        return asyncio.run(cmd_audit(args.wallet))
    if args.command == "drift":
        return asyncio.run(cmd_drift_check())
    if args.command == "peg":
        return asyncio.run(cmd_peg())
    if args.command == "news":
        return asyncio.run(cmd_news())
    if args.command == "serve":
        from .app import main as serve

        serve()
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
