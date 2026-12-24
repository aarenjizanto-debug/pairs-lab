"""Undo provider split adjustment, but only where the provider's basis can be verified."""
from __future__ import annotations

import numpy as np
import pandas as pd

GRID_MIN_MATCH = 0.95


def tick_match(prices: np.ndarray) -> float:
    """Share of prices on a Rs 0.05 grid - traded NSE prices sat on it for these names before
    the 2024 tick changes; back-adjusted prices generally do not."""
    x = np.asarray(prices, float)
    x = x[np.isfinite(x)] / 0.05
    return float((np.abs(x - np.round(x)) < 0.03).mean()) if len(x) else 0.0


def reconstruct_raw_units(df: pd.DataFrame, splits: pd.Series) -> tuple[pd.DataFrame, list[dict], bool]:
    """df: open/high/low/close/volume on provider basis, indexed by session.
    splits: ratio by ex-date. Returns (raw-unit frame + `unit_factor`, evidence, verified)."""
    out = df.copy()
    factor = pd.Series(1.0, index=df.index)
    evidence, ok_all = [], True
    for ex, ratio in splits.sort_index(ascending=False).items():
        prior, after = df.index[df.index < ex], df.index[df.index >= ex]
        if ratio <= 0 or ratio == 1 or not len(prior) or not len(after):
            continue
        jump = float(np.log(df.close[after[0]] / df.close[prior[-1]]))
        trial = factor.copy()
        trial[prior] *= ratio
        w = prior[-60:]
        grid = tick_match((df.close[w] * trial[w]).to_numpy())
        lr = float(np.log(ratio))
        if abs(jump) < 0.5 * abs(lr) and grid >= GRID_MIN_MATCH:
            basis, factor = "provider series already split-adjusted; raw units rebuilt", trial
        elif abs(jump + lr) < 0.5 * abs(lr) and tick_match((df.close[w] * factor[w]).to_numpy()) >= GRID_MIN_MATCH:
            basis = "provider series unadjusted at this event; left unchanged"
        else:
            basis, ok_all = "AMBIGUOUS split basis; security quarantined", False
        evidence.append({"ex_date": str(pd.Timestamp(ex).date()), "ratio": float(ratio), "log_jump": round(jump, 5),
                         "tick_grid_match": round(grid, 4), "conclusion": basis})
    for c in ("open", "high", "low", "close"):
        out[c] = (df[c] * factor).round(2)  # provider float noise; exchange prices have at most 2 dp
    out["volume"] = (df["volume"] / factor).round(0)
    out["unit_factor"] = factor
    return out, evidence, ok_all
