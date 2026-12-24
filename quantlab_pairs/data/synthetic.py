"""Deterministic offline market with fictional tickers. It is built to contain tradeable structure,
so a profit here demonstrates the software, never a market edge."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .model import MarketData, build_market_data

N_SESSIONS = 2079  # 504 formation + 21 development blocks of 63 + 252 holdout


def ar1(rng, n, phi, sd):
    e = rng.normal(0, sd * np.sqrt(1 - phi**2), n)
    x = np.empty(n)
    x[0] = rng.normal(0, sd)
    for i in range(1, n):
        x[i] = phi * x[i - 1] + e[i]
    return x


def rw(rng, n, vol):
    return np.cumsum(rng.normal(0, vol, n))


def log_paths(rng: np.random.Generator, n: int) -> dict[str, tuple[str, np.ndarray]]:
    """ticker -> (sector, log price path before corporate actions)."""
    out: dict[str, tuple[str, np.ndarray]] = {}
    lv = np.log

    def coin(sector, y, x, beta, phi, sd, py, px, vol=0.013):
        w = rw(rng, n, vol)
        out[x] = (sector, lv(px) + w)
        out[y] = (sector, lv(py) + beta * w + ar1(rng, n, phi, sd))

    coin("Fictional Foods", "FXAMLA", "FXBAJRA", 1.0, 0.85, 0.022, 420, 610)
    common = rw(rng, n, 0.010)  # correlated returns, separate stochastic trends: not cointegrated
    out["FXCHAI"] = ("Fictional Foods", lv(300) + common + rw(rng, n, 0.007))
    out["FXDOSA"] = ("Fictional Foods", lv(800) + common + rw(rng, n, 0.007))
    coin("Fictional Metals", "FXEKTA", "FXFERRO", 0.8, 0.88, 0.024, 950, 240)
    w = rw(rng, n, 0.012)  # a relationship that breaks permanently 60% of the way through
    k = int(n * 0.6)
    dev = ar1(rng, n, 0.85, 0.02)
    dev[k:] += rw(rng, n - k, 0.012)
    out["FXGALAX"] = ("Fictional Metals", lv(500) + w + dev)
    out["FXHIRA"] = ("Fictional Metals", lv(350) + w)
    for t, p in (("FXINDIGO", 700), ("FXJUTE", 260), ("FXKESAR", 1200), ("FXLOTUS", 540)):
        out[t] = ("Fictional Textiles", lv(p) + rw(rng, n, 0.013))
    coin("Fictional Power", "FXMEGH", "FXNADI", 1.3, 0.82, 0.026, 380, 460, vol=0.010)
    coin("Fictional Power", "FXOJAS", "FXPAVAN", 0.9, 0.86, 0.022, 640, 520)
    return out


def generate_prices(seed: int = 7, n: int = N_SESSIONS) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
    rng = np.random.default_rng(seed)
    sessions = pd.bdate_range("2017-01-02", periods=n)
    paths = log_paths(rng, n)
    actions, frames, sectors = [], [], []
    for j, (tick, (sector, lp)) in enumerate(paths.items()):
        close = np.exp(lp)
        # log_paths is the total-return level; carve dividends and one bonus issue out of the raw price.
        unit = np.ones(n)
        for d in range(180 + 7 * j, n, 252):
            amt = round(close[d] * unit[d] * 0.012, 2)
            actions.append((tick, "dividend", sessions[d], sessions[min(d + 15, n - 1)], np.nan, amt, sessions[d - 10]))
            unit[d:] *= 1 - amt / (close[d] * unit[d])
        if tick == "FXBAJRA":
            d = n // 2
            actions.append((tick, "bonus", sessions[d], pd.NaT, 2.0, np.nan, sessions[d - 15]))
            unit[d:] /= 2
        raw = close * unit
        ret = np.diff(lp, prepend=lp[0])
        prev = raw * np.exp(-ret)
        opn = prev * np.exp(0.35 * ret + rng.normal(0, 0.0025, n))
        hi = np.maximum(opn, raw) * np.exp(np.abs(rng.normal(0, 0.004, n)))
        lo = np.minimum(opn, raw) * np.exp(-np.abs(rng.normal(0, 0.004, n)))
        to = np.exp(rng.normal(np.log(9e8), 0.35, n))
        df = pd.DataFrame({"session": sessions, "security_id": tick, "symbol": tick, "open": opn.round(2),
                           "close": raw.round(2), "volume": np.round(to / raw)})
        df["high"] = np.maximum(hi.round(2), df[["open", "close"]].max(axis=1))
        df["low"] = np.minimum(lo.round(2), df[["open", "close"]].min(axis=1))
        df["turnover_inr"] = (df.close * df.volume).round(2)
        frames.append(df)
        sectors.append((tick, sector, sessions[0], pd.NaT, sessions[0]))
    tables = {
        "actions": pd.DataFrame(actions, columns=["security_id", "action_type", "ex_date", "pay_date", "ratio",
                                                  "amount", "known_at"]),
        "sectors": pd.DataFrame(sectors, columns=["security_id", "sector", "effective_from", "effective_to", "known_at"]),
        "listings": pd.DataFrame([(t, sessions[0], pd.NaT, np.nan, sessions[0]) for t in paths],
                                 columns=["security_id", "listed_from", "delisted_on", "settlement_price", "known_at"]),
    }
    return pd.concat(frames, ignore_index=True), tables


def synthetic_market(seed: int = 7, n: int = N_SESSIONS) -> MarketData:
    prices, tables = generate_prices(seed, n)
    meta = {"provider": f"built-in deterministic generator (seed {seed})", "synthetic": True, "seed": seed,
            "price_basis": "raw fictional prices", "calendar": "fictional weekday calendar"}
    return build_market_data(prices, tables, meta)
