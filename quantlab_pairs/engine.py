"""Deterministic event loop: decide on completed closes, fill at a later open, mark at the close.

Order of one session: corporate actions -> dividends and overnight loan cost -> exits -> entries ->
fees -> close marks -> reconciliation -> risk checks -> decisions for the next open."""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from .config import Config
from .costs import FeeModel, FeeSchedule, Fill, executed_price
from .data.model import MarketData, action_maps
from .ledger import Loan, Portfolio, Trade
from .signals import entry_signal, exit_signal
from .sizing import Sizing, cap_from_signed, hedge_quantities, leg_weights
from .statistics import Formation, PairTest, run_formation

RECON_TOLERANCE = 0.005  # half a paisa
FORCED = ("drawdown_halt", "loan_recall", "loan_expiry", "exposure_breach", "margin_shortfall", "missing_leg",
          "delisting", "quarantined_data")


class ReconciliationError(AssertionError):
    pass


@dataclass(frozen=True)
class Block:
    number: int
    cutoff: int  # formation close (0-based session index)
    start: int
    end: int


@dataclass
class Order:
    order_id: str
    kind: str  # entry | exit | short_leg
    decision_idx: int
    due_idx: int
    pair: str
    reason: str
    block: int
    qty: dict[str, float]
    model: PairTest
    direction: int = 0
    z_prev: float = math.nan
    z: float = math.nan
    status: str = "pending"
    status_reason: str = ""
    trade_id: str = ""
    attempts: int = 0
    gross_target: float = math.nan
    binding: str = ""
    loan_term: dict | None = None


@dataclass
class SimResult:
    phase: str
    config: Config
    blocks: list[Block]
    formations: list[Formation]
    daily: pd.DataFrame
    trades: pd.DataFrame
    fills: pd.DataFrame
    orders: pd.DataFrame
    loans: pd.DataFrame
    signals: pd.DataFrame
    trade_daily: pd.DataFrame
    events: pd.DataFrame
    unresolved: bool = False
    incomplete_reasons: list[str] = field(default_factory=list)

    @property
    def net_pnl(self) -> float:
        return float(self.daily.equity.iloc[-1] - self.config.capital) if len(self.daily) else 0.0


FormationProvider = Callable[[int], Formation]


class Simulator:
    def __init__(self, data: MarketData, cfg: Config, phase: str, formation: FormationProvider | None = None,
                 fee_schedule: FeeSchedule | None = None):
        self.d, self.cfg, self.phase = data, cfg, phase
        self.formation = formation or (lambda c: run_formation(data, c, cfg))
        self.fees = FeeModel(cfg.cost, fee_schedule)
        self.pf = Portfolio(cfg.capital, cfg.cost.collateral_fraction)
        self.f = {k: v.to_numpy(dtype=float) for k, v in data.fields.items()}
        self.logS = np.log(data.signal.to_numpy(dtype=float))
        self.col = {s: i for i, s in enumerate(data.securities)}
        self.ratios, self.divs = action_maps(data.tables["actions"], data.sessions)
        self.halt_days = self._halts()
        self.delist = self._delistings()
        self.orders: list[Order] = []
        self.log_orders: list[Order] = []
        self.fills: list[Fill] = []
        self.day_fills: list[tuple[Trade, Fill]] = []
        self.daily, self.sig_rows, self.trade_rows, self.events, self.loan_log = [], [], [], [], []
        self.cooldown: dict[str, int] = {}
        self.halted, self.peak = False, cfg.capital
        self.prev_equity = float(cfg.capital)
        self.cum = dict.fromkeys(("gross", "drag", "fees", "borrow", "dividends", "turnover"), 0.0)
        self.formations: list[Formation] = []
        self.incomplete: list[str] = []
        self.sectors: dict[str, str] = {}

    # ---- helpers ---------------------------------------------------------
    def _halts(self) -> dict[tuple[str, pd.Timestamp], str]:
        t = self.d.tables["tradability"]
        return {(r.security_id, r.session): str(r.reason) for r in t.itertuples(index=False)
                if str(r.tradable).lower() in ("false", "0")}

    def _delistings(self) -> dict[str, tuple[pd.Timestamp, float]]:
        t = self.d.tables["listings"]
        return {r.security_id: (r.delisted_on, r.settlement_price, r.known_at) for r in t.itertuples(index=False)
                if pd.notna(r.delisted_on)}

    def px(self, field_: str, i: int, sid: str) -> float:
        return float(self.f[field_][i, self.col[sid]])

    def event(self, i: int, kind: str, detail: str, **kw) -> None:
        self.events.append({"session": self.d.sessions[i], "event": kind, "detail": detail, **kw})

    def why_not_executable(self, i: int, sid: str) -> str:
        day = self.d.sessions[i]
        if (sid, day) in self.halt_days:
            return f"halted:{self.halt_days[(sid, day)]}"
        return "" if math.isfinite(self.px("open", i, sid)) else "no_executable_open"

    def z(self, m: PairTest, i: int) -> float:
        a, b = self.logS[i, self.col[m.y]], self.logS[i, self.col[m.x]]
        return float(((a - m.alpha - m.beta * b) - m.spread_mean) / m.spread_std)

    def _new_order(self, **kw) -> Order:
        o = Order(order_id=f"{self.phase[:1].upper()}O{len(self.log_orders) + 1:05d}", **kw)
        self.log_orders.append(o)
        return o

    def _borrow_term(self, sid: str, decision: pd.Timestamp, use: pd.Timestamp, qty: float) -> tuple[dict | None, str]:
        t = self.d.tables["borrow"]
        m = t[(t.security_id == sid) & t.known_at.notna() & (t.known_at <= decision)]
        m = m[(m.effective_from <= use) & (m.effective_to.isna() | (m.effective_to >= use))]
        if m.empty:
            return None, "borrow_not_documented"
        r = m.sort_values("known_at").iloc[-1]
        if pd.notna(r.recall_date):
            return None, "borrow_recalled"
        if not r.available_qty >= qty:
            return None, "borrow_quantity_unavailable"
        if pd.isna(r.fee_per_share) or pd.isna(r.expiry):
            return None, "borrow_terms_incomplete"
        if (r.expiry - use).days <= 5:
            return None, "borrow_expires_too_soon"
        return r.to_dict(), ""

    # ---- fills -----------------------------------------------------------
    def _fill(self, i: int, t: Trade, sid: str, signed: float, purpose: str, reason: str, order_id: str,
              ref: float | None = None, no_drag: bool = False) -> Fill:
        side = 1 if signed > 0 else -1
        ref = self.px("open", i, sid) if ref is None else ref
        f = Fill(f"{self.phase[:1].upper()}F{len(self.fills) + 1:05d}", self.d.sessions[i], t.trade_id, t.model.key,
                 sid, side, int(abs(signed)), ref, ref if no_drag else executed_price(ref, side, self.cfg.cost),
                 purpose, reason, order_id, t.block)
        self.pf.marks[sid] = ref
        self.pf.apply_fill(t, f)
        self.fills.append(f)
        self.day_fills.append((t, f))
        return f

    def _open_loan(self, i: int, t: Trade, sid: str, qty: float, term: dict | None, f: Fill) -> None:
        c = self.cfg.cost
        ln = Loan(f"{self.phase[:1].upper()}L{len(self.loan_log) + 1:04d}", t.trade_id, sid, qty, self.d.sessions[i],
                  "documented" if term else "ASSUMED available", sale_proceeds=f.turnover)
        if term:
            ln.fee_per_share, ln.expiry = float(term["fee_per_share"]), term["expiry"]
            ln.early_repayment = str(term["early_repayment"]).lower() in ("true", "1", "yes")
            ln.source = str(term["source"])
        else:
            ln.source = f"assumption: {c.borrow_annual_rate:.0%} a year on marked short value"
        self.pf.loans.append(ln)
        self.loan_log.append(ln)
        if term:
            self.pf.post_borrow(t, ln, ln.fee_per_share * qty * c.friction_multiplier)

    def _close_loans(self, i: int, t: Trade, sid: str) -> None:
        for ln in self.pf.loans:
            if ln.trade_id == t.trade_id and ln.security_id == sid and ln.status == "open":
                ln.closed, ln.status, ln.sale_proceeds = self.d.sessions[i], "closed", 0.0
                if not ln.early_repayment and ln.expiry is not None and ln.expiry > self.d.sessions[i]:
                    ln.status = "position closed; commitment runs to expiry"
                    self.pf.locked.append((ln.expiry, self.pf.collateral_fraction * ln.qty * self.pf.marks[sid]))

    # ---- open ------------------------------------------------------------
    def _corporate_actions(self, i: int) -> float:
        day, got = self.d.sessions[i], 0.0
        for sid in sorted(s for (k, s) in self.ratios if k == i):
            r = self.ratios[(i, sid)]
            for n in self.pf.apply_split(sid, r):
                self.event(i, "cash_in_lieu", n)
            for o in self.orders:  # pending orders are restated in post-event shares
                if sid in o.qty:
                    o.qty[sid] = float(int(round(o.qty[sid] * r, 9)))
                    self.event(i, "order_restated", f"{o.order_id} {sid} x{r:g}")
        for sid in sorted(s for (k, s) in self.divs if k == i):
            for amt, pay in self.divs[(i, sid)]:
                if pd.isna(pay):
                    pay = day + pd.Timedelta(days=self.cfg.cost.dividend_settlement_days)
                v = self.pf.accrue_dividend(sid, amt, max(pay, day), day)
                if v:
                    got += v
                    self.event(i, "dividend", f"{sid} Rs {amt:g} per share; {v:+.2f} accrued")
        return got

    def _overnight_borrow(self, i: int) -> None:
        if self.cfg.cost.borrow_model != "assumed" or i == 0:
            return
        nights = (self.d.sessions[i] - self.d.sessions[i - 1]).days
        c = self.cfg.cost
        for t in self.pf.open_trades():
            for ln in self.pf.loans:
                if ln.trade_id == t.trade_id and ln.status == "open":
                    v = ln.qty * self.pf.marks[ln.security_id] * c.borrow_annual_rate * nights / 365 * c.friction_multiplier
                    self.pf.post_borrow(t, ln, v)

    def _exit(self, i: int, o: Order) -> None:
        t = next(t for t in self.pf.trades if t.trade_id == o.trade_id)
        o.attempts += 1
        blocked = []
        for sid, q in list(t.qty.items()):
            if not q:
                continue
            why = self.why_not_executable(i, sid)
            if why:
                blocked.append(f"{sid}:{why}")
                continue
            self._fill(i, t, sid, -q, "exit", o.reason, o.order_id)
            if q < 0:
                self._close_loans(i, t, sid)
        if blocked:
            o.due_idx, o.status_reason = i + 1, "; ".join(blocked)
            self.event(i, "exit_deferred", f"{t.trade_id} {o.status_reason}; retry at the next open", trade_id=t.trade_id)
        else:
            o.status = "filled"
            self._finish(i, t)

    def _finish(self, i: int, t: Trade) -> None:
        t.exit_session, t.exit_idx = self.d.sessions[i], i
        self.cooldown[t.model.key] = i + self.cfg.signal.cooldown_sessions

    def _entry(self, i: int, o: Order) -> None:
        day, dec = self.d.sessions[i], self.d.sessions[o.decision_idx]
        m, c = o.model, self.cfg.cost
        long_sid, short_sid = (m.y, m.x) if o.direction > 0 else (m.x, m.y)
        delayed = self.cfg.execution.short_leg_delay
        fail = ""
        if any(not int(q) for q in o.qty.values()):
            fail = "zero_share_leg_after_corporate_action"
        for sid in (m.y, m.x):
            why = self.why_not_executable(i, sid)
            if why and not (delayed and sid == short_sid):
                fail = fail or f"{sid}:{why}"
        term = None
        if c.borrow_model == "documented" and not fail.endswith("action"):
            term, why = self._borrow_term(short_sid, dec, day, abs(o.qty[short_sid]))
            if why:
                fail = fail or f"{short_sid}:{why}"
        if not fail:
            fail = self._feasible(i, o)
        if fail:
            o.status, o.status_reason = "cancelled", fail
            self.event(i, "entry_cancelled", f"{o.pair}: {fail}")
            if term:  # loan was committed at the decision close; its fee is not refundable
                fee = float(term["fee_per_share"]) * abs(o.qty[short_sid]) * c.friction_multiplier
                t = self._new_trade(i, o)
                ln = Loan(f"{self.phase[:1].upper()}L{len(self.loan_log) + 1:04d}", t.trade_id, short_sid,
                          abs(o.qty[short_sid]), day, "documented", float(term["fee_per_share"]), expiry=term["expiry"],
                          closed=day, status="unused commitment", source=str(term["source"]))
                self.loan_log.append(ln)
                self.pf.post_borrow(t, ln, fee)
                t.exit_reason = "entry_cancelled_loan_fee_only"
                t.exit_session, t.exit_idx = day, i
            return
        t = self._new_trade(i, o)
        o.trade_id, o.status = t.trade_id, "filled"
        self._fill(i, t, long_sid, o.qty[long_sid], "entry", o.reason, o.order_id)
        if delayed:
            t.complete = False
            self.orders.append(self._new_order(
                kind="short_leg", decision_idx=o.decision_idx, due_idx=i + 1, pair=o.pair, reason="delayed_short_leg",
                block=o.block, qty={short_sid: o.qty[short_sid]}, model=m, direction=o.direction, z=o.z,
                z_prev=o.z_prev, trade_id=t.trade_id, loan_term=term))
        else:
            f = self._fill(i, t, short_sid, o.qty[short_sid], "entry", o.reason, o.order_id)
            self._open_loan(i, t, short_sid, abs(o.qty[short_sid]), term, f)
        t.entry_qty = {k: int(v) for k, v in o.qty.items()}

    def _new_trade(self, i: int, o: Order) -> Trade:
        t = Trade(f"{self.phase[:1].upper()}T{len(self.pf.trades) + 1:04d}", o.model, o.direction, o.block,
                  self.d.sessions[o.decision_idx], o.z, o.z_prev, i, self.d.sessions[i])
        t.fresh_entry_equity = self.prev_equity
        self.pf.trades.append(t)
        return t

    def _short_leg(self, i: int, o: Order) -> None:
        t = next(t for t in self.pf.trades if t.trade_id == o.trade_id)
        if not t.is_open or t.exiting:
            o.status, o.status_reason = "cancelled", "trade_already_exiting"
            return
        sid, q = next(iter(o.qty.items()))
        why = self.why_not_executable(i, sid)
        if not why and int(q):
            f = self._fill(i, t, sid, q, "entry", o.reason, o.order_id)
            self._open_loan(i, t, sid, abs(q), o.loan_term, f)
            t.complete, o.status = True, "filled"
            return
        o.status, o.status_reason = "cancelled", why or "zero_share_leg"
        t.exiting, t.exit_reason, t.exit_decision_session = True, "missing_leg", self.d.sessions[i]
        ex = self._new_order(kind="exit", decision_idx=i, due_idx=i, pair=o.pair, reason="missing_leg", block=o.block,
                             qty={}, model=o.model, direction=o.direction, trade_id=t.trade_id)
        self.orders.append(ex)
        self._exit(i, ex)

    def _feasible(self, i: int, o: Order) -> str:
        """Recheck limits and funding at the open, after exits, with every price known at the open."""
        c, cf = self.cfg.cost, self.pf.collateral_fraction
        marks = dict(self.pf.marks)
        for s in set(self.pf.holdings()) | set(o.qty):
            p = self.px("open", i, s)
            if math.isfinite(p):
                marks[s] = p
        hold = self.pf.holdings()
        div_r, div_p = self.pf.dividend_balance()
        eq = self.pf.cash + sum(q * marks[s] for s, q in hold.items()) + div_r - div_p
        val = {s: q * marks[s] for s, q in hold.items()}
        for s, q in o.qty.items():
            val[s] = val.get(s, 0) + q * marks.get(s, math.nan)
        val = {s: v for s, v in val.items() if math.isfinite(v)}
        b = self._breaches(val, eq, 0.0)
        if b:
            return "limit_at_open:" + b[0][0]
        est = sum(self.fees.estimate(self.d.sessions[i], f.turnover) for _, f in self.day_fills)
        need = est
        for s, q in o.qty.items():
            if s not in marks:
                continue
            v = abs(q) * executed_price(marks[s], 1 if q > 0 else -1, c)
            need += self.fees.estimate(self.d.sessions[i], v) + (v if q > 0 else cf * abs(q) * marks[s])
        shorts = sum(-v for s, v in val.items() if v < 0 and s in hold)
        proceeds, _ = self.pf.restricted()
        free = self.pf.cash - proceeds - cf * shorts - sum(a for _, a in self.pf.locked) - div_p
        return "" if free >= need else "insufficient_free_cash_or_collateral"

    def _breaches(self, val: dict[str, float], eq: float, tol: float) -> list[tuple[str, set[str]]]:
        r, out, k = self.cfg.risk, [], 1 + tol + 1e-12
        gross = sum(abs(v) for v in val.values())
        if gross > r.max_gross * eq * k:
            out.append(("gross_exposure", set(val)))
        if abs(sum(val.values())) > r.max_net * eq * k:
            out.append(("net_exposure", set(val)))
        for s, v in val.items():
            if abs(v) > r.max_security * eq * k:
                out.append((f"security_exposure:{s}", {s}))
        sec: dict[str, float] = {}
        for s, v in val.items():
            if self.sectors.get(s):
                sec[self.sectors[s]] = sec.get(self.sectors[s], 0) + abs(v)
        for name, g in sec.items():
            if g > r.max_sector * eq * k:
                out.append((f"sector_exposure:{name}", {s for s in val if self.sectors.get(s) == name}))
        return out

    def _delist_settlement(self, i: int) -> None:
        day = self.d.sessions[i]
        for t in self.pf.open_trades():
            for sid, q in list(t.qty.items()):
                d = self.delist.get(sid)
                if not q or not d or d[0] > day:
                    continue
                if pd.notna(d[1]):
                    self._fill(i, t, sid, -q, "delisting_settlement", "documented settlement", "", ref=float(d[1]), no_drag=True)
                    if q < 0:
                        self._close_loans(i, t, sid)
                    self.event(i, "delisting_settlement", f"{sid} settled at Rs {d[1]:g}", trade_id=t.trade_id)
                    t.exiting, t.exit_reason = True, t.exit_reason or "delisting"
                    if t.is_open and not any(o.kind == "exit" and o.trade_id == t.trade_id for o in self.orders):
                        self._order_exit(i, t, "delisting", math.nan, due=i)
                    elif not t.is_open:
                        for o in self.orders:
                            if o.trade_id == t.trade_id:
                                o.status, o.status_reason = "filled", "delisting settlement"
                        self._finish(i, t)
                else:
                    msg = f"{sid} delisted with an open position and no documented settlement"
                    if msg not in self.incomplete:
                        self.incomplete.append(msg)
                        self.event(i, "unresolved_delisting", msg, trade_id=t.trade_id)

    def open_session(self, i: int) -> dict:
        self.day_fills = []
        before = {t.trade_id: (t.drag, t.borrow) for t in self.pf.trades}
        start = {"gross": sum(t.gross(self.pf.marks) for t in self.pf.trades)}
        div = self._corporate_actions(i)
        self._overnight_borrow(i)
        self.pf.settle(self.d.sessions[i])
        self._delist_settlement(i)
        due = [o for o in self.orders if o.due_idx <= i and o.status == "pending"]
        for kind, fn in (("exit", self._exit), ("short_leg", self._short_leg), ("entry", self._entry)):
            for o in due:
                if o.kind == kind and o.status == "pending":
                    if kind == "entry" and self._stranded(i):
                        o.status, o.status_reason = "cancelled", "stranded_exposure_blocks_entries"
                        continue
                    fn(i, o)
        self.orders = [o for o in self.orders if o.status == "pending"]
        self.fees.charge(self.d.sessions[i], [f for _, f in self.day_fills])
        for t, f in self.day_fills:
            self.pf.post_fees(t, f)
        if self.day_fills and self.cfg.cost.fee_model == "schedule" and self.fees.coverage_gap(self.d.sessions[i]):
            self.event(i, "fee_coverage_gap", "itemised schedule missing "
                       + ", ".join(self.fees.coverage_gap(self.d.sessions[i])) + "; proxy bundle used instead")
            msg = "Some fills fell on dates the itemised fee schedule does not cover"
            if self.cfg.cost.borrow_model == "documented" and msg not in self.incomplete:
                self.incomplete.append(msg)
        return {"start_gross": start["gross"], "before": before, "dividends": div}

    def _stranded(self, i: int) -> bool:
        return any(t.exiting and t.is_open and any(o.kind == "exit" and o.trade_id == t.trade_id and o.attempts > 0
                                                   and o.status == "pending" for o in self.orders)
                   for t in self.pf.open_trades())

    # ---- close -----------------------------------------------------------
    def close_session(self, i: int, block: Block, ctx: dict) -> None:
        pf, day = self.pf, self.d.sessions[i]
        stale = []
        for sid in pf.holdings():
            c = self.px("close", i, sid)
            if math.isfinite(c):
                pf.marks[sid] = c
            else:
                stale.append(sid)
        for t in pf.trades:
            for sid in t.qty:
                pf.marks.setdefault(sid, math.nan)
        gross = sum(t.gross(pf.marks) for t in pf.trades) - ctx["start_gross"]
        drag = sum(t.drag - ctx["before"].get(t.trade_id, (0, 0))[0] for t in pf.trades)
        borrow = sum(t.borrow - ctx["before"].get(t.trade_id, (0, 0))[1] for t in pf.trades)
        fees = sum(f.fee_total for _, f in self.day_fills)
        turnover = sum(f.turnover for _, f in self.day_fills)
        equity = pf.equity()
        net = gross - drag - fees - borrow
        err = (equity - self.prev_equity) - net
        if abs(err) > RECON_TOLERANCE:
            raise ReconciliationError(f"{day.date()}: equity change differs from itemised P&L by {err:.6f}")
        for k, v in (("gross", gross), ("drag", drag), ("fees", fees), ("borrow", borrow), ("dividends", ctx["dividends"]),
                     ("turnover", turnover)):
            self.cum[k] += v
        self.peak = max(self.peak, equity)
        dd = equity / self.peak - 1
        vals = pf.values()
        proceeds, coll = pf.restricted()
        r_, p_ = pf.dividend_balance()
        unreal = sum(t.net(pf.marks) for t in pf.open_trades())
        if stale:
            self.event(i, "stale_mark", ", ".join(stale) + " marked at the last valid price")
        for name, _ in self._breaches(vals, equity, 0.0):
            self.event(i, "limit_breach", name)
        self.daily.append({
            "session": day, "phase": self.phase, "block": block.number, "equity": equity, "prev_equity": self.prev_equity,
            "net_return": equity / self.prev_equity - 1, "gross_pnl": gross, "execution_drag": drag, "explicit_fees": fees,
            "borrow_cost": borrow, "dividends": ctx["dividends"], "net_pnl": net, "turnover": turnover,
            "gross_equity": self.cfg.capital + self.cum["gross"], "peak_equity": self.peak, "drawdown": dd,
            "cash_total": pf.cash, "short_proceeds_locked": proceeds, "collateral_locked": coll, "cash_free": pf.free_cash(),
            "long_value": sum(v for v in vals.values() if v > 0), "short_value": sum(v for v in vals.values() if v < 0),
            "dividend_receivable": r_, "dividend_payable": p_, "gross_exposure": sum(map(abs, vals.values())) / equity,
            "net_exposure": sum(vals.values()) / equity, "open_trades": len(pf.open_trades()),
            "unrealised_pnl": unreal, "realised_pnl": equity - self.cfg.capital - unreal, "halted": self.halted,
            "stale_marks": len(stale), "reconciliation_error": err})
        for t in pf.trades:
            if t.is_open or t.exit_idx == i:
                self.trade_rows.append({"session": day, "trade_id": t.trade_id, "pair": t.model.key, "block": t.block,
                                        "cum_gross_pnl": t.gross(pf.marks), "cum_net_pnl": t.net(pf.marks),
                                        "qty_y": t.qty.get(t.model.y, 0), "qty_x": t.qty.get(t.model.x, 0),
                                        "z": self.z(t.model, i)})
        self.prev_equity = equity

    # ---- decisions -------------------------------------------------------
    def _order_exit(self, i: int, t: Trade, reason: str, z: float, due: int | None = None) -> None:
        t.exiting, t.exit_reason, t.exit_z, t.exit_decision_session = True, reason, z, self.d.sessions[i]
        self.orders.append(self._new_order(
            kind="exit", decision_idx=i, due_idx=i + self.cfg.execution.lag_sessions if due is None else due,
            pair=t.model.key, reason=reason, block=t.block, qty={k: -v for k, v in t.qty.items() if v}, model=t.model,
            direction=t.direction, z=z, trade_id=t.trade_id))

    def _cancel_entries(self, reason: str) -> None:
        for o in self.orders:
            if o.kind == "entry" and o.status == "pending":
                o.status, o.status_reason = "cancelled", reason
        self.orders = [o for o in self.orders if o.status == "pending"]

    def _forced_reasons(self, i: int) -> dict[str, str]:
        """trade_id -> forced exit reason (highest priority class)."""
        out: dict[str, str] = {}
        day = self.d.sessions[i]
        live = [t for t in self.pf.open_trades() if not t.exiting]
        if self.halted:
            return {t.trade_id: "drawdown_halt" for t in live}
        for t in live:
            for sid, q in t.qty.items():
                d = self.delist.get(sid)
                if q and d and pd.notna(d[2]) and d[2] <= day:
                    out[t.trade_id] = "delisting"
                if q and math.isfinite(self.px("close", i, sid)) and not math.isfinite(self.logS[i, self.col[sid]]):
                    out[t.trade_id] = "quarantined_data"
            for ln in self.pf.loans:
                if ln.trade_id != t.trade_id or ln.status != "open" or ln.basis != "documented":
                    continue
                b = self.d.tables["borrow"]
                rec = b[(b.security_id == ln.security_id) & b.recall_date.notna() & b.known_at.notna() & (b.known_at <= day)
                        & (b.known_at >= ln.opened)]
                if len(rec):
                    ln.recall_date = rec.iloc[-1].recall_date
                    out[t.trade_id] = "loan_recall"
                elif ln.expiry is not None and (ln.expiry - day).days <= 5:
                    out[t.trade_id] = "loan_expiry"
        eq, vals = self.pf.equity(), self.pf.values()
        exiting = {s for t in self.pf.open_trades() if t.exiting or t.trade_id in out for s in t.qty}
        order = sorted((t for t in live if t.trade_id not in out), key=lambda t: -(t.model.rank or 0))
        for name, sids in self._breaches({s: v for s, v in vals.items() if s not in exiting}, eq,
                                         self.cfg.risk.maintenance_tolerance):
            hit = next((t for t in order if set(t.qty) & sids and t.trade_id not in out), None)
            if hit:
                out[hit.trade_id] = "exposure_breach"
                self.event(i, "forced_reduction", f"{hit.trade_id}: {name} beyond the maintenance band")
        if self.pf.free_cash() < -0.005 and order and not out and not exiting:
            out[order[0].trade_id] = "margin_shortfall"
        return out

    def decide(self, i: int, block: Block, f: Formation, liquidation_idx: int, first: bool = False) -> None:
        """Decisions at completed close i. `first` marks the formation close, before any block fill."""
        eq = self.pf.equity()
        if not self.halted and self.pf.trades and eq / self.peak - 1 <= -self.cfg.risk.drawdown_halt + 1e-12:
            self.halted = True
            self.event(i, "drawdown_halt", f"closing drawdown {eq / self.peak - 1:.2%}; no new trades in this evaluation")
        if self.halted:
            self._cancel_entries("drawdown_halt")
        forced = self._forced_reasons(i)
        block_exit = i >= liquidation_idx
        if block_exit:
            self._cancel_entries("block_liquidation")
        for t in self.pf.open_trades():
            if t.exiting:
                continue
            z = self.z(t.model, i)
            held = i - t.entry_idx + 1
            reason = forced.get(t.trade_id) or ("block_exit" if block_exit else
                                                exit_signal(t.direction, z, held, self.cfg.signal))
            if reason:
                self._order_exit(i, t, reason, z)
        for m in f.selected:
            z_prev, z = self.z(m, i - 1), self.z(m, i)
            sig = entry_signal(z_prev, z, self.cfg.signal)
            action = {1: "long_spread", -1: "short_spread", 0: "none"}[sig]
            have = next((t for t in self.pf.open_trades() if t.model.key == m.key), None)
            block_reason = ""
            if sig:
                if have or any(o.pair == m.key for o in self.orders):
                    block_reason = "already_active"
                elif self.halted:
                    block_reason = "drawdown_halt"
                elif block_exit:
                    block_reason = "block_liquidation"
                elif i < self.cooldown.get(m.key, -1):
                    block_reason = "cooldown"
            self.sig_rows.append({"session": self.d.sessions[i], "block": block.number, "pair": m.key, "z_prev": z_prev,
                                  "z": z, "spread": z * m.spread_std + m.spread_mean, "entry_signal": action,
                                  "suppressed": block_reason, "position": have.direction if have else 0})
            if not sig or block_reason == "already_active":
                continue
            o = self._new_order(kind="entry", decision_idx=i, due_idx=i + self.cfg.execution.lag_sessions, pair=m.key,
                                reason=action, block=block.number, qty={}, model=m, direction=sig, z_prev=z_prev, z=z)
            if block_reason:
                o.status, o.status_reason = "rejected", block_reason
                continue
            s, why = self._size(i, m, sig)
            if s:
                o.qty, o.gross_target, o.binding = {m.y: float(s.qty_y), m.x: float(s.qty_x)}, s.gross_target, s.binding
            if why:
                o.status, o.status_reason = "rejected", why
                continue
            self.orders.append(o)

    def _size(self, i: int, m: PairTest, direction: int) -> tuple[Sizing | None, str]:
        r, c, day = self.cfg.risk, self.cfg.cost, self.d.sessions[i]
        cy, cx = self.px("close", i, m.y), self.px("close", i, m.x)
        if not (math.isfinite(cy) and math.isfinite(cx)):
            return None, "no_decision_close"
        if c.fee_model == "schedule" and c.borrow_model == "documented" and self.fees.coverage_gap(day):
            return None, "fee_schedule_not_covered:" + ",".join(self.fees.coverage_gap(day))
        eq = self.pf.equity()
        val = self.pf.values()
        reserve = 0.0
        for o in self.orders:  # funds and limits already promised to better-ranked entries
            if o.kind in ("entry", "short_leg"):
                for s, q in o.qty.items():
                    p = self.px("close", i, s)
                    p = p if math.isfinite(p) else self.pf.marks.get(s, 0.0)
                    val[s] = val.get(s, 0.0) + q * p
                    reserve += abs(q) * p * 1.002 * (1.0 if q > 0 else self.pf.collateral_fraction)
        h = 1 - r.entry_headroom
        wy, wx = leg_weights(direction, m.beta)
        gross, net = sum(map(abs, val.values())), sum(val.values())
        caps = {"pair_target": r.pair_gross * eq, "gross_exposure": max(0.0, h * r.max_gross * eq - gross),
                "net_exposure": cap_from_signed(h * r.max_net * eq, net, wy + wx),
                "cash_and_collateral": max(0.0, (h * self.pf.free_cash() - reserve)
                                           / (1.002 * max(1.0, self.pf.collateral_fraction)))}
        for sid, w in ((m.y, wy), (m.x, wx)):
            caps[f"security_exposure:{sid}"] = cap_from_signed(h * r.max_security * eq, val.get(sid, 0.0), w)
            adv = self.f["turnover"][max(0, i - r.adv_window + 1):i + 1, self.col[sid]]
            adv = float(np.nanmean(adv)) if np.isfinite(adv).any() else 0.0
            caps[f"order_liquidity:{sid}"] = r.max_adv_fraction * adv / abs(w)
        secw: dict[str, float] = {}
        for sid, w in ((m.y, wy), (m.x, wx)):
            if self.sectors.get(sid):
                secw[self.sectors[sid]] = secw.get(self.sectors[sid], 0.0) + abs(w)
        for name, w in secw.items():
            used = sum(abs(v) for s, v in val.items() if self.sectors.get(s) == name)
            caps[f"sector_exposure:{name}"] = max(0.0, (h * r.max_sector * eq - used) / w)
        binding = min(caps, key=lambda k: caps[k])
        g = caps[binding]
        if g <= 0:
            return None, "no_capacity:" + binding
        s = hedge_quantities(direction, m.beta, g, cy, cx, r.rounding_tolerance)
        s = Sizing(s.qty_y, s.qty_x, s.gross_target, s.reason, binding)
        if s.reason:
            return s, s.reason
        if self._stranded(i):
            return s, "stranded_exposure_blocks_entries"
        if c.borrow_model == "documented":
            sid, q = (m.x, s.qty_x) if direction > 0 else (m.y, s.qty_y)
            _, why = self._borrow_term(sid, day, day, abs(q))
            if why:
                return s, f"{sid}:{why}"
            frac = self.d.asof("margin", day)
            if frac.empty:
                return s, "margin_terms_not_documented"
            self.pf.collateral_fraction = max(float(frac.iloc[-1].collateral_fraction), 0.0)
        return s, ""

    # ---- run -------------------------------------------------------------
    def run(self, blocks: list[Block], progress: Callable[[float, str], None] = lambda *_: None) -> SimResult:
        for n, b in enumerate(blocks):
            progress(n / len(blocks), f"{self.phase}: block {b.number} of {blocks[-1].number}")
            f = self.formation(b.cutoff)
            self.formations.append(f)
            self.sectors = {**self.sectors, **{k: v for k, v in f.universe.sector.items() if v}}
            liq = b.end - self.cfg.execution.lag_sessions
            self.decide(b.cutoff, b, f, liq, first=True)
            for i in range(b.start, b.end + 1):
                ctx = self.open_session(i)
                self.close_session(i, b, ctx)
                if i < b.end:
                    self.decide(i, b, f, liq)
            left = [t.trade_id for t in self.pf.open_trades()]
            if left:
                self.event(b.end, "unresolved_at_block_end", f"open after final block open: {', '.join(left)}")
            if n == len(blocks) - 1:  # last completed close still sees the drawdown rule for reporting
                self._cancel_entries("evaluation_end")
        return self._result(blocks)

    def _result(self, blocks: list[Block]) -> SimResult:
        marks = self.pf.marks
        trades = []
        for t in self.pf.trades:
            m = t.model
            g = t.gross(marks)
            trades.append({
                "trade_id": t.trade_id, "phase": self.phase, "block": t.block, "pair": m.key, "y": m.y, "x": m.x,
                "direction": "long_spread" if t.direction > 0 else "short_spread", "status": "open" if t.is_open else (
                    "closed" if t.n_fills else "loan_fee_only"),
                "decision_session": t.decision_session, "entry_session": t.entry_session, "z_prev": t.z_prev,
                "entry_z": t.decision_z, "exit_decision_session": t.exit_decision_session, "exit_session": t.exit_session,
                "exit_z": t.exit_z, "exit_reason": t.exit_reason,
                "held_sessions": (t.exit_idx if t.exit_idx >= 0 else len(self.d.sessions)) - t.entry_idx,
                "qty_y": t.entry_qty.get(m.y, 0), "qty_x": t.entry_qty.get(m.x, 0), "alpha": m.alpha, "beta": m.beta,
                "spread_mean": m.spread_mean, "spread_std": m.spread_std, "half_life": m.half_life, "p_raw": m.p_raw,
                "p_adjusted": m.p_adjusted, "family_size": m.family_size, "rank": m.rank, "sector": m.sector,
                "formation_cutoff": m.cutoff, "gross_pnl": g, "dividends": t.dividends, "execution_drag": t.drag,
                "explicit_fees": t.fees, "borrow_cost": t.borrow, "net_pnl": t.net(marks), "turnover": t.turnover,
                "fills": t.n_fills})
        fills = [{**{k: v for k, v in asdict(f).items() if k not in ("fees", "side")}, "phase": self.phase,
                  "side": "BUY" if f.side > 0 else "SELL", "turnover": f.turnover, "execution_drag": f.execution_drag,
                  **{f"fee_{k}": v for k, v in f.fees.items()}, "fee_total": f.fee_total, "net_cash": f.net_cash}
                 for f in self.fills]
        orders = [{"order_id": o.order_id, "phase": self.phase, "block": o.block, "kind": o.kind, "pair": o.pair,
                   "decision_session": self.d.sessions[o.decision_idx],
                   "due_session": self.d.sessions[o.due_idx] if o.due_idx < len(self.d.sessions) else pd.NaT,
                   "reason": o.reason, "z_prev": o.z_prev, "z": o.z, "qty_y": o.qty.get(o.model.y, 0),
                   "qty_x": o.qty.get(o.model.x, 0), "gross_target": o.gross_target, "binding_limit": o.binding,
                   "status": o.status, "status_reason": o.status_reason, "trade_id": o.trade_id} for o in self.log_orders]
        open_left = self.pf.open_trades()
        reasons = list(self.incomplete)
        if open_left:
            reasons.append("Positions still open at the end: " + ", ".join(t.trade_id for t in open_left))
        T = lambda rows, cols: pd.DataFrame(rows) if rows else pd.DataFrame(columns=cols)  # noqa: E731
        res = SimResult(
            self.phase, self.cfg, blocks, self.formations, pd.DataFrame(self.daily), T(trades, TRADE_COLS), T(fills, FILL_COLS),
            T(orders, ORDER_COLS), T([asdict(x) for x in self.loan_log], list(Loan.__dataclass_fields__)),
            T(self.sig_rows, ["session", "block", "pair", "z_prev", "z", "spread", "entry_signal", "suppressed", "position"]),
            T(self.trade_rows, ["session", "trade_id", "pair", "block", "cum_gross_pnl", "cum_net_pnl", "qty_y", "qty_x", "z"]),
            T(self.events, ["session", "event", "detail"]), bool(open_left), reasons)
        if len(res.trades):
            gap = res.trades.net_pnl.sum() - res.net_pnl
            if abs(gap) > RECON_TOLERANCE:
                raise ReconciliationError(f"Trade P&L differs from portfolio P&L by {gap:.6f}")
        return res


TRADE_COLS = ["trade_id", "phase", "block", "pair", "y", "x", "direction", "status", "decision_session", "entry_session",
              "z_prev", "entry_z", "exit_decision_session", "exit_session", "exit_z", "exit_reason", "held_sessions", "qty_y",
              "qty_x", "alpha", "beta", "spread_mean", "spread_std", "half_life", "p_raw", "p_adjusted", "family_size",
              "rank", "sector", "formation_cutoff", "gross_pnl", "dividends", "execution_drag", "explicit_fees",
              "borrow_cost", "net_pnl", "turnover", "fills"]
FILL_COLS = ["fill_id", "session", "trade_id", "pair", "security_id", "qty", "ref_price", "exec_price", "purpose", "reason",
             "order_id", "block", "fee_basis", "phase", "side", "turnover", "execution_drag", "fee_total", "net_cash"]
ORDER_COLS = ["order_id", "phase", "block", "kind", "pair", "decision_session", "due_session", "reason", "z_prev", "z",
              "qty_y", "qty_x", "gross_target", "binding_limit", "status", "status_reason", "trade_id"]


def simulate(data: MarketData, cfg: Config, blocks: list[Block], phase: str = "development",
             formation: FormationProvider | None = None, fee_schedule: FeeSchedule | None = None,
             progress: Callable[[float, str], None] = lambda *_: None) -> SimResult:
    return Simulator(data, cfg, phase, formation, fee_schedule).run(blocks, progress)
