import math

import pytest

from quantlab_pairs.config import Config, SignalConfig, config_from_dict
from quantlab_pairs.signals import entry_signal, exit_signal
from quantlab_pairs.sizing import cap_from_signed, hedge_quantities

C = SignalConfig()


@pytest.mark.parametrize("prev,z,want", [
    (-1.9, -2.0, 1), (-1.9, -1.9999999, 0), (-2.0, -2.1, 0), (-1.0, -3.49, 1), (-1.0, -3.5, 0), (-1.0, -9, 0),
    (1.9, 2.0, -1), (2.0, 2.5, 0), (0, 3.5, 0), (0, 3.4999, -1), (3, -2.5, 1), (math.nan, -2.5, 0), (-1, math.nan, 0)])
def test_entry_thresholds(prev, z, want):
    assert entry_signal(prev, z, C) == want


@pytest.mark.parametrize("d,z,held,want", [
    (1, -0.5, 3, "convergence"), (1, -0.5001, 3, None), (1, 2.0, 3, "convergence"), (1, 9, 3, "convergence"), (1, -3.5, 3, "stop"),
    (-1, 0.5, 3, "convergence"), (-1, 0.51, 3, None), (-1, -4, 3, "convergence"), (-1, 3.5, 3, "stop"),
    (1, -1, 20, "time_exit"), (1, -1, 19, None), (1, -3.6, 20, "stop"), (1, 0, 20, "time_exit"), (1, math.nan, 20, "time_exit"),
    (1, math.nan, 5, None)])
def test_exit_thresholds_overshoot_and_priority(d, z, held, want):
    assert exit_signal(d, z, held, C) == want


def test_specified_hedge_example():
    s = hedge_quantities(1, 2.0, 150_000, 500, 250)
    assert (s.qty_y, s.qty_x) == (100, -400) and s.ok
    assert 100 * 500 + 400 * 250 == 150_000 and 100 * 500 - 400 * 250 == -50_000
    r = hedge_quantities(-1, 2.0, 150_000, 500, 250)
    assert (r.qty_y, r.qty_x) == (-100, 400)


def test_rounds_towards_zero_and_rejects_bad_rounding():
    s = hedge_quantities(-1, 1.0, 100_000, 333, 777)
    assert (s.qty_y, s.qty_x) == (-150, 64)
    assert hedge_quantities(1, 1.0, 10_000, 6000, 100).reason == "zero_share_leg"
    assert hedge_quantities(1, 1.0, 10_000, 2600, 100).reason == "rounding_error_above_tolerance"


def test_signed_capacity():
    assert cap_from_signed(100, 40, 0.5) == 120 and cap_from_signed(100, 40, -0.5) == 280
    assert cap_from_signed(100, 120, 0.5) == 0 and cap_from_signed(100, 0, 0) == math.inf


def test_config_round_trip_and_validation():
    c = Config().with_(signal={"entry_z": 2.5}, capital=5e5)
    assert config_from_dict(c.to_dict()) == c and c.digest() != Config().digest()
    for bad in ({"signal": {"entry_z": 4.0}}, {"cost": {"fee_proxy_bps": -1}}, {"mode": "live"}, {"nonsense": 1},
                {"mode": "historical_documented"}, {"signal": {"typo": 1}}):
        with pytest.raises(ValueError):
            config_from_dict(bad)
