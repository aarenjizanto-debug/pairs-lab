"""Personal-research fallback feed via yfinance. Read-only, daily bars, no credentials.

Supplies: split-adjusted OHLCV, dividends, splits. Does NOT supply: traded value, historical index
membership, listing dates, sector history, borrowing, margin, fees or payment dates."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .adjustments import reconstruct_raw_units, tick_match
from .calendar import CALENDAR_NAME, latest_completed_session, regular_sessions
from .model import MarketData, build_market_data

WATCHLIST = ("HDFCBANK", "ICICIBANK", "AXISBANK", "SBIN", "TCS", "INFY", "WIPRO", "HCLTECH",
             "SUNPHARMA", "CIPLA", "DRREDDY", "LUPIN")
# Large, long-listed NSE names chosen by sector before any of them was tested. Current names, so survivorship applies.
LARGE = WATCHLIST + (
    "KOTAKBANK", "INDUSINDBK", "BANKBARODA", "PNB", "BAJFINANCE", "BAJAJFINSV", "TECHM", "DIVISLAB", "MARUTI", "M&M",
    "BAJAJ-AUTO", "EICHERMOT", "HEROMOTOCO", "HINDUNILVR", "ITC", "NESTLEIND", "BRITANNIA", "DABUR", "TATASTEEL", "JSWSTEEL",
    "HINDALCO", "SAIL", "RELIANCE", "ONGC", "BPCL", "IOC", "GAIL", "NTPC", "POWERGRID", "TATAPOWER", "ULTRACEMCO", "SHREECEM",
    "AMBUJACEM", "ACC", "TITAN", "ASIANPAINT", "PIDILITIND", "LT", "BHARTIARTL")
SETS = {"yahoo": WATCHLIST, "yahoo50": LARGE}

# A split and a bonus on one ex-date, where the provider lists only the split. Accepted only because the tick-grid check
# passes with the combined ratio and fails without it.
COMBINED_RATIOS = {("BAJFINANCE", "2025-06-16"): 10.0,  # 1:2 split and 4:1 bonus
                   ("BAJAJFINSV", "2022-09-13"): 10.0}  # 1:5 split and 1:1 bonus
# Spin-offs the provider neither lists nor adjusts for. The engine quarantines the signal on the date.
SPIN_OFFS = {"HINDUNILVR": "2025-12-05"}  # Kwality Wall's (India)
TICK_CHANGE = pd.Timestamp("2024-06-10")  # NSE moved cheaper stocks to a Rs 0.01 tick
HISTORY_GRID_MIN = 0.97


def fetch_snapshot(root: Path, symbols=WATCHLIST, years: int = 8, end: pd.Timestamp | None = None,
                   progress=lambda *_: None, prefix: str = "yahoo") -> Path:
    """Download once into a new immutable folder. Failures are logged and never filled."""
    import yfinance as yf

    end = end or latest_completed_session()
    start = end - pd.DateOffset(years=years)
    (root / "yf_tz").mkdir(parents=True, exist_ok=True)
    yf.set_tz_cache_location(str(root / "yf_tz"))
    frames, failures = [], {}
    for i, s in enumerate(symbols):
        progress(i / len(symbols), f"Downloading {s}")
        err = "no rows returned"
        for attempt in range(3):
            try:
                d = yf.download(f"{s}.NS", start=start, end=end + pd.Timedelta(days=1), auto_adjust=False, actions=True,
                                progress=False, threads=False, multi_level_index=False, timeout=20)
                if len(d):
                    d = d.reset_index().rename(columns={"Date": "session"})
                    d.insert(0, "provider_symbol", f"{s}.NS")
                    frames.append(d)
                    err = ""
                    break
            except Exception as e:  # provider/network errors are data-quality events here
                err = f"{type(e).__name__}: {e}"[:200]
            time.sleep(1 + attempt)
        if err:
            failures[s] = err
    if not frames:
        raise RuntimeError(f"No data downloaded. Failures: {failures}")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = root / "raw" / f"{prefix}_{end:%Y%m%d}_{stamp}"
    out.mkdir(parents=True)
    pd.concat(frames, ignore_index=True).to_parquet(out / "provider_rows.parquet")
    (out / "manifest.json").write_text(json.dumps({
        "provider": "Yahoo Finance via yfinance", "requested": list(symbols), "failures": failures,
        "start": str(start.date()), "end": str(end.date()), "retrieved_at_utc": stamp,
        "options": {"auto_adjust": False, "actions": True}}, indent=2))
    for p in out.iterdir():
        p.chmod(0o444)
    return out


def latest_snapshot(root: Path, prefix: str = "yahoo") -> Path | None:
    snaps = sorted((root / "raw").glob(f"{prefix}_*")) if (root / "raw").exists() else []
    return snaps[-1] if snaps else None


def load_snapshot(folder: Path) -> MarketData:
    man = json.loads((folder / "manifest.json").read_text())
    rows = pd.read_parquet(folder / "provider_rows.parquet")
    issues = [{"session": pd.NaT, "security_id": s, "issue": "download_failed", "detail": e,
               "action": "security_absent"} for s, e in man["failures"].items()]
    prices, actions, evidence = [], [], {}
    for psym, g in rows.groupby("provider_symbol"):
        sid = psym.removesuffix(".NS")
        g = g.assign(session=pd.to_datetime(g.session).dt.tz_localize(None).dt.normalize()).set_index("session").sort_index()
        px = g[["Open", "High", "Low", "Close", "Volume"]].set_axis(["open", "high", "low", "close", "volume"], axis=1)
        px = px.dropna(subset=["close"])
        sp = g["Stock Splits"].fillna(0)
        sp = sp[sp > 0].map(lambda r: _clean_ratio(float(r)))
        sp = pd.Series({e: COMBINED_RATIOS.get((sid, str(e.date())), r) for e, r in sp.items()}, dtype=float)
        raw, ev, ok = reconstruct_raw_units(px.astype(float), sp)
        old = raw.close[(raw.index < TICK_CHANGE) & (raw.volume > 0)]
        if len(old) and tick_match(old.to_numpy()) < HISTORY_GRID_MIN:
            ok = False  # typically history rewritten for a spin-off or rights issue that is not listed as an action
            ev.append({"ex_date": "whole history", "tick_grid_match": round(tick_match(old.to_numpy()), 4),
                       "conclusion": "AMBIGUOUS adjustment; traded prices cannot be rebuilt; security quarantined"})
        dv = g["Dividends"].fillna(0)
        dv = dv[dv > 0]
        adj = (g["Adj Close"] / g["Close"]).dropna()
        for ex, amt in dv.items():  # does the dividend share the price series' units?
            prev = adj.index[adj.index < ex]
            if not len(prev) or ex not in adj.index:
                continue
            implied = (1 - adj[prev[-1]] / adj[ex]) * g.Close[prev[-1]]
            if abs(implied - amt) > max(0.02, 0.05 * amt):
                ok = False
                ev.append({"ex_date": str(ex.date()), "dividend": float(amt), "implied": float(implied),
                           "conclusion": "AMBIGUOUS dividend units; security quarantined"})
        evidence[sid] = ev
        if not ok:
            issues.append({"session": px.index[0], "security_id": sid, "issue": "ambiguous_adjustment",
                           "detail": json.dumps(ev), "action": "security_quarantined"})
            continue
        prices.append(raw.reset_index().assign(security_id=sid, symbol=sid))
        actions += [(sid, "split", e, pd.NaT, r, np.nan, e) for e, r in sp.items()]
        actions += [(sid, "dividend", e, pd.NaT, np.nan, round(float(a) * raw.unit_factor.get(e, 1.0), 4), e)
                    for e, a in dv.items()]
        if sid in SPIN_OFFS:
            e = pd.Timestamp(SPIN_OFFS[sid])
            actions.append((sid, "spin_off", e, pd.NaT, np.nan, np.nan, e))
    if not prices:
        raise ValueError("Every downloaded security was quarantined")
    act = pd.DataFrame(actions, columns=["security_id", "action_type", "ex_date", "pay_date", "ratio", "amount", "known_at"])
    meta = {"provider": man["provider"], "snapshot_time_utc": man["retrieved_at_utc"], "synthetic": False,
            "price_basis": "raw share units rebuilt from split-adjusted provider data; each split verified by price "
                           "continuity and the Rs 0.05 tick grid, each dividend by the Adj Close step",
            "split_evidence": evidence, "calendar": CALENDAR_NAME, "files": [folder.name], "current_watchlist": True,
            "requested": man["requested"], "failures": man["failures"]}
    cal = regular_sessions(man["start"], man["end"])
    return build_market_data(pd.concat(prices, ignore_index=True), {"actions": act}, meta, calendar=cal, extra_issues=issues)


def _clean_ratio(r: float) -> float:
    from fractions import Fraction
    return float(Fraction(r).limit_denominator(100))
