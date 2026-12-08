# 👁 Tetrascope — Four-Eyed Solana Intelligence

One agent watching Solana from four directions, built for the **Long Tail hackathon (CoinGecko API x Superteam), AI Agents track**. It only taps you when something others miss shows up.

![Tetrascope dashboard](docs/screenshots/dashboard-top.png)

## The four eyes

| Eye | What it watches | What it tells you |
| --- | --- | --- |
| **TraderAudit** | A Solana wallet's PnL, trades, balances, transfers | Whether the trader is worth copying: **TRUSTWORTHY / MIXED / DO NOT COPY**, with the exact figures behind the verdict |
| **DriftWatch** | Tokens on a watchlist, re-checked on a schedule | When a token's security posture *changes*: mint/freeze authority flipped, liquidity drained, top holders piling in |
| **PegWatch** | Tokenized stocks (xStocks) on Solana vs their underlying | Which tokens hold their peg and which are depegging, ranked by deviation |
| **NewsFront** | CoinGecko news + AI insights with related coins | Tokens whose volume spiked in the 6 hours *before* a news item broke — possible pre-announcement moves |

Every number comes from a live CoinGecko API call. Scores, verdicts and signals are Tetrascope's own computation, not CoinGecko data — they are labelled as such in the UI.

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # paste your CoinGecko Analyst key
python -m tetrascope.cli serve   # dashboard at http://127.0.0.1:8000
```

The CoinGecko Analyst key is the free hackathon key from the Long Tail access form. Without it the app refuses to start API calls and tells you exactly what is missing. The key lives only in your local `.env` — it is never committed (see `.gitignore`).

### CLI

```bash
python -m tetrascope.cli audit <wallet-address>   # vet one wallet, prints a Markdown memo
python -m tetrascope.cli drift                    # one DriftWatch check over the watchlist
python -m tetrascope.cli peg                      # tokenized-stock peg report
python -m tetrascope.cli news                     # one NewsFront scan
```

### Optional Telegram alerts

Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env` (create a bot with @BotFather). DriftWatch and PegWatch alerts are then sent to your chat as well as the in-app alert feed.

## How CoinGecko API is used

Tetrascope is driven by the CoinGecko Pro API (`https://pro-api.coingecko.com/api/v3`, header `x-cg-pro-api-key`). The API is the core of the product, not an add-on: without it there is nothing to show.

- **TraderAudit** — `/onchain/wallets/{address}/pnl`, `/onchain/networks/solana/wallets/{address}/trades`, `/onchain/wallets/{address}/balances`, `/onchain/networks/solana/wallets/{address}/transfers`.
- **DriftWatch** — `/onchain/networks/solana/tokens/{address}/info` (mint/freeze authority, GT score, holder distribution) and `/onchain/networks/solana/tokens/{address}` (liquidity, volume, FDV).
- **PegWatch** — `/rwas/issuers/xstocks-ecosystem` (resolves every xStock to its Solana mint — no hardcoded mints), `/rwas/{id}/market_chart` (underlying stock price), `/onchain/simple/networks/solana/token_price/{addresses}` (Solana token price).
- **NewsFront** — `/news` and `/insights` (items with `related_coin_ids`), `/coins/{id}` (resolves a coin to its Solana mint), `/onchain/networks/solana/tokens/{address}` (top pool) and `/onchain/networks/solana/pools/{pool}/ohlcv/hour` (pre-news vs baseline volume).

All CoinGecko data is attributed wherever it is shown ("Data: CoinGecko API").

## How Solana is used

Everything Tetrascope watches lives on Solana: wallets, token mints, pools and tokenized-stock mints are all Solana addresses. The agent reads Solana onchain data through CoinGecko's onchain endpoints (network id `solana`), tracks Solana tokenized stocks, and scores Solana traders. No Solana transaction is ever sent — Tetrascope is a read-only watcher.

## Screenshots

![Tetrascope dashboard — full page](docs/screenshots/dashboard-full.png)

Screenshots are from a live run (BONK developer wallet audit, BONK + AAPLx drift watchlist, 8 xStocks pegs, latest news scan). The run caught a real depeg: GOOGLX trading about 1.5% above its underlying at the time.

## Project layout

```
tetrascope/
  client.py        CoinGecko Pro API client (async, httpx)
  trader_audit.py  Eye 1: wallet vetting + Markdown memo
  drift_watch.py   Eye 2: watchlist snapshots, diffing, alerts
  peg_watch.py     Eye 3: RWA -> Solana mint resolution + peg ranking
  news_front.py    Eye 4: pre-news accumulation scan
  scoring.py       Pure scoring/diff logic (unit tested, no network)
  store.py         JSON state: watchlist, snapshots, alerts, caches
  telegram.py      Optional Telegram alerts
  app.py           FastAPI dashboard + background watcher loops
  cli.py           CLI for each eye
  static/dashboard.html   Single-page dashboard (no build step)
tests/test_scoring.py     Unit tests with fixtures (15 tests)
scripts/smoke.py          Live smoke test, one real input per module
```

## Known limits

- TraderAudit win rate covers the `token_stats` the PnL endpoint returns (observed: 100 entries), not the wallet's full history.
- Top traders only covers tokens created after 1 Sep 2023; older tokens report that as unavailable instead of failing.
- NewsFront can only flag what the news feed covers; items without `related_coin_ids` are skipped.
- DriftWatch checks on a schedule (default 15 min); it is a monitor, not a real-time feed.
- See [BUILD_NOTES.md](BUILD_NOTES.md) for the full live-test log and the RWA mapping finding.
