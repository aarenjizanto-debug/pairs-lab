"""The hosted website must not expose the server or one visitor's work to another."""
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from quantlab_pairs.ui import public

APP = str(Path(__file__).parents[1] / "streamlit_app.py")


def f(name, size=10):
    return SimpleNamespace(name=name, size=size)


@pytest.fixture
def site(tmp_path, monkeypatch):
    from quantlab_pairs import service
    monkeypatch.setenv("QUANTLAB_PAIRS_PUBLIC", "0")  # streamlit_app.py must switch it on; restored afterwards
    monkeypatch.setattr(public, "ENABLED", True)
    monkeypatch.setattr(public, "BASE", tmp_path / "visitors")
    monkeypatch.setattr(service, "log_dir", service.log_dir)
    monkeypatch.setattr(service, "cache_dir", service.cache_dir)


def test_uploads_are_restricted():
    public.check_uploads([f("prices.csv"), f("actions.csv"), f("bundle.json")])
    for bad in ([], [f("actions.csv")], [f("prices.csv"), f("x.py")], [f("../prices.csv")], [f("prices.csv"), f("prices.csv")],
                [f("prices.parquet")], [f("prices.csv", public.MAX_UPLOAD_BYTES + 1)]):
        with pytest.raises(public.PublicLimit):
            public.check_uploads(bad)
    with pytest.raises(public.PublicLimit):
        public.check_loaded(SimpleNamespace(securities=range(31), sessions=range(10)))


def test_visitors_are_isolated_and_there_is_no_shared_fallback(site):
    from quantlab_pairs import service
    public.install()
    seen, gate = {}, threading.Barrier(2)

    def visit(n):
        state = {}
        public.enter(state)
        gate.wait()
        seen[n] = (service.log_dir(), service.cache_dir())
    ts = [threading.Thread(target=visit, args=(i,)) for i in (1, 2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len({p for v in seen.values() for p in v}) == 4
    out = []
    t = threading.Thread(target=lambda: out.append(pytest.raises(RuntimeError, service.log_dir)))
    t.start()
    t.join()
    assert out


def test_old_visitor_folders_are_removed(site):
    old, new = public.BASE / "old", public.BASE / "new"
    for p in (old, new):
        p.mkdir(parents=True)
        (p / "x").write_text("x")
        (p / "x").chmod(0o444)
    os.utime(old, (time.time() - 1e5,) * 2)
    public._expire()
    assert not old.exists() and new.exists()


def test_unexpected_errors_hide_server_details():
    assert "/srv" not in public.clean_error(FileNotFoundError("/srv/secret/path"))
    assert public.clean_error(ValueError("prices.csv is missing required columns")) == "prices.csv is missing required columns"


def test_website_hides_paths_feed_and_configuration(site):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception and "No backtest" in at.header[0].value
    assert at.selectbox(key="source").options == ["Synthetic demo", "Upload your own CSV files"]
    at.selectbox(key="source").set_value("Upload your own CSV files").run()
    assert not at.text_area and not [t for t in at.text_input if "path" in t.label.lower() or "folder" in t.label.lower()]
    at.button(key="run").click().run()
    assert "Upload prices.csv first" in at.error[0].value
    assert "Not investment advice" in " ".join(c.value for c in at.sidebar.caption)


def test_local_dashboard_is_unrestricted():
    assert public.ENABLED is False
