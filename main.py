"""Hourly Compass e2 -- a deep-washout rider for the bars-replay/v1 harness.

hello batch orders bar: this bot speaks agent-fun/bars-replay/v1 through the
vendored sdk shim (vendor/makefun_bars.py, copied from the competition kit).
Each batch it records every symbol's latest close, then decides orders that
fill at the next bar's open (the harness's one-bar latency). It is strictly
causal: a decision on bar t uses closes up to and including bar t only, no
clock, no environment, no randomness, so two executions agree byte for byte.

Why a washout rider, and why these round numbers
-------------------------------------------------
The dev window (136 hourly bars) is a falling tape: every symbol ends down
between 3% and 14%, buy-and-hold equal weight loses about $790 on $10,000.
Our first entry held the four strongest symbols at 14% each and made $31
with only ~56% of capital deployed. For this second entry I swept causal
families in a local simulator that mirrors the harness (fill at next open,
10bps fee + 5bps slippage per side, constant-product impact amount/depth,
a sell's proceeds never funding a same-reply buy, flatten at the end):

  family (round parameters)            net $    DD%  trades  half1/half2 $   2x fees $
  momentum top4x24% lb12 reb6           -497    8.4      83    -250 / -247      -655
  momentum top4x24% lb24 reb12           +16    4.6      48    +206 / -190       -84
  equal-weight 7x13% reb24 (=B&H)       -790    9.9      14    -591 / -199      -815
  EMA24 trend + momentum12 top4         -356    3.6      30    -223 / -133      -459
  vol-scaled momentum12 top4            -329    6.5      91    -74  / -255      -495
  breadth-gated momentum12 top4         -251    2.5      33    -165 / -86        -351
  daily strongest top3x24% reb24        -199    4.6      23    +46  / -245       -261
  dip grid lb6 -2% reb6 top4x24%        +472    0.8      28    +520 / -49        +367
  THIS: washout -3%/6h, 5x19%, TP+3%    +536    3.6      30    +512 / +24        +300

Two traps showed up in the sweep and shaped the final design. First, the
fixed 6-hour rebalance grid is phase luck: shifting its offset by 1-5 bars
turns +$472 into -$132..+$274, i.e. a schedule fitted to the dev tape, which
is exactly what dies on the unseen 72-hour final window. So this bot checks
every bar instead of on a grid. Second, shallow dips (-1%/-1.5%) and
trend-fill sleeves (buying momentum whenever no dip exists) both bleed in
the slow second-half decline; only deep washouts keep both halves positive.

The chosen rule, deliberately round rather than grid-tuned:
  * Entry: a symbol whose close is at least 3% below its close 6 bars ago
    is a washout candidate. Candidates are ranked deepest-first and bought
    into free slots, at most 5 positions of 19% of equity each (95% of
    capital when full, under the 25% per-position cap). Buys are limited
    to cash actually on hand, because sell proceeds land a bar later.
  * Exit: sell the whole position when its value is at least 3% above its
    cost (fees included), or after holding 48 bars, whichever comes first.
    A stop-loss and a trailing stop both hurt in the sweep (they realise
    the washout instead of riding the bounce), so there is neither.
  * Otherwise hold cash. In a calm rising final window this bot may trade
    little; that is the honest price of not chasing momentum that lost
    money at every lookback tried. Neighbouring round parameters form a
    plateau, not a spike: threshold -2.5%/-3.5% gives +$488/+$471, take-
    profit +2% gives +$426, 4 slots x24% gives +$436, 6 slots x16% +$472,
    and standalone windows stay positive (first 68 bars +$498, second 68
    bars +$116, last 72 bars +$116 with 10 trades, above the 8-trade
    guardrail). Drawdown stays near 3.6%, far under the 25% guardrail,
    and doubling all fees still leaves about +$300 on the dev tape.

Position age is tracked from the first batch a position appears in the
account (its fill bar). Warm-up batches, if the harness sends any, only
build close history; no orders are decided on them.

Local grade check: the kit's grade-local (process driver; docker was not
available on the build machine) scored this bot on the dev tape at net
+$376.65, max drawdown 5.08%, 21 trades over 6 symbols, no rejected
orders, guardrails met, and +$325.93 at double fees -- below the
simulator's +$536 (exact fee/impact accounting and cost-based take-profit
bite harder than the approximation), but still about twelve times the
first entry's +$31.12 and far from the overfitted dev paid zone near
+$3,138, which no causal rule in the sweep came close to.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

LOOKBACK_BARS = 6          # washout measured over the last 6 hourly closes
WASHOUT = -0.03            # enter at -3% or deeper over the lookback
MAX_SLOTS = 5              # at most five concurrent washout positions
SLOT_WEIGHT_BPS = 1900     # 19% of equity per slot, 95% deployed when full
TAKE_PROFIT = 0.03         # exit at +3% over cost, fees included
MAX_HOLD_BARS = 48         # or after two days, whichever comes first
MAX_SLIPPAGE_BPS = 10000   # fills are priced at next open; never refuse one
MAX_IMPACT_BPS = 50        # skip a washout whose pool is too thin to enter:
                           # dev depths make a 19% slot cost only a few bps
                           # of impact, so this binds only if final-window
                           # liquidity collapses, where the bounce would be
                           # paid away to the pool instead of earned

# Latest close of every symbol as of each batch so far, indexed by seq.
_history = {}
# Seq of the batch in which each held position first appeared (its fill bar).
_first_seen = {}


def _washout_return(symbol, seq):
    """Close-to-close return over the lookback ending at seq, or None."""
    closes = _history.get(symbol, [])
    if seq - LOOKBACK_BARS < 0 or seq >= len(closes):
        return None
    now, then = closes[seq], closes[seq - LOOKBACK_BARS]
    if now is None or then is None or then == 0:
        return None
    return now / then - 1.0


def on_batch(state, batch):
    seq = batch["seq"]
    for entry in state.hello["symbols"]:
        symbol = entry["symbol"]
        closes = _history.setdefault(symbol, [])
        while len(closes) < seq:
            closes.append(None)
        closes.append(state.close(symbol))
    for symbol in list(_first_seen):
        if symbol not in state.positions:
            del _first_seen[symbol]
    for symbol in state.positions:
        _first_seen.setdefault(symbol, seq)
    if state.warming_up:
        return []

    orders = []
    selling = set()
    for symbol in sorted(state.positions):
        holding = state.positions[symbol]
        value = state.value(symbol, holding.qty)
        age = seq - _first_seen.get(symbol, seq)
        if (holding.cost > 0 and value >= holding.cost * (1.0 + TAKE_PROFIT)) \
                or age >= MAX_HOLD_BARS:
            orders.append({"side": "sell", "symbol": symbol,
                           "qty": holding.qty,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            selling.add(symbol)

    slots = MAX_SLOTS - (len(state.positions) - len(selling))
    if slots > 0 and state.cash > 0:
        candidates = []
        for entry in state.hello["symbols"]:
            symbol = entry["symbol"]
            if symbol in state.positions:
                continue
            ret = _washout_return(symbol, seq)
            if ret is not None and ret < WASHOUT:
                candidates.append((ret, symbol))
        # Deepest washout first; symbol name breaks ties deterministically.
        candidates.sort()
        budget = state.cash
        min_notional = int(state.hello["fees"]["min_notional_quote_units"])
        for _ret, symbol in candidates[:slots]:
            spend = min(SLOT_WEIGHT_BPS * state.equity // 10000,
                        state.weight_room(symbol), budget)
            if spend < min_notional:
                continue
            impact = state.impact_bps(symbol, spend)
            if impact is not None and impact > MAX_IMPACT_BPS:
                continue
            orders.append({"side": "buy", "symbol": symbol,
                           "notional_quote_units": spend,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            budget -= spend
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)
