"""Point-in-time universe and candidate family. Reads only rows at or before the cutoff."""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

import numpy as np
import pandas as pd

from .config import Config
from .data.model import MarketData


@dataclass
class Universe:
    cutoff: pd.Timestamp
    members: list[str]
    sector: dict[str, str]  # empty string when unknown
    median_turnover: dict[str, float]
    exclusions: list[dict] = field(default_factory=list)
    family: str = ""
    pairs: list[tuple[str, str]] = field(default_factory=list)


def sector_map(data: MarketData, when: pd.Timestamp) -> dict[str, str]:
    t = data.asof("sectors", when)
    return {r.security_id: str(r.sector) for r in t.itertuples(index=False)}


def select_universe(data: MarketData, cutoff_idx: int, cfg: Config) -> Universe:
    L = cfg.protocol.formation
    when = data.sessions[cutoff_idx]
    lo = cutoff_idx - L + 1
    if lo < 0:
        raise ValueError("Not enough sessions before the cutoff for a full formation window")
    S = data.signal.iloc[lo:cutoff_idx + 1]
    close = data.fields["close"].iloc[lo:cutoff_idx + 1]
    liq = data.fields["turnover"].iloc[cutoff_idx - cfg.universe.liquidity_window + 1:cutoff_idx + 1]
    sectors = sector_map(data, when)
    listings = data.asof("listings", when) if data.has("listings") else None
    elig = data.asof("eligibility", when) if data.has("eligibility") else None
    wl = set(cfg.universe.watchlist)
    u = Universe(when, [], {}, {})
    cands = []

    def drop(sid, reason, detail=""):
        u.exclusions.append({"cutoff": when, "security_id": sid, "reason": reason, "detail": detail})

    for sid in data.securities:
        if wl and sid not in wl and data.symbol_on(sid, when) not in wl:
            drop(sid, "not_in_watchlist")
            continue
        if listings is not None:
            r = listings[listings.security_id == sid]
            if r.empty or r.iloc[-1].listed_from > when:
                drop(sid, "not_listed_on_date")
                continue
            d = r.iloc[-1].delisted_on
            if pd.notna(d) and d <= when:
                drop(sid, "delisted")
                continue
        if elig is not None:
            r = elig[elig.security_id == sid]
            if r.empty or not bool(r.iloc[-1].eligible):
                drop(sid, "not_eligible_on_date")
                continue
        n = int(np.isfinite(S[sid].to_numpy()).sum())
        if n < L or close[sid].isna().any():
            drop(sid, "insufficient_valid_sessions", f"{n}/{L}")
            continue
        med = float(np.median(liq[sid].to_numpy()))
        if not med >= cfg.universe.min_median_turnover_inr:
            drop(sid, "below_liquidity_floor", f"median turnover {med:.0f}")
            continue
        cands.append((sid, med))
    cands.sort(key=lambda x: (-x[1], x[0]))
    for sid, med in cands[cfg.universe.max_names:]:
        drop(sid, "below_liquidity_rank")
    for sid, med in cands[:cfg.universe.max_names]:
        u.members.append(sid)
        u.median_turnover[sid] = med
        u.sector[sid] = sectors.get(sid, "")
    u.members.sort()
    allp = list(combinations(u.members, 2))  # ascending stable IDs: Y = first, X = second
    if cfg.universe.pair_family == "all_pairs":
        u.family, u.pairs = "all eligible pairs (exploratory)", allp
    elif not data.has("sectors"):
        u.family, u.pairs = "all eligible pairs (sector history unavailable)", allp
    else:
        u.family = "pairs within the same dated sector"
        u.pairs = [(a, b) for a, b in allp if u.sector[a] and u.sector[a] == u.sector[b]]
    return u
