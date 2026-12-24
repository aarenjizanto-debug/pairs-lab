import pandas as pd
import pytest

from conftest import free, market, run
from quantlab_pairs.config import CostConfig
from quantlab_pairs.costs import FeeModel, Fill, executed_price
from quantlab_pairs.formatting import inr
from quantlab_pairs.ledger import Loan, Portfolio, Trade
from quantlab_pairs.statistics import PairTest

D = pd.Timestamp("2024-01-01")


def book(fills, fee_bps=10.0, borrow=2.0, cost=None):
    """Post fills (security, signed qty, reference price) through the real ledger and fee model."""
    c = cost or CostConfig(fee_proxy_bps=fee_bps, half_spread_bps=0, slippage_bps=0)
    pf = Portfolio(1_000_000)
    t = Trade("T1", PairTest(D, "Y", "X"), 1, 1, D, -2.0, -1.0)
    pf.trades.append(t)
    done = []
    for i, (sid, q, px) in enumerate(fills):
        side = 1 if q > 0 else -1
        f = Fill(str(i), D, "T1", "Y|X", sid, side, abs(q), px, executed_price(px, side, c), "t")
        pf.marks[sid] = px
        pf.apply_fill(t, f)
        done.append(f)
    FeeModel(c).charge(D, done)
    for f in done:
        pf.post_fees(t, f)
    if borrow:
        pf.post_borrow(t, Loan("L", "T1", "X", 20, D, "test"), borrow)
    return pf, t, done


FIRST = [("Y", 10, 100), ("X", -20, 50), ("Y", -10, 104), ("X", 20, 49)]


def test_mandatory_fixture():
    pf, t, f = book(FIRST)
    assert -sum(x.side * x.qty * x.ref_price for x in f if x.security_id == "Y") == pytest.approx(40)
    assert -sum(x.side * x.qty * x.ref_price for x in f if x.security_id == "X") == pytest.approx(20)
    assert t.turnover == pytest.approx(4020)
    assert t.gross(pf.marks) == pytest.approx(60)
    assert t.fees == pytest.approx(4.02)
    assert t.net(pf.marks) == pytest.approx(53.98)
    assert pf.equity() - 1_000_000 == pytest.approx(53.98, abs=1e-6)


def test_unchanged_prices_lose_exactly_the_costs():
    pf, t, _ = book([("Y", 10, 100), ("X", -20, 50), ("Y", -10, 100), ("X", 20, 50)])
    assert t.gross(pf.marks) == pytest.approx(0) and t.net(pf.marks) == pytest.approx(-6)


def test_reversed_directions():
    pf, t, _ = book([("Y", -10, 100), ("X", 20, 50), ("Y", 10, 104), ("X", -20, 49)])
    assert t.gross(pf.marks) == pytest.approx(-60) and t.net(pf.marks) == pytest.approx(-66.02)


def test_small_gross_winner_loses_after_costs():
    pf, t, _ = book([("Y", 10, 100), ("X", -20, 50), ("Y", -10, 100.10), ("X", 20, 50)])
    assert t.turnover == pytest.approx(4001) and t.gross(pf.marks) == pytest.approx(1)
    assert t.net(pf.marks) == pytest.approx(-5.001)
    assert inr(-5.001) == "-₹5.00"


def test_embedded_spread_is_deducted_once():
    c = CostConfig(fee_proxy_bps=0, half_spread_bps=2, slippage_bps=3)
    pf, t, f = book(FIRST, borrow=0, cost=c)
    drag = sum(x.qty * x.ref_price for x in f) * 5e-4
    assert t.drag == pytest.approx(drag)
    assert t.gross(pf.marks) == pytest.approx(60)
    assert pf.equity() - 1_000_000 == pytest.approx(60 - drag, abs=1e-6)


def test_short_proceeds_and_collateral_are_locked_not_equity():
    pf = Portfolio(1000)
    t = Trade("T", PairTest(D, "Y", "X"), 1, 1, D, 0, 0)
    pf.trades.append(t)
    f = Fill("1", D, "T", "Y|X", "X", -1, 2, 100, 100, "entry")
    pf.marks["X"] = 100
    pf.apply_fill(t, f)
    pf.loans.append(Loan("L", "T", "X", 2, D, "ASSUMED", sale_proceeds=200))
    assert pf.cash == 1200 and pf.equity() == 1000
    assert pf.restricted() == (200, 200) and pf.free_cash() == 800


def test_ledger_reconciles_daily_and_by_trade():
    z = [0, 0, -2.2, -1.5, -1, -0.2, 0, 0, 2.4, 2, 1, 0.1, 0, 0]
    r = run(market(z), free(cost={"fee_proxy_bps": 15, "half_spread_bps": 2, "slippage_bps": 3, "borrow_annual_rate": 0.08}))
    d = r.daily
    assert len(r.trades) >= 1
    assert d.reconciliation_error.abs().max() < 0.005
    assert (d.gross_pnl - d.execution_drag - d.explicit_fees - d.borrow_cost - d.net_pnl).abs().max() < 1e-9
    assert r.trades.net_pnl.sum() == pytest.approx(r.net_pnl, abs=0.005)
    assert r.fills.net_cash.sum() - r.daily.borrow_cost.sum() == pytest.approx(d.cash_total.iloc[-1] - 1_000_000, abs=0.005)


def test_indian_number_format():
    assert inr(1000000) == "₹10,00,000.00" and inr(-1234567.891) == "-₹12,34,567.89" and inr(None) == "N/A"
    assert inr(100, 0) == "₹100" and inr(-0.001) == "₹0.00"
