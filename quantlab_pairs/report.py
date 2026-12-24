"""Self-contained HTML research report (Plotly is embedded; it opens offline)."""
from __future__ import annotations

import hashlib
import json
from html import escape
from pathlib import Path

import pandas as pd

from . import charts
from .evaluation import FORMULAS
from .explain import answer_facts, bootstrap_text, headline, limitation_text, limited_text, metric_rows, reason_text, walkthrough
from .formatting import inr, num, pct

CSS = """
:root{color-scheme:light}body{font:16px/1.6 system-ui,sans-serif;color:#1d1d1d;background:#fafaf8;margin:0}
main{max-width:1040px;margin:0 auto;padding:28px 18px 70px}h1{font-size:28px;line-height:1.25;margin:.2em 0}h2{font-size:21px;margin:2.2em 0 .5em}
h3{font-size:17px;margin:1.6em 0 .3em}.mode{padding:10px 14px;border:1px solid #c98a00;background:#fff6df;border-radius:8px}
.mode.demo{border-color:#6a4ce2;background:#f1eefe}.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(215px,1fr));gap:10px;margin:18px 0}
.facts div{background:#fff;border:1px solid #e2e2de;border-radius:8px;padding:10px 12px}.facts span{display:block;font-size:13px;color:#5b5b5b}
.facts b{font-size:17px;font-variant-numeric:tabular-nums}.scroll{overflow-x:auto}table{border-collapse:collapse;font-size:13px;background:#fff;width:100%}
th,td{padding:6px 9px;border-bottom:1px solid #e8e8e4;text-align:left;white-space:nowrap}th{background:#f3f3ef}td.n{text-align:right;font-variant-numeric:tabular-nums}
.warn{border-left:3px solid #c98a00;padding-left:12px}.fig{background:#fff;border:1px solid #e2e2de;border-radius:8px;margin:12px 0}
small,.note{color:#5b5b5b;font-size:14px}dt{font-weight:600;margin-top:10px}dd{margin:0;white-space:pre-line}
"""


def table(df: pd.DataFrame, limit: int = 300) -> str:
    if df is None or df.empty:
        return "<p class='note'>No rows.</p>"
    head = "".join(f"<th>{escape(str(c))}</th>" for c in df.columns)
    body = []
    for r in df.head(limit).itertuples(index=False):
        cells = []
        for v in r:
            isn = isinstance(v, (int, float)) and not isinstance(v, bool)
            txt = "N/A" if v is None or (not isinstance(v, str) and pd.isna(v)) else (
                f"{v:%d %b %Y}" if isinstance(v, pd.Timestamp) else f"{v:,.4g}" if isinstance(v, float) else str(v))
            cells.append(f"<td{' class=n' if isn or txt[:1] in '₹+-' else ''}>{escape(txt)}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    more = f"<p class='note'>Showing {limit} of {len(df)} rows; the CSV export has all of them.</p>" if len(df) > limit else ""
    return f"<div class='scroll'><table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>{more}"


def tidy(df: pd.DataFrame) -> pd.DataFrame:
    """Dates without clock times and column names without underscores. Display only."""
    o = df.copy()
    for c in o.columns:
        if pd.api.types.is_datetime64_any_dtype(o[c]):
            o[c] = o[c].dt.date
        elif o[c].dtype == object or pd.api.types.is_string_dtype(o[c]):
            o[c] = o[c].fillna("").astype(str).str.replace("|", " / ", regex=False)
    return o.rename(columns=lambda c: str(c).replace("_", " "))


def trades_display(t: pd.DataFrame) -> pd.DataFrame:
    if t.empty:
        return t
    o = pd.DataFrame({"Trade": t.trade_id, "Pair": t.pair, "Direction": t.direction.str.replace("_", " "), "Entered": t.entry_session,
                      "Exited": t.exit_session, "Exit reason": t.exit_reason.fillna("").str.replace("_", " ")})
    for lab, c in (("Net P&L", "net_pnl"), ("Gross P&L", "gross_pnl"), ("Slippage", "execution_drag"), ("Fees", "explicit_fees"),
                   ("Borrowing", "borrow_cost")):
        o[lab] = [inr(v, sign="P&L" in lab) for v in t[c]]
    return tidy(o.assign(**{"Entry z": t.entry_z.round(3), "Exit z": t.exit_z.round(3), "Sessions held": t.held_sessions,
                            "Y shares": t.qty_y, "X shares": t.qty_x, "Block": t.block}))


def friction_display(f: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"Scenario (same fills)": f.scenario, "Gross": [inr(v) for v in f.gross_pnl],
                         "Costs": [inr(v) for v in f.total_cost], "Net": [inr(v, sign=True) for v in f.net_pnl]})


def folds_display(f: pd.DataFrame) -> pd.DataFrame:
    return tidy(pd.DataFrame({"Block": f.block, "Formation close": f.cutoff, "Scored from": f.start, "to": f.end,
                         "Eligible stocks": f.eligible_names, "Pairs tested": f.candidate_pairs, "Raw p ≤ 0.05": f.raw_p_below_5pct,
                         "Adjusted p ≤ 0.05": f.adjusted_p_pass, "Qualified": f.qualified, "Selected": f.selected,
                         "Round trips": f.round_trips, "Net P&L": [inr(v, sign=True) for v in f.net_pnl]}))


def sensitivity_display(s: pd.DataFrame) -> pd.DataFrame:
    g = lambda c: s[c] if c in s else pd.Series([None] * len(s))  # noqa: E731
    return pd.DataFrame({"Variant": s.variant, "Status": s.status, "Detail": g("detail"), "Round trips": g("round_trips"),
                         "Net P&L": [inr(v, sign=True) for v in g("net_pnl")], "Net return": [pct(v) for v in g("total_return")],
                         "Sharpe": [num(v) for v in g("sharpe")], "Max drawdown": [pct(v) for v in g("max_drawdown")],
                         "Without best pair": [inr(v) for v in g("net_without_best_pair")],
                         "Without best trade": [inr(v) for v in g("net_without_best_trade")]})


def rejection_counts(p: pd.DataFrame) -> pd.DataFrame:
    if p.empty:
        return pd.DataFrame(columns=["Rejection reason", "Pair tests"])
    s = p.reasons.fillna("").str.split("; ").explode()
    c = s[s != ""].value_counts()
    return pd.DataFrame({"Rejection reason": [reason_text(k) for k in c.index], "Code": c.index, "Pair tests": c.values})


def write_report(v, path: Path) -> None:
    i, h = v.info, []
    first = [True]

    def fig(f):
        h.append("<div class='fig'>" + f.to_html(full_html=False, include_plotlyjs="inline" if first[0] else False,
                                                 config={"displaylogo": False, "responsive": True}) + "</div>")
        first[0] = False

    demo = i["mode"] == "synthetic_demo"
    h.append(f"<p class='mode{' demo' if demo else ''}'><b>{escape(i['mode_label'])}</b>. "
             f"{escape(limitation_text(v))}</p>")
    h.append("<p class='note'>Did the portfolio make money after every cost on data excluded from strategy design?</p>")
    h.append(f"<h1>{escape(headline(v))}</h1>")
    if i["reuse"].get("reused"):
        h.append("<p class='warn'><b>Reused test period - exploratory.</b> Earlier runs already scored some of these dates "
                 f"({escape(', '.join(i['reuse']['overlapping_runs']))}), so this is not independent evidence.</p>")
    if limited_text(v):
        h.append(f"<p class='warn'><b>Limited evidence:</b> {escape(limited_text(v))}.</p>")
    h.append("<div class='facts'>" + "".join(f"<div><span>{escape(a)}</span><b>{escape(b)}</b></div>" for a, b in answer_facts(v)) + "</div>")
    h.append(f"<p><b>Largest limitation.</b> {escape(limitation_text(v))}</p>")
    if i.get("blocked_reasons"):
        h.append("<h2>Why it did not run</h2><ul>" + "".join(f"<li>{escape(x)}</li>" for x in i["blocked_reasons"]) + "</ul>")
    else:
        title, steps = walkthrough(v)
        h.append(f"<h2>{escape(title)}</h2><dl>" + "".join(f"<dt>{escape(a)}</dt><dd>{escape(b)}</dd>" for a, b in steps) + "</dl>")
    for ph, name in (("holdout", "Final test"), ("development", "Development period (used to check the design; not evidence)")):
        s = i.get(ph)
        if not s:
            continue
        d, t = v.daily_ledger[v.daily_ledger.phase == ph], v.trades[v.trades.phase == ph] if len(v.trades) else v.trades
        fm = v.fold_metrics[v.fold_metrics.phase == ph]
        h.append(f"<h2>{name}</h2>")
        if s["halted"]:
            h.append("<p class='warn'>The 5% drawdown rule stopped new trading during this period.</p>")
        fig(charts.equity(d, i["config"]["capital"], "Portfolio equity, idle cash included"))
        if len(t):
            fig(charts.drawdown(d, i["config"]["risk"]["drawdown_halt"]))
            fig(charts.exposure(d))
            fig(charts.by_pair(t))
            fig(charts.costs(v.cost_breakdown[v.cost_breakdown.phase == ph]))
        h.append("<h3>By block</h3>" + table(folds_display(fm)))
        h.append("<h3>Performance</h3>" + table(metric_rows(s["metrics"])))
        h.append(f"<p class='note'>{escape(bootstrap_text(s['bootstrap']))}</p>")
        h.append("<h3>Same fills, different costs</h3>" + table(friction_display(v.friction[v.friction.phase == ph])))
        x = s["exclusions"]
        if x["best_pair"]:
            h.append(f"<p>Without the best pair ({escape(x['best_pair'].replace('|', ' / '))}) net P&amp;L would be "
                     f"{inr(x['net_without_best_pair'])}; without the best single trade, {inr(x['net_without_best_trade'])}.</p>")
        h.append("<h3>Trades</h3>" + table(trades_display(t)))
    if "sensitivity" in v.frames:
        s = v.sensitivity
        h.append("<h2>What if one setting were different? (development data only)</h2><p class='note'>Every variant ran on the same "
                 "dates. None was used to change the primary model.</p>" + table(sensitivity_display(s)))
    if "pair_tests" in v.frames:
        h.append("<h2>Why pairs were rejected</h2>" + table(rejection_counts(v.pair_tests)))
    h.append("<h2>All limitations</h2><ul>" + "".join(f"<li>{escape(x)}</li>" for x in i["limitations"]) + "</ul>")
    h.append(f"<p class='note'>{escape(i['benchmark'])}</p>")
    if len(v.data_issues):
        h.append("<h2>Data problems found</h2>" + table(v.data_issues.groupby(["issue", "action"]).size().rename("rows").reset_index()))
    h.append("<h2>Formulas</h2><dl>" + "".join(f"<dt>{escape(k.replace('_', ' '))}</dt><dd>{escape(x)}</dd>" for k, x in FORMULAS.items()) + "</dl>")
    c, src = i["config"], i["source"]
    meta = [("Run", i["run_id"]), ("Created (UTC)", i["created_at_utc"]), ("Provider", src.get("provider")), ("Price basis", src.get("price_basis")),
            ("Calendar", src.get("calendar")), ("Data span", f"{i['data_span'][0]} to {i['data_span'][1]} ({i['sessions']} sessions)"),
            ("Securities", ", ".join(i["securities"][:40])), ("Data hash", i["data_hash"]), ("Code hash", i["code_hash"]),
            ("Config hash", i["config_hash"]), ("Costs", str(c["cost"])), ("Packages", str(i["packages"])), ("Test-period log", i["log_caveat"])]
    h.append("<h2>Run record</h2>" + table(pd.DataFrame(meta, columns=["Item", "Value"]).astype(str)))
    h.append("<p class='note'>Historical simulation for study. It is not a recommendation to buy or sell anything.</p>")
    path.write_text("<!doctype html><html lang='en'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
                    f"<title>Pairs Trading report</title><style>{CSS}</style><main>{''.join(h)}</main></html>")


def rebuild_report(folder: Path) -> Path:
    """Re-render one stored run's page after wording or chart changes. No result file is touched."""
    from .service import load_run

    v = load_run(folder)  # verifies every checksum first
    p = folder / "report.html"
    write_report(v, p)
    sums = json.loads((folder / "checksums.json").read_text())
    sums["report.html"] = hashlib.sha256(p.read_bytes()).hexdigest()
    (folder / "checksums.json").write_text(json.dumps(sums, indent=2))
    return p
