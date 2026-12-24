import pandas as pd
import pytest

from conftest import free, market, run
from quantlab_pairs.config import CostConfig
from quantlab_pairs.costs import SCHEDULES, FeeModel, FeeRule, FeeSchedule, Fill

S = SCHEDULES["discount_broker_resident_individual"]


def f(sid, side, qty, px):
    return Fill("1", pd.Timestamp("2025-01-01"), "T", "Y|X", sid, side, qty, px, px, "t")


def test_schedule_rates_switch_on_their_dates():
    def exch(day):
        x = [f("A", 1, 1000, 1000.0)]
        FeeModel(CostConfig(fee_model="schedule")).charge(pd.Timestamp(day), x)
        return x[0].fees["exchange_transaction"]
    assert exch("2024-03-31") == pytest.approx(32.5) and exch("2024-04-01") == pytest.approx(32.2)
    assert exch("2024-09-30") == pytest.approx(32.2) and exch("2024-10-01") == pytest.approx(29.7)


def test_itemised_bill_sides_aggregation_and_gst():
    x = [f("A", 1, 100, 1000.0), f("B", -1, 60, 500.0), f("B", -1, 40, 500.0)]
    S_ = S.charge(pd.Timestamp("2025-01-01"), x)
    tot = lambda k: sum(i.get(k, 0) for i in S_)  # noqa: E731
    assert tot("stt") == 150 and tot("stamp_duty") == 15 and "stamp_duty" not in S_[1]
    assert tot("depository") == 13  # one charge for two sells of the same ISIN on the same day
    assert tot("gst") == pytest.approx(0.18 * (tot("exchange_transaction") + tot("sebi_turnover") + 13))


def test_uncovered_dates_use_the_proxy_alone():
    m = FeeModel(CostConfig(fee_model="schedule"))
    x = [f("A", 1, 100, 1000.0)]
    assert "stt" in m.coverage_gap(pd.Timestamp("2020-01-01"))
    m.charge(pd.Timestamp("2020-01-01"), x)
    assert x[0].fees == {"fee_bundle_proxy": pytest.approx(150)}
    m.charge(pd.Timestamp("2025-01-01"), x)
    assert "fee_bundle_proxy" not in x[0].fees


def test_dated_fee_switch_inside_a_trade():
    sch = FeeSchedule("t", "p", "a", (FeeRule("x", "2023-01-01", "2024-01-05", rate=0.001), FeeRule("x", "2024-01-06", None, rate=0.002)), ("x",))
    r = run(market([0, 0, -2.2, -1.5, -1.0, -0.2, 0, 0]), free(cost={"fee_model": "schedule"}), fee_schedule=sch)
    rate = (r.fills.fee_total / r.fills.turnover).round(6)
    assert set(rate[r.fills.purpose == "entry"]) == {0.001} and set(rate[r.fills.purpose == "exit"]) == {0.002}


def test_every_schedule_rule_has_source():
    assert all(r.source.startswith("https://") for r in S.rules)
