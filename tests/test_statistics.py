import warnings

import numpy as np
import pandas as pd
import pytest
from statsmodels.stats.multitest import multipletests
from statsmodels.tsa.stattools import adfuller, coint

from quantlab_pairs.config import Config, StatsConfig
from quantlab_pairs.data.synthetic import ar1, rw, synthetic_market
from quantlab_pairs.statistics import PairTest, adf_p, adjust_family, fit_pair, half_life, ols, rank_and_select, run_formation

D = pd.Timestamp("2024-01-01")
C = StatsConfig()


def fit(ly, lx):
    adf = {"Y": (adf_p(ly), adf_p(np.diff(ly))), "X": (adf_p(lx), adf_p(np.diff(lx)))}
    return fit_pair(D, "Y", "X", ly, lx, adf, C)


@pytest.fixture(scope="module")
def pair():
    rng = np.random.default_rng(11)
    w = 6 + rw(rng, 504, 0.013)
    return 0.3 + 1.2 * w + ar1(rng, 504, 0.85, 0.02), w


def test_matches_statsmodels(pair):
    ly, lx = pair
    t = fit(ly, lx)
    stat, p, crit = coint(ly, lx, trend="c", method="aeg", autolag="aic")
    assert (t.eg_stat, t.p_raw, t.eg_crit_5pct) == (stat, p, crit[1])
    assert t.adf_level_p_y == adfuller(ly, regression="c", autolag="AIC")[1]
    b, a = np.polyfit(lx, ly, 1)
    assert t.beta == pytest.approx(b) and t.alpha == pytest.approx(a)
    e = ly - t.alpha - t.beta * lx
    assert t.spread_std == pytest.approx(e.std(ddof=1)) and abs(t.spread_mean) < 1e-10
    assert t.p_raw != pytest.approx(adfuller(e)[1])  # not the ordinary residual ADF p-value
    phi = ols(e[1:], e[:-1])[1]
    assert half_life(e) == (phi, pytest.approx(-np.log(2) / np.log(phi)))


def test_multiplicity_uses_the_whole_family_with_failures_at_one():
    ps = [0.0001, 0.001, 0.02, 0.5]
    ts = [PairTest(D, f"A{i}", f"B{i}", p_raw=p, p_for_adjustment=p) for i, p in enumerate(ps)]
    bad = [PairTest(D, f"C{i}", f"D{i}", p_raw=1e-9, p_for_adjustment=1.0, reasons=["beta_out_of_range"]) for i in range(6)]
    adjust_family(ts + bad, 0.05)
    want = multipletests(ps + [1.0] * 6, alpha=0.05, method="fdr_by")[1]
    assert [t.p_adjusted for t in ts + bad] == pytest.approx(list(want))
    assert all(t.family_size == 10 for t in ts) and not any(t.qualified for t in bad)
    alone = [PairTest(D, "A", "B", p_raw=0.001, p_for_adjustment=0.001)]
    adjust_family(alone, 0.05)
    assert alone[0].p_adjusted < ts[1].p_adjusted


def test_rejects_degenerate_inputs(pair):
    ly, lx = pair
    assert "duplicate_or_near_collinear" in fit(lx + 1, lx).reasons
    assert "beta_out_of_range" in fit(6 * lx + (ly - 1.2 * lx), lx).reasons
    assert "beta_out_of_range" in fit(-1.0 * lx + (ly - 1.2 * lx), lx).reasons
    bad = lx.copy()
    bad[5] = np.nan
    t = fit_pair(D, "Y", "X", ly, bad, {}, C)
    assert t.reasons == ["nonfinite_input"] and t.p_for_adjustment == 1
    flat = fit_pair(D, "Y", "X", np.ones(504), lx, {}, C)
    assert flat.reasons == ["no_price_variation"]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        fit(lx * 1.0 + 1e-9 * np.arange(504), lx)


def test_ranking_disjoint_and_sector_caps():
    def q(y, x, p, d=0.1, liq=1.0, s="S"):
        return PairTest(D, y, x, p_adjusted=p, beta_drift=d, min_leg_turnover=liq, sector=s, qualified=True)
    ts = [q("A", "B", 0.01, 0.2), q("C", "D", 0.01, 0.1), q("A", "E", 0.001), q("F", "G", 0.02, liq=5), q("H", "I", 0.02, liq=9),
          q("J", "K", 0.03, s="T")]
    sel = rank_and_select(ts, C)
    assert [t.key for t in sel] == ["A|E", "C|D", "J|K"]
    assert ts[0].reasons == ["not_selected:security_already_used"] and ts[4].reasons == ["not_selected:sector_limit"]
    assert ts[4].rank < ts[3].rank
    many = [q(f"A{i}", f"B{i}", 0.01, s=f"S{i}") for i in range(8)]
    assert len(rank_and_select(many, C)) == 5 and many[7].reasons == ["not_selected:portfolio_full"]


def test_known_structures_across_many_draws():
    """Rates, not single outcomes: a statistical test is allowed to be wrong sometimes."""
    hit = false = 0
    for s in range(40):
        rng = np.random.default_rng(1000 + s)
        w = 6 + rw(rng, 504, 0.013)
        hit += coint(w + ar1(rng, 504, 0.85, 0.02), w, trend="c", autolag="aic")[1] < 0.01
        false += coint(6 + rw(rng, 504, 0.013), w, trend="c", autolag="aic")[1] < 0.01
    assert hit >= 34 and false <= 4


def test_formation_on_synthetic_market_keeps_full_records():
    m = synthetic_market()
    f = run_formation(m, 755, Config(mode="synthetic_demo"))
    assert len(f.tests) == 24 and all(t.y < t.x for t in f.tests)
    assert all(t.reasons or t.selected for t in f.tests)
    names = [s for t in f.selected for s in (t.y, t.x)]
    assert len(names) == len(set(names)) and len(f.selected) <= 5
    assert all(2 <= t.half_life <= 30 and t.beta_drift <= 0.3 and t.p_adjusted <= 0.05 for t in f.selected)
