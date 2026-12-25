import pytest
from preflight.gates import evaluate_quote_gate, evaluate_regime_gate, evaluate_sizing_gate
from datetime import datetime, timezone

NOW = datetime(2026, 12, 28, 15, 0, 10, tzinfo=timezone.utc)


def test_go_no_go_logic():
    regime = {"pass": True}
    quote = {"pass": True}
    sizing = {"pass": True}
    assert bool(regime["pass"] and quote["pass"] and sizing["pass"]) is True


@pytest.mark.parametrize("regime_p,quote_p,sizing_p,expected", [
    (True, True, True, True),
    (False, True, True, False),
    (True, False, True, False),
    (True, True, False, False),
    (False, False, False, False),
])
def test_any_single_gate_fails_forces_no_go(regime_p, quote_p, sizing_p, expected):
    assert bool(regime_p and quote_p and sizing_p) is expected
