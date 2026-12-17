# Pump.fun 6H Paper Sprint — Reserve Strength Breadth

Deterministic native-SOL strategy for the Pump.fun 6H Paper Sprint (Dec 17). Implements a **reserve-strength small scout plus larger core** approach: selective entries based on quote reserve depth and buyer quality, small scout positions to build round-trip breadth, larger core positions for deeper markets, and mechanical fee-aware exits with peak-equity drawdown brakes.

**3-word angle:** `reserve strength breadth`  
**Saturated cluster avoided:** `momentum flow sniper`

## Strategy Summary

- **Market filters**: native SOL quote mint only; fee sanity `2*(protocol_bps+creator_bps)+20 ≤ 500`; minimum buyers & buyer-diversity checks; skip thin/stale/concentrated markets.
- **Entry tiers**: scout (≤30% budget, ≥10 SOL reserve) for breadth; core (≤70% budget, ≥50 SOL reserve) for conviction.
- **Exits**: take-profit (30%), stop-loss (15%), trailing (10%), stale (30 batches), max-hold (120 batches); tightened under soft drawdown brake.
- **Drawdown brakes**: soft at 10% peak equity (tighten exits, pause scouts), hard at 18% (liquidate all, block new entries).
- **Sizing**: per-order cap at 50 bps of real quote reserve (stricter than protocol 100 bps); integer lamports; deterministic client IDs.
- **Guardrail targets**: ≥24 qualifying mints (buffer above 20), max 5 concurrent positions, max 16 orders/batch, positive net PnL after fees.

## Competition

[![make.fun](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/katsumitasachiko-afk/pump-sprint-20261217/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123/katsumitasachiko-afk/pump-sprint-20261217/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123)

## License

MIT — see [LICENSE](LICENSE).