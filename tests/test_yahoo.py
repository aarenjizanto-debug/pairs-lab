"""Provider quirks are resolved by rule: rebuild when provable, otherwise leave the stock out."""
import json

import numpy as np
import pandas as pd
import pytest

from quantlab_pairs.config import Config
from quantlab_pairs.data import yahoo
from quantlab_pairs.data.calendar import regular_sessions
from quantlab_pairs.sensitivity import FormationCache
from quantlab_pairs.data.synthetic import synthetic_market

DAYS = regular_sessions("2022-01-03", "2022-12-30")


def snapshot(tmp_path, series):
    """series: symbol -> (provider closes, {ex-date: listed split})"""
    out = []
    for s, (c, sp) in series.items():
        out.append(pd.DataFrame({"provider_symbol": f"{s}.NS", "session": DAYS, "Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c,
                                 "Adj Close": c, "Volume": 1e6 + np.arange(len(DAYS)), "Dividends": 0.0,
                                 "Stock Splits": [sp.get(str(d.date()), 0.0) for d in DAYS]}))
    pd.concat(out).to_parquet(tmp_path / "provider_rows.parquet")
    (tmp_path / "manifest.json").write_text(json.dumps({"provider": "fixture", "requested": list(series), "failures": {}, "start": "2022-01-03",
                                                        "end": "2022-12-30", "retrieved_at_utc": "x"}))
    return yahoo.load_snapshot(tmp_path)


def walk(seed, start, tick=0.05):
    return np.round((start + np.cumsum(np.random.default_rng(seed).normal(0, start * 0.008, len(DAYS)))) / tick) * tick


def test_combined_split_and_bonus_is_rebuilt(tmp_path):
    raw = walk(1, 16000)
    k = DAYS.get_loc(pd.Timestamp("2022-09-13"))
    adj = raw.copy()
    adj[:k] /= 10
    adj[k:] = np.round(adj[k:] / 10 / 0.05) * 0.05
    d = snapshot(tmp_path, {"BAJAJFINSV": (adj, {"2022-09-13": 5.0}), "OTHER": (walk(2, 700), {})})
    assert d.fields["close"]["BAJAJFINSV"].iloc[:k].to_numpy() == pytest.approx(raw[:k])
    assert d.tables["actions"].ratio.dropna().tolist() == [10.0]


def test_rewritten_history_is_left_out(tmp_path):
    k = DAYS.get_loc(pd.Timestamp("2022-07-01"))
    c = walk(3, 2500)
    c[:k] *= 0.92337  # back-adjusted for a spin-off that is not listed
    d = snapshot(tmp_path, {"RELIANCE": (c, {}), "OTHER": (walk(2, 700), {})})
    assert d.securities == ["OTHER"] and "ambiguous_adjustment" in set(d.issues.issue)


def test_unadjusted_spin_off_is_quarantined_on_its_date(tmp_path, monkeypatch):
    monkeypatch.setitem(yahoo.SPIN_OFFS, "OTHER", "2022-06-15")
    d = snapshot(tmp_path, {"OTHER": (walk(2, 700), {})})
    s = d.signal["OTHER"]
    assert np.isnan(s["2022-06-15"]) and s.isna().sum() == 1 and "unsupported_or_invalid_action" in set(d.issues.issue)


def test_the_two_lists_keep_separate_snapshots(tmp_path):
    for n in ("yahoo_20260101_a", "yahoo50_20260102_b"):
        (tmp_path / "raw" / n).mkdir(parents=True)
    assert yahoo.latest_snapshot(tmp_path).name.startswith("yahoo_") and yahoo.latest_snapshot(tmp_path, "yahoo50").name.startswith("yahoo50_")
    assert len(yahoo.LARGE) == len(set(yahoo.LARGE)) == 51 and set(yahoo.WATCHLIST) <= set(yahoo.LARGE)


def test_parallel_fitting_changes_nothing():
    d, cfg = synthetic_market(1, 700), Config(mode="synthetic_demo")
    a, b = FormationCache(d), FormationCache(d)
    b.prewarm(cfg, [503, 566], 2)
    if not b.store:
        pytest.skip("this system does not allow worker processes")
    assert len(b.store) == 2
    for c in (503, 566):
        x, y = a.provider(cfg)(c), b.provider(cfg)(c)
        pd.testing.assert_frame_equal(pd.DataFrame([t.row() for t in x.tests]), pd.DataFrame([t.row() for t in y.tests]))
