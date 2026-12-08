"""Configuration for Tetrascope, read from the environment (.env supported)."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def _env_int(*names: str, default: int) -> int:
    """First set env var wins; falls back to default on bad values."""
    for name in names:
        raw = os.environ.get(name)
        if raw is None:
            continue
        try:
            return int(raw)
        except ValueError:
            return default
    return default


@dataclass(frozen=True)
class Settings:
    coingecko_api_key: str = os.environ.get("COINGECKO_API_KEY", "")
    coingecko_base_url: str = os.environ.get(
        "COINGECKO_BASE_URL", "https://pro-api.coingecko.com/api/v3"
    )
    # DriftWatch: how often the background loop re-checks the watchlist.
    drift_interval_minutes: int = _int("DRIFT_INTERVAL_MINUTES", 15)
    peg_interval_minutes: int = _int("PEG_INTERVAL_MINUTES", 30)
    news_interval_minutes: int = _int("NEWS_INTERVAL_MINUTES", 30)
    # DriftWatch alert thresholds.
    drift_liquidity_drop_pct: float = _float("DRIFT_LIQUIDITY_DROP_PCT", 30.0)
    drift_top10_jump_pp: float = _float("DRIFT_TOP10_JUMP_PP", 5.0)
    drift_gt_score_move: float = _float("DRIFT_GT_SCORE_MOVE", 10.0)
    # PegWatch: |deviation| above this is a depeg alert.
    peg_alert_pct: float = _float("PEG_ALERT_PCT", 1.0)
    peg_watch_pct: float = _float("PEG_WATCH_PCT", 0.5)
    # NewsFront: pre-news volume ratio and price move that count as a signal.
    news_volume_ratio: float = _float("NEWS_VOLUME_RATIO", 2.0)
    news_price_move_pct: float = _float("NEWS_PRICE_MOVE_PCT", 2.0)
    # Optional Telegram alerts (both must be set).
    telegram_bot_token: str = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    telegram_chat_id: str = os.environ.get("TELEGRAM_CHAT_ID", "")
    # Where Tetrascope keeps its local state (gitignored).
    data_dir: str = os.environ.get(
        "TETRASCOPE_DATA_DIR", os.environ.get("ARGUS_DATA_DIR", "data")
    )
    host: str = os.environ.get(
        "TETRASCOPE_HOST", os.environ.get("ARGUS_HOST", "127.0.0.1")
    )
    port: int = _env_int("TETRASCOPE_PORT", "ARGUS_PORT", default=8000)


SETTINGS = Settings()

# Default DriftWatch watchlist: BONK (big memecoin) and AAPLx (tokenized stock).
DEFAULT_WATCHLIST = [
    "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",  # BONK
    "XsbEhLAtcf6HdfpFZ5xEMdqW8nfAvcsP5bdudRLJzJp",  # AAPLx
]

# PegWatch universe: xStocks symbols to track, resolved live from the
# xStocks issuer endpoint (never hardcoded mints).
PEG_SYMBOLS = ["AAPLX", "TSLAX", "NVDAX", "MSFTX", "AMZNX", "GOOGLX", "METAX", "SPYX"]

WSOL = "So11111111111111111111111111111111111111112"
