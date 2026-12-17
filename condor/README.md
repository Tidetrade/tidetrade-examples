# TideTrade for Condor

A routine and a skill for [Condor](https://github.com/hummingbot/condor), Hummingbot's
harness for trading agents. They give an agent, or you in the chat, the signed daily
trend state of TideTrade's 140 crypto assets: one published rule, Supertrend(10, 3) on
completed daily candles, every flip on a public, hashed ledger.

**Read-only.** Nothing here places an order, calls the Hummingbot API or needs a key.
What an agent does with a state still goes through its own risk gate and your
confirmation. Start any strategy built on it in paper mode.

**Decision support, not financial advice.** A state is the mechanical reading of one
rule on one completed candle. It forecasts nothing.

## Install

From the root of your Condor checkout:

```bash
mkdir -p .condor/agents/_shared/routines .condor/agents/_shared/skills
curl -o .condor/agents/_shared/routines/tidetrade.py https://raw.githubusercontent.com/Tidetrade/tidetrade-examples/main/condor/tidetrade.py
curl --create-dirs -o .condor/agents/_shared/skills/tidetrade_regime/SKILL.md https://raw.githubusercontent.com/Tidetrade/tidetrade-examples/main/condor/skills/tidetrade_regime/SKILL.md
```

`_shared` makes both visible to the chat and every agent. To give them to one agent
only, put the routine in that agent's `routines/` folder and the skill in its
`skills/` folder instead. Condor picks up new files without a restart. Read the
routine before you install it, as you would any code that runs in your bot.

The routine uses `aiohttp`, `cryptography` and `pydantic`, which Condor already
installs.

**Tested** on 17 December 2026 against Condor `main` at
[`2d8f563`](https://github.com/hummingbot/condor/commit/2d8f563) (26 November 2026):
Condor's own routine discovery loads it as a shared routine, its `ReportBuilder`
saves the report, and `SkillStore` lists the skill for the Directional Trader agent.
Condor changes often; if a later version breaks it, an issue here is welcome.

## The routine: `tidetrade`

One routine with a `mode` field, in the Market Data category:

| `mode` | Config | Returns |
|---|---|---|
| `holdings` (default) | `symbols`: base assets, comma-separated (`BTC,ETH,SOL`) | one row per symbol: state, direction, room to the line in ATR and percent, close, line, last flip and days since; symbols the rule does not cover, named |
| `market` | none | breadth and the Core 30 in the summary; the candle's flips and the ten assets furthest above and below their line |
| `breadth` | `days` (1 to 90), `tier` (`all` or `core`) | tide in, slack water and tide out per daily candle |
| `venues` | `asset`, or blank for the market | whether Binance and HyperLiquid read the same direction as the ledger |
| `verify` | `asset` and one of `band` (IN, SLACK, OUT), `direction` (UP, DOWN), `flip` (in, out, any); optional `candle` | the verdict, confirmed or refuted, with the recorded row |

From the chat or an agent:

```python
manage_routines(action="run", name="tidetrade", config={"mode": "holdings", "symbols": "BTC,ETH,SOL"})
manage_routines(action="run", name="tidetrade", config={"mode": "verify", "asset": "btc", "flip": "out", "candle": "2026-10-29"})
```

Each run returns a table and a text whose last lines name the candle, the rule and
its version, the ledger hash and the signature that was checked, then the notice. Put
those lines in the journal of any decision that used them, so a replay shows what the
agent read. Each run also saves a report.

### What it checks

- **The signature.** Every data answer from TideTrade carries `X-TideTrade-Attestation`,
  an Ed25519 signature over the rule, the candle, the day's ledger hash and the SHA-256
  of the body. The routine verifies it against <https://tidetrade.app/.well-known/jwks.json>
  and hashes the bytes it received.
- **Freshness.** If the daily run behind the answer is stale, it does not use it.
- **The unsigned parts.** `breadth` and `venues` come from TideTrade's MCP tools, whose
  answers are not signed; the routine also reads the signed snapshot of the same candle
  and refuses if the two disagree.

A failed check returns one line beginning `refused` and no rows. An agent should treat
that tick as having no TideTrade input.

### How often it calls

The rule is daily; the run finishes a few minutes after 00:05 UTC. The routine keeps
each answer until 00:10 UTC or for an hour, whichever comes first, so an agent that
ticks every few seconds does not re-fetch the same candle.

## The skill: `tidetrade_regime`

A playbook that tells an agent when to run the routine (before starting, resizing or
reviewing a directional controller; when asked about a trend state, a flip, breadth or a
claim), how to read the answer, and the one policy TideTrade publishes for its states:
the [Tide Rules](https://tidetrade.app/rules), long or cash, no shorting, no leverage.
It says what not to do as plainly: a tide-out state is not a short signal, a venue
difference is not an arbitrage, and a state is never a forecast.

## Privacy

Requests carry `utm_source=condor` and a `TideTrade-Condor` user agent so TideTrade can
count how often the routine is used: the path and the tag, nothing else. See the
[privacy notice](https://tidetrade.app/privacy).

## More

- The recipe for TideTrade and Hummingbot's MCP server in one session: <https://tidetrade.app/build/hummingbot>
- The rule, versioned: <https://tidetrade.app/rules/v1>
- The study, including how often the rule is wrong: <https://tidetrade.app/study/rule-v1-crypto>
- The API: <https://tidetrade.app/docs/api>
