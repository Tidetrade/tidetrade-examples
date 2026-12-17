---
name: tidetrade_regime
description: Read TideTrade's signed daily trend state (Supertrend(10, 3) on completed candles, 140 crypto assets) through the tidetrade routine, and keep a state a state.
when_to_use: Before starting, resizing or reviewing a directional controller on a crypto pair; when the user asks whether an asset or the whole market is in an uptrend or a downtrend by a trend rule, what flipped, how many assets are above their line, whether other venues agree, or whether a claim about a state or a flip is true; when a decision journal needs a dated, signed trend input. Not for intraday timing, prices to trade, or assets outside TideTrade's 140 crypto assets.
created: '2026-12-17T00:00:00Z'
source: tidetrade-examples
---

## Seat check

This playbook **reads**. It never places, sizes or cancels an order. Whatever an
agent decides after reading a state goes through that agent's own risk gate and
the user's confirmation, exactly as it would without TideTrade. Start any strategy
built on it in paper mode.

## What TideTrade is

[TideTrade](https://tidetrade.app) reads one published rule, Supertrend(10, 3) on
completed daily candles, for 140 crypto assets, and writes every flip to a public
ledger with a daily SHA-256. Each asset is in one of three states:

| State | Means |
|---|---|
| tide in | close above the line, direction up |
| slack water | within half an ATR of the line: the next candle can go either way |
| tide out | close below the line, direction down |

The `tidetrade` routine signs nothing itself: it checks TideTrade's Ed25519
signature and the body's hash on every answer, and refuses when either fails or
when the daily run is stale.

## Step 1: make sure the routine is there

```python
manage_routines(action="list")
```

If `tidetrade` is not listed, ask the user to copy `condor/tidetrade.py` from
https://github.com/Tidetrade/tidetrade-examples into
`.condor/agents/_shared/routines/`. Do not rewrite it from memory.

## Step 2: the call for the question

| Question | Call |
|---|---|
| States of the pairs this agent trades | `manage_routines(action="run", name="tidetrade", config={"mode": "holdings", "symbols": "BTC,ETH,SOL"})` |
| The whole market: breadth, the Core 30, today's flips, the furthest above and below | `manage_routines(action="run", name="tidetrade", config={"mode": "market"})` |
| How breadth moved over the last N daily candles | `manage_routines(action="run", name="tidetrade", config={"mode": "breadth", "days": 30, "tier": "all"})` |
| Do Binance and HyperLiquid read the same direction as the ledger | `manage_routines(action="run", name="tidetrade", config={"mode": "venues", "asset": "btc"})` (blank asset for the whole market) |
| Is a claim true ("BTC flipped out on 29 Oct") | `manage_routines(action="run", name="tidetrade", config={"mode": "verify", "asset": "btc", "flip": "out", "candle": "2026-10-29"})` |

Symbols are base assets (BTC, not BTC-USDT). `verify` takes `band` (IN, SLACK,
OUT), `direction` (UP, DOWN) or `flip` (in, out, any), and an optional `candle`.

The rule is daily. One read after 00:10 UTC answers the whole day; the routine
keeps its answer until then, so a loop that ticks every few seconds does not
re-fetch.

## Step 3: read the result

- Quote every state with its **candle date** and the rule (`tl-rule-v1` and its
  version). Both are in the result's last lines.
- **Refused** means the input failed a check or the run is stale. Do not act on
  TideTrade input this tick; say why, in the result's words.
- A symbol under **"Not covered by the rule"** has no state. Say so; never
  compute a Supertrend yourself to fill the gap.
- `distance_atr` is the room to the line in ATRs; under 0.5 is slack water.
- `days_since_flip` counts from the candle the state last changed.
- Put the provenance line (candle, rule, ledger hash, signature) in the journal
  entry of any decision that used the reading, so a replay shows what was read.

## Step 4: if the user wants a policy, the Tide Rules

TideTrade publishes one policy for its states, and its study tested only that
one: **long or cash, no shorting, no leverage**, equal weight, acting on the next
candle. The five sentences, from https://tidetrade.app/rules:

1. Hold only what is above its line.
2. When the line flips, act. Do not argue with it.
3. In slack water, do nothing new.
4. Cap any one position.
5. Never borrow to hold a trend.

As a filter on a directional controller this reads: no new long while the pair's
asset is tide out or in slack water; a flip to tide out closes the long on the
next candle. **A tide-out state is not a short signal**: the study never tested
shorts, so do not present one as backed by it.

## What not to do

- Do not call a state a forecast, a recommendation or advice. It is the
  mechanical reading of one rule on one completed candle.
- Do not quote performance beyond what https://tidetrade.app/study/rule-v1-crypto
  says. Most round trips in that study lost money; the return came from the few
  that ran.
- Do not treat a venue disagreement as an arbitrage: a close difference at the
  end of a daily candle is not a spread anyone can take.
- Do not put a TideTrade key, a wallet key or an exchange key into the routine's
  config. It needs none.
- Keep this sentence with any numbers you pass on: *Decision support, not
  financial advice.*
