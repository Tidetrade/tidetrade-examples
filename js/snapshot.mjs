#!/usr/bin/env node
// Your holdings against their lines, from the free TideTrade snapshot, with
// the signed attestation on the answer verified before anything is printed.
//
//   node snapshot.mjs btc eth sol        # the symbols you hold
//   node snapshot.mjs                    # every crypto asset
//
// Node 20+, no dependencies. Decision support, not financial advice.
import { createHash, createPublicKey, verify } from 'node:crypto';

const SITE = 'https://tidetrade.app';
const symbols = process.argv.slice(2);
// The JSON snapshot carries every class with a class field (the CSV takes ?class=); the alpha indices and commodities are filtered out below.
const url = `${SITE}/api/v1/snapshot${symbols.length ? `?symbols=${encodeURIComponent(symbols.join(','))}` : ''}`;

const res = await fetch(url, { headers: { accept: 'application/json', 'user-agent': 'tidetrade-examples/1.0 (+https://github.com/Tidetrade/tidetrade-examples)' } });
if (!res.ok) { console.error(`HTTP ${res.status} from ${url}`); process.exit(1); }
const body = await res.text();
const header = res.headers.get('x-tidetrade-attestation');

// --- verify the attestation: EdDSA (Ed25519) compact JWS over the body's SHA-256 ---
async function verifyAttestation(body, header) {
  if (!header) return { ok: false, why: 'no X-TideTrade-Attestation header' };
  const [h, p, s] = header.split('.');
  const head = JSON.parse(Buffer.from(h, 'base64url'));
  const { keys } = await (await fetch(`${SITE}/.well-known/jwks.json`)).json();
  const jwk = keys.find((k) => k.kid === head.kid);
  if (!jwk) return { ok: false, why: `no key ${head.kid} in the JWKS` };
  const signed = verify(null, Buffer.from(`${h}.${p}`), createPublicKey({ key: jwk, format: 'jwk' }), Buffer.from(s, 'base64url'));
  if (!signed) return { ok: false, why: 'the signature does not verify' };
  const payload = JSON.parse(Buffer.from(p, 'base64url'));
  const same = payload.body.sha256 === createHash('sha256').update(body).digest('hex');
  return same ? { ok: true, payload } : { ok: false, why: 'the body does not match the attested hash' };
}

const att = await verifyAttestation(body, header);
if (!att.ok) { console.error(`Refusing the answer: ${att.why}.`); process.exit(2); }

const s = JSON.parse(body);
const glyph = { IN: '▲ tide in    ', SLACK: '— slack water', OUT: '▼ tide out   ' };
console.log(`TideTrade snapshot, daily candle ${s.candle}, read ${s.asOf} (rule ${s.rule.id} ${s.rule.version})`);
console.log(`Signed by TideTrade: ledger ${att.payload.ledger.day} ${att.payload.ledger.sha256.slice(0, 16)}…, bytes unchanged.`);
if (s.fresh?.stale) console.log('WARNING: the run behind these rows is stale.');
console.log(`Breadth: ${s.breadth.in} of ${s.breadth.total} tide in, ${s.breadth.slack} slack water, ${s.breadth.out} tide out.\n`);
const rows = s.assets.filter((a) => a.class === 'crypto');
for (const a of rows) {
  const state = a.band ? glyph[a.band] : 'warming up   ';
  const room = a.distancePct == null ? '' : `${a.distancePct.toFixed(1).padStart(6)}% from its line (${a.distanceAtr.toFixed(2)} ATR)`;
  console.log(`${a.symbol.padEnd(7)} ${state}  ${room}  since ${a.flippedOn ?? 'n/a'}`);
}
if (s.untracked?.length) console.log(`\nNot tracked by the rule: ${s.untracked.join(', ')}`);
console.log(`\n${s.notice}`);
