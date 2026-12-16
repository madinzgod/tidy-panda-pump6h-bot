"""Proven-curve momentum paper bot for the pump.fun 6H sprint.

Calibration replay with the harness's 2-slot latency showed fresh-mint and
fast-runner entries are negative expectancy: by the time a buy fills, the
move is over. What held up was slower, proven curves: at least 50 trades,
20-90 SOL of real quote reserves, and buyers providing at least 55% of the
quote volume so far. Those still drift upward often enough that a quick
+20% take-profit / -15% stop / 750-slot time exit, sized at the 1%-of-real
-reserves cap, beats holding cash while cycling the five position slots
through enough distinct mints for the guardrail.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL
MIN_TRADES = 50
MAX_AGE_SLOTS = 1200  # young proven curves only; older ones are exhausted
MIN_REAL = 20 * SOL
MAX_REAL = 90 * SOL
MIN_BUY_SHARE = 0.55
TAKE_PROFIT = 1.22
STOP_LOSS = 0.85
MAX_HOLD_SLOTS = 550
MAX_SLIPPAGE_BPS = 3000  # wide: a rejected exit is worse than a slipped one

bought = set()
entry_slot = {}
selling = set()
buy_sol = {}
sell_sol = {}


def curve_price(curve):
    if curve.virtual_token_reserves <= 0:
        return None
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def on_batch(state, batch):
    caps = state.hello["caps"]
    tx = state.tx_fee_lamports()
    slot = batch.get("slot", state.slot)
    orders = []

    for e in batch["events"]:
        if e["event"] == "TradeEvent":
            amount = int(e.get("sol_amount") or e.get("quote_amount") or 0)
            book = buy_sol if e.get("is_buy") else sell_sol
            book[e["mint"]] = book.get(e["mint"], 0) + amount

    # Exits first, so freed slots can be reused in the same batch.
    for mint in sorted(state.positions):
        if mint in selling:
            continue
        holding = state.positions[mint]
        curve = state.curves.get(mint)
        if curve is None or curve.complete or holding.token_amount <= 0:
            continue
        entry_slot.setdefault(mint, slot)
        price = curve_price(curve)
        if price is None or holding.cost_lamports <= 0:
            continue
        ratio = price / (holding.cost_lamports / holding.token_amount)
        if (ratio >= TAKE_PROFIT or ratio <= STOP_LOSS
                or slot - entry_slot[mint] >= MAX_HOLD_SLOTS):
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": holding.token_amount,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            selling.add(mint)
    selling.intersection_update(state.positions)

    free = state.free_cash_lamports()
    slots = caps["max_open_positions"] - state.committed_position_count()
    candidates = []
    queued = set()
    for e in batch["events"]:
        mint = e["mint"]
        if mint in queued or mint in bought or mint in state.positions:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete or curve.trades < MIN_TRADES:
            continue
        if curve.created_slot is None or slot - curve.created_slot > MAX_AGE_SLOTS:
            continue
        if not MIN_REAL <= curve.real_quote_reserves <= MAX_REAL:
            continue
        buys = buy_sol.get(mint, 0)
        total = buys + sell_sol.get(mint, 0)
        if total <= 0 or buys / total < MIN_BUY_SHARE:
            continue
        candidates.append((curve.real_quote_reserves, mint))
        queued.add(mint)
    for _, mint in sorted(candidates, reverse=True):
        if len(orders) >= caps["max_orders_per_batch"] or slots <= 0:
            break
        amount = state.max_buy_lamports(mint)
        if amount < SOL // 100 or free < amount + tx:
            continue
        orders.append({"side": "buy", "mint": mint,
                       "quote_lamports": amount,
                       "max_slippage_bps": MAX_SLIPPAGE_BPS})
        bought.add(mint)
        entry_slot[mint] = slot
        free -= amount + tx
        slots -= 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
