#!/usr/bin/env python3
"""TideBot: the Tide Rules as a once-a-day bot. Paper mode by default.

What it does, once a day after the daily candle has completed:

  1. Reads the free TideTrade snapshot for the symbols in config.json and
     verifies the signed attestation on the answer. No attestation, a bad
     signature, a changed body or a stale run: it refuses to act.
  2. Applies the Tide Rules (https://tidetrade.app/rules) mechanically:
       - hold only what is above its line: tide out -> sell;
       - when the line flips, act, the next day: this run IS the next day;
       - in slack water, do nothing new: a held position stays, no new one;
       - cap any one position: equal weight across positions, up to
         max_positions, and never more than max_position_share of the
         governed amount;
       - never borrow to hold a trend: spot only, cash is a position.
  3. In PAPER mode (the default) it books the orders against a local JSON
     portfolio at the candle's close and logs them. In LIVE mode (LIVE=1 in
     the environment) it sends market orders through ccxt with exchange keys
     read from the environment and nowhere else.

Run it from cron once a day, after 08:45 UTC so every asset has been read:

    45 8 * * *  cd /path/to/bot && python3 tidebot.py >> state/run.log 2>&1

It acts on each candle once: a second run on the same candle does nothing.

Decision support, not financial advice. Most of the rule's round trips in
the study lost money and the return came from the few that ran; a bot that
follows the rule inherits both. Automated use is at your own risk under
https://tidetrade.app/terms.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

SITE = "https://tidetrade.app"
RULE_ID = "tl-rule-v1"
UA = "tidebot-example/1.0 (+https://github.com/Tidetrade/tidetrade-examples)"
HERE = Path(__file__).resolve().parent


# ---------------------------------------------------------------- the data --
def b64url(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def fetch_snapshot(symbols: list[str], session: requests.Session) -> tuple[bytes, str, dict]:
    r = session.get(f"{SITE}/api/v1/snapshot", params={"symbols": ",".join(symbols)}, headers={"accept": "application/json"}, timeout=30)
    r.raise_for_status()
    return r.content, r.headers.get("X-TideTrade-Attestation", ""), r.json()


def verify_attestation(body: bytes, header: str, session: requests.Session) -> dict:
    """The attestation payload, or SystemExit: the bot never acts on an unverified answer."""
    if not header:
        raise SystemExit("refused: no X-TideTrade-Attestation header on the answer")
    h, p, s = header.split(".")
    head = json.loads(b64url(h))
    keys = session.get(f"{SITE}/.well-known/jwks.json", timeout=30).json()["keys"]
    jwk = next((k for k in keys if k.get("kid") == head.get("kid")), None)
    if jwk is None:
        raise SystemExit(f"refused: no public key {head.get('kid')} at {SITE}/.well-known/jwks.json")
    try:
        Ed25519PublicKey.from_public_bytes(b64url(jwk["x"])).verify(b64url(s), f"{h}.{p}".encode())
    except InvalidSignature:
        raise SystemExit("refused: the attestation signature does not verify") from None
    payload = json.loads(b64url(p))
    if payload["body"]["sha256"] != hashlib.sha256(body).hexdigest():
        raise SystemExit("refused: the body does not match the attested hash")
    return payload


# --------------------------------------------------------------- the rules --
def decide(snapshot: dict, held: set[str], cfg: dict) -> tuple[list[tuple[str, str, str]], list[str]]:
    """The Tide Rules on one snapshot. Returns (orders, notes); an order is (side, SYMBOL, reason).

    Pure: no network, no state. Tested by running it on any saved snapshot.
    """
    rows = {a["symbol"].upper(): a for a in snapshot["assets"]}
    orders: list[tuple[str, str, str]] = []
    notes: list[str] = []
    wanted: list[str] = []
    for sym in (s.upper() for s in cfg["symbols"]):
        a = rows.get(sym)
        if a is None:
            notes.append(f"{sym}: not tracked by the rule, left alone")
        elif a.get("class", "crypto") != "crypto":
            # Indices and commodities are an alpha on TideTrade and not for decisions; the Tide Rules are a crypto method.
            notes.append(f"{sym}: {a['class']}, an alpha and not for decisions, left alone")
        elif a["band"] is None:
            notes.append(f"{sym}: warming up (too few candles for a reading), left alone")
        elif a["band"] == "OUT":
            if sym in held:
                orders.append(("sell", sym, "tide out: hold only what is above its line"))
            else:
                notes.append(f"{sym}: tide out, not held, cash stays cash")
        elif a["band"] == "SLACK":
            notes.append(f"{sym}: slack water, nothing new" + (" (held, kept)" if sym in held else ""))
        elif a["band"] == "IN":
            if sym in held:
                notes.append(f"{sym}: tide in, held, kept")
            else:
                wanted.append(sym)
    keeping = [s for s in held if not any(o[1] == s for o in orders)]
    room = max(0, int(cfg.get("max_positions", 10)) - len(keeping))
    for sym in wanted[:room]:
        orders.append(("buy", sym, "tide in, and there is room for a position"))
    for sym in wanted[room:]:
        notes.append(f"{sym}: tide in, but the position cap of {cfg.get('max_positions', 10)} is full")
    return orders, notes


def buy_size(cfg: dict, cash: float, n_after: int, n_buys: int) -> float:
    """Quote amount for one new position: an equal share of the governed amount, capped, never more than the cash at hand."""
    allocation = float(cfg["allocation"])
    equal = allocation / max(1, n_after)
    cap = allocation * float(cfg.get("max_position_share", 1))
    return max(0.0, min(equal, cap, cash / max(1, n_buys)))


# ------------------------------------------------------------- the ledgers --
def load_json(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def log(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps(record) + "\n")
    print(json.dumps(record))


# ------------------------------------------------------------- the brokers --
class PaperBroker:
    """Books orders at the completed candle's close against a JSON portfolio. Nothing leaves the machine."""

    def __init__(self, cfg: dict, state_path: Path):
        self.cfg, self.path = cfg, state_path
        self.state = load_json(state_path, {"cash": float(cfg["allocation"]), "positions": {}, "candle": None})

    def held(self) -> set[str]:
        return set(self.state["positions"])

    def acted_on(self, candle: str) -> bool:
        return self.state.get("candle") == candle

    def price(self, row: dict) -> float:
        return float(row["close"])

    def sell(self, sym: str, row: dict) -> dict:
        pos = self.state["positions"].pop(sym)
        proceeds = pos["units"] * self.price(row)
        self.state["cash"] += proceeds
        return {"units": pos["units"], "price": self.price(row), "proceeds": round(proceeds, 2), "entry": pos["entry"], "since": pos["since"]}

    def buy(self, sym: str, row: dict, quote_amount: float) -> dict:
        units = quote_amount / self.price(row)
        self.state["cash"] -= quote_amount
        self.state["positions"][sym] = {"units": units, "entry": self.price(row), "since": row["candleStart"]}
        return {"units": units, "price": self.price(row), "cost": round(quote_amount, 2)}

    def mark(self, rows: dict) -> dict:
        value = self.state["cash"] + sum(p["units"] * float(rows[s]["close"]) for s, p in self.state["positions"].items() if s in rows and rows[s]["close"] is not None)
        return {"cash": round(self.state["cash"], 2), "positions": sorted(self.state["positions"]), "value": round(value, 2)}

    def finish(self, candle: str) -> None:
        self.state["candle"] = candle
        save_json(self.path, self.state)


class LiveBroker(PaperBroker):
    """Market orders through ccxt. Keys come from the environment and go to the exchange client only."""

    def __init__(self, cfg: dict, state_path: Path):
        super().__init__(cfg, state_path)
        import ccxt  # live mode only

        key, secret = os.environ.get("EXCHANGE_API_KEY"), os.environ.get("EXCHANGE_API_SECRET")
        if not key or not secret:
            raise SystemExit("refused: LIVE=1 but EXCHANGE_API_KEY / EXCHANGE_API_SECRET are not set")
        params = {"apiKey": key, "secret": secret, "enableRateLimit": True}
        if os.environ.get("EXCHANGE_API_PASSWORD"):
            params["password"] = os.environ["EXCHANGE_API_PASSWORD"]
        self.x = getattr(ccxt, cfg["exchange"])(params)
        self.x.load_markets()
        self.quote = cfg.get("quote", "USD")

    def market(self, sym: str) -> str:
        m = f"{sym}/{self.quote}"
        if m not in self.x.markets:
            raise SystemExit(f"refused: {m} is not a market on {self.cfg['exchange']}; change quote or symbols")
        return m

    def held(self) -> set[str]:
        # What the exchange holds, not what the file says: the file is a record, the account is the truth.
        bal = self.x.fetch_balance().get("total", {})
        return {s.upper() for s in self.cfg["symbols"] if float(bal.get(s.upper(), 0) or 0) > 0}

    def price(self, row: dict) -> float:
        return float(self.x.fetch_ticker(self.market(row["symbol"]))["last"])

    def sell(self, sym: str, row: dict) -> dict:
        m = self.market(sym)
        units = float(self.x.fetch_balance()["free"].get(sym, 0) or 0)
        amount = float(self.x.amount_to_precision(m, units))
        order = self.x.create_order(m, "market", "sell", amount)
        self.state["positions"].pop(sym, None)
        return {"units": amount, "order": order.get("id"), "price": order.get("average") or order.get("price")}

    def buy(self, sym: str, row: dict, quote_amount: float) -> dict:
        m = self.market(sym)
        px = self.price(row)
        amount = float(self.x.amount_to_precision(m, quote_amount / px))
        order = self.x.create_order(m, "market", "buy", amount)
        self.state["positions"][sym] = {"units": amount, "entry": px, "since": row["candleStart"]}
        return {"units": amount, "order": order.get("id"), "cost": round(quote_amount, 2)}

    def mark(self, rows: dict) -> dict:
        bal = self.x.fetch_balance()
        return {"cash": bal["total"].get(self.quote), "positions": sorted(self.held()), "live": True}


# ----------------------------------------------------------------- the run --
def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="The Tide Rules as a once-a-day bot; paper mode unless LIVE=1.")
    ap.add_argument("--config", default=str(HERE / "config.json"), help="config file (copy config.example.json)")
    ap.add_argument("--dry-run", action="store_true", help="decide and print, change nothing (paper or live)")
    args = ap.parse_args(argv)

    cfg_path = Path(args.config)
    if not cfg_path.exists():
        raise SystemExit(f"no {cfg_path}: copy config.example.json to config.json and edit the symbols and the amount")
    cfg = json.loads(cfg_path.read_text())
    live = os.environ.get("LIVE") == "1"
    state_path = (HERE / cfg.get("state_file", "state/portfolio.json")).resolve()
    log_path = (HERE / cfg.get("log_file", "state/decisions.jsonl")).resolve()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    session = requests.Session()
    session.headers["user-agent"] = UA
    body, header, snap = fetch_snapshot(cfg["symbols"], session)
    att = verify_attestation(body, header, session)
    if snap.get("fresh", {}).get("stale"):
        raise SystemExit(f"refused: the run behind the snapshot is stale ({snap['fresh'].get('hoursSinceRun')} h old)")
    if snap["rule"]["id"] != RULE_ID:
        raise SystemExit(f"refused: the snapshot is under rule {snap['rule']['id']}, this bot encodes {RULE_ID}")
    candle = snap["candle"]
    rows = {a["symbol"].upper(): a for a in snap["assets"]}

    broker = LiveBroker(cfg, state_path) if live else PaperBroker(cfg, state_path)
    mode = "LIVE" if live else "paper"
    if broker.acted_on(candle):
        print(f"{mode}: already acted on the candle of {candle}; nothing to do")
        return 0

    held = broker.held()
    orders, notes = decide(snap, held, cfg)
    base = {"at": now, "mode": mode, "candle": candle, "rule": f"{snap['rule']['id']} {snap['rule']['version']}", "ledger": att["ledger"]["sha256"][:16]}
    for n in notes:
        log(log_path, {**base, "note": n})
    if snap.get("untracked"):
        log(log_path, {**base, "note": f"not tracked by the rule: {', '.join(snap['untracked'])}"})
    if args.dry_run:
        for side, sym, why in orders:
            log(log_path, {**base, "dry_run": True, "side": side, "symbol": sym, "why": why})
        return 0

    sells = [o for o in orders if o[0] == "sell"]
    buys = [o for o in orders if o[0] == "buy"]
    for _, sym, why in sells:
        log(log_path, {**base, "side": "sell", "symbol": sym, "why": why, **broker.sell(sym, rows[sym])})
    n_after = len(held) - len(sells) + len(buys)
    for _, sym, why in buys:
        amount = buy_size(cfg, broker.state["cash"], n_after, len(buys))
        if amount <= 0:
            log(log_path, {**base, "note": f"{sym}: tide in, but no cash left for a position"})
            continue
        log(log_path, {**base, "side": "buy", "symbol": sym, "why": why, **broker.buy(sym, rows[sym], amount)})
    broker.finish(candle)
    log(log_path, {**base, "portfolio": broker.mark(rows), "notice": snap.get("notice")})
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
