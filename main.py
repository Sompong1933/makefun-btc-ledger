# BTC Ledger bot: momentum trend-follower with a regime filter and drawdown guard.
#
# Strategy (see STRATEGY.md for the full write-up):
#   - Per asset (ETH, SOL, RAY quoted in BTC) keep EMA(4) and EMA(16) of the log
#     close. Enter only when the fast EMA is above the slow EMA, the close is
#     above the fast EMA, AND the 24-bar (6h) log return exceeds +2%: the move
#     must be both trending and sustained, not a one-bar bounce.
#   - Buy 33% of total holdings per asset (max ~100% across the three).
#   - Exit on any of: a 5% trailing stop from the position's peak close, the
#     fast EMA crossing back below the slow EMA, or total equity drawing down
#     more than 3% from its peak (then flatten everything and stop entering).
#   - After an exit, wait 2 bars before re-entering the same asset.
#
# The protocol (agent-fun/btc-ledger/v1), one JSON object per line each way:
#   - In: {"asset":"ETH","t":<close ms>,"open":"...","high":"...","low":"...","close":"...","volume":"0"}
#     Prices are decimal integer strings in pBTC (10^-12 BTC) per whole unit.
#     Each 15-minute step sends one line per asset in the order ETH, SOL, RAY.
#   - Out: {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}
#     (N a whole number 20..100). Anything else counts as a hold.
#   - Read lines until end of input, then exit. Deterministic: no randomness,
#     no clock, no network; identical input always gives identical output.
#
# The bot mirrors the house engine in its own ledger so its decisions use the
# same numbers the replay does:
#   - An order decided on an asset's line fills at the open of that asset's
#     next candle (t + 15 min). A buy spends floor(E x pct / 100) with a 0.3%
#     fee; a sell of 100% closes the whole position.
#   - Total holdings E = BTC balance + positions valued at latest closes.
#   - Prices are compared as integers / log floats of integers; no float ever
#     touches a price string except through math.log of the exact integer.
#
# The grader runs `python3 -P -s /bot/main.py` with this directory mounted at
# /bot. Standard library only.

import json
import math
import sys

STEP_MS = 15 * 60_000
START_PBTC = 1_000_000_000_000  # 1 BTC in pBTC
FEE_NUM = 9970                  # 0.3% fee: keep 9970/10000
FEE_DEN = 10000

# Strategy parameters (chosen on the practice window 2026-12-01..04, checked on
# each half and on an inverted bear-market stress test; see STRATEGY.md).
FAST_SPAN = 4        # fast EMA span, in 15-minute bars
SLOW_SPAN = 16       # slow EMA span, in 15-minute bars
ENTRY_EDGE = 0.0     # fast EMA must exceed slow EMA by this fraction
EXIT_EDGE = 0.001    # exit when fast EMA falls this fraction below slow EMA
BUY_PCT = 33         # percent of total holdings per buy
TRAIL_STOP = 0.05    # trailing stop from the position's peak close
MOM_BARS = 24        # regime filter lookback (6 hours)
MOM_MIN = 0.02       # minimum 24-bar log return to enter
COOL_BARS = 2        # bars to wait after an exit before re-entering
MAX_DRAWDOWN = 0.03  # equity drawdown that flattens everything and halts
MAX_EXPOSURE = 1.0   # cap on total position value as a fraction of holdings

HOLD = {"action": "hold"}


def _ema_alpha(span):
    return 2.0 / (span + 1.0)


class AssetState:
    """Per-asset view: trend state, position state, pending order."""

    def __init__(self):
        self.ema_fast = None
        self.ema_slow = None
        self.held = False
        self.pending = None        # (side, decide_t) waiting to fill
        self.pending_spend = 0     # pBTC reserved for a pending buy
        self.pending_qty = 0       # units (1e-12) to sell on a pending sell
        self.trail_peak = None     # highest close since entry, in pBTC
        self.cool_until = -1       # step index before which no re-entry
        self.closes = []           # log closes, oldest first


# Module-level ledger (single run, one process).
_assets = {}
_cash = START_PBTC                 # BTC balance in pBTC, estimated
_positions = {}                    # asset -> quantity in 1e-12 units
_reserved_buys = 0                 # pBTC spent by buys waiting to fill
_latest_close = {}                 # asset -> latest close in pBTC
_equity_peak = START_PBTC
_halted = False


def _total_holdings():
    total = _cash
    for asset, qty in _positions.items():
        close = _latest_close.get(asset)
        if qty and close is not None:
            total += qty * close // 10**12
    return total


def _decide(line):
    """The decision for one candle line."""
    global _cash, _equity_peak, _halted, _reserved_buys
    try:
        candle = json.loads(line)
    except (ValueError, RecursionError):
        return HOLD
    if not isinstance(candle, dict):
        return HOLD
    asset = candle.get("asset")
    t = candle.get("t")
    open_s = candle.get("open")
    close_s = candle.get("close")
    if not isinstance(asset, str) or type(t) is not int:
        return HOLD
    if not (isinstance(open_s, str) and open_s.isascii() and open_s.isdigit()
            and isinstance(close_s, str) and close_s.isascii() and close_s.isdigit()):
        return HOLD
    if len(open_s) > 20 or len(close_s) > 20:
        return HOLD
    open_p = int(open_s)
    close_p = int(close_s)
    if open_p <= 0 or close_p <= 0:
        return HOLD

    view = _assets.setdefault(asset, AssetState())

    # Resolve a pending order: it filled at this candle's open, but only when
    # this is the very next step (t == decide_t + 15 min). A later line means
    # the asset had no candle at the next step and the order was rejected.
    if view.pending is not None:
        side, decide_t = view.pending
        if t == decide_t + STEP_MS:
            if side == "buy":
                spend = view.pending_spend
                qty = (spend * FEE_NUM // FEE_DEN) * 10**12 // open_p
                if qty > 0:
                    _cash -= spend
                    _positions[asset] = _positions.get(asset, 0) + qty
                    view.held = True
                    view.trail_peak = close_p
                _reserved_buys -= spend
            else:
                qty = view.pending_qty
                proceeds = (qty * open_p // 10**12) * FEE_NUM // FEE_DEN
                _cash += proceeds
                _positions[asset] = _positions.get(asset, 0) - qty
                if _positions.get(asset, 0) <= 0:
                    view.held = False
                    view.trail_peak = None
                    view.cool_until = t // STEP_MS + COOL_BARS
        view.pending = None

    _latest_close[asset] = close_p
    log_close = math.log(close_p)
    view.closes.append(log_close)
    # Only the last 25 closes feed the regime filter and the EMAs are running
    # values, so trim the history to bound memory on a long run.
    if len(view.closes) > 64:
        del view.closes[:-64]
    alpha_fast = _ema_alpha(FAST_SPAN)
    alpha_slow = _ema_alpha(SLOW_SPAN)
    if view.ema_fast is None:
        view.ema_fast = log_close
        view.ema_slow = log_close
    else:
        view.ema_fast = alpha_fast * log_close + (1.0 - alpha_fast) * view.ema_fast
        view.ema_slow = alpha_slow * log_close + (1.0 - alpha_slow) * view.ema_slow

    # Equity peak / drawdown guard.
    equity = _total_holdings()
    if equity > _equity_peak:
        _equity_peak = equity
    if _equity_peak > 0 and (_equity_peak - equity) / _equity_peak > MAX_DRAWDOWN:
        _halted = True

    if view.held and view.trail_peak is not None and close_p > view.trail_peak:
        view.trail_peak = close_p

    step_idx = t // STEP_MS
    n_closes = len(view.closes)
    ret_24 = (view.closes[-1] - view.closes[-1 - MOM_BARS]) if n_closes > MOM_BARS else 0.0

    # Exit: trailing stop, trend reversal, or the drawdown halt.
    if view.held and view.pending is None:
        stop_hit = (view.trail_peak is not None
                    and close_p < view.trail_peak * (1.0 - TRAIL_STOP))
        reversed_ = view.ema_fast < view.ema_slow * (1.0 - EXIT_EDGE)
        if stop_hit or reversed_ or _halted:
            qty = _positions.get(asset, 0)
            if qty > 0:
                view.pending = ("sell", t)
                view.pending_qty = qty
                return {"action": "sell", "pct": 100}
        return HOLD

    # Entry: trend + sustained momentum, with exposure and cash checks.
    if (not view.held and view.pending is None and not _halted
            and step_idx > view.cool_until
            and view.ema_fast > view.ema_slow * (1.0 + ENTRY_EDGE)
            and close_p > math.exp(view.ema_fast)
            and ret_24 > MOM_MIN):
        exposure = 0
        for other, qty in _positions.items():
            close = _latest_close.get(other)
            if qty and close is not None:
                exposure += qty * close // 10**12
        if exposure + equity * BUY_PCT // 100 <= int(equity * MAX_EXPOSURE):
            spend = equity * BUY_PCT // 100
            if 0 < spend <= _cash - _reserved_buys:
                view.pending = ("buy", t)
                view.pending_spend = spend
                _reserved_buys += spend
                return {"action": "buy", "pct": BUY_PCT}
    return HOLD


def main():
    """Answer every line on stdin with one decision line on stdout, flushed at
    once, until end of input. An empty or unreadable line is answered hold, so
    the bot stays in lockstep whatever comes."""
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(_decide(line), separators=(",", ":")) + "\n")
        out.flush()


main()
