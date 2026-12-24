import zipfile

import numpy as np
import pandas as pd
import pytest

from quantlab_pairs.config import Config
from quantlab_pairs.data.adjustments import reconstruct_raw_units
from quantlab_pairs.data.calendar import latest_completed_session, regular_sessions
from quantlab_pairs.data.importers import load_bhavcopies, load_bundle, read_bhavcopy
from quantlab_pairs.data.model import build_market_data, validate_prices
from quantlab_pairs.data.synthetic import synthetic_market
from quantlab_pairs.universe import select_universe


def rows(n=8, sid="A", px=100.0):
    c = px + np.arange(n)
    return pd.DataFrame({"session": pd.bdate_range("2024-01-01", periods=n), "security_id": sid, "symbol": sid, "open": c, "high": c + 1,
                         "low": c - 1, "close": c, "volume": 1000.0})


def test_bad_rows_are_rejected_locally():
    d = rows()
    d.loc[0, "close"] = -1
    d.loc[1, "high"] = 50
    d.loc[2, "volume"] = -5
    d.loc[3, "volume"] = 0
    d.loc[4, "open"] = np.nan
    d = pd.concat([d, d.iloc[[5]]])
    good, iss = validate_prices(d)
    assert [i["issue"] for i in iss][:5] == ["nonpositive_price", "impossible_ohlc", "negative_volume", "zero_volume", "missing_value"]
    assert sum(i["issue"] == "duplicate_row" for i in iss) == 2 and len(good) == 2


def test_stale_quotes_flagged_from_past_only():
    d = rows(10)
    for c in ("open", "high", "low", "close"):
        d.loc[2:8, c] = d.loc[2, c]
    good, iss = validate_prices(d)
    assert [i["session"] for i in iss] == list(d.session[6:9]) and len(good) == 7


def test_missing_session_is_logged_and_never_filled():
    a, b = rows(sid="A"), rows(sid="B")
    m = build_market_data(pd.concat([a.drop(index=3), b]))
    assert np.isnan(m.fields["close"]["A"].iloc[3]) and np.isnan(m.signal["A"].iloc[3])
    assert (m.issues.issue == "missing_session").sum() == 1 and m.signal["A"].iloc[4] == 104


def test_market_wide_gap_removes_the_session_only():
    d = rows(8)
    cal = pd.DatetimeIndex(d.session)
    m = build_market_data(d.drop(index=4), calendar=cal)
    assert len(m.sessions) == 7 and "provider_gap" in set(m.issues.issue)


def test_unexplained_jump_is_quarantined():
    d = rows(8)
    d.loc[4:, ["open", "high", "low", "close"]] /= 2
    m = build_market_data(d)
    assert np.isnan(m.signal["A"].iloc[4]) and "unexplained_price_jump" in set(m.issues.issue)
    acts = pd.DataFrame([dict(security_id="A", action_type="split", ex_date=d.session[4], ratio=2.0)])
    m = build_market_data(d, {"actions": acts})
    assert m.signal["A"].iloc[4] == pytest.approx(104) and not len(m.issues)
    bad = build_market_data(d, {"actions": acts.assign(action_type="demerger")})
    assert "unsupported_or_invalid_action" in set(bad.issues.issue) and np.isnan(bad.signal["A"].iloc[4])


def test_signal_is_forward_total_return():
    d = rows(6)
    acts = pd.DataFrame([dict(security_id="A", action_type="dividend", ex_date=d.session[3], amount=5.0)])
    s = build_market_data(d, {"actions": acts}).signal["A"]
    assert s.iloc[:3].tolist() == [100, 101, 102] and s.iloc[3] == pytest.approx(102 * (103 + 5) / 102)
    later = pd.concat([acts, pd.DataFrame([dict(security_id="A", action_type="dividend", ex_date=d.session[5], amount=9.0)])])
    s2 = build_market_data(d, {"actions": later}).signal["A"]
    assert s2.iloc[:5].tolist() == s.iloc[:5].tolist()  # a later event never rescales history


def test_split_basis_verified_or_quarantined():
    rng = np.random.default_rng(1)
    days = pd.bdate_range("2023-01-02", periods=120)
    raw = np.round(np.concatenate([1000 + np.cumsum(rng.normal(0, 5, 70)), 500 + np.cumsum(rng.normal(0, 2, 50))]) * 20) / 20
    raw[70] = np.round(raw[69] / 2 * 20) / 20
    ex, adj = days[70], raw.copy()
    adj[:70] /= 2

    def fr(c):
        return pd.DataFrame({k: c for k in ("open", "high", "low", "close")} | {"volume": 100.0}, index=days)
    out, ev, ok = reconstruct_raw_units(fr(adj), pd.Series({ex: 2.0}))
    assert ok and np.allclose(out.close, raw) and (out.volume[:70] == 50).all()
    out, ev, ok = reconstruct_raw_units(fr(raw), pd.Series({ex: 2.0}))
    assert ok and np.allclose(out.close, raw) and "unadjusted" in ev[0]["conclusion"]
    _, ev, ok = reconstruct_raw_units(fr(adj * 1.0137), pd.Series({ex: 2.0}))
    assert not ok and "AMBIGUOUS" in ev[0]["conclusion"]


def test_universe_is_point_in_time():
    m = synthetic_market()
    cfg = Config(mode="synthetic_demo")
    base = select_universe(m, 503, cfg)
    m.fields["close"].iloc[600:, 0] = np.nan  # disappears later
    m.signal.iloc[600:, 0] = np.nan
    assert select_universe(m, 503, cfg).pairs == base.pairs
    gone = m.securities[0]
    assert gone not in select_universe(m, 629, cfg).members
    assert all(base.sector[a] == base.sector[b] for a, b in base.pairs)
    allp = select_universe(m, 503, cfg.with_(universe={"pair_family": "all_pairs"}))
    assert len(allp.pairs) == 16 * 15 // 2 and "exploratory" in allp.family
    assert set(select_universe(m, 503, cfg.with_(universe={"watchlist": ("FXAMLA", "FXBAJRA")})).members) == {"FXAMLA", "FXBAJRA"}
    m.tables["sectors"] = m.tables["sectors"].iloc[:0]
    assert "sector history unavailable" in select_universe(m, 503, cfg).family
    poor = select_universe(m, 503, cfg.with_(universe={"min_median_turnover_inr": 1e12}))
    assert not poor.members and {e["reason"] for e in poor.exclusions} == {"below_liquidity_floor"}


def test_listing_known_later_is_not_used_earlier():
    m = synthetic_market()
    L = m.tables["listings"]
    s = L.security_id[0]
    new = pd.concat([L, L.iloc[[0]].assign(delisted_on=m.sessions[700], known_at=m.sessions[650])], ignore_index=True)
    m.tables["listings"] = new
    cfg = Config(mode="synthetic_demo")
    assert s in select_universe(m, 600, cfg).members and s not in select_universe(m, 710, cfg).members


LEG = "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,\n"
UD = "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,TtlTradgVol,TtlTrfVal\n"


def test_bhavcopy_both_layouts_and_stable_ids(tmp_path):
    (tmp_path / "cm02JAN2024bhav.csv").write_text(LEG + "OLDNAME,EQ,10,11,9,10.5,10.5,10,1000,10500,02-JAN-2024,5,INE000A01011,\n"
                                                  "SPLITCO,EQ,100,101,99,100,100,100,10,1000,02-JAN-2024,5,INE000B01011,\n"
                                                  "OLDNAME,BE,10,11,9,10.5,10.5,10,1000,10500,02-JAN-2024,5,INE000A01011,\n")
    with zipfile.ZipFile(tmp_path / "BhavCopy_NSE_CM_0_0_0_20240103_F_0000.csv.zip", "w") as z:
        z.writestr("x.csv", UD + "2024-01-03,2024-01-03,CM,NSE,STK,1,INE000A01011,NEWNAME,EQ,10,11,9,10.6,10.6,10.5,1000,10600\n"
                   "2024-01-03,2024-01-03,CM,NSE,STK,2,INE000B01029,SPLITCO,EQ,50,51,49,50,50,50,20,1000\n")
    (tmp_path / "junk.csv").write_text("a,b\n1,2\n")
    m = load_bhavcopies(tmp_path)
    assert m.securities == ["INE000A01011", "INE000B01011"] and m.fields["close"].notna().all().all()
    assert m.symbol_on("INE000A01011", pd.Timestamp("2024-01-02")) == "OLDNAME"
    assert m.symbol_on("INE000A01011", pd.Timestamp("2024-01-03")) == "NEWNAME"
    assert {"isin_change", "unreadable_file"} <= set(m.issues.issue) and m.fields["turnover"].iloc[1, 0] == 10600
    assert "unexplained_price_jump" in set(m.issues.issue)  # split not supplied in actions, so quarantined
    with pytest.raises(ValueError):
        read_bhavcopy(tmp_path / "junk.csv")


def test_bundle_csv_parquet_and_template(tmp_path):
    from pathlib import Path
    t = Path(__file__).parents[1] / "templates" / "sample_bundle"
    m = load_bundle(t)
    assert m.meta["synthetic"] and len(m.sessions) >= 10 and m.has("borrow") and m.has("margin")
    rows().to_parquet(tmp_path / "prices.parquet")
    a = load_bundle(tmp_path)
    rows().to_csv(tmp_path / "other_name.csv", index=False)
    assert load_bundle(tmp_path / "other_name.csv").content_hash() == a.content_hash()
    rows().drop(columns="volume").to_csv(tmp_path / "bad.csv", index=False)
    with pytest.raises(ValueError, match="volume"):
        load_bundle(tmp_path / "bad.csv")
    (tmp_path / "bundle.json").write_text('{"price_basis":"total_return_adjusted"}')
    with pytest.raises(ValueError, match="Dividend-adjusted"):
        load_bundle(tmp_path)


def test_calendar():
    s = regular_sessions("2024-01-24", "2024-01-30")
    assert [str(x.date()) for x in s] == ["2024-01-24", "2024-01-25", "2024-01-29", "2024-01-30"]  # 26 Jan is a holiday
    from datetime import datetime
    from zoneinfo import ZoneInfo
    k = ZoneInfo("Asia/Kolkata")
    assert str(latest_completed_session(datetime(2024, 1, 29, 11, 0, tzinfo=k)).date()) == "2024-01-25"
    assert str(latest_completed_session(datetime(2024, 1, 29, 18, 0, tzinfo=k)).date()) == "2024-01-29"
