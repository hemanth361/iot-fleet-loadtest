"""Load profiles: how many meters, how often they report, and how load changes over a run."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(frozen=True)
class FaultSpec:
    packet_loss: float = 0.0  # probability a reading is dropped before it reaches the broker
    malformed_rate: float = 0.0  # probability of an extra corrupt frame after a reading
    storm_at_s: float | None = None  # when a reconnect storm hits (seconds into the run)
    storm_fraction: float = 0.0  # share of the fleet that drops its connection at once

    def __post_init__(self) -> None:
        for name in ("packet_loss", "malformed_rate", "storm_fraction"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be in [0, 1], got {value}")


@dataclass(frozen=True)
class LoadProfile:
    name: str
    devices: int
    duration_s: float
    interval_s: float  # steady-state seconds between readings per meter
    ramp_s: float = 0.0  # meters connect evenly over this window
    burst_start_s: float | None = None  # peak-demand window: reporting rate x burst_factor
    burst_end_s: float | None = None
    burst_factor: float = 1.0
    qos: int = 1
    faults: FaultSpec = field(default_factory=FaultSpec)

    def __post_init__(self) -> None:
        if self.devices < 1 or self.duration_s <= 0 or self.interval_s <= 0:
            raise ValueError("devices, duration_s and interval_s must be positive")
        if self.qos not in (0, 1, 2):
            raise ValueError("qos must be 0, 1 or 2")
        if (self.burst_start_s is None) != (self.burst_end_s is None):
            raise ValueError("burst_start_s and burst_end_s go together")
        if self.burst_factor < 1.0:
            raise ValueError("burst_factor must be >= 1")

    def start_offset(self, index: int) -> float:
        """When meter `index` connects, spreading connects over the ramp window."""
        if self.ramp_s <= 0:
            return 0.0
        return self.ramp_s * index / self.devices

    def interval_at(self, t: float) -> float:
        """Reporting interval at `t` seconds into the run."""
        if self.burst_start_s is not None and self.burst_start_s <= t < self.burst_end_s:
            return self.interval_s / self.burst_factor
        return self.interval_s

    def expected_rate(self) -> float:
        """Steady-state fleet publish rate (readings/s) once everyone is connected."""
        return self.devices / self.interval_s

    def with_overrides(self, **overrides: object) -> LoadProfile:
        data = {k: getattr(self, k) for k in self.__dataclass_fields__}
        data.update({k: v for k, v in overrides.items() if v is not None})
        return LoadProfile(**data)


def load_profiles(path: str | Path) -> dict[str, LoadProfile]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    out: dict[str, LoadProfile] = {}
    for name, spec in raw["profiles"].items():
        spec = dict(spec)
        faults = FaultSpec(**spec.pop("faults", {}))
        out[name] = LoadProfile(name=name, faults=faults, **spec)
    return out


def expected_readings(profile: LoadProfile) -> float:
    """Readings the schedule calls for (before injected loss), averaged over random phase."""
    total = 0.0
    for i in range(profile.devices):
        t = profile.start_offset(i) + profile.interval_s / 2  # mean of a uniform phase
        while t < profile.duration_s:
            total += 1
            t += profile.interval_at(t)
    return total
