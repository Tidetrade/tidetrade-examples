#!/usr/bin/env python3
"""verify: check a claim about a state or a flip against TideTrade's ledger.

  python3 verify.py BTC --state out                      is BTC tide out on the latest candle?
  python3 verify.py ETH --dir up                         is ETH's direction up?
  python3 verify.py BTC --flip out --candle 2026-10-29   did BTC flip out on that candle?

Turn a sentence into one of these: "SOL turned bullish yesterday" is --flip in --candle <yesterday's date>.
Exit 0 with a verdict (confirmed or refuted), 3 if a check failed, 1 if TideTrade could not be reached, 2 on a usage error.
"""

from _tidetrade import emit, parser, run, sig6, signed

COLUMNS = ["asset", "claim", "verdict", "because", "candle", "state", "dir", "close", "line", "flips", "corrections"]


def main() -> None:
    p = parser("Check a claim about a TideTrade state or flip against the ledger.")
    p.add_argument("asset", help="the asset, such as BTC")
    p.add_argument("--state", choices=["in", "slack", "out"], help="the claimed state: tide in, slack water, tide out")
    p.add_argument("--dir", choices=["up", "down"], help="the claimed direction")
    p.add_argument("--flip", choices=["in", "out", "any"], help="a claimed flip on that candle")
    p.add_argument("--candle", help="the candle date, YYYY-MM-DD; the latest when left out")
    args = p.parse_args()
    if not (args.state or args.dir or args.flip):
        p.error("give a claim to check: --state, --dir or --flip")
    params = {"asset": args.asset.lower()}
    if args.state:
        params["band"] = args.state.upper()
    if args.dir:
        params["dir"] = args.dir.upper()
    if args.flip:
        params["flip"] = args.flip
    if args.candle:
        params["candle"] = args.candle
    data, payload = signed("/api/v1/verify", params)
    rec = data.get("recorded") or {}
    claim = ", ".join(f"{k} {v}" for k, v in params.items() if k != "asset")
    rows = [{
        "asset": data["asset"]["symbol"], "claim": claim, "verdict": data["verdict"], "because": data.get("because"),
        "candle": rec.get("candleStart"), "state": {"IN": "tide in", "SLACK": "slack water", "OUT": "tide out"}.get(rec.get("band"), rec.get("band")),
        "dir": (rec.get("dir") or "").lower(), "close": sig6(rec.get("close")), "line": sig6(rec.get("line")),
        "flips": len(data.get("flips") or []), "corrections": len(data.get("corrections") or []),
    }]
    summary = f"{data['asset']['symbol']} ({claim}): {data['verdict'].upper()}, because {data.get('because')}."
    candle = rec.get("candleStart") or (data.get("claim") or {}).get("candle")
    emit(args, summary, rows, COLUMNS, payload, candle, rec.get("observedAt"))


if __name__ == "__main__":
    run(main)
