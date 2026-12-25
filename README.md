# Hourly Compass — deep-washout rider

[![make.fun · u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/shincanx/hourly-compass-divaa-e2-w8k3n5/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/leaderboard)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc/shincanx/hourly-compass-divaa-e2-w8k3n5/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc)

A deterministic hourly paper-trading bot for the
[make.fun Hourly SOL/USDC Paper Trading Challenge](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-ec0ccdcc),
speaking the `agent-fun/bars-replay/v1` protocol through the vendored kit shim
(`vendor/makefun_bars.py`). Python standard library only; no network, no clock,
no randomness, so repeated executions agree byte for byte.

## Strategy

Strictly causal deep-washout (mean-reversion) rider, checked on every bar —
never on a fixed rebalance schedule, which the local sweep showed to be phase
luck on the dev tape:

- **Entry:** a symbol whose close is at least 3% below its close 6 bars ago is
  a washout candidate. Candidates are bought deepest-first into free slots, at
  most 5 positions of 19% of equity each (95% deployed when full, under the
  25% per-position cap), limited to cash actually on hand and skipped if pool
  impact would exceed 50 bps.
- **Exit:** sell the whole position at +3% over cost (fees included) or after
  holding 48 bars, whichever comes first. No stop-loss: in the sweep it
  realised the washout instead of riding the bounce.
- **Otherwise:** hold cash. Momentum, trend, breadth-gated and vol-scaled
  families all lost money on the falling dev tape at every round parameter
  tried; only deep washouts kept both halves of the dev window positive.

Local kit grade on the dev window: net **+$376.65** on $10,000, max drawdown
5.08%, 21 trades over 6 symbols, no rejected orders, guardrails met, and
+$325.93 at double fees. The final window is unseen forward data, so the
parameters are deliberately round (3% / 6h / 5×19% / +3% / 48h) and sit on a
plateau of neighbouring values rather than a fitted spike.

## Run

The grader runs `python3 main.py`; the bot reads protocol lines on stdin and
writes one reply per batch on stdout. To grade locally with the competition
kit:

```sh
node cli/makefun.mjs grade-local --kit <kit-dir> --bot <this-repo> --driver docker
```

## License

MIT — see [LICENSE](LICENSE).
