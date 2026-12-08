"""Tetrascope FastAPI app: one dashboard, four eyes, background watcher loops."""

from __future__ import annotations

import asyncio
import logging
import os

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import drift_watch, news_front, peg_watch, trader_audit
from .client import CoinGeckoClient, CoinGeckoError
from .config import SETTINGS
from .store import JsonStore
from .telegram import format_drift_alert, format_peg_alert, send_alert

logger = logging.getLogger("tetrascope")
logging.basicConfig(level=logging.INFO)

app = FastAPI(title="Tetrascope", description="Four-eyed Solana intelligence agent")
STORE = JsonStore(SETTINGS.data_dir)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DASHBOARD = os.path.join(BASE_DIR, "static", "dashboard.html")

_stop = asyncio.Event()


def _client() -> CoinGeckoClient:
    return CoinGeckoClient(SETTINGS.coingecko_api_key, SETTINGS.coingecko_base_url)


def _thresholds() -> dict:
    return {
        "liquidity_drop_pct": SETTINGS.drift_liquidity_drop_pct,
        "top10_jump_pp": SETTINGS.drift_top10_jump_pp,
        "gt_score_move": SETTINGS.drift_gt_score_move,
    }


async def _maybe_telegram(text: str) -> None:
    await send_alert(SETTINGS.telegram_bot_token, SETTINGS.telegram_chat_id, text)


async def drift_loop() -> None:
    """Background DriftWatch loop."""
    await asyncio.sleep(10)  # let the server start first
    while not _stop.is_set():
        try:
            async with _client() as client:
                run = await drift_watch.check_watchlist(client, STORE, _thresholds())
            for alert in run["alerts_raised"]:
                await _maybe_telegram(format_drift_alert(alert))
            logger.info("DriftWatch run done, %d alerts", len(run["alerts_raised"]))
        except CoinGeckoError as exc:
            logger.warning("DriftWatch run failed: %s", exc)
        except Exception as exc:  # noqa: BLE001 - loop must survive
            logger.warning("DriftWatch run error: %s", exc)
        await asyncio.sleep(SETTINGS.drift_interval_minutes * 60)


async def peg_loop() -> None:
    """Background PegWatch loop."""
    await asyncio.sleep(20)
    while not _stop.is_set():
        try:
            async with _client() as client:
                report = await peg_watch.check_pegs(
                    client, SETTINGS.peg_alert_pct, SETTINGS.peg_watch_pct
                )
            STORE.save("peg_latest.json", report)
            for row in report["alerts"]:
                await _maybe_telegram(format_peg_alert(row))
            logger.info("PegWatch run done, %d depegs", len(report["alerts"]))
        except CoinGeckoError as exc:
            logger.warning("PegWatch run failed: %s", exc)
        except Exception as exc:  # noqa: BLE001 - loop must survive
            logger.warning("PegWatch run error: %s", exc)
        await asyncio.sleep(SETTINGS.peg_interval_minutes * 60)


async def news_loop() -> None:
    """Background NewsFront loop."""
    await asyncio.sleep(30)
    while not _stop.is_set():
        try:
            async with _client() as client:
                report = await news_front.scan(
                    client, STORE, SETTINGS.news_volume_ratio, SETTINGS.news_price_move_pct
                )
            STORE.save("news_latest.json", report)
            logger.info(
                "NewsFront run done, %d signals, %d flagged",
                len(report["signals"]),
                len(report["flagged"]),
            )
        except CoinGeckoError as exc:
            logger.warning("NewsFront run failed: %s", exc)
        except Exception as exc:  # noqa: BLE001 - loop must survive
            logger.warning("NewsFront run error: %s", exc)
        await asyncio.sleep(SETTINGS.news_interval_minutes * 60)


@app.on_event("startup")
async def startup() -> None:
    STORE.load("watchlist.json", None)
    asyncio.create_task(drift_loop())
    asyncio.create_task(peg_loop())
    asyncio.create_task(news_loop())


@app.on_event("shutdown")
async def shutdown() -> None:
    _stop.set()


@app.get("/")
async def dashboard():
    return FileResponse(DASHBOARD, media_type="text/html")


@app.get("/api/health")
async def health():
    return {"status": "ok", "key_configured": bool(SETTINGS.coingecko_api_key)}


@app.get("/api/audit")
async def audit(wallet: str):
    try:
        async with _client() as client:
            return await trader_audit.audit_wallet(client, wallet)
    except CoinGeckoError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/drift")
async def drift_status():
    return drift_watch.watchlist_status(STORE)


class WatchlistIn(BaseModel):
    mint: str


@app.post("/api/drift/watchlist")
async def drift_add(body: WatchlistIn):
    return {"watchlist": drift_watch.add_to_watchlist(STORE, body.mint.strip())}


@app.delete("/api/drift/watchlist/{mint}")
async def drift_remove(mint: str):
    return {"watchlist": drift_watch.remove_from_watchlist(STORE, mint)}


@app.post("/api/drift/check")
async def drift_check_now():
    try:
        async with _client() as client:
            run = await drift_watch.check_watchlist(client, STORE, _thresholds())
        for alert in run["alerts_raised"]:
            await _maybe_telegram(format_drift_alert(alert))
        return run
    except CoinGeckoError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/peg")
async def peg_now():
    cached = STORE.load("peg_latest.json", None)
    if cached:
        return cached
    try:
        async with _client() as client:
            report = await peg_watch.check_pegs(client, SETTINGS.peg_alert_pct, SETTINGS.peg_watch_pct)
        STORE.save("peg_latest.json", report)
        return report
    except CoinGeckoError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/news")
async def news_now():
    cached = STORE.load("news_latest.json", None)
    if cached:
        return cached
    try:
        async with _client() as client:
            report = await news_front.scan(
                client, STORE, SETTINGS.news_volume_ratio, SETTINGS.news_price_move_pct
            )
        STORE.save("news_latest.json", report)
        return report
    except CoinGeckoError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/alerts")
async def alerts():
    return {"alerts": STORE.alerts()}


def main() -> None:
    import uvicorn

    uvicorn.run(app, host=SETTINGS.host, port=SETTINGS.port)


if __name__ == "__main__":
    main()
