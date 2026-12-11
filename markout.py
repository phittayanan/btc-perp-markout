"""Is a passive resting quote on BTC perpetuals worth its adverse selection?

Measured on Binance BTCUSDT perpetual's public `bookTicker` (best bid/ask at every BBO change)
and `aggTrades` (the trade tape), on twelve days drawn by
`random.Random(20260916).sample(days, 12)` over 2023-05-16 -> 2024-03-30, the whole span for
which Binance publishes `bookTicker` for this contract.

What is simulated (fixed before the data was read):

  * A quote on **each side at the best bid/offer**, replaced every **5 seconds** (the order-rate
    limit of the trading competition this was built for).
  * Queue position is not in public data, so fills are bracketed by two rules:
    `through` fills only where a trade prints strictly past the quote (pessimistic bound);
    `touch` fills wherever a trade reaches the quote (perfect queue position, optimistic bound).
  * `net markout = (mid[t+60s] - fill) * side`, in bps of the fill, `+ 0.2 bps` maker rebate
    (the competition account's measured rate).
  * **Control A, taker twin:** the same fill events entered aggressively at the same instant,
    crossing the spread and paying 1.75 bps. If passive minus taker is just the fee gap,
    resting bought a fee, not a better price.
  * **Control B, drift check:** bid-only and ask-only reported separately; they must agree.

Usage:
  ./download.sh data            # 24 zip files from data.binance.vision
  python3 markout.py --data data --out results/markout-measured.json
"""
import argparse
import json
import zipfile

import numpy as np
import pandas as pd

DAYS = ["2023-06-06", "2023-07-10", "2023-08-05", "2023-09-16", "2023-11-21", "2023-11-27",
        "2023-12-26", "2024-01-27", "2024-01-29", "2024-03-04", "2024-03-13", "2024-03-19"]

CADENCE_MS = 5_000       # the arena's 1 req / 5 s
MARKOUT_MS = 60_000      # +60 s
REBATE_BPS = 0.2         # maker, measured -0.2 bps => received
TAKER_BPS = 1.75         # measured
TICK = 0.1               # BTCUSDT perp tick size
BEHIND_TICKS = [0, 1, 5, 10]   # 0 = the declared test (join the BBO); the rest are secondary
FILL_RULES = ["through", "touch"]   # the lower and upper bound on queue position (#257)


def _read(path, cols, dtypes):
    with zipfile.ZipFile(path) as z:
        with z.open(z.namelist()[0]) as fh:
            return pd.read_csv(fh, usecols=cols, dtype=dtypes)


def load_day(data_dir, day):
    bt = _read(f"{data_dir}/BTCUSDT-bookTicker-{day}.zip",
               ["best_bid_price", "best_ask_price", "transaction_time"],
               {"best_bid_price": np.float64, "best_ask_price": np.float64,
                "transaction_time": np.int64})
    bt = bt.sort_values("transaction_time", kind="stable")
    ag = _read(f"{data_dir}/BTCUSDT-aggTrades-{day}.zip",
               ["price", "transact_time"], {"price": np.float64, "transact_time": np.int64})
    ag = ag.sort_values("transact_time", kind="stable")
    return (bt["transaction_time"].to_numpy(), bt["best_bid_price"].to_numpy(),
            bt["best_ask_price"].to_numpy(),
            ag["transact_time"].to_numpy(), ag["price"].to_numpy())


def simulate(bt_ts, bid, ask, tr_ts, tr_px, behind_ticks, fill_rule="through"):
    """One day, one quote distance, one fill rule. A dict of flat arrays, one row per fill.

    `fill_rule` brackets what the public tape cannot settle (#257): `through` fills only where a
    print went past the quote -- every fill one the market ran through, a **lower** bound on the
    markout; `touch` fills wherever a print reached the quote at all, which is perfect queue
    position and an **upper** bound. Both are reported; the truth is between them.
    """
    start, end = bt_ts[0], bt_ts[-1]
    cycles = np.arange(start, end - MARKOUT_MS, CADENCE_MS, dtype=np.int64)

    # the BBO each cycle sees: the last book update at or before the cycle's start
    at = np.searchsorted(bt_ts, cycles, side="right") - 1
    at = np.clip(at, 0, len(bt_ts) - 1)
    q_bid = bid[at] - behind_ticks * TICK
    q_ask = ask[at] + behind_ticks * TICK

    lo = np.searchsorted(tr_ts, cycles, side="left")
    hi = np.searchsorted(tr_ts, cycles + CADENCE_MS, side="left")

    f_ts, f_px, f_side = [], [], []
    f_bid_at_fill, f_ask_at_fill = [], []
    for i in range(len(cycles)):
        a, b = lo[i], hi[i]
        if a >= b:
            continue
        px = tr_px[a:b]
        # a resting bid fills only where a print goes strictly through it; likewise the ask
        if fill_rule == "through":
            hit_b, hit_a = px < q_bid[i], px > q_ask[i]
        else:
            hit_b, hit_a = px <= q_bid[i], px >= q_ask[i]
        for hit, price, side in ((hit_b, q_bid[i], 1), (hit_a, q_ask[i], -1)):
            k = np.flatnonzero(hit)
            if k.size:
                j = a + k[0]
                f_ts.append(tr_ts[j]); f_px.append(price); f_side.append(side)

    if not f_ts:
        return None
    f_ts = np.asarray(f_ts, dtype=np.int64)
    f_px = np.asarray(f_px, dtype=np.float64)
    f_side = np.asarray(f_side, dtype=np.int64)

    # the book at the fill instant (for the taker twin) and at +60 s (for the markout)
    k_now = np.clip(np.searchsorted(bt_ts, f_ts, side="right") - 1, 0, len(bt_ts) - 1)
    k_end = np.searchsorted(bt_ts, f_ts + MARKOUT_MS, side="right") - 1
    ok = (k_end >= 0) & (k_end < len(bt_ts))
    k_end = np.clip(k_end, 0, len(bt_ts) - 1)

    mid_end = (bid[k_end] + ask[k_end]) / 2.0
    passive = (mid_end - f_px) * f_side / f_px * 1e4 + REBATE_BPS
    # the taker twin: a long crosses to the ask, a short crosses to the bid, at the same instant
    t_px = np.where(f_side > 0, ask[k_now], bid[k_now])
    taker = (mid_end - t_px) * f_side / t_px * 1e4 - TAKER_BPS

    spread_bps = (ask[k_now] - bid[k_now]) / ((ask[k_now] + bid[k_now]) / 2.0) * 1e4
    return {"passive": passive[ok], "taker": taker[ok], "side": f_side[ok],
            "spread_bps": spread_bps[ok], "cycles": len(cycles)}


def describe(x):
    if len(x) == 0:
        return None
    q = np.percentile(x, [25, 50, 75])
    return {"n": int(len(x)), "median": float(q[1]), "p25": float(q[0]), "p75": float(q[2]),
            "mean": float(np.mean(x))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    out = {"days": DAYS, "cadence_ms": CADENCE_MS, "markout_ms": MARKOUT_MS,
           "rebate_bps": REBATE_BPS, "taker_bps": TAKER_BPS, "by_rule": {}}

    per_day = {(t, f): [] for t in BEHIND_TICKS for f in FILL_RULES}
    for day in DAYS:
        bt_ts, bid, ask, tr_ts, tr_px = load_day(args.data, day)
        for t in BEHIND_TICKS:
            for f in FILL_RULES:
                r = simulate(bt_ts, bid, ask, tr_ts, tr_px, t, f)
                if r is not None:
                    per_day[(t, f)].append(r)
        print(f"{day}  book {len(bt_ts):>10,}  tape {len(tr_ts):>9,}  "
              f"fills@BBO through {len(per_day[(0,'through')][-1]['passive']):>7,}  "
              f"touch {len(per_day[(0,'touch')][-1]['passive']):>8,}", flush=True)

    for (t, fr) in per_day:
        rs = per_day[(t, fr)]
        if not rs:
            continue
        passive = np.concatenate([r["passive"] for r in rs])
        taker = np.concatenate([r["taker"] for r in rs])
        side = np.concatenate([r["side"] for r in rs])
        spread = np.concatenate([r["spread_bps"] for r in rs])
        cell = {
            "pooled": describe(passive),
            "control_a_taker_twin": describe(taker),
            "passive_minus_taker_median": (float(np.median(passive) - np.median(taker))
                                           if len(passive) else None),
            "control_b_bid_only": describe(passive[side > 0]),
            "control_b_ask_only": describe(passive[side < 0]),
            "spread_bps_median": float(np.median(spread)) if len(spread) else None,
            "fills_per_day": float(len(passive) / len(rs)),
        }
        p = cell["pooled"]
        cell["verdict"] = ("PASS" if (p and p["n"] >= 1000 and p["median"] > 0
                                      and p["p25"] >= -1.0) else "FAIL")
        out["by_rule"].setdefault(fr, {})[str(t)] = cell

    print(json.dumps(out["by_rule"], indent=2))
    if args.out:
        with open(args.out, "w") as fh:
            json.dump(out, fh, indent=2)


if __name__ == "__main__":
    main()
