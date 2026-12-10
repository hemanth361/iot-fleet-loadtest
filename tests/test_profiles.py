import pytest

from fleetsim.profiles import FaultSpec, LoadProfile, expected_readings, load_profiles
from tests.conftest import ROOT


def test_repo_profiles_load():
    profiles = load_profiles(ROOT / "profiles.yaml")
    assert {"smoke", "steady", "peak_demand", "chaos"} <= set(profiles)
    assert profiles["chaos"].faults.storm_fraction == 0.3
    assert profiles["peak_demand"].burst_factor == 4


def test_ramp_spreads_connects():
    p = LoadProfile("x", devices=10, duration_s=10, interval_s=1, ramp_s=5)
    assert [p.start_offset(i) for i in (0, 5, 9)] == [0.0, 2.5, 4.5]
    assert LoadProfile("y", devices=10, duration_s=10, interval_s=1).start_offset(9) == 0.0


def test_burst_window_shortens_interval():
    p = LoadProfile("x", 1, 60, 2.0, burst_start_s=10, burst_end_s=20, burst_factor=4)
    assert p.interval_at(5) == 2.0
    assert p.interval_at(10) == 0.5
    assert p.interval_at(19.9) == 0.5
    assert p.interval_at(20) == 2.0


def test_expected_readings_steady():
    p = LoadProfile("x", devices=10, duration_s=10, interval_s=1)
    assert expected_readings(p) == 100


def test_expected_readings_burst_adds_load():
    base = LoadProfile("x", devices=10, duration_s=60, interval_s=2)
    burst = base.with_overrides(burst_start_s=20, burst_end_s=40, burst_factor=4)
    assert expected_readings(burst) > expected_readings(base) * 1.9


def test_overrides_ignore_none():
    p = LoadProfile("x", 10, 10, 1).with_overrides(devices=3, duration_s=None)
    assert (p.devices, p.duration_s) == (3, 10)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"devices": 0},
        {"interval_s": 0},
        {"qos": 3},
        {"burst_start_s": 1},
        {"burst_start_s": 1, "burst_end_s": 2, "burst_factor": 0.5},
    ],
)
def test_invalid_profiles_rejected(kwargs):
    base = {"name": "x", "devices": 1, "duration_s": 1, "interval_s": 1}
    with pytest.raises(ValueError):
        LoadProfile(**{**base, **kwargs})


@pytest.mark.parametrize("field", ["packet_loss", "malformed_rate", "storm_fraction"])
def test_fault_probabilities_bounded(field):
    with pytest.raises(ValueError):
        FaultSpec(**{field: 1.5})
