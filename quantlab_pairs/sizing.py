"""Share quantities and pre-trade limits, from information available at the decision close."""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Sizing:
    qty_y: int
    qty_x: int
    gross_target: float
    reason: str = ""  # empty when accepted
    binding: str = ""

    @property
    def ok(self) -> bool:
        return not self.reason


def leg_weights(direction: int, beta: float) -> tuple[float, float]:
    return direction / (1 + beta), -direction * beta / (1 + beta)


def hedge_quantities(direction: int, beta: float, gross: float, close_y: float, close_x: float,
                     tolerance: float = 0.05) -> Sizing:
    """Notional weights 1/(1+beta) and beta/(1+beta); whole shares, rounded towards zero."""
    wy, wx = leg_weights(direction, beta)
    # The tiny epsilon stops exact ratios such as 100000/250 from flooring to 399 in binary floats.
    qy = int(math.copysign(math.floor(abs(wy * gross / close_y) + 1e-9), wy))
    qx = int(math.copysign(math.floor(abs(wx * gross / close_x) + 1e-9), wx))
    if qy == 0 or qx == 0:
        return Sizing(qy, qx, gross, "zero_share_leg")
    actual = abs(qx * close_x) / abs(qy * close_y)
    if abs(actual / beta - 1) > tolerance:
        return Sizing(qy, qx, gross, "rounding_error_above_tolerance")
    return Sizing(qy, qx, gross)


def cap_from_signed(limit: float, current: float, weight: float) -> float:
    """Largest G >= 0 with |current + weight * G| <= limit."""
    if weight == 0:
        return math.inf if abs(current) <= limit else 0.0
    room = limit - current if weight > 0 else limit + current
    return max(0.0, room / abs(weight))
