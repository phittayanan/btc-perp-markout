# Is a passive quote on BTC perpetuals worth its adverse selection?

A markout study on Binance BTCUSDT perpetual: quote at the best bid and offer, and measure where
the mid price is 60 seconds after each fill.

**Answer: no.** Under the pessimistic fill rule, the median fill loses **−0.73 bps** after a
0.2 bps maker rebate, over **165,678 fills** on 12 days. Even with perfect queue position the
median is +0.22 bps, of which 0.20 is the rebate.

## Question

Resting limit orders pay less in fees than crossing the spread. But a resting order is filled most
often by traders who expect the price to move against it (adverse selection). Does the fee saving
survive that?

## Data

Binance's public [`bookTicker`](https://data.binance.vision/?prefix=data/futures/um/daily/bookTicker/BTCUSDT/)
(best bid/ask at every change) and `aggTrades` (every trade), BTCUSDT perpetual. About 11.7 million
book updates and 1.7 million trades a day. Twelve days were drawn at random with a fixed seed
(`random.Random(20260916).sample(days, 12)`) over 2023-05-16 → 2024-03-30, before any data was
downloaded: 2023-06-06, 07-10, 08-05, 09-16, 11-21, 11-27, 12-26, 2024-01-27, 01-29, 03-04,
03-13, 03-19.

## Method

- One quote on each side at the best bid/offer, replaced every 5 seconds.
- **Markout** of each fill: `(mid[t + 60 s] − fill price) × side`, in bps of the fill, plus a
  0.2 bps maker rebate.
- **Queue position is not in public data**, so fills are bracketed by two rules fixed in advance:
  - `through`: filled only when a trade prints strictly past the quote (pessimistic bound).
  - `touch`: filled whenever a trade reaches the quote (perfect queue position, optimistic bound).
- **Pass line, fixed in advance:** median > 0, at least 1,000 fills, 25th percentile ≥ −1.0 bps.
- **Controls:**
  - *Taker twin:* the same events entered by crossing the spread, paying 1.75 bps.
  - *Side split:* bid and ask fills reported separately, to rule out market drift.

## Results (quote at the best bid/offer)

| Fill rule | Fills | Median (bps) | 25th pct (bps) | Passive − taker (bps) | Verdict |
|---|---:|---:|---:|---:|---|
| `through` | 165,678 | **−0.725** | −4.705 | +1.877 | FAIL |
| `touch` | 390,472 | **+0.217** | −2.364 | +1.984 | FAIL |

- **The positive `touch` median is the rebate.** +0.217 − 0.200 = +0.017 bps earned from the
  spread itself. The median spread is about 0.024 bps (one tick).
- **Resting buys a fee, not a better price.** Passive minus taker is about 1.9 bps in every cell,
  which is the fee gap (0.2 + 1.75 = 1.95).
- **No drift contamination.** `through` bid-only −0.7256, ask-only −0.7243.
- **Quoting further from the touch does not help.** Ten ticks back moves the `through` median
  from −0.73 to −0.65.
- **Getting worse over time.** As the spread narrowed over the eleven months, the `touch` median
  fell, and it was negative on the last day measured (2024-03-19).

Full numbers: [`results/markout-measured.json`](results/markout-measured.json).

## Limits

- Data ends in March 2024. Today's book is not measured.
- Not an order-book simulation: queue position, partial fills and cancel latency are bracketed,
  not modelled.
- Not a strategy: quotes are placed every 5 seconds for no reason. This measures what resting is
  worth, not what any trading rule is worth.
- One venue, one contract.

## Run it

```bash
pip install -r requirements.txt
./download.sh data
python3 markout.py --data data --out results/markout-measured.json
```

## How it was built

Built for the Liquidity Arena 2026 trading competition, to decide whether the agent should enter
with resting orders. The code was written with AI coding agents. I set the question, and I have
gone back through every step and number so I can explain them myself.
