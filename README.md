# preflight-cli

**Mechanical preflight gates for a long-side trade setup. Not investment advice.**

`preflight` is a single-command CLI that runs three deterministic checks on a
candidate trade and prints one JSON artifact:

- **Regime gate** — price vs. 200-day SMA, 20-day realized volatility
- **Quote gate** — bid/ask spread and quote freshness
- **Sizing gate** — stop from 10-day low, quantity capped by max-loss % and max-ticker %

If any gate fails, `go_no_go` is `false` and the `reasons` array tells you why.
The output is deterministic, auditable, and never gives a buy/sell recommendation.

See [DISCLAIMER.md](DISCLAIMER.md).

## Install

```bash
pip install -e ".[dev]"
```

Requires Python 3.11+. No third-party runtime dependencies.

## Usage

Live (Alpaca IEX data; keys are read from the environment):

```bash
export APCA_API_KEY_ID=...      # set in your shell, never commit
export APCA_API_SECRET_KEY=...
preflight --ticker QQQ --equity 10000
```

Offline (`--regime-bars-file` is required when the regime symbol differs from the ticker):

```bash
preflight --ticker QQQ --equity 10000 \
  --bars-file qqq_bars.json --regime-bars-file spy_bars.json --quote-file qqq_quote.json
```

Exit codes: `0` ran (check `go_no_go`), `2` bad arguments, `3` credentials,
`4` network or HTTP, `5` malformed data.

## What it is not

Not investment advice, not a signal service and not a backtester. Today's daily
bar is excluded, even after the close. Lows come from the IEX feed only, so they
can differ from consolidated lows and change the computed size.
