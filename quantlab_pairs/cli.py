"""Command line. Uses exactly the same service as the dashboard."""
from __future__ import annotations

import argparse
import sys

from . import service
from .config import MODE_ALIASES, MODE_LABELS, Config, for_mode, load_config
from .explain import answer_facts, headline, limitation_text, limited_text, walkthrough
from .report import rebuild_report


def _print(v: service.RunView) -> None:
    i = v.info
    print("\n" + "=" * 78 + f"\n{i['mode_label'].upper()}  |  run {i['run_id']}")
    if v.repeated:
        print("Identical request: returning the first stored result, unchanged.")
    print("=" * 78)
    print("Did the portfolio make money after every cost on data excluded from strategy design?")
    print(f"  >> {headline(v)}")
    if i["reuse"].get("reused"):
        print("  >> REUSED TEST PERIOD - EXPLORATORY. Earlier runs already scored some of these dates.")
    if limited_text(v):
        print(f"  >> Limited evidence: {limited_text(v)}")
    for a, b in answer_facts(v):
        print(f"  {a:<26}{b}")
    for x in i.get("blocked_reasons", []):
        print(f"  Missing: {x}")
    print(f"  {'Largest limitation':<26}{limitation_text(v)}")
    for n in i["notes"]:
        print(f"  Note: {n}")
    if not i.get("blocked_reasons"):
        title, steps = walkthrough(v)
        print(f"\n{title}")
        for a, b in steps:
            print(f"  {a}: " + b.replace("\n", "\n    "))
    print(f"\nReport: {v.folder / 'report.html'}\nAll exports: {v.folder}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="quantlab_pairs", description="Pairs Trading research - historical simulation only")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a backtest")
    r.add_argument("--source", choices=service.SOURCES, default="auto", help="auto = real data, or the offline demo if none is usable")
    r.add_argument("--path", help="bundle folder/file, or a folder of bhavcopy files")
    r.add_argument("--tables", help="folder of dated tables to go with bhavcopy files")
    r.add_argument("--mode", choices=["assumptions", "strict"], default="assumptions")
    r.add_argument("--config", help="JSON configuration file")
    r.add_argument("--capital", type=float)
    r.add_argument("--all-pairs", action="store_true", help="separate exploratory mode: ignore sectors")
    r.add_argument("--watchlist", help="comma-separated symbols")
    r.add_argument("--refresh", action="store_true", help="download a new snapshot")
    r.add_argument("--workers", type=int, default=1, help="fit formation dates in parallel processes")
    r.add_argument("--no-sensitivity", action="store_true")
    sub.add_parser("demo", help="offline synthetic demo")
    sub.add_parser("history", help="list completed runs")
    sub.add_parser("verify-log", help="check the append-only research log")
    sub.add_parser("rebuild-reports", help="re-render stored HTML reports; results are not touched")
    a = ap.parse_args(argv)
    if a.cmd == "history":
        for e in service.list_runs():
            print(f"{e['at_utc']}  {e['run_id']:<20} {e['verdict']:<26} {'REUSED PERIOD' if e['reused'] else ''}")
        return 0
    if a.cmd == "rebuild-reports":
        for e in service.list_runs():
            print(rebuild_report(service.log_dir() / "runs" / e["run_id"]))
            service.ResearchLog(service.log_dir()).append("report_rebuilt", run_id=e["run_id"])
        return 0
    if a.cmd == "verify-log":
        ok = service.ResearchLog(service.log_dir()).verify()
        print("Research log chain is intact" if ok else "Research log has been altered")
        return 0 if ok else 1
    demo = a.cmd == "demo"
    cfg = load_config(a.config) if not demo and a.config else Config()
    source = "demo" if demo else a.source
    if not demo:
        kw = {"capital": a.capital} if a.capital else {}
        u = {}
        if a.all_pairs:
            u["pair_family"] = "all_pairs"
        if a.watchlist:
            u["watchlist"] = tuple(x.strip() for x in a.watchlist.split(",") if x.strip())
        if u:
            kw["universe"] = u
        cfg = for_mode(cfg.with_(**kw), MODE_ALIASES[a.mode])
    last = [""]

    def progress(p, m):
        if m != last[0]:
            print(f"  [{p:4.0%}] {m}", file=sys.stderr)
            last[0] = m

    try:
        try:
            loaded = service.load_source("yahoo" if source == "auto" else source, cfg, getattr(a, "path", None),
                                         getattr(a, "tables", None), getattr(a, "refresh", False), progress)
        except RuntimeError as e:
            if source != "auto":
                raise
            print(f"{e}\nNo usable real history. Running the separate offline demo instead.", file=sys.stderr)
            loaded = service.load_source("demo", cfg)
        print(f"Mode: {MODE_LABELS[loaded.mode]}", file=sys.stderr)
        v = service.run_experiment(loaded, cfg, sensitivity=demo or not a.no_sensitivity, progress=progress,
                                   workers=getattr(a, "workers", 1))
    except (ValueError, FileNotFoundError, RuntimeError) as e:
        print(f"Could not run: {e}", file=sys.stderr)
        return 2
    _print(v)
    return 0

