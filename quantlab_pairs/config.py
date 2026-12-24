"""Typed, immutable, hashable configuration. Every value is an experimental assumption."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field, fields, is_dataclass, replace
from pathlib import Path
from typing import Any

MODE_DOCUMENTED = "historical_documented"
MODE_ASSUMPTIONS = "historical_assumptions"
MODE_SYNTHETIC = "synthetic_demo"
MODE_LABELS = {
    MODE_DOCUMENTED: "Historical with documented borrowing",
    MODE_ASSUMPTIONS: "Historical with assumptions",
    MODE_SYNTHETIC: "Synthetic demo",
}
MODE_ALIASES = {"strict": MODE_DOCUMENTED, "documented": MODE_DOCUMENTED,
                "assumptions": MODE_ASSUMPTIONS, "demo": MODE_SYNTHETIC, "synthetic": MODE_SYNTHETIC}
FAMILIES = ("sector", "all_pairs")


@dataclass(frozen=True)
class UniverseConfig:
    max_names: int = 100
    liquidity_window: int = 60
    min_median_turnover_inr: float = 1e8  # Rs 10 crore
    pair_family: str = "sector"  # "sector" or the separate exploratory "all_pairs"
    watchlist: tuple[str, ...] = ()  # optional security IDs / symbols


@dataclass(frozen=True)
class ProtocolConfig:
    formation: int = 504
    trading: int = 63
    holdout: int = 252
    min_dev_blocks: int = 4
    trailing_years: int = 8


@dataclass(frozen=True)
class StatsConfig:
    alpha: float = 0.05
    adf_level_min_p: float = 0.05
    adf_diff_max_p: float = 0.05
    beta_min: float = 0.2
    beta_max: float = 5.0
    min_spread_std: float = 0.002
    duplicate_corr: float = 0.995
    half_life_min: float = 2.0
    half_life_max: float = 30.0
    max_beta_drift: float = 0.30
    max_pairs: int = 5
    max_pairs_per_sector: int = 2


@dataclass(frozen=True)
class SignalConfig:
    entry_z: float = 2.0
    exit_z: float = 0.5
    stop_z: float = 3.5
    max_holding_sessions: int = 20
    cooldown_sessions: int = 5


@dataclass(frozen=True)
class RiskConfig:
    pair_gross: float = 0.20
    max_gross: float = 1.00
    max_net: float = 0.25
    max_security: float = 0.15
    max_sector: float = 0.40
    max_adv_fraction: float = 0.005
    adv_window: int = 20
    drawdown_halt: float = 0.05
    rounding_tolerance: float = 0.05
    entry_headroom: float = 0.02  # sizing buffer so an ordinary open gap does not void an order
    maintenance_tolerance: float = 0.05  # breaches are always logged; forced exit beyond this band


@dataclass(frozen=True)
class CostConfig:
    fee_model: str = "proxy"  # "proxy" | "schedule"
    fee_schedule_id: str = "discount_broker_resident_individual"
    fee_proxy_bps: float = 15.0
    half_spread_bps: float = 2.0
    slippage_bps: float = 3.0
    borrow_model: str = "assumed"  # "assumed" | "documented"
    borrow_annual_rate: float = 0.08
    collateral_fraction: float = 1.0
    dividend_settlement_days: int = 30  # used only when no payment date is supplied
    friction_multiplier: float = 1.0


@dataclass(frozen=True)
class ExecutionConfig:
    lag_sessions: int = 1  # 1 = next open; 2 = one extra session of delay (stress test)
    short_leg_delay: bool = False  # stress: short leg fills one session late or the long is unwound


@dataclass(frozen=True)
class EvaluationConfig:
    bootstrap_resamples: int = 2000
    bootstrap_block: int = 20
    bootstrap_seed: int = 42
    sessions_per_year: int = 252
    min_trades: int = 30
    min_active_blocks: int = 3


@dataclass(frozen=True)
class Config:
    mode: str = MODE_ASSUMPTIONS
    capital: float = 1_000_000.0
    synthetic_seed: int = 7
    universe: UniverseConfig = field(default_factory=UniverseConfig)
    protocol: ProtocolConfig = field(default_factory=ProtocolConfig)
    stats: StatsConfig = field(default_factory=StatsConfig)
    signal: SignalConfig = field(default_factory=SignalConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    cost: CostConfig = field(default_factory=CostConfig)
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    evaluation: EvaluationConfig = field(default_factory=EvaluationConfig)

    def __post_init__(self) -> None:
        def need(ok: bool, msg: str) -> None:
            if not ok:
                raise ValueError(f"Invalid configuration: {msg}")

        need(self.mode in MODE_LABELS, f"unknown mode {self.mode!r}")
        need(self.capital > 0, "capital must be positive")
        need(self.universe.pair_family in FAMILIES, "pair_family must be 'sector' or 'all_pairs'")
        p, s, r, c = self.protocol, self.signal, self.risk, self.cost
        need(p.formation >= 60 and p.formation % 2 == 0, "formation must be an even number >= 60")
        need(p.trading >= 5, "trading block must be >= 5 sessions")
        need(p.holdout > 0 and p.holdout % p.trading == 0, "holdout must be whole trading blocks")
        need(0 <= s.exit_z < s.entry_z < s.stop_z, "need 0 <= exit_z < entry_z < stop_z")
        need(0 < r.pair_gross <= r.max_gross <= 1, "need 0 < pair_gross <= max_gross <= 1")
        need(0 < r.drawdown_halt < 1, "drawdown_halt must be in (0, 1)")
        need(c.fee_model in ("proxy", "schedule"), "fee_model must be proxy or schedule")
        need(c.borrow_model in ("assumed", "documented"), "borrow_model must be assumed or documented")
        need(min(c.fee_proxy_bps, c.half_spread_bps, c.slippage_bps, c.borrow_annual_rate,
                 c.friction_multiplier) >= 0, "costs cannot be negative")
        need(self.execution.lag_sessions in (1, 2), "lag_sessions must be 1 or 2")
        if self.mode == MODE_DOCUMENTED:
            need(c.borrow_model == "documented" and c.fee_model == "schedule",
                 "documented mode requires documented borrowing and an itemised fee schedule; "
                 "it is never relaxed to proxies")

    def to_dict(self) -> dict[str, Any]:
        return json.loads(json.dumps(asdict(self)))

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()

    def with_(self, **sections: Any) -> "Config":
        """with_(signal={'entry_z': 1.5}, capital=5e5) -> new validated Config."""
        kw = {}
        for k, v in sections.items():
            cur = getattr(self, k)
            kw[k] = replace(cur, **v) if is_dataclass(cur) and isinstance(v, dict) else v
        return replace(self, **kw)


def config_from_dict(d: dict[str, Any]) -> Config:
    base, kw = Config.__dataclass_fields__, {}
    unknown = set(d) - set(base)
    if unknown:
        raise ValueError(f"Unknown configuration keys: {sorted(unknown)}")
    defaults = {"universe": UniverseConfig, "protocol": ProtocolConfig, "stats": StatsConfig,
                "signal": SignalConfig, "risk": RiskConfig, "cost": CostConfig,
                "execution": ExecutionConfig, "evaluation": EvaluationConfig}
    for k, v in d.items():
        if k in defaults:
            cls = defaults[k]
            bad = set(v) - {f.name for f in fields(cls)}
            if bad:
                raise ValueError(f"Unknown keys in {k}: {sorted(bad)}")
            v = dict(v)
            if k == "universe" and "watchlist" in v:
                v["watchlist"] = tuple(v["watchlist"])
            kw[k] = cls(**v)
        else:
            kw[k] = v
    return Config(**kw)


def load_config(path: str | Path) -> Config:
    return config_from_dict(json.loads(Path(path).read_text()))


def for_mode(cfg: Config, mode: str) -> Config:
    """Apply a mode's mandatory cost policies. Strict mode tightens; nothing loosens it."""
    mode = MODE_ALIASES.get(mode, mode)
    if mode == MODE_DOCUMENTED:
        return replace(cfg, mode=mode, cost=replace(cfg.cost, borrow_model="documented", fee_model="schedule"))
    return replace(cfg, mode=mode, cost=replace(cfg.cost, borrow_model="assumed"))
