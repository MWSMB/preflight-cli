import json
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from preflight import cli, client
from preflight.gates import bars_are_stale, evaluate_quote_gate, evaluate_regime_gate


def _alpaca_bars(last: date, hour: str, n: int = 220) -> list[dict]:
    days, day = [], last
    while len(days) < n:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    return [{"t": f"{d}T{hour}:00:00Z", "c": 100 + i * 0.1, "l": 99 + i * 0.1} for i, d in enumerate(reversed(days))]


@pytest.mark.parametrize("today,hour", [(date(2027, 6, 15), "04"), (date(2027, 1, 12), "05")])
def test_partial_bar_dropped_in_summer_and_winter(today, hour):
    bars = _alpaca_bars(today, hour)
    bars[-1]["c"] = 1.0
    now = datetime(today.year, today.month, today.day, 15, tzinfo=timezone.utc)
    res = evaluate_regime_gate("SPY", bars, now_utc=now)
    assert res["bars_used"] == 219
    assert res["last_completed_close"] != 1.0


def test_stale_bars_detected():
    now = datetime(2027, 6, 15, 15, tzinfo=timezone.utc)
    assert bars_are_stale(_alpaca_bars(date(2027, 5, 1), "04"), now)
    assert not bars_are_stale(_alpaca_bars(date(2027, 6, 11), "04"), now)


def test_bad_quote_values_fail_closed():
    for quote in ({"bp": float("nan"), "ap": 1, "t": "2027-06-15T15:00:00Z"},
                  {"bp": 1, "ap": float("inf"), "t": "2027-06-15T15:00:00Z"},
                  {"bp": "abc", "ap": 1, "t": "2027-06-15T15:00:00"}):
        assert evaluate_quote_gate("X", quote)["pass"] is False


@pytest.mark.parametrize("flag,value", [
    ("--equity", "nan"), ("--equity", "inf"), ("--sma-window", "0"), ("--sma-window", "-5"),
    ("--vol-window", "1"), ("--max-loss-pct", "5"), ("--max-loss-pct", "-0.01"),
    ("--max-ticker-pct", "3"), ("--reward-multiple", "-3"), ("--max-spread-bps", "nan"),
])
def test_out_of_range_arguments_exit_2(flag, value, capsys):
    assert cli.main(["--ticker", "QQQ", "--equity", "1000", f"{flag}={value}"]) == 2
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "invalid_argument"


def test_offline_regime_symbol_needs_its_own_bars(tmp_path, capsys):
    f = tmp_path / "x.json"
    f.write_text("[]")
    assert cli.main(["--ticker", "QQQ", "--equity", "1", "--bars-file", str(f), "--quote-file", str(f)]) == 2


def test_secret_never_printed(monkeypatch, capsys):
    monkeypatch.setenv("APCA_API_KEY_ID", "FAKEKEY")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "FAKE SECRET\x01VALUE")
    assert cli.main(["--ticker", "SPY", "--equity", "1000"]) == 3
    out = capsys.readouterr()
    assert "FAKE" not in out.out + out.err


def test_pagination_followed():
    pages = [{"bars": [{"c": 1}], "next_page_token": "a"}, {"bars": [{"c": 2}], "next_page_token": None}]
    with patch("preflight.client._get_json", side_effect=pages):
        assert client.fetch_daily_bars("SPY", {}) == [{"c": 1}, {"c": 2}]


def test_read_timeout_is_exit_4():
    with patch("preflight.client.urlopen", side_effect=TimeoutError()):
        with pytest.raises(client.PreflightAPIError) as err:
            client.fetch_clock({})
    assert err.value.exit_code == 4
