"""Shared client for the TideTrade skill's commands.

Fetches from https://tidetrade.app, checks the Ed25519 signature on every data
answer against the public key set at /.well-known/jwks.json and the SHA-256 of
the bytes, and refuses a stale run. Standard library plus `cryptography`.

Requests carry utm_source=skill and a TideTrade-Skill user agent so TideTrade
can count how often the skill is used (the path and the tag; see
https://tidetrade.app/privacy). Nothing else is sent.
"""

import argparse
import base64
import hashlib
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

try:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
except ImportError:  # pragma: no cover
    sys.stderr.write("The TideTrade skill needs the cryptography package to check signatures: pip install cryptography\n")
    sys.exit(1)

SITE = "https://tidetrade.app"
TAG = "skill"
USER_AGENT = "TideTrade-Skill/1.0 (+https://tidetrade.app/build)"
NOTICE = "Decision support, not financial advice: a state is the mechanical reading of one rule on one completed candle and forecasts nothing."
STATE = {"IN": "tide in", "SLACK": "slack water", "OUT": "tide out"}
EXIT_REFUSED = 3  # argparse uses 2 for a usage error


class Refusal(Exception):
    """A check failed; the command prints why and exits 3."""


def _b64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _request(url: str, data: bytes | None = None, headers: dict | None = None):
    req = urllib.request.Request(url, data=data, headers={"user-agent": USER_AGENT, "accept": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


_keys: list = []


def _jwks(refresh: bool = False) -> list:
    if refresh or not _keys:
        status, _, body = _request(f"{SITE}/.well-known/jwks.json")
        if status != 200:
            raise Refusal(f"TideTrade's key set answered {status}; nothing can be checked")
        _keys[:] = json.loads(body).get("keys", [])
    return _keys


def check_signature(body: bytes, header: str) -> dict:
    """The attestation payload, or Refusal saying why the answer cannot be trusted."""
    if not header:
        raise Refusal("the answer carries no signature (X-TideTrade-Attestation is missing)")
    try:
        h, p, s = header.split(".")
        kid = json.loads(_b64(h)).get("kid")
    except ValueError as e:
        raise Refusal("the signature header is malformed") from e
    jwk = next((k for k in _jwks() if k.get("kid") == kid), None) or next((k for k in _jwks(refresh=True) if k.get("kid") == kid), None)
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
    return payload


def signed(path: str, params: dict | None = None) -> tuple[dict, dict]:
    """GET a data endpoint; check the signature and the run's freshness. (body as JSON, attestation payload)."""
    query = urllib.parse.urlencode({**(params or {}), "utm_source": TAG})
    status, headers, body = _request(f"{SITE}{path}?{query}")
    if status != 200:
        raise Refusal(f"TideTrade answered {status} for {path}: {body[:200].decode(errors='replace')}")
    payload = check_signature(body, headers.get("X-TideTrade-Attestation", ""))
    data = json.loads(body)
    fresh = data.get("fresh") or {}
    if fresh.get("stale"):
        raise Refusal(f"the run behind this answer is stale ({fresh.get('hoursSinceRun')} hours old). {fresh.get('expected', '')}".strip())
    return data, payload


def tool(name: str, arguments: dict) -> dict:
    """Call one of TideTrade's MCP tools over HTTP. Its answer is not signed; callers check it against a signed one."""
    rpc = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}).encode()
    status, _, body = _request(f"{SITE}/mcp?utm_source={TAG}", data=rpc, headers={"content-type": "application/json", "accept": "application/json, text/event-stream"})
    text = body.decode()
    if status != 200:
        raise Refusal(f"TideTrade's {name} tool answered {status}: {text[:200]}")
    if text.lstrip().startswith(("event:", "data:")):
        text = next(line[5:] for line in text.splitlines() if line.startswith("data:"))
    msg = json.loads(text)
    if "error" in msg:
        raise Refusal(f"TideTrade's {name} tool: {msg['error'].get('message')}")
    result = msg["result"]
    if result.get("isError"):
        raise Refusal(f"TideTrade's {name} tool: {result['content'][0]['text'][:200]}")
    return result.get("structuredContent") or json.loads(result["content"][0]["text"])


def provenance(payload: dict, candle: str, as_of: str) -> str:
    rule = payload.get("rule") or {}
    ledger = payload.get("ledger") or {}
    return (
        f"Source: TideTrade {rule.get('id')} {rule.get('version')} (Supertrend(10, 3), completed daily candles), candle {candle}, read {as_of}; "
        f"ledger {ledger.get('day')} sha256 {str(ledger.get('sha256'))[:16]}…; signature by {payload.get('kid')} checked."
    )


def sig6(x):
    """A price to six significant figures, as a number."""
    return None if x is None else float(f"{x:.6g}")


def table(rows: list[dict], columns: list[str]) -> str:
    if not rows:
        return "(no rows)"
    cells = [[("" if r.get(c) is None else str(r.get(c))) for c in columns] for r in rows]
    widths = [max(len(c), *(len(row[i]) for row in cells)) for i, c in enumerate(columns)]
    line = lambda vals: "  ".join(v.ljust(w) for v, w in zip(vals, widths)).rstrip()
    return "\n".join([line(columns), line(["-" * w for w in widths]), *(line(row) for row in cells)])


def parser(description: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=description, epilog=NOTICE)
    p.add_argument("--json", action="store_true", help="print one JSON object instead of text")
    return p


def emit(args, summary: str, rows: list[dict], columns: list[str], payload: dict, candle: str, as_of: str, notes: list[str] | None = None) -> None:
    prov = provenance(payload, candle, as_of)
    if args.json:
        print(json.dumps({"summary": summary, "notes": notes or [], "rows": rows, "candle": candle, "rule": payload.get("rule"), "ledger": payload.get("ledger"), "provenance": prov, "notice": NOTICE}, indent=1))
        return
    print(summary)
    for note in notes or []:
        print(note)
    if rows:
        print()
        print(table(rows, columns))
        print()
    print(prov)
    print(NOTICE)


def run(main) -> None:
    """Run a command: a refusal exits 3 with the reason, a network failure exits 1 (a usage error exits 2, from argparse)."""
    try:
        main()
    except Refusal as e:
        sys.stderr.write(f"REFUSED: {e}. Do not act on TideTrade input until this clears.\n")
        sys.exit(EXIT_REFUSED)
    except (urllib.error.URLError, TimeoutError) as e:
        sys.stderr.write(f"TideTrade could not be reached: {e}\n")
        sys.exit(1)
