"""Builds the data files for the public website from verified runs. Nothing on the site is typed by hand.

Raw provider prices are never written: the real-data file holds only statistics this engine derived.
Usage: .venv/bin/python build_site.py [run folder]   (needs the yahoo50 run and its snapshot)
       .venv/bin/python build_site.py --pages        (pages only, from the data files already built)"""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from quantlab_pairs import service, web
from quantlab_pairs.data import yahoo
from quantlab_pairs.data.model import action_maps
from quantlab_pairs.data.synthetic import generate_prices, synthetic_market
from site_stocks import EXCLUDED, NOTES, SECTORS, STOCKS, slug

ROOT = Path(__file__).parent
SITE = ROOT / "site"
# Everything web.py needs. The live feed, exporters and dashboard stay out of the browser.
ENGINE = ["__init__.py", "config.py", "costs.py", "engine.py", "evaluation.py", "ledger.py", "protocol.py", "sensitivity.py",
          "signals.py", "sizing.py", "statistics.py", "universe.py", "web.py", "data/__init__.py", "data/model.py",
          "data/synthetic.py"]


def _r(x, n):
    return None if x is None or not np.isfinite(x) else round(float(x), n)


def evidence(folder: Path) -> tuple[dict, dict, list[str]]:
    v = service.load_run(folder)  # verifies checksums
    if v.info["mode"] != "historical_assumptions" or set(v.info["securities"]) != set(STOCKS):
        raise SystemExit("The website needs the yahoo50 historical run")
    p = v.pair_tests
    ids = sorted(STOCKS, key=lambda k: (SECTORS.index(STOCKS[k][1]), list(STOCKS).index(k)))
    pairs = ["|".join(sorted((ids[i], ids[j]))) for i in range(len(ids)) for j in range(i + 1, len(ids))]
    dates = sorted(p.cutoff.unique())
    codes = sorted({r for t in p.reasons for r in t.split("; ") if r})
    g = {d: f.set_index("pair") for d, f in p.groupby("cutoff")}

    def col(name, f):
        return [[None if x is None or x != x else f(x) for x in g[d][name].reindex(pairs)] for d in dates]
    fam = [int(g[d].family_size.iloc[0]) for d in dates]
    same = p.y.map(lambda k: STOCKS[k][1]) == p.x.map(lambda k: STOCKS[k][1])
    low = p.p_raw <= 0.05
    by = [{"sector": n, "tests": int(m.sum()), "promising": int((m & low).sum())} for n in SECTORS
          if (m := same & (p.y.map(lambda k: STOCKS[k][1]) == n)).sum() >= 50]
    h = v.info["holdout"]["metrics"]
    sc = v.scanner.set_index("pair").reindex(pairs)
    first = min((e for e in service.list_runs() if e["mode"] == v.info["mode"]), key=lambda e: e["at_utc"])["run_id"]
    if not v.info["reuse"]["reused"] or first not in v.info["reuse"]["overlapping_runs"]:
        raise SystemExit("The page says these dates were first used by the 12-stock run; the log disagrees")
    ev = {"run_id": v.info["run_id"], "first_run": first, "span": v.info["data_span"], "sessions": v.info["sessions"],
          "stocks": [{"id": k, "name": STOCKS[k][0], "sector": STOCKS[k][1], "slug": slug(STOCKS[k][0])} for k in ids],
          "dates": [str(d)[:10] for d in dates], "phase": [str(g[d].phase.iloc[0]) for d in dates], "family": fam,
          "lone": [float(f"{0.05 / (m * np.sum(1 / np.arange(1, m + 1))):.4g}") for m in fam], "tests": len(p),
          "raw_pass": int(low.sum()), "luck_pass": [[str(r.cutoff)[:10], pairs.index(r.pair), _r(r.p_adjusted, 4)]
                                                    for r in p[p.p_adjusted <= 0.05].itertuples()],
          "qualified": int(p.qualified.sum()), "min_p": float(f"{p.p_raw.min():.4g}"),
          "same_sector": [int((same & low).sum()), int(same.sum())], "cross_sector": [int((~same & low).sum()), int((~same).sum())],
          "by_sector": by, "p": col("p_raw", lambda x: float(f"{x:.3g}")),
          "holdout": {"start": h["start"], "end": h["end"], "net": h["net_pnl"], "trades": h["round_trips"], "sessions": h["sessions"]},
          "excluded": list(EXCLUDED.values()), "limitations": v.info["limitations"]}
    bit = {c: 1 << i for i, c in enumerate(codes)}
    detail = {"codes": codes, "beta": col("beta", lambda x: round(x, 2)), "hl": col("half_life", lambda x: round(x)),
              "why": col("reasons", lambda t: sum(bit[r] for r in t.split("; ") if r)), "as_of": str(v.scanner.as_of.iloc[0])[:10],
              "latest": [[None if x != x else float(f"{x:.3g}") for x in r] for r in
                         sc[["p_raw", "beta", "half_life", "return_corr"]].to_numpy(float)]}
    return ev, detail, [v.info["data_hash"], *ids]


def profiles(ev: dict, detail: dict, ids: list[str], data_hash: str) -> dict:
    """Statistics about each stock. Returns include dividends; no price is written."""
    d = service._trail(yahoo.load_snapshot(yahoo.latest_snapshot(service.cache_dir(), "yahoo50")), web.Config())
    if d.content_hash() != data_hash:
        raise SystemExit("The newest snapshot is not the one this run used")
    ratios, divs = action_maps(d.tables["actions"], d.sessions)
    n, S, out = len(ids), d.sessions, {}
    k_of, k = {}, 0
    for i in range(n):
        for j in range(i + 1, n):
            k_of[i, j] = k_of[j, i] = k
            k += 1
    for i, sid in enumerate(ids):
        c = d.fields["close"][sid].ffill().to_numpy()  # a missing day adds a zero return here, never a price
        r = np.zeros(len(c))
        for t in range(1, len(c)):
            r[t] = (c[t] + sum(a for a, _ in divs.get((t, sid), []))) * ratios.get((t, sid), 1.0) / c[t - 1] - 1
        idx = pd.Series(np.cumprod(1 + r), index=S)
        dd = idx / idx.cummax() - 1
        low = dd.idxmin()
        yr = {y: float(f.iloc[-1] / idx[idx.index < f.index[0]].iloc[-1] - 1) for y, f in idx.groupby(idx.index.year) if y > 2018}
        rs = pd.Series(r, index=S)
        others = [j for j in range(n) if j != i]
        cor = sorted(((detail["latest"][k_of[i, j]][3], j) for j in others if detail["latest"][k_of[i, j]][3] is not None), reverse=True)
        best = sorted((row[k_of[i, j]], t, j) for t, row in enumerate(ev["p"]) for j in others if row[k_of[i, j]] is not None)
        seen, closest = set(), []
        for p, t, j in best:
            if j not in seen:
                seen.add(j)
                closest.append([j, t, p])
            if len(closest) == 5:
                break
        out[sid] = {"about": STOCKS[sid][2], "note": NOTES.get(sid, ""), "r12": _r(idx.iloc[-1] / idx.iloc[-253] - 1, 4),
                    "vol": _r(rs.iloc[-252:].std() * 252**0.5, 4), "mdd": _r(dd.min(), 4), "peak": str(idx[:low].idxmax().date()),
                    "low": str(low.date()), "best": [str(rs.idxmax().date()), _r(rs.max(), 4)], "worst": [str(rs.idxmin().date()), _r(rs.min(), 4)],
                    "turnover_cr": _r(d.fields["turnover"][sid].iloc[-60:].median() / 1e7, 0), "years": {str(y): _r(x, 4) for y, x in yr.items()},
                    "alike": [[j, _r(x, 2)] for x, j in cor[:5]], "closest": closest,
                    "tests": sum(row[k_of[i, j]] is not None for row in ev["p"] for j in others)}
    return {"as_of": str(S[-1].date()), "stocks": out}


def ribbon(result: dict) -> dict:
    """The first demo trade as two lines: the actual price index of Y, and the level X implies for it."""
    t = result["holdout"]["trades"][0]
    d = synthetic_market(result["seed"])
    k = d.sessions.get_indexer([t["decision_session"], t["exit_session"]])
    lo, hi = k[0] - 14, k[1] + 6
    from quantlab_pairs.config import Config, for_mode
    from quantlab_pairs.statistics import run_formation
    cut = int(d.sessions.get_indexer([t["formation_cutoff"]])[0])
    m = next(x for x in run_formation(d, cut, for_mode(Config(), "demo")).tests if x.key == t["pair"])
    y, x = np.log(d.signal[t["y"]].to_numpy()), np.log(d.signal[t["x"]].to_numpy())
    fair = m.alpha + m.beta * x + m.spread_mean
    base = y[lo]
    return {"sessions": [str(s.date()) for s in d.sessions[lo:hi]], "actual": [_r(100 * np.exp(v - base), 3) for v in y[lo:hi]],
            "implied": [_r(100 * np.exp(v - base), 3) for v in fair[lo:hi]],
            "z": [_r(v, 3) for v in ((y - fair) / m.spread_std)[lo:hi]]}


REASONS = {
    "adjusted_p_above_alpha": "too weak after correcting for luck", "hedge_ratio_unstable": "the link changed between the two halves",
    "half_life_out_of_range": "the gap closed too fast or too slowly", "half_window_beta_not_positive": "they did not move the same way in both halves",
    "beta_out_of_range": "the hedge ratio was too extreme", "X_level_looks_stationary": "one price did not wander as the test needs",
    "Y_level_looks_stationary": "one price did not wander as the test needs"}


def _pct(x, dp=0):
    return "N/A" if x is None else f"{'-' if x < 0 else '+'}{abs(100 * x):.{dp}f}%".replace("-", "\u2212")


def _p(x):
    return f"{x:.6f}" if x < 1e-4 else f"{x:.4f}" if x < 0.1 else f"{x:.2f}"


def _day(t):
    d = pd.Timestamp(t)
    return f"{d.day} {d:%b %Y}"


def year_chart(years: dict) -> str:
    W, H, top, bot = 640, 270, 26, 48
    v = list(years.values())
    hi, lo = max(0.05, *v), min(-0.05, *v)
    y = lambda x: top + (hi - x) / (hi - lo) * (H - top - bot)  # noqa: E731
    bw, out = W / len(v), []
    for i, (yr, x) in enumerate(years.items()):
        a, b = y(max(x, 0)), y(min(x, 0))
        out.append(f'<rect x="{i * bw + 9:.1f}" y="{a:.1f}" width="{bw - 18:.1f}" height="{max(1, b - a):.1f}" rx="2" fill="{"#3a33a8" if x >= 0 else "#b8145a"}"/>'
                   f'<text x="{(i + .5) * bw:.1f}" y="{a - 6 if x >= 0 else b + 15:.1f}" text-anchor="middle">{_pct(x)}</text>'
                   f'<text x="{(i + .5) * bw:.1f}" y="{H - 4}" text-anchor="middle">{yr}</text>')
    out.append(f'<line x1="0" x2="{W}" y1="{y(0):.1f}" y2="{y(0):.1f}" stroke="#8d8ab5"/>')
    lab = "Return by year: " + ", ".join(f"{k} {_pct(x)}" for k, x in years.items())
    return f'<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-label="{lab}">{"".join(out)}</svg>'


def stock_page(i: int, ev: dict, det: dict, prof: dict, c: dict) -> str:
    from html import escape as e
    st, P = ev["stocks"], prof["stocks"]
    s, q = st[i], P[st[i]["id"]]
    link = lambda j: f'<a href="{st[j]["slug"]}.html">{e(st[j]["name"])}</a>'  # noqa: E731
    n, name = len(st), e(s["name"])
    k = lambda a, b: (lambda x, y: x * n - x * (x + 1) // 2 + y - x - 1)(min(a, b), max(a, b))  # noqa: E731

    def why(t, j):
        w = det["why"][t][k(i, j)]
        got = [REASONS[x] for b, x in enumerate(det["codes"]) if w >> b & 1]
        return got[0] if got else "passed"
    close = "".join(f"<tr><td>{link(j)}</td><td class='l'>{e(st[j]['sector'])}</td><td>{_day(ev['dates'][t])}</td><td>{_p(p)}</td><td class='l wrap-cell'>{why(t, j)}</td></tr>"
                    for j, t, p in q["closest"])
    alike = "".join(f"<tr><td>{link(j)}</td><td class='l'>{e(st[j]['sector'])}</td><td>{x:.2f}</td></tr>" for j, x in q["alike"])
    peers = [j for j in range(n) if st[j]["sector"] == s["sector"] and j != i]
    fig = lambda a, b: f"<div><dt>{a}</dt><dd>{b}</dd></div>"  # noqa: E731
    title = f"{name} ({e(s['id'])}): pair tests, yearly returns and risk"
    desc = f"{name} tested against {n - 1} other large NSE stocks: closest pairs, most similar stocks, yearly returns and worst fall."
    url = f"{c['site_url']}stocks/{s['slug']}.html"
    note = f"<p class='explain'>{e(q['note'])}</p>" if q["note"] else ""
    alike_html = (f"<p class='hint'>Daily moves over the 504 sessions to {_day(det['as_of'])}. 1 means identical and 0 means unrelated.</p><div class='scroll'><table><thead><tr>"
                  f"<th scope='col'>Stock</th><th scope='col' class='l'>Sector</th><th scope='col'>Correlation</th></tr></thead><tbody>{alike}</tbody></table></div>"
                  if alike else "<p class='lead'>Not available, because this stock was left out of the latest tests.</p>")
    return f"""<!doctype html><html lang="en-IN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><meta name="description" content="{desc}"><link rel="canonical" href="{url}"><meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}"><meta property="og:image" content="{c['site_url']}share.png"><meta name="theme-color" content="#221c72">
<meta http-equiv="Content-Security-Policy" content="default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; base-uri 'none'; form-action 'none'">
<link rel="icon" href="../icon.svg" type="image/svg+xml"><link rel="stylesheet" href="../style.css"></head><body class="sub">
<header class="top"><a class="brand" href="../"><svg viewBox="0 0 32 32" width="30" height="30" aria-hidden="true"><path d="M3 20C9 6 13 25 19 13S27 9 29 11" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round"/><path d="M3 25C9 13 14 21 19 19S26 16 29 18" fill="none" stroke="#f7a600" stroke-width="2.6" stroke-linecap="round"/></svg><span>Pairs Lab <small>by QuantLab India</small></span></a>
<nav aria-label="Main"><a href="../#backtest">Backtest</a><a href="../#stocks">Stocks</a><a href="../#pairs">Pair lookup</a><a href="../#learn">Learn</a></nav></header>
<main><section class="subhero"><div class="wrap"><h1>{name}</h1><p>{e(q['about'])}</p><p class="ids">NSE symbol {e(s['id'])}, grouped under {e(s['sector'].lower() if s['sector'] != 'IT services' else 'IT services')}</p></div></section>
<section class="wrap"><h2>How it has moved</h2><p class="lead">Figures to {_day(prof['as_of'])}. Returns include dividends.</p>
<dl class="figures">{fig('Last 252 sessions', _pct(q['r12'], 1))}{fig('Yearly volatility', f"{100 * q['vol']:.0f}%")}{fig('Worst fall since Dec 2018', _pct(q['mdd']))}{fig('That fall ran', f"{_day(q['peak'])} to {_day(q['low'])}")}{fig('Best day', f"{_pct(q['best'][1], 1)}, {_day(q['best'][0])}")}{fig('Worst day', f"{_pct(q['worst'][1], 1)}, {_day(q['worst'][0])}")}{fig('Typical daily trading', f"\u20b9{q['turnover_cr']:,.0f} crore")}</dl>{note}
<h3>Return by calendar year</h3>{year_chart(q['years'])}<p class="note">{max(q['years'])} runs to {_day(prof['as_of'])}.</p></section>
<section class="wrap"><h2>Its closest pairs</h2><p class="lead">{name} took part in {q['tests']:,} pair tests. None passed every check. These five partners came nearest, each on its best date.</p>
<div class="scroll"><table><thead><tr><th scope="col">Partner</th><th scope="col" class="l">Sector</th><th scope="col">Test date</th><th scope="col">P-value</th><th scope="col" class="l">Why it failed</th></tr></thead><tbody>{close}</tbody></table></div>
<p class="note">Smaller p-values mean stronger evidence. With this many pairs, a lone pair needs about {min(ev['lone']):.6f} to {max(ev['lone']):.6f}. <a href="../#pairs">Look up any pair</a>.</p></section>
<section class="wrap"><h2>Stocks that move most like it</h2>{alike_html}
<p class="note">Moving alike day to day is not enough to trade a pair. The gap between them must also keep closing.</p>
<h3>Also in {e(s['sector'].lower() if s['sector'] != 'IT services' else 'IT services')}</h3><p>{', '.join(link(j) for j in peers) or 'No other stock in this list.'}</p></section></main>
<footer><div class="wrap"><p><strong>Copyright \u00a9 2026 Aaren Jizanto (QuantLab India). All rights reserved.</strong></p><p>For study only. This is not investment advice or a recommendation to buy or sell. QuantLab India is not affiliated with NSE or {name}.</p><p>Statistics are calculated by Pairs Lab from an unofficial price feed and may contain errors. Check anything important with the exchange or the company.</p><p><a href="../">Home</a>, <a href="../#stocks">all stocks</a>, <a href="../#limits">limitations</a></p></div></footer></body></html>"""


def pages() -> None:
    """Fill the page template and write one page per stock, from the data files already built."""
    import base64
    import hashlib
    import re
    c = json.loads((ROOT / "site_config.json").read_text())
    ev, det, prof = (json.loads((SITE / "data" / f"{f}.json").read_text()) for f in ("evidence", "detail", "profiles"))
    site, repo = c["site_url"], c["repo_url"]
    tests = sum(len(re.findall(r"^def test_", f.read_text(), re.M)) for f in (ROOT / "tests").glob("test_*.py"))
    n = len(ev["stocks"])
    ld = json.dumps({"@context": "https://schema.org", "@type": "WebApplication", "name": "Pairs Lab", "url": site,
                     "applicationCategory": "FinanceApplication", "operatingSystem": "Any", "isAccessibleForFree": True,
                     "copyrightHolder": {"@type": "Person", "name": "Aaren Jizanto"}, "copyrightYear": 2026,
                     "offers": {"@type": "Offer", "price": "0", "priceCurrency": "INR"},
                     "description": "Free pairs trading backtester for Indian stocks."}, separators=(",", ":"))
    out = (ROOT / "web_src" / "index.html").read_text()
    for k, v in {"SITE_URL": site, "REPO_URL": repo, "AUTOTESTS": f"{tests}", "ENGINE_MB": str(c.get("engine_mb", "")), "LD_JSON": ld,
                 "N_TESTS": f"{ev['tests']:,}", "N_STOCKS": str(n), "N_PAIRS": f"{n * (n - 1) // 2:,}", "N_DATES": str(len(ev["dates"])),
                 "LD_HASH": base64.b64encode(hashlib.sha256(ld.encode()).digest()).decode()}.items():
        out = out.replace(f"__{k}__", v)
    if re.search(r"__[A-Z_]+__", out):
        raise SystemExit("Unfilled placeholder in web_src/index.html")
    (SITE / "index.html").write_text(out)
    folder = SITE / "stocks"
    folder.mkdir(exist_ok=True)
    urls = [site]
    for i, s in enumerate(ev["stocks"]):
        (folder / f"{s['slug']}.html").write_text(stock_page(i, ev, det, prof, c))
        urls.append(f"{site}stocks/{s['slug']}.html")
    (SITE / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {site}sitemap.xml\n")
    (SITE / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                      + "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>\n")
    (SITE / ".nojekyll").write_text("")


def main() -> None:
    if "--pages" in sys.argv:
        pages()
        return
    want = json.loads((ROOT / "site_config.json").read_text())["run"]
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else service.log_dir() / "runs" / want
    (SITE / "data").mkdir(parents=True, exist_ok=True)
    ev, det, (data_hash, *ids) = evidence(folder)
    for name, x in (("evidence", ev), ("detail", det), ("profiles", profiles(ev, det, ids, data_hash))):
        (SITE / "data" / f"{name}.json").write_text(json.dumps(x, separators=(",", ":"), ensure_ascii=False))
    demo = json.loads(web.run_demo("{}"))
    demo["ribbon"] = ribbon(demo)
    demo["development"] = {"metrics": demo["development"]["metrics"], "doubled_costs_net": demo["development"]["doubled_costs_net"]}
    for k in ("tests", "signals"):
        demo["holdout"].pop(k)
    (SITE / "data" / "demo.json").write_text(json.dumps(demo, separators=(",", ":")))
    with zipfile.ZipFile(SITE / "data" / "engine.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in ENGINE:  # fixed timestamps keep the archive identical from build to build
            z.writestr(zipfile.ZipInfo(f"quantlab_pairs/{f}", (2026, 1, 1, 0, 0, 0)), (ROOT / "quantlab_pairs" / f).read_bytes())
    prices, tables = generate_prices(seed=11, n=1071)
    keep = ["FXAMLA", "FXBAJRA", "FXCHAI", "FXOJAS", "FXPAVAN"]
    (SITE / "sample").mkdir(exist_ok=True)
    prices[prices.security_id.isin(keep)].drop(columns="turnover_inr").to_csv(SITE / "sample" / "prices.csv", index=False, date_format="%Y-%m-%d")
    a = tables["actions"]
    a[a.security_id.isin(keep)].to_csv(SITE / "sample" / "actions.csv", index=False, date_format="%Y-%m-%d")
    pages()
    for f in sorted(SITE.rglob("*")):
        if f.is_file() and f.parent.name != "stocks":
            print(f"{f.stat().st_size / 1024:8.0f} KB  {f.relative_to(SITE)}")


if __name__ == "__main__":
    main()
