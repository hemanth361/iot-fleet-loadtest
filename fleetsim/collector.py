"""Subscriber side: validates every frame and works out loss, duplicates and latency."""

from __future__ import annotations

from collections import defaultdict

from .metrics import PromMetrics
from .stats import percentile
from .telemetry import Goodbye, MalformedPayload, decode


class Collector:
    def __init__(self, prom: PromMetrics | None = None) -> None:
        self.prom = prom or PromMetrics()
        self.received = 0
        self.duplicates = 0
        self.malformed = 0
        self.latencies_ms: list[float] = []
        self._seqs: dict[str, set[int]] = defaultdict(set)
        self._max_seq: dict[str, int] = {}
        self.last_seq: dict[str, int] = {}  # from goodbye frames

    def handle(self, raw: bytes, now: float) -> None:
        try:
            msg = decode(raw)
        except MalformedPayload:
            self.malformed += 1
            self.prom.malformed_seen.inc()
            return
        if isinstance(msg, Goodbye):
            self.last_seq[msg.device_id] = msg.last_seq
            return
        seen = self._seqs[msg.device_id]
        if msg.seq in seen:
            self.duplicates += 1
            return
        seen.add(msg.seq)
        self.received += 1
        self.prom.received.inc()
        prev = self._max_seq.get(msg.device_id, -1)
        if msg.seq > prev:
            if msg.seq > prev + 1:
                self.prom.gaps.inc(msg.seq - prev - 1)
            self._max_seq[msg.device_id] = msg.seq
        latency_ms = max(0.0, (now - msg.ts) * 1000)
        self.latencies_ms.append(latency_ms)
        self.prom.latency.observe(latency_ms / 1000)

    @property
    def goodbyes(self) -> int:
        return len(self.last_seq)

    def missing(self) -> int:
        """Exact count of sequence numbers never received, including trailing ones."""
        total = 0
        for device in set(self._seqs) | set(self.last_seq):
            last = self.last_seq.get(device, self._max_seq.get(device, -1))
            seen = self._seqs.get(device, set())
            total += sum(1 for s in range(last + 1) if s not in seen)
        return total

    def latency_summary(self) -> dict[str, float]:
        lat = self.latencies_ms
        return {
            "p50": percentile(lat, 50),
            "p95": percentile(lat, 95),
            "p99": percentile(lat, 99),
            "max": max(lat) if lat else float("nan"),
        }
