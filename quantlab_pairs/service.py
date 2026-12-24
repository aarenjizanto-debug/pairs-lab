"""One entry point used by both the CLI and the dashboard: load -> develop -> lock -> evaluate -> export."""
from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import numpy as np
import pandas as pd

from .config import MODE_ASSUMPTIONS, MODE_DOCUMENTED, MODE_LABELS, MODE_SYNTHETIC, Config, for_mode
from .costs import FeeModel, four_fill_cost_estimate
from .data.model import MarketData
from .engine import SimResult, simulate
from .evaluation import (bootstrap_mean, exclusion_attribution, fold_metrics, friction_table, metrics, monthly_returns,
                         verdict)
from .protocol import Plan, ResearchLog, SealedData, code_hash, make_plan, now_utc, write_lock
from .sensitivity import FormationCache, run_sensitivity
from .signals import entry_signal
from .statistics import Formation, run_formation

ROOT = Path(os.environ.get("QUANTLAB_PAIRS_HOME", Path(__file__).resolve().parent.parent))
Progress = Callable[[float, str], None]
SOURCES = ("auto", "yahoo", "yahoo50", "bundle", "bhavcopy", "demo")


def log_dir() -> Path:
    return Path(os.environ.get("QUANTLAB_PAIRS_LOG", ROOT / "research_log"))


def cache_dir() -> Path:
    return Path(os.environ.get("QUANTLAB_PAIRS_CACHE", ROOT / "data_cache"))


@dataclass
class RunView:
    """Everything a screen or report may show, loaded back from the exported run folder."""
    folder: Path
    info: dict
    frames: dict[str, pd.DataFrame]
    repeated: bool = False

    def __getattr__(self, k):
        if k.startswith("_") or k not in self.__dict__.get("frames", {}):
            raise AttributeError(k)
        return self.frames[k]


@dataclass
class Loaded:
    data: MarketData
    mode: str
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- data ----
def load_source(source: str, cfg: Config, path: str | None = None, tables: str | None = None, refresh: bool = False,
                progress: Progress = lambda *_: None) -> Loaded:
    from .data import yahoo
    from .data.calendar import latest_completed_session
    from .data.importers import load_bhavcopies, load_bundle
    from .data.synthetic import synthetic_market

    if source == "demo":
        return Loaded(synthetic_market(cfg.synthetic_seed), MODE_SYNTHETIC)
    if source in ("bundle", "bhavcopy"):
        if not path:
            raise ValueError(f"--path is required for source {source!r}")
        d = load_bundle(path) if source == "bundle" else load_bhavcopies(path, tables)
        mode = MODE_SYNTHETIC if d.meta.get("synthetic") else cfg.mode if cfg.mode != MODE_SYNTHETIC else MODE_ASSUMPTIONS
        return Loaded(_trail(d, cfg), mode)
    notes: list[str] = []
    prefix = source if source in yahoo.SETS else "yahoo"
    snap = yahoo.latest_snapshot(cache_dir(), prefix)
    want = latest_completed_session()
    fresh = snap is not None and json.loads((snap / "manifest.json").read_text())["end"] >= str(want.date())
    if refresh or not fresh:
        try:
            snap = yahoo.fetch_snapshot(cache_dir(), yahoo.SETS[prefix], years=cfg.protocol.trailing_years,
                                        progress=progress, prefix=prefix)
        except Exception as e:  # offline, blocked or provider failure
            if snap is None:
                raise RuntimeError(f"The real-data feed is unavailable and no local snapshot exists ({type(e).__name__}: {e})") from e
            notes.append(f"Feed unavailable ({type(e).__name__}); used the local snapshot {snap.name}, which does not "
                         f"reach the latest session {want.date()}.")
    return Loaded(_trail(yahoo.load_snapshot(snap), cfg), cfg.mode if cfg.mode != MODE_SYNTHETIC else MODE_ASSUMPTIONS, notes)


def _trail(d: MarketData, cfg: Config) -> MarketData:
    return d.tail_from(d.sessions[-1] - pd.DateOffset(years=cfg.protocol.trailing_years))


def strict_gaps(d: MarketData, plan: Plan, cfg: Config) -> list[str]:
    """What documented mode still lacks. Any entry here blocks the run; nothing is relaxed."""
    need = {"listings": "dated listing and delisting history", "eligibility": "dated universe eligibility",
            "sectors": "dated sector classification", "actions": "corporate-action history",
            "borrow": "dated borrow terms, quantities and fees", "margin": "dated collateral requirements"}
    out = [f"{v} ({k})" for k, v in need.items() if not d.has(k)]
    b = d.tables["borrow"]
    if len(b) and b[["known_at", "available_qty", "fee_per_share", "expiry"]].isna().any().any():
        out.append("borrow records with missing knowledge time, quantity, fee or expiry")
    if plan.development:
        fm = FeeModel(cfg.cost)
        first = d.sessions[plan.development[0].start]
        if fm.coverage_gap(first):
            out.append(f"itemised fee rules for {first.date()} ({', '.join(fm.coverage_gap(first))})")
    return out


def limitations(d: MarketData, cfg: Config, mode: str, plan: Plan, family: str) -> list[str]:
    L = []
    if mode == MODE_SYNTHETIC:
        return ["Synthetic demo: fictional companies with trading patterns deliberately planted in the data. It shows the "
                "software works and says nothing about real markets.",
                "Costs, borrowing and fills are scenario assumptions."]
    if d.meta.get("current_watchlist") or not d.has("listings"):
        L.append("Survivorship bias: the list of stocks was chosen today, so companies that failed, merged or were dropped "
                 "in earlier years are missing.")
    if mode == MODE_ASSUMPTIONS:
        L.append("Short selling is assumed, not documented: every borrow is treated as available at "
                 f"{cfg.cost.borrow_annual_rate:.0%} a year. Actual borrowing may have been impossible or costlier.")
    if cfg.cost.fee_model == "proxy":
        L.append(f"Explicit fees are a flat {cfg.cost.fee_proxy_bps:g} bp proxy per fill, not an itemised broker bill.")
    L.append(f"Execution is a proxy: full fills of both legs at the official open, worsened by "
             f"{cfg.cost.half_spread_bps + cfg.cost.slippage_bps:g} bp.")
    if not d.has("sectors"):
        L.append("No dated sector history: all eligible pairs were tested and the 40% sector cap could not be enforced.")
    if "proxy" in d.meta.get("turnover_basis", ""):
        L.append("Traded value is approximated by close x volume.")
    if d.meta.get("provider", "").startswith("Yahoo"):
        L.append("Prices come from an unofficial personal-research feed. Dividend payment dates are assumed to be "
                 f"{cfg.cost.dividend_settlement_days} days after the ex-date.")
    if len(d.securities) < 30:
        L.append(f"Only {len(d.securities)} stocks were available, far fewer than the {cfg.universe.max_names} the design allows.")
    if plan.status != "full":
        L.append(plan.note)
    return L


def _versions() -> dict:
    out = {"python": platform.python_version()}
    for p in ("numpy", "pandas", "scipy", "statsmodels", "pyarrow", "plotly", "streamlit", "yfinance", "exchange_calendars"):
        try:
            out[p] = version(p)
        except PackageNotFoundError:
            out[p] = "not installed"
    return out


# ---------------------------------------------------------------- tables --
def tests_frame(forms: list[Formation], phase: str) -> pd.DataFrame:
    return pd.DataFrame([{"phase": phase, **t.row()} for f in forms for t in f.tests])


def scanner_snapshot(d: MarketData, cfg: Config) -> tuple[pd.DataFrame, Formation]:
    """Today's screen. Created only after evaluation and never fed back into it."""
    i = len(d.sessions) - 1
    f = run_formation(d, i, cfg)
    S, rows = np.log(d.signal.to_numpy(float)), []
    col = {s: k for k, s in enumerate(d.securities)}
    for t in f.tests:
        z = zp = math.nan
        if t.spread_std > 0:
            z, zp = (((S[j, col[t.y]] - t.alpha - t.beta * S[j, col[t.x]]) - t.spread_mean) / t.spread_std for j in (i, i - 1))
        sig = entry_signal(zp, z, cfg.signal) if t.selected else 0
        g = cfg.risk.pair_gross * cfg.capital
        est = four_fill_cost_estimate(g, 14, max(t.beta, 1) / (1 + t.beta) if t.beta > 0 else 0.5, cfg.cost)
        borrow = "assumed available" if cfg.cost.borrow_model == "assumed" else (
            "documented" if {t.y, t.x} <= set(d.asof("borrow", f.cutoff).security_id) else "not documented - would be blocked")
        rows.append({"as_of": f.cutoff, "pair": t.key, "status": "selected" if t.selected else (
            "qualified, not selected" if t.qualified else "rejected"), "reasons": "; ".join(t.reasons), "beta": t.beta,
            "half_life": t.half_life, "p_raw": t.p_raw, "p_adjusted": t.p_adjusted, "z": z, "return_corr": t.return_corr,
            "simulated_action": {1: "would enter long spread", -1: "would enter short spread", 0: "no entry"}[sig] if t.selected
            else "not eligible", "estimated_four_fill_cost": est["total"], "borrowing": borrow})
    return pd.DataFrame(rows), f


def _chart_prices(d: MarketData, tests: pd.DataFrame) -> pd.DataFrame:
    keep: set[str] = set()
    if len(tests):
        s = tests[tests.selected]
        keep = set(s.y) | set(s.x)
        best = tests.loc[tests.p_raw.idxmin()] if tests.p_raw.notna().any() else None
        if best is not None:
            keep |= {best.y, best.x}
    out = [pd.DataFrame({"session": d.sessions, "security_id": s, "open": d.fields["open"][s].values,
                         "close": d.fields["close"][s].values, "signal": d.signal[s].values}) for s in sorted(keep)]
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["session", "security_id", "open", "close", "signal"])


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.integer, np.bool_)):
        return o.item()
    if isinstance(o, (float, np.floating)):
        return float(o) if math.isfinite(o) else None
    if isinstance(o, pd.Timestamp):
        return str(o.date())
    return o


# ---------------------------------------------------------------- run -----
def run_experiment(loaded: Loaded, cfg: Config, sensitivity: bool = True, progress: Progress = lambda *_: None,
                   workers: int = 1) -> RunView:
    d, mode = loaded.data, loaded.mode
    cfg = for_mode(cfg, mode)
    if d.meta.get("synthetic") != (mode == MODE_SYNTHETIC):
        raise ValueError("Synthetic and historical data can never share a mode")
    log = ResearchLog(log_dir())
    data_hash, code = d.content_hash(), code_hash()
    key = hashlib.sha256(json.dumps([cfg.digest(), data_hash, code]).encode()).hexdigest()
    prior = log.prior_result(key)
    if prior and (log.root / "runs" / prior["run_id"] / "run.json").exists():
        rv = load_run(log.root / "runs" / prior["run_id"])
        rv.repeated = True
        return rv
    run_id = f"{ {MODE_SYNTHETIC: 'demo', MODE_ASSUMPTIONS: 'hist', MODE_DOCUMENTED: 'strict'}[mode]}-{key[:12]}"
    plan = make_plan(len(d.sessions), cfg.protocol)
    log.append("run_started", request_key=key, run_id=run_id, mode=mode, config=cfg.to_dict(), data_hash=data_hash,
               code_hash=code, plan=plan.status)
    info = {
        "run_id": run_id, "request_key": key, "created_at_utc": now_utc(), "mode": mode, "mode_label": MODE_LABELS[mode],
        "live_trading_disabled": True, "config": cfg.to_dict(), "config_hash": cfg.digest(), "data_hash": data_hash,
        "code_hash": code, "packages": _versions(), "seed": cfg.synthetic_seed if mode == MODE_SYNTHETIC else None,
        "bootstrap_seed": cfg.evaluation.bootstrap_seed, "source": _clean(d.meta), "notes": loaded.notes,
        "data_span": [d.sessions[0], d.sessions[-1]], "sessions": len(d.sessions), "securities": d.securities,
        "schema": {"prices": list(d.fields), "tables": {k: len(v) for k, v in d.tables.items()}},
        "exclusions": d.issues.groupby("issue").size().to_dict() if len(d.issues) else {},
        "plan": {"status": plan.status, "note": plan.note, "development_blocks": len(plan.development),
                 "holdout_blocks": len(plan.holdout), "discarded_warmup_sessions": plan.discarded_warmup},
        "benchmark": "Flat cash (0%). NIFTY 100 total-return history was not supplied, so no index comparison is shown.",
        "log_caveat": "The local log records what this copy of the software evaluated. It cannot establish what anyone "
                      "saw elsewhere."}
    if mode != MODE_SYNTHETIC:
        _store_snapshot(d, data_hash, info)
    frames: dict[str, pd.DataFrame] = {"data_issues": d.issues}
    try:
        gaps = strict_gaps(d, plan, cfg) if mode == MODE_DOCUMENTED else []
        if gaps or plan.status == "insufficient":
            why = gaps or [plan.note]
            info.update(status="blocked", blocked_reasons=why, limitations=limitations(d, cfg, mode, plan, ""), development={},
                        holdout={}, verdict={"code": "blocked", "headline": "Not run - required evidence is missing",
                                             "limited_evidence": []}, reuse={"reused": False})
            return _finish(log, info, frames, key)
        sealed = SealedData(d, plan)
        dev = sealed.development
        cache = FormationCache(dev)
        cache.prewarm(cfg, [b.cutoff for b in plan.development], workers)
        s_dev = simulate(dev, cfg, list(plan.development), "development", cache.provider(cfg),
                         progress=lambda p, m: progress(0.45 * p, m))
        cfg2 = cfg.with_(cost={"friction_multiplier": 2 * cfg.cost.friction_multiplier})
        s_dev2 = simulate(dev, cfg2, list(plan.development), "development", cache.provider(cfg2))
        log.append("dates_examined", request_key=key, run_id=run_id, market=d.market_key, period="development",
                   start=str(s_dev.daily.session.iloc[0].date()), end=str(s_dev.daily.session.iloc[-1].date()))
        if sensitivity:
            frames["sensitivity"] = run_sensitivity(
                dev, cfg, plan, cache, lambda p, m: progress(0.45 + 0.3 * p, m),
                lambda n, ch, r: log.append("variant_attempted", run_id=run_id, variant=n, change=ch, status=r["status"]))
        sims: list[SimResult] = [s_dev]
        info["development"] = _phase(s_dev, s_dev2, cfg)
        s_out = s_out2 = None
        info["reuse"] = {"reused": False, "overlapping_runs": []}
        if plan.holdout:
            h0, h1 = d.sessions[plan.holdout[0].start], d.sessions[plan.holdout[-1].end]
            lock = write_lock(log, key, {
                "config": cfg.to_dict(), "data_hash": data_hash, "code_hash": code, "holdout_start": str(h0.date()),
                "holdout_end": str(h1.date()), "cutoffs": [str(d.sessions[b.cutoff].date()) for b in plan.holdout],
                "precommitted_evaluations": ["baseline costs", "doubled costs (full rerun)"],
                "policy": "The rules are fixed here. Scheduled refits may use sessions that have already elapsed, "
                          "exactly as in development; no human choice or tuning follows."})
            prev = log.overlaps(d.market_key, h0, h1, key)
            info["reuse"] = {"reused": bool(prev), "overlapping_runs": sorted({e["run_id"] for e in prev})}
            log.append("dates_examined", request_key=key, run_id=run_id, market=d.market_key, period="holdout",
                       start=str(h0.date()), end=str(h1.date()), reused=bool(prev))
            full = sealed.open_holdout(lock, key)
            hc = FormationCache(full)
            hc.prewarm(cfg, [b.cutoff for b in plan.holdout], workers)
            s_out = simulate(full, cfg, list(plan.holdout), "holdout", hc.provider(cfg),
                             progress=lambda p, m: progress(0.75 + 0.15 * p, m))
            s_out2 = simulate(full, cfg2, list(plan.holdout), "holdout", hc.provider(cfg2))
            sims.append(s_out)
        info["holdout"] = _phase(s_out, s_out2, cfg) if s_out else {}
        info["verdict"] = verdict(s_out, s_out2, info["holdout"].get("metrics", {}), cfg)
        info["status"] = plan.status
        info["limitations"] = limitations(d, cfg, mode, plan, "")
        info["candidate_family"] = s_dev.formations[-1].universe.family
        progress(0.92, "Building the current scanner snapshot")
        frames["scanner"], snap = scanner_snapshot(d, cfg)
        info["scanner_funnel"] = _clean(snap.funnel())
        frames["pair_tests"] = pd.concat([tests_frame(s.formations, s.phase) for s in sims], ignore_index=True)
        frames["universe_exclusions"] = pd.DataFrame(
            [{"phase": s.phase, **e} for s in sims for f in s.formations for e in f.universe.exclusions],
            columns=["phase", "cutoff", "security_id", "reason", "detail"])
        frames["fold_metrics"] = pd.concat([fold_metrics(s) for s in sims], ignore_index=True)
        for name, attr in (("daily_ledger", "daily"), ("trades", "trades"), ("fills", "fills"), ("orders", "orders"),
                           ("loans", "loans"), ("signals", "signals"), ("trade_daily", "trade_daily"), ("events", "events")):
            parts = [getattr(s, attr).assign(phase=s.phase) for s in sims]
            full_ = [p for p in parts if len(p)]
            frames[name] = pd.concat(full_, ignore_index=True) if full_ else parts[0]
        frames["friction"] = pd.concat([friction_table(s.daily).assign(phase=s.phase) for s in sims], ignore_index=True)
        frames["monthly_returns"] = pd.concat([monthly_returns(s.daily).assign(phase=s.phase) for s in sims], ignore_index=True)
        frames["cost_breakdown"] = _cost_breakdown(sims)
        frames["chart_prices"] = _chart_prices(d, frames["pair_tests"])
        return _finish(log, info, frames, key)
    except Exception as e:
        log.append("run_failed", request_key=key, run_id=run_id, error=f"{type(e).__name__}: {e}")
        raise


def _phase(s: SimResult, s2: SimResult, cfg: Config) -> dict:
    m = metrics(s.daily, s.trades, cfg.capital, cfg.evaluation)
    m2 = metrics(s2.daily, s2.trades, cfg.capital, cfg.evaluation)
    return {"metrics": m, "doubled_costs": {k: m2[k] for k in ("net_pnl", "total_return", "total_cost", "max_drawdown", "round_trips")},
            "bootstrap": bootstrap_mean(s.daily.net_return.to_numpy(), cfg.evaluation),
            "exclusions": exclusion_attribution(s.trades), "unresolved": s.unresolved, "incomplete_reasons": s.incomplete_reasons,
            "halted": bool((s.events.event == "drawdown_halt").any()) if len(s.events) else False,
            "max_reconciliation_error": float(s.daily.reconciliation_error.abs().max())}


def _cost_breakdown(sims: list[SimResult]) -> pd.DataFrame:
    rows = []
    for s in sims:
        rows.append((s.phase, "Bid-ask spread and slippage", s.daily.execution_drag.sum()))
        for c in [c for c in s.fills.columns if c.startswith("fee_") and c not in ("fee_total", "fee_basis")]:
            rows.append((s.phase, c.removeprefix("fee_").replace("_", " "), s.fills[c].fillna(0).sum()))
        rows.append((s.phase, "Stock borrowing", s.daily.borrow_cost.sum()))
    return pd.DataFrame(rows, columns=["phase", "component", "amount_inr"])


def _store_snapshot(d: MarketData, h: str, info: dict) -> None:
    p = cache_dir() / "snapshots" / h[:16]
    if p.exists():
        return
    p.mkdir(parents=True)
    pd.concat({k: v.stack() for k, v in d.fields.items()}, axis=1).to_parquet(p / "prices.parquet")
    for k, t in d.tables.items():
        if len(t):
            t.astype({c: str for c in t.columns if t[c].dtype == object}).to_parquet(p / f"{k}.parquet")
    (p / "manifest.json").write_text(json.dumps(_clean({k: info[k] for k in (
        "data_hash", "source", "data_span", "sessions", "schema", "exclusions", "code_hash", "packages", "config")}), indent=2))
    for f in p.iterdir():
        f.chmod(0o444)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _finish(log: ResearchLog, info: dict, frames: dict[str, pd.DataFrame], key: str) -> RunView:
    from .report import write_report

    folder = log.root / "runs" / info["run_id"]
    if folder.exists():  # only an interrupted, never-completed attempt can be here
        shutil.rmtree(folder)
    (folder / "csv").mkdir(parents=True)
    for k, f in frames.items():
        f = f.copy()
        for c in f.columns:
            if f[c].dtype == object:
                f[c] = f[c].map(lambda v: None if v is None or (np.isscalar(v) and pd.isna(v)) else str(v))
        f.to_parquet(folder / f"{k}.parquet", index=False)
        f.to_csv(folder / "csv" / f"{k}.csv", index=False)
    (folder / "run.json").write_text(json.dumps(_clean(info), indent=2, default=str))
    write_report(load_run(folder, verify=False), folder / "report.html")
    sums = {str(p.relative_to(folder)): _sha(p) for p in sorted(folder.rglob("*")) if p.is_file()}
    (folder / "checksums.json").write_text(json.dumps(sums, indent=2))
    h = info.get("holdout", {}).get("metrics", {})
    log.append("run_completed", request_key=key, run_id=info["run_id"], mode=info["mode"], verdict=info["verdict"]["code"],
               holdout_net_pnl=h.get("net_pnl"), reused=info["reuse"]["reused"])
    return load_run(folder)


def load_run(folder: Path, verify: bool = True) -> RunView:
    folder = Path(folder)
    if verify and (folder / "checksums.json").exists():
        for name, want in json.loads((folder / "checksums.json").read_text()).items():
            if not (folder / name).exists() or _sha(folder / name) != want:
                raise ValueError(f"Export integrity check failed for {name} in {folder.name}")
    return RunView(folder, json.loads((folder / "run.json").read_text()),
                   {p.stem: pd.read_parquet(p) for p in sorted(folder.glob("*.parquet"))})


def list_runs() -> list[dict]:
    out = [e for e in ResearchLog(log_dir()).entries() if e["kind"] == "run_completed"]
    return [e for e in out if (log_dir() / "runs" / e["run_id"] / "run.json").exists()][::-1]
