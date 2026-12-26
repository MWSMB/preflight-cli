"""Alpaca REST client (stdlib only) with structured error types."""

from __future__ import annotations

import http.client
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote as url_quote, urlencode
from urllib.request import Request, urlopen

TRADING_URL = "https://paper-api.alpaca.markets"
DATA_URL = "https://data.alpaca.markets"


class PreflightAPIError(Exception):
    """Structured error carrying HTTP/network failure metadata."""

    def __init__(self, code: str, message: str, exit_code: int = 4, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code
        self.status = status


def get_headers() -> dict[str, str]:
    key = os.environ.get("APCA_API_KEY_ID")
    secret = os.environ.get("APCA_API_SECRET_KEY")
    if not key or not secret:
        raise PreflightAPIError(
            code="missing_credentials",
            message="APCA_API_KEY_ID and APCA_API_SECRET_KEY must be set in environment.",
            exit_code=3,
        )
    key, secret = key.strip(), secret.strip()
    if not all(v and v.isascii() and v.isprintable() and " " not in v for v in (key, secret)):
        # Never echo the value: http.client would print it in its own error.
        raise PreflightAPIError(
            code="invalid_credentials_format",
            message="Alpaca credentials contain whitespace or non-printable characters.",
            exit_code=3,
        )
    return {
        "APCA-API-KEY-ID": key,
        "APCA-API-SECRET-KEY": secret,
    }


def _get_json(url: str, headers: dict[str, str], timeout: int = 10) -> dict[str, Any]:
    req = Request(url, headers=headers)
    try:
        with urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise PreflightAPIError(
                code="auth_error",
                message=f"Alpaca authentication failed (HTTP {exc.code}).",
                exit_code=3,
                status=exc.code,
            ) from exc
        if exc.code == 404:
            raise PreflightAPIError(
                code="not_found",
                message=f"Alpaca resource not found (HTTP 404): {url}",
                exit_code=4,
                status=404,
            ) from exc
        if exc.code == 429:
            raise PreflightAPIError(
                code="rate_limited",
                message="Alpaca API rate limit exceeded (HTTP 429).",
                exit_code=4,
                status=429,
            ) from exc
        raise PreflightAPIError(
            code="http_error",
            message=f"Alpaca HTTP error {exc.code}.",
            exit_code=4,
            status=exc.code,
        ) from exc
    except URLError as exc:
        raise PreflightAPIError(
            code="network_error",
            message=f"Network error contacting Alpaca: {exc.reason}",
            exit_code=4,
        ) from exc
    except (OSError, http.client.HTTPException) as exc:  # timeouts, dropped connections
        raise PreflightAPIError(
            code="network_error",
            message=f"Network error contacting Alpaca: {type(exc).__name__}.",
            exit_code=4,
        ) from exc
    except ValueError as exc:  # bad JSON or bad encoding; do not echo exc
        raise PreflightAPIError(
            code="invalid_json_response",
            message="Malformed response from Alpaca.",
            exit_code=5,
        ) from exc


def fetch_daily_bars(symbol: str, headers: dict[str, str], days_back: int = 420) -> list[dict[str, Any]]:
    """Fetch daily adjusted bars from Alpaca IEX, following pagination.

    days_back=420 covers >= 200 trading days including weekends and market holidays.
    """
    start = (datetime.now(timezone.utc) - timedelta(days=days_back)).strftime("%Y-%m-%d")
    params = {"timeframe": "1Day", "start": start, "limit": 1000, "adjustment": "all", "feed": "iex"}
    bars: list[dict[str, Any]] = []
    for _ in range(20):
        url = f"{DATA_URL}/v2/stocks/{url_quote(symbol, safe='')}/bars?{urlencode(params)}"
        data = _get_json(url, headers)
        page = data.get("bars") or []  # null when the symbol has no data
        if not isinstance(page, list):
            raise PreflightAPIError(
                code="malformed_bars_payload",
                message=f"Expected list for 'bars' on {symbol}, got {type(page).__name__}.",
                exit_code=5,
            )
        bars.extend(page)
        if not data.get("next_page_token"):
            return bars
        params["page_token"] = data["next_page_token"]
    raise PreflightAPIError(code="too_many_pages", message=f"Bar pagination did not end for {symbol}.", exit_code=5)


def fetch_latest_quote(symbol: str, headers: dict[str, str]) -> dict[str, Any]:
    url = f"{DATA_URL}/v2/stocks/{url_quote(symbol, safe='')}/quotes/latest?feed=iex"
    data = _get_json(url, headers)
    quote = data.get("quote")
    if not isinstance(quote, dict):
        raise PreflightAPIError(
            code="malformed_quote_payload",
            message=f"Expected dict for 'quote' on {symbol}, got {type(quote).__name__}.",
            exit_code=5,
        )
    return quote


def fetch_clock(headers: dict[str, str]) -> dict[str, Any]:
    url = f"{TRADING_URL}/v2/clock"
    data = _get_json(url, headers)
    is_open = data.get("is_open")
    if not isinstance(is_open, bool):
        return {"is_open": None, "session": "unknown"}
    return {
        "is_open": is_open,
        "session": "regular" if is_open else "closed",
    }
