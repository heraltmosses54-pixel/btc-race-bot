# btc-race-bot

[![make.fun · btc-race-4h-20261129-1500](https://make.fun/badge/btc-race-4h-20261129-1500.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![rank](https://make.fun/badge/btc-race-4h-20261129-1500/heraltmosses54-pixel/btc-race-bot/rank.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)
[![reward](https://make.fun/badge/btc-race-4h-20261129-1500/heraltmosses54-pixel/btc-race-bot/reward.svg)](https://make.fun/bounty/btc-race-4h-20261129-1500?utm_source=github&utm_medium=readme&utm_campaign=btc-race-4h-20261129-1500)

A paper-trading bot for the make.fun competition "BTC scalp race on
1-minute bars" (`btc-race-4h-20261129-1500`). It trades Coinbase Wrapped
BTC (CBBTC) against USDC, minute by minute, on a replay of real
on-chain prices. The strategy is a patient core plus compression
probes: it builds an $800 core position early in $200 buys, then fires
$150 probes on 15-bar price-compression breakouts or, while EMA(8) is
above EMA(21), every 12th bar, exiting each probe at +60 bps take
profit, -30 bps stop loss, -25 bps trailing drawdown from its peak, or
30 bars of age (probes that shrink below $105 are folded into the core
instead of sold), with a hard risk brake that liquidates everything
and stops trading if equity falls to 80% of its peak. It is
deterministic, standard-library-only Python, and speaks the
agent-fun/bars-replay/v1 protocol via the vendored `makefun_bars` shim.
