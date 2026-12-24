"""Plotly figures shared by the dashboard and the HTML report. Every figure reads exported rows."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from .formatting import inr

BLUE, ORANGE, AQUA, VIOLET, RED, GREY = "#257de0", "#f47230", "#00a37f", "#6a4ce2", "#c93434", "#8a8a8a"
GRID, AXIS = "#e7e7e7", "#c2c2c2"


def _fig(title: str, ytitle: str, height: int = 320, xtitle: str = "Session") -> go.Figure:
    f = go.Figure()
    f.update_layout(title=dict(text=title, font=dict(size=15)), height=height, margin=dict(l=64, r=20, t=66, b=44),
                    paper_bgcolor="#ffffff", plot_bgcolor="#ffffff", font=dict(family="system-ui, sans-serif", size=12, color="#333"),
                    legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0), hovermode="x unified")
    f.update_xaxes(title=xtitle, showgrid=False, linecolor=AXIS)
    f.update_yaxes(title=ytitle, gridcolor=GRID, zerolinecolor=AXIS)
    return f


def _line(f, x, y, name, color, dash="solid", width=2, **kw):
    f.add_trace(go.Scatter(x=x, y=y, name=name, mode="lines", line=dict(color=color, dash=dash, width=width), **kw))


def _rupees(f, values, zero: bool = False, axis: str = "y") -> None:
    """Round ticks with Indian digit grouping (d3 formats only group in thousands)."""
    v = np.asarray(values, float)
    v = v[np.isfinite(v)]
    lo, hi = (float(v.min()), float(v.max())) if len(v) else (0.0, 0.0)
    if zero:
        lo, hi = min(lo, 0.0), max(hi, 0.0)
    if hi - lo < max(1.0, 1e-4 * abs(hi)):
        pad = max(1000.0, 0.02 * abs(hi))
        lo, hi = lo - pad, hi + pad
    raw = (hi - lo) / 5
    mag = 10 ** np.floor(np.log10(raw))
    step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)
    t = np.arange(np.floor(lo / step), np.ceil(hi / step) + 1) * step
    getattr(f, f"update_{axis}axes")(tickvals=t, ticktext=[inr(x, 0) for x in t], range=[t[0], t[-1]])


def equity(d: pd.DataFrame, capital: float, title: str) -> go.Figure:
    f = _fig(title, "Equity (₹)")
    _line(f, d.session, d.gross_equity, "Before costs", ORANGE, "dot")
    _line(f, d.session, d.equity, "After all costs", BLUE)
    f.add_hline(y=capital, line=dict(color="#666", dash="dash", width=1.5), annotation_text="Flat cash", annotation_position="top right")
    _rupees(f, [d.equity.min(), d.equity.max(), d.gross_equity.min(), d.gross_equity.max(), capital])
    return f


def drawdown(d: pd.DataFrame, halt: float) -> go.Figure:
    f = _fig("Drawdown from the running peak", "Drawdown", 260)
    f.add_trace(go.Scatter(x=d.session, y=d.drawdown, name="Drawdown", mode="lines", line=dict(color=BLUE, width=2), fill="tozeroy",
                           fillcolor="rgba(37,125,224,.12)", showlegend=False))
    f.add_hline(y=-halt, line=dict(color="#666", dash="dash", width=1.5), annotation_text=f"Trading halt at -{halt:.0%}")
    f.update_yaxes(tickformat=".1%")
    return f


def rolling_vol(d: pd.DataFrame, window: int = 20) -> go.Figure:
    f = _fig(f"Rolling {window}-session volatility, annualised", "Volatility", 260)
    _line(f, d.session, d.net_return.rolling(window).std() * np.sqrt(252), "Volatility", BLUE, showlegend=False)
    f.update_yaxes(tickformat=".1%", rangemode="tozero")
    return f


def exposure(d: pd.DataFrame) -> go.Figure:
    f = _fig("Market exposure at each close", "Share of equity", 280)
    _line(f, d.session, d.gross_exposure, "Gross", BLUE)
    _line(f, d.session, d.net_exposure, "Net", ORANGE, "dot")
    f.update_yaxes(tickformat=".0%")
    return f


def _signed_bars(labels, values, title, ytitle, xtitle="", fmt="") -> go.Figure:
    f = _fig(title, ytitle, 300, xtitle)
    f.add_trace(go.Bar(x=list(labels), y=list(values), marker_color=[BLUE if v >= 0 else RED for v in values], showlegend=False))
    f.update_layout(hovermode="closest", bargap=0.35)
    if fmt:
        f.update_yaxes(tickformat=fmt)
    else:
        _rupees(f, values, zero=True)
    f.update_xaxes(type="category")
    return f


def monthly(m: pd.DataFrame) -> go.Figure:
    return _signed_bars(m.month, m.net_return, "Monthly net return", "Return", "Month", ".1%")


def by_pair(t: pd.DataFrame) -> go.Figure:
    g = t.groupby("pair").net_pnl.sum().sort_values(ascending=False)
    return _signed_bars([p.replace("|", " / ") for p in g.index], g.values, "Net P&L by pair", "Net P&L (₹)", "Pair")


def by_block(fm: pd.DataFrame) -> go.Figure:
    return _signed_bars([str(b) for b in fm.block], fm.net_pnl, "Net P&L by 63-session block", "Net P&L (₹)", "Block")


def costs(c: pd.DataFrame) -> go.Figure:
    c = c.sort_values("amount_inr").replace({"component": {"fee bundle proxy": "Fees (flat proxy)"}})
    f = _fig("Where the costs came from", "", 90 + 38 * len(c), "₹")
    f.add_trace(go.Bar(y=c.component, x=c.amount_inr, orientation="h", marker_color=BLUE, showlegend=False,
                       text=[inr(v, 0) for v in c.amount_inr], textposition="outside", cliponaxis=False, textfont=dict(size=12)))
    _rupees(f, list(c.amount_inr) + [1.15 * c.amount_inr.max()], zero=True, axis="x")
    f.update_xaxes(showticklabels=False, title="")  # every bar carries its own value
    f.update_layout(hovermode="closest", bargap=0.4)
    f.update_yaxes(automargin=True)
    return f


def turnover(d: pd.DataFrame) -> go.Figure:
    f = _fig("Cumulative turnover", "Turnover (₹)", 260)
    _line(f, d.session, d.turnover.cumsum(), "Turnover", BLUE, showlegend=False)
    _rupees(f, d.turnover.cumsum(), zero=True)
    return f


def rebased(px: pd.DataFrame, y: str, x: str, start, end) -> go.Figure:
    f = _fig("Total-return index, both stocks rebased to 100", "Index (start = 100)")
    for s, c, dash in ((y, BLUE, "solid"), (x, ORANGE, "dot")):
        p = px[(px.security_id == s) & px.session.between(start, end)]
        if len(p):
            _line(f, p.session, 100 * p.signal / p.signal.dropna().iloc[0], s, c, dash)
    return f


def residual(sig: pd.DataFrame) -> go.Figure:
    f = _fig("Residual gap from the frozen model of each block", "Log-price gap", 260)
    for k, (b, g) in enumerate(sig.groupby("block")):
        _line(f, g.session, g.spread, "Residual", BLUE, showlegend=False)
    f.add_hline(y=0, line=dict(color="#666", width=1))
    return f


def zscore(sig: pd.DataFrame, trades: pd.DataFrame, fills: pd.DataFrame, cfg: dict) -> go.Figure:
    f = _fig("Z-score, decisions and fills", "z", 400)
    for b, g in sig.groupby("block"):  # a new block means a new model, so lines are never joined
        _line(f, g.session, g.z, "z-score", BLUE, showlegend=False)
    for v, lab in ((cfg["entry_z"], "entry"), (cfg["exit_z"], "exit"), (cfg["stop_z"], "stop")):
        for s in (1, -1):
            f.add_hline(y=s * v, line=dict(color={"entry": "#666", "exit": "#aaa", "stop": RED}[lab], dash="dash", width=1.2),
                        annotation_text=f"{lab} {s * v:g}", annotation_font_size=10)
    zmap = sig.drop_duplicates("session", keep="last").set_index("session").z
    for t in trades.itertuples():
        f.add_vrect(x0=t.entry_session, x1=t.exit_session if pd.notna(t.exit_session) else sig.session.max(),
                    fillcolor=BLUE if t.direction == "long_spread" else ORANGE, opacity=0.09, line_width=0)
    for col, zc, name, sym, c in (("decision_session", "entry_z", "Entry decision", "circle-open", BLUE),
                                  ("exit_decision_session", "exit_z", "Exit decision", "x-thin-open", VIOLET)):
        t = trades.dropna(subset=[col])
        if len(t):
            f.add_trace(go.Scatter(x=t[col], y=t[zc], mode="markers", name=name, text=t.trade_id,
                                   marker=dict(symbol=sym, size=10, color=c, line=dict(width=2, color=c))))
    if len(fills):
        g = fills.drop_duplicates(["trade_id", "session", "purpose"])
        f.add_trace(go.Scatter(x=g.session, y=[zmap.get(s, np.nan) for s in g.session], mode="markers", name="Fill (at the open)",
                               text=g.trade_id + " " + g.purpose, marker=dict(symbol="diamond", size=8, color=AQUA)))
    f.update_layout(hovermode="closest")
    return f


def pair_pnl(td: pd.DataFrame, sessions: pd.Series) -> go.Figure:
    f = _fig("Cumulative net P&L of this pair", "Net P&L (₹)", 260)
    if len(td):
        p = td.pivot_table(index="session", columns="trade_id", values="cum_net_pnl")
        p = p.reindex(pd.DatetimeIndex(sorted(set(sessions) | set(p.index)))).ffill().fillna(0).sum(axis=1)  # flat while idle
        _line(f, p.index, p.values, "Net P&L", BLUE, showlegend=False)
        _rupees(f, p.values, zero=True)
    return f
