#!/usr/bin/env python3
"""tide-in: which assets are tide in, slack water or tide out, with the room to the line and the last flip.

  python3 states.py BTC ETH SOL        the symbols given (base assets, not pairs)
  python3 states.py                    all 140 crypto assets, tide in first
  python3 states.py --state in         only those tide in (in, slack, out)

Exit 0 with rows, 3 if a check failed (signature, hash or a stale run), 1 if TideTrade could not be reached, 2 on a usage error.
"""

from datetime import date

from _tidetrade import STATE, emit, parser, run, sig6, signed

COLUMNS = ["symbol", "state", "dir", "distance_atr", "distance_pct", "close", "line", "flipped_on", "days_since_flip", "tier"]
ORDER = {"IN": 0, "SLACK": 1, "OUT": 2}


def row(a: dict, candle: str) -> dict:
    flipped = a.get("flippedOn")
    return {
        "symbol": a.get("symbol"),
        "state": STATE.get(a.get("band"), "warming up"),
        "dir": (a.get("dir") or "").lower(),
        "distance_atr": None if a.get("distanceAtr") is None else round(a["distanceAtr"], 2),
        "distance_pct": None if a.get("distancePct") is None else round(a["distancePct"], 1),
        "close": sig6(a.get("close")),
        "line": sig6(a.get("line")),
        "flipped_on": flipped,
        "days_since_flip": (date.fromisoformat(candle) - date.fromisoformat(flipped)).days if flipped and candle else None,
        "tier": a.get("tier"),
    }


def main() -> None:
    p = parser("Which assets are tide in, slack water or tide out under TideTrade's rule (Supertrend(10, 3), completed daily candles).")
    p.add_argument("symbols", nargs="*", help="base assets such as BTC ETH SOL; none for all 140 crypto assets")
    p.add_argument("--state", choices=["in", "slack", "out"], help="keep only one state")
    args = p.parse_args()
    symbols = [s.strip(",").lower() for s in args.symbols if s.strip(",")]
    data, payload = signed("/api/v1/snapshot", {"symbols": ",".join(symbols)} if symbols else {})
    assets = data["assets"] if symbols else [a for a in data["assets"] if a.get("class") == "crypto"]
    assets = sorted(assets, key=lambda a: (ORDER.get(a.get("band"), 3), -(a.get("distanceAtr") or 0) if a.get("band") == "IN" else (a.get("distanceAtr") or 0)))
    if args.state:
        assets = [a for a in assets if a.get("band") == args.state.upper()]
    rows = [row(a, data["candle"]) for a in assets]
    counts = {s: sum(1 for r in rows if r["state"] == s) for s in STATE.values()}
    scope = f"{len(rows)} of {len(symbols)} symbols" if symbols else f"{len(rows)} crypto assets"
    summary = f"{scope} on the daily candle {data['candle']}: {counts['tide in']} tide in, {counts['slack water']} slack water, {counts['tide out']} tide out."
    notes = []
    if data.get("untracked"):
        notes.append(f"Not covered by the rule, so no state (do not guess one): {', '.join(data['untracked'])}.")
    emit(args, summary, rows, COLUMNS, payload, data["candle"], data["asOf"], notes)


if __name__ == "__main__":
    run(main)
