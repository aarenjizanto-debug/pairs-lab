import math
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quantlab_pairs.config import Config
from quantlab_pairs.data.model import build_market_data
from quantlab_pairs.engine import Block, simulate
from quantlab_pairs.statistics import Formation, PairTest
from quantlab_pairs.universe import Universe

SD = 0.02


@pytest.fixture(autouse=True)
def isolated_dirs(tmp_path, monkeypatch):
    """No test may touch the real research log or data cache."""
    monkeypatch.setenv("QUANTLAB_PAIRS_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("QUANTLAB_PAIRS_CACHE", str(tmp_path / "cache"))


def market(z, x=None, opens=None, tables=None, start="2024-01-01", base_y=500.0, base_x=500.0, edit=None, extra=None):
    """Two stocks, A (Y) and B (X), whose closes put the model z-score exactly on the path `z`."""
    n = len(z)
    days = pd.bdate_range(start, periods=n)
    cx = np.full(n, base_x) if x is None else np.asarray(x, float)
    cy = base_y * (cx / base_x) * np.exp(np.asarray(z, float) * SD)
    rows = []
    for sid, c in {"A": cy, "B": cx, **(extra or {})}.items():
        c = np.asarray(c, float)
        o = c.copy()
        for (s, i), v in (opens or {}).items():
            if s == sid:
                o[i] = v
        rows.append(pd.DataFrame({"session": days, "security_id": sid, "symbol": sid, "open": o, "high": np.maximum(o, c) * (1.001 + 1e-6 * np.arange(n)),
                                  "low": np.minimum(o, c) * 0.999, "close": c, "volume": 1e7 + np.arange(n)}))
    df = pd.concat(rows, ignore_index=True)
    if edit:
        df = edit(df)
    return build_market_data(df, tables, {"synthetic": True})


def model(cutoff, y="A", x="B", beta=1.0, base_y=500.0, base_x=500.0, sector="", rank=1):
    return PairTest(cutoff, y, x, n_obs=504, alpha=math.log(base_y) - beta * math.log(base_x), beta=beta, spread_mean=0.0,
                    spread_std=SD, p_raw=1e-6, p_adjusted=1e-5, family_size=1, half_life=5, beta_drift=0.01, sector=sector,
                    qualified=True, selected=True, rank=rank)


def stub(data, models=None):
    def provider(c):
        when = data.sessions[c]
        ms = models(when) if models else [model(when)]
        sec = {s: m.sector for m in ms for s in (m.y, m.x)}
        u = Universe(when, sorted(sec), sec, {s: 1e9 for s in sec}, [], "stub", [(m.y, m.x) for m in ms])
        return Formation(c, when, u, ms, ms)
    return provider


def free(**kw):
    """Config with every friction off unless a test turns it on."""
    cost = {"fee_proxy_bps": 0.0, "half_spread_bps": 0.0, "slippage_bps": 0.0, "borrow_annual_rate": 0.0, **kw.pop("cost", {})}
    return Config().with_(mode="synthetic_demo", cost=cost, **kw)


def run(data, cfg=None, cutoff=1, end=None, models=None, **kw):
    end = len(data.sessions) - 1 if end is None else end
    return simulate(data, cfg or free(), [Block(1, cutoff, cutoff + 1, end)], "holdout", stub(data, models), **kw)


os.environ.setdefault("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")
