"""TideTrade: signed daily trend states for your symbols or the whole crypto market.

A routine for Condor (https://github.com/hummingbot/condor). Copy this file to
<condor>/.condor/agents/_shared/routines/tidetrade.py so the chat and every
agent can run it, or into one agent's own routines/ folder.

It reads TideTrade (https://tidetrade.app): the state of one published rule,
Supertrend(10, 3) on completed daily candles, for 140 crypto assets, with
every flip on a public, hashed ledger. Five modes:

  holdings  your symbols' states, distance to the line, last flip (default)
  market    breadth, the Core 30, the candle's flips, the furthest above and below
  breadth   tide in / slack water / tide out over the last N daily candles
  venues    whether Binance and HyperLiquid read the same direction as the ledger
  verify    a claim about a state or a flip, checked against the ledger

Every answer is checked before it is used: the Ed25519 signature TideTrade puts
on its data answers (public key at /.well-known/jwks.json), the SHA-256 of the
bytes, and the freshness of the run. A failed check returns a one-line refusal
instead of rows. breadth and venues come from TideTrade's MCP tools, whose
answers are not signed, so the routine also reads the signed snapshot of the
same candle and checks the tool's answer against it.

It places no orders, calls nothing of Hummingbot's and needs no key. One answer
per question is kept until just after the next daily run (00:10 UTC) or for an
hour, whichever comes first, so an agent that ticks often does not re-fetch a
reading that changes once a day.

Requests carry utm_source=condor and a TideTrade-Condor user agent so that
TideTrade can count how often this routine is used (the path and the tag, see
https://tidetrade.app/privacy). Nothing else is sent.

Decision support, not financial advice. A state is the mechanical reading of
one rule on one candle; it forecasts nothing. Start any strategy built on it
in paper mode.
"""

CATEGORY = "Market Data"

import asyncio
import base64
import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import aiohttp
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import BaseModel, Field

from condor.reports import ReportBuilder
from routines.base import RoutineResult

logger = logging.getLogger(__name__)

SITE = "https://tidetrade.app"
TAG = "condor"
USER_AGENT = "TideTrade-Condor/1.0 (+https://tidetrade.app/build)"
NOTICE = "Decision support, not financial advice: a state is the mechanical reading of one rule on one completed candle and forecasts nothing."
STATE = {"IN": "tide in", "SLACK": "slack water", "OUT": "tide out"}
MODES = ("holdings", "market", "breadth", "venues", "verify")

_cache: dict[str, tuple[float, object]] = {}
_jwks: dict = {}


class Config(BaseModel):
    """TideTrade: signed daily Supertrend(10, 3) states. Modes: holdings, market, breadth, venues, verify."""

    mode: str = Field(default="holdings", description="holdings | market | breadth | venues | verify")
    symbols: str = Field(default="BTC,ETH,SOL", description="holdings: symbols, comma-separated")
    asset: str = Field(default="", description="verify: the asset (required). venues: one asset, or blank for the whole market")
    band: str = Field(default="", description="verify: the claimed state, IN, SLACK or OUT")
    direction: str = Field(default="", description="verify: the claimed direction, UP or DOWN")
    flip: str = Field(default="", description="verify: a flip on that candle, in, out or any")
    candle: str = Field(default="", description="verify: candle date YYYY-MM-DD, blank for the latest")
    tier: str = Field(default="all", description="breadth: all (the 140) or core (the 30 most liquid)")
    days: int = Field(default=30, ge=1, le=90, description="breadth: how many daily candles back, at most 90")


class Refusal(Exception):
    """A check failed: the routine returns the reason instead of rows."""


@dataclass
class Reading:
    summary: str
    rows: list[dict]
    columns: list[str]
    signed: dict  # the attestation payload of the signed answer the reading rests on
    candle: str  # from the signed body: the signature covers it through the body's hash
    as_of: str
    notes: list[str] = field(default_factory=list)


# ── fetching and checking ────────────────────────────────────────────────────


def _b64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _expiry(now: float) -> float:
    """Just after the next daily run, or an hour from now, whichever is sooner."""
    dt = datetime.fromtimestamp(now, timezone.utc)
    after_run = dt.replace(hour=0, minute=10, second=0, microsecond=0)
    if after_run <= dt:
        after_run += timedelta(days=1)
    return min(now + 3600, after_run.timestamp())


def _cached(key: str):
    hit = _cache.get(key)
    return hit[1] if hit and hit[0] > time.time() else None


async def _keys(session: aiohttp.ClientSession, refresh: bool = False) -> list[dict]:
    if not refresh and _jwks.get("until", 0) > time.time():
        return _jwks["keys"]
    async with session.get(f"{SITE}/.well-known/jwks.json") as r:
        if r.status != 200:
            raise Refusal(f"TideTrade's key set answered {r.status}; nothing can be checked")
        keys = (await r.json(content_type=None)).get("keys", [])
    _jwks.update(keys=keys, until=time.time() + 86400)
    return keys


async def _verify(session: aiohttp.ClientSession, body: bytes, header: str) -> dict:
    """The attestation payload, or Refusal saying why the answer cannot be trusted."""
    if not header:
        raise Refusal("the answer carries no signature (X-TideTrade-Attestation is missing)")
    try:
        h, p, s = header.split(".")
        kid = json.loads(_b64(h)).get("kid")
    except ValueError as e:
        raise Refusal("the signature header is malformed") from e
    jwk = next((k for k in await _keys(session) if k.get("kid") == kid), None)
    if jwk is None:  # a new key since the set was cached: read it again, once
        jwk = next((k for k in await _keys(session, refresh=True) if k.get("kid") == kid), None)
    if jwk is None:
        raise Refusal(f"the signing key {kid} is not in TideTrade's key set")
    try:
        Ed25519PublicKey.from_public_bytes(_b64(jwk["x"])).verify(_b64(s), f"{h}.{p}".encode())
    except (InvalidSignature, ValueError, KeyError) as e:
        raise Refusal("the signature does not verify") from e
    payload = json.loads(_b64(p))
    if payload.get("body", {}).get("sha256") != hashlib.sha256(body).hexdigest():
        raise Refusal("the body does not match the signed hash")
    payload["kid"] = kid
    payload["jws"] = header
    return payload


def _fresh(data: dict) -> None:
    f = data.get("fresh") or {}
    if f.get("stale"):
        raise Refusal(f"the run behind this answer is stale ({f.get('hoursSinceRun')} hours old), so it is not used. {f.get('expected', '')}".strip())


async def _signed(session: aiohttp.ClientSession, path: str, params: dict) -> tuple[dict, dict]:
    """GET a data endpoint, check signature and freshness; (body as JSON, attestation payload)."""
    key = f"{path}?{json.dumps(params, sort_keys=True)}"
    hit = _cached(key)
    if hit:
        return hit
    async with session.get(f"{SITE}{path}", params={**params, "utm_source": TAG}) as r:
        body = await r.read()
        header = r.headers.get("X-TideTrade-Attestation", "")
        if r.status != 200:
            raise Refusal(f"TideTrade answered {r.status} for {path}: {body[:200].decode(errors='replace')}")
    payload = await _verify(session, body, header)
    data = json.loads(body)
    _fresh(data)
    _cache[key] = (_expiry(time.time()), (data, payload))
    return data, payload


async def _tool(session: aiohttp.ClientSession, name: str, arguments: dict) -> dict:
    """Call one of TideTrade's MCP tools over HTTP. Its answer is not signed."""
    key = f"mcp:{name}:{json.dumps(arguments, sort_keys=True)}"
    hit = _cached(key)
    if hit:
        return hit
    rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    async with session.post(f"{SITE}/mcp", params={"utm_source": TAG}, json=rpc, headers={"accept": "application/json, text/event-stream"}) as r:
        text = await r.text()
        if r.status != 200:
            raise Refusal(f"TideTrade's {name} tool answered {r.status}: {text[:200]}")
    if text.lstrip().startswith(("event:", "data:")):
        text = next(line[5:] for line in text.splitlines() if line.startswith("data:"))
    msg = json.loads(text)
    if "error" in msg:
        raise Refusal(f"TideTrade's {name} tool: {msg['error'].get('message')}")
    result = msg["result"]
    if result.get("isError"):
        raise Refusal(f"TideTrade's {name} tool: {result['content'][0]['text'][:200]}")
    data = result.get("structuredContent") or json.loads(result["content"][0]["text"])
    _cache[key] = (_expiry(time.time()), data)
    return data


# ── the five modes ───────────────────────────────────────────────────────────


def _row(a: dict, candle: str) -> dict:
    close, line = a.get("close"), a.get("line")
    flipped = a.get("flippedOn")
    return {
        "symbol": a.get("symbol"),
        "state": STATE.get(a.get("band"), "warming up"),
        "dir": (a.get("dir") or "").lower(),
        "vs_line": "" if close is None or line is None else ("above" if close >= line else "below"),
        "distance_pct": None if a.get("distancePct") is None else round(a["distancePct"], 1),
        "distance_atr": None if a.get("distanceAtr") is None else round(a["distanceAtr"], 2),
        "close": None if close is None else float(f"{close:.6g}"),
        "line": None if line is None else float(f"{line:.6g}"),
        "flipped_on": flipped or "",
        "days_since_flip": (date.fromisoformat(candle) - date.fromisoformat(flipped)).days if flipped and candle else None,
        "tier": a.get("tier"),
        "venue": a.get("source"),
    }


ROW_COLUMNS = ["symbol", "state", "dir", "vs_line", "distance_pct", "distance_atr", "close", "line", "flipped_on", "days_since_flip", "tier", "venue"]


async def holdings(config: Config, session: aiohttp.ClientSession) -> Reading:
    symbols = [s.strip() for s in config.symbols.split(",") if s.strip()]
    if not symbols:
        raise Refusal("holdings needs at least one symbol, for example BTC,ETH,SOL")
    data, signed = await _signed(session, "/api/v1/snapshot", {"symbols": ",".join(s.lower() for s in symbols)})
    rows = [_row(a, data["candle"]) for a in data["assets"]]
    untracked = data.get("untracked") or []
    out = sum(1 for r in rows if r["state"] == "tide out")
    summary = f"{len(rows)} of {len(symbols)} symbols tracked: {out} tide out, {sum(1 for r in rows if r['state'] == 'tide in')} tide in, {sum(1 for r in rows if r['state'] == 'slack water')} in slack water."
    notes = [f"Not covered by the rule (no state, do not guess one): {', '.join(untracked)}."] if untracked else []
    return Reading(summary, rows, ROW_COLUMNS, signed, data["candle"], data["asOf"], notes)


async def market(config: Config, session: aiohttp.ClientSession) -> Reading:
    data, signed = await _signed(session, "/api/v1/snapshot", {})
    crypto = [a for a in data["assets"] if a.get("class") == "crypto"]
    b, c = data["breadth"], data["core"]
    rows = []
    for f in data.get("flips") or []:
        rows.append({"group": "flipped on this candle", "symbol": f.get("symbol"), "state": f"turned {(f.get('toDir') or '').lower()}", "distance_pct": None, "flipped_on": f.get("candleStart")})
    for label, band in (("furthest above its line", "IN"), ("furthest below its line", "OUT")):
        picked = sorted((a for a in crypto if a.get("band") == band), key=lambda a: a.get("distancePct") or 0, reverse=True)[:10]
        rows += [{"group": label, "symbol": a["symbol"], "state": STATE[band], "distance_pct": round(a.get("distancePct") or 0, 1), "flipped_on": a.get("flippedOn") or ""} for a in picked]
    summary = (
        f"Breadth: {b['in']} of {b['total']} crypto assets tide in, {b['slack']} in slack water, {b['out']} tide out. "
        f"Core 30: {c['in']} in, {c['slack']} slack, {c['out']} out. Flips on this candle: {len(data.get('flips') or [])}."
    )
    return Reading(summary, rows, ["group", "symbol", "state", "distance_pct", "flipped_on"], signed, data["candle"], data["asOf"])


async def breadth(config: Config, session: aiohttp.ClientSession) -> Reading:
    tier = config.tier.strip().lower() or "all"
    if tier not in ("all", "core"):
        raise Refusal("tier must be all or core")
    tool = await _tool(session, "breadth", {"tier": tier, "days": config.days})
    data, signed = await _signed(session, "/api/v1/snapshot", {})
    anchor = data["breadth"] if tier == "all" else data["core"]
    latest = tool["latest"]
    if latest["candleStart"] == data["candle"]:
        if (latest["in"], latest["slack"], latest["out"]) != (anchor["in"], anchor["slack"], anchor["out"]):
            raise Refusal(f"the breadth tool's {latest['candleStart']} counts disagree with the signed snapshot of that candle")
        notes = ["The tool's latest point matches the signed snapshot of the same candle; earlier points come from the unsigned MCP answer."]
    else:
        notes = [f"The tool's latest candle ({latest['candleStart']}) is not the signed snapshot's ({data['candle']}), so the two were not compared."]
    rows = [{"candle": p["candleStart"], "in": p["in"], "slack": p["slack"], "out": p["out"], "share_in_pct": p.get("shareIn")} for p in reversed(tool["points"])]
    return Reading(tool["summary"], rows, ["candle", "in", "slack", "out", "share_in_pct"], signed, data["candle"], data["asOf"], notes)


async def venues(config: Config, session: aiohttp.ClientSession) -> Reading:
    asset = config.asset.strip().lower()
    tool = await _tool(session, "venues", {"asset": asset} if asset else {})
    data, signed = await _signed(session, "/api/v1/snapshot", {"symbols": asset} if asset else {})
    notes = []
    if tool.get("candle") != data["candle"]:
        notes.append(f"The venue check is for candle {tool.get('candle')}, the signed snapshot for {data['candle']}.")
    summary = tool["summary"]
    if asset:
        recorded, row = tool.get("recorded") or {}, (data["assets"] or [{}])[0]
        if tool.get("candle") == data["candle"] and recorded.get("band") != row.get("band"):
            raise Refusal(f"the venues tool records {recorded.get('band')} for {asset}, the signed snapshot {row.get('band')}")
        rows = [{"venue": k["venue"], "ledger_dir": (k.get("ledgerDir") or "").lower(), "venue_dir": (k.get("venueDir") or "").lower(), "agrees": k.get("agrees"), "close_diff_pct": k.get("closeDiffPct"), "ledger_source": k.get("ledgerSource")} for k in tool.get("checks") or []]
        return Reading(summary, rows, ["venue", "ledger_dir", "venue_dir", "agrees", "close_diff_pct", "ledger_source"], signed, data["candle"], data["asOf"], notes)
    rows = [{"venue": v["venue"], "checked": v["checked"], "agreeing": v["agreeing"], "rate_pct": round(100 * v["rate"], 1), "max_close_diff_pct": v.get("maxCloseDiffPct"), "disagree": ", ".join(d["symbol"] for d in v.get("disagreements") or [])} for v in tool.get("venues") or []]
    return Reading(summary, rows, ["venue", "checked", "agreeing", "rate_pct", "max_close_diff_pct", "disagree"], signed, data["candle"], data["asOf"], notes)


async def verify(config: Config, session: aiohttp.ClientSession) -> Reading:
    asset = config.asset.strip().lower()
    if not asset:
        raise Refusal("verify needs an asset, and a band, a direction or a flip to check")
    params = {"asset": asset}
    if config.band.strip():
        params["band"] = config.band.strip().upper()
    if config.direction.strip():
        params["dir"] = config.direction.strip().upper()
    if config.flip.strip():
        params["flip"] = config.flip.strip().lower()
    if config.candle.strip():
        params["candle"] = config.candle.strip()
    data, signed = await _signed(session, "/api/v1/verify", params)
    rec = data.get("recorded") or {}
    claim = ", ".join(f"{k} {v}" for k, v in params.items() if k != "asset")
    rows = [{
        "asset": data["asset"]["symbol"], "claim": claim, "verdict": data["verdict"], "because": data.get("because"),
        "candle": rec.get("candleStart"), "band": rec.get("band"), "dir": (rec.get("dir") or "").lower(),
        "close": rec.get("close"), "line": rec.get("line"), "flips": len(data.get("flips") or []), "corrections": len(data.get("corrections") or []),
    }]
    summary = f"{data['asset']['symbol']} ({claim or 'no claim given'}): {data['verdict']}, because {data.get('because')}."
    candle = rec.get("candleStart") or (data.get("claim") or {}).get("candle")
    return Reading(summary, rows, ["asset", "claim", "verdict", "because", "candle", "band", "dir", "close", "line", "flips", "corrections"], signed, candle, rec.get("observedAt"))


HANDLERS = {"holdings": holdings, "market": market, "breadth": breadth, "venues": venues, "verify": verify}


# ── the run ──────────────────────────────────────────────────────────────────


def _provenance(reading: Reading) -> str:
    signed = reading.signed
    rule = signed.get("rule") or {}
    ledger = signed.get("ledger") or {}
    return (
        f"TideTrade {rule.get('id')} {rule.get('version')}, daily candle {reading.candle}, read {reading.as_of}; "
        f"ledger {ledger.get('day')} sha256 {str(ledger.get('sha256'))[:16]}…; signed by {signed.get('kid')} ({signed.get('jws', '')[:16]}…), checked."
    )


async def run(config: Config, context) -> RoutineResult:
    mode = config.mode.strip().lower()
    builder = ReportBuilder(f"TideTrade · {mode}")
    builder.source("routine", "tidetrade")
    builder.tags(["tidetrade", "trend", mode])
    reading, refusal = None, None
    if mode not in HANDLERS:
        refusal = f"unknown mode {config.mode!r}; use one of {', '.join(MODES)}"
    else:
        timeout = aiohttp.ClientTimeout(total=30)
        try:
            async with aiohttp.ClientSession(timeout=timeout, headers={"user-agent": USER_AGENT, "accept": "application/json"}) as session:
                reading = await HANDLERS[mode](config, session)
        except Refusal as e:
            refusal = str(e)
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            refusal = f"TideTrade could not be reached ({e.__class__.__name__})"
        except (KeyError, TypeError, ValueError) as e:
            logger.warning("tidetrade: unexpected answer shape: %r", e)
            refusal = f"TideTrade's answer was not in the expected shape ({e.__class__.__name__}: {e})"

    if refusal:
        text = f"TideTrade {mode}: refused, {refusal}. No rows were returned; do not act on this tick's TideTrade input."
        builder.markdown(text)
        builder.manual_order()
        await builder.save()
        return RoutineResult(text=text)

    provenance = _provenance(reading)
    builder.kpi("Daily candle", str(reading.candle))
    builder.kpi("Rule", f"{(reading.signed.get('rule') or {}).get('id')} {(reading.signed.get('rule') or {}).get('version')}")
    builder.kpi("Ledger hash", f"{str((reading.signed.get('ledger') or {}).get('sha256'))[:16]}…")
    builder.section("01 / READING", reading.summary)
    if reading.rows:
        builder.table(reading.rows, reading.columns)
    for note in reading.notes:
        builder.markdown(note)
    builder.markdown(f"{provenance}\n\n{NOTICE} Source: [TideTrade](https://tidetrade.app), [the rule](https://tidetrade.app/rules), [the study](https://tidetrade.app/study/rule-v1-crypto).")
    builder.manual_order()
    await builder.save()
    text = "\n".join([f"TideTrade {mode}: {reading.summary}", *reading.notes, provenance, NOTICE])
    return RoutineResult(text=text, table_data=reading.rows, table_columns=reading.columns)
