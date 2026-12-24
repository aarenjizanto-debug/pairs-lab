import json
from pathlib import Path

from quantlab_pairs import service
from quantlab_pairs.cli import main
from quantlab_pairs.config import Config
from quantlab_pairs.explain import headline
from quantlab_pairs.data.synthetic import generate_prices, synthetic_market

SMALL = Config().with_(protocol={"formation": 252, "trading": 21, "holdout": 84})
N = 252 + 6 * 21 + 84


def small(seed=1):
    return service.Loaded(synthetic_market(seed, N), "synthetic_demo")


def test_cli_and_dashboard_show_the_same_run(tmp_path, capsys, monkeypatch):
    from streamlit.testing.v1 import AppTest

    prices, tables = generate_prices(5, N)
    folder = tmp_path / "bundle"
    folder.mkdir()
    prices.to_csv(folder / "prices.csv", index=False)
    for k, t in tables.items():
        t.to_csv(folder / f"{k}.csv", index=False)
    (folder / "bundle.json").write_text('{"price_basis":"raw","synthetic":true,"source":"fixture"}')
    (tmp_path / "c.json").write_text(json.dumps(SMALL.to_dict()))
    args = ["run", "--source", "bundle", "--path", str(folder), "--config", str(tmp_path / "c.json"), "--no-sensitivity"]
    assert main(args) == 0
    out = capsys.readouterr().out
    run = service.load_run(service.log_dir() / "runs" / service.list_runs()[0]["run_id"])
    app = Path(__file__).parents[1] / "quantlab_pairs" / "ui" / "dashboard.py"
    at = AppTest.from_file(str(app), default_timeout=60).run()
    assert not at.exception and at.header[0].value == headline(run)
    shown = {m.label: m.value for m in at.metric}
    assert shown["Net result after costs"] in out and shown["Completed round trips"] == str(run.info["holdout"]["metrics"]["round_trips"])
    for key in ("pair_ph", "port_ph", "scan_ph"):
        at.radio(key=key).set_value("Development").run()
        assert not at.exception
    # Streamlit renders the value of a bare expression as its documentation; none may leak onto the page.
    assert not [e for e in at.main if e.type in ("doc_string", "help")] and "DeltaGenerator" not in str(at.main)
    assert main(["verify-log"]) == 0 and main(["history"]) == 0


def test_dashboard_empty_state_and_run_button():
    from streamlit.testing.v1 import AppTest

    app = Path(__file__).parents[1] / "quantlab_pairs" / "ui" / "dashboard.py"
    at = AppTest.from_file(str(app), default_timeout=110).run()
    assert not at.exception and "No backtest" in at.header[0].value
    at.selectbox(key="source").set_value("Import CSV or Parquet").run()
    at.button(key="run").click().run()
    assert at.error and "path" in at.error[0].value  # a clear message, not a crash


def test_auto_source_falls_back_to_a_separate_demo(monkeypatch, capsys):
    from quantlab_pairs.data import yahoo

    def down(*a, **k):
        raise ConnectionError("offline")
    monkeypatch.setattr(yahoo, "fetch_snapshot", down)
    seen = {}
    real = service.run_experiment
    monkeypatch.setattr(service, "run_experiment", lambda L, c, **k: seen.update(mode=L.mode) or real(small(), SMALL, sensitivity=False))
    assert main(["run"]) == 0 and seen["mode"] == "synthetic_demo"
    assert "separate offline demo" in capsys.readouterr().err
    assert main(["run", "--source", "yahoo"]) == 2


def test_module_has_no_order_routing():
    root = Path(service.__file__).parent
    src = "\n".join(p.read_text().lower() for p in root.rglob("*.py"))
    for word in ("place_order", "kiteconnect", "access_token", "api_secret", "order_type"):
        assert word not in src
