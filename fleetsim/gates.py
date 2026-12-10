"""Pass/fail rules for a run report. A failing gate fails the build."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class GateResult:
    metric: str
    value: float | None
    op: str
    limit: float
    passed: bool

    def line(self) -> str:
        mark = "PASS" if self.passed else "FAIL"
        return f"{mark}  {self.metric} = {self.value} ({self.op} {self.limit})"


def _lookup(report: dict[str, Any], dotted: str) -> float | None:
    node: Any = report
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def evaluate(report: dict[str, Any], gates: dict[str, dict[str, float]]) -> list[GateResult]:
    results = []
    for metric, rule in gates.items():
        value = _lookup(report, metric)
        for op, limit in rule.items():
            if value is None or (isinstance(value, float) and math.isnan(value)):
                ok = False
            elif op == "min":
                ok = value >= limit
            elif op == "max":
                ok = value <= limit
            else:
                raise ValueError(f"unknown gate op {op!r} for {metric}")
            results.append(GateResult(metric, value, ">=" if op == "min" else "<=", limit, ok))
    return results


def load_gates(path: str | Path, profile: str) -> dict[str, dict[str, float]]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    gates = dict(raw.get("default", {}))
    gates.update(raw.get("profiles", {}).get(profile, {}))
    return gates
