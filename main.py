import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

CORE_TARGET = 700_000_000
CORE_BUY = 200_000_000
PROBE_BUY = 120_000_000
FOLD_BELOW = 105_000_000
TP_BPS = 80
SL_BPS = -40
TRAIL_BPS = -30
MAX_PROBE_AGE = 60
CORE_WINDOW = 60
CLOCK_EVERY = 8
MIN_CLOSES = 22
COMPRESSION_BARS = 15
COMPRESSION_MAX_BPS = 20
MIN_BUY = 100_000_000


def make_on_batch():
    closes = []
    ema8 = None
    ema21 = None
    n = 0
    peak_equity = 0
    stopped = False
    core_qty = 0
    probes = []
    prev_total_qty = 0
    prev_sent = None  # ("buy", "core", None) | ("buy", "probe", probe) | ("sell", None, None)

    def on_batch(state, batch):
        nonlocal ema8, ema21, n, peak_equity, stopped, core_qty, prev_total_qty, prev_sent

        if state.warming_up:
            return []

        # --- Accounting: fill delta from the previous batch's order ---
        holding = state.positions.get(SYMBOL)
        total = holding.qty if holding is not None else 0
        delta = total - prev_total_qty
        prev_total_qty = total
        if prev_sent is not None and prev_sent[0] == "buy" and delta != 0:
            if prev_sent[1] == "core":
                core_qty += delta
            elif prev_sent[1] == "probe":
                prev_sent[2]["qty"] = delta
        prev_sent = None

        close = state.close(SYMBOL)
        if close is None:
            return []

        # --- History / EMAs ---
        closes.append(close)
        if ema8 is None:
            ema8 = float(close)
            ema21 = float(close)
        else:
            ema8 = close * (2 / 9) + ema8 * (7 / 9)
            ema21 = close * (2 / 22) + ema21 * (20 / 22)

        cur_n = n
        n += 1

        if stopped:
            return []

        # --- 1. Risk brake ---
        if state.equity > peak_equity:
            peak_equity = state.equity
        if peak_equity > 0 and state.equity * 100 <= peak_equity * 80:
            stopped = True
            if total > 0:
                core_qty = 0
                probes.clear()
                prev_sent = ("sell", None, None)
                return [{"side": "sell", "symbol": SYMBOL, "qty": total,
                         "max_slippage_bps": 200}]
            return []

        if len(closes) < MIN_CLOSES:
            return []

        # --- 2. Core build (while n < 60) ---
        if cur_n < CORE_WINDOW:
            core_notional = core_qty * close // 10**7
            if core_notional < CORE_TARGET and state.cash >= MIN_BUY:
                amount = min(CORE_BUY, state.cash, CORE_TARGET - core_notional)
                if amount >= MIN_BUY:
                    prev_sent = ("buy", "core", None)
                    return [{"side": "buy", "symbol": SYMBOL,
                             "notional_quote_units": amount,
                             "max_slippage_bps": 200}]

        # --- 3. Probe exits ---
        for probe in list(probes):
            if probe["qty"] == 0:
                continue
            probe["age"] += 1
            if close > probe["peak"]:
                probe["peak"] = close
            value = probe["qty"] * close // 10**7
            if value < FOLD_BELOW:
                probes.remove(probe)
                core_qty += probe["qty"]
                continue
            gain_bps = (close - probe["entry"]) * 10000 // probe["entry"]
            trail_bps = (close - probe["peak"]) * 10000 // probe["peak"]
            if (gain_bps >= TP_BPS or gain_bps <= SL_BPS
                    or trail_bps <= TRAIL_BPS or probe["age"] >= MAX_PROBE_AGE):
                probes.remove(probe)
                prev_sent = ("sell", None, None)
                return [{"side": "sell", "symbol": SYMBOL, "qty": probe["qty"],
                         "max_slippage_bps": 200}]

        # --- 4. Probe entries ---
        if len(probes) < 2 and state.cash >= PROBE_BUY:
            signal = False
            if len(closes) >= COMPRESSION_BARS + 1:
                prev15 = closes[-(COMPRESSION_BARS + 1):-1]
                lo = min(prev15)
                hi = max(prev15)
                if (hi - lo) * 10000 // close <= COMPRESSION_MAX_BPS and close > hi:
                    signal = True
            if not signal and ema8 > ema21 and cur_n % CLOCK_EVERY == 0:
                signal = True
            if signal:
                probe = {"qty": 0, "entry": close, "peak": close, "age": 0}
                probes.append(probe)
                prev_sent = ("buy", "probe", probe)
                return [{"side": "buy", "symbol": SYMBOL,
                         "notional_quote_units": PROBE_BUY,
                         "max_slippage_bps": 200}]

        return []

    return on_batch


makefun_bars.run(make_on_batch())
