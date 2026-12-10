"""Real MQTT round-trips against an in-process amqtt broker (plain TCP and TLS)."""

import json

import aiomqtt
import pytest

from fleetsim import aio
from fleetsim.__main__ import main
from fleetsim.broker import EmbeddedBroker
from fleetsim.device import BrokerConn
from fleetsim.gates import evaluate, load_gates
from fleetsim.profiles import FaultSpec, LoadProfile
from fleetsim.runner import run_fleet
from fleetsim.tls import client_context, generate_certs
from tests.conftest import ROOT

pytestmark = pytest.mark.integration


def _run(profile, port, certs=None, client_ca=None):
    async def go():
        cert, key = (certs["cert"], certs["key"]) if certs else (None, None)
        async with EmbeddedBroker(port, cert=cert, key=key):
            tls = client_context(client_ca) if client_ca else None
            return (await run_fleet(profile, BrokerConn("127.0.0.1", port, tls), seed=3)).report()

    return aio.run(go())


def test_clean_fleet_delivers_everything(port):
    report = _run(LoadProfile("t", devices=20, duration_s=3, interval_s=0.5), port)
    assert report["published"] > 0
    assert report["delivery_ratio"] == 1.0
    assert report["missing_seq"] == 0
    assert report["goodbyes"] == 20
    assert report["schedule_ratio"] > 0.9
    assert 0 <= report["schedule_lag_p95_ms"] < 250
    assert all(g.passed for g in evaluate(report, load_gates(ROOT / "thresholds.yaml", "steady")))


def test_injected_faults_are_detected_exactly(port):
    faults = FaultSpec(packet_loss=0.2, malformed_rate=0.2, storm_at_s=1.5, storm_fraction=0.5)
    report = _run(LoadProfile("t", devices=20, duration_s=4, interval_s=0.25, faults=faults), port)
    assert report["injected_drops"] > 0 and report["malformed_sent"] > 0
    assert report["missing_seq"] == report["injected_drops"]
    assert report["malformed_detected"] == report["malformed_sent"]
    assert report["delivery_ratio"] == 1.0
    assert report["storm_disconnects"] == 10
    assert report["connects"] == 30
    assert report["reconnect_p95_ms"] > 0


def test_saturated_generator_is_caught_by_the_lag_gate(port):
    """Ask one process for far more than it can send: the run must not look healthy."""
    report = _run(LoadProfile("t", devices=100, duration_s=2, interval_s=0.002), port)
    lag_gate = evaluate(report, {"schedule_lag_p95_ms": {"max": 250}})[0]
    assert not lag_gate.passed, report["schedule_lag_p95_ms"]


def test_tls_end_to_end(port, certs):
    report = _run(LoadProfile("t", devices=10, duration_s=2, interval_s=0.5), port, certs, certs["ca"])
    assert report["transport"] == "mqtts"
    assert report["received"] == report["published"] > 0


def test_tls_rejects_untrusted_broker(port, certs, tmp_path):
    other_ca = generate_certs(tmp_path / "other")["ca"]
    with pytest.raises(aiomqtt.MqttError):
        _run(LoadProfile("t", devices=2, duration_s=1, interval_s=0.5), port, certs, other_ca)


def _profiles_file(tmp_path):
    path = tmp_path / "profiles.yaml"
    path.write_text(
        "profiles:\n  mini: {devices: 5, duration_s: 2, interval_s: 0.5, faults: {packet_loss: 0.1}}\n",
        encoding="utf-8",
    )
    return path


def test_cli_writes_report_and_passes(port, tmp_path):
    out = tmp_path / "reports"
    code = main(
        ["run", "--profile", "mini", "--profiles", str(_profiles_file(tmp_path)), "--embedded-broker",
         "--broker", f"127.0.0.1:{port}", "--thresholds", str(ROOT / "thresholds.yaml"), "--out", str(out)]
    )  # fmt: skip
    report = json.loads((out / "mini.json").read_text())
    assert code == 0
    assert report["broker_impl"] == "amqtt (embedded)"
    assert all(g["passed"] for g in report["gates"])


def test_cli_fails_build_when_a_gate_fails(port, tmp_path):
    strict = tmp_path / "thresholds.yaml"
    strict.write_text("default:\n  latency_ms.p95: {max: 0}\n", encoding="utf-8")
    code = main(
        ["run", "--profile", "mini", "--profiles", str(_profiles_file(tmp_path)), "--embedded-broker",
         "--broker", f"127.0.0.1:{port}", "--thresholds", str(strict), "--out", str(tmp_path / "r")]
    )  # fmt: skip
    assert code == 1
