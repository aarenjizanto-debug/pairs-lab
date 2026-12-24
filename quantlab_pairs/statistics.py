"""Formation-window statistics: I(1) diagnostics, Engle-Granger, multiplicity, selection."""
from __future__ import annotations

import math
import warnings
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd
from statsmodels.stats.multitest import multipletests
from statsmodels.tsa.stattools import adfuller, coint

from .config import Config, StatsConfig
from .data.model import MarketData
from .universe import Universe, select_universe

NAN = float("nan")


@dataclass
class PairTest:
    cutoff: pd.Timestamp
    y: str
    x: str
    n_obs: int = 0
    return_corr: float = NAN
    adf_level_p_y: float = NAN
    adf_diff_p_y: float = NAN
    adf_level_p_x: float = NAN
    adf_diff_p_x: float = NAN
    alpha: float = NAN
    beta: float = NAN
    spread_mean: float = NAN
    spread_std: float = NAN
    eg_stat: float = NAN
    eg_crit_5pct: float = NAN
    p_raw: float = NAN
    p_for_adjustment: float = 1.0
    p_adjusted: float = NAN
    family_size: int = 0
    ar_phi: float = NAN
    half_life: float = NAN
    beta_first_half: float = NAN
    beta_second_half: float = NAN
    beta_drift: float = NAN
    min_leg_turnover: float = NAN
    sector: str = ""
    reasons: list[str] = field(default_factory=list)
    qualified: bool = False
    rank: int | None = None
    selected: bool = False

    @property
    def key(self) -> str:
        return f"{self.y}|{self.x}"

    def row(self) -> dict:
        d = asdict(self)
        d["reasons"] = "; ".join(self.reasons)
        d["pair"] = self.key
        return d


@dataclass
class Formation:
    cutoff_idx: int
    cutoff: pd.Timestamp
    universe: Universe
    tests: list[PairTest]
    selected: list[PairTest]

    def funnel(self) -> dict:
        t = self.tests
        return {"cutoff": self.cutoff, "eligible_names": len(self.universe.members), "candidate_pairs": len(t),
                "passed_pretests": sum(np.isfinite(x.p_raw) and x.p_for_adjustment == x.p_raw for x in t),
                "raw_p_below_5pct": sum(x.p_raw <= 0.05 for x in t),
                "adjusted_p_pass": sum(x.p_adjusted <= 0.05 for x in t),
                "qualified": sum(x.qualified for x in t), "selected": len(self.selected)}


def ols(y: np.ndarray, x: np.ndarray) -> tuple[float, float]:
    A = np.column_stack([np.ones(len(x)), x])
    coef, _, rank, _ = np.linalg.lstsq(A, y, rcond=None)
    return (float(coef[0]), float(coef[1])) if rank == 2 else (NAN, NAN)


def adf_p(series: np.ndarray) -> float:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return float(adfuller(series, regression="c", autolag="AIC")[1])
    except (ValueError, np.linalg.LinAlgError):
        return NAN


def half_life(resid: np.ndarray) -> tuple[float, float]:
    _, phi = ols(resid[1:], resid[:-1])
    return phi, (-math.log(2) / math.log(phi) if 0 < phi < 1 else NAN)


def fit_pair(cutoff, y: str, x: str, ly: np.ndarray, lx: np.ndarray, adf: dict[str, tuple[float, float]],
             c: StatsConfig) -> PairTest:
    t = PairTest(cutoff, y, x, n_obs=len(ly))
    if not (np.isfinite(ly).all() and np.isfinite(lx).all()):
        t.reasons.append("nonfinite_input")
        return t
    ry, rx = np.diff(ly), np.diff(lx)
    if ry.std() == 0 or rx.std() == 0:
        t.reasons.append("no_price_variation")
        return t
    t.return_corr = float(np.corrcoef(ry, rx)[0, 1])  # context only, never a selection rule
    if t.return_corr >= c.duplicate_corr:
        t.reasons.append("duplicate_or_near_collinear")
        return t
    t.adf_level_p_y, t.adf_diff_p_y = adf[y]
    t.adf_level_p_x, t.adf_diff_p_x = adf[x]
    for who, lp, dp in (("Y", *adf[y]), ("X", *adf[x])):
        if not lp >= c.adf_level_min_p:
            t.reasons.append(f"{who}_level_looks_stationary")
        if not dp < c.adf_diff_max_p:
            t.reasons.append(f"{who}_difference_not_stationary")
    t.alpha, t.beta = ols(ly, lx)
    if not (math.isfinite(t.alpha) and math.isfinite(t.beta)):
        t.reasons.append("unstable_fit")
        return t
    e = ly - t.alpha - t.beta * lx
    t.spread_mean, t.spread_std = float(e.mean()), float(e.std(ddof=1))
    if not c.beta_min <= t.beta <= c.beta_max:
        t.reasons.append("beta_out_of_range")
    if not t.spread_std >= c.min_spread_std:
        t.reasons.append("negligible_spread_variance")
        return t
    screened = bool(t.reasons)
    try:
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            stat, p, crit = coint(ly, lx, trend="c", method="aeg", autolag="aic")
        if any("collinear" in str(m.message).lower() for m in w):
            t.reasons.append("duplicate_or_near_collinear")
            screened = True
        t.eg_stat, t.p_raw, t.eg_crit_5pct = float(stat), float(p), float(crit[1])
    except (ValueError, np.linalg.LinAlgError) as err:
        t.reasons.append(f"cointegration_test_failed:{type(err).__name__}")
        screened = True
    if not (math.isfinite(t.eg_stat) and math.isfinite(t.p_raw)):
        t.reasons.append("nonfinite_test_output")
        screened = True
    t.p_for_adjustment = 1.0 if screened else t.p_raw
    t.ar_phi, t.half_life = half_life(e)
    if not c.half_life_min <= t.half_life <= c.half_life_max:
        t.reasons.append("half_life_out_of_range")
    h = len(ly) // 2
    _, t.beta_first_half = ols(ly[:h], lx[:h])
    _, t.beta_second_half = ols(ly[h:], lx[h:])
    t.beta_drift = abs(t.beta_first_half - t.beta_second_half) / abs(t.beta) if t.beta else NAN
    if not (t.beta_first_half > 0 and t.beta_second_half > 0):
        t.reasons.append("half_window_beta_not_positive")
    if not t.beta_drift <= c.max_beta_drift:
        t.reasons.append("hedge_ratio_unstable")
    return t


def adjust_family(tests: list[PairTest], alpha: float) -> None:
    """Benjamini-Yekutieli over the whole candidate family, screened pairs included at p = 1."""
    if not tests:
        return
    adj = multipletests([t.p_for_adjustment for t in tests], alpha=alpha, method="fdr_by")[1]
    for t, p in zip(tests, adj):
        t.p_adjusted, t.family_size = float(p), len(tests)
        if not p <= alpha:
            t.reasons.append("adjusted_p_above_alpha")
        t.qualified = not t.reasons


def rank_and_select(tests: list[PairTest], c: StatsConfig) -> list[PairTest]:
    q = sorted((t for t in tests if t.qualified),
               key=lambda t: (t.p_adjusted, t.beta_drift, -t.min_leg_turnover, t.y, t.x))
    used: set[str] = set()
    per_sector: dict[str, int] = {}
    out: list[PairTest] = []
    for i, t in enumerate(q, 1):
        t.rank = i
        if len(out) >= c.max_pairs:
            t.reasons.append("not_selected:portfolio_full")
        elif t.y in used or t.x in used:
            t.reasons.append("not_selected:security_already_used")
        elif t.sector and per_sector.get(t.sector, 0) >= c.max_pairs_per_sector:
            t.reasons.append("not_selected:sector_limit")
        else:
            t.selected = True
            used |= {t.y, t.x}
            if t.sector:
                per_sector[t.sector] = per_sector.get(t.sector, 0) + 1
            out.append(t)
    return out


def run_formation(data: MarketData, cutoff_idx: int, cfg: Config) -> Formation:
    """Everything a cutoff may decide, from the formation window only."""
    u = select_universe(data, cutoff_idx, cfg)
    lo = cutoff_idx - cfg.protocol.formation + 1
    S = data.signal.iloc[lo:cutoff_idx + 1]
    logs = {s: np.log(S[s].to_numpy(dtype=float)) for s in u.members}
    used = {s for p in u.pairs for s in p}
    adf = {s: (adf_p(logs[s]), adf_p(np.diff(logs[s]))) for s in sorted(used)}
    tests = []
    for y, x in u.pairs:
        t = fit_pair(u.cutoff, y, x, logs[y], logs[x], adf, cfg.stats)
        t.min_leg_turnover = min(u.median_turnover[y], u.median_turnover[x])
        t.sector = u.sector[y] if u.sector[y] and u.sector[y] == u.sector[x] else ""
        tests.append(t)
    adjust_family(tests, cfg.stats.alpha)
    return Formation(cutoff_idx, u.cutoff, u, tests, rank_and_select(tests, cfg.stats))
