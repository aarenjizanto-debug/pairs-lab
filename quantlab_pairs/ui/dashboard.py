"""Streamlit dashboard. It starts runs through service.run_experiment and shows exported rows only."""
from __future__ import annotations

import io
import json
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from quantlab_pairs import charts, service  # noqa: E402
from quantlab_pairs.config import MODE_ALIASES, Config, config_from_dict, for_mode  # noqa: E402
from quantlab_pairs.evaluation import FORMULAS  # noqa: E402
from quantlab_pairs.explain import (answer_facts, bootstrap_text, explain_trade, headline, limitation_text,  # noqa: E402
                                    limited_text, metric_rows, reason_text,  # noqa: E402
                                    walkthrough)
from quantlab_pairs.formatting import inr  # noqa: E402
from quantlab_pairs.ui import public  # noqa: E402
from quantlab_pairs.report import (folds_display, friction_display, rejection_counts, sensitivity_display,  # noqa: E402
                                   tidy, trades_display)

SOURCES = {"Real NSE data (current watchlist)": "yahoo", "Real NSE data (48 large stocks, slower)": "yahoo50", "Import CSV or Parquet": "bundle",
           "NSE bhavcopy folder": "bhavcopy", "Synthetic demo (offline)": "demo"}
if public.ENABLED:
    SOURCES = {"Synthetic demo": "demo", "Upload your own CSV files": "bundle"}
PHASES = {"Final test": "holdout", "Development": "development"}

st.set_page_config(page_title="Pairs Trading - QuantLab India", layout="wide")
st.markdown("<style>[data-testid='stMetricValue']{font-size:1.35rem}[data-testid='stMetricValue'],[data-testid='stMetricValue'] *{white-space:normal!important;overflow:visible!important;text-overflow:clip!important}"
            ".block-container{padding-top:2.2rem;max-width:1240px}</style>", unsafe_allow_html=True)


if public.ENABLED:
    public.install()
    public.enter(st.session_state)


@st.cache_data(show_spinner=False, max_entries=40, ttl=3600)
def _load(folder: str):
    v = service.load_run(Path(folder))
    return v.info, v.frames


def view_of(run_id: str) -> service.RunView:
    folder = service.log_dir() / "runs" / run_id
    info, frames = _load(str(folder))
    return service.RunView(folder, info, frames)


def save_uploads(files) -> str:
    folder = service.cache_dir() / "uploads" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    folder.mkdir(parents=True)
    for f in files:
        (folder / Path(f.name).name).write_bytes(f.getvalue())
    return str(folder)


def sidebar() -> None:
    with st.sidebar:
        st.title("Pairs Trading")
        st.caption("Historical simulation only. This module cannot place orders.")
        src = SOURCES[st.selectbox("Data", list(SOURCES), key="source")]
        path = tables = None
        files = []
        if src == "bundle":
            files = st.file_uploader("prices.csv or .parquet, plus any dated tables", accept_multiple_files=True,
                                     type=["csv", "json"] if public.ENABLED else ["csv", "parquet", "json"])
            if not public.ENABLED:
                path = st.text_input("Or a local folder path") or None
        elif src == "bhavcopy":
            path = st.text_input("Folder of bhavcopy .csv or .zip files") or None
            tables = st.text_input("Folder of dated tables (optional)") or None
        strict = src != "demo" and st.checkbox("Require documented borrowing", key="strict",
                                               help="Blocks the run when dated borrowing, margin, universe or fee records are missing.")
        capital = st.number_input("Starting capital (₹)", min_value=10_000.0, value=1_000_000.0, step=50_000.0, format="%.0f")
        with st.expander("More settings"):
            allp = st.checkbox("Exploratory: test pairs across sectors")
            wl = st.text_input("Custom watchlist (comma-separated)")
            refresh = src in ("yahoo", "yahoo50") and st.checkbox("Download a new data snapshot")
            sens = st.checkbox("Run development sensitivity tests", value=True)
            base = Config().to_dict()
            txt = json.dumps(base, indent=1)
            if not public.ENABLED:
                txt = st.text_area("Full configuration (JSON)", txt, height=220)
        if st.button("Run backtest", type="primary", width="stretch", key="run"):
            bar = st.progress(0.0, "Loading data")
            step = lambda p, m: bar.progress(min(max(p, 0.0), 1.0), m)  # noqa: E731
            slot = public.ENABLED and public.RUN_SLOT.acquire(timeout=120)
            try:
                if public.ENABLED and not slot:
                    raise public.PublicLimit("The website is busy. Please try again in a minute.")
                if public.ENABLED and src == "bundle":
                    public.check_uploads(files)
                cfg = config_from_dict(json.loads(txt)).with_(capital=float(capital))
                u = {}
                if allp:
                    u["pair_family"] = "all_pairs"
                if wl.strip():
                    u["watchlist"] = tuple(x.strip() for x in wl.split(",") if x.strip())
                if u:
                    cfg = cfg.with_(universe=u)
                if src != "demo":
                    cfg = for_mode(cfg, MODE_ALIASES["strict" if strict else "assumptions"])
                if files:
                    path = save_uploads(files)
                loaded = service.load_source(src, cfg, path, tables, refresh, step)
                if public.ENABLED:
                    public.check_loaded(loaded.data)
                v = service.run_experiment(loaded, cfg, sensitivity=sens, progress=step)
                st.session_state.run_id = v.info["run_id"]
                st.session_state.repeated = v.repeated
                bar.empty()
            except Exception as e:  # shown to the user; the research log already holds the failure
                bar.empty()
                st.error(f"The run did not complete. {public.clean_error(e) if public.ENABLED else e}")
            finally:
                if slot:
                    public.RUN_SLOT.release()
        runs = service.list_runs()
        if runs:
            ids = list(dict.fromkeys(r["run_id"] for r in runs))
            when = {r["run_id"]: r["at_utc"][:10] for r in runs}
            first = next((k for k, r in enumerate(ids) if not r.startswith("strict")), 0)  # open on a run with results
            cur = st.session_state.get("run_id")
            pick = st.selectbox("Open a past run", ids, index=ids.index(cur) if cur in ids else first,
                                format_func=lambda r: {"demo": "Demo", "hist": "Historical", "strict": "Documented"}[r.split("-")[0]]
                                + f" {r.split('-')[1][:6]} ({when[r]})")
            if pick != cur:
                st.session_state.repeated = False
            st.session_state.run_id = pick


def header(v) -> None:
    i = v.info
    demo = i["mode"] == "synthetic_demo"
    box = st.info if demo else st.warning
    box(f"**{i['mode_label']}.** {limitation_text(v)}")
    if i["reuse"].get("reused"):
        st.error("**Reused test period - exploratory.** Earlier runs already scored some of these dates: "
                 + ", ".join(i["reuse"]["overlapping_runs"]) + ". This is not independent evidence.")
    if st.session_state.get("repeated"):
        st.caption("Identical request. This is the first stored result, unchanged.")


def answer(v) -> None:
    i, h = v.info, v.info.get("holdout") or {}
    st.caption("Did the portfolio make money after every cost on data excluded from strategy design?")
    st.header(headline(v))
    if limited_text(v):
        st.markdown(f"**Limited evidence:** {limited_text(v)}.")
    for x in i.get("blocked_reasons", []):
        st.markdown(f"- Missing: {x}")
    facts = answer_facts(v)
    for k in range(0, len(facts), 3):
        for c, (a, b) in zip(st.columns(3), facts[k:k + 3]):
            c.metric(a, b)
    if h:
        d = v.daily_ledger[v.daily_ledger.phase == "holdout"]
        st.plotly_chart(charts.equity(d, i["config"]["capital"], "Final test: portfolio equity, idle cash included"),
                        width="stretch", key="a_eq")
    if not i.get("blocked_reasons"):
        title, steps = walkthrough(v)
        with st.expander(title, expanded=not h or not h["metrics"]["round_trips"]):
            show_steps(steps)
    st.subheader("Limitations")
    for x in i["limitations"]:
        st.markdown(f"- {x}")
    st.caption(i["benchmark"])


def show(df: pd.DataFrame, empty: str) -> None:
    if len(df):
        st.dataframe(df, hide_index=True, width="stretch")
    else:
        st.info(empty)


def show_steps(steps) -> None:
    for a, b in steps:
        st.markdown(f"**{a}**")
        st.markdown(b.replace("\n", "  \n"))


def scanner(v) -> None:
    if "scanner" not in v.frames:
        st.info("The scanner is empty because this run was blocked.")
        return
    s, f = v.scanner, v.info["scanner_funnel"]
    st.markdown(f"As of the close on **{f['cutoff']}**. This snapshot was built after the evaluation and played no part in it. "
                "The simulated action is not a recommendation.")
    for c, (a, k) in zip(st.columns(6), (("Eligible stocks", "eligible_names"), ("Pairs tested", "candidate_pairs"),
                                         ("Raw p ≤ 0.05", "raw_p_below_5pct"), ("Adjusted p ≤ 0.05", "adjusted_p_pass"),
                                         ("Qualified", "qualified"), ("Selected", "selected"))):
        c.metric(a, f[k])
    if s.empty:
        st.info("No stock pairs were eligible at this date.")
        return
    o = s.assign(pair=s.pair.str.replace("|", " / "), reasons=[reason_text(r) if r else "" for r in s.reasons.fillna("")],
                 cost=[inr(x) for x in s.estimated_four_fill_cost])
    st.dataframe(o[["pair", "status", "beta", "half_life", "p_raw", "p_adjusted", "z", "return_corr", "simulated_action", "cost",
                    "borrowing", "reasons"]].sort_values("p_raw"), hide_index=True, width="stretch",
                 column_config={"cost": "Est. four-fill cost", "half_life": st.column_config.NumberColumn("half-life", format="%.1f"),
                                **{k: st.column_config.NumberColumn(format="%.4f") for k in ("beta", "p_raw", "p_adjusted")},
                                "z": st.column_config.NumberColumn("z-score", format="%.2f"),
                                "return_corr": st.column_config.NumberColumn("return correlation", format="%.2f")})
    st.caption("Cost assumes a full-size pair held for 14 nights. Correlation is context only and never selects a pair.")
    st.subheader("Historical formation dates")
    ph = PHASES[st.radio("Period", list(PHASES), horizontal=True, key="scan_ph")]
    fm = v.fold_metrics[v.fold_metrics.phase == ph]
    if fm.empty:
        st.info("This period was not run.")
        return
    st.dataframe(folds_display(fm), hide_index=True, width="stretch")
    cut = st.selectbox("Formation close", list(fm.cutoff.dt.date.astype(str)), key="scan_cut")
    t = v.pair_tests[(v.pair_tests.phase == ph) & (v.pair_tests.cutoff == pd.Timestamp(cut))]
    st.dataframe(tidy(t[["pair", "selected", "rank", "beta", "half_life", "eg_stat", "p_raw", "p_adjusted", "beta_drift", "n_obs", "sector",
                    "reasons"]].sort_values("p_raw")), hide_index=True, width="stretch")
    st.dataframe(rejection_counts(t), hide_index=True, width="stretch")


def pairs(v) -> None:
    if "trades" not in v.frames:
        st.info("No pairs to show because this run was blocked.")
        return
    ph = PHASES[st.radio("Period", list(PHASES), horizontal=True, key="pair_ph")]
    sig = v.signals[v.signals.phase == ph] if len(v.signals) else v.signals
    if sig.empty:
        st.info("No pair was selected in this period, so there is no z-score history or trade.")
        show_steps(walkthrough(v)[1])
        return
    tr = v.trades[(v.trades.phase == ph) & (v.trades.fills > 0)] if len(v.trades) else v.trades
    n = tr.groupby("pair").size().to_dict() if len(tr) else {}
    opts = sorted(sig.pair.unique(), key=lambda p: (-n.get(p, 0), p))
    pair = st.selectbox("Pair", opts, format_func=lambda p: f"{p.replace('|', ' / ')} ({n.get(p, 0)} trades)", key="pair")
    s, y, x = sig[sig.pair == pair], *pair.split("|")
    t = tr[tr.pair == pair] if len(tr) else tr
    fl = v.fills[(v.fills.pair == pair) & (v.fills.phase == ph)] if len(v.fills) else v.fills
    a, b = s.session.min(), s.session.max()
    st.plotly_chart(charts.zscore(s, t, fl, v.info["config"]["signal"]), width="stretch", key="p_z")
    st.caption("Shading marks holding intervals: blue for long spread, orange for short spread. Gaps separate blocks with different models.")
    l, r = st.columns(2)
    l.plotly_chart(charts.rebased(v.chart_prices, y, x, a, b), width="stretch", key="p_r")
    r.plotly_chart(charts.residual(s), width="stretch", key="p_e")
    if t.empty:
        st.info("This pair was selected but never traded.")
        return
    td = v.trade_daily[(v.trade_daily.pair == pair) & (v.trade_daily.phase == ph)]
    st.plotly_chart(charts.pair_pnl(td, s.session), width="stretch", key="p_n")
    st.subheader("Trades")
    st.caption("Select a row to explain that trade.")
    ev = st.dataframe(trades_display(t), hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row", key=f"t_{ph}_{pair}")
    rows = ev.selection.rows if ev and ev.selection else []
    tid = t.trade_id.iloc[rows[0] if rows else 0]
    st.markdown(f"#### Trade {tid} explained")
    show_steps(explain_trade(v, tid))
    st.dataframe(tidy(fl[fl.trade_id == tid].dropna(axis=1, how="all")), hide_index=True, width="stretch")


def portfolio(v) -> None:
    if "daily_ledger" not in v.frames:
        st.info("No portfolio to show because this run was blocked.")
        return
    lab = st.radio("Period", list(PHASES), horizontal=True, key="port_ph")
    ph, i = PHASES[lab], v.info
    d = v.daily_ledger[v.daily_ledger.phase == ph]
    if d.empty:
        st.info("This period was not run.")
        return
    if ph == "development":
        st.caption("Development results were used to check the design. They are not evidence that the strategy works.")
    t = v.trades[v.trades.phase == ph] if len(v.trades) else v.trades
    fm, s, C = v.fold_metrics[v.fold_metrics.phase == ph], i[ph], i["config"]
    st.plotly_chart(charts.equity(d, C["capital"], f"{lab}: gross and net equity"), width="stretch", key="f1")
    if len(t):
        l, r = st.columns(2)
        l.plotly_chart(charts.drawdown(d, C["risk"]["drawdown_halt"]), width="stretch", key="f2")
        r.plotly_chart(charts.rolling_vol(d), width="stretch", key="f3")
        l, r = st.columns(2)
        l.plotly_chart(charts.exposure(d), width="stretch", key="f4")
        r.plotly_chart(charts.turnover(d), width="stretch", key="f5")
        l, r = st.columns(2)
        l.plotly_chart(charts.by_pair(t), width="stretch", key="f6")
        r.plotly_chart(charts.by_block(fm), width="stretch", key="f7")
        l, r = st.columns(2)
        l.plotly_chart(charts.monthly(v.monthly_returns[v.monthly_returns.phase == ph]), width="stretch", key="f8")
        r.plotly_chart(charts.costs(v.cost_breakdown[v.cost_breakdown.phase == ph]), width="stretch", key="f9")
    else:
        st.info("Nothing traded in this period, so the portfolio stayed in cash.")
    l, r = st.columns(2)
    l.subheader("Performance")
    l.dataframe(metric_rows(s["metrics"]), hide_index=True, width="stretch", height=670)
    r.subheader("Same fills, different costs")
    r.dataframe(friction_display(v.friction[v.friction.phase == ph]), hide_index=True, width="stretch")
    r.markdown(f"Full rerun with doubled costs: **{inr(s['doubled_costs']['net_pnl'], sign=True)}**, "
               f"{s['doubled_costs']['round_trips']} round trips.")
    x = s["exclusions"]
    if x["best_pair"]:
        r.markdown(f"Without the best pair ({x['best_pair'].replace('|', ' / ')}): **{inr(x['net_without_best_pair'])}**. "
                   f"Without the best trade: **{inr(x['net_without_best_trade'])}**.")
    r.caption(bootstrap_text(s["bootstrap"]))
    with st.expander("Formulas"):
        st.table(pd.DataFrame(FORMULAS.items(), columns=["Measure", "Formula"]))
    st.subheader("Rejected and cancelled orders")
    o = v.orders[(v.orders.phase == ph) & v.orders.status.isin(["rejected", "cancelled"])] if len(v.orders) else v.orders
    show(tidy(o[["order_id", "pair", "kind", "decision_session", "z", "reason", "status", "status_reason", "qty_y", "qty_x"]].assign(
        status_reason=[reason_text(r) for r in o.status_reason])), "None in this period.")
    st.subheader("Trade ledger")
    show(trades_display(t), "No trades.")


def development(v) -> None:
    st.markdown("Each variant changes one setting and runs on the same development dates. The final test is never used here, and "
                "the primary model is never changed to match a better variant.")
    if "sensitivity" not in v.frames:
        st.info("Sensitivity tests were not run for this result.")
        return
    st.dataframe(sensitivity_display(v.sensitivity), hide_index=True, width="stretch")


def data_tab(v) -> None:
    i, src = v.info, v.info["source"]
    st.markdown(f"**Provider:** {src.get('provider')}  \n**Price basis:** {src.get('price_basis')}  \n"
                f"**Span:** {i['data_span'][0]} to {i['data_span'][1]}, {i['sessions']:,} sessions, {len(i['securities'])} stocks")
    for n in i["notes"]:
        st.warning(n)
    st.subheader("Rows and sessions rejected")
    show(tidy(v.data_issues), "No data problems were found.")
    if src.get("split_evidence"):
        ev = [{"security": s, **e} for s, es in src["split_evidence"].items() for e in es]
        if ev:
            st.subheader("Split-basis checks")
            st.dataframe(pd.DataFrame(ev), hide_index=True, width="stretch")
    st.subheader("Import templates")
    t = ROOT / "templates" / "sample_bundle"
    if t.exists():
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for p in sorted(t.iterdir()):
                z.write(p, p.name)
        st.download_button("Download sample input files", buf.getvalue(), "pairs_trading_templates.zip")
    st.subheader("Resolved configuration")
    st.json(i["config"], expanded=False)


def exports(v) -> None:
    if public.ENABLED:
        st.caption("Your runs are private to this browser tab and are deleted within a few hours. Download anything you want to keep.")
    else:
        st.markdown(f"Run folder: `{v.folder}`")
    l, r = st.columns(2)
    l.download_button("Download HTML report", (v.folder / "report.html").read_bytes(), f"{v.info['run_id']}.html", "text/html")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in [v.folder / "run.json", v.folder / "checksums.json", *sorted((v.folder / "csv").iterdir())]:
            z.write(p, p.name)
    r.download_button("Download all tables (CSV)", buf.getvalue(), f"{v.info['run_id']}.zip")
    st.subheader("Run history")
    st.dataframe(pd.DataFrame(service.list_runs())[["at_utc", "run_id", "mode", "verdict", "holdout_net_pnl", "reused"]],
                 hide_index=True, width="stretch")
    st.caption(v.info["log_caveat"])
    with st.expander("Append-only experiment log"):
        e = service.ResearchLog(service.log_dir()).entries()
        st.dataframe(pd.DataFrame([{k: str(x.get(k, "")) for k in ("seq", "at_utc", "kind", "run_id", "variant", "period", "status")}
                                   for x in e]), hide_index=True, width="stretch")


sidebar()
if public.ENABLED:
    with st.sidebar:
        st.caption("Free to use, for study only. © 2026 Aaren Jizanto (QuantLab India). Not investment advice, and not a recommendation to buy or sell. "
                   "Do not upload confidential data." + (f" [Source code]({public.SOURCE_URL})" if public.SOURCE_URL else ""))
if not st.session_state.get("run_id"):
    st.header("No backtest has been run yet")
    st.markdown("Choose a data source on the left and select **Run backtest**. The synthetic demo works offline and takes about a "
                "minute." + ("" if public.ENABLED else " Real data needs an internet connection the first time."))
else:
    view = view_of(st.session_state.run_id)
    header(view)
    for tab, fn in zip(st.tabs(["Answer", "Scanner", "Pairs and trades", "Portfolio", "Development tests", "Data", "Exports and history"]),
                       (answer, scanner, pairs, portfolio, development, data_tab, exports)):
        with tab:
            fn(view)
