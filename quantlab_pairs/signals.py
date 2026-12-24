"""Pure signal rules on completed closes. No prices, sizes or portfolio state here."""
from __future__ import annotations

import math

from .config import SignalConfig

LONG, SHORT = 1, -1  # long spread = buy Y / short X; short spread = short Y / buy X


def zscore(log_sy: float, log_sx: float, alpha: float, beta: float, mean: float, std: float) -> float:
    return ((log_sy - alpha - beta * log_sx) - mean) / std


def entry_signal(z_prev: float, z: float, c: SignalConfig) -> int:
    """+1, -1 or 0. Requires a fresh crossing; a jump to or beyond the stop is ignored."""
    if not (math.isfinite(z_prev) and math.isfinite(z)):
        return 0
    if z_prev > -c.entry_z and -c.stop_z < z <= -c.entry_z:
        return LONG
    if z_prev < c.entry_z and c.entry_z <= z < c.stop_z:
        return SHORT
    return 0


def exit_signal(direction: int, z: float, held_sessions: int, c: SignalConfig) -> str | None:
    """Priority inside the strategy: stop, then time, then convergence."""
    if math.isfinite(z) and direction * z <= -c.stop_z:
        return "stop"
    if held_sessions >= c.max_holding_sessions:
        return "time_exit"
    if math.isfinite(z) and direction * z >= -c.exit_z:
        return "convergence"
    return None
