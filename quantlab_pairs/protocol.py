"""Walk-forward geometry, the sealed holdout, and the append-only research log."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

from .config import ProtocolConfig
from .data.model import MarketData
from .engine import Block

ENGINE_FILES = ("config.py", "costs.py", "engine.py", "evaluation.py", "ledger.py", "protocol.py", "signals.py", "sizing.py",
                "statistics.py", "universe.py", "data/model.py", "data/adjustments.py", "data/importers.py",
                "data/synthetic.py", "data/yahoo.py", "data/calendar.py", "sensitivity.py", "service.py")


@dataclass(frozen=True)
class Plan:
    status: str  # full | exploratory_short | insufficient
    development: tuple[Block, ...]
    holdout: tuple[Block, ...]
    n_sessions: int
    dev_sessions: int  # sessions visible before the seal
    discarded_warmup: int
    note: str = ""


def _blocks(first_start: int, count: int, trading: int, first_number: int = 1) -> tuple[Block, ...]:
    return tuple(Block(first_number + k, first_start + k * trading - 1, first_start + k * trading,
                       first_start + (k + 1) * trading - 1) for k in range(count))


def make_plan(n: int, p: ProtocolConfig, formation: int | None = None) -> Plan:
    """0-based session indices. Development blocks end immediately before the holdout."""
    L, T, H = formation or p.formation, p.trading, p.holdout
    need = L + p.min_dev_blocks * T + H
    if n >= need:
        dev_n = n - H
        k = (dev_n - L) // T
        start = dev_n - k * T
        return Plan("full", _blocks(start, k, T), _blocks(dev_n, H // T, T, k + 1), n, dev_n, start - L)
    if n >= L + T:
        k = (n - L) // T
        start = n - k * T
        return Plan("exploratory_short", _blocks(start, k, T), (), n, n, start - L,
                    f"{n} sessions is fewer than the {need} the full protocol needs. The final test was not shortened; "
                    "it was not run.")
    return Plan("insufficient", (), (), n, n, 0, f"{n} sessions is fewer than the {L + T} needed for even one block.")


def code_hash() -> str:
    h, root = hashlib.sha256(), Path(__file__).parent
    for f in ENGINE_FILES:
        h.update(f.encode() + (root / f).read_bytes())
    return h.hexdigest()


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ResearchLog:
    """Append-only JSON lines, each chained to the previous line's hash. Lives outside any cache."""

    def __init__(self, root: Path):
        self.root = Path(root)
        for d in ("runs", "locks"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        self.path = self.root / "experiments.jsonl"

    def entries(self) -> list[dict]:
        return [json.loads(x) for x in self.path.read_text().splitlines() if x.strip()] if self.path.exists() else []

    def append(self, kind: str, **payload) -> dict:
        with (self.root / ".lock").open("w") as guard:  # the CLI and dashboard may write at the same time
            if fcntl:
                fcntl.flock(guard, fcntl.LOCK_EX)
            return self._append(kind, payload)

    def _append(self, kind: str, payload: dict) -> dict:
        prev = self.entries()
        rec = {"seq": len(prev) + 1, "at_utc": now_utc(), "kind": kind, **json.loads(json.dumps(payload, default=str)),
               "prev_hash": prev[-1]["hash"] if prev else ""}
        rec["hash"] = hashlib.sha256(json.dumps(rec, sort_keys=True).encode()).hexdigest()
        with self.path.open("a") as fh:
            fh.write(json.dumps(rec) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return rec

    def verify(self) -> bool:
        prev = ""
        for e in self.entries():
            body = {k: v for k, v in e.items() if k != "hash"}
            if e["prev_hash"] != prev or hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest() != e["hash"]:
                return False
            prev = e["hash"]
        return True

    def prior_result(self, key: str) -> dict | None:
        return next((e for e in self.entries() if e["kind"] == "run_completed" and e["request_key"] == key), None)

    def overlaps(self, market: str, start: pd.Timestamp, end: pd.Timestamp, key: str) -> list[dict]:
        """Earlier, different requests that already scored any of these dates. Files are never consulted,
        so renaming or re-exporting the data does not reset this."""
        return [e for e in self.entries() if e["kind"] == "dates_examined" and e["market"] == market
                and e["request_key"] != key and pd.Timestamp(e["start"]) <= end and pd.Timestamp(e["end"]) >= start]


class SealError(RuntimeError):
    pass


class SealedData:
    """Development code only ever receives `.development`, a physically truncated copy."""

    def __init__(self, full: MarketData, plan: Plan):
        self._full, self.plan = full, plan
        self.development = full.truncate(plan.dev_sessions)

    def open_holdout(self, lock_path: Path, request_key: str) -> MarketData:
        if not lock_path.exists() or json.loads(lock_path.read_text())["request_key"] != request_key:
            raise SealError("The final period stays sealed until this exact request has been locked")
        return self._full


def write_lock(log: ResearchLog, key: str, body: dict) -> Path:
    p = log.root / "locks" / f"{key[:16]}.json"
    if not p.exists():
        p.write_text(json.dumps({"request_key": key, "locked_at_utc": now_utc(), **body}, indent=2, default=str))
        p.chmod(0o444)
        log.append("holdout_locked", request_key=key, lock_file=p.name)
    return p
