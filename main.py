#!/usr/bin/env python3
"""
Pump.fun 6H Paper Sprint — Reserve Strength Breadth Strategy
Deterministic native-SOL strategy: small scout entries for breadth, larger core for strong reserves,
mechanical fee-aware exits, peak-equity drawdown brakes.
"""

import sys
import json
import math

SOL_MINT = "11111111111111111111111111111111"
LAMPORTS_PER_SOL = 1_000_000_000
MIN_QUALIFYING_GAIN_LAMPORTS = 10_000_000  # 0.01 SOL

# Self-imposed stricter caps
MAX_POSITIONS_DEFAULT = 5
MAX_ORDERS_PER_BATCH_DEFAULT = 16
MAX_ORDER_BPS_OF_RESERVE_DEFAULT = 50  # stricter than protocol 100

# Drawdown brakes (on peak equity)
SOFT_DRAWDOWN_BPS = 1000   # 10%
HARD_DRAWDOWN_BPS = 1800   # 18%

# Exit parameters
TAKE_PROFIT_BPS = 3000     # 30%
STOP_LOSS_BPS = 1500       # 15%
TRAILING_BPS = 1000        # 10%
MAX_HOLD_BATCHES = 120     # ~10 minutes at 5s/batch
STALE_BATCHES = 30         # no price improvement

# Fee sanity threshold
MAX_FEE_BPS = 500

# Scout vs core allocation
SCOUT_FRACTION = 0.3       # 30% of position budget for scout
CORE_FRACTION = 0.7        # 70% for core
MIN_RESERVE_SOL_FOR_CORE = 50 * LAMPORTS_PER_SOL  # 50 SOL quote reserve
MIN_RESERVE_SOL_FOR_SCOUT = 10 * LAMPORTS_PER_SOL  # 10 SOL quote reserve
MIN_BUYERS_FOR_ENTRY = 5
MAX_BUYER_CONCENTRATION_BPS = 3000  # top buyer <= 30%

# Target qualifying mints for buffer
TARGET_QUALIFYING_MINTS = 24


def clamp(val, lo, hi):
    return max(lo, min(hi, val))


def bps_to_mul(bps):
    return (10000 + bps) / 10000.0


def mul_to_bps(mul):
    return int(round((mul - 1.0) * 10000))


class Strategy:
    def __init__(self):
        # Capability caps from hello (overridden by protocol)
        self.max_positions = MAX_POSITIONS_DEFAULT
        self.max_orders_per_batch = MAX_ORDERS_PER_BATCH_DEFAULT
        self.max_order_bps_of_reserve = MAX_ORDER_BPS_OF_RESERVE_DEFAULT
        self.starting_lamports = 10 * LAMPORTS_PER_SOL

        # Runtime state
        self.client_id_counter = 1
        self.positions = {}  # mint -> position dict
        self.closed_mints = set()  # mints that completed a round trip
        self.qualifying_mints = set()  # mints with >=0.01 SOL net gain
        self.peak_equity_lamports = self.starting_lamports
        self.current_equity_lamports = self.starting_lamports
        self.batch_count = 0
        self.last_seq = None
        self.seen_seqs = set()
        self.force_last_seen = False

    def next_client_id(self):
        cid = self.client_id_counter
        self.client_id_counter += 1
        return cid

    def handle_hello(self, msg):
        caps = msg.get("capabilities", {})
        if "max_positions" in caps:
            self.max_positions = int(caps["max_positions"])
        if "max_orders_per_batch" in caps:
            self.max_orders_per_batch = int(caps["max_orders_per_batch"])
        if "max_order_bps_of_real_quote_reserve" in caps:
            # Respect protocol cap, but keep our stricter self-cap
            proto_cap = int(caps["max_order_bps_of_real_quote_reserve"])
            self.max_order_bps_of_reserve = min(proto_cap, MAX_ORDER_BPS_OF_RESERVE_DEFAULT)
        if "starting_lamports" in caps:
            self.starting_lamports = int(caps["starting_lamports"])
            self.current_equity_lamports = self.starting_lamports
            self.peak_equity_lamports = self.starting_lamports

    def check_fee_sanity(self, market):
        """Return True if fees are acceptable: 2*(protocol+creator)+20 <= 500"""
        try:
            protocol_bps = int(market.get("protocol_fee_bps", 0))
            creator_bps = int(market.get("creator_fee_bps", 0))
            total = 2 * (protocol_bps + creator_bps) + 20
            return total <= MAX_FEE_BPS
        except (TypeError, ValueError):
            return False

    def check_market_quality(self, market):
        """Filter: native SOL quote, sufficient reserve, buyer diversity, not stale/concentrated"""
        if market.get("quote_mint") != SOL_MINT:
            return False
        if not self.check_fee_sanity(market):
            return False

        try:
            real_quote_reserve = int(market.get("real_quote_reserve", 0))
            real_base_reserve = int(market.get("real_base_reserve", 0))
            num_buyers = int(market.get("num_buyers", 0))
            top_buyer_pct = int(market.get("top_buyer_concentration_bps", 10000))
        except (TypeError, ValueError):
            return False

        if real_quote_reserve <= 0 or real_base_reserve <= 0:
            return False
        if num_buyers < MIN_BUYERS_FOR_ENTRY:
            return False
        if top_buyer_pct > MAX_BUYER_CONCENTRATION_BPS:
            return False

        return True

    def calc_price(self, market):
        """Calculate current price (lamports per token) from reserves"""
        try:
            quote = int(market.get("real_quote_reserve", 0))
            base = int(market.get("real_base_reserve", 0))
            if quote <= 0 or base <= 0:
                return None
            return quote / base
        except (TypeError, ValueError, ZeroDivisionError):
            return None

    def reserve_strength_score(self, market):
        """Higher = better reserve depth relative to typical trade size"""
        try:
            quote_reserve = int(market.get("real_quote_reserve", 0))
            base_reserve = int(market.get("real_base_reserve", 0))
            if quote_reserve <= 0 or base_reserve <= 0:
                return 0.0
            # Score favors deeper quote reserves
            return math.log10(max(1, quote_reserve / LAMPORTS_PER_SOL))
        except (TypeError, ValueError):
            return 0.0

    def update_equity(self, fills, markets_by_mint):
        """Update current equity from mark-to-market (fills processed separately)"""
        # Mark-to-market open positions
        for mint, pos in self.positions.items():
            if pos.get("closed", False):
                continue
            market = markets_by_mint.get(mint)
            if market:
                price = self.calc_price(market)
                if price and pos.get("total_bought", 0) > pos.get("total_sold", 0):
                    remaining = pos["total_bought"] - pos["total_sold"]
                    pos["mark_price"] = price
                    pos["unrealized_pnl"] = remaining * price - (pos["avg_entry_price"] * remaining if pos.get("avg_entry_price") else 0)

        # Recompute equity: starting + sum realized + sum unrealized
        equity = self.starting_lamports
        for pos in self.positions.values():
            equity += pos.get("realized_pnl", 0)
            equity += pos.get("unrealized_pnl", 0)

        self.current_equity_lamports = equity
        if equity > self.peak_equity_lamports:
            self.peak_equity_lamports = equity

    def check_drawdown_brake(self):
        """Return 'soft', 'hard', or None"""
        if self.peak_equity_lamports <= 0:
            return None
        drawdown_bps = int((self.peak_equity_lamports - self.current_equity_lamports) * 10000 / self.peak_equity_lamports)
        if drawdown_bps >= HARD_DRAWDOWN_BPS:
            return "hard"
        if drawdown_bps >= SOFT_DRAWDOWN_BPS:
            return "soft"
        return None

    def should_exit_position(self, mint, pos, market, drawdown_state):
        """Determine if position should be exited, return (should_exit, side, reason)"""
        if pos.get("closed", False):
            return (False, None, None)

        price = self.calc_price(market)
        if not price:
            return (False, None, None)

        entry = pos.get("avg_entry_price", 0)
        if entry <= 0:
            return (False, None, None)

        pnl_bps = mul_to_bps(price / entry)
        pos["batches_held"] = pos.get("batches_held", 0) + 1
        pos["peak_pnl_bps"] = max(pos.get("peak_pnl_bps", 0), pnl_bps)

        # Max hold
        if pos["batches_held"] >= MAX_HOLD_BATCHES:
            return (True, "sell", "max_hold")

        # Stale (no price improvement)
        if pnl_bps <= pos.get("peak_pnl_bps", 0):
            pos["stale_count"] = pos.get("stale_count", 0) + 1
        else:
            pos["stale_count"] = 0
        if pos["stale_count"] >= STALE_BATCHES:
            return (True, "sell", "stale")

        # Hard drawdown brake: exit all
        if drawdown_state == "hard":
            return (True, "sell", "hard_brake")

        # Soft drawdown brake: tighten exits
        if drawdown_state == "soft":
            # Reduce take profit, tighten stop
            effective_tp = TAKE_PROFIT_BPS // 2
            effective_sl = STOP_LOSS_BPS // 2
        else:
            effective_tp = TAKE_PROFIT_BPS
            effective_sl = STOP_LOSS_BPS

        # Take profit
        if pnl_bps >= effective_tp:
            return (True, "sell", "take_profit")

        # Stop loss
        if pnl_bps <= -effective_sl:
            return (True, "sell", "stop_loss")

        # Trailing stop from peak
        trailing_trigger = pos["peak_pnl_bps"] - TRAILING_BPS
        if pos["peak_pnl_bps"] > effective_tp and pnl_bps <= trailing_trigger:
            return (True, "sell", "trailing")

        return (False, None, None)

    def calc_order_size(self, market, is_scout):
        """Calculate order size in lamports, respecting reserve caps"""
        try:
            quote_reserve = int(market.get("real_quote_reserve", 0))
            if quote_reserve <= 0:
                return 0
            max_lamports = (quote_reserve * self.max_order_bps_of_reserve) // 10000
            # Additional sizing: scout smaller, core larger
            if is_scout:
                target = min(max_lamports, (self.current_equity_lamports * SCOUT_FRACTION) // self.max_positions)
            else:
                target = min(max_lamports, (self.current_equity_lamports * CORE_FRACTION) // max(1, self.max_positions))
            # Ensure minimum viable size to clear fees + 0.01 SOL
            min_size = max(2 * MIN_QUALIFYING_GAIN_LAMPORTS, max_lamports // 10)
            return max(min_size, min(target, max_lamports))
        except (TypeError, ValueError, ZeroDivisionError):
            return 0

    def select_markets(self, markets):
        """Score and select markets for entry"""
        candidates = []
        for mint, market in markets.items():
            if mint in self.positions or mint in self.closed_mints:
                continue
            if not self.check_market_quality(market):
                continue
            score = self.reserve_strength_score(market)
            if score > 0:
                candidates.append((score, mint, market))

        # Sort by reserve strength descending
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates

    def build_orders(self, markets):
        """Build orders for this batch"""
        orders = []
        drawdown_state = self.check_drawdown_brake()

        # First: handle exits for existing positions
        for mint, pos in list(self.positions.items()):
            if len(orders) >= self.max_orders_per_batch:
                break
            market = markets.get(mint)
            if not market:
                continue
            should_exit, side, reason = self.should_exit_position(mint, pos, market, drawdown_state)
            if should_exit:
                remaining = pos.get("total_bought", 0) - pos.get("total_sold", 0)
                if remaining > 0:
                    price = self.calc_price(market)
                    if price:
                        # Market sell: use current price, slippage handled by protocol
                        orders.append({
                            "client_id": self.next_client_id(),
                            "mint": mint,
                            "side": "sell",
                            "qty": remaining,
                            "limit_price": max(1, int(price * 0.995))  # slight slippage buffer, min 1 lamport
                        })
                        pos["pending_exit"] = True

        # Hard brake: no new entries
        if drawdown_state == "hard":
            return orders

        # Soft brake: only allow core entries, no scout
        allow_scout = drawdown_state != "soft"

        # Select new entries
        candidates = self.select_markets(markets)
        open_positions = sum(1 for p in self.positions.values() if not p.get("closed", False))

        for score, mint, market in candidates:
            if len(orders) >= self.max_orders_per_batch:
                break
            if open_positions >= self.max_positions:
                break

            # Decide scout vs core
            quote_reserve = int(market.get("real_quote_reserve", 0))
            is_core = quote_reserve >= MIN_RESERVE_SOL_FOR_CORE
            is_scout = (not is_core) and quote_reserve >= MIN_RESERVE_SOL_FOR_SCOUT and allow_scout

            if not is_core and not is_scout:
                continue

            # Check if we have budget
            order_lamports = self.calc_order_size(market, is_scout)
            if order_lamports <= 0:
                continue

            price = self.calc_price(market)
            if not price:
                continue

            # qty = order_lamports / price = order_lamports * base / quote
            try:
                base_reserve = int(market.get("real_base_reserve", 0))
                quote_reserve = int(market.get("real_quote_reserve", 0))
                if base_reserve <= 0 or quote_reserve <= 0:
                    continue
                qty = (order_lamports * base_reserve) // quote_reserve
            except (TypeError, ValueError, ZeroDivisionError):
                continue
            if qty <= 0:
                continue

            orders.append({
                "client_id": self.next_client_id(),
                "mint": mint,
                "side": "buy",
                "qty": qty,
                "limit_price": max(1, int(price * 1.005))  # slight slippage buffer, min 1 lamport
            })

            # Track new position
            self.positions[mint] = {
                "mint": mint,
                "total_bought": 0,
                "total_sold": 0,
                "total_cost": 0,
                "total_proceeds": 0,
                "avg_entry_price": 0,
                "realized_pnl": 0,
                "unrealized_pnl": 0,
                "batches_held": 0,
                "peak_pnl_bps": 0,
                "stale_count": 0,
                "closed": False,
                "is_scout": is_scout,
            }
            open_positions += 1

        return orders

    def process_fills_and_update(self, fills, markets):
        """Process fills, update positions, track qualifying round trips"""
        # markets is already a dict keyed by mint
        markets_by_mint = markets

        # Update equity and marks
        self.update_equity(fills, markets_by_mint)

        # Process fills for position tracking
        for fill in fills:
            try:
                mint = fill.get("mint")
                side = fill.get("side")
                qty = int(fill.get("qty", 0))
                price = int(fill.get("price", 0))
                fee = int(fill.get("fee_lamports", 0))

                if mint not in self.positions:
                    continue
                pos = self.positions[mint]

                if side == "buy":
                    pos["total_bought"] += qty
                    pos["total_cost"] += qty * price + fee
                    if pos["total_bought"] > 0:
                        pos["avg_entry_price"] = pos["total_cost"] / pos["total_bought"]
                elif side == "sell":
                    pos["total_sold"] += qty
                    pos["total_proceeds"] += qty * price - fee

                # Check if round trip complete
                if pos["total_sold"] >= pos["total_bought"] and pos["total_bought"] > 0:
                    pos["closed"] = True
                    self.closed_mints.add(mint)
                    net_gain = pos["total_proceeds"] - pos["total_cost"]
                    if net_gain >= MIN_QUALIFYING_GAIN_LAMPORTS:
                        self.qualifying_mints.add(mint)
            except (TypeError, ValueError, KeyError):
                pass

    def handle_batch(self, msg):
        seq = msg.get("seq")
        if seq in self.seen_seqs:
            # Duplicate seq: still reply once with empty orders
            return {"type": "reply", "seq": seq, "orders": []}
        self.seen_seqs.add(seq)
        self.last_seq = seq
        self.batch_count += 1

        try:
            markets_list = msg.get("markets", [])
            fills = msg.get("fills", [])
            force_last = msg.get("force_last", False)

            # Build markets dict
            markets = {}
            for m in markets_list:
                mint = m.get("mint")
                if mint:
                    markets[mint] = m

            # Process fills first
            self.process_fills_and_update(fills, markets)

            # Force last: exit all positions
            if force_last:
                self.force_last_seen = True
                orders = []
                for mint, pos in self.positions.items():
                    if pos.get("closed", False) or pos.get("pending_exit", False):
                        continue
                    market = markets.get(mint)
                    if market:
                        price = self.calc_price(market)
                        if price:
                            remaining = pos.get("total_bought", 0) - pos.get("total_sold", 0)
                            if remaining > 0:
                                orders.append({
                                    "client_id": self.next_client_id(),
                                    "mint": mint,
                                    "side": "sell",
                                    "qty": remaining,
                                    "limit_price": max(1, int(price * 0.99))
                                })
                return {"type": "reply", "seq": seq, "orders": orders[:self.max_orders_per_batch]}

            # Normal order building
            orders = self.build_orders(markets)
            return {"type": "reply", "seq": seq, "orders": orders}

        except Exception:
            # On any exception, still reply with empty orders and original seq
            return {"type": "reply", "seq": seq, "orders": []}


def main():
    strategy = Strategy()
    order_count = 0
    batch_count = 0

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            # Non-JSON: no reply
            continue

        msg_type = msg.get("type")
        if msg_type == "hello":
            strategy.handle_hello(msg)
            # No reply to hello
            continue

        if msg_type == "batch":
            batch_count += 1
            reply = strategy.handle_batch(msg)
            order_count += len(reply.get("orders", []))
            # Flush immediately
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
            continue

        if msg_type == "done":
            break

        # Unknown type: no reply
        continue

    # Print summary to stderr for verification
    sys.stderr.write(f"Batches processed: {batch_count}\n")
    sys.stderr.write(f"Total orders sent: {order_count}\n")
    sys.stderr.write(f"Qualifying mints: {len(strategy.qualifying_mints)}\n")
    sys.stderr.write(f"Closed mints: {len(strategy.closed_mints)}\n")
    sys.exit(0)


if __name__ == "__main__":
    main()