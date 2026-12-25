from datetime import datetime, timezone
from preflight.gates import evaluate_quote_gate

NOW = datetime(2026, 12, 28, 15, 0, 10, tzinfo=timezone.utc)


def test_quote_pass():
    q = {"bp": 100.00, "ap": 100.10, "t": "2026-12-28T15:00:05Z"}
    res = evaluate_quote_gate("QQQ", q, max_spread_bps=25.0, max_quote_age_s=120.0, now_utc=NOW)
    assert res["pass"] is True
    assert res["mid"] == 100.05
    assert res["quote_age_s"] == 5.0


def test_quote_fail_wide_spread():
    q = {"bp": 100.00, "ap": 101.00, "t": "2026-12-28T15:00:05Z"}
    res = evaluate_quote_gate("QQQ", q, max_spread_bps=25.0, now_utc=NOW)
    assert res["pass"] is False
    assert "spread_above_max" in res["reasons"]


def test_quote_fail_crossed_and_one_sided():
    crossed = {"bp": 101.0, "ap": 100.0, "t": "2026-12-28T15:00:05Z"}
    assert "crossed_quote" in evaluate_quote_gate("QQQ", crossed, now_utc=NOW)["reasons"]

    one_sided = {"bp": 0.0, "ap": 100.0, "t": "2026-12-28T15:00:05Z"}
    assert "invalid_or_one_sided_quote" in evaluate_quote_gate("QQQ", one_sided, now_utc=NOW)["reasons"]


def test_quote_fail_stale():
    q = {"bp": 100.00, "ap": 100.05, "t": "2026-12-28T14:50:00Z"}
    res = evaluate_quote_gate("QQQ", q, max_quote_age_s=120.0, now_utc=NOW)
    assert res["pass"] is False
    assert res["quote_age_s"] == 610.0
    assert "stale_quote" in res["reasons"]
