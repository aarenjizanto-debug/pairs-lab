"""Development-only, one-at-a-time experiments. Receives truncated data; never picks a winner."""
from __future__ import annotations

from collections.abc import Callable

import pandas as pd

from .config import Config
from .data.model import MarketData
from .engine import simulate
from .evaluation import exclusion_attribution, metrics
from .protocol import Plan, make_plan
from .statistics import Formation, run_formation


class FormationCache:
    """In-memory only. The key contains every setting a formation depends on."""

    def __init__(self, data: MarketData):
        self.data, self.store = data, {}

    def prewarm(self, cfg: Config, cutoffs: list[int], workers: int) -> None:
        """Fit several cutoffs in parallel processes. Results are identical; only the wait is shorter."""
        if workers <= 1:
            return
        from concurrent.futures import ProcessPoolExecutor
        try:
            pool = ProcessPoolExecutor(workers)
        except (OSError, NotImplementedError):  # locked-down systems: provider() fits them one at a time instead
            return
        with pool as ex:
            jobs = {c: ex.submit(run_formation, self.data, c, cfg) for c in cutoffs}
            for c, j in jobs.items():
                self.store[(c, cfg.protocol.formation, cfg.stats, cfg.universe)] = j.result()

    def provider(self, cfg: Config) -> Callable[[int], Formation]:
        def get(cutoff: int) -> Formation:
            k = (cutoff, cfg.protocol.formation, cfg.stats, cfg.universe)
            if k not in self.store:
                self.store[k] = run_formation(self.data, cutoff, cfg)
            return self.store[k]
        return get


VARIANTS: list[tuple[str, str, dict]] = [
    ("Primary model", "unchanged defaults", {}),
    ("Entry threshold 1.5", "entry_z", {"signal": {"entry_z": 1.5}}),
    ("Entry threshold 2.5", "entry_z", {"signal": {"entry_z": 2.5}}),
    ("Exit threshold 0", "exit_z", {"signal": {"exit_z": 0.0}}),
    ("Exit threshold 1", "exit_z", {"signal": {"exit_z": 1.0}}),
    ("Formation 252 sessions", "formation", {"protocol": {"formation": 252}}),
    ("Formation 756 sessions", "formation", {"protocol": {"formation": 756}}),
    ("One extra session of delay", "execution", {"execution": {"lag_sessions": 2}}),
    ("Short leg fills one session late", "execution", {"execution": {"short_leg_delay": True}}),
    ("Doubled costs, full rerun", "costs", {"cost": {"friction_multiplier": 2.0}}),
]


def run_sensitivity(dev: MarketData, cfg: Config, plan: Plan, cache: FormationCache,
                    progress=lambda *_: None, on_attempt=lambda *_: None) -> pd.DataFrame:
    longest = max([cfg.protocol.formation] + [v[2]["protocol"]["formation"] for v in VARIANTS if "protocol" in v[2]])
    common = [b for b in plan.development if b.cutoff + 1 >= longest]
    skip_long = not common
    if skip_long:
        common = list(plan.development)
    rows = []
    for k, (name, dim, change) in enumerate(VARIANTS):
        progress(k / len(VARIANTS), f"Sensitivity: {name}")
        row = {"variant": name, "varies": dim, "status": "ok", "detail": "", "blocks": len(common)}
        try:
            c = cfg.with_(**change)
            if c.protocol.formation > common[0].cutoff + 1:
                row.update(status="skipped", detail=f"needs {c.protocol.formation} sessions before the first common block")
            else:
                s = simulate(dev, c, common, "sensitivity", cache.provider(c))
                m, x = metrics(s.daily, s.trades, c.capital, c.evaluation), exclusion_attribution(s.trades)
                row.update({q: m[q] for q in ("start", "end", "net_pnl", "gross_pnl", "total_cost", "total_return", "sharpe",
                                              "max_drawdown", "round_trips", "win_rate", "turnover")})
                row.update(net_without_best_pair=x["net_without_best_pair"], net_without_best_trade=x["net_without_best_trade"],
                           halted=bool((s.events.event == "drawdown_halt").any()) if len(s.events) else False)
                if s.unresolved:
                    row.update(status="incomplete", detail="; ".join(s.incomplete_reasons))
        except Exception as e:  # a failed variant is reported, not hidden
            row.update(status="failed", detail=f"{type(e).__name__}: {e}")
        on_attempt(name, change, row)
        rows.append(row)
    return pd.DataFrame(rows)


__all__ = ["FormationCache", "VARIANTS", "run_sensitivity", "make_plan"]
