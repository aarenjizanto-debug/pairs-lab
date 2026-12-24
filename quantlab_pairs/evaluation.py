"""Performance metrics, attribution, bootstrap interval and the plain-language verdict."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .config import Config, EvaluationConfig
from .engine import SimResult

FORMULAS = {
    "total_return": "ending equity / starting capital - 1 (idle cash included, earning nothing)",
    "cagr": "(ending equity / starting capital) ^ (365.25 / elapsed calendar days) - 1",
    "annualised_volatility": "sample st. dev. of daily net returns x sqrt(252)",
    "sharpe": "mean daily net return / sample st. dev. x sqrt(252); risk-free rate assumed zero",
    "sortino": "mean daily net return / sqrt(mean(min(return, 0)^2)) x sqrt(252)",
    "max_drawdown": "worst closing equity / running peak - 1 (peak starts at the declared capital)",
    "calmar": "CAGR / |maximum drawdown|",
    "win_rate": "closed round trips with net P&L > 0 / closed round trips",
    "profit_factor": "sum of net wins / |sum of net losses|",
    "expectancy": "mean net P&L per closed round trip, in rupees",
    "time_invested": "sessions closing with an open trade / all sessions",
    "break_even_bps": "10,000 x baseline net P&L / total absolute traded turnover, on fixed fills",
}


def _ratio(a: float, b: float) -> float | None:
    return float(a / b) if b and math.isfinite(a) and math.isfinite(b) else None


def closed_trades(trades: pd.DataFrame) -> pd.DataFrame:
    return trades[trades.status == "closed"] if len(trades) else trades


def metrics(daily: pd.DataFrame, trades: pd.DataFrame, capital: float, ev: EvaluationConfig) -> dict:
    if daily.empty:
        return {}
    r = daily.net_return.to_numpy(float)
    n, ann = len(r), ev.sessions_per_year
    end = float(daily.equity.iloc[-1])
    days = (daily.session.iloc[-1] - daily.session.iloc[0]).days + 1
    cagr = (end / capital) ** (365.25 / days) - 1 if end > 0 else None
    sd = float(r.std(ddof=1)) if n > 1 else 0.0
    dsd = float(np.sqrt(np.mean(np.minimum(r, 0) ** 2)))
    mdd = float(daily.drawdown.min())
    under = (daily.drawdown < -1e-12).astype(int)
    dur = int(under.groupby((under == 0).cumsum()).sum().max())
    ct = closed_trades(trades)
    net = ct.net_pnl.to_numpy(float) if len(ct) else np.array([])
    w, l = net[net > 0], net[net <= 0]
    costs = float(daily.execution_drag.sum() + daily.explicit_fees.sum() + daily.borrow_cost.sum())
    pnl, turn = end - capital, float(daily.turnover.sum())
    return {
        "start": daily.session.iloc[0], "end": daily.session.iloc[-1], "sessions": n, "starting_capital": capital,
        "ending_equity": end, "net_pnl": pnl, "total_return": end / capital - 1, "gross_pnl": float(daily.gross_pnl.sum()),
        "total_cost": costs, "execution_drag": float(daily.execution_drag.sum()), "explicit_fees": float(daily.explicit_fees.sum()),
        "borrow_cost": float(daily.borrow_cost.sum()), "dividends": float(daily.dividends.sum()), "cagr": cagr,
        "annualised_volatility": sd * math.sqrt(ann), "sharpe": _ratio(r.mean() * math.sqrt(ann), sd),
        "sortino": _ratio(r.mean() * math.sqrt(ann), dsd), "max_drawdown": mdd, "max_drawdown_sessions": dur,
        "calmar": _ratio(cagr, abs(mdd)) if cagr is not None else None, "round_trips": len(ct),
        "distinct_pairs": int(ct.pair.nunique()) if len(ct) else 0, "active_blocks": int(ct.block.nunique()) if len(ct) else 0,
        "win_rate": _ratio(float(len(w)), len(net)), "profit_factor": _ratio(float(w.sum()), abs(float(l.sum()))) if len(net) else None,
        "mean_win": float(w.mean()) if len(w) else None, "mean_loss": float(l.mean()) if len(l) else None,
        "expectancy": float(net.mean()) if len(net) else None,
        "mean_holding_sessions": float(ct.held_sessions.mean()) if len(ct) else None,
        "time_invested": float((daily.open_trades > 0).mean()), "turnover": turn,
        "annual_turnover_multiple": turn / float(daily.equity.mean()) * ann / n,
        "break_even_bps": 1e4 * pnl / turn if turn > 0 else None}


def friction_table(daily: pd.DataFrame) -> pd.DataFrame:
    """Scale every friction on the SAME fills. Attribution only: sizing does not react."""
    g = float(daily.gross_pnl.sum())
    parts = {k: float(daily[k].sum()) for k in ("execution_drag", "explicit_fees", "borrow_cost")}
    c = sum(parts.values())
    return pd.DataFrame([{"scenario": lab, "multiplier": m, "gross_pnl": g, "total_cost": m * c, "net_pnl": g - m * c}
                         for lab, m in (("No costs", 0.0), ("Baseline", 1.0), ("1.5x friction", 1.5), ("2x friction", 2.0))])


def bootstrap_mean(r: np.ndarray, ev: EvaluationConfig) -> dict:
    """Moving-block bootstrap percentile interval for the mean daily net return."""
    r = np.asarray(r, float)
    n, b = len(r), ev.bootstrap_block
    if n < 2 * b:
        return {"mean": float(r.mean()) if n else None, "low": None, "high": None, "note": "too few sessions"}
    rng = np.random.default_rng(ev.bootstrap_seed)
    k = math.ceil(n / b)
    starts = rng.integers(0, n - b + 1, size=(ev.bootstrap_resamples, k))
    idx = (starts[:, :, None] + np.arange(b)).reshape(ev.bootstrap_resamples, -1)[:, :n]
    lo, hi = np.quantile(r[idx].mean(axis=1), [0.025, 0.975])
    return {"mean": float(r.mean()), "low": float(lo), "high": float(hi), "resamples": ev.bootstrap_resamples, "block": b,
            "seed": ev.bootstrap_seed,
            "note": "Conditional on the observed returns. It does not include uncertainty from choosing the model."}


def fold_metrics(sim: SimResult) -> pd.DataFrame:
    rows = []
    for b, f in zip(sim.blocks, sim.formations):
        d = sim.daily[sim.daily.block == b.number]
        t = closed_trades(sim.trades)
        t = t[t.block == b.number] if len(t) else t
        rows.append({"phase": sim.phase, "block": b.number, **f.funnel(), "start": d.session.iloc[0], "end": d.session.iloc[-1],
                     "sessions": len(d), "round_trips": len(t), "gross_pnl": d.gross_pnl.sum(),
                     "total_cost": (d.execution_drag + d.explicit_fees + d.borrow_cost).sum(), "net_pnl": d.net_pnl.sum(),
                     "return": d.equity.iloc[-1] / d.prev_equity.iloc[0] - 1, "worst_drawdown": d.drawdown.min(),
                     "candidate_family": f.universe.family})
    return pd.DataFrame(rows)


def monthly_returns(daily: pd.DataFrame) -> pd.DataFrame:
    if daily.empty:
        return pd.DataFrame(columns=["month", "net_return"])
    g = daily.groupby(daily.session.dt.strftime("%Y-%m")).net_return.apply(lambda r: float(np.prod(1 + r) - 1))
    return g.rename_axis("month").rename("net_return").reset_index()


def exclusion_attribution(trades: pd.DataFrame) -> dict:
    ct = closed_trades(trades)
    if ct.empty:
        return {"net_all": 0.0, "best_pair": None, "net_without_best_pair": None, "best_trade": None, "net_without_best_trade": None}
    tot, bp = float(ct.net_pnl.sum()), ct.groupby("pair").net_pnl.sum()
    i = ct.net_pnl.idxmax()
    return {"net_all": tot, "best_pair": bp.idxmax(), "net_without_best_pair": tot - float(bp.max()),
            "best_trade": ct.trade_id[i], "net_without_best_trade": tot - float(ct.net_pnl[i])}


VERDICTS = {
    "no_final_test": "No final test was run",
    "no_qualifying_pairs": "Inconclusive - no pair qualified, so nothing was traded",
    "no_signals": "Inconclusive - pairs qualified, but no entry signal fired",
    "blocked_transactions": "Inconclusive - signals fired, but every transaction was blocked",
    "incomplete": "Incomplete - an unresolved position or data event prevents a clean result",
    "negative_after_costs": "No - the portfolio lost money after costs",
    "positive_cost_sensitive": "Yes, but only at baseline costs - it did not survive doubled costs",
    "positive_both": "Yes, in both the baseline and the doubled-cost simulation",
}


def verdict(sim: SimResult | None, doubled: SimResult | None, m: dict, cfg: Config) -> dict:
    ev = cfg.evaluation
    if sim is None:
        code = "no_final_test"
    elif sim.unresolved or sim.incomplete_reasons:
        code = "incomplete"
    elif m["round_trips"] == 0:
        ent = sim.orders[sim.orders.kind == "entry"] if len(sim.orders) else sim.orders
        code = "no_qualifying_pairs" if not any(f.selected for f in sim.formations) else (
            "blocked_transactions" if len(ent) else "no_signals")
    elif m["net_pnl"] <= 0:
        code = "negative_after_costs"
    else:
        code = "positive_both" if doubled is not None and doubled.net_pnl > 0 else "positive_cost_sensitive"
    limited = []
    if sim is not None:
        if m["round_trips"] < ev.min_trades:
            limited.append(f"only {m['round_trips']} completed round trips (fewer than {ev.min_trades})")
        if m["active_blocks"] < ev.min_active_blocks:
            limited.append(f"only {m['active_blocks']} evaluation blocks had completed trades (fewer than {ev.min_active_blocks})")
    return {"code": code, "headline": VERDICTS[code], "limited_evidence": limited}
