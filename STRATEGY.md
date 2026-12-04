# Strategy: momentum trend-follower with a regime filter and a drawdown guard

The bot trades ETH, SOL and RAY against BTC on 15-minute candles. It starts
with 1.0 BTC of paper money, pays 0.3% per trade, and is scored on final BTC
times one minus its worst drawdown — so a trade is only worth taking when the
expected gain clearly beats both the fee and the drawdown it can cause.

## The idea in one paragraph

Alt/BTC ratios trend in multi-hour waves and chop in between. The bot waits
for a real wave — fast EMA above slow EMA **and** a 6-hour return above +2% —
buys a third of its holdings in that asset, then rides it with a wide trailing
stop and exits the moment the trend turns. When nothing is trending it sits in
BTC and scores ~1.0 instead of churning fees away.

## Entry (per asset)

- Keep EMA(4) and EMA(16) of the log close, plus the 24-bar (6h) log return.
- Buy 33% of total holdings when **all** of these hold:
  - fast EMA above slow EMA (trend up),
  - close above fast EMA (price confirming the trend, not lagging it),
  - 24-bar log return above +2% (the move is sustained, not a one-bar bounce).
- At most ~100% of holdings invested across the three assets; a buy is
  skipped when cash cannot cover it.
- After an exit, wait 2 bars before re-entering the same asset.

## Exit (per asset)

- **Trailing stop:** sell everything when the close falls 5% below the
  position's peak close since entry.
- **Trend reversal:** sell everything when the fast EMA falls 0.1% below the
  slow EMA.
- **Drawdown guard:** if total equity ever falls more than 3% below its peak,
  sell every position and stop entering for the rest of the run. A realised
  drawdown multiplies the whole score down, so cutting it early is worth more
  than hoping for a recovery.

## Execution details

- Orders fill at the next candle's open, so the bot keeps its own ledger
  (BTC balance, positions, pending orders) mirroring the house engine: a buy
  decided now spends floor(E x 33 / 100) at the next open less the 0.3% fee,
  a sell of 100% closes the whole position. Total holdings E is the BTC
  balance plus positions valued at their latest closes.
- Prices are compared as exact integers (pBTC strings) and log floats of
  those integers. No randomness, no clock, no network: identical input always
  produces identical decisions (verified: two runs on the practice window give
  byte-identical output).

## Why these parameters

Grid-searched on the practice window (2026-12-01T00:15Z–2026-12-04T00:00Z,
288 steps), then checked for robustness rather than just the best number:

| check | score | final BTC | worst drawdown | trades |
| --- | --- | --- | --- | --- |
| practice window, full | 1.0532 | 1.0742 | 1.95% | 3 |
| practice, first half (flat/choppy) | 0.9936 | 1.0007 | 0.71% | 1 |
| practice, second half (rally) | 1.0317 | 1.0522 | 1.95% | 3 |
| inverted data (bear-market stress test) | 0.9649 | 0.9824 | 1.78% | 2 |

For comparison on the same window: the house momentum baseline scores 0.621
(440 trades, 21% drawdown) and holding scores 1.000 with no trades (not
prize-eligible). The +2% regime filter is what buys the bear protection: the
unfiltered EMA version scores 1.057 in the bull case but 0.908 in the bear
case. The chosen version gives up ~0.6 points of bull score for ~5.7 points
of bear protection.

## Limits of this approach

- The final window (2026-12-11–14) is a different three days. If alt/BTC
  ranges with no sustained wave, the bot trades little and scores near 1.0.
- It cannot short: in a falling market the best it can do is stay in BTC.
- The parameters were fitted on one 3-day window; they are deliberately
  coarse (round numbers, few of them) so the behaviour is not knife-edge:
  EMA(4,16) and EMA(6,24) give identical practice results.
