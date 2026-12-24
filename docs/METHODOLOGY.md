# Methodology

Defaults live in `config/default.json`. All are experimental assumptions fixed before the final test.

## Dates

- Up to eight years of daily NSE sessions. The last 252 are sealed. Development blocks (fit on 504 sessions, trade the next 63) end immediately before the seal.
- Development code receives a physically truncated copy of the data. The full copy is released only after a lock file records the rules, costs, data hash, code hash and cutoff dates.
- The final test is four 63-session blocks. The policy is fixed; estimates are refitted on schedule from sessions that have already elapsed.
- At least 1,008 sessions are needed. Shorter histories run as exploratory, with no final test.

## Choosing pairs

1. Take stocks listed and eligible on that date, with 504 valid sessions and median traded value of at least ₹10 crore over 60 sessions. Keep the 100 most liquid.
2. Pair stocks in the same dated sector. With no sector history, test every pair and record that.
3. Y is the lower stable ID, X the higher. The reverse direction is never tried.
4. Check each log series is consistent with I(1) using ADF. This is a diagnostic with low power, not proof.
5. Fit `log(Y) = alpha + beta x log(X) + e` and run the Engle-Granger test (`coint`, constant, AIC lags). The null is no cointegration.
6. Correct across the whole family with Benjamini-Yekutieli at 5%. Screened or failed pairs count as p = 1. This handles many pairs on one date; it cannot undo repeated experimentation.
7. Require beta 0.2 to 5, half-life 2 to 30 sessions, positive half-window betas and hedge drift of at most 30%.
8. Rank by adjusted p, drift, liquidity, then ID. Take up to five pairs with no shared stock, at most two per sector.

## Trading

- z uses the alpha, beta, mean and standard deviation frozen at formation. Enter on a fresh crossing of 2, exit at 0.5, stop at 3.5, leave after 20 held sessions, then wait five complete sessions.
- Decide at the close, fill at the next open. Shares are sized from the decision close.
- Each block liquidates at its final open, ordered at the penultimate close.
- Exit priority: forced (drawdown, recall, expiry, delisting, breach), block end, stop, time, convergence.

## Risk and accounting

- 20% of equity per pair. Limits at entry: gross 100%, net 25%, stock 15%, sector 40%, order 0.5% of 20-session turnover.
- **Added default:** sizing leaves 2% headroom under each limit, so an ordinary open gap does not void an order.
- **Added default:** every later breach is logged, and a forced exit follows once it exceeds the limit by 5% of the limit.
- A 5% closing drawdown liquidates and stops trading for the rest of that evaluation.
- Short proceeds are locked, and 100% of marked short value is reserved as collateral. Neither adds to equity.
- Every session, the change in equity must equal gross P&L minus slippage, fees and borrowing within half a paisa, or the run stops.

## Costs

- Execution: 2 bp half-spread plus 3 bp slippage, inside the fill price and never charged again.
- Fees: 15 bp of turnover per fill, standing in for the whole fee bill. `"fee_model": "schedule"` uses the dated itemised schedule from April 2023 and the proxy before that.
- Borrowing: 8% a year on marked short value for every calendar night. Documented mode uses dated per-share fees instead.

### Fee schedule sources

| Item | Rate | From | Source |
|---|---|---|---|
| NSE transaction | 0.00325% | 1 Apr 2023 | [Bulletin](https://zerodha.com/marketintel/bulletin/347967/revision-in-transaction-charges-and-stt-from-1st-april-2023) |
| NSE transaction | 0.00322% | 1 Apr 2024 | [Bulletin](https://zerodha.com/marketintel/bulletin/373933/revision-in-nse-transaction-charges-from-april-1-2024) |
| NSE transaction | 0.00297% | 1 Oct 2024 | [Bulletin](https://zerodha.com/marketintel/bulletin/391488/revision-in-transactions-charges-from-1st-october-2024) |
| NSE transaction | 0.00307% | 1 Mar 2026, **inferred** | [Charges page](https://zerodha.com/charges/) for the rate; NSE circular FA73061 for the date |
| STT, SEBI fee, stamp duty, GST | 0.1%, ₹10 a crore, 0.015% on buys, 18% | start date not stated | [Charges page](https://zerodha.com/charges/) |
| Depository | ₹13 plus GST per stock per selling day | earlier start not verified | [Bulletin](https://zerodha.com/marketintel/bulletin/391488/revision-in-transactions-charges-from-1st-october-2024) |

The schedule describes one illustrative account type. Check your own tariff.

## Prices

Yahoo back-adjusts for splits. The importer rebuilds the share prices of the time and accepts a split only if the price is continuous across it and rebuilt closes sit on NSE's ₹0.05 tick grid. Dividends must match the provider's own adjustment step. Anything ambiguous is quarantined.

The signal is a forward total-return index. Fills and marks use raw prices, so dividends are never counted twice.
