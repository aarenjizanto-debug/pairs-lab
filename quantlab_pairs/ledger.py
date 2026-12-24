"""Single cash-and-shares ledger. Equity is always cash + signed holdings + accrued dividends."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .costs import Fill
from .statistics import PairTest


@dataclass
class Loan:
    loan_id: str
    trade_id: str
    security_id: str
    qty: float
    opened: pd.Timestamp
    basis: str
    fee_per_share: float = 0.0
    fees_charged: float = 0.0
    expiry: pd.Timestamp | None = None
    early_repayment: bool = True
    recall_date: pd.Timestamp | None = None
    closed: pd.Timestamp | None = None
    status: str = "open"
    source: str = ""
    sale_proceeds: float = 0.0  # cash locked from the short sale


@dataclass
class Trade:
    trade_id: str
    model: PairTest
    direction: int
    block: int
    decision_session: pd.Timestamp
    decision_z: float
    z_prev: float
    entry_idx: int = -1
    entry_session: pd.Timestamp | None = None
    exit_session: pd.Timestamp | None = None
    exit_idx: int = -1
    exit_reason: str = ""
    exit_decision_session: pd.Timestamp | None = None
    exit_z: float = float("nan")
    qty: dict[str, float] = field(default_factory=dict)
    entry_qty: dict[str, int] = field(default_factory=dict)
    ref_cash: float = 0.0  # flows at reference prices, plus dividends and cash in lieu
    dividends: float = 0.0
    drag: float = 0.0
    fees: float = 0.0
    borrow: float = 0.0
    turnover: float = 0.0
    n_fills: int = 0
    exiting: bool = False
    complete: bool = True  # False while a delayed short leg is still outstanding
    fresh_entry_equity: float = float("nan")

    @property
    def is_open(self) -> bool:
        return any(q != 0 for q in self.qty.values())

    def gross(self, marks: dict[str, float]) -> float:
        return self.ref_cash + sum(q * marks[s] for s, q in self.qty.items() if q)

    def net(self, marks: dict[str, float]) -> float:
        return self.gross(marks) - self.drag - self.fees - self.borrow


class Portfolio:
    def __init__(self, capital: float, collateral_fraction: float = 1.0):
        self.capital = float(capital)
        self.cash = float(capital)  # all cash, including restricted short-sale proceeds
        self.collateral_fraction = collateral_fraction
        self.trades: list[Trade] = []
        self.loans: list[Loan] = []
        self.accruals: list[dict] = []  # signed dividend receivable / payable
        self.locked: list[tuple[pd.Timestamp, float]] = []  # collateral outliving its trade
        self.marks: dict[str, float] = {}
        self.realised = 0.0

    # --- views -------------------------------------------------------------
    def open_trades(self) -> list[Trade]:
        return [t for t in self.trades if t.is_open]

    def holdings(self) -> dict[str, float]:
        h: dict[str, float] = {}
        for t in self.open_trades():
            for s, q in t.qty.items():
                if q:
                    h[s] = h.get(s, 0) + q
        return h

    def values(self) -> dict[str, float]:
        return {s: q * self.marks[s] for s, q in self.holdings().items()}

    def dividend_balance(self) -> tuple[float, float]:
        r = sum(a["amount"] for a in self.accruals if a["amount"] > 0)
        p = -sum(a["amount"] for a in self.accruals if a["amount"] < 0)
        return r, p

    def equity(self) -> float:
        r, p = self.dividend_balance()
        return self.cash + sum(self.values().values()) + r - p

    def short_value(self) -> float:
        return sum(-q * self.marks[s] for t in self.open_trades() for s, q in t.qty.items() if q < 0)

    def restricted(self) -> tuple[float, float]:
        """(locked short-sale proceeds, collateral). Both sit inside `cash`; neither adds equity."""
        proceeds = sum(ln.sale_proceeds for ln in self.loans if ln.status == "open")
        return proceeds, self.collateral_fraction * self.short_value() + sum(a for _, a in self.locked)

    def free_cash(self) -> float:
        return self.cash - sum(self.restricted()) - self.dividend_balance()[1]

    # --- events ------------------------------------------------------------
    def apply_fill(self, t: Trade, f: Fill) -> None:
        """Post one fill's price flow. Its fees are posted once per day by post_fees."""
        signed = f.side * f.qty
        t.qty[f.security_id] = t.qty.get(f.security_id, 0) + signed
        self.cash -= signed * f.exec_price
        t.ref_cash -= signed * f.ref_price
        t.drag += f.execution_drag
        t.turnover += f.turnover
        t.n_fills += 1

    def post_fees(self, t: Trade, f: Fill) -> None:
        self.cash -= f.fee_total
        t.fees += f.fee_total

    def post_borrow(self, t: Trade, loan: Loan, amount: float) -> None:
        self.cash -= amount
        t.borrow += amount
        loan.fees_charged += amount

    def apply_split(self, sid: str, ratio: float) -> list[str]:
        notes = []
        if sid in self.marks:
            self.marks[sid] /= ratio
        for t in self.open_trades():
            q = t.qty.get(sid, 0)
            if not q:
                continue
            exact = round(q * ratio, 9)
            whole = float(int(exact))
            frac = exact - whole
            if frac:  # cash in lieu at the split-adjusted previous mark; value neutral
                amt = frac * self.marks[sid]
                self.cash += amt
                t.ref_cash += amt
                notes.append(f"{sid} fractional entitlement {frac:+.4f} settled in cash {amt:+.2f}")
            t.qty[sid] = whole
        for ln in self.loans:
            if ln.security_id == sid and ln.status == "open":
                ln.qty = float(int(round(ln.qty * ratio, 9)))
                ln.fee_per_share /= ratio
        return notes

    def accrue_dividend(self, sid: str, amount: float, pay_date: pd.Timestamp, ex: pd.Timestamp) -> float:
        total = 0.0
        for t in self.open_trades():
            q = t.qty.get(sid, 0)
            if q:
                v = q * amount
                self.accruals.append({"trade_id": t.trade_id, "security_id": sid, "ex_date": ex, "pay_date": pay_date,
                                      "amount": v})
                t.ref_cash += v
                t.dividends += v
                total += v
        return total

    def settle(self, day: pd.Timestamp) -> None:
        due = [a for a in self.accruals if a["pay_date"] <= day]
        self.cash += sum(a["amount"] for a in due)
        self.accruals = [a for a in self.accruals if a["pay_date"] > day]
        self.locked = [(d, v) for d, v in self.locked if d > day]
