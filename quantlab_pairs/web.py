"""Bridge for the public website, where this package runs inside the visitor's browser (Pyodide).

It calls the same engine as the CLI and dashboard and returns plain JSON. It has no server, no network and no
research log, so the page tells visitors that reuse of test dates is not tracked there."""
from __future__ import annotations

import io
import json
import math

import numpy as np
import pandas as pd

from .config import MODE_ASSUMPTIONS, Config, for_mode
from .data.model import TABLE_COLUMNS, MarketData, build_market_data
from .data.synthetic import synthetic_market
from .engine import SimResult, simulate
from .evaluation import bootstrap_mean, fold_metrics, friction_table, metrics, verdict
from .protocol import SealedData, make_plan
from .sensitivity import FormationCache

MAX_SECURITIES, MAX_SESSIONS = 30, 2600


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.integer, np.bool_)):
        return o.item()
    if isinstance(o, (float, np.floating)):
        return float(o) if math.isfinite(o) else None
    if o is pd.NaT:
        return None
    if isinstance(o, pd.Timestamp):
        return str(o.date())
    return o


def _rows(f: pd.DataFrame, cols: list[str]) -> list[dict]:
    return _clean(f[cols].to_dict("records")) if len(f) else []


def _phase(s: SimResult, s2: SimResult, cfg: Config) -> dict:
    d = s.daily
    m = metrics(d, s.trades, cfg.capital, cfg.evaluation)
    out = {"metrics": m, "doubled_costs_net": s2.net_pnl, "bootstrap": bootstrap_mean(d.net_return.to_numpy(), cfg.evaluation),
           "daily": {"session": list(d.session), "equity": list(d.equity), "gross_equity": list(d.gross_equity),
                     "drawdown": list(d.drawdown)},
           "friction": friction_table(d).to_dict("records"),
           "folds": _rows(fold_metrics(s), ["block", "cutoff", "candidate_pairs", "adjusted_p_pass", "selected", "round_trips", "net_pnl"]),
           "max_reconciliation_error": float(d.reconciliation_error.abs().max())}
    t = s.trades[s.trades.fills > 0] if len(s.trades) else s.trades
    out["trades"] = _rows(t, ["trade_id", "block", "pair", "y", "x", "direction", "decision_session", "entry_session", "exit_session",
                              "entry_z", "z_prev", "exit_z", "exit_reason", "held_sessions", "qty_y", "qty_x", "beta", "half_life", "p_raw",
                              "p_adjusted", "family_size", "formation_cutoff", "gross_pnl", "execution_drag", "explicit_fees", "borrow_cost",
                              "dividends", "net_pnl"])
    out["fills"] = _rows(s.fills, ["trade_id", "session", "side", "qty", "security_id", "ref_price", "exec_price", "turnover", "fee_total",
                                   "net_cash", "purpose"])
    out["tests"] = [_clean({"cutoff": t.cutoff, "pair": t.key, "p_raw": t.p_raw, "p_adjusted": t.p_adjusted, "beta": t.beta,
                            "half_life": t.half_life, "selected": t.selected, "reasons": t.reasons})
                    for f in s.formations for t in f.tests]
    out["signals"] = _rows(s.signals, ["session", "block", "pair", "z"])
    return _clean(out)


def evaluate(data: MarketData, cfg: Config, progress=lambda *_: None) -> dict:
    """Development first on truncated data, then one pass over the sealed period."""
    plan = make_plan(len(data.sessions), cfg.protocol)
    if plan.status == "insufficient":
        raise ValueError(plan.note)
    sealed = SealedData(data, plan)
    cfg2 = cfg.with_(cost={"friction_multiplier": 2 * cfg.cost.friction_multiplier})

    def both(d, blocks, phase, lo, hi):
        c = FormationCache(d)
        a = simulate(d, cfg, list(blocks), phase, c.provider(cfg), progress=lambda p, m: progress(lo + (hi - lo) * p, m))
        return a, simulate(d, cfg2, list(blocks), phase, c.provider(cfg2))

    hold = plan.holdout
    dev, dev2 = both(sealed.development, plan.development, "development", 0.05, 0.75 if hold else 0.95)
    out = {"sessions": len(data.sessions), "span": [data.sessions[0], data.sessions[-1]], "securities": data.securities,
           "plan": {"status": plan.status, "note": plan.note}, "development": _phase(dev, dev2, cfg), "holdout": None,
           "family": dev.formations[-1].universe.family,
           "data_issues": data.issues.groupby("issue").size().to_dict() if len(data.issues) else {}, "config": cfg.to_dict()}
    s = s2 = None
    if hold:
        s, s2 = both(data, hold, "holdout", 0.75, 0.97)
        out["holdout"] = _phase(s, s2, cfg)
    out["verdict"] = verdict(s, s2, (out["holdout"] or {}).get("metrics", {}), cfg)
    return _clean(out)


def _config(settings: dict, mode: str) -> Config:
    """Only the handful of settings the page offers; everything else keeps its published default."""
    allowed = {"capital": float, "entry_z": float, "exit_z": float, "fee_bps": float, "slippage_bps": float, "borrow_rate": float}
    s = {k: allowed[k](v) for k, v in settings.items() if k in allowed}
    if not all(math.isfinite(v) for v in s.values()):
        raise ValueError("Every setting must be a number.")
    kw: dict = {"capital": s["capital"]} if "capital" in s else {}
    kw["signal"] = {k: s[k] for k in ("entry_z", "exit_z") if k in s}
    kw["cost"] = {b: s[a] for a, b in (("fee_bps", "fee_proxy_bps"), ("slippage_bps", "slippage_bps"),
                                       ("borrow_rate", "borrow_annual_rate")) if a in s}
    return for_mode(Config().with_(**kw), mode)


def run_demo(settings_json: str = "{}", progress=lambda *_: None) -> str:
    s = json.loads(settings_json)
    seed = int(s.get("seed", 7))
    if not 0 <= seed <= 9999:
        raise ValueError("The market number must be between 0 and 9999.")
    progress(0.02, "Building the fictional market")
    out = evaluate(synthetic_market(seed), _config(s, "synthetic_demo"), progress)
    return json.dumps({"mode": "Synthetic demo", "seed": seed, **out})


def run_files(files_json: str, settings_json: str = "{}", progress=lambda *_: None) -> str:
    """files_json: {"prices.csv": "...text...", "actions.csv": "..."}"""
    files, settings = json.loads(files_json), json.loads(settings_json)
    allowed = {"prices.csv"} | {f"{t}.csv" for t in TABLE_COLUMNS}
    bad = sorted(set(files) - allowed)
    if bad:
        raise ValueError(f"These files are not used: {', '.join(bad)}. Name your files prices.csv, actions.csv and so on.")
    if "prices.csv" not in files:
        raise ValueError("Add a file named prices.csv.")
    progress(0.02, "Checking your files")
    tables = {}
    for name, text in files.items():
        if name == "prices.csv":
            continue
        t = pd.read_csv(io.StringIO(text))
        want = TABLE_COLUMNS[name[:-4]]
        if set(t.columns) - set(want):
            raise ValueError(f"{name} has unknown columns: {', '.join(sorted(set(t.columns) - set(want)))}.")
        tables[name[:-4]] = t
    data = build_market_data(pd.read_csv(io.StringIO(files["prices.csv"])), tables, {"synthetic": False, "provider": "visitor files"})
    if len(data.securities) > MAX_SECURITIES or len(data.sessions) > MAX_SESSIONS:
        raise ValueError(f"The website handles up to {MAX_SECURITIES} stocks and {MAX_SESSIONS:,} sessions. Try fewer stocks or a shorter history.")
    return json.dumps({"mode": "Your files, with assumptions", **evaluate(data, _config(settings, MODE_ASSUMPTIONS), progress)})
