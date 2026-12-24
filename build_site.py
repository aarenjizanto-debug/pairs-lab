"""Builds the data files for the public website from verified runs. Nothing on the site is typed by hand.

Raw provider prices are never written: the real-data file holds only statistics this engine derived.
Usage: .venv/bin/python build_site.py [historical run folder]"""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import numpy as np

from quantlab_pairs import service, web
from quantlab_pairs.data.synthetic import generate_prices, synthetic_market

ROOT = Path(__file__).parent
SITE = ROOT / "site"
NAMES = {"HDFCBANK": "HDFC Bank", "ICICIBANK": "ICICI Bank", "AXISBANK": "Axis Bank", "SBIN": "State Bank of India",
         "TCS": "Tata Consultancy Services", "INFY": "Infosys", "WIPRO": "Wipro", "HCLTECH": "HCLTech",
         "SUNPHARMA": "Sun Pharma", "CIPLA": "Cipla", "DRREDDY": "Dr. Reddy's", "LUPIN": "Lupin"}
# Everything web.py needs. The live feed, exporters and dashboard stay out of the browser.
ENGINE = ["__init__.py", "config.py", "costs.py", "engine.py", "evaluation.py", "ledger.py", "protocol.py", "sensitivity.py",
          "signals.py", "sizing.py", "statistics.py", "universe.py", "web.py", "data/__init__.py", "data/model.py",
          "data/synthetic.py"]


def _r(x, n):
    return None if x is None or not np.isfinite(x) else round(float(x), n)


def evidence(folder: Path) -> dict:
    v = service.load_run(folder)  # verifies checksums
    if v.info["mode"] != "historical_assumptions" or v.info["reuse"]["reused"]:
        raise SystemExit("The website shows only a first-use historical run")
    p, sc = v.pair_tests, v.scanner.set_index("pair")
    dates = sorted(p.cutoff.unique())
    pairs = sorted(p.pair.unique())
    codes = sorted({r for s in p.reasons for r in s.split("; ") if r})
    g = p.set_index(["cutoff", "pair"])
    m = len(pairs)
    cell = [[g.loc[(d, k)] for k in pairs] for d in dates]
    grid = {"p": [[_r(c.p_raw, 6) for c in row] for row in cell], "adj": [[_r(c.p_adjusted, 4) for c in row] for row in cell],
            "beta": [[_r(c.beta, 3) for c in row] for row in cell], "hl": [[_r(c.half_life, 1) for c in row] for row in cell],
            "corr": [[_r(c.return_corr, 3) for c in row] for row in cell],
            "why": [[[codes.index(r) for r in c.reasons.split("; ") if r] for c in row] for row in cell]}
    h = v.info["holdout"]
    return {"run_id": v.info["run_id"], "span": v.info["data_span"], "sessions": v.info["sessions"], "names": NAMES,
            "pairs": pairs, "dates": [str(d)[:10] for d in dates],
            "phase": [str(p[p.cutoff == d].phase.iloc[0]) for d in dates], "codes": codes, "grid": grid,
            "tests": len(p), "raw_pass": int((p.p_raw <= 0.05).sum()), "adjusted_pass": int((p.p_adjusted <= 0.05).sum()),
            "min_p": _r(p.p_raw.min(), 6), "lone_p": 0.05 / (m * float(np.sum(1 / np.arange(1, m + 1)))), "family": m,
            "holdout": {"start": h["metrics"]["start"], "end": h["metrics"]["end"], "net": h["metrics"]["net_pnl"],
                        "trades": h["metrics"]["round_trips"], "sessions": h["metrics"]["sessions"]},
            "latest": {"as_of": str(v.scanner.as_of.iloc[0])[:10],
                       "rows": [[_r(sc.p_raw[k], 5), _r(sc.beta[k], 3), _r(sc.half_life[k], 1), _r(sc.return_corr[k], 3)] for k in pairs]},
            "limitations": v.info["limitations"]}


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


def pages() -> None:
    """Fill the page template from site_config.json, so moving the site is a one-file change."""
    import base64
    import hashlib
    import re
    c = json.loads((ROOT / "site_config.json").read_text())
    site, repo = c["site_url"], c["repo_url"]
    tests = sum(len(re.findall(r"^def test_", f.read_text(), re.M)) for f in (ROOT / "tests").glob("test_*.py"))
    ld = json.dumps({"@context": "https://schema.org", "@type": "WebApplication", "name": "Pairs Lab", "url": site,
                     "applicationCategory": "FinanceApplication", "operatingSystem": "Any", "isAccessibleForFree": True,
                     "copyrightHolder": {"@type": "Person", "name": "Aaren Jizanto"}, "copyrightYear": 2026,
                     "offers": {"@type": "Offer", "price": "0", "priceCurrency": "INR"},
                     "description": "Free pairs trading backtester for Indian stocks."}, separators=(",", ":"))
    out = (ROOT / "web_src" / "index.html").read_text()
    for k, v in {"SITE_URL": site, "REPO_URL": repo, "TESTS": f"{tests}", "ENGINE_MB": str(c.get("engine_mb", "")), "LD_JSON": ld,
                 "LD_HASH": base64.b64encode(hashlib.sha256(ld.encode()).digest()).decode()}.items():
        out = out.replace(f"__{k}__", v)
    if re.search(r"__[A-Z_]+__", out):
        raise SystemExit("Unfilled placeholder in web_src/index.html")
    (SITE / "index.html").write_text(out)
    (SITE / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {site}sitemap.xml\n")
    (SITE / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                      f"<url><loc>{site}</loc></url></urlset>\n")
    (SITE / ".nojekyll").write_text("")


def main() -> None:
    if "--pages" in sys.argv:
        pages()
        return
    pages()
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else sorted((service.log_dir() / "runs").glob("hist-*"))[0]
    (SITE / "data").mkdir(parents=True, exist_ok=True)
    (SITE / "data" / "evidence.json").write_text(json.dumps(evidence(folder), separators=(",", ":")))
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
    for f in sorted(SITE.rglob("*")):
        if f.is_file():
            print(f"{f.stat().st_size / 1024:8.0f} KB  {f.relative_to(SITE)}")


if __name__ == "__main__":
    main()
