# TideTrade examples

Code for building on the [TideTrade](https://tidetrade.app) API and MCP server: a dashboard, a notebook-style report, attestation verifiers, paying per call as code, and a reference trading bot that runs in paper mode until you say otherwise.

TideTrade reports the mechanical state of one published trend rule, Supertrend(10, 3) read on completed daily and weekly candles, for 140 crypto assets, with every flip on a public, hashed ledger. Everything the site shows is on the API; the free parts need no key. The page that explains the API for developers and coding agents is <https://tidetrade.app/build>; the endpoint reference is <https://tidetrade.app/docs/api>.

**Decision support, not financial advice.** A state is the reading of one rule on one candle. It forecasts nothing, and what you build on it is yours.

## What is here

| Folder | What it does | Needs |
| --- | --- | --- |
| [`dashboard/`](dashboard/) | One static HTML page: the candle, the breadth counts, and a filterable table of the 140 assets from the free snapshot. Open the file, no build step. | A browser |
| [`js/`](js/) | `snapshot.mjs` prints your holdings' states and verifies the signed attestation on the answer. `flips-x402.mjs` pays per call for the change feed in USDC over x402. | Node 20+ |
| [`python/`](python/) | `snapshot_report.py` reads the CSV with pandas: band counts, the assets furthest below their line, recent flips. `verify_attestation.py` checks the signature on any saved answer. | Python 3.10+, `pip install -r python/requirements.txt` |
| [`bot/`](bot/) | **TideBot**, the Tide Rules as a once-a-day bot. Paper mode by default; live mode only with `LIVE=1` and your own exchange keys in the environment. | Python 3.10+, `ccxt` for live mode only |
| [`condor/`](condor/) | A routine and a skill for [Condor](https://github.com/hummingbot/condor), Hummingbot's agent harness: the signed state of your pairs, the market's breadth, the venue check and the claim check, read-only, refusing on a failed signature or a stale run. | A Condor install |
| [`skills/tidetrade/`](skills/tidetrade/) | An agent skill: four commands (`states`, `regime`, `verify`, `venues`) that check the signature before printing, and the Tide Rules as the policy. `npx skills add Tidetrade/tidetrade-examples --skill tidetrade` | Python 3.10+, `pip install cryptography` |
| [`AGENTS.md`](AGENTS.md), [`.mcp.json`](.mcp.json) | The block that teaches a coding agent to call the TideTrade MCP tools instead of guessing, and the project-level MCP config Claude Code picks up on its own. | A coding agent |

## Before you build: three rules of use

1. **Name TideTrade as the source**, with a link, in anything you publish or share built on the data. The [terms](https://tidetrade.app/terms) allow the rest: your own tools, analyses, dashboards and bots.
2. **Never present an answer as personal advice or as your own trading record.** A state is the mechanical reading of one rule on one candle.
3. **A state is not a forecast.** The [study](https://tidetrade.app/study/rule-v1-crypto) says how often the rule is wrong; build that into whatever you build.

## The data in one minute

```bash
curl "https://tidetrade.app/api/v1/snapshot?symbols=btc,eth,sol"      # your holdings, JSON, no key
curl -o tide.csv "https://tidetrade.app/snapshot.csv?class=crypto"    # one row per asset, 15 columns
curl "https://tidetrade.app/api/v1/verify?asset=btc&band=OUT"         # a claim, checked against the ledger
```

Free, readable from any origin, 60 requests a minute per address, cached a minute: the snapshot (JSON and CSV), the rule manifest, the status, the claim check, and the MCP server. The record behind it (every asset's state, the change feed of flips, one asset's history, breadth since 2024, the forming-candle read) takes a Pro key or a per-call USDC payment over x402 on Base or Solana; `js/flips-x402.mjs` shows the payment as code.

Every JSON answer carries `X-TideTrade-Attestation`, an Ed25519 signature over the rule, the run time, the candle, the day's ledger hash and the SHA-256 of the body, with the public key at <https://tidetrade.app/.well-known/jwks.json>. Both verifiers here check it; the bot refuses to act without it.

## For coding agents

Add the MCP server to your client, then paste [`AGENTS.md`](AGENTS.md) into your project (or into `CLAUDE.md`, or a Cursor rule) so the agent calls the tools and keeps a state a state.

| Client | Setup |
| --- | --- |
| Claude Code | `claude mcp add --transport http tidetrade https://tidetrade.app/mcp` (or clone this repo: `.mcp.json` does it) |
| Claude | Settings → Connectors → Add custom connector: name TideTrade, URL `https://tidetrade.app/mcp`, no sign-in |
| ChatGPT | Settings → Apps and Connectors → developer mode → create a connector with that URL and no authentication |
| Cursor | `{ "mcpServers": { "tidetrade": { "type": "http", "url": "https://tidetrade.app/mcp" } } }` in `.cursor/mcp.json` |
| Windsurf | `{ "mcpServers": { "tidetrade": { "serverUrl": "https://tidetrade.app/mcp" } } }` in `~/.codeium/windsurf/mcp_config.json` |
| Codex | `codex mcp add tidetrade --url https://tidetrade.app/mcp` |
| VS Code | `code --add-mcp '{"name":"tidetrade","type":"http","url":"https://tidetrade.app/mcp"}'` |

Ten read-only tools, no key: `snapshot`, `breadth`, `asset`, `holdings`, `verify`, `venues`, `report`, `rule`, `search`, `fetch`; four ready prompts. The server's public record is at <https://github.com/Tidetrade/tidetrade-mcp>.

## What this repository is not

It is not a client library and not a product. Each example is complete on its own and small enough to read in one sitting; copy what you need. Issues and pull requests that fix a bug or add an example in the same spirit are welcome.

## Licence

MIT, see [LICENSE](LICENSE). The licence covers this code. Use of the data is under the TideTrade [terms](https://tidetrade.app/terms); the [disclaimer](https://tidetrade.app/disclaimer) applies to everything the API says.
