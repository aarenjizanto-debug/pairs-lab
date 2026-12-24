"""The public website must show what the engine produces, and nothing it should not."""
import html
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import numpy as np
import pytest

import build_site
from quantlab_pairs import web
from quantlab_pairs.config import CostConfig
from quantlab_pairs.costs import four_fill_cost_estimate

ROOT = Path(__file__).parents[1]
SITE = ROOT / "site"


@pytest.fixture(scope="module")
def ev():
    return json.loads((SITE / "data" / "evidence.json").read_text())


def test_browser_engine_is_the_current_source():
    with zipfile.ZipFile(SITE / "data" / "engine.zip") as z:
        assert sorted(z.namelist()) == sorted(f"quantlab_pairs/{f}" for f in build_site.ENGINE)
        for f in build_site.ENGINE:
            assert z.read(f"quantlab_pairs/{f}") == (ROOT / "quantlab_pairs" / f).read_bytes(), f"rebuild the site: {f} changed"


def test_stored_example_is_reproduced_by_the_engine():
    shown, fresh = json.loads((SITE / "data" / "demo.json").read_text()), json.loads(web.run_demo("{}"))
    for k in ("verdict", "span", "config"):
        assert shown[k] == fresh[k]
    assert shown["holdout"]["metrics"] == pytest.approx(fresh["holdout"]["metrics"])
    assert [t["net_pnl"] for t in shown["holdout"]["trades"]] == pytest.approx([t["net_pnl"] for t in fresh["holdout"]["trades"]])
    r, t = shown["ribbon"], shown["holdout"]["trades"][0]
    assert r["z"][r["sessions"].index(t["decision_session"])] == pytest.approx(t["entry_z"], abs=1e-3)


def load(name):
    return json.loads((SITE / "data" / f"{name}.json").read_text())


def test_skyline_counts_are_consistent(ev):
    n, p = len(ev["stocks"]), np.array([[np.nan if x is None else x for x in r] for r in ev["p"]], float)
    assert p.shape == (len(ev["dates"]), n * (n - 1) // 2) and np.isfinite(p).sum() == ev["tests"] == sum(ev["family"])
    assert (np.isfinite(p).sum(axis=1) == ev["family"]).all() and (p <= 0.05).sum() == pytest.approx(ev["raw_pass"], abs=5)  # shown to 3 digits
    for m, lone in zip(ev["family"], ev["lone"]):
        assert lone == pytest.approx(0.05 / (m * sum(1 / k for k in range(1, m + 1))), rel=1e-3)
    assert ev["qualified"] == 0 and ev["holdout"]["trades"] == 0 and ev["holdout"]["net"] == 0
    # every pair that crossed the luck line is listed, and each one failed a different check
    det = load("detail")
    bit = 1 << det["codes"].index("adjusted_p_above_alpha")
    crossed = {(ev["dates"][d], k) for d, r in enumerate(det["why"]) for k, w in enumerate(r) if w is not None and not w & bit}
    assert crossed == {(d, k) for d, k, _ in ev["luck_pass"]} and all(det["why"][ev["dates"].index(d)][k] for d, k in crossed)
    assert sum(ev["same_sector"][1:] + ev["cross_sector"][1:]) == ev["tests"]


def test_page_wording_matches_the_data(ev):
    page, app = (SITE / "index.html").read_text(), (SITE / "app.js").read_text()
    n = len(ev["stocks"])
    assert f"{ev['tests']:,} tests of real stock pairs. None passed." in page and f"All {n * (n - 1) // 2:,} pairs" in page
    assert "this larger run is exploratory" in page and len(ev["luck_pass"]) == 1 and "Only one ever crossed the luck line" in page
    d, k, _ = ev["luck_pass"][0]
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    names = [ev["stocks"][x]["name"] for x in pairs[k]]
    assert names == ["Mahindra & Mahindra", "Tata Steel"] and d.startswith("2024-06") and f"{names[0]} and {names[1]} crossed it in June 2024" in app


def test_every_stock_has_a_page_with_its_own_figures(ev):
    prof, sitemap = load("profiles"), (SITE / "sitemap.xml").read_text()
    files = {f.stem for f in (SITE / "stocks").glob("*.html")}
    assert files == {s["slug"] for s in ev["stocks"]} and len(files) == len(ev["stocks"])
    for s in ev["stocks"]:
        t, q = (SITE / "stocks" / f"{s['slug']}.html").read_text(), prof["stocks"][s["id"]]
        assert html.escape(s["name"]) in t and html.escape(q["about"]) in t and f"{q['tests']:,} pair tests" in t and f"/stocks/{s['slug']}.html" in sitemap
        assert "not investment advice" in t and "All rights reserved" in t and set(re.findall(r'href="([a-z-]+)\.html"', t)) <= files
        assert -1 < q["mdd"] < 0 and all(-1 < x < 5 for x in q["years"].values()) and len(q["closest"]) == 5


def test_no_provider_prices_or_private_paths_are_published(ev):
    assert not {"price", "close", "open"} & {k for name in ("evidence", "detail") for k in load(name)}
    assert all(set(q) == {"about", "note", "r12", "vol", "mdd", "peak", "low", "best", "worst", "turnover_cr", "years", "alike", "closest", "tests"}
               for q in load("profiles")["stocks"].values())
    for f in SITE.rglob("*"):
        if f.suffix in (".json", ".js", ".html", ".css", ".xml", ".txt", ".csv") and "vendor" not in f.parts:
            t = f.read_text()
            assert "/Users/" not in t and not re.search(r"[\w.]+@gmail\.com", t), f
    assert not re.search(r"__[A-Z_]+__", (SITE / "index.html").read_text())


@pytest.mark.skipif(not shutil.which("node"), reason="Node is not installed")
def test_cost_tool_matches_the_engine():
    js = f"import {{tradeCost}} from {json.dumps((SITE / 'calc.js').as_uri())}; console.log(JSON.stringify([[200000,1],[350000,2.5],[90000,0.4]]" \
         ".map(([size,beta])=>tradeCost({size,beta,fee:15,slip:5,borrow:8,nights:14}))))"
    out = json.loads(subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=True).stdout)
    for got, (g, b) in zip(out, [(200000, 1), (350000, 2.5), (90000, 0.4)]):
        want = four_fill_cost_estimate(g, 14, max(b, 1) / (1 + b), CostConfig())
        assert [got["execution"], got["fees"], got["lending"], got["total"]] == pytest.approx([want[k] for k in ("execution", "fees", "borrow", "total")])


def test_sample_files_run_and_bad_files_are_explained():
    files = {f.name: f.read_text() for f in (SITE / "sample").glob("*.csv")}
    r = json.loads(web.run_files(json.dumps(files)))
    assert r["mode"].startswith("Your files") and r["holdout"]["metrics"]["sessions"] == 252 and r["holdout"]["max_reconciliation_error"] < 0.005
    for bad, why in (({}, "prices.csv"), ({"prices.csv": "a,b\n1,2"}, "missing required"), ({**files, "x.py": ""}, "not used"),
                     ({"prices.csv": files["prices.csv"], "actions.csv": "nope\n1"}, "unknown columns")):
        with pytest.raises(ValueError, match=why):
            web.run_files(json.dumps(bad))
    for s in ({"entry_z": 5}, {"seed": -1}, {"capital": 0}, {"fee_bps": -1}):
        with pytest.raises(ValueError):
            web.run_demo(json.dumps(s))


def test_ownership_is_stated_consistently():
    owner = "2026 Aaren Jizanto (QuantLab India). All rights reserved."
    page = (SITE / "index.html").read_text()
    for text in (page, *((ROOT / f).read_text() for f in ("LICENSE", "README.md", "NOTICE.md"))):
        assert owner in text and not re.search(r"open[- ]source", text, re.I)
    assert "AGPL" not in page + (ROOT / "README.md").read_text()


def test_links_to_sections_point_at_real_sections():
    page, app = (SITE / "index.html").read_text(), (SITE / "app.js").read_text()
    ids = set(re.findall(r'id="([^"]+)"', page))
    for f in (SITE / "index.html", *(SITE / "stocks").glob("*.html")):
        used = set(re.findall(r'href="(?:\.\./)?#([^"]+)"', f.read_text()))
        assert used and used <= ids, (f.name, used - ids)
    assert app.count("goToHash()") == 3  # defined, used once the tables exist, and again when everything is drawn
