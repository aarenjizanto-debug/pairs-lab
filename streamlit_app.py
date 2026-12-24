"""Entry point for the hosted website. It always switches on the public restrictions."""
import os
import runpy
from pathlib import Path

os.environ["QUANTLAB_PAIRS_PUBLIC"] = "1"
runpy.run_path(str(Path(__file__).parent / "quantlab_pairs" / "ui" / "dashboard.py"), run_name="__main__")
