"""Plain-language explanations generated only from exported ledger rows."""
from __future__ import annotations

import math

import pandas as pd

from .formatting import inr, num, pct

REASONS = {
    "adjusted_p_above_alpha": "the evidence of a stable relationship was too weak once we corrected for testing many pairs",
    "hedge_ratio_unstable": "the hedge ratio changed too much between the first and second half of the window",
    "half_window_beta_not_positive": "the two stocks did not move the same way in both halves of the window",
    "half_life_out_of_range": "the gap closed too quickly or too slowly to trade sensibly (outside 2 to 30 sessions)",
    "beta_out_of_range": "the hedge ratio was outside the allowed 0.2 to 5 range",
    "duplicate_or_near_collinear": "the two series were almost the same thing",
    "negligible_spread_variance": "the gap barely moved",
    "Y_level_looks_stationary": "the first stock's price did not behave like a wandering (I(1)) series",
    "X_level_looks_stationary": "the second stock's price did not behave like a wandering (I(1)) series",
    "Y_difference_not_stationary": "the first stock's daily changes were not stable enough",
    "X_difference_not_stationary": "the second stock's daily changes were not stable enough",
    "not_selected:portfolio_full": "it qualified, but five better-ranked pairs were already chosen",
    "not_selected:security_already_used": "it qualified, but one of its stocks was already in a better-ranked pair",
    "not_selected:sector_limit": "it qualified, but its sector already had two pairs",
    "cooldown": "the pair had traded recently and was inside its five-session waiting period",
    "block_liquidation": "the trading block was ending, so no new trade was allowed",
    "drawdown_halt": "the 5% drawdown rule had already stopped new trading",
}
EXITS = {
    "convergence": "the gap closed to the exit level", "stop": "the gap widened to the stop level",
    "time_exit": "it reached the 20-session holding limit", "block_exit": "the trading block ended and every position must be closed",
    "drawdown_halt": "the portfolio hit its 5% drawdown rule", "loan_recall": "the lender recalled the borrowed shares",
    "loan_expiry": "the stock loan was about to expire", "exposure_breach": "an exposure limit was breached after a price move",
    "margin_shortfall": "collateral needs exceeded free cash", "missing_leg": "the second leg could not be filled",
    "delisting": "one stock was being delisted", "quarantined_data": "the price data became unreliable",
}


def reason_text(r: str) -> str:
    return "; ".join(REASONS.get(x.strip(), x.strip().replace("_", " ")) for x in str(r).split(";") if x.strip())


def _d(x) -> str:
    return "N/A" if x is None or pd.isna(x) else f"{pd.Timestamp(x):%d %b %Y}"


def _line(t) -> str:
    return f"log({t.y}) = {t.alpha:.4f} {'-' if t.beta < 0 else '+'} {abs(t.beta):.4f} x log({t.x})"


def explain_trade(view, trade_id: str) -> list[tuple[str, str]]:
    t = view.trades[view.trades.trade_id == trade_id].iloc[0]
    fills = view.fills[view.fills.trade_id == trade_id]
    s = view.info["config"]
    long_ = t.direction == "long_spread"
    buy, sell = (t.y, t.x) if long_ else (t.x, t.y)
    qb, qs = (t.qty_y, t.qty_x) if long_ else (t.qty_x, t.qty_y)
    out = [("Why this pair",
            f"On {_d(t.formation_cutoff)}, using only the previous {s['protocol']['formation']} sessions, {t.y} and {t.x} ranked "
            f"{int(t['rank'])} among the pairs that passed. {int(t.family_size)} pairs were tested. The cointegration p-value was "
            f"{t.p_raw:.2g}, or {t.p_adjusted:.2g} after correcting for all of those tests (limit {s['stats']['alpha']:g}). "
            f"Gaps between them typically halved in {t.half_life:.1f} sessions."),
           ("What the model expected",
            f"{_line(t)}. The gap from that line had mean {t.spread_mean + 0.0 if abs(t.spread_mean) > 5e-7 else 0.0:.6f} and "
            f"standard deviation {t.spread_std:.6f}. These numbers stayed fixed for the whole block."),
           ("What was known at the decision",
            f"At the close on {_d(t.decision_session)}, z was {t.entry_z:.3f}; one session earlier it was {t.z_prev:.3f}. It had just "
            f"crossed the entry level of {'-' if long_ else '+'}{s['signal']['entry_z']:g} without reaching the stop at "
            f"{'-' if long_ else '+'}{s['signal']['stop_z']:g}. "
            f"{t.y} looked {'cheap' if long_ else 'expensive'} relative to {t.x}. The next day's prices were not known.")]
    if t.status == "loan_fee_only":
        out.append(("What happened", f"The entry was cancelled, but the committed stock loan still cost {inr(t.borrow_cost)}."))
        return out
    out.append(("What was ordered", f"Buy {abs(int(qb)):,} {buy} and short {abs(int(qs)):,} {sell}. The share counts came from that "
                f"day's closes and a rupee split of 1 : {t.beta:.2f} between {t.y} and {t.x}."))
    lines = []
    for f in fills.itertuples():
        lines.append(f"{_d(f.session)}: {f.side} {int(f.qty):,} {f.security_id} ({f.purpose}). Open {inr(f.ref_price)}, filled at "
                     f"{inr(f.exec_price, 4)}. Value {inr(f.turnover)}, fees {inr(f.fee_total)}, cash {inr(f.net_cash, sign=True)}.")
    out.append(("The fills", "\n".join(lines)))
    if t.status == "closed":
        out.append(("Why it closed", f"At the close on {_d(t.exit_decision_session)}, {EXITS.get(t.exit_reason, t.exit_reason)}"
                    + (f" (z = {t.exit_z:.3f})" if not pd.isna(t.exit_z) else "")
                    + f". It was filled on {_d(t.exit_session)} after {int(t.held_sessions)} held sessions."))
    else:
        out.append(("Still open", "This position could not be closed, so the result is marked incomplete."))
    out.append(("The result",
                f"Gross {inr(t.gross_pnl, sign=True)} (including {inr(t.dividends, sign=True)} of dividends) minus spread and slippage "
                f"{inr(t.execution_drag)}, fees {inr(t.explicit_fees)} and borrowing {inr(t.borrow_cost)} = "
                f"net {inr(t.net_pnl, sign=True)}."))
    return out


def first_rejection(view) -> list[tuple[str, str]]:
    """Used when nothing traded: follow the first rejected candidate, or the first rejected order."""
    if "orders" in view.frames and len(view.orders):
        o = view.orders[view.orders.status.isin(["rejected", "cancelled"])]
        if len(o):
            r = o.iloc[0]
            return [("The signal", f"{r.pair} crossed the entry level at the close on {_d(r.decision_session)} (z = {num(r.z, 3)})."),
                    ("Why it did not trade", f"The order was {r.status}: {reason_text(r.status_reason)}.")]
    if "pair_tests" not in view.frames or view.pair_tests.empty:
        why = view.info.get("blocked_reasons") or ["no stock pair was eligible"]
        return [("Nothing was tested", "; ".join(why))]
    t = view.pair_tests.iloc[0]
    steps = [("The candidate", f"{t.y} and {t.x} were the first pair examined, on {_d(t.cutoff)}, using {int(t.n_obs)} earlier sessions.")]
    if not pd.isna(t.beta):
        steps.append(("The fit", f"{_line(t)}. Gaps halved in about "
                      f"{num(t.half_life, 1)} sessions."))
    if not pd.isna(t.p_raw):
        steps.append(("The test", f"The cointegration p-value was {t.p_raw:.4f}. After correcting for all {int(t.family_size)} pairs tested "
                      f"that day it became {t.p_adjusted:.4f}. It needed to be 0.05 or less."))
    steps.append(("Why it was rejected", reason_text(t.reasons).capitalize() + "."))
    return steps


def headline(view) -> str:
    h = view.info["verdict"]["headline"]
    return f"On fictional data only: {h[0].lower() + h[1:]}" if view.info["mode"] == "synthetic_demo" else h


def limitation_text(view) -> str:
    t = view.info["limitations"][0].removeprefix("Synthetic demo: ")
    return t[0].upper() + t[1:]


def limited_text(view) -> str:
    v = view.info["verdict"]["limited_evidence"]
    m = (view.info.get("holdout") or {}).get("metrics", {})
    return "" if not v else "no round trip was completed in the final test" if not m.get("round_trips") else "; ".join(v)


def walkthrough(view) -> tuple[str, list[tuple[str, str]]]:
    if "trades" in view.frames:
        t = view.trades[view.trades.fills > 0] if len(view.trades) else view.trades
        if len(t):
            r = t.iloc[0]
            where = "final test" if r.phase == "holdout" else "development period"
            ho = t[t.phase == "holdout"]
            if len(ho):
                r, where = ho.iloc[0], "final test"
            return f"Explain the first trade ({r.pair}, {where})", explain_trade(view, r.trade_id)
    return "No trades - explain the first rejection", first_rejection(view)


def answer_facts(view) -> list[tuple[str, str]]:
    """The facts at the top of every screen and report, in one fixed order."""
    i = view.info
    h, facts = i.get("holdout") or {}, [("Data mode", i["mode_label"])]
    if not h:
        facts.append(("Final test", "Not run"))
        return facts
    m = h["metrics"]
    facts += [("Final test dates", f"{_d(m['start'])} to {_d(m['end'])} ({m['sessions']} sessions)"),
              ("Net result after costs", f"{inr(m['net_pnl'], sign=True)} ({pct(m['total_return'], sign=True)})"),
              ("Gross result", inr(m["gross_pnl"], sign=True)), ("Total cost", inr(m["total_cost"])),
              ("Maximum drawdown", pct(m["max_drawdown"])), ("Distinct pairs traded", str(m["distinct_pairs"])),
              ("Completed round trips", str(m["round_trips"])),
              ("With doubled costs", f"{inr(h['doubled_costs']['net_pnl'], sign=True)} "
                                     f"({pct(h['doubled_costs']['total_return'], sign=True)})")]
    return facts


def metric_rows(m: dict) -> pd.DataFrame:
    rows = [("Total return", pct(m["total_return"])), ("CAGR", pct(m["cagr"])), ("Annualised volatility", pct(m["annualised_volatility"])),
            ("Sharpe (risk-free 0)", num(m["sharpe"])), ("Sortino", num(m["sortino"])), ("Maximum drawdown", pct(m["max_drawdown"])),
            ("Longest drawdown (sessions)", str(m["max_drawdown_sessions"])), ("Calmar", num(m["calmar"])),
            ("Win rate after costs", pct(m["win_rate"], 1)), ("Profit factor", num(m["profit_factor"])),
            ("Mean winning trade", inr(m["mean_win"])), ("Mean losing trade", inr(m["mean_loss"])),
            ("Expectancy per trade", inr(m["expectancy"])), ("Mean holding (sessions)", num(m["mean_holding_sessions"], 1)),
            ("Time invested", pct(m["time_invested"], 1)), ("Turnover", inr(m["turnover"], 0)),
            ("Turnover, times equity a year", num(m["annual_turnover_multiple"], 1)),
            ("Break-even extra one-way cost", "N/A" if m["break_even_bps"] is None else f"{m['break_even_bps']:.1f} bp")]
    return pd.DataFrame(rows, columns=["Measure", "Value"])


def bootstrap_text(b: dict) -> str:
    if b.get("low") is None or not all(math.isfinite(b[k]) for k in ("low", "high", "mean")):
        return "A bootstrap interval is not available."
    f = lambda v: f"{1e4 * v:.2f} bp"  # noqa: E731
    return (f"Mean daily net return {f(b['mean'])}; 95% moving-block bootstrap interval {f(b['low'])} to {f(b['high'])} "
            f"({b['resamples']:,} resamples of {b['block']}-session blocks, seed {b['seed']}). {b['note']}")
