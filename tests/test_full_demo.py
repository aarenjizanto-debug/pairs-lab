from quantlab_pairs import service
from quantlab_pairs.cli import main


def test_full_offline_demo_smoke(capsys):
    assert main(["demo"]) == 0
    v = service.load_run(service.log_dir() / "runs" / service.list_runs()[0]["run_id"])
    assert v.info["sessions"] >= 2016 and v.info["mode"] == "synthetic_demo" and v.info["plan"]["holdout_blocks"] == 4
    assert v.info["holdout"]["max_reconciliation_error"] < 0.005 and len(v.sensitivity) == 10
    assert set(v.sensitivity.status) == {"ok"} and "Largest limitation" in capsys.readouterr().out
