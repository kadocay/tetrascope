"""Async CoinGecko Pro API client.

All data Tetrascope shows comes from here. The API key is read from the
COINGECKO_API_KEY environment variable and sent as the x-cg-pro-api-key
header. The key is never logged.
"""

from __future__ import annotations

import os
import ssl

import httpx

PRO_BASE_URL = "https://pro-api.coingecko.com/api/v3"


def http_client_kwargs() -> dict:
    """httpx kwargs that work in sandboxed environments.

    httpx parses no_proxy itself when trust_env is on, and bracketed IPv6
    entries such as [::1] make it raise InvalidURL. Read the proxy URL
    directly instead of trusting the environment. Verification uses the
    operating system's default SSL context (which honors SSL_CERT_FILE),
    not certifi, so egress proxies with a local CA keep working.
    """
    proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
    return {
        "trust_env": False,
        "proxy": proxy or None,
        "verify": ssl.create_default_context(),
    }


class CoinGeckoError(Exception):
    """Base error for CoinGecko API failures."""


class NotFound(CoinGeckoError):
    """The requested resource does not exist (HTTP 404)."""


class RateLimited(CoinGeckoError):
    """Rate limit hit (HTTP 429)."""


class Unauthorized(CoinGeckoError):
    """Bad or missing API key (HTTP 401/403)."""


class CoinGeckoClient:
    """Minimal async client for the CoinGecko Pro API (onchain + RWA + news)."""

    def __init__(
        self,
        api_key: str,
        base_url: str = PRO_BASE_URL,
        timeout: float = 30.0,
    ) -> None:
        if not api_key:
            raise CoinGeckoError(
                "COINGECKO_API_KEY is not set. Copy .env.example to .env and "
                "paste the CoinGecko Analyst key you claimed for the hackathon."
            )
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "CoinGeckoClient":
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            headers={"x-cg-pro-api-key": self._api_key, "Accept": "application/json"},
            timeout=self._timeout,
            **http_client_kwargs(),
        )
        return self

    async def __aexit__(self, *exc) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def get(self, path: str, params: dict | None = None):
        """GET a path relative to the API base. Returns parsed JSON."""
        if self._client is None:
            raise CoinGeckoError("client is not open; use `async with`.")
        try:
            resp = await self._client.get(path, params=params or {})
        except httpx.HTTPError as exc:
            raise CoinGeckoError(f"request to {path} failed: {exc}") from exc
        if resp.status_code == 404:
            raise NotFound(f"{path} not found")
        if resp.status_code in (401, 403):
            raise Unauthorized(f"{path} rejected the API key (HTTP {resp.status_code})")
        if resp.status_code == 429:
            raise RateLimited("CoinGecko rate limit hit (HTTP 429)")
        if resp.status_code >= 400:
            raise CoinGeckoError(f"{path} failed with HTTP {resp.status_code}: {resp.text[:300]}")
        try:
            return resp.json()
        except ValueError as exc:
            raise CoinGeckoError(f"{path} returned non-JSON data") from exc


def _attributes(data, path: str) -> dict:
    """Pull data.data.attributes out of a response, or raise CoinGeckoError.

    CoinGecko occasionally returns a 200 with an unexpected shape; without
    this, a bare KeyError/TypeError would bypass every error handler.
    """
    try:
        attrs = data["data"]["attributes"]
    except (KeyError, TypeError) as exc:
        raise CoinGeckoError(f"{path} returned an unexpected shape") from exc
    if not isinstance(attrs, dict):
        raise CoinGeckoError(f"{path} returned an unexpected shape")
    return attrs

    # -- health ---------------------------------------------------------
    async def ping(self) -> dict:
        return await self.get("/ping")

    # -- onchain: tokens -------------------------------------------------
    async def token_info(self, mint: str) -> dict:
        """Token name, GT score, mint/freeze authority, holder distribution."""
        data = await self.get(f"/onchain/networks/solana/tokens/{mint}/info")
        return _attributes(data, "token_info")

    async def token_data(self, mint: str, include_top_pools: bool = True) -> dict:
        """Market data (FDV, market cap, liquidity, volume) + top pools."""
        params = {"include": "top_pools"} if include_top_pools else None
        data = await self.get(f"/onchain/networks/solana/tokens/{mint}", params=params)
        out = dict(_attributes(data, "token_data"))
        pools = []
        for item in data.get("included", []):
            if item.get("type") == "pool":
                pools.append(
                    {
                        "address": item["attributes"].get("address"),
                        "name": item["attributes"].get("name"),
                        "price_usd": item["attributes"].get("base_token_price_usd"),
                    }
                )
        out["_top_pools"] = pools
        return out

    async def token_price(self, mints: list[str], include_24hr_change: bool = True) -> dict:
        """Current price (+24h change) for one or more Solana mints."""
        params = {"include_24hr_change": str(include_24hr_change).lower()}
        data = await self.get(
            f"/onchain/simple/networks/solana/token_price/{','.join(mints)}",
            params=params,
        )
        return _attributes(data, "token_price").get("token_prices", {})

    async def top_holders(self, mint: str) -> list[dict]:
        data = await self.get(f"/onchain/networks/solana/tokens/{mint}/top_holders")
        return _attributes(data, "top_holders").get("holders", [])

    async def top_traders(self, mint: str) -> list[dict]:
        """Top traders. 404s for tokens created before 1 Sep 2023."""
        data = await self.get(f"/onchain/networks/solana/tokens/{mint}/top_traders")
        return _attributes(data, "top_traders").get("traders", [])

    async def pool_ohlcv(
        self, pool_address: str, timeframe: str = "hour", limit: int = 30
    ) -> list[list]:
        """OHLCV candles: [timestamp, open, high, low, close, volume]."""
        data = await self.get(
            f"/onchain/networks/solana/pools/{pool_address}/ohlcv/{timeframe}",
            params={"limit": limit},
        )
        return _attributes(data, "pool_ohlcv").get("ohlcv_list", [])

    async def new_pools(self) -> list[dict]:
        data = await self.get("/onchain/networks/solana/new_pools")
        return data.get("data", [])

    # -- onchain: wallets -------------------------------------------------
    async def wallet_pnl(self, wallet: str) -> dict:
        data = await self.get(f"/onchain/wallets/{wallet}/pnl", params={"networks": "solana"})
        return _attributes(data, "wallet_pnl")

    async def wallet_trades(self, wallet: str) -> list[dict]:
        data = await self.get(f"/onchain/networks/solana/wallets/{wallet}/trades")
        return [
            item["attributes"]
            for item in data.get("data", [])
            if isinstance(item, dict) and "attributes" in item
        ]

    async def wallet_balances(self, wallet: str) -> dict:
        data = await self.get(
            f"/onchain/wallets/{wallet}/balances", params={"networks": "solana"}
        )
        return _attributes(data, "wallet_balances")

    async def wallet_transfers(self, wallet: str) -> list[dict]:
        data = await self.get(f"/onchain/networks/solana/wallets/{wallet}/transfers")
        return [
            item["attributes"]
            for item in data.get("data", [])
            if isinstance(item, dict) and "attributes" in item
        ]

    # -- RWA ---------------------------------------------------------------
    async def rwas_list(self) -> list[dict]:
        return await self.get("/rwas/list")

    async def rwa(self, rwa_id: str) -> dict:
        return await self.get(f"/rwas/{rwa_id}")

    async def rwa_market_chart(self, rwa_id: str, days: int = 1) -> dict:
        """Tokenized price history; last point is the current underlying price."""
        return await self.get(f"/rwas/{rwa_id}/market_chart", params={"days": days})

    async def rwa_issuer(self, issuer_id: str) -> dict:
        """Issuer detail, including its tokens with per-chain contract addresses."""
        return await self.get(f"/rwas/issuers/{issuer_id}")

    # -- search / coins -----------------------------------------------------
    async def search(self, query: str) -> dict:
        return await self.get("/search", params={"query": query})

    async def coin(self, coin_id: str) -> dict:
        return await self.get(
            f"/coins/{coin_id}",
            params={
                "localization": "false",
                "tickers": "false",
                "market_data": "true",
                "community_data": "false",
                "developer_data": "false",
                "sparkline": "false",
            },
        )

    async def resolve_solana_mint(self, coin_id: str) -> str | None:
        """Map a CoinGecko coin id to its Solana mint address, if it has one."""
        try:
            data = await self.coin(coin_id)
        except NotFound:
            return None
        platforms = data.get("platforms") or {}
        return platforms.get("solana") or None

    # -- news / insights ------------------------------------------------------
    async def news(self, per_page: int = 10) -> list[dict]:
        return await self.get("/news", params={"per_page": per_page})

    async def insights(self, per_page: int = 10) -> list[dict]:
        return await self.get("/insights", params={"per_page": per_page})
