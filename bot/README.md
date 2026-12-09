# TideBot: the Tide Rules as a once-a-day bot

A reference bot, about 250 lines of Python, that reads the free TideTrade snapshot for the coins you name, verifies the signature on the answer, applies the [Tide Rules](https://tidetrade.app/rules) mechanically, and books the orders. It starts in **paper mode** and stays there until you set `LIVE=1`.

**Decision support, not financial advice.** The rule is published and its record is public; whether to run money on it, and how much, is yours to decide. Most of the rule's round trips in the [study](https://tidetrade.app/study/rule-v1-crypto) lost money and the return came from the few that ran; a bot that follows the rule inherits both.

## Run it in paper mode

```bash
pip install -r requirements.txt
cp config.example.json config.json       # edit the symbols and the amount the bot governs
python3 tidebot.py --dry-run             # decide and print, change nothing
python3 tidebot.py                       # book the orders against state/portfolio.json
```

Every decision is one JSON line in `state/decisions.jsonl`, with the candle date, the rule version, the ledger hash of the answer it acted on, and the rule it applied in words. Run it again on the same candle and it does nothing: the bot acts on each completed candle once.

From cron, once a day after 08:45 UTC, so the eleven Yahoo-fed assets have been read too:

```cron
45 8 * * *  cd /path/to/tidetrade-examples/bot && python3 tidebot.py >> state/run.log 2>&1
```

## What it does, in order

1. **Fetches** `https://tidetrade.app/api/v1/snapshot?symbols=…` for the symbols in `config.json`. Free, no key.
2. **Verifies** the `X-TideTrade-Attestation` header: an Ed25519 signature over the rule, the run time, the candle, the day's ledger hash and the SHA-256 of the body, against the public key at `/.well-known/jwks.json`. No header, a bad signature or a changed body: it stops. It also stops if `fresh.stale` is true or the rule id is not the one it encodes.
3. **Decides** with `decide()`, a pure function of the snapshot and what is held:
   - tide out and held → **sell** (hold only what is above its line);
   - tide in and not held → **buy**, if there is room under `max_positions`;
   - slack water → **nothing new**: a held position stays, no new one opens;
   - not tracked, warming up, or an index or commodity (an alpha on TideTrade, not for decisions) → left alone, and said so in the log.
4. **Sizes** each new position at an equal share of the governed `allocation` across the positions it will hold, never more than `max_position_share` of it, never more than the cash at hand. Existing positions are not rebalanced; the Rules do not rebalance.
5. **Books** the orders. Paper mode marks them at the completed candle's close. Live mode sends market orders through [ccxt](https://github.com/ccxt/ccxt) and marks at the exchange's last price.

"Act the next day" is satisfied by when it runs: the daily candle completes at 00:00 UTC and the bot runs later that day. The study measured acting a day after the close; the cron time is yours to choose.

## Live mode

Only when you have watched it in paper mode for as long as you need to.

1. Make an exchange account, or a sub-account, that holds **only** the money this bot governs, with an API key allowed to trade and read balances and **not** allowed to withdraw.
2. `cp .env.example .env`, fill in the keys, and load them into the environment (`set -a; . ./.env; set +a`, or your process manager's secrets). `.env` is gitignored. The keys go to the ccxt client and nowhere else; TideTrade is read-only and never sees them.
3. `pip install ccxt`, set `"exchange"` in `config.json` to a ccxt exchange id (`kraken`, `coinbase`, `binance`, …) and `"quote"` to the currency your markets are quoted in there (`USD`, `USDT`, `EUR`).
4. `LIVE=1 python3 tidebot.py --dry-run` first: it reads the real balances and prints what it would do. Then without `--dry-run`.

In live mode what is "held" is what the exchange account holds, not what the state file says. The bot sells the whole free balance of an asset that is tide out and buys with a market order; it never uses margin, never borrows, never sets leverage. Minimum order sizes, fees and dust are the exchange's rules, not the Tide Rules; an order below the exchange minimum fails and is logged.

## What it will not do for you

- It will not forecast. A state is the mechanical reading of one rule on one completed candle.
- It will not tune anything. There is no parameter to optimise: the bot is the rule, which is what the study tested. Changing the rule makes it a different bot with no record.
- It will not stop a loss within the day. The rule reads completed candles; the study's worst falls are on the study page.
- It will not keep your keys. They are in your environment, read at start, and passed to the exchange client.

## Files

| File | What |
| --- | --- |
| `tidebot.py` | The bot: fetch, verify, decide, book, log |
| `config.example.json` | Symbols, the governed amount, caps, exchange, file paths |
| `.env.example` | The three environment variables live mode reads |
| `state/` | Created on first run: `portfolio.json`, `decisions.jsonl`; gitignored |

Source of the data: [TideTrade](https://tidetrade.app). Automated use is at your own risk under the [terms](https://tidetrade.app/terms).
