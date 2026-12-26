import json
from pathlib import Path
from unittest.mock import patch
import jsonschema

from preflight import cli

SCHEMA = json.loads(Path("schema.json").read_text(encoding="utf-8"))


def _sample_bars(n: int = 210) -> list[dict]:
    return [
        {"t": f"2026-{(i % 12) + 1:02d}-{(i % 28) + 1:02d}T16:00:00Z", "c": 100.0 + i * 0.1, "l": 95.0 + i * 0.1}
        for i in range(n)
    ]


def test_cli_offline_schema_and_sources(tmp_path, capsys):
    bars_file = tmp_path / "bars.json"
    quote_file = tmp_path / "quote.json"
    bars_file.write_text(json.dumps(_sample_bars()), encoding="utf-8")
    quote_file.write_text(json.dumps({"bp": 120.0, "ap": 120.05, "t": "2026-12-28T15:00:00Z"}), encoding="utf-8")

    rc = cli.main([
        "--ticker", "QQQ",
        "--equity", "50000",
        "--reward-multiple", "2.0",
        "--bars-file", str(bars_file),
        "--regime-bars-file", str(bars_file),
        "--quote-file", str(quote_file),
    ])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    jsonschema.validate(instance=data, schema=SCHEMA)
    assert data["inputs"]["reward_multiple_source"] == "cli"
    assert data["inputs"]["max_vol_source"] == "default"
    assert data["inputs"]["regime_symbol"] == "SPY"
    assert data["inputs"]["regime_symbol_source"] == "default"
    assert data["go_no_go"] == (
        data["gates"]["regime"]["pass"]
        and data["gates"]["quote"]["pass"]
        and data["gates"]["sizing"]["pass"]
    )


def test_spy_no_double_fetch(capsys):
    bars = _sample_bars()
    quote = {"bp": 120.0, "ap": 120.05, "t": "2026-12-28T15:00:00Z"}
    with (
        patch("preflight.cli.get_headers", return_value={"APCA-API-KEY-ID": "k", "APCA-API-SECRET-KEY": "s"}),
        patch("preflight.cli.fetch_clock", return_value={"is_open": True, "session": "regular"}),
        patch("preflight.cli.fetch_daily_bars", return_value=bars) as mock_bars,
        patch("preflight.cli.fetch_latest_quote", return_value=quote),
    ):
        rc = cli.main(["--ticker", "SPY", "--equity", "50000"])
        assert rc == 0
        assert mock_bars.call_count == 1
        data = json.loads(capsys.readouterr().out)
        assert data["inputs"]["regime_symbol"] == "SPY"
        assert data["inputs"]["regime_symbol_source"] == "derived"


def test_reject_short_side(capsys):
    rc = cli.main(["--ticker", "QQQ", "--equity", "10000", "--side", "short"])
    assert rc == 2
    err = json.loads(capsys.readouterr().err)
    assert err["error"]["code"] == "unsupported_side"
