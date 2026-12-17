#!/usr/bin/env python3
"""venues: do Binance and HyperLiquid read the same direction as TideTrade's ledger?

  python3 venues.py                    every crypto asset each venue lists, per venue
  python3 venues.py BTC                one asset, per venue

The same rule run on each venue's own prices for the same completed candle. A close difference at the end of a
daily candle is not a spread anyone can take; it says which venues' prices disagreed, and by how much.
The venue check comes from TideTrade's MCP venues tool, which is not signed; for one asset its recorded state
is checked against the signed snapshot and the command refuses if the two disagree.

Exit 0 with rows, 3 if a check failed, 1 if TideTrade could not be reached, 2 on a usage error.
"""

from _tidetrade import Refusal, emit, parser, run, signed, tool


def main() -> None:
    p = parser("Whether Binance and HyperLiquid read the same direction as TideTrade's ledger.")
    p.add_argument("asset", nargs="?", help="one asset, such as BTC; none for the whole market")
    args = p.parse_args()
    asset = (args.asset or "").lower()
    checked = tool("venues", {"asset": asset} if asset else {})
    data, payload = signed("/api/v1/snapshot", {"symbols": asset} if asset else {})
    notes = []
    if checked.get("candle") != data["candle"]:
        notes.append(f"The venue check is for candle {checked.get('candle')}, the signed snapshot for {data['candle']}.")
    if asset:
        recorded = checked.get("recorded") or {}
        mine = (data["assets"] or [{}])[0]
        if checked.get("candle") == data["candle"] and recorded.get("band") != mine.get("band"):
            raise Refusal(f"the venues tool records {recorded.get('band')} for {asset.upper()}, the signed snapshot {mine.get('band')}")
        rows = [{"venue": k["venue"], "ledger_dir": (k.get("ledgerDir") or "").lower(), "venue_dir": (k.get("venueDir") or "").lower(), "agrees": k.get("agrees"), "close_diff_pct": k.get("closeDiffPct"), "ledger_source": k.get("ledgerSource")} for k in checked.get("checks") or []]
        columns = ["venue", "ledger_dir", "venue_dir", "agrees", "close_diff_pct", "ledger_source"]
    else:
        rows = [{"venue": v["venue"], "checked": v["checked"], "agreeing": v["agreeing"], "rate_pct": round(100 * v["rate"], 1), "max_close_diff_pct": v.get("maxCloseDiffPct"), "disagree": ", ".join(d["symbol"] for d in v.get("disagreements") or [])} for v in checked.get("venues") or []]
        columns = ["venue", "checked", "agreeing", "rate_pct", "max_close_diff_pct", "disagree"]
    emit(args, checked["summary"], rows, columns, payload, data["candle"], data["asOf"], notes)


if __name__ == "__main__":
    run(main)
