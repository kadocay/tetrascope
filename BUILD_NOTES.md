# Tetrascope — build notes

Built 2026-12-09 for the Long Tail hackathon (CoinGecko API x Superteam), AI Agents track.
Deadline: 15 Dec 2026, 23:59 UTC. Submitted to Superteam Earn on 2026-12-09
("Submission Received!"); edits after that date are pre-deadline improvements.

## What works

All four modules run end to end against the live CoinGecko Pro API
(Analyst plan key, verified with `/ping` and real reads on 2026-12-09).

- **TraderAudit** — wallet PnL, trades, balances, transfers; score + verdict + reasons.
- **DriftWatch** — watchlist snapshots, diffing, alert feed, background loop, add/remove via API.
- **PegWatch** — 8 xStocks resolved live, peg deviations ranked, DEPEG/WATCH/PEG_OK.
- **NewsFront** — news + insights scan, coin-to-mint resolution, pre-news volume/price signals.
- **Dashboard** — FastAPI + single-page HTML, four sections, alert feed, auto-refresh.
- **CLI** — `audit`, `drift`, `peg`, `news`, `serve` subcommands.
- **Tests** — 15 unit tests pass (`tests/test_scoring.py`, fixtures only, no network).

## Live test log (2026-12-09, `scripts/smoke.py` + CLI)

- `ping`: `{"gecko_says": "(V3) To the Moon!"}`
- **TraderAudit** on the BONK developer wallet
  `ERo5RiMfU5GcuWwmikUr6ZpcCGy79nmMrpmTak6DmDQG`:
  verdict **TRUSTWORTHY, 70/100**; realized PnL $2,804.23; unrealized
  -$2,075.05; win rate 100% across 100 closed tokens; portfolio $95.18
  across 417 tokens; median hold n/a (too few paired trades on the first
  page). Reasons: unrealized PnL wipes out more than half of realized profit;
  round-trip transfers with 2 counterparties (wash-trading heuristic flag).
- **DriftWatch** on BONK `DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263`:
  snapshot ok, GT score 56.6, liquidity $1,304,145, 0 alerts on the first run
  (no baseline snapshot existed yet to diff against).
- **PegWatch** (full 8-token run): GOOGLX **+1.55% DEPEG** (Solana $287.69 vs
  underlying $283.29); NVDAX +0.70% WATCH; SPYX +0.54% WATCH; MSFTX +0.44%,
  TSLAX -0.42%, METAX +0.25%, AAPLX +0.16%, AMZNX -0.11% (all PEG_OK).
- **NewsFront**: one signal in the scan — BIO (Bio Protocol), volume 1.8x
  baseline in the 6h before the CoinGecko AI Insights item (2026-12-08
  17:56 UTC), price +0.1% in that window; noted, not flagged (below the
  2.0x / 2% bars); 10 top traders on record.
- **Dashboard** (`python -m tetrascope.cli serve`): verified end to end on
  2026-12-09 — `/api/health` ok, `/api/audit`, `/api/drift`, `/api/peg`,
  `/api/news`, `/api/alerts` all return live data, background loops run
  (NewsFront loop logged "1 signals, 0 flagged"). Screenshots taken with a
  headless Chromium (Playwright) of the real dashboard:
  `docs/screenshots/dashboard-top.png` and `docs/screenshots/dashboard-full.png`
  — all four eyes populated, GOOGLX DEPEG +1.48% visible in the capture.

## RWA mapping finding — RESOLVED, no scope cut needed

The risky part of PegWatch was mapping an RWA entry to its Solana mint.
It resolves cleanly, verified live:

1. `GET /rwas/issuers/xstocks-ecosystem` returns the issuer with a `tokens`
   list; each token has `platforms.solana` = the mint address.
2. The underlying RWA id is usually the xStock coin id minus `-xstock`
   (`apple-xstock` -> `apple`), validated with `GET /rwas/{id}`.
   Three exceptions needed overrides, resolved against the live
   `/rwas/list`: `alphabet-xstock` -> `alphabet-class-c` (GOOGLX tracks
   Alphabet Class C), `meta-xstock` -> `meta-platforms`,
   `sp500-xstock` -> `spdr-s-p-500-etf-trust` (SPYX tracks the SPDR S&P 500 ETF).
3. Underlying price: `GET /rwas/{id}/market_chart?days=1`, last
   `tokenized_prices` point (AAPL $352.50 at 2026-12-08 18:05 UTC).
4. Solana price: `GET /onchain/simple/networks/solana/token_price/{mint}`
   (AAPLx $352.70 at the same time, deviation +0.06%).

No mapping was faked: every mint in the universe comes from the issuer
endpoint, and every RWA id is validated before use. Unresolvable symbols
are reported in the `skipped` list, not silently dropped.

## What still needs the user

- Paste the CoinGecko Analyst key into `.env` (`cp .env.example .env`).
  The key is never in the repo; `.env` is gitignored. The app refuses API
  calls without it and says so.
- Optional: `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` for Telegram alerts.
- Then: `pip install -r requirements.txt` and `python -m tetrascope.cli serve`.

## Environment notes (sandbox only)

Two issues came up while testing in this sandbox; both are handled in
`tetrascope/client.py` (`http_client_kwargs()`) and do not affect normal machines:

- httpx raises `InvalidURL` on bracketed IPv6 entries (`[::1]`) in `no_proxy`
  when `trust_env` is on. The client reads the proxy URL directly instead.
- httpx verifies TLS with certifi, which does not trust this sandbox's egress
  CA. The client uses the OS default SSL context (honors `SSL_CERT_FILE`),
  the same one urllib uses.

## Known limits

- TraderAudit win rate covers the `token_stats` the PnL endpoint returns
  (observed: 100 entries), not the wallet's full history.
- Top traders only covers tokens created after 1 Sep 2023 (BONK returns
  404); the code reports that as unavailable instead of failing.
- NewsFront skips news/insight items without `related_coin_ids`.
- DriftWatch checks on a schedule (default 15 min); it is a monitor, not a
  real-time feed.

## Commands

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # paste COINGECKO_API_KEY
.venv/bin/python -m pytest tests/ -q
.venv/bin/python scripts/smoke.py        # live smoke test, one input per module
.venv/bin/python -m tetrascope.cli serve      # dashboard at http://127.0.0.1:8000
.venv/bin/python -m tetrascope.cli audit <wallet>
.venv/bin/python -m tetrascope.cli peg
.venv/bin/python -m tetrascope.cli news
```
