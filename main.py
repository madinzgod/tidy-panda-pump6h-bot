"""Late-curve momentum paper bot for the pump.fun 6H sprint.

Calibration replay showed the money is not in fresh mints: it is in young
curves that already pulled in serious quote reserves (15-80 SOL real) within
their first ~750 slots. Those are fast runners heading for completion, and
the curve price keeps climbing while real reserves grow. This bot buys the
maximum the size cap allows (1% of real reserves) on such runners, then
exits fast: take profit at +60%, stop at -20%, or after 750 slots, whichever
comes first, so the five position slots keep cycling into new runners and
the distinct-mint guardrail is met.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL
MIN_TRADES = 3
MIN_REAL = 15 * SOL
MAX_REAL = 80 * SOL
MAX_AGE_SLOTS = 750
TAKE_PROFIT = 1.60   # sell when curve price >= 1.60x entry price
STOP_LOSS = 0.80     # sell when curve price <= 0.80x entry price
MAX_HOLD_SLOTS = 750
MAX_SLIPPAGE_BPS = 3000

seen = set()
bought = set()
entry_slot = {}
selling = set()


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
        if e["event"] == "CreateEvent":
            seen.add(e["mint"])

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
        entry_price = holding.cost_lamports / holding.token_amount
        ratio = price / entry_price
        if (ratio >= TAKE_PROFIT or ratio <= STOP_LOSS
                or slot - entry_slot[mint] >= MAX_HOLD_SLOTS):
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": holding.token_amount,
                           "max_slippage_bps": MAX_SLIPPAGE_BPS})
            selling.add(mint)
    selling.intersection_update(state.positions)

    free = state.free_cash_lamports()
    slots = caps["max_open_positions"] - state.committed_position_count()
    # Runners first: the fattest real reserves are closest to completion.
    candidates = []
    queued = set()
    for e in batch["events"]:
        mint = e["mint"]
        if mint in queued or mint not in seen or mint in bought or mint in state.positions:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        if curve.created_slot is None or slot - curve.created_slot > MAX_AGE_SLOTS:
            continue
        if curve.trades < MIN_TRADES:
            continue
        if not MIN_REAL <= curve.real_quote_reserves <= MAX_REAL:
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
