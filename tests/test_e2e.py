import pandas as pd
import pytest

from quantlab_pairs import LIVE_TRADING_DISABLED, service
from quantlab_pairs.config import Config, for_mode
from quantlab_pairs.data.model import build_market_data
from quantlab_pairs.data.synthetic import generate_prices, synthetic_market
from quantlab_pairs.explain import explain_trade, headline, first_rejection, walkthrough

SMALL = Config().with_(protocol={"formation": 252, "trading": 21, "holdout": 84})
N = 252 + 6 * 21 + 84
SKIP = {"created_at_utc"}


def small(seed=1):
    return service.Loaded(synthetic_market(seed, N), "synthetic_demo")


def as_real(d, **meta):
    d.meta.update(synthetic=False, provider="fixture", **meta)
    return d


def test_run_export_integrity_and_repeat(tmp_path):
    v = service.run_experiment(small(), SMALL, sensitivity=False)
    need = {"pair_tests", "orders", "fills", "loans", "cost_breakdown", "daily_ledger", "trades", "fold_metrics", "scanner"}
    assert need <= set(v.frames) and v.info["live_trading_disabled"] and LIVE_TRADING_DISABLED
    m = v.info["holdout"]["metrics"]
    t = v.trades[v.trades.phase == "holdout"]
    assert t.net_pnl.sum() == pytest.approx(m["net_pnl"], abs=0.005)
    assert m["gross_pnl"] - m["total_cost"] == pytest.approx(m["net_pnl"], abs=0.005)
    csv = pd.read_csv(v.folder / "csv" / "trades.csv")
    assert csv.net_pnl.sum() == pytest.approx(v.trades.net_pnl.sum())
    html = (v.folder / "report.html").read_text()
    assert "Synthetic demo" in html and headline(v) in html and "On fictional data only" in html and "<script src=" not in html
    again = service.run_experiment(small(), SMALL, sensitivity=False)
    assert again.repeated and again.info["run_id"] == v.info["run_id"] and not again.info["reuse"]["reused"]
    (v.folder / "csv" / "trades.csv").write_text("tampered")
    with pytest.raises(ValueError, match="integrity"):
        service.load_run(v.folder)


def test_determinism_across_separate_logs(tmp_path, monkeypatch):
    a = service.run_experiment(small(), SMALL, sensitivity=False)
    monkeypatch.setenv("QUANTLAB_PAIRS_LOG", str(tmp_path / "second"))
    b = service.run_experiment(small(), SMALL, sensitivity=False)
    assert not b.repeated and set(a.frames) == set(b.frames)
    for k in a.frames:
        pd.testing.assert_frame_equal(a.frames[k], b.frames[k])
    assert {k: v for k, v in a.info.items() if k not in SKIP} == {k: v for k, v in b.info.items() if k not in SKIP}


def test_changed_run_on_used_dates_is_flagged():
    a = service.run_experiment(small(), SMALL, sensitivity=False)
    assert not a.info["reuse"]["reused"]
    b = service.run_experiment(small(), SMALL.with_(signal={"entry_z": 1.8}), sensitivity=False)
    assert b.info["reuse"]["reused"] and a.info["run_id"] in b.info["reuse"]["overlapping_runs"]
    assert "Reused test period" in (b.folder / "report.html").read_text()
    kinds = [e["kind"] for e in service.ResearchLog(service.log_dir()).entries()]
    assert kinds.count("run_started") == 2 and kinds.count("holdout_locked") == 2
    assert kinds.index("holdout_locked") < len(kinds) - 1 - kinds[::-1].index("run_completed")


def test_strict_mode_blocks_and_is_never_relaxed():
    d = as_real(synthetic_market(5, N))
    v = service.run_experiment(service.Loaded(d, "historical_documented"), for_mode(SMALL, "strict"))
    assert v.info["verdict"]["code"] == "blocked" and "trades" not in v.frames
    assert any("borrow" in r for r in v.info["blocked_reasons"]) and any("margin" in r for r in v.info["blocked_reasons"])
    assert v.info["config"]["cost"]["borrow_model"] == "documented"
    assert walkthrough(v)[1]


def documented_market():
    """The synthetic fixture moved inside the fee schedule's coverage, with every strict table supplied."""
    prices, tables = generate_prices(1, N)
    shift = pd.Timestamp("2023-10-02") - prices.session.min()
    prices["session"] += shift
    for t in tables.values():
        for c in ("effective_from", "listed_from", "ex_date", "pay_date", "known_at"):
            if c in t:
                t[c] = pd.to_datetime(t[c]) + shift
    d0, names = prices.session.min(), sorted(prices.security_id.unique())
    tables["eligibility"] = pd.DataFrame([dict(security_id=s, eligible=True, effective_from=d0, known_at=d0) for s in names])
    tables["borrow"] = pd.DataFrame([dict(security_id=s, effective_from=d0, available_qty=10**6, fee_per_share=0.5, early_repayment=True,
                                          expiry=prices.session.max() + pd.Timedelta(days=90), known_at=d0, source="fixture") for s in names])
    tables["margin"] = pd.DataFrame([dict(effective_from=d0, collateral_fraction=1.25, known_at=d0, source="fixture")])
    return as_real(build_market_data(prices, tables))


def test_strict_mode_runs_when_everything_is_documented():
    v = service.run_experiment(service.Loaded(documented_market(), "historical_documented"), for_mode(SMALL, "strict"), sensitivity=False)
    assert v.info["mode_label"] == "Historical with documented borrowing" and v.info["status"] == "full"
    assert len(v.fills) and {"fee_stt", "fee_gst", "fee_depository"} <= set(v.fills.columns) and "fee_fee_bundle_proxy" not in v.fills
    assert set(v.loans.basis) == {"documented"}


def test_short_history_is_exploratory_without_final_test():
    v = service.run_experiment(service.Loaded(synthetic_market(1, 252 + 4 * 21 + 84 - 1), "synthetic_demo"), SMALL, sensitivity=False)
    assert v.info["status"] == "exploratory_short" and not v.info["holdout"] and v.info["verdict"]["code"] == "no_final_test"


def test_no_trade_run_is_a_valid_answer():
    v = service.run_experiment(small(), SMALL.with_(stats={"alpha": 1e-30}), sensitivity=False)
    assert v.info["verdict"]["code"] == "no_qualifying_pairs" and v.info["holdout"]["metrics"]["net_pnl"] == 0
    assert v.info["holdout"]["metrics"]["break_even_bps"] is None
    title, steps = walkthrough(v)
    assert "rejection" in title and steps == first_rejection(v) and "too weak" in steps[-1][1]


def test_missing_sectors_and_survivorship_are_disclosed():
    prices, tables = generate_prices(5, N)
    d = as_real(build_market_data(prices, {"actions": tables["actions"]}), current_watchlist=True)
    v = service.run_experiment(service.Loaded(d, "historical_assumptions"), SMALL, sensitivity=False)
    text = " ".join(v.info["limitations"])
    assert "Survivorship" in v.info["limitations"][0] and "sector" in text and "assumed" in text
    assert "sector history unavailable" in v.info["candidate_family"]
    with pytest.raises(ValueError):
        service.run_experiment(service.Loaded(synthetic_market(5, N), "historical_assumptions"), SMALL)


def test_explanations_quote_the_ledger():
    v = service.run_experiment(small(), SMALL, sensitivity=False)
    t = v.trades[v.trades.fills == 4].iloc[0]
    text = " ".join(b for _, b in explain_trade(v, t.trade_id))
    assert f"{abs(int(t.qty_y)):,}" in text and f"{t.entry_z:.3f}" in text and t.y in text


def test_sensitivity_reports_every_variant_on_common_dates():
    v = service.run_experiment(small(), SMALL)
    s = v.sensitivity
    assert len(s) == 10 and set(s.status) <= {"ok", "skipped", "incomplete"}
    assert list(s.variant[s.status == "skipped"]) == ["Formation 756 sessions"]  # does not fit; listed, not hidden
    assert s[s.status == "ok"].start.nunique() == 1
    end_dev = v.daily_ledger[v.daily_ledger.phase == "development"].session.max()
    assert pd.to_datetime(s[s.status == "ok"].end).max() <= end_dev
