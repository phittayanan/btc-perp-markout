#!/usr/bin/env bash
# Download the 12 days of Binance BTCUSDT perpetual bookTicker and aggTrades used by markout.py.
set -euo pipefail
dir="${1:-data}"
mkdir -p "$dir"
for day in 2023-06-06 2023-07-10 2023-08-05 2023-09-16 2023-11-21 2023-11-27 \
           2023-12-26 2024-01-27 2024-01-29 2024-03-04 2024-03-13 2024-03-19; do
  for kind in bookTicker aggTrades; do
    f="BTCUSDT-$kind-$day.zip"
    [ -f "$dir/$f" ] || curl -fsSL -o "$dir/$f" \
      "https://data.binance.vision/data/futures/um/daily/$kind/BTCUSDT/$f"
  done
done
echo "done: $(ls "$dir" | wc -l) files in $dir"
