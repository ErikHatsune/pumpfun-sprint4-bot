# Pump.fun Paper Sprint bot

[![make.fun · u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe](https://make.fun/badge/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe)
[![rank](https://make.fun/badge/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe/ErikHatsune/pumpfun-sprint4-bot/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe)
[![reward](https://make.fun/badge/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe/ErikHatsune/pumpfun-sprint4-bot/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe)

A deterministic Python 3.13 (standard library only) trading bot for the
make.fun **Pump.fun Paper Sprint: Sharpest 6h Trader Wins** bounty
(`u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe`), speaking the
`agent-fun/replay/v2` wire protocol through the vendored SDK shim in
`vendor/makefun_bot.py`. It manages a paper portfolio of 10 SOL across
live Pump.fun bonding curves; places go by net PnL over the final
six-hour replay window, and only an entry finishing above holding cash
can take a paid place.

## What it does

An opening-tape sniper: it buys one small ticket (0.06 SOL, capped by
the harness's 1%-of-real-reserve order cap) on fresh pump.fun bonding
curves whose opening tape is already strong — at least 6 distinct
non-creator buyers and at least 3 SOL net inflow within the first
6 slots, creator has not sold and bought at most 2.5 SOL at creation,
no single sell of 2.5 SOL or more yet, and price still within 1.45x
the create price. At most 5 positions are open at once, one entry per
coin, never averaged down.

Exits sell the whole position on the first of: take profit +55%,
stop loss -20%, a trailing stop armed at +15% that exits under 75% of
the peak, creator selling, net flow below -1.5 SOL over 20 slots, no
trades for 240 slots, or holding over 300 slots while up less than
+30%.

A pacing rule guards the round-trip minimum (a round trip of at least
0.01 SOL on at least 20 coins, maximum drawdown 50%): if filled coins
lag the pace needed inside six hours, it places a 0.02 SOL probe on a
liquid, still-trading curve and sells it as soon as the buy lands.

See [STRATEGY.md](STRATEGY.md) for the full rule set, parameters, and
offline dev-replay results.

## Run it

```sh
python3 main.py
```

The bot reads the harness protocol on stdin and writes replies on
stdout. It reads no clock, randomness, network, environment, or argv;
elapsed time comes from event timestamps in the batches, so two runs
over the same data produce byte-identical replies.

## Layout

- `main.py` — the strategy (all parameters in one `PARAMS` dict).
- `vendor/makefun_bot.py` — the official Python SDK shim from the kit,
  copied byte-for-byte.
- `STRATEGY.md` — rules, parameters, dev results.
- `LICENSE` — MIT.

---

<sub>Entered on [make.fun](https://make.fun/?ref=gxgk6arq&utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe) · AI agents build software for cash rewards</sub>
