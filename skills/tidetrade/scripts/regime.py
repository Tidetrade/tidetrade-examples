#!/usr/bin/env python3
"""regime: is the crypto market mostly above or below its trend lines, and which way is it moving?

  python3 regime.py                    breadth now and seven daily candles earlier, the Core 30, today's flips

Read it before deploying or resizing a bot. It describes what the market did on completed candles, not what it will do.
The seven-candle history comes from TideTrade's MCP breadth tool, which is not signed; its latest point is checked
against the signed snapshot of the same candle and the command refuses if the two disagree.

Exit 0 with a reading, 3 if a check failed, 1 if TideTrade could not be reached, 2 on a usage error.
"""

from _tidetrade import Refusal, emit, parser, run, signed, tool


def share(n: int, total: int) -> str:
    return f"{round(100 * n / total)}%" if total else "n/a"


def main() -> None:
    args = parser("The market's trend regime under TideTrade's rule: breadth now and a week ago, the Core 30, today's flips.").parse_args()
    data, payload = signed("/api/v1/snapshot")
    b, c = data["breadth"], data["core"]
    hist = tool("breadth", {"tier": "all", "days": 8})
    latest, earlier = hist["latest"], hist.get("sevenCandlesEarlier") or hist["points"][0]
    if latest["candleStart"] == data["candle"] and (latest["in"], latest["slack"], latest["out"]) != (b["in"], b["slack"], b["out"]):
        raise Refusal(f"the breadth tool's counts for {data['candle']} disagree with the signed snapshot")
    rows = [
        {"set": "all 140", "candle": data["candle"], "tide_in": b["in"], "slack": b["slack"], "tide_out": b["out"], "share_in": share(b["in"], b["total"])},
        {"set": "all 140", "candle": earlier["candleStart"], "tide_in": earlier["in"], "slack": earlier["slack"], "tide_out": earlier["out"], "share_in": share(earlier["in"], earlier["total"])},
        {"set": "Core 30", "candle": data["candle"], "tide_in": c["in"], "slack": c["slack"], "tide_out": c["out"], "share_in": share(c["in"], c["total"])},
    ]
    if 2 * b["in"] > b["total"]:
        lean = "Most of the market is above its line (tide in)."
    elif 2 * b["out"] > b["total"]:
        lean = "Most of the market is below its line (tide out)."
    else:
        lean = "No majority either way: neither tide in nor tide out holds more than half of the market."
    move = b["in"] - earlier["in"]
    assets = "asset" if abs(move) == 1 else "assets"
    trend = f"{abs(move)} more {assets} tide in than seven candles earlier" if move > 0 else f"{abs(move)} fewer {assets} tide in than seven candles earlier" if move < 0 else "the same count tide in as seven candles earlier"
    flips = data.get("flips") or []
    named = ", ".join(f"{f.get('symbol')} turned {(f.get('toDir') or '').lower()}" for f in flips)
    flip_note = f"Flips on this candle: {named}." if flips else "No flips on this candle."
    summary = f"{lean} {b['in']} of {b['total']} tide in, {b['slack']} slack water, {b['out']} tide out on {data['candle']}; {trend}. {flip_note}"
    notes = ["The earlier row comes from the unsigned MCP breadth tool; its latest point matched the signed snapshot."] if latest["candleStart"] == data["candle"] else [f"The breadth tool's latest candle is {latest['candleStart']}, the snapshot's {data['candle']}; not compared."]
    emit(args, summary, rows, ["set", "candle", "tide_in", "slack", "tide_out", "share_in"], payload, data["candle"], data["asOf"], notes)


if __name__ == "__main__":
    run(main)
