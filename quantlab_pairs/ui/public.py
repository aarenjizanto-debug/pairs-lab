"""Rules for the hosted website. The local dashboard never uses this module's restrictions.

Each visitor gets a private temporary folder, so nobody sees another person's files or runs. Server paths,
the live data feed and free-form configuration are unavailable."""
from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time
import uuid
from contextvars import ContextVar
from pathlib import Path

from .. import service
from ..data.model import TABLE_COLUMNS

ENABLED = os.environ.get("QUANTLAB_PAIRS_PUBLIC") == "1"
SOURCE_URL = os.environ.get("QUANTLAB_PAIRS_SOURCE_URL", "")
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_SECURITIES = 30
MAX_SESSIONS = 2600
KEEP_SECONDS = 3 * 3600
ALLOWED_FILES = {"prices.csv", "bundle.json"} | {f"{t}.csv" for t in TABLE_COLUMNS}
BASE = Path(tempfile.gettempdir()) / "quantlab_pairs_visitors"
RUN_SLOT = threading.BoundedSemaphore(1)  # one calculation at a time keeps a small server responsive

_visitor: ContextVar[Path | None] = ContextVar("visitor", default=None)


class PublicLimit(ValueError):
    pass


def _folder(kind: str) -> Path:
    base = _visitor.get()
    if base is None:  # never fall back to a folder shared between visitors
        raise RuntimeError("No visitor folder is active")
    return base / kind


def install() -> None:
    """Point the service's folders at the current visitor. Streamlit runs each visitor's script in its own
    thread, and a context variable is private to that thread. Patched here, not in service.py, because that
    file is part of the engine hash which identifies already-locked results."""
    service.log_dir = lambda: _folder("log")
    service.cache_dir = lambda: _folder("cache")


def enter(state) -> None:
    """Call at the top of every script run, before anything touches the service."""
    if "visitor" not in state:
        _expire()
        state["visitor"] = uuid.uuid4().hex
    base = BASE / state["visitor"]
    if not base.exists():
        base.mkdir(parents=True, mode=0o700)
        seed = os.environ.get("QUANTLAB_PAIRS_SEED_LOG")  # demo result computed when the image was built
        if seed and Path(seed).is_dir():
            shutil.copytree(seed, base / "log")
    os.utime(base)
    _visitor.set(base)


def _expire() -> None:
    if BASE.exists():
        for p in BASE.iterdir():
            try:
                if p.is_dir() and time.time() - p.stat().st_mtime > KEEP_SECONDS:
                    _make_writable(p)
                    shutil.rmtree(p, ignore_errors=True)
            except OSError:
                continue


def _make_writable(p: Path) -> None:
    for f in p.rglob("*"):
        if not f.is_symlink():
            f.chmod(0o700)


def check_uploads(files) -> None:
    if not files:
        raise PublicLimit("Upload prices.csv first. The Data tab has sample files to copy.")
    names = [f.name for f in files]
    bad = sorted(set(names) - ALLOWED_FILES)
    if bad:
        raise PublicLimit(f"These files are not accepted: {', '.join(bad)}. Use prices.csv, bundle.json or the table names "
                          "in the sample files.")
    if len(names) != len(set(names)) or "prices.csv" not in names:
        raise PublicLimit("Upload exactly one prices.csv, and each other file once.")
    if sum(f.size for f in files) > MAX_UPLOAD_BYTES:
        raise PublicLimit("The files are larger than 20 MB in total. Run the free code on your own computer for larger data.")


def check_loaded(data) -> None:
    if len(data.securities) > MAX_SECURITIES or len(data.sessions) > MAX_SESSIONS:
        raise PublicLimit(f"The website handles up to {MAX_SECURITIES} stocks and {MAX_SESSIONS:,} sessions. Run the free code on "
                          "your own computer for more.")


def clean_error(e: Exception) -> str:
    """Messages written for users are shown; anything unexpected is reported without server details."""
    if isinstance(e, ValueError):
        base = _visitor.get()
        return str(e).replace(str(base), "your files") if base else str(e)
    return "Something went wrong while running this. Check the files against the samples and try again."
