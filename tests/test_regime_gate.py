from datetime import datetime, timezone
from preflight.gates import evaluate_regime_gate

NOW = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)


def _make_bars(closes: list[float]) -> list[dict]:
    return [
        {"t": f"2026-01-{(i % 28) + 1:02d}T16:00:00Z", "c": c, "l": c - 1.0}
        for i, c in enumerate(closes)
    ]


def test_regime_pass():
    closes = [100.0 + i * 0.1 for i in range(210)]
    res = evaluate_regime_gate("SPY", _make_bars(closes), now_utc=NOW)
    assert res["pass"] is True
    assert res["above_sma"] is True
    assert res["reasons"] == []


def test_regime_fail_trend():
    closes = [200.0 - i * 0.2 for i in range(210)]
    res = evaluate_regime_gate("SPY", _make_bars(closes), now_utc=NOW)
    assert res["pass"] is False
    assert res["above_sma"] is False
    assert "close_below_sma_200" in res["reasons"]


def test_regime_fail_high_vol():
    closes = [100.0 + i * 0.1 for i in range(190)]
    for i in range(20):
        closes.append(closes[-1] * (1.06 if i % 2 == 0 else 0.95))
    res = evaluate_regime_gate("SPY", _make_bars(closes), max_vol=0.25, now_utc=NOW)
    assert res["pass"] is False
    assert any(r.startswith("vol_above_max_") for r in res["reasons"])


def test_regime_fail_insufficient_history():
    res = evaluate_regime_gate("NEW", _make_bars([10.0] * 50), now_utc=NOW)
    assert res["pass"] is False
    assert res["sma_200"] is None
    assert "insufficient_history" in res["reasons"]


def test_completed_bars_dst_transition_day():
    now_dst = datetime(2026, 3, 8, 22, 0, tzinfo=timezone.utc)
    bars = [
        {"t": f"2026-01-{(i % 28) + 1:02d}T20:00:00Z", "c": 100.0 + i * 0.1, "l": 99.0}
        for i in range(205)
    ]
    bars.append({"t": "2026-03-08T20:30:00Z", "c": 999.0, "l": 998.0})
    res = evaluate_regime_gate("SPY", bars, now_utc=now_dst)
    assert res["bars_used"] == 205
    assert res["bars_required"] == 200
    assert res["last_completed_close"] != 999.0
