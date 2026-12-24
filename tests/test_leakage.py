"""Change everything after a date; nothing decided or earned up to that date may move."""
import numpy as np
import pandas as pd
import pytest

from quantlab_pairs.config import Config
from quantlab_pairs.data.model import build_market_data
from quantlab_pairs.data.synthetic import generate_prices
from quantlab_pairs.engine import simulate
from quantlab_pairs.protocol import make_plan

CFG = Config().with_(mode="synthetic_demo", protocol={"formation": 252, "trading": 21, "holdout": 84})
N = 252 + 6 * 21 + 84


@pytest.fixture(scope="module")
def raw():
    return generate_prices(seed=1, n=N)


def everything(prices, tables, cfg=CFG):
    d = build_market_data(prices, tables, {"synthetic": True})
    p = make_plan(len(d.sessions), cfg.protocol)
    dev = simulate(d.truncate(p.dev_sessions), cfg, list(p.development), "development")
    return d, dev, simulate(d, cfg, list(p.holdout), "holdout")


@pytest.fixture(scope="module")
def base(raw):
    return everything(*raw)


def mutate(raw, after, seed=0):
    prices, tables = raw[0].copy(), {k: v.copy() for k, v in raw[1].items()}
    rng = np.random.default_rng(seed)
    late = prices.session > after
    k = pd.Series(np.exp(rng.normal(0, 0.08, late.sum())), index=prices.index[late])
    for c in ("open", "high", "low", "close"):
        prices.loc[late, c] = (prices.loc[late, c] * k).round(2).clip(lower=1)
    prices.loc[late, "volume"] = (prices.loc[late, "volume"] * rng.uniform(0.2, 5, late.sum())).round()
    prices.loc[late, "turnover_inr"] = prices.close * prices.volume
    prices = prices[~(late & (prices.security_id == "FXOJAS"))]  # one name vanishes afterwards
    d1 = after + pd.offsets.BDay(3)
    a = tables["actions"]
    a.loc[a.ex_date > after, ["amount"]] *= 3
    # An action announced only after the date, and changed membership and sector records.
    a = pd.concat([a[~((a.ex_date > after) & (a.known_at > after))],
                   pd.DataFrame([dict(security_id="FXAMLA", action_type="split", ex_date=d1, ratio=5.0, known_at=d1)])], ignore_index=True)
    tables["actions"] = a
    L = tables["listings"]
    tables["listings"] = pd.concat([L, L[L.security_id == "FXBAJRA"].assign(delisted_on=d1, known_at=d1)], ignore_index=True)
    s = tables["sectors"]
    tables["sectors"] = pd.concat([s, s.assign(sector="Changed", effective_from=d1, known_at=d1)], ignore_index=True)
    tables["borrow"] = pd.DataFrame([dict(security_id="FXAMLA", effective_from=d1, available_qty=1, fee_per_share=9, expiry=d1, known_at=d1)])
    return prices, tables


def assert_same_until(a, b, day):
    def cut(f, col):
        return f[f[col] <= day].reset_index(drop=True) if len(f) else f
    ta = pd.DataFrame([t.row() for f in a.formations for t in f.tests if f.cutoff <= day])
    tb = pd.DataFrame([t.row() for f in b.formations for t in f.tests if f.cutoff <= day])
    pd.testing.assert_frame_equal(ta, tb)
    decided = ["decision_session", "pair", "kind", "reason", "z_prev", "z", "qty_y", "qty_x", "gross_target", "binding_limit"]
    oa, ob = cut(a.orders, "decision_session"), cut(b.orders, "decision_session")
    if len(oa) or len(ob):
        # A split effective after the date legitimately restates a pending order at the later open.
        settled = lambda o: o[o.due_session <= day][decided].reset_index(drop=True)  # noqa: E731
        pd.testing.assert_frame_equal(settled(oa), settled(ob))
        pd.testing.assert_frame_equal(oa[["decision_session", "pair", "z", "gross_target"]], ob[["decision_session", "pair", "z", "gross_target"]])
    pd.testing.assert_frame_equal(cut(a.fills, "session"), cut(b.fills, "session"), check_dtype=False, check_like=True)
    pd.testing.assert_frame_equal(cut(a.daily, "session"), cut(b.daily, "session"))


@pytest.mark.parametrize("offset", [30, 75, 110])
def test_mutating_the_future_changes_nothing_earlier(raw, base, offset):
    d, dev, hold = base
    day = d.sessions[251 + offset]
    _, dev2, _ = everything(*mutate(raw, day, offset))
    assert len(dev.trades) > 0
    assert_same_until(dev, dev2, day)


def test_mutating_only_the_holdout_leaves_development_identical(raw, base):
    d, dev, hold = base
    p = make_plan(N, CFG.protocol)
    last_dev = d.sessions[p.dev_sessions - 1]
    d2, dev2, hold2 = everything(*mutate(raw, last_dev, 9))
    for k in ("daily", "trades", "fills", "orders", "signals"):
        pd.testing.assert_frame_equal(getattr(dev, k), getattr(dev2, k))
    first = lambda h: [t.row() for t in h.formations[0].tests]  # noqa: E731
    pd.testing.assert_frame_equal(pd.DataFrame(first(hold)), pd.DataFrame(first(hold2)))  # refit uses elapsed data only
    assert len(hold.trades) > 0  # the comparison has something to detect
    assert not hold.daily.equity.equals(hold2.daily.equity)


def test_changed_open_moves_execution_not_the_order(raw, base):
    d, dev, _ = base
    o = dev.orders[(dev.orders.kind == "entry") & (dev.orders.status == "filled")].iloc[0]
    prices = raw[0].copy()
    y = o.pair.split("|")[0]
    k = (prices.session == o.due_session) & (prices.security_id == y)
    prices.loc[k, "open"] = (prices.loc[k, "open"] * 1.01).round(2)
    prices["high"] = prices[["high", "open"]].max(axis=1)
    _, dev2, _ = everything(prices, raw[1])
    o2 = dev2.orders[dev2.orders.order_id == o.order_id].iloc[0]
    pd.testing.assert_series_equal(o, o2)
    f = lambda r: r.fills[(r.fills.order_id == o.order_id) & (r.fills.security_id == y)].exec_price.iloc[0]  # noqa: E731
    assert f(dev2) == pytest.approx(1.01 * f(dev), rel=1e-3)


def test_scored_dates_never_overlap(base):
    _, dev, hold = base
    s = list(dev.daily.session) + list(hold.daily.session)
    assert len(s) == len(set(s)) and dev.daily.session.max() < hold.daily.session.min()
