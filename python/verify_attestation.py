#!/usr/bin/env python3
"""Verify the signature TideTrade puts on every JSON answer.

Every data answer carries X-TideTrade-Attestation: a compact JWS (EdDSA,
Ed25519) whose payload names the rule, the run time, the candle, the day's
ledger hash and the SHA-256 of the exact bytes served. The public key is at
https://tidetrade.app/.well-known/jwks.json. Keep the header beside the body
and you can prove later what the rule said and that the bytes have not
changed.

    pip install requests cryptography
    python verify_attestation.py                      # fetches the snapshot and verifies it
    python verify_attestation.py body.json header.txt # verifies a saved answer

Decision support, not financial advice.
"""
import base64
import hashlib
import json
import sys

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

SITE = "https://tidetrade.app"


def b64url(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def verify_attestation(body: bytes, header: str, jwks_url: str = f"{SITE}/.well-known/jwks.json") -> dict:
    """Return the attestation payload, or raise ValueError saying why it fails."""
    if not header:
        raise ValueError("no X-TideTrade-Attestation header")
    h, p, s = header.split(".")
    head = json.loads(b64url(h))
    keys = requests.get(jwks_url, timeout=30).json()["keys"]
    jwk = next((k for k in keys if k.get("kid") == head.get("kid")), None)
    if jwk is None:
        raise ValueError(f"no key {head.get('kid')} in the JWKS")
    try:
        Ed25519PublicKey.from_public_bytes(b64url(jwk["x"])).verify(b64url(s), f"{h}.{p}".encode())
    except InvalidSignature as e:
        raise ValueError("the signature does not verify") from e
    payload = json.loads(b64url(p))
    if payload["body"]["sha256"] != hashlib.sha256(body).hexdigest():
        raise ValueError("the body does not match the attested hash")
    return payload


def main(argv: list[str]) -> int:
    if len(argv) == 3:
        body = open(argv[1], "rb").read()
        header = open(argv[2]).read().strip()
    else:
        r = requests.get(f"{SITE}/api/v1/snapshot", params={"symbols": "btc,eth,sol"}, headers={"accept": "application/json"}, timeout=30)
        r.raise_for_status()
        body, header = r.content, r.headers.get("X-TideTrade-Attestation", "")
    try:
        payload = verify_attestation(body, header)
    except ValueError as e:
        print(f"do not trust: {e}")
        return 2
    print("signed by TideTrade, bytes unchanged")
    print(f"  rule {payload['rule']}  candle {payload['candle']}  run {payload['asOf']}")
    print(f"  ledger {payload['ledger']['day']} sha256 {payload['ledger']['sha256'][:16]}…  path {payload['sub']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
