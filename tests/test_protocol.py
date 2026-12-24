import json

import numpy as np
import pandas as pd
import pytest

from quantlab_pairs.config import Config, EvaluationConfig, ProtocolConfig
from quantlab_pairs.data.synthetic import synthetic_market
from quantlab_pairs.evaluation import bootstrap_mean, friction_table, metrics
from quantlab_pairs.protocol import ResearchLog, SealedData, SealError, make_plan, write_lock


def test_specified_session_layout():
    p = make_plan(1008, ProtocolConfig())
    one = [(b.start + 1, b.end + 1) for b in p.development + p.holdout]
    assert p.status == "full" and one[0] == (505, 567) and one[1][0] == 568 and one[3][1] == 756
    assert one[4][0] == 757 and one[7][1] == 1008 and len(p.development) == 4 and len(p.holdout) == 4
    assert p.development[0].cutoff + 1 == 504 and p.discarded_warmup == 0
    days = [d for a, b in one for d in range(a, b + 1)]
    assert len(days) == len(set(days)) == 504


def test_longer_and_shorter_histories():
    p = make_plan(2100, ProtocolConfig())
    assert p.development[-1].end + 1 == p.holdout[0].start == 2100 - 252 and p.discarded_warmup == (2100 - 252 - 504) % 63
    s = make_plan(1007, ProtocolConfig())
    assert s.status == "exploratory_short" and s.holdout == () and "not shortened" in s.note
    assert make_plan(500, ProtocolConfig()).status == "insufficient"


def test_seal_requires_matching_lock(tmp_path):
    d = synthetic_market()
    plan = make_plan(len(d.sessions), ProtocolConfig())
    s = SealedData(d, plan)
    assert len(s.development.sessions) == len(d.sessions) - 252
    assert s.development.tables["actions"].known_at.max() <= s.development.sessions[-1]
    log = ResearchLog(tmp_path)
    with pytest.raises(SealError):
        s.open_holdout(tmp_path / "locks" / "none.json", "k")
    lock = write_lock(log, "k" * 20, {})
    with pytest.raises(SealError):
        s.open_holdout(lock, "other")
    assert s.open_holdout(lock, "k" * 20) is d


def test_log_is_chained_and_tamper_evident(tmp_path):
    log = ResearchLog(tmp_path)
    log.append("a", x=1)
    log.append("b", x=2)
    assert log.verify()
    lines = log.path.read_text().splitlines()
    e = json.loads(lines[0])
    e["x"] = 9
    log.path.write_text("\n".join([json.dumps(e), *lines[1:]]) + "\n")
    assert not log.verify()


def test_overlap_is_by_market_and_dates(tmp_path):
    log = ResearchLog(tmp_path)
    log.append("dates_examined", request_key="k1", run_id="r1", market="NSE_CASH", start="2024-01-01", end="2024-12-31")
    T = pd.Timestamp
    assert log.overlaps("NSE_CASH", T("2024-12-31"), T("2025-06-01"), "k2")
    assert not log.overlaps("NSE_CASH", T("2025-01-01"), T("2025-06-01"), "k2")
    assert not log.overlaps("SYNTHETIC", T("2024-05-01"), T("2024-06-01"), "k2")
    assert not log.overlaps("NSE_CASH", T("2024-05-01"), T("2024-06-01"), "k1")


def ledger(r):
    eq = 100 * np.cumprod(1 + np.asarray(r))
    peak = np.maximum.accumulate(np.r_[100, eq])[1:]
    z = np.zeros(len(r))
    return pd.DataFrame({"session": pd.bdate_range("2024-01-01", periods=len(r)), "net_return": r, "equity": eq, "drawdown": eq / peak - 1,
                         "execution_drag": z, "explicit_fees": z + 1, "borrow_cost": z, "dividends": z, "gross_pnl": np.diff(np.r_[100, eq]) + 1,
                         "turnover": z + 10, "open_trades": z})


def test_metric_definitions():
    r = [0.01, -0.02, 0.0, 0.03]
    d = ledger(r)
    m = metrics(d, pd.DataFrame(columns=["status"]), 100, EvaluationConfig())
    assert m["sharpe"] == pytest.approx(np.mean(r) / np.std(r, ddof=1) * 252**0.5)
    assert m["sortino"] == pytest.approx(np.mean(r) / (0.02**2 / 4) ** 0.5 * 252**0.5)
    assert m["max_drawdown"] == pytest.approx(-0.02) and m["max_drawdown_sessions"] == 2
    assert m["cagr"] == pytest.approx((d.equity.iloc[-1] / 100) ** (365.25 / 4) - 1)
    assert m["break_even_bps"] == pytest.approx(1e4 * (d.equity.iloc[-1] - 100) / 40)
    assert m["win_rate"] is None and m["profit_factor"] is None
    flat = metrics(ledger([0.0] * 5).assign(turnover=0.0), pd.DataFrame(columns=["status"]), 100, EvaluationConfig())
    assert flat["sharpe"] is flat["calmar"] is flat["break_even_bps"] is None and flat["total_return"] == 0


def test_friction_table_scales_fixed_fills():
    d = ledger([0.01, 0.0])
    f = friction_table(d).set_index("multiplier")
    assert f.net_pnl[0.0] == f.gross_pnl[1.0] and f.net_pnl[2.0] == pytest.approx(f.gross_pnl[1.0] - 4)


def test_bootstrap_is_seeded_and_blockwise():
    r = np.random.default_rng(0).normal(0.0005, 0.01, 252)
    a, b = bootstrap_mean(r, EvaluationConfig()), bootstrap_mean(r, EvaluationConfig())
    assert a == b and a["low"] < a["mean"] < a["high"] and a["resamples"] == 2000
    assert bootstrap_mean(np.zeros(30), EvaluationConfig())["low"] is None
    assert Config().evaluation.bootstrap_seed == 42
