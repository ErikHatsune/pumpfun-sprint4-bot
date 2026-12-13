"""Opening-tape sniper for the pump.fun paper replay (agent-fun/replay/v2).

Entry for make.fun bounty
u-hamsyh-pump-fun-paper-sprint-sharpest-6h-67e30dbe
("Pump.fun Paper Sprint: Sharpest 6h Trader Wins").

Thesis: a new bonding curve shows its hand almost immediately. If, inside
its first few slots, a crowd of distinct buyers is already pushing real
SOL in, the creator is behaving, nobody has dumped yet, and the price has
not already run away from the create price, the coin has the fat right
tail worth a small ticket. Everything else is noise we decline to pay
fees on.

Risk shape: one ticket per coin, never averaged, at most five open (the
harness cap). A position leaves whole on the first of: a strong pop
banked at the take-profit, a trailing stop under a runner's peak, a
fixed stop-loss, a creator dump, collapsing flow, staleness, or a hold
that goes nowhere. (Split exits, breakeven floors and flow-scaled
sizing were all tried on the dev replay in earlier sprints of this same
strategy family and all scored worse, so the shipped bot does none of
them; see STRATEGY.md.)

Guardrail pacing: the bounty only ranks entries that round-trip at
least 0.01 SOL on at least 20 coins (and keep drawdown under 50%).
Main entries normally cover that; if filled coins lag the pace a
six-hour window needs, a tiny probe on a liquid, still-trading curve is
bought and sold again as soon as it lands.

Deterministic by construction: no clock, no randomness, no network, no
environment or argv reads. Elapsed time comes from event timestamps in
the batches. Standard library only; the wire protocol and account state
live in vendor/makefun_bot.py (the kit's Python SDK shim).
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = 1_000_000_000

# Every knob in one place. Values were chosen from the middle of the
# neighbourhoods that stayed profitable on the kit's dev replay (full
# 24h window and its four 6-hour slices), not from a single peak: the
# final is six unseen hours, so a plateau beats a spike. See STRATEGY.md.
PARAMS = {
    # --- entry filter (judged on a batch where the coin traded) ---
    "max_age_slots": 6,             # snipe only the opening slots
    "min_reserve": 300_000_000,     # 0.3 SOL of real reserves
    "max_reserve": 60 * SOL,        # beyond this the launch already ran
    "min_buyers": 6,                # distinct non-creator buyers so far
    "max_buyers": 50,               # a stampede is already priced in
    "flow_window": 10,              # slots of tape the flow sums over
    "min_flow": 3 * SOL,            # net SOL in over that window
    "max_single_sell": 2_500_000_000,  # one recorded sell this big: pass
    "max_creator_buy": 2_500_000_000,  # creator's create-slot buy cap
    "max_runup": 1.45,               # price vs create price ceiling
    # --- sizing ---
    "stake": 60_000_000,            # 0.06 SOL ticket, one shot per coin
    "min_stake": 11_000_000,        # below this a round trip may not count
    "cap_fraction": 0.97,           # stay under the 1%-of-reserve cap
    # --- exits (ratios are estimated value / cost) ---
    "take_profit": 1.55,
    "stop_loss": 0.80,
    "trail_arm": 1.15,              # peak ratio that arms the trail
    "trail_floor": 0.75,            # exit under this fraction of peak
    "fade_window": 20,              # slots
    "fade_flow": -1_500_000_000,    # net flow under -1.5 SOL: leave
    "stale_slots": 240,             # no trades for this long: leave
    "max_hold_slots": 300,          # held longer than this ...
    "hold_progress": 1.30,          # ... while up less than +30%: leave
    # --- guardrail pacing probes ---
    "probe_stake": 20_000_000,      # 0.02 SOL
    "probe_min_reserve": 2_200_000_000,
    "probe_max_reserve": 80 * SOL,
    "probe_recent_slots": 30,
    "pace_target_coins": 24,        # aim a little past the 20-coin bar
    "pace_start_s": 3600,           # give the main strategy the first hour
    "pace_deadline_s": 5 * 3600,    # finish pacing well before a 6h close
}

CURVE_FEE_BPS = 125  # 95 protocol + 30 creator, for valuing a position
TAPE_KEEP_SLOTS = 40  # flow history retained per coin


class Coin:
    """Tape summary for one mint, built only from events we were sent."""

    __slots__ = (
        "created_slot", "creator", "create_vq", "create_vt", "buyers",
        "creator_create_buy", "creator_sold", "biggest_sell", "tape",
        "last_trade_slot", "entered", "probed",
    )

    def __init__(self, slot, creator, create_vq, create_vt):
        self.created_slot = slot
        self.creator = creator
        self.create_vq = create_vq
        self.create_vt = create_vt
        self.buyers = set()
        self.creator_create_buy = 0
        self.creator_sold = False
        self.biggest_sell = 0
        self.tape = deque()  # (slot, signed quote lamports), recent only
        self.last_trade_slot = slot
        self.entered = False
        self.probed = False


class Holding:
    """Exit bookkeeping for one position we hold (or just filled)."""

    __slots__ = ("since_slot", "peak_value", "probe", "creator_dumped")

    def __init__(self, slot, probe):
        self.since_slot = slot
        self.peak_value = 0
        self.probe = probe
        self.creator_dumped = False


class OpeningTapeSniper:
    def __init__(self, **overrides):
        self.p = dict(PARAMS)
        self.p.update(overrides)
        self.coins = {}
        self.holdings = {}        # mint -> Holding, for held mints
        self.probe_mints = set()  # bought as probes: sell on sight
        self.filled_buy_mints = set()
        self.first_time = None    # first event timestamp seen
        self.now_time = None      # latest event timestamp seen

    # -- tape ingestion --------------------------------------------------

    def _ingest(self, batch):
        slot = batch["slot"]
        traded = []
        for event in batch["events"]:
            stamp = event.get("block_time") or event.get("timestamp")
            if stamp is not None:
                stamp = int(stamp)
                if self.first_time is None:
                    self.first_time = stamp
                if self.now_time is None or stamp > self.now_time:
                    self.now_time = stamp
            mint = event["mint"]
            if event["event"] == "CreateEvent":
                self.coins[mint] = Coin(
                    event["slot"],
                    event.get("creator") or event.get("user"),
                    int(event["virtual_quote_reserves"]),
                    int(event["virtual_token_reserves"]),
                )
            elif event["event"] == "TradeEvent":
                coin = self.coins.get(mint)
                if coin is None:
                    # First seen mid-life: no create price or creator
                    # history, so it can never pass the entry filter.
                    # Still track its tape for exits and probes.
                    coin = Coin(event["slot"], event.get("creator"), 0, 0)
                    coin.entered = True
                    self.coins[mint] = coin
                quote = int(event.get("quote_amount") or event["sol_amount"])
                coin.tape.append(
                    (event["slot"], quote if event["is_buy"] else -quote))
                while coin.tape and coin.tape[0][0] <= slot - TAPE_KEEP_SLOTS:
                    coin.tape.popleft()
                coin.last_trade_slot = event["slot"]
                user = event.get("user")
                if event["is_buy"]:
                    if user == coin.creator:
                        if event["slot"] == coin.created_slot:
                            coin.creator_create_buy += quote
                    elif slot - coin.created_slot <= 20:
                        coin.buyers.add(user)
                else:
                    if quote > coin.biggest_sell:
                        coin.biggest_sell = quote
                    if user == coin.creator:
                        coin.creator_sold = True
                        held = self.holdings.get(mint)
                        if held is not None:
                            held.creator_dumped = True
                traded.append(mint)
        for fill in batch["fills"]:
            if fill["status"] == "filled" and fill["side"] == "buy":
                self.filled_buy_mints.add(fill["mint"])
        return traded

    @staticmethod
    def _net_flow(coin, slot, window):
        return sum(q for s, q in coin.tape if s > slot - window)

    # -- valuation --------------------------------------------------------

    @staticmethod
    def _sell_value(state, mint, tokens):
        """Estimated sell proceeds from the latest curve, fees included."""
        curve = state.curves.get(mint)
        if curve is None or tokens <= 0:
            return 0
        vt = curve.virtual_token_reserves
        vq = curve.virtual_quote_reserves
        if vt <= 0 or vq <= 0:
            return 0
        gross = tokens * vq // (vt + tokens)
        return gross * (10_000 - CURVE_FEE_BPS) // 10_000

    # -- exits --------------------------------------------------------------

    def _exit_decision(self, state, mint, holding, book, slot):
        """True when the whole position should be sold now."""
        p = self.p
        if book.probe or book.creator_dumped:
            return True
        cost = holding.cost_lamports
        value = self._sell_value(state, mint, holding.token_amount)
        if value > book.peak_value:
            book.peak_value = value
        coin = self.coins.get(mint)
        if coin is not None:
            if slot - coin.last_trade_slot >= p["stale_slots"]:
                return True
            if self._net_flow(coin, slot, p["fade_window"]) < p["fade_flow"]:
                return True
        if cost <= 0:
            return False
        ratio = value / cost
        if ratio <= p["stop_loss"] or ratio >= p["take_profit"]:
            return True
        if (book.peak_value >= cost * p["trail_arm"]
                and value < book.peak_value * p["trail_floor"]):
            return True
        if (slot - book.since_slot > p["max_hold_slots"]
                and ratio < p["hold_progress"]):
            return True
        return False

    def _exit_orders(self, state, slot, budget):
        orders = []
        pending_sell = {
            pending.order["mint"] for pending in state.pending.values()
            if pending.order["side"] == "sell"
        }
        for mint in sorted(state.positions):
            holding = state.positions[mint]
            book = self.holdings.get(mint)
            if book is None:
                book = Holding(slot, mint in self.probe_mints)
                self.holdings[mint] = book
            if mint in pending_sell or len(orders) >= budget:
                continue
            if not self._exit_decision(state, mint, holding, book, slot):
                continue
            orders.append({
                "side": "sell", "mint": mint,
                "token_amount": holding.token_amount,
                "max_slippage_bps": 10_000,
            })
        for mint in list(self.holdings):
            if mint not in state.positions:
                del self.holdings[mint]
        return orders

    # -- entries --------------------------------------------------------------

    def _qualifies(self, state, mint, slot):
        """(flow, stake) if this launch is worth a ticket, else None."""
        p = self.p
        coin = self.coins[mint]
        curve = state.curves.get(mint)
        if curve is None or curve.complete or coin.entered or coin.probed:
            return None
        if slot - coin.created_slot > p["max_age_slots"]:
            return None
        if not p["min_reserve"] <= curve.real_quote_reserves <= p["max_reserve"]:
            return None
        if coin.creator_sold or coin.creator_create_buy > p["max_creator_buy"]:
            return None
        if not p["min_buyers"] <= len(coin.buyers) <= p["max_buyers"]:
            return None
        if coin.biggest_sell >= p["max_single_sell"]:
            return None
        flow = self._net_flow(coin, slot, p["flow_window"])
        if flow < p["min_flow"]:
            return None
        if coin.create_vq <= 0 or coin.create_vt <= 0:
            return None
        # Price vs create price, cross-multiplied to stay in integers:
        # vq/vt <= max_runup * create_vq/create_vt
        lhs = curve.virtual_quote_reserves * coin.create_vt * 1000
        rhs = int(p["max_runup"] * 1000) * coin.create_vq \
            * curve.virtual_token_reserves
        if lhs > rhs:
            return None
        cap = state.max_buy_lamports(mint)
        stake = min(p["stake"], int(cap * p["cap_fraction"]))
        if stake < p["min_stake"]:
            return None
        return flow, stake

    def _entry_orders(self, state, traded, slot, budget, free_slots, free_cash):
        tx_fee = state.tx_fee_lamports()
        busy = set(state.positions) | {
            pending.order["mint"] for pending in state.pending.values()
        }
        candidates = []
        for mint in dict.fromkeys(traded):  # dedupe, keep tape order
            if mint in busy:
                continue
            got = self._qualifies(state, mint, slot)
            if got is not None:
                candidates.append((got[0], mint, got[1]))
        # Strongest opening flow first when position slots are scarce;
        # mint name breaks ties so the choice is deterministic.
        candidates.sort(key=lambda c: (-c[0], c[1]))
        orders = []
        for _flow, mint, stake in candidates:
            if len(orders) >= budget or free_slots <= 0:
                break
            if free_cash < stake + tx_fee:
                continue
            self.coins[mint].entered = True
            orders.append({
                "side": "buy", "mint": mint, "quote_lamports": stake,
                "max_slippage_bps": 10_000,
            })
            free_cash -= stake + tx_fee
            free_slots -= 1
        return orders, free_slots, free_cash

    # -- guardrail pacing ------------------------------------------------------

    def _probe_order(self, state, slot, free_slots, free_cash):
        p = self.p
        if free_slots <= 0 or self.first_time is None or self.now_time is None:
            return None
        elapsed = self.now_time - self.first_time
        if elapsed < p["pace_start_s"]:
            return None
        # One probe in flight (pending or held) at a time.
        if any(m in state.positions for m in self.probe_mints):
            return None
        if any(o.order["mint"] in self.probe_mints
               for o in state.pending.values()):
            return None
        committed = set(self.filled_buy_mints)
        committed |= set(state.positions)
        committed |= {
            o.order["mint"] for o in state.pending.values()
            if o.order["side"] == "buy"
        }
        horizon = min(elapsed, p["pace_deadline_s"])
        needed = -(-p["pace_target_coins"] * horizon // p["pace_deadline_s"])
        if len(committed) >= needed:
            return None
        # Deepest recent flow first: a curve people are still trading,
        # so the probe can actually be sold again right away.
        best = None
        for mint, curve in state.curves.items():
            coin = self.coins.get(mint)
            if coin is None or curve.complete or mint in committed:
                continue
            if coin.entered or coin.probed or coin.creator_sold:
                continue
            if not p["probe_min_reserve"] <= curve.real_quote_reserves \
                    <= p["probe_max_reserve"]:
                continue
            if slot - coin.last_trade_slot > p["probe_recent_slots"]:
                continue
            flow = self._net_flow(coin, slot, p["fade_window"])
            if flow < p["fade_flow"]:
                continue
            if best is None or (flow, mint) > (best[0], best[1]):
                best = (flow, mint)
        if best is None:
            return None
        mint = best[1]
        cap = state.max_buy_lamports(mint)
        stake = min(p["probe_stake"], int(cap * p["cap_fraction"]))
        if stake < p["min_stake"] or free_cash < stake + state.tx_fee_lamports():
            return None
        self.coins[mint].probed = True
        self.probe_mints.add(mint)
        return {
            "side": "buy", "mint": mint, "quote_lamports": stake,
            "max_slippage_bps": 10_000,
        }

    # -- one batch --------------------------------------------------------------

    def on_batch(self, state, batch):
        slot = batch["slot"]
        traded = self._ingest(batch)
        caps = state.hello["caps"]
        budget = caps["max_orders_per_batch"]
        orders = self._exit_orders(state, slot, budget)
        # Sells decided now do not free a slot for a buy decided in the
        # same reply (the buy may resolve first), so they are not
        # credited here.
        free_slots = caps["max_open_positions"] \
            - state.committed_position_count()
        free_cash = state.free_cash_lamports()
        entries, free_slots, free_cash = self._entry_orders(
            state, traded, slot, budget - len(orders), free_slots, free_cash)
        orders.extend(entries)
        if len(orders) < budget:
            probe = self._probe_order(state, slot, free_slots, free_cash)
            if probe is not None:
                orders.append(probe)
        return orders


BOT = OpeningTapeSniper()


def on_batch(state, batch):
    return BOT.on_batch(state, batch)


if __name__ == "__main__":
    makefun_bot.run(on_batch)
