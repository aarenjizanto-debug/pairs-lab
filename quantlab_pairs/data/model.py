"""Point-in-time market data container, row validation and the causal signal series."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

PRICE_REQUIRED = ["session", "security_id", "symbol", "open", "high", "low", "close", "volume"]
PRICE_FIELDS = ["open", "high", "low", "close", "volume", "turnover"]

# Dated reference tables. `known_at` is when the record became public knowledge.
TABLE_COLUMNS: dict[str, list[str]] = {
    "symbols": ["security_id", "symbol", "effective_from", "effective_to"],
    "listings": ["security_id", "listed_from", "delisted_on", "settlement_price", "known_at"],
    "sectors": ["security_id", "sector", "effective_from", "effective_to", "known_at"],
    "eligibility": ["security_id", "eligible", "effective_from", "effective_to", "known_at"],
    # ratio = new shares per old share for split/bonus; amount = Rs per ex-date share for dividend
    "actions": ["security_id", "action_type", "ex_date", "pay_date", "ratio", "amount", "known_at"],
    "tradability": ["security_id", "session", "tradable", "reason", "known_at"],
    "borrow": ["security_id", "effective_from", "effective_to", "available_qty", "fee_per_share",
               "expiry", "recall_date", "early_repayment", "known_at", "source"],
    "margin": ["effective_from", "effective_to", "collateral_fraction", "known_at", "source"],
}
DATE_COLS = {"effective_from", "effective_to", "listed_from", "delisted_on", "ex_date", "pay_date",
             "session", "expiry", "recall_date", "known_at"}
SUPPORTED_ACTIONS = ("split", "bonus", "dividend")
STALE_RUN = 5
MAX_UNEXPLAINED_LOG_JUMP = 0.35


@dataclass(frozen=True)
class MarketData:
    sessions: pd.DatetimeIndex
    fields: dict[str, pd.DataFrame]  # raw, contemporaneous share units; session x security_id
    signal: pd.DataFrame  # causal total-return index
    tables: dict[str, pd.DataFrame]
    issues: pd.DataFrame
    meta: dict = field(default_factory=dict)

    @property
    def securities(self) -> list[str]:
        return list(self.fields["close"].columns)

    @property
    def market_key(self) -> str:
        return "SYNTHETIC" if self.meta.get("synthetic") else "NSE_CASH"

    def has(self, table: str) -> bool:
        return table in self.tables and len(self.tables[table]) > 0

    def truncate(self, n: int) -> "MarketData":
        """First n sessions only. Records not yet knowable on the last kept session are removed,
        so downstream development code physically cannot read the sealed period."""
        s = self.sessions[:n]
        last = s[-1]
        tables = {}
        for k, t in self.tables.items():
            tables[k] = t[t["known_at"].isna() | (t["known_at"] <= last)].reset_index(drop=True) \
                if "known_at" in t else t[t["effective_from"].isna() | (t["effective_from"] <= last)].reset_index(drop=True)
        iss = self.issues[pd.to_datetime(self.issues["session"]) <= last] if len(self.issues) else self.issues
        return replace(self, sessions=s, fields={k: v.iloc[:n] for k, v in self.fields.items()},
                       signal=self.signal.iloc[:n], tables=tables, issues=iss.reset_index(drop=True))

    def tail_from(self, start: pd.Timestamp) -> "MarketData":
        k = int(self.sessions.searchsorted(start))
        return replace(self, sessions=self.sessions[k:], fields={a: b.iloc[k:] for a, b in self.fields.items()},
                       signal=self.signal.iloc[k:])

    def symbol_on(self, sid: str, when: pd.Timestamp) -> str:
        t = self.tables.get("symbols")
        if t is not None and len(t):
            m = t[(t.security_id == sid) & (t.effective_from.isna() | (t.effective_from <= when))
                  & (t.effective_to.isna() | (t.effective_to >= when))]
            if len(m):
                return str(m.iloc[-1].symbol)
        return sid

    def asof(self, table: str, when: pd.Timestamp) -> pd.DataFrame:
        """Records effective on `when` and already known by then."""
        t = self.tables.get(table)
        if t is None or not len(t):
            return pd.DataFrame(columns=TABLE_COLUMNS[table])
        m = pd.Series(True, index=t.index)
        if "effective_from" in t:
            m &= t.effective_from.isna() | (t.effective_from <= when)
            m &= t.effective_to.isna() | (t.effective_to >= when)
        if "known_at" in t:
            m &= t.known_at.isna() | (t.known_at <= when)
        return t[m]

    def content_hash(self) -> str:
        """Hash of economic content, not of file names, so renaming a file changes nothing."""
        h = hashlib.sha256()
        h.update(np.asarray(self.sessions.values.astype("datetime64[D]").astype("int64")).tobytes())
        for k in sorted(self.fields):
            f = self.fields[k]
            h.update(k.encode() + "|".join(map(str, f.columns)).encode())
            h.update(np.nan_to_num(f.to_numpy(dtype="float64"), nan=-9.87e300).tobytes())
        for k in sorted(self.tables):
            t = self.tables[k]
            if len(t):
                h.update(k.encode() + t.to_csv(index=False, date_format="%Y-%m-%d").encode())
        return h.hexdigest()


def _normalise_table(name: str, t: pd.DataFrame | None) -> pd.DataFrame:
    cols = TABLE_COLUMNS[name]
    if t is None:
        return pd.DataFrame(columns=cols)
    t = t.copy()
    for c in cols:
        if c not in t:
            t[c] = pd.NA
    t = t[cols]
    for c in cols:
        if c in DATE_COLS:
            t[c] = pd.to_datetime(t[c], errors="coerce").dt.normalize()
    if name == "actions" and len(t):
        t["ratio"] = pd.to_numeric(t["ratio"], errors="coerce")
        t["amount"] = pd.to_numeric(t["amount"], errors="coerce")
        # An action with no announcement time is treated as known only on its ex-date.
        t["known_at"] = t["known_at"].fillna(t["ex_date"])
    if name == "borrow" and len(t):
        for c in ("available_qty", "fee_per_share"):
            t[c] = pd.to_numeric(t[c], errors="coerce")
    return t.reset_index(drop=True)


def _issue(session, sid, kind, detail, action) -> dict:
    return {"session": session, "security_id": sid, "issue": kind, "detail": detail, "action": action}


def validate_prices(raw: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """Reject bad rows locally. Nothing is filled, repaired or looked up from later rows."""
    missing = [c for c in PRICE_REQUIRED if c not in raw.columns]
    if missing:
        raise ValueError(f"Price file is missing required columns: {missing}")
    df = raw.reset_index(drop=True)  # row labels must be unique for per-row logging
    df["session"] = pd.to_datetime(df["session"], errors="coerce").dt.tz_localize(None).dt.normalize()
    df["security_id"] = df["security_id"].astype(str).str.strip()
    issues: list[dict] = []
    for c in ["open", "high", "low", "close", "volume"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["turnover_inr"] = pd.to_numeric(df["turnover_inr"], errors="coerce") if "turnover_inr" in df else np.nan
    bad = pd.Series("", index=df.index)

    def flag(mask, why):
        bad[mask & (bad == "")] = why

    flag(df.session.isna() | df.security_id.isin(["", "nan"]), "missing_key")
    flag(df.duplicated(["session", "security_id"], keep=False), "duplicate_row")
    flag(df[["open", "high", "low", "close", "volume"]].isna().any(axis=1), "missing_value")
    flag((df[["open", "high", "low", "close"]] <= 0).any(axis=1), "nonpositive_price")
    tol = 1e-6 * df["close"].abs()
    flag((df.high + tol < df[["open", "close", "low"]].max(axis=1))
         | (df.low - tol > df[["open", "close", "high"]].min(axis=1)), "impossible_ohlc")
    flag(df.volume < 0, "negative_volume")
    flag(df.volume == 0, "zero_volume")
    for i in df.index[bad != ""]:
        issues.append(_issue(df.at[i, "session"], df.at[i, "security_id"], bad[i], "row rejected", "row_rejected"))
    good = df[bad == ""].sort_values(["security_id", "session"])
    # Stale quotes: the fifth and later identical OHLC rows in a run (decided from past rows only).
    keys = ["open", "high", "low", "close"]
    same = (good[keys].to_numpy() == good.groupby("security_id")[keys].shift(1).to_numpy()).all(axis=1)
    grp = (~pd.Series(same, index=good.index)).cumsum()
    run = pd.Series(same, index=good.index).groupby(grp).cumsum() + 1
    stale = run >= STALE_RUN
    for i in good.index[stale]:
        issues.append(_issue(good.at[i, "session"], good.at[i, "security_id"], "stale_quote",
                             f"identical OHLC for {int(run[i])} rows", "row_rejected"))
    return good[~stale], issues


def action_maps(actions: pd.DataFrame, sessions: pd.DatetimeIndex) -> tuple[dict, dict]:
    """(session, sid) -> split ratio and (session, sid) -> dividend records, on the first session
    on or after the ex-date."""
    ratios: dict = {}
    divs: dict = {}
    for a in actions.itertuples(index=False):
        k = int(sessions.searchsorted(a.ex_date))
        if pd.isna(a.ex_date) or k >= len(sessions) or (k == 0 and a.ex_date < sessions[0]):
            continue
        key = (k, a.security_id)
        if a.action_type in ("split", "bonus"):
            ratios[key] = ratios.get(key, 1.0) * float(a.ratio)
        elif a.action_type == "dividend":
            divs.setdefault(key, []).append((float(a.amount), a.pay_date))
    return ratios, divs


def build_signal(close: pd.DataFrame, actions: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """Forward-only total-return index: S_t = S_prev * (C_t + D_t) * ratio_t / C_prev.

    Built from unadjusted closes and events effective by t, so later events never rescale it."""
    sessions = close.index
    ratios, divs = action_maps(actions, sessions)
    by_sid: dict[str, dict[int, tuple[float, float]]] = {}
    for (k, sid), r in ratios.items():
        by_sid.setdefault(sid, {})[k] = (r, 0.0)
    for (k, sid), ds in divs.items():
        r0 = by_sid.setdefault(sid, {}).get(k, (1.0, 0.0))[0]
        by_sid[sid][k] = (r0, sum(d[0] for d in ds))
    out, issues = {}, []
    for sid in close.columns:
        c = close[sid].to_numpy(dtype=float)
        s = np.full(len(c), np.nan)
        prev_c = prev_s = np.nan
        r_acc, d_acc = 1.0, 0.0
        ev = by_sid.get(sid, {})
        for i in range(len(c)):
            if i in ev:
                r, d = ev[i]
                d_acc = d_acc / r + d
                r_acc *= r
            if not np.isfinite(c[i]):
                continue
            if not np.isfinite(prev_c):
                s[i] = c[i]
            else:
                gross = (c[i] + d_acc) * r_acc / prev_c
                if abs(np.log(gross)) > MAX_UNEXPLAINED_LOG_JUMP:
                    issues.append(_issue(sessions[i], sid, "unexplained_price_jump",
                                         f"log move {np.log(gross):.3f} with no matching recorded action",
                                         "signal_quarantined"))
                    prev_c, r_acc, d_acc = c[i], 1.0, 0.0  # leave a hole; the index re-anchors afterwards
                    continue
                s[i] = prev_s * gross
            prev_c, prev_s, r_acc, d_acc = c[i], s[i], 1.0, 0.0
        out[sid] = s
    return pd.DataFrame(out, index=sessions, columns=close.columns), issues


def build_market_data(prices: pd.DataFrame, tables: dict[str, pd.DataFrame] | None = None,
                      meta: dict | None = None, calendar: pd.DatetimeIndex | None = None,
                      extra_issues: list[dict] | None = None) -> MarketData:
    tables = {k: _normalise_table(k, (tables or {}).get(k)) for k in TABLE_COLUMNS}
    good, issues = validate_prices(prices)
    issues = list(extra_issues or []) + issues
    meta = dict(meta or {})
    observed = pd.DatetimeIndex(sorted(good.session.unique()))
    if not len(observed):
        raise ValueError("No usable price rows remain after validation")
    if calendar is None:
        sessions = observed
        meta.setdefault("calendar", "observed sessions in the supplied file")
    else:
        cal = pd.DatetimeIndex(calendar)
        cal = cal[(cal >= observed[0]) & (cal <= observed[-1])]
        for d in cal.difference(observed):
            issues.append(_issue(d, "*ALL*", "provider_gap",
                                 "no usable row for any security on an exchange session",
                                 "session_removed_market_wide"))
        for d in observed.difference(cal):
            issues.append(_issue(d, "*ALL*", "non_regular_session",
                                 "rows outside the regular calendar (for example Muhurat trading)", "rows_excluded"))
        sessions = cal.intersection(observed)
        good = good[good.session.isin(sessions)]
    sids = sorted(good.security_id.unique())
    piv = {f: good.pivot(index="session", columns="security_id", values=f).reindex(index=sessions, columns=sids)
           .astype(float) for f in ["open", "high", "low", "close", "volume"]}
    proxy = piv["close"] * piv["volume"]
    actual = good.pivot(index="session", columns="security_id", values="turnover_inr").reindex(
        index=sessions, columns=sids).astype(float)
    piv["turnover"] = actual.where(actual.notna(), proxy)
    meta["turnover_basis"] = "reported traded value" if actual.notna().sum().sum() == piv["close"].notna().sum().sum() \
        else "close x volume proxy (where traded value was not supplied)"
    act = tables["actions"]
    if len(act):
        ok = act.action_type.isin(SUPPORTED_ACTIONS) & act.ex_date.notna()
        ok &= ~(act.action_type.isin(["split", "bonus"]) & ~(act.ratio > 0))
        ok &= ~((act.action_type == "dividend") & ~(act.amount >= 0))
        for a in act[~ok].itertuples(index=False):
            issues.append(_issue(a.ex_date, a.security_id, "unsupported_or_invalid_action", str(a.action_type),
                                 "signal_quarantined"))
        quarantine = act[~ok]
        tables["actions"] = act[ok].reset_index(drop=True)
    else:
        quarantine = act
    signal, sig_issues = build_signal(piv["close"], tables["actions"])
    for a in quarantine.itertuples(index=False):
        if a.security_id in signal and pd.notna(a.ex_date):
            k = int(sessions.searchsorted(a.ex_date))
            if k < len(sessions):
                signal.iloc[k, signal.columns.get_loc(a.security_id)] = np.nan
    issues += sig_issues
    gaps = piv["close"].isna()
    for sid in sids:  # interior gaps only: before first and after last observation are not "missing"
        col = gaps[sid].to_numpy()
        idx = np.flatnonzero(~col)
        for i in idx[0] + np.flatnonzero(col[idx[0]:idx[-1]]):
            issues.append(_issue(sessions[i], sid, "missing_session", "no valid row; not filled", "left_missing"))
    if not len(tables["symbols"]):
        last = good.sort_values("session").groupby("security_id").symbol.agg(["first", "last"])
        tables["symbols"] = _normalise_table("symbols", pd.DataFrame(
            {"security_id": last.index, "symbol": last["last"].astype(str).values}))
    iss = pd.DataFrame(issues, columns=["session", "security_id", "issue", "detail", "action"])
    if len(iss):
        iss["session"] = pd.to_datetime(iss["session"])
        iss = iss.sort_values(["session", "security_id"], na_position="first").reset_index(drop=True)
    return MarketData(sessions, piv, signal, tables, iss, meta)


def meta_json(meta: dict) -> str:
    return json.dumps(meta, indent=2, default=str, sort_keys=True)
