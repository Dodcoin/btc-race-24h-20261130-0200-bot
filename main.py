"""BTC momentum bot for make.fun btc-race-24h-20261130-0200.

Long-only 1-minute bot on CBBTC/USDC. Reads agent-fun/bars-replay/v1
newline JSON on stdin, answers one reply per batch on stdout.

Strategy (own design, fitted only in the loose sense that its horizons
were picked by replaying the published dev window): multi-horizon
momentum. Enter long when the market is moving up on either a short
horizon (30-minute return above +0.4%) or a longer one (120-minute
return above +0.5%). One-minute noise is ignored; only sustained
moves qualify, so the bot sits in cash through chop. Exit on the first
of: a 1.5% stop-loss below average cost, a trailing stop 1% below the
peak once the trade is +0.5% in profit, or the 120-minute return
turning below -0.2% (the move is over). A short cooldown after each
sell stops immediate re-entry churn. Fully offline, deterministic,
standard library only.
"""
import sys
import json

SYMBOL = "CBBTC"
RET_SHORT_BARS = 30
RET_SHORT_MIN = 0.004
RET_LONG_BARS = 120
RET_LONG_MIN = 0.005
RET_LONG_EXIT = -0.002
STOP_LOSS = 0.985
TRAIL_ARM = 1.005
TRAIL_GIVEBACK = 0.99
COOLDOWN = 5
SLIP_BPS = 150
BUY_FRACTION = 0.98
KEEP_BARS = 300


def main():
    closes = []
    peak_price = None
    cooldown_until = -1
    n = 0
    in_stream = sys.stdin
    out_stream = sys.stdout
    for line in in_stream:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        mtype = msg.get("type")
        if mtype == "done":
            break
        if mtype == "hello":
            continue
        if mtype != "batch":
            continue
        seq = msg["seq"]
        bars = msg.get("bars") or []
        if not bars:
            out_stream.write(json.dumps({"type": "reply", "seq": seq, "orders": []}) + "\n")
            out_stream.flush()
            continue
        bar = bars[0]
        close = int(bar["c"]) / 100000.0
        closes.append(close)
        if len(closes) > KEEP_BARS:
            closes.pop(0)
        n += 1
        account = msg.get("account") or {}
        cash = int(account.get("cash_quote_units", "0"))
        positions = account.get("positions") or []
        qty = 0
        cost = 0
        for pos in positions:
            if pos.get("symbol") == SYMBOL:
                qty = int(pos.get("qty", "0"))
                cost = int(pos.get("cost_quote_units", "0"))
        orders = []
        have_position = qty > 0
        avg_cost = 0.0
        if have_position:
            avg_cost = (cost / 1000000.0) / (qty / 100000000.0)
        ret_short = None
        ret_long = None
        if len(closes) > RET_SHORT_BARS:
            ret_short = closes[-1] / closes[-1 - RET_SHORT_BARS] - 1.0
        if len(closes) > RET_LONG_BARS:
            ret_long = closes[-1] / closes[-1 - RET_LONG_BARS] - 1.0
        warm = len(closes) > RET_LONG_BARS
        if have_position:
            if peak_price is None:
                peak_price = close
            if close > peak_price:
                peak_price = close
            stop_hit = close < avg_cost * STOP_LOSS
            trail_hit = peak_price > avg_cost * TRAIL_ARM and close < peak_price * TRAIL_GIVEBACK
            momentum_dead = ret_long is not None and ret_long < RET_LONG_EXIT
            if stop_hit or trail_hit or momentum_dead:
                orders.append({
                    "side": "sell",
                    "client_id": "sell-%d" % seq,
                    "symbol": SYMBOL,
                    "qty": str(qty),
                    "max_slippage_bps": SLIP_BPS,
                })
                peak_price = None
                cooldown_until = n + COOLDOWN
        elif warm and n > cooldown_until:
            short_momentum = ret_short is not None and ret_short > RET_SHORT_MIN
            long_momentum = ret_long is not None and ret_long > RET_LONG_MIN
            if short_momentum or long_momentum:
                notional = int(cash * BUY_FRACTION)
                if notional >= 1000000:
                    orders.append({
                        "side": "buy",
                        "client_id": "buy-%d" % seq,
                        "symbol": SYMBOL,
                        "notional_quote_units": str(notional),
                        "max_slippage_bps": SLIP_BPS,
                    })
                    peak_price = close
        out_stream.write(json.dumps({"type": "reply", "seq": seq, "orders": orders}) + "\n")
        out_stream.flush()


if __name__ == "__main__":
    main()
