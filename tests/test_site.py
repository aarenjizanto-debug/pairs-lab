"""The public website must show what the engine produces, and nothing it should not."""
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


def test_skyline_counts_are_consistent(ev):
    p = np.array(ev["grid"]["p"])
    assert p.shape == (23, 66) and p.size == ev["tests"] == 1518 and p.min() == pytest.approx(ev["min_p"])
    assert (p <= 0.05).sum() == ev["raw_pass"] and (np.array(ev["grid"]["adj"]) <= 0.05).sum() == ev["adjusted_pass"] == 0
    assert ev["lone_p"] == pytest.approx(0.05 / (66 * sum(1 / k for k in range(1, 67)))) and p.min() > ev["lone_p"]
    assert all(ev["grid"]["why"][d][k] for d in range(23) for k in range(66))
    page = (SITE / "index.html").read_text()
    assert "1,518 tests of real stock pairs. None passed." in page and "All 66 pairs" in page


def test_no_provider_prices_or_private_paths_are_published(ev):
    assert set(ev["grid"]) == {"p", "adj", "beta", "hl", "corr", "why"}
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
