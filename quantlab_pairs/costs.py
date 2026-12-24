"""Execution drag, versioned Indian fee schedules, and the labelled all-in fee proxy."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import pandas as pd

from .config import CostConfig

BP = 1e-4
ZERODHA = "https://zerodha.com/charges/"
B2023 = "https://zerodha.com/marketintel/bulletin/347967/revision-in-transaction-charges-and-stt-from-1st-april-2023"
B2024A = "https://zerodha.com/marketintel/bulletin/373933/revision-in-nse-transaction-charges-from-april-1-2024"
B2024B = "https://zerodha.com/marketintel/bulletin/391488/revision-in-transactions-charges-from-1st-october-2024"
OBSERVED = "rate shown on the charges page on 2026-12-23; start date NOT stated there"


@dataclass
class Fill:
    fill_id: str
    session: pd.Timestamp
    trade_id: str
    pair: str
    security_id: str
    side: int  # +1 buy, -1 sell
    qty: int
    ref_price: float
    exec_price: float
    purpose: str
    reason: str = ""
    order_id: str = ""
    block: int = 0
    fees: dict[str, float] = field(default_factory=dict)
    fee_basis: str = ""

    @property
    def turnover(self) -> float:
        return self.qty * self.exec_price

    @property
    def execution_drag(self) -> float:
        """Adverse price difference, always >= 0. Already inside exec_price: never debit it again."""
        return self.side * self.qty * (self.exec_price - self.ref_price)

    @property
    def fee_total(self) -> float:
        return sum(self.fees.values())

    @property
    def net_cash(self) -> float:
        return -self.side * self.turnover - self.fee_total


def executed_price(ref: float, side: int, c: CostConfig) -> float:
    return ref * (1 + side * (c.half_spread_bps + c.slippage_bps) * c.friction_multiplier * BP)


@dataclass(frozen=True)
class FeeRule:
    component: str
    effective_from: str
    effective_to: str | None
    rate: float = 0.0
    flat: float = 0.0
    side: str = "both"  # both | buy | sell
    aggregation: str = "day"  # order | day | isin_day | on_components
    base: tuple[str, ...] = ("turnover",)
    rounding: str = "none"  # none | rupee | paisa
    source: str = ""
    note: str = ""


@dataclass(frozen=True)
class FeeSchedule:
    schedule_id: str
    product: str
    account_category: str
    rules: tuple[FeeRule, ...]
    required: tuple[str, ...]

    def active(self, day: pd.Timestamp) -> list[FeeRule]:
        return [r for r in self.rules if pd.Timestamp(r.effective_from) <= day
                and (r.effective_to is None or day <= pd.Timestamp(r.effective_to))]

    def missing(self, day: pd.Timestamp) -> list[str]:
        have = {r.component for r in self.active(day)}
        return [c for c in self.required if c not in have]

    def charge(self, day: pd.Timestamp, fills: list[Fill]) -> list[dict[str, float]]:
        out: list[dict[str, float]] = [defaultdict(float) for _ in fills]
        rules = sorted(self.active(day), key=lambda r: r.aggregation == "on_components")

        def rnd(v, how):
            return float(int(v + 0.5)) if how == "rupee" else (round(v, 2) if how == "paisa" else v)

        for r in rules:
            idx = [i for i, f in enumerate(fills) if r.side == "both" or (r.side == "buy") == (f.side > 0)]
            if not idx:
                continue
            if r.aggregation == "order":
                for i in idx:
                    out[i][r.component] += rnd(r.flat + r.rate * fills[i].turnover, r.rounding)
                continue
            if r.aggregation == "on_components":
                base = {i: sum(out[i].get(b, 0.0) for b in r.base) for i in idx}
                groups = [idx]
            else:
                base = {i: fills[i].turnover for i in idx}
                groups = [idx]
                if r.aggregation == "isin_day":
                    by = defaultdict(list)
                    for i in idx:
                        by[fills[i].security_id].append(i)
                    groups = list(by.values())
            for g in groups:
                tot = sum(base[i] for i in g)
                if tot <= 0:
                    continue
                amt = rnd(r.flat + r.rate * tot, r.rounding)
                for i in g:  # allocate the aggregated charge back to fills pro rata
                    out[i][r.component] += amt * base[i] / tot
        return [dict(o) for o in out]


def _exchange(rate, a, b, src, note=""):
    return FeeRule("exchange_transaction", a, b, rate=rate, source=src, note=note)


SCHEDULES: dict[str, FeeSchedule] = {
    "discount_broker_resident_individual": FeeSchedule(
        "discount_broker_resident_individual", "NSE equity delivery",
        "resident individual at a zero-delivery-brokerage discount broker (illustrative; confirm your own tariff)",
        (
            FeeRule("brokerage", "2023-04-01", None, aggregation="order", source=ZERODHA, note=OBSERVED),
            FeeRule("stt", "2023-04-01", None, rate=0.001, rounding="rupee", source=ZERODHA,
                    note="both sides; bulletins for Apr 2023 and Oct 2024 changed F&O STT only"),
            _exchange(0.0000325, "2023-04-01", "2024-03-31", B2023),
            _exchange(0.0000322, "2024-04-01", "2024-09-30", B2024A),
            _exchange(0.0000297, "2024-10-01", "2026-02-28", B2024B),
            _exchange(0.0000307, "2026-03-01", None, ZERODHA,
                      "rate from charges page; NSE circular FA73061 dates a revision to 2026-03-01 but its "
                      "table could not be read, so the link between the two is an inference"),
            FeeRule("sebi_turnover", "2023-04-01", None, rate=1e-6, source=ZERODHA, note=OBSERVED),
            FeeRule("stamp_duty", "2023-04-01", None, rate=0.00015, side="buy", rounding="rupee", source=ZERODHA, note=OBSERVED),
            FeeRule("depository", "2023-04-01", None, flat=13.0, side="sell", aggregation="isin_day", source=B2024B,
                    note="Rs 13 both before and after the Oct 2024 split change; earlier start not verified"),
            FeeRule("gst", "2023-04-01", None, rate=0.18, aggregation="on_components",
                    base=("brokerage", "exchange_transaction", "sebi_turnover", "depository"), source=ZERODHA),
        ),
        ("brokerage", "stt", "exchange_transaction", "sebi_turnover", "stamp_duty", "depository", "gst")),
}


class FeeModel:
    """One day's fills in, itemised charges out. The proxy replaces the whole bundle, never adds to it."""

    def __init__(self, c: CostConfig, schedule: FeeSchedule | None = None):
        self.c = c
        self.schedule = schedule or SCHEDULES.get(c.fee_schedule_id)
        if c.fee_model == "schedule" and self.schedule is None:
            raise ValueError(f"Unknown fee schedule {c.fee_schedule_id!r}")

    def coverage_gap(self, day: pd.Timestamp) -> list[str]:
        return self.schedule.missing(day) if self.c.fee_model == "schedule" else []

    def charge(self, day: pd.Timestamp, fills: list[Fill]) -> None:
        if not fills:
            return
        m = self.c.friction_multiplier
        if self.c.fee_model == "schedule" and not self.schedule.missing(day):
            for f, items in zip(fills, self.schedule.charge(day, fills)):
                f.fees, f.fee_basis = {k: v * m for k, v in items.items()}, self.schedule.schedule_id
        else:
            for f in fills:
                f.fees = {"fee_bundle_proxy": f.turnover * self.c.fee_proxy_bps * BP * m}
                f.fee_basis = f"proxy {self.c.fee_proxy_bps:g} bp of turnover"

    def estimate(self, day: pd.Timestamp, turnover: float) -> float:
        """Conservative reserve for one fill, before the day's aggregation is known."""
        if self.c.fee_model == "schedule" and not self.schedule.missing(day):
            return (turnover * 0.0013 + 20) * self.c.friction_multiplier
        return turnover * self.c.fee_proxy_bps * BP * self.c.friction_multiplier


def four_fill_cost_estimate(gross_target: float, holding_nights: float, short_fraction: float, c: CostConfig) -> dict:
    turnover = 2 * gross_target
    ex = turnover * (c.half_spread_bps + c.slippage_bps) * BP * c.friction_multiplier
    fee = turnover * c.fee_proxy_bps * BP * c.friction_multiplier
    bor = gross_target * short_fraction * c.borrow_annual_rate * holding_nights / 365 * c.friction_multiplier
    return {"execution": ex, "fees": fee, "borrow": bor, "total": ex + fee + bor}
