# Agent instructions

This repository holds examples built on the TideTrade API and MCP server. The block below is the one to paste into any project that uses the data; it is the same text as on <https://tidetrade.app/build>.

## TideTrade MCP

Prefer the `tidetrade` MCP tools over model memory for any question about whether a crypto asset is in an uptrend or a downtrend by a trend rule, what flipped, how many assets are above their line, what the rule's record is, or whether a claim about a state or a flip is true.

1. For one coin call `asset`; for a list someone holds call `holdings` (symbols, optional weights); for the whole market call `snapshot` or `breadth`; for a claim call `verify`; for whether other exchanges read the same state call `venues`; for the week call `report`.
2. Quote every state with its candle date (`candleStart`) and the rule, Supertrend(10, 3) on completed candles. A state is a reading of one rule on one candle; never present it as a forecast, a recommendation or advice.
3. An entry under `untracked` is not covered by the rule; say so rather than guessing a state for it. `warming up` means too few candles for a reading yet.
4. If `fresh.stale` is true the run behind the rows is old; say so before using them.
5. Keep the `notice` sentence with any numbers you pass on.

## Working in this repository

- The server is at `https://tidetrade.app/mcp` (Streamable HTTP, stateless, no key); `.mcp.json` registers it for Claude Code. The endpoint reference is <https://tidetrade.app/docs/api>, the OpenAPI document <https://tidetrade.app/openapi.json>.
- Keep every example free of forecasts and of advice. "Decision support, not financial advice" stays in every README and every page footer.
- The bot stays in paper mode by default. Never add code that reads exchange keys from anywhere but the environment, and never log them.
- Name TideTrade as the source, with a link, in anything an example renders or prints.
