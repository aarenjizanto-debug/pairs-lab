# Pairs Lab by QuantLab India

**[Open the free website](https://aarenjizanto-debug.github.io/pairs-lab/)**. It runs this same engine in your browser, with no account and no uploads.

![Skyline of pair tests, with one tower crossing the luck line](site/share.png)

A research tool that asks one question: **did the portfolio make money after every cost on data excluded from strategy design?** "No" and "nothing qualified" are valid answers.

It is a historical simulation. It has no broker connection, no order routing and no login (`LIVE_TRADING_DISABLED = True`).

## Running it on the owner's Mac

You need Python 3.12 or newer (`python3 --version`). Tested on macOS with Python 3.13. Open Terminal in this folder, then run:

```bash
python3 -m venv .venv
```
```bash
.venv/bin/python -m pip install -r requirements.lock
```

## Four commands

| What | Command |
|---|---|
| Offline demo, fictional stocks (about 40 seconds) | `.venv/bin/python -m quantlab_pairs demo` |
| Real NSE data, 12 stocks | `.venv/bin/python -m quantlab_pairs run --source yahoo` |
| Real NSE data, 48 stocks (about a minute) | `.venv/bin/python -m quantlab_pairs run --source yahoo50 --no-sensitivity --workers 8` |
| Dashboard | `.venv/bin/python -m streamlit run quantlab_pairs/ui/dashboard.py` |
| All tests, in parallel (about a minute) | `./run_tests.sh` |

The dashboard opens at http://localhost:8501. It listens on this computer only.

The first real run downloads prices for personal research through `yfinance`. Later runs reuse that snapshot until a newer session completes. `run` without `--source` tries real data and, if none is usable, runs the separate offline demo and says so.

## Other commands

| What | Command |
|---|---|
| Your own files | `... run --source bundle --path my_folder` |
| NSE bhavcopy files, legacy and UDiFF, `.csv` or `.zip` | `... run --source bhavcopy --path bhav_folder --tables tables_folder` |
| Require documented borrowing | `... run --source bundle --path my_folder --mode strict` |
| Change settings | `... run --config config/default.json --capital 500000` |
| Test pairs across sectors (exploratory) | `... run --all-pairs` |
| Past runs, and a tamper check of the log | `... history` and `... verify-log` |

Start your own files from `templates/sample_bundle`. Every column is described in [docs/DATA_DICTIONARY.md](docs/DATA_DICTIONARY.md).

## The three modes

- **Historical with documented borrowing** (`--mode strict`): needs dated listings, eligibility, sectors, corporate actions, borrow terms, collateral and fee rules. If anything is missing it stops and lists what. It never falls back to assumptions.
- **Historical with assumptions**: real prices, with proxies for fees, slippage and borrowing. Every proxy is listed on screen and in exports.
- **Synthetic demo**: fictional stocks with relationships planted on purpose. A profit here only shows that the software works.

## Where results go

`research_log/runs/<run id>/` holds `report.html` (opens offline), `run.json`, a `csv/` folder and checksums. `research_log/experiments.jsonl` records every run and variant. **Do not delete `research_log`**: it is how the tool knows which dates have already been tested. Any different run that touches those dates is marked "reused test period - exploratory".

Data and results stay on this computer and are excluded from version control.

## The website

`site/` is a static site, so it can be hosted free anywhere. After changing the engine or a page, run `.venv/bin/python build_site.py`. It needs the 48-stock run named in `site_config.json` and its data snapshot. Stock names and descriptions are in `site_stocks.py`. Use `build_site.py --pages` to rebuild only the pages, for example after changing the address in `site_config.json`. `streamlit_app.py` starts a restricted version of the dashboard for a server, if you ever need one.

## Copyright

Copyright © 2026 Aaren Jizanto (QuantLab India). All rights reserved.

The [website](https://aarenjizanto-debug.github.io/pairs-lab/) is free to use. The code is here to read, but you may not copy, change, host or share it without written permission. See [LICENSE](LICENSE). Third-party parts keep their own licences, listed in [NOTICE.md](NOTICE.md).

This is a study tool, not investment advice. It is not affiliated with NSE, Zerodha, Yahoo or any company named in the data.

## Read more

[Methodology](docs/METHODOLOGY.md) | [Data dictionary](docs/DATA_DICTIONARY.md) | [Limitations](docs/LIMITATIONS.md) | [Research report](docs/RESEARCH_REPORT.md)
