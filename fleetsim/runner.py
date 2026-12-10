"""Run a whole fleet against a broker and produce a measured report."""

from __future__ import annotations

import asyncio
import contextlib
import random
import time
from dataclasses import dataclass, field
from typing import Any

import aiomqtt

from .collector import Collector
from .device import BrokerConn, SmartMeter
from .metrics import FleetCounters, PromMetrics
from .profiles import LoadProfile, expected_readings
from .stats import percentile
from .telemetry import TOPIC_PREFIX


@dataclass
class RunResult:
    profile: LoadProfile
    conn: BrokerConn
    counters: FleetCounters
    collector: Collector
    wall_s: float
    meta: dict[str, Any] = field(default_factory=dict)

    def report(self) -> dict[str, Any]:
        c, col, p = self.counters, self.collector, self.profile
        expected = expected_readings(p)
        missing = col.missing()
        lat = col.latency_summary()
        return {
            "profile": p.name,
            "transport": self.conn.transport,
            "broker": f"{self.conn.host}:{self.conn.port}",
            "devices": p.devices,
            "duration_s": p.duration_s,
            "interval_s": p.interval_s,
            "qos": p.qos,
            "wall_s": round(self.wall_s, 2),
            "expected_readings": round(expected),
            "published": c.published,
            "injected_drops": c.dropped,
            "malformed_sent": c.malformed_sent,
            "received": col.received,
            "duplicates": col.duplicates,
            "malformed_detected": col.malformed,
            "missing_seq": missing,
            "goodbyes": col.goodbyes,
            "delivery_ratio": _ratio(col.received, c.published),
            "loss_detection": _ratio(missing, c.dropped),
            "malformed_detection": _ratio(col.malformed, c.malformed_sent),
            "schedule_ratio": _ratio(c.published + c.dropped, expected),
            "schedule_lag_p95_ms": round(percentile(c.schedule_lag_ms, 95), 1) if c.schedule_lag_ms else None,
            "throughput_msg_s": round(col.received / p.duration_s, 1),
            "latency_ms": {k: round(v, 2) for k, v in lat.items()},
            "connects": c.connects,
            "connect_errors": c.connect_errors,
            "storm_disconnects": c.storm_disconnects,
            "reconnect_p95_ms": round(percentile(c.reconnect_ms, 95), 1) if c.reconnect_ms else None,
            **self.meta,
        }


def _ratio(num: float, den: float) -> float:
    return 1.0 if den == 0 else round(num / den, 4)


async def run_fleet(
    profile: LoadProfile, conn: BrokerConn, seed: int = 7, prom: PromMetrics | None = None
) -> RunResult:
    prom = prom or PromMetrics()
    counters = FleetCounters(prom=prom)
    collector = Collector(prom=prom)
    rng = random.Random(seed)
    loop = asyncio.get_running_loop()

    async with aiomqtt.Client(
        conn.host, conn.port, identifier=f"collector-{seed}", tls_context=conn.tls_context, keepalive=30
    ) as sub:
        await sub.subscribe(f"{TOPIC_PREFIX}/+/telemetry", qos=1)

        async def consume() -> None:
            async for message in sub.messages:
                collector.handle(bytes(message.payload), time.time())

        consumer = asyncio.create_task(consume())
        run_start = loop.time()
        meters = [
            SmartMeter(f"meter-{i:05d}", i, profile, conn, counters, random.Random(rng.random()), run_start)
            for i in range(profile.devices)
        ]
        tasks = [asyncio.create_task(m.run()) for m in meters]
        storm = asyncio.create_task(_storm(profile, meters, rng, run_start))

        await asyncio.sleep(max(0.0, run_start + profile.duration_s - loop.time()))
        for m in meters:
            m.stop()
        storm.cancel()
        await asyncio.wait(tasks, timeout=30)
        wall = loop.time() - run_start

        # Drain: wait for every goodbye, then for the inbox to go quiet.
        deadline = loop.time() + 15
        last = -1
        while loop.time() < deadline:
            seen = collector.received + collector.malformed
            if collector.goodbyes >= profile.devices and seen == last:
                break
            last = seen
            await asyncio.sleep(0.25)
        consumer.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await consumer
        for t in tasks:
            t.cancel()
    return RunResult(profile, conn, counters, collector, wall)


async def _storm(profile: LoadProfile, meters: list[SmartMeter], rng: random.Random, run_start: float) -> None:
    f = profile.faults
    if f.storm_at_s is None or f.storm_fraction <= 0:
        return
    await asyncio.sleep(max(0.0, run_start + f.storm_at_s - asyncio.get_running_loop().time()))
    victims = rng.sample(meters, max(1, round(len(meters) * f.storm_fraction)))
    for m in victims:
        m.kick()
