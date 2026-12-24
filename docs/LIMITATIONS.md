# Limitations

**Data**
- The built-in watchlist was chosen today, so real results carry survivorship bias.
- Yahoo is an unofficial feed with no traded value, dated sectors, listing history, borrowing or dividend payment dates. The sector cap cannot be enforced with it.
- Four sessions had no usable data for any stock (13 Feb 2019, 29 Mar 2019, 20 Jan 2024, 18 Mar 2025). They were removed, not filled. Muhurat sessions are excluded.
- The calendar is `exchange_calendars` XBOM, used for NSE.
- A log price move above 0.35 with no recorded action is quarantined, which could also exclude a genuine crash.

**Short selling and costs**
- Indian cash shorts held overnight need borrowed shares. The default mode assumes they were available at 8% a year. No historical borrow data was found or used.
- NSE's lending page, NSE circular FA73061 and the body of SEBI's January 2024 short-selling circular could not be read during the build. Rules based on them are not independently verified.
- Settlement timing (T+1/T+2) is not modelled in cash. Documented loans are closed out at least five calendar days before expiry.
- Itemised fees are covered only from April 2023, with some start dates unverified.

**Execution**
- Both legs fill completely and together at the official open. The late-leg stress test shows one alternative.
- Drawdown, stops and limits are checked at closes, so losses can exceed them.

**Statistics**
- With 66 pairs and this correction, a lone survivor needs a raw p-value near 0.00016. That is strict, so real but weaker relationships can be missed.
- The bootstrap interval is conditional on observed returns and ignores the search for a model.
- The local log shows what this copy evaluated. It cannot show what anyone saw elsewhere.

**Not tested here**
- Real bhavcopy files (only constructed samples), Windows, Linux, Python 3.12, and universes near 100 names with all pairs, which would be slow.
