"""BTC race bot — patient core + compression probes.

Paper-trades CBBTC vs USDC on 1-minute bars (agent-fun/bars-replay/v1).

Strategy:
  * Build a patient $800 core early (n < 60), in $200 buys.
  * Fire $150 probes on a 15-bar compression breakout or, in a bull
    trend (EMA8 > EMA21), every 12th bar.
  * Probe exits: take profit +60 bps, stop loss -30 bps, trailing
    drawdown from peak -25 bps, or age >= 30 bars. A probe whose
    value has shrunk below $105 is folded into the core instead of
    sold (a sub-$100 sale would be rejected).
  * Risk brake: if equity falls to 80% of peak equity, sell
    everything and stop trading for good.

Standard library only. No network, no wall clock, no env reads, no
randomness. All state lives in closure variables, so the same bars
always produce the same orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
USD = 1_000_000  # quote units per USDC dollar
PRICE_QTY = 10 ** 7  # qty * price_int // 10**7 = quote units
MIN_BUY = 100 * USD
CORE_TARGET = 800 * USD
CORE_BUY = 200 * USD
PROBE_BUY = 150 * USD
FOLD_BELOW = 105 * USD
TP_BPS = 80
SL_BPS = -40
TRAIL_BPS = -30
MAX_PROBE_AGE = 30
CORE_WINDOW = 60
CLOCK_EVERY = 12
MIN_CLOSES = 22
COMPRESSION_BARS = 15
COMPRESSION_MAX_BPS = 20


def value_quote_units(qty, price_int):
    return qty * price_int // PRICE_QTY


def make_bot():
    history = []          # closes, ints (price USD x 100,000)
    ema8 = None           # float, seeded with first close seen
    ema21 = None          # float, seeded with first close seen
    n = 0                 # non-warm-up batches answered so far
    peak_equity = None
    stopped = False
    core_qty = 0
    probes = []           # dicts: qty, entry, peak, age
    pending_probe = None  # probe buy sent; qty filled in next batch
    prev_total_qty = 0
    prev_sent = None      # ("buy", "core") | ("buy", "probe") | ("sell", ...)

    def note_close(close):
        nonlocal ema8, ema21
        history.append(close)
        if ema8 is None:
            ema8 = float(close)
            ema21 = float(close)
        else:
            ema8 = close * (2.0 / 9.0) + ema8 * (7.0 / 9.0)
            ema21 = close * (2.0 / 22.0) + ema21 * (20.0 / 22.0)

    def on_batch(state, batch):
        nonlocal ema8, ema21, n, peak_equity, stopped, core_qty
        nonlocal pending_probe, prev_total_qty, prev_sent

        if state.warming_up:
            close = state.close(SYMBOL)
            if close is not None:
                note_close(close)
            return []

        close = state.close(SYMBOL)
        if close is None:
            return []

        note_close(close)

        # Accounting: fill deltas. A fill lands in the batch after the
        # order was sent, so the delta this batch belongs to the
        # previous batch's order. Never infer a fill qty from notional.
        held = state.positions.get(SYMBOL)
        total = held.qty if held is not None else 0
        delta = total - prev_total_qty
        prev_total_qty = total
        if prev_sent is not None and prev_sent[0] == "buy":
            if delta > 0:
                if prev_sent[1] == "core":
                    core_qty += delta
                elif prev_sent[1] == "probe" and pending_probe is not None:
                    pending_probe["qty"] = delta
                    probes.append(pending_probe)
                    pending_probe = None
            elif prev_sent[1] == "probe":
                pending_probe = None  # buy did not fill; drop it
        prev_sent = None

        cur_n = n
        n += 1

        # 1. Risk brake (checked first every batch).
        equity = state.equity
        if peak_equity is None or equity > peak_equity:
            peak_equity = equity
        if stopped:
            return []
        if equity * 100 <= peak_equity * 80:
            stopped = True
            core_qty = 0
            probes.clear()
            pending_probe = None
            if total > 0:
                prev_sent = ("sell", "brake")
                return [{"side": "sell", "symbol": SYMBOL, "qty": total,
                         "max_slippage_bps": 200}]
            return []

        if len(history) < MIN_CLOSES:
            return []

        # 3. Probe exits (checked before entries).
        if probes:
            exit_probe = None
            kept = []
            for probe in probes:
                probe["age"] += 1
                if close > probe["peak"]:
                    probe["peak"] = close
                if value_quote_units(probe["qty"], close) < FOLD_BELOW:
                    # Fold into the core; do not sell (sub-$100 sale
                    # would be rejected).
                    core_qty += probe["qty"]
                    continue
                gain_bps = (close - probe["entry"]) * 10000 // probe["entry"]
                trail_bps = (close - probe["peak"]) * 10000 // probe["peak"]
                if (exit_probe is None
                        and (gain_bps >= TP_BPS or gain_bps <= SL_BPS
                             or trail_bps <= TRAIL_BPS
                             or probe["age"] >= MAX_PROBE_AGE)):
                    exit_probe = probe
                else:
                    kept.append(probe)
            probes[:] = kept
            if exit_probe is not None:
                prev_sent = ("sell", "probe")
                return [{"side": "sell", "symbol": SYMBOL,
                         "qty": exit_probe["qty"],
                         "max_slippage_bps": 200}]

        # 2. Core build (while n < 60).
        if cur_n < CORE_WINDOW:
            core_notional = value_quote_units(core_qty, close)
            if core_notional < CORE_TARGET and state.cash >= MIN_BUY:
                amount = min(CORE_BUY, state.cash, CORE_TARGET - core_notional)
                if amount >= MIN_BUY:
                    prev_sent = ("buy", "core")
                    return [{"side": "buy", "symbol": SYMBOL,
                             "notional_quote_units": amount,
                             "max_slippage_bps": 200}]

        # 4. Probe entries (fewer than 2 probes active, cash >= $150).
        if len(probes) < 2 and state.cash >= PROBE_BUY:
            breakout = False
            if len(history) >= COMPRESSION_BARS + 1:
                prev15 = history[-COMPRESSION_BARS - 1:-1]
                highest = max(prev15)
                lowest = min(prev15)
                if ((highest - lowest) * 10000 <= COMPRESSION_MAX_BPS * close
                        and close > highest):
                    breakout = True
            clock = (ema8 is not None and ema8 > ema21
                     and cur_n % CLOCK_EVERY == 0)
            if breakout or clock:
                pending_probe = {"qty": None, "entry": close,
                                 "peak": close, "age": 0}
                prev_sent = ("buy", "probe")
                return [{"side": "buy", "symbol": SYMBOL,
                         "notional_quote_units": PROBE_BUY,
                         "max_slippage_bps": 200}]

        return []

    return on_batch


makefun_bars.run(make_bot())
