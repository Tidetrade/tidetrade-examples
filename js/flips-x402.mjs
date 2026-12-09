#!/usr/bin/env node
// Pay per call for the change feed: every flip and correction recorded after
// a moment, settled in USDC over x402 on Base. No account, no key from
// TideTrade; the payment is the credential.
//
//   npm install                                   # @x402/fetch @x402/evm viem
//   X402_KEY=0x… node flips-x402.mjs 2026-12-01   # flips since that day
//
// X402_KEY is the private key of a wallet OF YOUR OWN that holds a little
// USDC on Base (eip155:8453). Make one for this purpose; never reuse a key
// you use for anything else. The feed costs $0.003 a call; once a day is
// enough, so a bot spends about a dollar a year.
//
// Prices, networks and receiving addresses: https://tidetrade.app/agents
// Decision support, not financial advice.
import { wrapFetchWithPaymentFromConfig, decodePaymentResponseHeader } from '@x402/fetch';
import { ExactEvmScheme } from '@x402/evm/exact/client';
import { privateKeyToAccount } from 'viem/accounts';

const SITE = 'https://tidetrade.app';
if (!process.env.X402_KEY) { console.error('Set X402_KEY to the private key of a funded Base wallet of your own.'); process.exit(1); }
const since = process.argv[2] ?? new Date(Date.now() - 7 * 86_400_000).toISOString().slice(0, 10);

const account = privateKeyToAccount(process.env.X402_KEY);
const paidFetch = wrapFetchWithPaymentFromConfig(fetch, { schemes: [{ network: 'eip155:8453', client: new ExactEvmScheme(account) }] });

const res = await paidFetch(`${SITE}/api/v1/flips?since=${encodeURIComponent(since)}`, { headers: { accept: 'application/json' } });
const receipt = res.headers.get('payment-response');
console.log(`HTTP ${res.status}; ${receipt ? 'paid and settled' : 'not paid'}`);
if (receipt) { try { const r = decodePaymentResponseHeader(receipt); console.log(`settlement: ${r.transaction ?? JSON.stringify(r).slice(0, 120)}`); } catch { /* the raw header is enough */ } }
if (!res.ok) { console.error(await res.text()); process.exit(2); }

const feed = await res.json();
console.log(`${feed.flips?.length ?? 0} records since ${since}; cursor for next time: ${feed.cursor ?? 'none'}`);
for (const f of feed.flips ?? []) console.log(`${f.candleStart}  ${String(f.symbol ?? f.assetId).padEnd(7)} ${f.kind ?? 'flip'} ${f.toDir === 'UP' ? '▲ tide in' : f.toDir === 'DOWN' ? '▼ tide out' : ''}${f.late ? '  (late)' : ''}`);
console.log(`\nKeep the X-TideTrade-Attestation header with the body if you want to prove later what this said: ${res.headers.get('x-tidetrade-attestation')?.slice(0, 32)}…`);
