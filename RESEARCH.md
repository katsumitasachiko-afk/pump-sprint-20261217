# Pump.fun 6H Paper Sprint — Research

## 1. Requirements and gate/guardrails

- **Competition:** `u-bryanphan-pump-fun-6h-paper-sprint-dec-17-87d6f123`, *Pump.fun 6H Paper Sprint (Dec 17): Free Entry, Top 10 Paid*.
- **Entry and close:** the verified entry fee is `$2 free` (`entryFeeUsd` is null); the submission deadline is 2026-12-18 17:10:00 UTC (00:10 WIB on 19 December).
- **Harness:** `pumpfun-replay/v2`; the board ranks qualifying entries by net PnL after fees.
- **Qualification gate:** at least 20 distinct coins must each complete a round trip that nets at least 0.01 SOL; maximum drawdown must be no more than 50%; and net PnL after fees must be positive.
- **Capital and exposure:** start with 10 SOL; no more than 5 open positions; no more than 16 orders per batch; each order may consume at most 100 bps of the real quote reserve, with the strategy using a stricter self-cap of at most 50 bps. Integer lamports, unique increasing deterministic client IDs, and no randomness, wall-clock dependence, or network access are required.
- **Market filters:** use only the native SOL quote mint (`11111111111111111111111111111111`); skip unknown mints, thin/stale/concentrated-buyer markets, and any market whose fee check fails `2 * (protocol_bps + creator_bps) + 20 <= 500`.
- **Risk controls:** use mechanical take-profit, stop-loss, trailing, stale, and max-hold exits; apply a peak-equity drawdown brake well inside 50% (soft near 10%, hard near 18%); size entries so the complete round trip clears fees and the 0.01 SOL minimum.

## 2. Rank and field

The field is **blind**: 410 rival submissions are reported, rival code is withheld, and only rival titles are readable. Therefore no claim can be made about rival implementations, exact orders, or their current ranks. The coordinator counted 364 rival titles by topic, with: momentum 104, flow 57, exits 34, dip 29, guardrail 25, selective 24, confirmed 22, early 22, breadth 21, broad 21, ladder 19, crowd 18, and scalp/pyramid/sniper 17 each.

The title distribution suggests a crowded momentum/flow/sniper cluster and secondary crowding around exits, dip entries, and generic guardrails. The inferred winner pattern is not “fastest momentum”: it is a selective strategy that opens many genuinely qualifying round trips while retaining positive net PnL, controlling peak-to-trough drawdown, and avoiding fee drag. This is an inference from titles and the stated judging criteria, not knowledge of withheld code.

## 3. Rules

The replay protocol is strict: stdin contains newline-delimited JSON. A `hello` message receives no reply, but its capability caps must be captured and obeyed even if they differ from defaults. A `batch` receives exactly one flushed reply of the form `{"type":"reply","seq":<verbatim seq>,"orders":[...]}`; the sequence value is echoed without invention. `done` or EOF exits successfully with no reply. Empty lines, non-JSON lines, and unknown message types receive no reply. Duplicate sequence IDs must not create duplicate work. Any exception during batch handling must still produce exactly one reply for that batch with `orders: []` and the original sequence.

Order and portfolio rules require integer-lamport amounts, deterministic unique increasing client IDs, native-SOL quoting, reserve-aware caps, a maximum of five concurrent positions, and no more than 16 orders per batch. The guardrails are binding: 20 or more distinct qualifying round trips, each with net gain of at least 0.01 SOL; drawdown at most 50%; and positive net PnL after fees. Force_Last must be respected as an input-side ordering/terminal-action constraint when the replay supplies it, rather than inferred from names or timestamps. The event imposes a quota of five entries per day. The competition uses blind rounds followed by a Swiss stage and playoff; only observable protocol/results and supplied rules are used here, not hidden rival data.

## 4. Judge and scoring

The primary ranking metric is **net PnL after fees**. The two explicit strategy criteria are:

1. breadth and drawdown control — 20 or more qualifying round trips while keeping drawdown inside the limit;
2. positive net PnL after fees — each realized trade must clear costs, and the total must remain positive.

Thus, raw trade count is not enough: a coin counts only when its buy/sell pair realizes at least 0.01 SOL net. Conversely, large but isolated profits do not satisfy the breadth requirement. Fee-aware exit logic is part of both criteria because fees convert apparently successful trades into losses or disqualifying sub-0.01 SOL trips.

## 5. Candidate strategies

Scores use 1 (poor) to 5 (strong) for breadth potential, drawdown control, and fee-adjusted profit potential.

| Candidate | Breadth | Drawdown | Fee-aware profit | Principal risk |
|---|---:|---:|---:|---|
| Reserve-strength selective core | 3 | 5 | 4 | Quality filter can produce too few round trips. |
| Small-scout breadth rotation | 5 | 4 | 3 | Fees and churn can erase tiny gross wins. |
| Buyer-diversity confirmation | 4 | 4 | 3 | Confirmation can enter late and reduce the 0.01 SOL clear threshold. |
| Fee-drag exit ladder | 4 | 3 | 5 | Pure exit optimization cannot create breadth or repair weak entries. |
| Reserve-strength small scout plus larger core | 5 | 4 | 4 | More eligible coins means more simultaneous tail and fill risk. |

**3-word angle: reserve strength breadth**

**saturated cluster avoided: momentum flow sniper**

Chosen approach: **reserve-strength small scout plus larger core**, using native-SOL quoting, liquidity/buyer-quality filters, a scout tier to build round-trip breadth, a larger core tier only for stronger reserve setups, and mechanical fee-aware exits. Diversification is capped to preserve drawdown; the strategy seeks at least 24 qualifying mints to retain buffer above the 20-coin gate.

Criterion 1: "breadth plus drawdown" -> deterministic scout rotation, five-position cap, and peak-equity brakes in main.py

Criterion 2: "positive net PnL" -> reserve-scaled sizing and fee-aware mechanical exits in main.py

## Source discipline

This document uses the coordinator-verified competition brief, the protocol behavior verified on the supplied replay template, and observable public competition metadata. Rival code, other repositories, and raw JSON dumps are deliberately excluded from research.
