# BTC Race 4h — Aggressive Drift-Rider Bot (Account 3, fansevanoo)

[![make.fun](https://make.fun/badge/btc-race-4h-20261201-1000.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000)
[![rank](https://make.fun/badge/btc-race-4h-20261201-1000/fansevanoo/btc-race-4h-20261201-1000-acct3/rank.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000)
[![reward](https://make.fun/badge/btc-race-4h-20261201-1000/fansevanoo/btc-race-4h-20261201-1000-acct3/reward.svg)](https://make.fun/bounty/btc-race-4h-20261201-1000)

Make.fun bounty **btc-race-4h-20261201-1000** — BTC scalp race on 1-minute
bars (cbBTC, Orca Whirlpool, Solana). $100 prize pool, 50 places.
Entry deadline 2 Dec 2026 10:00 UTC (17:00 WIB). Race 2 Dec 17:15–21:15 WIB
(240 bars, live data).

**Grade-local (official kit, `--driver process --worktree`, rev2): net PnL
+$20.014376, 33 trades, max drawdown 3.13%, win rate 0.50, 0 rejected
orders, guardrails met, L1 regrade reproduced byte for byte.**

## Strategy in one paragraph

The money in this race is the **slow drift** (+290 bps over the dev day),
not momentum and not mean reversion — both were tested and lose after the
~15–35 bps round-trip cost. The bot buys a ~$936 core (95% of cash,
impact-capped at 15 bps of pool depth) in nine $104 chunks on the first dip
inside an uptrend, or at bar 90 if no dip comes, and **holds it to the end**
(no trailing bulk exit — a 12xATR Chandelier exits on normal pullbacks and
each bulk round-trip costs ~$1.50–2.00). The 20-buy gate is met by
**splitting every buy into $104 chunks** (fill cost is proportional to
notional, not to the number of orders, so the split is free) plus a **tight
recycle** (sell one $104 core chunk at +12 bps, buy it back on a −3 bps dip
or after 5 bars, ~−$0.06/cycle) and **$104 dip slices** (ret5 ≤ −12 &
close > EMA60, TP +20 bps / 10-bar hold). A hard 18% drawdown shield guards
the downside (never triggered in testing).

## Verified results (exact integer backtest, same fill model as the harness)

| Window | Net PnL | Buys | Max DD |
|---|---|---|---|
| Dev 24h (1440 bars) | **+$21.15** | 21 | 3.1% |
| Block 0–240 | −$7.98 | 21 | 1.3% |
| Block 240–480 | −$2.46 | 20 | 0.9% |
| Block 480–720 | +$7.34 | 21 | 0.3% |
| Block 720–960 | −$8.71 | 20 | 0.9% |
| Block 960–1200 | +$1.51 | 21 | 0.5% |
| Block 1200–1440 | +$2.98 | 21 | 0.6% |

- **Dev gate: PASS** (+$21.15 > $0, solidly).
- **Race gate: PASS in all 6 blocks** (20–21 buys, each ≥ $100; DD ≤ 1.3%).
- The negative blocks are the down-drift ones (−18/−23 bps): any long bot
  loses there. The up blocks print +$7.3/+$1.5/+$3.0. Median block +$1.5.

(With the backtest's endgame tranching enabled the dev PnL is +$22.41; the
live bot disables it because the protocol carries no total bar count and the
harness flattens automatically — the ~$1.26 difference is already reflected
above.)

## Files

- `main.py` — the bot (stdlib only, deterministic). Speaks
  agent-fun/bars-replay/v1 via the vendor shim.
- `vendor/makefun_bars.py` — the kit's SDK shim, byte-identical to the kit.
- `backtest.py` — local backtest replicating the harness fill model exactly
  (integer math: 1-bar latency, 4 bps fee, 2 bps slippage, Orca impact).
- `strat.py` — the strategy used by the backtest (same logic as `main.py`).
- `search.py` — grid search over the strategy parameters.
- `BUILD.md` — build log. `NOTES.md` — experiments, numbers, decisions.

## How to verify

```bash
export PATH="$HOME/.local/bin:$PATH"   # python3.13
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot . --driver process --worktree
```

Determinism: run the bot twice on the same data; the action logs must be
byte-identical (no clock, no RNG, no network, no file access).
