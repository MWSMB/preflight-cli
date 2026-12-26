"""CLI entrypoint for preflight.

Exit codes:
  0 = success (output JSON written to stdout; check go_no_go for gate verdict)
  2 = invalid CLI arguments / unsupported side
  3 = missing or rejected API credentials
  4 = Alpaca HTTP / network error
  5 = malformed API response or offline input file
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from preflight.client import (
    PreflightAPIError,
    fetch_clock,
    fetch_daily_bars,
    fetch_latest_quote,
    get_headers,
)
from preflight.gates import (
    bars_are_stale,
    evaluate_quote_gate,
    evaluate_regime_gate,
    evaluate_sizing_gate,
)

SCHEMA_VERSION = "1.0.0"
DISCLAIMER = "Mechanical preflight calculations only. Not investment advice."

DEFAULTS = {
    "regime_symbol": "SPY",
    "sma_window": 200,
    "vol_window": 20,
    "max_vol": 0.25,
    "max_spread_bps": 25.0,
    "max_quote_age_s": 120.0,
    "max_loss_pct": 0.0075,
    "max_ticker_pct": 0.10,
    "reward_multiple": 1.5,
}


def _emit_error(code: str, message: str, exit_code: int) -> int:
    print(json.dumps({"error": {"code": code, "message": message}}), file=sys.stderr)
    return exit_code


# name: (min, max, min_is_exclusive). Mirrors schema.json.
LIMITS = {
    "equity": (0, 1e12, True),
    "sma_window": (1, 10_000, False),
    "vol_window": (2, 10_000, False),
    "max_vol": (0, 100, True),
    "max_spread_bps": (0, 10_000, False),
    "max_quote_age_s": (0, 1e9, False),
    "max_loss_pct": (0, 1, True),
    "max_ticker_pct": (0, 1, True),
    "reward_multiple": (0, 1000, True),
}
TICKER_RE = re.compile(r"[A-Z][A-Z0-9.\-]{0,11}")


def _range_error(args: argparse.Namespace) -> str | None:
    for name, (low, high, exclusive) in LIMITS.items():
        val = getattr(args, name)
        if val is None:
            continue
        below = val <= low if exclusive else val < low
        if not math.isfinite(val) or below or val > high:
            bracket = "(" if exclusive else "["
            return f"--{name.replace('_', '-')} must be in {bracket}{low}, {high}], got {val}."
    return None


def _check_bars(bars: Any, label: str) -> list[dict[str, Any]]:
    try:
        if not isinstance(bars, list):
            raise ValueError("bars must be a list")
        for bar in bars:
            datetime.fromisoformat(str(bar["t"]).replace("Z", "+00:00"))
            if not (math.isfinite(float(bar["c"])) and math.isfinite(float(bar["l"]))):
                raise ValueError("non-finite price")
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise PreflightAPIError(
            code="malformed_bars",
            message=f"Every {label} bar needs an ISO 't' and finite numbers 'c' and 'l'.",
            exit_code=5,
        ) from exc
    return sorted(bars, key=lambda bar: str(bar["t"]))  # gates expect oldest first


def _load_json_file(path: str, label: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise PreflightAPIError(
            code=f"invalid_{label}_file",
            message=f"Failed to read {label} JSON file '{path}': {exc}",
            exit_code=5,
        ) from exc


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="preflight",
        description="Deterministic three-gate preflight check outputting JSON to stdout.",
    )
    p.add_argument("--ticker", required=True, help="Target ticker symbol (e.g., QQQ).")
    p.add_argument("--equity", required=True, type=float, help="Account equity (> 0).")
    p.add_argument("--side", default="long", help="Trade direction (only 'long' supported in v1).")
    p.add_argument("--regime-symbol", default=None, help="Symbol for regime gate (default: SPY, or ticker if SPY).")
    p.add_argument("--sma-window", type=int, default=None)
    p.add_argument("--vol-window", type=int, default=None)
    p.add_argument("--max-vol", type=float, default=None)
    p.add_argument("--max-spread-bps", type=float, default=None)
    p.add_argument("--max-quote-age-s", type=float, default=None)
    p.add_argument("--max-loss-pct", type=float, default=None)
    p.add_argument("--max-ticker-pct", type=float, default=None)
    p.add_argument("--reward-multiple", type=float, default=None)
    p.add_argument("--bars-file", default=None, help="Offline JSON file containing bar list (or {'bars': [...]}).")
    p.add_argument("--regime-bars-file", default=None, help="Offline bars for the regime symbol (required if it differs from --ticker).")
    p.add_argument("--quote-file", default=None, help="Offline JSON file containing quote dict (or {'quote': {...}}).")
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        return _run(argv)
    except Exception as exc:  # last resort: never print a traceback or raw values
        return _emit_error("internal_error", f"Unexpected {type(exc).__name__}.", 5)


def _run(argv: list[str] | None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    if str(args.side).lower() != "long":
        return _emit_error("unsupported_side", f"Side '{args.side}' is not supported; v1 is long-only.", 2)

    problem = _range_error(args)
    if problem:
        return _emit_error("invalid_argument", problem, 2)

    ticker = args.ticker.strip().upper()
    if not TICKER_RE.fullmatch(ticker):
        return _emit_error("invalid_ticker", "Ticker must look like SPY or BRK.B.", 2)

    def resolve(name: str, val: Any) -> tuple[Any, str]:
        if val is not None:
            return val, "cli"
        return DEFAULTS[name], "default"

    if args.regime_symbol is not None:
        regime_symbol = args.regime_symbol.strip().upper()
        regime_symbol_source = "cli"
    elif ticker == "SPY":
        regime_symbol = ticker
        regime_symbol_source = "derived"
    else:
        regime_symbol = DEFAULTS["regime_symbol"]
        regime_symbol_source = "default"

    if not TICKER_RE.fullmatch(regime_symbol):
        return _emit_error("invalid_ticker", "Regime symbol must look like SPY or BRK.B.", 2)

    sma_window, sma_window_source = resolve("sma_window", args.sma_window)
    vol_window, vol_window_source = resolve("vol_window", args.vol_window)
    max_vol, max_vol_source = resolve("max_vol", args.max_vol)
    max_spread_bps, max_spread_bps_source = resolve("max_spread_bps", args.max_spread_bps)
    max_quote_age_s, max_quote_age_s_source = resolve("max_quote_age_s", args.max_quote_age_s)
    max_loss_pct, max_loss_pct_source = resolve("max_loss_pct", args.max_loss_pct)
    max_ticker_pct, max_ticker_pct_source = resolve("max_ticker_pct", args.max_ticker_pct)
    reward_multiple, reward_multiple_source = resolve("reward_multiple", args.reward_multiple)

    now_utc = datetime.now(timezone.utc)
    warnings: list[str] = []

    try:
        offline = bool(args.bars_file or args.quote_file or args.regime_bars_file)
        if offline:
            if not (args.bars_file and args.quote_file):
                return _emit_error(
                    "incomplete_offline_inputs",
                    "Both --bars-file and --quote-file must be provided together.",
                    2,
                )
            if regime_symbol != ticker and not args.regime_bars_file:
                return _emit_error(
                    "incomplete_offline_inputs",
                    f"--regime-bars-file is required: regime symbol {regime_symbol} differs from {ticker}.",
                    2,
                )
            raw_bars = _load_json_file(args.bars_file, "bars")
            raw_quote = _load_json_file(args.quote_file, "quote")
            ticker_bars = raw_bars["bars"] if isinstance(raw_bars, dict) and "bars" in raw_bars else raw_bars
            quote = raw_quote["quote"] if isinstance(raw_quote, dict) and "quote" in raw_quote else raw_quote
            if not isinstance(ticker_bars, list) or not isinstance(quote, dict):
                return _emit_error("malformed_offline_file", "Offline bars must be a list and quote must be a dict.", 5)
            regime_bars = ticker_bars
            if regime_symbol != ticker:
                raw_regime = _load_json_file(args.regime_bars_file, "regime_bars")
                regime_bars = raw_regime["bars"] if isinstance(raw_regime, dict) and "bars" in raw_regime else raw_regime
            market_status = {"is_open": None, "session": "unknown"}
            data_feed = "offline"
        else:
            headers = get_headers()
            market_status = fetch_clock(headers)
            ticker_bars = fetch_daily_bars(ticker, headers)
            regime_bars = ticker_bars if regime_symbol == ticker else fetch_daily_bars(regime_symbol, headers)
            quote = fetch_latest_quote(ticker, headers)
            data_feed = "iex"
            warnings.append("iex_feed_is_partial_volume_not_nbbo")
        ticker_bars = _check_bars(ticker_bars, ticker)
        regime_bars = _check_bars(regime_bars, regime_symbol)
    except PreflightAPIError as exc:
        return _emit_error(exc.code, exc.message, exc.exit_code)

    if market_status["is_open"] is False:
        warnings.append("market_closed")

    regime_gate = evaluate_regime_gate(
        symbol=regime_symbol,
        bars=regime_bars,
        sma_window=sma_window,
        vol_window=vol_window,
        max_vol=max_vol,
        now_utc=now_utc,
    )
    quote_gate = evaluate_quote_gate(
        symbol=ticker,
        quote=quote,
        max_spread_bps=max_spread_bps,
        max_quote_age_s=max_quote_age_s,
        now_utc=now_utc,
    )
    if "stale_quote" in quote_gate["reasons"] and market_status["is_open"] is False:
        warnings.append("stale_quote_while_market_closed")

    sizing_gate = evaluate_sizing_gate(
        symbol=ticker,
        bars=ticker_bars,
        reference_mid=quote_gate["mid"],
        equity=args.equity,
        max_loss_pct=max_loss_pct,
        max_ticker_pct=max_ticker_pct,
        reward_multiple=reward_multiple,
        now_utc=now_utc,
    )

    for gate, gate_bars in ((regime_gate, regime_bars), (sizing_gate, ticker_bars)):
        if bars_are_stale(gate_bars, now_utc):
            gate["pass"] = False
            gate["reasons"] = gate["reasons"] + ["stale_bars"]
    if "stale_bars" in sizing_gate["reasons"]:
        sizing_gate["qty"] = 0
        sizing_gate["binding_constraint"] = "none"

    go_no_go = bool(regime_gate["pass"] and quote_gate["pass"] and sizing_gate["pass"])

    payload = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_feed": data_feed,
        "side": "long",
        "inputs": {
            "ticker": ticker,
            "ticker_source": "cli",
            "regime_symbol": regime_symbol,
            "regime_symbol_source": regime_symbol_source,
            "equity": args.equity,
            "equity_source": "cli",
            "sma_window": sma_window,
            "sma_window_source": sma_window_source,
            "vol_window": vol_window,
            "vol_window_source": vol_window_source,
            "max_vol": max_vol,
            "max_vol_source": max_vol_source,
            "max_spread_bps": max_spread_bps,
            "max_spread_bps_source": max_spread_bps_source,
            "max_quote_age_s": max_quote_age_s,
            "max_quote_age_s_source": max_quote_age_s_source,
            "max_loss_pct": max_loss_pct,
            "max_loss_pct_source": max_loss_pct_source,
            "max_ticker_pct": max_ticker_pct,
            "max_ticker_pct_source": max_ticker_pct_source,
            "reward_multiple": reward_multiple,
            "reward_multiple_source": reward_multiple_source,
        },
        "market_status": market_status,
        "gates": {
            "regime": regime_gate,
            "quote": quote_gate,
            "sizing": sizing_gate,
        },
        "go_no_go": go_no_go,
        "warnings": warnings,
        "disclaimer": DISCLAIMER,
    }
    print(json.dumps(payload, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
