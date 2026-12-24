import numpy as np
import pandas as pd
import pytest

from conftest import SD, free, market, model, run, stub
from quantlab_pairs.config import Config
from quantlab_pairs.engine import Block, simulate

LONG = [0, 0, -2.2, -1.5, -1.0, -0.2, 0, 0, 0, 0, 0, 0]


def table(name, **cols):
    return {name: pd.DataFrame({k: v if isinstance(v, list) else [v] for k, v in cols.items()})}


def D(data, i):
    return data.sessions[i]


def test_fills_next_open_and_no_pnl_before_fill():
    m = market(LONG, opens={("A", 3): 480.0, ("B", 3): 505.0})
    r = run(m)
    t = r.trades.iloc[0]
    assert (t.decision_session, t.entry_session) == (D(m, 2), D(m, 3)) and t.exit_reason == "convergence"
    f = r.fills[r.fills.purpose == "entry"].set_index("security_id")
    assert f.ref_price["A"] == 480.0 and f.ref_price["B"] == 505.0 and f.side["A"] == "BUY"
    d = r.daily.set_index("session")
    assert d.net_pnl[D(m, 2)] == 0
    ca, cb = m.fields["close"].loc[D(m, 3)]
    want = f.qty["A"] * (ca - 480.0) - f.qty["B"] * (cb - 505.0)  # open to close only: no overnight credit
    assert d.net_pnl[D(m, 3)] == pytest.approx(want)


def test_tomorrows_open_changes_execution_never_the_order():
    a, b = run(market(LONG)), run(market(LONG, opens={("A", 3): 470.0, ("B", 3): 512.0}))
    cols = ["order_id", "decision_session", "z", "qty_y", "qty_x", "gross_target"]
    pd.testing.assert_frame_equal(a.orders.loc[:0, cols], b.orders.loc[:0, cols])
    assert a.fills.exec_price.iloc[0] != b.fills.exec_price.iloc[0]


def test_sizing_uses_decision_close_and_target():
    m = market(LONG)
    o = run(m).orders.iloc[0]
    assert o.gross_target == pytest.approx(200_000)
    assert o.qty_y == int(100_000 / m.fields["close"].iloc[2]["A"]) and o.qty_x == -200


def test_time_exit_after_twenty_sessions():
    m = market([0, 0, -2.2] + [-1.5] * 30)
    t = run(m).trades.iloc[0]
    assert t.exit_reason == "time_exit" and t.held_sessions == 20


def test_stop_and_gap_through_stop():
    m = market([0, 0, -2.2, -2.0, -6.0, -6.5, -6, -6, -6], opens={("A", 5): 500 * np.exp(-7 * SD)})
    r = run(m)
    t = r.trades.iloc[0]
    assert t.exit_reason == "stop" and t.exit_decision_session == D(m, 4) and t.exit_session == D(m, 5)
    f = r.fills[(r.fills.purpose == "exit") & (r.fills.security_id == "A")].iloc[0]
    assert f.ref_price == pytest.approx(500 * np.exp(-7 * SD))  # filled at the gapped open, not at the stop level
    assert t.net_pnl < -0.04 * 100_000


def test_jump_beyond_stop_is_ignored():
    assert run(market([0, 0, -4, -3, -2.5, -1, 0, 0])).trades.empty


def test_cooldown_and_fresh_crossing():
    z = [0, 0, -2.2, -0.3, 0, -2.3, -1, -2.3, -1, -2.3, -1, -1, -1]
    r = run(market(z))  # exit fills at 4, so decisions reopen at 9
    ent = r.orders[r.orders.kind == "entry"]
    assert list(ent.status) == ["filled", "rejected", "rejected", "filled"]
    assert set(ent.status_reason[ent.status == "rejected"]) == {"cooldown"}


def test_no_duplicate_or_pyramided_orders():
    r = run(market([0, 0, -2.2, -1.9, -2.3, -1.9, -2.3, -1, -0.1, 0, 0]))
    assert (r.orders.kind == "entry").sum() == 1 and (r.orders.kind == "exit").sum() == 1


def test_block_liquidation_at_final_open_with_costs():
    m = market([0, 0, 0, 0, -2.2, -2.1, -2.1, -1.8, -2.3])
    r = run(m, free(cost={"fee_proxy_bps": 15}))
    t = r.trades.iloc[0]
    assert t.exit_reason == "block_exit" and t.exit_decision_session == D(m, 7) and t.exit_session == D(m, 8)
    assert r.fills.fee_total.min() > 0 and not r.unresolved
    z = [0, 0, 0, 0, 0, 0, 0, -2.2, -2]  # a signal on the penultimate close is refused
    assert list(run(market(z)).orders.status_reason) == ["block_liquidation"]


def test_first_decision_uses_the_frozen_model_for_both_z():
    z = [0, -2.2, -1.5, -0.2, 0, 0, 0]
    r = run(market(z), cutoff=1)
    s = r.signals.iloc[0]
    assert s.z_prev == pytest.approx(0, abs=1e-9) and s.z == pytest.approx(-2.2) and len(r.trades) == 1


def test_deferred_exit_blocks_entries_and_keeps_the_loser():
    def drop(df):  # A has no row (no executable open) on sessions 5 and 6
        days = sorted(df.session.unique())
        return df[~((df.security_id == "A") & df.session.isin(days[5:7]))]
    m = market([0, 0, -2.2, -1.0, -0.2, -0.2, -0.2, -3, -3, 0, 0, 0], edit=drop)
    r = run(m)
    ex = r.fills[r.fills.purpose == "exit"].set_index("security_id")
    assert ex.session["B"] == D(m, 5) and ex.session["A"] == D(m, 7)
    assert {"exit_deferred", "stale_mark"} <= set(r.events.event)
    assert r.trades.net_pnl.sum() == pytest.approx(r.net_pnl, abs=0.005)


def test_unfilled_final_exit_is_unresolved():
    def drop(df):
        return df[~((df.security_id == "A") & (df.session == df.session.max()))]
    r = run(market([0, 0, 0, 0, -2.2, -2.1, -2.1, -1.8, -1.8], edit=drop))
    assert r.unresolved and "still open" in r.incomplete_reasons[0]


def test_entry_is_all_or_none():
    m = market(LONG, tables=table("tradability", security_id="B", session="2024-01-04", tradable=False, reason="halt", known_at="2024-01-04"))
    r = run(m)
    assert r.fills.empty and r.orders.status_reason.iloc[0] == "B:halted:halt"


def test_drawdown_halt_liquidates_and_stops_trading():
    z = [0, 0, -2.2, -3.0, -3.3, -2, -2, 0, 0, 0, 0, 0, 2.2, 1, 0, 0, 0]
    m = market(z, opens={("A", 3): 500 * np.exp(-2.2 * SD)})
    r = run(m, free(risk={"drawdown_halt": 0.001}))
    assert r.trades.exit_reason.iloc[0] == "drawdown_halt" and len(r.trades) == 1
    assert "drawdown_halt" in set(r.orders.status_reason) and len(r.daily) == len(z) - 2


def test_weekend_borrow_accrues_calendar_nights():
    m = market([0, 0, -2.2, -1.5, -1.5, -1.5, -1.5, -0.2, 0, 0, 0])  # Mon 1 Jan 2024; entry Thu 4 Jan
    r = run(m, free(cost={"borrow_annual_rate": 0.08}))
    d = r.daily.set_index("session").borrow_cost
    q = r.trades.qty_x.iloc[0] * -1
    assert d["2024-01-04"] == 0
    assert d["2024-01-05"] == pytest.approx(q * 500 * 0.08 / 365)
    assert d["2024-01-08"] == pytest.approx(q * 500 * 0.08 * 3 / 365)


def test_split_scales_shares_loans_and_leaves_equity_unchanged():
    x = np.full(12, 500.0)
    base = run(market(LONG, x=x))

    def split(df):  # 1:2 split of B effective on session 4
        d = sorted(df.session.unique())
        k = (df.security_id == "B") & (df.session >= d[4])
        df.loc[k, ["open", "high", "low", "close"]] /= 2
        return df
    acts = table("actions", security_id="B", action_type="split", ex_date="2024-01-05", ratio=2.0, known_at="2023-12-20")
    r = run(market(LONG, x=x, edit=split, tables=acts))
    np.testing.assert_allclose(r.daily.equity, base.daily.equity, atol=1e-6)
    assert r.fills[r.fills.purpose == "exit"].set_index("security_id").qty["B"] == 2 * r.trades.qty_x.abs().iloc[0]
    assert r.loans.qty.iloc[0] == 2 * r.trades.qty_x.abs().iloc[0]


def test_split_on_entry_day_restates_the_pending_order():
    def split(df):
        d = sorted(df.session.unique())
        k = (df.security_id == "B") & (df.session >= d[3])
        df.loc[k, ["open", "high", "low", "close"]] /= 2
        return df
    acts = table("actions", security_id="B", action_type="bonus", ex_date="2024-01-04", ratio=2.0)
    r = run(market(LONG, edit=split, tables=acts))
    assert r.fills.set_index(["purpose", "security_id"]).qty["entry", "B"] == 400


def test_dividends_long_receive_short_pay_once():
    def exdiv(df):  # B drops by its Rs 10 dividend from session 4
        d = sorted(df.session.unique())
        k = (df.security_id == "B") & (df.session >= d[4])
        df.loc[k, ["open", "high", "low", "close"]] -= 10
        return df
    acts = table("actions", security_id="B", action_type="dividend", ex_date="2024-01-05", pay_date="2024-01-10", amount=10.0)
    m = market(LONG, edit=exdiv, tables=acts)
    assert m.signal["B"].to_numpy() == pytest.approx(np.full(12, 500.0))  # total-return signal sees no jump
    r = run(m)
    t, d = r.trades.iloc[0], r.daily.set_index("session")
    assert t.dividends == pytest.approx(-200 * 10)
    assert d.dividend_payable["2024-01-05"] == pytest.approx(2000) and d.dividend_payable["2024-01-10"] == 0
    b = r.fills[r.fills.security_id == "B"].set_index("purpose").ref_price
    assert b["entry"] == 500 and b["exit"] == 490
    assert 200 * (b["entry"] - b["exit"]) + t.dividends == pytest.approx(0)  # price fall offsets compensation


def test_buying_on_the_ex_date_earns_no_dividend():
    acts = table("actions", security_id="A", action_type="dividend", ex_date="2024-01-04", amount=0.01)
    assert run(market(LONG, tables=acts)).trades.dividends.iloc[0] == 0


def pairs3(sector="S"):
    def models(when):
        return [model(when, sector=sector, rank=1), model(when, "C", "D", sector=sector, rank=2), model(when, "E", "F", sector=sector, rank=3)]
    return models


def multi(z):
    n = len(z)
    y = 500 * np.exp(np.asarray(z) * SD)
    return market(z, extra={"C": y, "D": np.full(n, 500.0), "E": y, "F": np.full(n, 500.0)})


def test_sector_gross_and_rank_order_limits():
    r = run(multi(LONG), models=pairs3())
    e = r.orders[r.orders.kind == "entry"].set_index("pair")
    assert e.status["A|B"] == "filled" and e.gross_target["A|B"] == pytest.approx(200_000)
    assert e.gross_target["C|D"] < 200_000 and e.binding_limit["C|D"] == "sector_exposure:S"
    assert e.status["E|F"] == "rejected"
    assert r.daily.gross_exposure.max() <= 0.40


def test_position_net_liquidity_and_cash_limits():
    big = lambda w: [model(w, beta=4.0, base_x=500.0)]  # noqa: E731
    x = np.full(12, 500.0)
    y = 500 * np.exp(np.asarray(LONG) * SD)
    m = market(LONG, x=x, edit=lambda d: d.assign(close=np.where(d.security_id == "A", np.tile(y, 2), d.close)))
    o = run(m, models=big).orders.iloc[0]
    assert o.binding_limit == "security_exposure:B" and abs(o.qty_x) * 500 <= 150_000
    o = run(market(LONG), free(risk={"max_adv_fraction": 1e-6})).orders.iloc[0]
    assert o.binding_limit.startswith("order_liquidity") and o.gross_target < 20_000
    o = run(market(LONG), free(risk={"max_net": 0.01}), models=big).orders.iloc[0]
    assert o.binding_limit == "net_exposure"
    c = free(risk={"pair_gross": 0.9, "max_security": 1.0, "max_sector": 1.0}, cost={"collateral_fraction": 3.0})
    assert run(market(LONG), c).orders.iloc[0].binding_limit == "cash_and_collateral"


def test_exposure_drift_forces_reduction():
    n = 12  # both legs rise together, so the hedge is flat while each leg outgrows its 15% cap
    x = np.array([500.0] * 4 + [650.0] + [800.0] * (n - 5))
    r = run(market([0, 0, -2.2] + [-1.5] * (n - 3), x=x))
    assert {"limit_breach", "forced_reduction"} <= set(r.events.event) and r.trades.exit_reason.iloc[0] == "exposure_breach"


# ---- documented borrowing -------------------------------------------------
def strict_cfg(**cost):
    return Config().with_(mode="synthetic_demo", cost={"borrow_model": "documented", "fee_proxy_bps": 0.0, "half_spread_bps": 0.0,
                                                       "slippage_bps": 0.0, **cost})


def borrow(**over):
    row = dict(security_id="B", effective_from="2023-12-01", effective_to=None, available_qty=1000, fee_per_share=2.0, expiry="2024-03-28",
               recall_date=None, early_repayment=True, known_at="2023-12-01", source="fixture")
    row.update(over)
    return row


def strict_tables(*rows):
    return {"borrow": pd.DataFrame(list(rows)), "margin": pd.DataFrame([dict(effective_from="2023-01-01", effective_to=None,
            collateral_fraction=1.25, known_at="2023-01-01", source="fixture")])}


def test_documented_loan_fee_is_charged_upfront_per_share():
    r = run(market(LONG, tables=strict_tables(borrow())), strict_cfg())
    assert r.trades.borrow_cost.iloc[0] == pytest.approx(2.0 * 200)
    assert r.loans.basis.iloc[0] == "documented" and r.loans.status.iloc[0] == "closed"
    d = r.daily.set_index("session")
    assert d.collateral_locked["2024-01-04"] == pytest.approx(1.25 * 200 * 500)


@pytest.mark.parametrize("row,why", [
    (None, "borrow_not_documented"), (borrow(available_qty=10), "borrow_quantity_unavailable"),
    (borrow(known_at="2024-01-04"), "borrow_not_documented"), (borrow(expiry="2024-01-08"), "borrow_expires_too_soon"),
    (borrow(fee_per_share=None), "borrow_terms_incomplete"), (borrow(recall_date="2024-02-01"), "borrow_recalled"),
    (borrow(security_id="A"), "borrow_not_documented")])
def test_unverified_shorts_are_blocked(row, why):
    r = run(market(LONG, tables=strict_tables(*([row] if row else [borrow(security_id="Z")]))), strict_cfg())
    assert r.fills.empty and r.orders.status_reason.iloc[0] == f"B:{why}"


def test_recall_forces_exit_at_the_next_open():
    rec = borrow(recall_date="2024-01-12", known_at="2024-01-08")
    m = market([0, 0, -2.2] + [-1.5] * 12, tables=strict_tables(borrow(), rec))
    t = run(m, strict_cfg()).trades.iloc[0]
    assert t.exit_reason == "loan_recall" and str(t.exit_decision_session.date()) == "2024-01-08"


def test_commitment_survives_early_exit_and_cancelled_entry():
    r = run(market(LONG, tables=strict_tables(borrow(early_repayment=False))), strict_cfg())
    assert "commitment runs to expiry" in r.loans.status.iloc[0] and r.daily.collateral_locked.iloc[-1] > 0
    halt = table("tradability", security_id="A", session="2024-01-04", tradable=False, reason="halt", known_at="2024-01-04")
    r = run(market(LONG, tables={**strict_tables(borrow()), **halt}), strict_cfg())
    assert r.fills.empty and r.net_pnl == pytest.approx(-400) and r.loans.status.iloc[0] == "unused commitment"


# ---- stress modes ----------------------------------------------------------
def test_extra_execution_delay_and_advanced_liquidation():
    m = market([0, 0, -2.2, -2, -2, -2, -2, -2, -2])
    r = run(m, free(execution={"lag_sessions": 2}))
    t = r.trades.iloc[0]
    assert t.entry_session == D(m, 4) and t.exit_reason == "block_exit" and t.exit_session == D(m, 8) and not r.unresolved


def test_short_leg_late_or_long_unwound():
    c = free(execution={"short_leg_delay": True})
    m = market(LONG)
    f = run(m, c).fills
    assert list(f.session[f.purpose == "entry"]) == [D(m, 3), D(m, 4)] and list(f.security_id[:2]) == ["A", "B"]
    halt = table("tradability", security_id="B", session="2024-01-05", tradable=False, reason="halt", known_at="2024-01-05")
    r = run(market(LONG, tables=halt), free(execution={"short_leg_delay": True}, cost={"fee_proxy_bps": 15}))
    assert r.trades.exit_reason.iloc[0] == "missing_leg" and len(r.fills) == 2 and r.trades.explicit_fees.iloc[0] > 0
    assert set(r.fills.security_id) == {"A"}


def test_delisting_with_and_without_settlement():
    def drop(df):
        d = sorted(df.session.unique())
        return df[~((df.security_id == "A") & (df.session >= d[5]))]
    z = [0, 0, -2.2] + [-1.5] * 9
    row = dict(security_id="A", listed_from="2020-01-01", delisted_on="2024-01-08", known_at="2024-01-08")
    ok = run(market(z, edit=drop, tables={"listings": pd.DataFrame([{**row, "settlement_price": 480.0}])}))
    assert not ok.unresolved and 480.0 in set(ok.fills.ref_price)
    bad = run(market(z, edit=drop, tables={"listings": pd.DataFrame([{**row, "settlement_price": None}])}))
    assert bad.unresolved and any("no documented settlement" in x for x in bad.incomplete_reasons)


def test_two_blocks_carry_capital_and_never_score_a_date_twice():
    z = [0, 0, -2.2, -1, -0.2, 0, 0, 0, 0, 0, 0, 2.2, 1, 0.2, 0, 0, 0]
    m = market(z)
    r = simulate(m, free(), [Block(1, 1, 2, 7), Block(2, 7, 8, 16)], "holdout", stub(m))
    assert r.daily.session.is_unique and len(r.daily) == 15
    np.testing.assert_allclose(r.daily.prev_equity.iloc[1:], r.daily.equity.iloc[:-1])
    assert set(r.trades.block) == {1, 2}


def test_no_signal_run_is_flat():
    r = run(market([0.0] * 10))
    assert r.trades.empty and (r.daily.equity == 1_000_000).all()
