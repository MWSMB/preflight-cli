from datetime import datetime, timezone
from preflight.gates import evaluate_sizing_gate

NOW = datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)


def _bars(low: float, n: int = 12) -> list[dict]:
    return [{"t": f"2026-11-{i + 1:02d}T16:00:00Z", "c": low + 2.0, "l": low} for i in range(n)]


def test_sizing_pass_risk_binding():
    res = evaluate_sizing_gate(
        "QQQ", _bars(90.0), reference_mid=100.0, equity=10000.0,
        max_loss_pct=0.0075, max_ticker_pct=0.20, now_utc=NOW,
    )
    assert res["pass"] is True
    assert res["qty_by_risk"] == 7
    assert res["qty_by_cap"] == 20
    assert res["qty"] == 7
    assert res["binding_constraint"] == "risk"


def test_sizing_pass_cap_binding():
    res = evaluate_sizing_gate(
        "QQQ", _bars(99.0), reference_mid=100.0, equity=10000.0,
        max_loss_pct=0.05, max_ticker_pct=0.10, now_utc=NOW,
    )
    assert res["pass"] is True
    assert res["qty_by_risk"] == 500
    assert res["qty_by_cap"] == 10
    assert res["qty"] == 10
    assert res["binding_constraint"] == "cap"


def test_sizing_fail_invalid_risk_geometry():
    res = evaluate_sizing_gate(
        "QQQ", _bars(105.0), reference_mid=100.0, equity=10000.0, now_utc=NOW
    )
    assert res["pass"] is False
    assert res["qty"] == 0
    assert res["binding_constraint"] == "none"
    assert "invalid_risk_geometry" in res["reasons"]


def test_sizing_fail_zero_shares():
    res = evaluate_sizing_gate(
        "QQQ", _bars(90.0), reference_mid=600.0, equity=1000.0, now_utc=NOW
    )
    assert res["pass"] is False
    assert res["qty"] == 0
    assert res["binding_constraint"] == "none"
    assert "zero_share_size" in res["reasons"]
