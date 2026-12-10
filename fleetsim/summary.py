"""Render run reports as a markdown results table (README and CI job summary)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

COLUMNS = [
    ("Profile", lambda r: r["profile"]),
    ("Broker", lambda r: f"{r.get('broker_impl', '?')} / {r['transport']}"),
    ("Meters", lambda r: r["devices"]),
    ("Duration s", lambda r: r["duration_s"]),
    ("Published", lambda r: r["published"]),
    ("Throughput msg/s", lambda r: r["throughput_msg_s"]),
    ("p50 ms", lambda r: r["latency_ms"]["p50"]),
    ("p95 ms", lambda r: r["latency_ms"]["p95"]),
    ("p99 ms", lambda r: r["latency_ms"]["p99"]),
    ("Delivery", lambda r: r["delivery_ratio"]),
    ("Injected drops found", lambda r: f"{r['missing_seq']}/{r['injected_drops']}"),
    ("Bad frames caught", lambda r: f"{r['malformed_detected']}/{r['malformed_sent']}"),
    ("Storm reconnect p95 ms", lambda r: r["reconnect_p95_ms"] if r["reconnect_p95_ms"] is not None else "-"),
    ("Gates", lambda r: f"{sum(g['passed'] for g in r.get('gates', []))}/{len(r.get('gates', []))}"),
]


def markdown_table(reports: list[dict[str, Any]]) -> str:
    head = "| " + " | ".join(name for name, _ in COLUMNS) + " |"
    rule = "|" + "|".join("---" for _ in COLUMNS) + "|"
    rows = ["| " + " | ".join(str(fn(r)) for _, fn in COLUMNS) + " |" for r in reports]
    return "\n".join([head, rule, *rows])


def load_reports(paths: list[str]) -> list[dict[str, Any]]:
    return [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]
