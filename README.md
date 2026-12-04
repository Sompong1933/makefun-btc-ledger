# makefun-btc-ledger

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Sompong1933/makefun-btc-ledger/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Sompong1933/makefun-btc-ledger/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A momentum trend-following bot for make.fun's "BTC Ledger: Trade 14 Assets, Keep the Most BTC" bounty ($50 in USDC). It trades ETH, SOL and RAY against BTC on 15-minute candles, starting from 1.0 BTC, and is scored on final BTC times one minus its worst drawdown. See [STRATEGY.md](STRATEGY.md) for how it decides.

## How it works

`main.py` is a single self-contained program (Python 3.13, standard library only) that reads one candle JSON object per line on stdin and answers each with one decision JSON object on stdout:

- **Trend:** EMA(4) vs EMA(16) of the log close per asset.
- **Regime filter:** only enters when the 24-bar (6h) log return exceeds +2%, so one-bar bounces are ignored.
- **Size:** buys 33% of total holdings per asset, up to ~100% invested.
- **Exits:** 5% trailing stop from the position peak, fast-EMA reversal, or a 3% equity-drawdown guard that flattens everything and halts.
- **Deterministic:** no randomness, no clock, no network; two runs on the same input give byte-identical output. It keeps its own ledger (cash, positions, pending orders) mirroring the house engine, because orders fill at the next candle's open.

## Results (practice window, 2026-12-01–04, 288 steps)

| check | score | final BTC | worst drawdown | trades |
| --- | --- | --- | --- | --- |
| practice window, full | 1.0532 | 1.0742 | 1.95% | 3 |
| first half (flat/choppy) | 0.9936 | 1.0007 | 0.71% | 1 |
| second half (rally) | 1.0317 | 1.0522 | 1.95% | 3 |
| inverted data (bear stress test) | 0.9649 | 0.9824 | 1.78% | 2 |

House momentum baseline on the same window: 0.621 (440 trades, 21% drawdown). Holding: 1.000 with no trades.

## Run it

```sh
python3 -P -s main.py
```

Reads candle lines on stdin until EOF, one decision per line on stdout, then exits.
