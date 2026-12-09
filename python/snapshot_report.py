#!/usr/bin/env python3
"""A notebook-style report over the free TideTrade CSV, with pandas.

    pip install pandas requests
    python snapshot_report.py            # the 140 crypto assets
    python snapshot_report.py --tf W     # weekly candles

The CSV has one row per asset and 15 columns: id, name, symbol, class, tier,
band, dir, close, line, distanceAtr, distancePct, candleStart, source,
flippedOn, flipPrice. Everything printed is a count or a sort of what the
rule read on completed candles. It forecasts nothing.

Decision support, not financial advice. Source: https://tidetrade.app
"""
import argparse
import io
import sys

import pandas as pd
import requests

SITE = "https://tidetrade.app"
STATE = {"IN": "tide in", "SLACK": "slack water", "OUT": "tide out"}


def load(tf: str = "D") -> pd.DataFrame:
    # Fetched with requests rather than handed to pandas as a URL: requests carries its own CA bundle, which some Python installs lack.
    r = requests.get(f"{SITE}/snapshot.csv", params={"class": "crypto", "tf": tf}, headers={"user-agent": "tidetrade-examples/1.0 (+https://github.com/Tidetrade/tidetrade-examples)"}, timeout=30)
    r.raise_for_status()
    tide = pd.read_csv(io.StringIO(r.text), parse_dates=["candleStart", "flippedOn"])
    tide["state"] = tide["band"].map(STATE).fillna("warming up")
    return tide


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tf", choices=["D", "W"], default="D", help="D daily (default), W weekly")
    ap.add_argument("--days", type=int, default=7, help="flips within this many days of the candle")
    args = ap.parse_args(argv)

    tide = load(args.tf)
    candle = tide["candleStart"].max()
    label = "weekly" if args.tf == "W" else "daily"
    print(f"TideTrade, {label} candle {candle:%Y-%m-%d}: {len(tide)} crypto assets under Supertrend(10, 3)\n")

    print("Breadth (count of states)")
    print(tide["state"].value_counts().reindex(["tide in", "slack water", "tide out", "warming up"]).fillna(0).astype(int).to_string(), "\n")

    print("Core 30 by state")
    print(tide[tide.tier == "core"]["state"].value_counts().to_string(), "\n")

    out = tide[tide.band == "OUT"].sort_values("distancePct", ascending=False)
    print(f"Furthest below their line ({len(out)} tide out)")
    print(out[["symbol", "tier", "distanceAtr", "distancePct", "flippedOn"]].head(10).to_string(index=False, formatters={"distanceAtr": "{:.2f}".format, "distancePct": "{:.1f}%".format, "flippedOn": "{:%Y-%m-%d}".format}), "\n")

    up = tide[tide.band == "IN"].sort_values("distancePct", ascending=False)
    print(f"Furthest above their line ({len(up)} tide in)")
    print(up[["symbol", "tier", "distanceAtr", "distancePct", "flippedOn"]].head(10).to_string(index=False, formatters={"distanceAtr": "{:.2f}".format, "distancePct": "{:.1f}%".format, "flippedOn": "{:%Y-%m-%d}".format}) if len(up) else "none", "\n")

    recent = tide[tide["flippedOn"] >= candle - pd.Timedelta(days=args.days)].sort_values("flippedOn", ascending=False)
    print(f"Flipped in the last {args.days} days ({len(recent)})")
    print(recent[["flippedOn", "symbol", "state", "distancePct"]].to_string(index=False, formatters={"flippedOn": "{:%Y-%m-%d}".format, "distancePct": "{:.1f}%".format}) if len(recent) else "none", "\n")

    print("Source: TideTrade, https://tidetrade.app. States are the mechanical reading of one rule on completed candles; decision support, not financial advice.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
