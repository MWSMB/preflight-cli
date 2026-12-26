"""Pure gate evaluation functions. Zero network or filesystem I/O."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Any

MAX_BAR_AGE_DAYS = 7  # longest normal market closure is well under this


def _nth_sunday(year: int, month: int, n: int) -> int:
    first = datetime(year, month, 1).weekday()  # Monday = 0
    return 1 + (6 - first) % 7 + 7 * (n - 1)


def _today_et(now_utc: datetime) -> str:
    """US/Eastern calendar date, DST-aware without a tzdata dependency."""
    y = now_utc.year
    dst_start = datetime(y, 3, _nth_sunday(y, 3, 2), 7, tzinfo=timezone.utc)
    dst_end = datetime(y, 11, _nth_sunday(y, 11, 1), 6, tzinfo=timezone.utc)
    offset = -4 if dst_start <= now_utc < dst_end else -5
    return (now_utc.astimezone(timezone.utc) + timedelta(hours=offset)).strftime("%Y-%m-%d")


def _completed_bars(bars: list[dict[str, Any]], now_utc: datetime) -> list[dict[str, Any]]:
    """Bars for sessions before today (US/Eastern), in the order given.

    Alpaca stamps daily bars at midnight Eastern (04:00Z or 05:00Z), so the
    session date is the date part of the timestamp. Never timezone-shift it.
    """
    today = _today_et(now_utc)
    done = [b for b in bars if str(b.get("t", ""))[:10] < today]
    return done


def bars_are_stale(bars: list[dict[str, Any]], now_utc: datetime) -> bool:
    """True if the newest completed bar is too old to describe the market."""
    done = _completed_bars(bars, now_utc)
    if not done:
        return False  # reported as insufficient_history
    last = datetime.fromisoformat(str(done[-1]["t"])[:10])
    today = datetime.fromisoformat(_today_et(now_utc))
    return (today - last).days > MAX_BAR_AGE_DAYS


def _finite(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def evaluate_regime_gate(
    symbol: str,
    bars: list[dict[str, Any]],
    sma_window: int = 200,
    vol_window: int = 20,
    max_vol: float = 0.25,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    now = now_utc or datetime.now(timezone.utc)
    completed = _completed_bars(bars, now)
    closes = [float(b["c"]) for b in completed if "c" in b and b["c"] is not None]
    min_required = max(sma_window, vol_window + 1)

    if len(closes) < min_required:
        return {
            "symbol": symbol,
            "last_completed_close": round(closes[-1], 2) if closes else None,
            "sma_200": None,
            "above_sma": None,
            "vol_annualized": None,
            "bars_used": len(closes),
            "bars_required": min_required,
            "pass": False,
            "reasons": ["insufficient_history"],
        }

    if any(c <= 0 for c in closes[-(vol_window + 1):]):
        return {
            "symbol": symbol,
            "last_completed_close": round(closes[-1], 2),
            "sma_200": round(sum(closes[-sma_window:]) / sma_window, 2),
            "above_sma": None,
            "vol_annualized": None,
            "bars_used": len(closes),
            "bars_required": min_required,
            "pass": False,
            "reasons": ["non_positive_close"],
        }

    sma_val = sum(closes[-sma_window:]) / sma_window
    last_close = closes[-1]
    rets = [
        math.log(closes[i] / closes[i - 1])
        for i in range(len(closes) - vol_window, len(closes))
    ]
    mean_r = sum(rets) / len(rets)
    var_r = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
    vol_ann = math.sqrt(var_r) * math.sqrt(252.0)

    above_sma = last_close > sma_val
    vol_ok = vol_ann <= max_vol
    reasons: list[str] = []
    if not above_sma:
        reasons.append(f"close_below_sma_{sma_window}")
    if not vol_ok:
        reasons.append(f"vol_above_max_{max_vol}")

    return {
        "symbol": symbol,
        "last_completed_close": round(last_close, 2),
        "sma_200": round(sma_val, 2),
        "above_sma": above_sma,
        "vol_annualized": round(vol_ann, 4),
        "bars_used": len(closes),
        "bars_required": min_required,
        "pass": above_sma and vol_ok,
        "reasons": reasons,
    }


def evaluate_quote_gate(
    symbol: str,
    quote: dict[str, Any],
    max_spread_bps: float = 25.0,
    max_quote_age_s: float = 120.0,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    now = now_utc or datetime.now(timezone.utc)
    bid_raw = quote.get("bp")
    ask_raw = quote.get("ap")
    ts_raw = quote.get("t")

    bid = _finite(bid_raw)
    ask = _finite(ask_raw)

    reasons: list[str] = []
    mid: float | None = None
    spread_bps: float | None = None
    quote_age_s: float | None = None

    if bid is None or ask is None or bid <= 0 or ask <= 0:
        reasons.append("invalid_or_one_sided_quote")
    elif bid > ask:
        reasons.append("crossed_quote")
    else:
        mid = (bid + ask) / 2.0
        spread_bps = (ask - bid) / mid * 10000.0
        if spread_bps > max_spread_bps:
            reasons.append("spread_above_max")

    if ts_raw:
        try:
            q_dt = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
            quote_age_s = round((now - q_dt).total_seconds(), 2)
            if quote_age_s > max_quote_age_s:
                reasons.append("stale_quote")
            elif quote_age_s < -5.0:
                reasons.append("future_quote_timestamp")
        except (ValueError, TypeError):  # TypeError: timestamp without offset
            reasons.append("invalid_quote_timestamp")
    else:
        reasons.append("missing_quote_timestamp")

    return {
        "symbol": symbol,
        "bid": round(bid, 4) if bid is not None else None,
        "ask": round(ask, 4) if ask is not None else None,
        "mid": round(mid, 4) if mid is not None else None,
        "spread_bps": round(spread_bps, 2) if spread_bps is not None else None,
        "quote_age_s": quote_age_s,
        "quote_ts": str(ts_raw) if ts_raw is not None else None,
        "pass": len(reasons) == 0,
        "reasons": reasons,
    }


def evaluate_sizing_gate(
    symbol: str,
    bars: list[dict[str, Any]],
    reference_mid: float | None,
    equity: float,
    max_loss_pct: float = 0.0075,
    max_ticker_pct: float = 0.10,
    reward_multiple: float = 1.5,
    stop_lookback: int = 10,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    now = now_utc or datetime.now(timezone.utc)
    completed = _completed_bars(bars, now)
    lows = [float(b["l"]) for b in completed if "l" in b and b["l"] is not None]

    if len(lows) < stop_lookback:
        return {
            "symbol": symbol,
            "reference_mid": round(reference_mid, 2) if reference_mid is not None else None,
            "reference_stop": None,
            "risk_per_share": None,
            "projected_target": None,
            "qty_by_risk": 0,
            "qty_by_cap": 0,
            "qty": 0,
            "binding_constraint": "none",
            "stop_lookback": stop_lookback,
            "pass": False,
            "reasons": ["insufficient_history"],
        }

    ref_stop = min(lows[-stop_lookback:])
    if reference_mid is None or reference_mid <= 0:
        return {
            "symbol": symbol,
            "reference_mid": None,
            "reference_stop": round(ref_stop, 2),
            "risk_per_share": None,
            "projected_target": None,
            "qty_by_risk": 0,
            "qty_by_cap": 0,
            "qty": 0,
            "binding_constraint": "none",
            "stop_lookback": stop_lookback,
            "pass": False,
            "reasons": ["missing_reference_mid"],
        }

    risk_per_share = reference_mid - ref_stop
    if risk_per_share <= 0:
        return {
            "symbol": symbol,
            "reference_mid": round(reference_mid, 2),
            "reference_stop": round(ref_stop, 2),
            "risk_per_share": round(risk_per_share, 4),
            "projected_target": None,
            "qty_by_risk": 0,
            "qty_by_cap": 0,
            "qty": 0,
            "binding_constraint": "none",
            "stop_lookback": stop_lookback,
            "pass": False,
            "reasons": ["invalid_risk_geometry"],
        }

    projected_target = reference_mid + (reward_multiple * risk_per_share)
    qty_by_risk = int((equity * max_loss_pct) // risk_per_share)
    qty_by_cap = int((equity * max_ticker_pct) // reference_mid)
    qty = max(min(qty_by_risk, qty_by_cap), 0)

    if qty == 0:
        return {
            "symbol": symbol,
            "reference_mid": round(reference_mid, 2),
            "reference_stop": round(ref_stop, 2),
            "risk_per_share": round(risk_per_share, 4),
            "projected_target": round(projected_target, 2),
            "qty_by_risk": qty_by_risk,
            "qty_by_cap": qty_by_cap,
            "qty": 0,
            "binding_constraint": "none",
            "stop_lookback": stop_lookback,
            "pass": False,
            "reasons": ["zero_share_size"],
        }

    binding = "risk" if qty_by_risk <= qty_by_cap else "cap"
    return {
        "symbol": symbol,
        "reference_mid": round(reference_mid, 2),
        "reference_stop": round(ref_stop, 2),
        "risk_per_share": round(risk_per_share, 4),
        "projected_target": round(projected_target, 2),
        "qty_by_risk": qty_by_risk,
        "qty_by_cap": qty_by_cap,
        "qty": qty,
        "binding_constraint": binding,
        "stop_lookback": stop_lookback,
        "pass": True,
        "reasons": [],
    }
