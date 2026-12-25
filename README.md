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
