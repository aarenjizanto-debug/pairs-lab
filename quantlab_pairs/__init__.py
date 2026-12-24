"""QuantLab India - Pairs Trading research module (historical simulation only)."""
import os

__version__ = "1.0.0"

# Research-only guard. It is scoped to this package: nothing outside it is changed.
LIVE_TRADING_DISABLED = True
os.environ.setdefault("QUANTLAB_PAIRS_LIVE_TRADING_DISABLED", "true")
