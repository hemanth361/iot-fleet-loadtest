import math

import pytest

from fleetsim.gates import evaluate, load_gates
from tests.conftest import ROOT

REPORT = {"delivery_ratio": 0.9995, "latency_ms": {"p95": 12.0}, "connect_errors": 0, "reconnect_p95_ms": None}


def test_pass_and_fail():
    results = evaluate(REPORT, {"delivery_ratio": {"min": 0.999}, "latency_ms.p95": {"max": 10}})
    assert [r.passed for r in results] == [True, False]
    assert results[1].line().startswith("FAIL  latency_ms.p95 = 12.0")


def test_missing_or_null_metric_fails_closed():
    results = evaluate(REPORT, {"nope": {"min": 0}, "reconnect_p95_ms": {"max": 1}})
    assert not any(r.passed for r in results)


def test_nan_fails_closed():
    assert not evaluate({"x": math.nan}, {"x": {"max": 1}})[0].passed


def test_unknown_op_is_an_error():
    with pytest.raises(ValueError):
        evaluate(REPORT, {"delivery_ratio": {"between": 1}})


def test_profile_gates_extend_defaults():
    gates = load_gates(ROOT / "thresholds.yaml", "chaos")
    assert "reconnect_p95_ms" in gates and "delivery_ratio" in gates
    assert "reconnect_p95_ms" not in load_gates(ROOT / "thresholds.yaml", "steady")
