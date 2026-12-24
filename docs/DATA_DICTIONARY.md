# Data dictionary

Working examples of every file are in `templates/sample_bundle`. CSV and Parquet both work. Dates are `YYYY-MM-DD`. `known_at` is when the fact became public; a record is ignored before that date.

## Inputs

**prices** (required): `session, security_id, symbol, open, high, low, close, volume`, optional `turnover_inr`. Prices are unadjusted, in rupees. `security_id` must stay the same through renames.

**bundle.json**: `price_basis` is `raw` or `split_adjusted`. `synthetic` is true or false. `source` is free text. Dividend-adjusted prices are refused.

| Table | Columns | Notes |
|---|---|---|
| symbols | security_id, symbol, effective_from, effective_to | Renames |
| listings | security_id, listed_from, delisted_on, settlement_price, known_at | Add a second row for a delisting, with its own `known_at` |
| sectors | security_id, sector, effective_from, effective_to, known_at | |
| eligibility | security_id, eligible, effective_from, effective_to, known_at | |
| actions | security_id, action_type, ex_date, pay_date, ratio, amount, known_at | `split` and `bonus` use new shares per old share; `dividend` uses ₹ per share |
| tradability | security_id, session, tradable, reason, known_at | Halts |
| borrow | security_id, effective_from, effective_to, available_qty, fee_per_share, expiry, recall_date, early_repayment, known_at, source | Add a new row for a recall notice |
| margin | effective_from, effective_to, collateral_fraction, known_at, source | 1.25 means 125% of short value |

## What each source supplies

| | Prices | Traded value | Actions | Sectors | Listings | Borrowing |
|---|---|---|---|---|---|---|
| Yahoo | split-adjusted, rebuilt | no, close x volume | splits, dividends | no | no | no |
| NSE bhavcopy | raw | yes | no | no | no | no |
| Your bundle | as declared | optional | optional | optional | optional | optional |

An F&O listing or a price file is never treated as evidence that shares could be borrowed.

## Exports

| File | One row per |
|---|---|
| pair_tests | pair at each cutoff: coefficients, statistics, p-values, rank, rejection reasons |
| universe_exclusions | stock left out at a cutoff |
| orders / fills / loans | order, fill (reference price, filled price, each fee) or loan |
| trades | round trip, gross to net |
| daily_ledger | session: cash, locked cash, holdings, P&L parts, drawdown, reconciliation error |
| trade_daily / signals | open trade or selected pair each day |
| fold_metrics / monthly_returns / friction / cost_breakdown | block, month, cost scenario or cost type |
| sensitivity | development variant |
| scanner | pair in the latest snapshot |
| data_issues / events | rejected data, or notable engine event |
| chart_prices | session for charted stocks |
