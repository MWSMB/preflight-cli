# Disclaimer

`preflight` performs **mechanical calculations only**. It is not investment advice,
not a trade recommendation, and not a solicitation to buy or sell any security.

The tool evaluates three deterministic gates — regime, quote quality, and position
sizing — against user-supplied parameters and prints a JSON artifact. A
`go_no_go: true` value means the three gates passed under the parameters you
supplied; it does **not** mean the trade is advisable, profitable, or suitable for
your circumstances.

Data is sourced from Alpaca's IEX feed, which reflects a partial fraction of US
equity volume and is not NBBO. Quotes, spreads, and bar data may be stale, partial,
or unavailable. Do not rely on this tool for execution decisions without independent
verification.

You are solely responsible for any trading decisions you make. Past performance of
any strategy is not indicative of future results. Markets involve risk of loss,
including loss of principal.

Use at your own risk. No warranty of any kind, express or implied.
