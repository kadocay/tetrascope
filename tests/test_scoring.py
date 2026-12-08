"""Unit tests for Tetrascope scoring/diff logic, using fixture data only.

No network access. Run: .venv/bin/python -m pytest tests/ -v
"""

import pytest

from tetrascope.peg_watch import _is_stale
from tetrascope.scoring import (
    drift_diff,
    median,
    pair_hold_times,
    peg_deviation,
    peg_status,
    pre_news_signal,
    trader_score,
    wash_trading_flags,
)


def _pnl(realized, token_stats):
    return {
        "total_realized_pnl_usd": str(realized),
        "total_unrealized_pnl_usd": "0",
        "token_stats": token_stats,
    }


def _token(symbol, realized):
    return {"symbol": symbol, "realized_pnl_usd": str(realized)}


def test_trader_score_steady_winner_is_trustworthy():
    stats = [_token(f"T{i}", 100.0) for i in range(10)]
    out = trader_score(_pnl(1000.0, stats), [])
    assert out["verdict"] == "TRUSTWORTHY"
    assert out["score"] >= 70
    assert out["win_rate"] == 100.0


def test_trader_score_one_lucky_trade_is_mixed():
    stats = [_token("LUCKY", 950.0)] + [_token(f"T{i}", 5.0) for i in range(9)]
    out = trader_score(_pnl(995.0, stats), [])
    assert out["score"] < 100
    assert any("95%" in r for r in out["reasons"])


def test_trader_score_loser_is_do_not_copy():
    stats = [_token(f"T{i}", -50.0) for i in range(6)]
    out = trader_score(_pnl(-300.0, stats), [])
    assert out["verdict"] == "DO NOT COPY"


def test_trader_score_no_history():
    out = trader_score(_pnl(0.0, []), [])
    assert out["closed_tokens"] == 0
    assert out["win_rate"] is None
    assert out["verdict"] in ("MIXED", "DO NOT COPY")


def test_wash_flags_counterparty_concentration():
    transfers = []
    for _ in range(12):
        transfers.append({"direction": "out", "to_address": "AAA", "token_address": "T1"})
    for _ in range(3):
        transfers.append({"direction": "in", "from_address": "BBB", "token_address": "T2"})
    flags = wash_trading_flags(transfers)
    assert any("concentration" in f["reason"] for f in flags)


def test_wash_flags_round_trip():
    transfers = [{"direction": "out", "to_address": "AAA", "token_address": "T1"}] * 6
    transfers += [{"direction": "in", "from_address": "AAA", "token_address": "T1"}] * 6
    flags = wash_trading_flags(transfers)
    assert any("Round-trip" in f["reason"] for f in flags)


def test_wash_flags_round_trip_newest_first():
    # Same round trips, but listed newest-first ("in" before "out").
    # Detection must not depend on transfer order.
    transfers = [{"direction": "in", "from_address": "AAA", "token_address": "T1"}] * 6
    transfers += [{"direction": "out", "to_address": "AAA", "token_address": "T1"}] * 6
    flags = wash_trading_flags(transfers)
    assert any("Round-trip" in f["reason"] for f in flags)


def test_trader_score_empty_pnl():
    # A new wallet with no PnL record: scores as "no track record", no crash.
    out = trader_score({}, [])
    assert out["closed_tokens"] == 0
    assert out["verdict"] in ("MIXED", "DO NOT COPY")


def test_wash_flags_clean_wallet():
    transfers = [
        {"direction": "out", "to_address": f"W{i}", "token_address": f"T{i}"}
        for i in range(12)
    ]
    assert wash_trading_flags(transfers) == []


def test_pair_hold_times_fifo():
    trades = [
        {"kind": "buy", "to_token_address": "T", "block_timestamp": "2026-12-08T10:00:00Z"},
        {"kind": "buy", "to_token_address": "T", "block_timestamp": "2026-12-08T10:10:00Z"},
        {"kind": "sell", "from_token_address": "T", "block_timestamp": "2026-12-08T11:00:00Z"},
        {"kind": "sell", "from_token_address": "T", "block_timestamp": "2026-12-08T12:10:00Z"},
    ]
    holds = pair_hold_times(trades)
    assert holds == [60.0, 120.0]
    assert median(holds) == 90.0


def test_drift_diff_authority_flip_is_critical():
    old = {"mint": "M", "mint_authority": "no", "freeze_authority": "no",
           "gt_score": 60.0, "top10_share": 30.0, "liquidity_usd": 100000.0, "volume_h24": 5000.0}
    new = dict(old, mint_authority="yes")
    alerts = drift_diff(old, new, {})
    assert len(alerts) == 1
    assert alerts[0]["severity"] == "CRITICAL"
    assert "mint authority" in alerts[0]["title"]


def test_drift_diff_liquidity_drain():
    old = {"mint": "M", "mint_authority": "no", "freeze_authority": "no",
           "gt_score": 60.0, "top10_share": 30.0, "liquidity_usd": 100000.0, "volume_h24": 5000.0}
    new = dict(old, liquidity_usd=50000.0)
    alerts = drift_diff(old, new, {"liquidity_drop_pct": 30.0})
    assert any(a["title"] == "Liquidity drained" for a in alerts)


def test_drift_diff_no_change_no_alerts():
    snap = {"mint": "M", "mint_authority": "no", "freeze_authority": "no",
            "gt_score": 60.0, "top10_share": 30.0, "liquidity_usd": 100000.0, "volume_h24": 5000.0}
    assert drift_diff(snap, dict(snap), {}) == []


def test_peg_deviation_and_status():
    assert abs(peg_deviation(352.70, 352.50) - 0.0567) < 0.001
    assert peg_status(0.05) == "PEG_OK"
    assert peg_status(0.7) == "WATCH"
    assert peg_status(1.5) == "DEPEG"
    assert peg_status(-2.0) == "DEPEG"


def test_pre_news_signal_flags_spike():
    # 30 hourly candles: 24h baseline at volume 100, then 6h pre-news at 400.
    candles = []
    base_ts = 1796700000
    for i in range(30):
        price = 1.0 + (0.01 if i >= 24 else 0.0)
        candles.append([base_ts + i * 3600, 1.0, price, 1.0, price, 400.0 if i >= 24 else 100.0])
    news_ts = base_ts + 30 * 3600
    out = pre_news_signal(candles, news_ts)
    assert out is not None
    assert out["volume_ratio"] == 4.0
    assert out["flagged"] is False  # price moved only 1%, below the 2% bar


def test_pre_news_signal_flags_spike_and_move():
    candles = []
    base_ts = 1796700000
    for i in range(30):
        if i < 24:
            candles.append([base_ts + i * 3600, 1.0, 1.0, 1.0, 1.0, 100.0])
        else:
            price = 1.0 + (i - 24) * 0.01
            candles.append([base_ts + i * 3600, 1.0, price, 1.0, price, 400.0])
    news_ts = base_ts + 30 * 3600
    out = pre_news_signal(candles, news_ts)
    assert out is not None
    assert out["flagged"] is True
    assert out["price_move_pct"] == pytest.approx(5.0)


def test_pre_news_signal_needs_coverage():
    assert pre_news_signal([[1796700000, 1, 1, 1, 1, 100.0]], 1796703600) is None


def test_stale_underlying_weekend_close():
    # A Friday-close price checked on Monday is stale; a fresh one is not.
    assert _is_stale("2026-12-04T21:00:00+00:00") is True
    from datetime import datetime, timezone

    fresh = datetime.now(timezone.utc).isoformat(timespec="seconds")
    assert _is_stale(fresh) is False
    assert _is_stale(None) is True


def test_trader_markdown_no_none_tokens():
    from tetrascope.trader_audit import to_markdown

    report = {
        "wallet": "ERo5RiMfU5GcuWwmikUr6ZpcCGy79nmMrpmTak6DmDQG",
        "verdict": "MIXED",
        "score": 55,
        "realized_pnl_usd": None,
        "unrealized_pnl_usd": None,
        "win_rate_pct": None,
        "closed_tokens": 0,
        "portfolio_value_usd": 0.0,
        "total_tokens_held": None,
        "median_hold_minutes": None,
        "paired_trades": 0,
        "reasons": ["No closed trades on record."],
        "sources": {"pnl": "https://example.invalid"},
    }
    assert "None" not in to_markdown(report)
