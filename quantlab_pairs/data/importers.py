"""Local file importers: CSV/Parquet bundles and NSE cash bhavcopy (legacy and UDiFF)."""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pandas as pd

from .adjustments import reconstruct_raw_units
from .model import MarketData, PRICE_REQUIRED, TABLE_COLUMNS, build_market_data

LEGACY = {"SYMBOL": "symbol", "SERIES": "series", "OPEN": "open", "HIGH": "high", "LOW": "low", "CLOSE": "close",
          "TOTTRDQTY": "volume", "TOTTRDVAL": "turnover_inr", "TIMESTAMP": "session", "ISIN": "isin",
          "PREVCLOSE": "prev_close"}
UDIFF = {"TckrSymb": "symbol", "SctySrs": "series", "OpnPric": "open", "HghPric": "high", "LwPric": "low",
         "ClsPric": "close", "TtlTradgVol": "volume", "TtlTrfVal": "turnover_inr", "TradDt": "session",
         "ISIN": "isin", "PrvsClsgPric": "prev_close"}
SYMBOL_CONTINUITY_DAYS = 15


def _read(path: Path) -> pd.DataFrame:
    if path.suffix.lower() in (".parquet", ".pq"):
        return pd.read_parquet(path)
    return pd.read_csv(path)


def _find(folder: Path, stem: str) -> Path | None:
    for ext in (".parquet", ".pq", ".csv"):
        if (folder / f"{stem}{ext}").exists():
            return folder / f"{stem}{ext}"
    return None


def load_tables(folder: Path) -> dict[str, pd.DataFrame]:
    out = {}
    for name, cols in TABLE_COLUMNS.items():
        p = _find(folder, name)
        if p:
            t = _read(p)
            unknown = set(t.columns) - set(cols)
            if unknown:
                raise ValueError(f"{p.name}: unknown columns {sorted(unknown)}; expected {cols}")
            out[name] = t
    return out


def load_bundle(path: str | Path) -> MarketData:
    """A prices file, or a folder holding prices.csv/.parquet, optional dated tables and bundle.json.

    bundle.json: {"price_basis": "raw" | "split_adjusted", "synthetic": false, "source": "..."}"""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Data path not found: {path}")
    folder = path if path.is_dir() else path.parent
    pfile = _find(path, "prices") if path.is_dir() else path
    if pfile is None:
        raise FileNotFoundError(f"{path} has no prices.csv or prices.parquet")
    info = {}
    if path.is_dir() and (folder / "bundle.json").exists():
        info = json.loads((folder / "bundle.json").read_text())
    tables = load_tables(folder) if path.is_dir() else {}
    prices = _read(pfile)
    miss = [c for c in PRICE_REQUIRED if c not in prices]
    if miss:
        raise ValueError(f"{pfile.name} is missing required columns: {miss}")
    basis = info.get("price_basis", "raw (assumed; not declared in bundle.json)")
    issues, evidence = [], {}
    if basis == "split_adjusted":
        prices, issues, evidence = _unadjust(prices, tables.get("actions"))
        basis = "rebuilt to raw units from a split-adjusted source where verifiable"
    elif basis == "total_return_adjusted":
        raise ValueError("Dividend-adjusted prices cannot be used for fills. Supply raw or split_adjusted prices.")
    meta = {"provider": info.get("source", "local file import"), "synthetic": bool(info.get("synthetic", False)),
            "price_basis": basis, "split_evidence": evidence, "files": [pfile.name],
            "current_watchlist": bool(info.get("current_watchlist", False))}
    return build_market_data(prices, tables, meta, extra_issues=issues)


def _unadjust(prices: pd.DataFrame, actions: pd.DataFrame | None):
    prices = prices.copy()
    prices["session"] = pd.to_datetime(prices["session"]).dt.normalize()
    issues, evidence, parts = [], {}, []
    for sid, g in prices.groupby("security_id"):
        g = g.drop_duplicates("session", keep=False).set_index("session").sort_index()
        sp = pd.Series(dtype=float)
        if actions is not None and len(actions):
            a = actions[(actions.security_id == sid) & actions.action_type.isin(["split", "bonus"])]
            sp = pd.Series(a.ratio.astype(float).values, index=pd.to_datetime(a.ex_date)).groupby(level=0).prod()
        raw, ev, ok = reconstruct_raw_units(g[["open", "high", "low", "close", "volume"]].astype(float), sp)
        evidence[str(sid)] = ev
        if not ok:
            issues.append({"session": g.index[0], "security_id": str(sid), "issue": "ambiguous_split_basis",
                           "detail": json.dumps(ev), "action": "security_quarantined"})
            continue
        for c in ("open", "high", "low", "close", "volume"):
            g[c] = raw[c]
        parts.append(g.reset_index())
    if not parts:
        raise ValueError("Every security was quarantined because its split basis could not be verified")
    return pd.concat(parts, ignore_index=True), issues, evidence


def read_bhavcopy(path: str | Path) -> pd.DataFrame:
    """One daily NSE cash bhavcopy file (.csv or .zip), either layout, normalised to one schema."""
    path = Path(path)
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".csv")]
            if len(names) != 1:
                raise ValueError(f"{path.name}: expected exactly one CSV, found {len(names)}")
            df = pd.read_csv(io.BytesIO(z.read(names[0])))
    else:
        df = pd.read_csv(path)
    df.columns = [str(c).strip() for c in df.columns]
    if set(UDIFF) <= set(df.columns):
        df = df[df.get("Sgmt", "CM").astype(str).str.strip().eq("CM")] if "Sgmt" in df else df
        out, layout = df[list(UDIFF)].rename(columns=UDIFF), "udiff"
        out["session"] = pd.to_datetime(out["session"], format="%Y-%m-%d")
    elif set(LEGACY) <= set(df.columns):
        out, layout = df[list(LEGACY)].rename(columns=LEGACY), "legacy"
        out["session"] = pd.to_datetime(out["session"].astype(str).str.title(), format="%d-%b-%Y")
    else:
        raise ValueError(f"{path.name}: not a recognised NSE cash bhavcopy layout")
    for c in ("symbol", "series", "isin"):
        out[c] = out[c].astype(str).str.strip()
    out["layout"] = layout
    return out[out.series == "EQ"].reset_index(drop=True)


def load_bhavcopies(folder: str | Path, tables_dir: str | Path | None = None) -> MarketData:
    """Bhavcopies supply OHLC, volume, traded value, ISIN, series and symbol. They do NOT supply sector,
    corporate actions, borrowing terms, margin or fees; give those as dated tables in tables_dir."""
    folder = Path(folder)
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in (".csv", ".zip"))
    if not files:
        raise FileNotFoundError(f"No bhavcopy .csv or .zip files in {folder}")
    issues: list[dict] = []
    frames = []
    for f in files:
        try:
            frames.append(read_bhavcopy(f))
        except (ValueError, zipfile.BadZipFile) as e:
            issues.append({"session": pd.NaT, "security_id": "*FILE*", "issue": "unreadable_file",
                           "detail": f"{f.name}: {e}", "action": "file_rejected"})
    if not frames:
        raise ValueError("No readable bhavcopy files")
    df = pd.concat(frames, ignore_index=True).sort_values(["session", "symbol"]).reset_index(drop=True)
    # Stable ID, decided causally in date order. A rename keeps its ISIN; a face-value split gets a
    # new ISIN but keeps trading under the same symbol without a break.
    isin_id: dict[str, str] = {}
    sym_last: dict[str, tuple[str, pd.Timestamp]] = {}
    ids = []
    for r in df[["session", "symbol", "isin"]].itertuples(index=False):
        sid = isin_id.get(r.isin)
        if sid is None:
            prev = sym_last.get(r.symbol)
            if prev and (r.session - prev[1]).days <= SYMBOL_CONTINUITY_DAYS and r.session > prev[1]:
                sid = prev[0]
                issues.append({"session": r.session, "security_id": sid, "issue": "isin_change",
                               "detail": f"{r.symbol} now {r.isin}; usually a face-value split - supply it in actions",
                               "action": "id_linked"})
            else:
                sid = r.isin
            isin_id[r.isin] = sid
        sym_last[r.symbol] = (sid, r.session)
        ids.append(sid)
    df["security_id"] = ids
    tables = load_tables(Path(tables_dir)) if tables_dir else {}
    if "symbols" not in tables:
        rows = []
        for sid, g in df.groupby("security_id"):
            run = (g.symbol != g.symbol.shift()).cumsum()
            spans = [(k.symbol.iloc[0], k.session.iloc[0]) for _, k in g.groupby(run)]
            for i, (s, a) in enumerate(spans):
                end = spans[i + 1][1] - pd.Timedelta(days=1) if i + 1 < len(spans) else pd.NaT
                rows.append((sid, s, a, end))
        tables["symbols"] = pd.DataFrame(rows, columns=TABLE_COLUMNS["symbols"])
    meta = {"provider": "NSE cash bhavcopy (local files)", "synthetic": False, "price_basis": "raw exchange prices",
            "files": [f.name for f in files], "layouts": sorted(df.layout.unique())}
    return build_market_data(df, tables, meta, extra_issues=issues)
