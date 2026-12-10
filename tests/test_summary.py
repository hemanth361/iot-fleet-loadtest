import json

from fleetsim.__main__ import main
from fleetsim.summary import markdown_table

REPORT = {
    "profile": "chaos",
    "broker_impl": "external",
    "transport": "mqtts",
    "devices": 1000,
    "duration_s": 60,
    "published": 27000,
    "throughput_msg_s": 450.0,
    "latency_ms": {"p50": 2.0, "p95": 9.5, "p99": 20.1},
    "delivery_ratio": 1.0,
    "missing_seq": 1400,
    "injected_drops": 1400,
    "malformed_detected": 540,
    "malformed_sent": 540,
    "reconnect_p95_ms": None,
    "gates": [{"passed": True}, {"passed": False}],
}


def test_table_shape():
    table = markdown_table([REPORT, REPORT]).splitlines()
    assert len(table) == 4
    assert table[0].count("|") == table[2].count("|")
    assert "| chaos | external / mqtts | 1000 |" in table[2]
    assert "1400/1400" in table[2] and "| - |" in table[2] and "| 1/2 |" in table[2]


def test_cli_summary(tmp_path, capsys):
    path = tmp_path / "chaos.json"
    path.write_text(json.dumps(REPORT))
    assert main(["summary", str(path)]) == 0
    assert "| chaos |" in capsys.readouterr().out


def test_cli_works_without_the_optional_embedded_broker():
    """`pip install .` (no extras) must be enough to drive an external broker like Mosquitto."""
    import subprocess
    import sys

    code = "import sys; sys.modules['amqtt'] = None; import fleetsim.__main__"
    subprocess.run([sys.executable, "-c", code], check=True)
