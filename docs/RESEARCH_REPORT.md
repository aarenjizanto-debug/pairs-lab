# Research report

Evaluated 24 December 2026.

## Real data: inconclusive

**No pair qualified, so nothing was traded. The result is ₹0.00, neither a profit nor a loss.**

| | |
|---|---|
| Mode | Historical with assumptions |
| Data | 12 large NSE stocks, 24 Dec 2018 to 23 Dec 2026, 1,968 sessions |
| Final test | 15 Dec 2025 to 23 Dec 2026, 252 sessions, first use of these dates in this log |
| Pair tests | 1,518: 66 pairs at each of 23 formation dates |
| Raw p at or below 0.05 | about 10% |
| Passed after correction | 0 |
| Lowest raw p | 0.00106 (SUNPHARMA and TCS, Sep 2024); a lone survivor needs about 0.00016 |

Some pairs looked related on some dates, but the strongest did not stand out from what testing 66 pairs can produce by chance. The four lowest p-values were recomputed directly from the provider's file and agreed closely.

In development, nine of ten variants also made no trades. The 756-session formation variant made two trades and lost ₹235.41. No setting was changed as a result.

This does not show that pairs trading fails in India. The stock list is short and was chosen today, and the statistical bar is strict.

**Documented borrowing:** the same data was refused, as intended. It lacks dated listings, eligibility, sectors, borrow terms, collateral and early fee rules.

## Synthetic demo: software check only

These companies are fictional and the relationships were planted, so this profit says nothing about markets.

| Final test, 252 sessions | |
|---|---|
| Gross | +₹52,039.43 |
| Costs | ₹15,480.16 |
| Net | +₹36,559.27 (+3.66%) |
| Net with doubled costs, full rerun | +₹20,933.67 |
| Round trips | 15 across 4 pairs |

## First demo trade, reconciled

Long 174 FXEKTA and short 488 FXFERRO, 25 Jan to 1 Feb 2024.

| | |
|---|---|
| FXEKTA: 174 x (710.38 - 674.53) | +₹6,237.90 |
| FXFERRO: 488 x (170.64 - 172.62) | -₹966.24 |
| Gross | +₹5,271.66 |
| Spread and slippage | -₹204.24 |
| Fees on four fills | -₹612.72 |
| Borrowing, seven nights | -₹127.75 |
| **Net** | **+₹4,326.95** |

## What would make the real test stronger

Several years of NSE bhavcopy files with dated index membership, sectors and corporate actions would remove the survivorship problem and widen the universe. Dated lending records would allow documented mode. The final-test dates above are now used, so any new design needs later dates for independent evidence.
