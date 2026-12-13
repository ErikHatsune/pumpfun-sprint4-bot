# Strategy

Entry for make.fun bounty
`u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe`
("Pump.fun Paper Sprint: Sharpest 6h Trader Wins"): a paper
portfolio of 10 SOL, ranked by net PnL over the six hours of pump.fun
chain data that start when entries close, with a round trip of at
least 0.01 SOL on at least 20 coins and maximum drawdown of 50% as
the guardrail bar, and a paid place only above holding cash.

## Idea

On pump.fun a fresh bonding curve shows its hand almost immediately.
The opening tape — how many distinct buyers show up, how much SOL
actually flows in, whether the creator behaves, whether anyone has
already dumped, and how far the price has run from creation —
separates launches with a fat right tail from duds. This bot buys one
small ticket on launches whose opening tape is already strong, banks
a fast pop, and cuts everything else quickly. It never chases a move
that has already happened and never averages into a position.

## Rules

**Entry** (decided on a batch where the coin traded, age <= 6 slots
since its CreateEvent; strongest opening flow first when position
slots are scarce, mint name as the deterministic tie-break):

- real SOL reserves between 0.3 and 60
- creator has not sold; creator's create-slot buy <= 2.5 SOL
- 6–50 distinct non-creator buyers so far
- net SOL inflow over the last 10 slots >= 3.0
- no single recorded sell >= 2.5 SOL yet
- price <= 1.45x the create price
- one entry per coin, ever

**Size:** one buy of 0.06 SOL, capped at 97% of the harness's
1%-of-real-reserve per-order cap, skipped if that cap allows less
than 0.011 SOL. At most 5 open positions (the harness cap). Sells
decided in a batch do not free a slot for a buy in the same reply.

**Exits** (whole position, wide slippage tolerance), first trigger
wins:

- take profit at value >= 1.55x cost
- stop loss at value <= 0.80x cost
- trailing stop: once peak value >= 1.15x cost, exit below 0.75x peak
- creator sells while held
- net flow over the last 20 slots < -1.5 SOL
- no trade on the coin for 240 slots
- held > 300 slots while up < +30%

Position value is estimated from the latest curve reserves as sell
proceeds net of the 125 bps curve fees (95 protocol + 30 creator).

**Guardrail pacing:** after the first hour, if distinct filled coins
lag a pace toward 24 coins by hour five of a six-hour window, the bot
opens a 0.02 SOL probe on a liquid curve (real reserves 2.2–80 SOL,
traded within 30 slots, flow not collapsing) and sells it as soon as
the buy lands; at most one probe at a time. Main entries normally
cover the guardrail on their own — the probe is insurance for a
quiet window.

## Parameters

All values live in the `PARAMS` dict in `main.py`: entry age 6 slots,
buyers 6–50, flow 3.0 SOL/10 slots, single-sell cap 2.5 SOL, creator
buy cap 2.5 SOL, run-up cap 1.45x, stake 0.06 SOL, take profit 1.55x,
stop loss 0.80x, trail arm 1.15x / floor 0.75x peak, fade -1.5 SOL/20
slots, stale 240 slots, max hold 300 slots under +30%, probe 0.02 SOL
pacing to 24 coins by hour five.

## Offline dev replay

Tested with an independently written replay harness (kept outside
this repository) that ports the kit's market model — bonding-curve
math, 1% reserve buy cap, 2-slot latency, persistent self-impact,
95+30 bps curve fees, 105,000 lamports tx fee per order, seeded
200 bps failed-tx draws, complete/flatten force-closes — and drives
the bot through the SDK state machine on the kit's dev dataset
(128,058 events, 1,222 coins, 24h window, 63,369 batches). The same
result was reproduced driving `main.py` as a subprocess over the
wire protocol, twice, with byte-identical replies:

```
net +0.360884 SOL (360883734 lamports)  fills 144  coins 72  trips 72
round trips >= 0.01 SOL: 72  max drawdown 0.37%  rejected 0  failed 6
win rate 43.1%  net without top 3 coins: +0.170562 SOL
```

- Guardrails on dev: 72 distinct coins with round trips >= 0.01 SOL
  (minimum 20), max drawdown 0.37% (maximum 50%), 0 rejected orders.
- Six-hour slices of the dev day (the final's shape, each started
  fresh): +0.035, -0.027, +0.101, +0.211 SOL, with 27–30 guardrail
  coins each — three of four slices finish above holding cash, and
  the result is not carried by a single coin (net ex-top-3 is still
  +0.171 SOL on the full window), though a quiet six hours can still
  finish slightly negative while meeting the guardrails.
- At 2x fees the full window still nets +0.254 SOL.
- Tuning: parameters were swept one at a time against the full
  window plus the four slices. The shipped values sit on plateaus,
  not spikes; the one change from this strategy family's earlier
  sprint settings is the flow floor (2.0 -> 3.0 SOL), which improved
  the full window, the slice sum, and the worst slice at once while
  keeping 27+ guardrail coins per slice. Stake above 0.06 SOL changes
  nothing (the 1%-of-reserve cap binds first). Split (partial)
  take-profits, a breakeven floor, a minimum buy-share filter and
  flow-scaled sizing were each implemented and tested in earlier
  sprints of this family, and each scored worse than the shipped
  whole-position exits, so none of them shipped.
