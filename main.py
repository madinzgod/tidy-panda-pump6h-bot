"""Selective momentum paper bot for the pump.fun 6H sprint.

Most fresh mints die instantly; buying every create (the baseline) bleeds
fees into dead curves. This bot waits for proof of life: a mint must show
real trading activity (several trades and meaningful real quote reserves)
while still young, then it takes one concentrated stake and holds. Curve
completion or the end-of-replay flatten closes the position.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL
STAKE = SOL // 10            # 0.1 SOL per position
MIN_TRADES = 12              # proof-of-life trade count
MIN_REAL_QUOTE = SOL * 3 // 4  # 0.75 SOL already in the curve
MAX_AGE_SLOTS = 900          # only young curves (~6 minutes)
MAX_SLIPPAGE_BPS = 3000

seen = set()
bought = set()


def on_batch(state, batch):
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    free = state.free_cash_lamports()
    slots = caps["max_open_positions"] - state.committed_position_count()
    orders = []
    for e in batch["events"]:
        mint = e["mint"]
        if e["event"] == "CreateEvent":
            seen.add(mint)
        if mint not in seen or mint in bought:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        slot = batch.get("slot", curve.reserves_slot)
        if curve.created_slot is not None and slot - curve.created_slot > MAX_AGE_SLOTS:
            seen.discard(mint)
            continue
        if curve.trades < MIN_TRADES or curve.real_quote_reserves < MIN_REAL_QUOTE:
            continue
        cap = state.max_buy_lamports(mint)
        amount = min(cap, STAKE)
        if amount < SOL // 100:
            continue
        if len(orders) >= caps["max_orders_per_batch"] or slots <= 0 or free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint,
                       "quote_lamports": amount,
                       "max_slippage_bps": MAX_SLIPPAGE_BPS})
        bought.add(mint)
        free -= amount + tx
        slots -= 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
