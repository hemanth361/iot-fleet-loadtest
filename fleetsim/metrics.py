"""Run counters, mirrored to Prometheus so Grafana can watch a run live."""

from __future__ import annotations

from dataclasses import dataclass, field

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

LATENCY_BUCKETS = (0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)


class PromMetrics:
    def __init__(self, registry: CollectorRegistry | None = None) -> None:
        self.registry = registry or CollectorRegistry()
        r = self.registry
        self.published = Counter("fleet_readings_published", "Readings published by meters", registry=r)
        self.dropped = Counter("fleet_readings_dropped_injected", "Readings dropped by fault injection", registry=r)
        self.malformed_sent = Counter("fleet_malformed_frames_sent", "Corrupt frames injected", registry=r)
        self.received = Counter("fleet_readings_received", "Valid readings seen by the collector", registry=r)
        self.malformed_seen = Counter("fleet_malformed_frames_detected", "Corrupt frames rejected", registry=r)
        self.gaps = Counter("fleet_sequence_gaps", "Missing sequence numbers observed live", registry=r)
        self.connected = Gauge("fleet_connected_meters", "Meters with an open MQTT session", registry=r)
        self.connects = Counter("fleet_connects", "Successful MQTT connects", registry=r)
        self.connect_errors = Counter("fleet_connect_errors", "Failed connects or dropped sessions", registry=r)
        self.latency = Histogram(
            "fleet_e2e_latency_seconds", "Publish-to-collector latency", buckets=LATENCY_BUCKETS, registry=r
        )
        self.reconnect = Histogram(
            "fleet_reconnect_seconds", "Time from forced disconnect to CONNACK", buckets=LATENCY_BUCKETS, registry=r
        )


@dataclass
class FleetCounters:
    """Ground truth from the device side: what was actually sent and injected."""

    prom: PromMetrics = field(default_factory=PromMetrics)
    published: int = 0
    dropped: int = 0
    malformed_sent: int = 0
    connects: int = 0
    connect_errors: int = 0
    storm_disconnects: int = 0
    publish_errors: int = 0
    reconnect_ms: list[float] = field(default_factory=list)
    # how late each reading went out vs. its schedule; high values mean the generator is saturated
    schedule_lag_ms: list[float] = field(default_factory=list)

    def on_publish(self) -> None:
        self.published += 1
        self.prom.published.inc()

    def on_drop(self) -> None:
        self.dropped += 1
        self.prom.dropped.inc()

    def on_malformed(self) -> None:
        self.malformed_sent += 1
        self.prom.malformed_sent.inc()

    def on_connect(self, reconnect_ms: float | None) -> None:
        self.connects += 1
        self.prom.connects.inc()
        self.prom.connected.inc()
        if reconnect_ms is not None:
            self.reconnect_ms.append(reconnect_ms)
            self.prom.reconnect.observe(reconnect_ms / 1000)

    def on_disconnect(self) -> None:
        self.prom.connected.dec()

    def on_connect_error(self) -> None:
        self.connect_errors += 1
        self.prom.connect_errors.inc()
