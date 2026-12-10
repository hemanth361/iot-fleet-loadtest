"""One simulated smart meter: connects, reports on schedule, survives forced disconnects."""

from __future__ import annotations

import asyncio
import random
import ssl
import time
from dataclasses import dataclass

import aiomqtt

from .metrics import FleetCounters
from .profiles import LoadProfile
from .telemetry import Goodbye, encode, make_reading, malformed_payload, telemetry_topic


@dataclass(frozen=True)
class BrokerConn:
    host: str
    port: int
    tls_context: ssl.SSLContext | None = None

    @property
    def transport(self) -> str:
        return "mqtts" if self.tls_context else "mqtt"


class SmartMeter:
    def __init__(
        self,
        device_id: str,
        index: int,
        profile: LoadProfile,
        conn: BrokerConn,
        counters: FleetCounters,
        rng: random.Random,
        run_start: float,
    ) -> None:
        self.device_id = device_id
        self.index = index
        self.profile = profile
        self.conn = conn
        self.counters = counters
        self.rng = rng
        self.run_start = run_start
        self.seq = -1
        self.energy_kwh = rng.uniform(1000, 9000)
        self._wake = asyncio.Event()
        self._stopping = False
        self._kicked = False

    def stop(self) -> None:
        self._stopping = True
        self._wake.set()

    def kick(self) -> None:
        """Force-drop the MQTT session (reconnect storm)."""
        self._kicked = True
        self._wake.set()

    async def _sleep(self, delay: float) -> None:
        if delay <= 0:
            return
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        await self._sleep(self.run_start + self.profile.start_offset(self.index) - loop.time())
        next_t = loop.time() + self.rng.uniform(0, self.profile.interval_s)  # random phase
        disconnected_at: float | None = None
        backoff = 0.2
        topic = telemetry_topic(self.device_id)
        faults = self.profile.faults
        while not self._stopping:
            try:
                async with aiomqtt.Client(
                    self.conn.host,
                    self.conn.port,
                    identifier=self.device_id,
                    tls_context=self.conn.tls_context,
                    keepalive=30,
                    timeout=15,
                ) as client:
                    reconnect_ms = None if disconnected_at is None else (time.perf_counter() - disconnected_at) * 1000
                    self.counters.on_connect(reconnect_ms)
                    disconnected_at, backoff = None, 0.2
                    session_start = loop.time()
                    try:
                        while not self._stopping:
                            await self._sleep(next_t - loop.time())
                            if self._stopping:
                                break
                            if self._kicked:
                                self._kicked = False
                                self._wake.clear()
                                self.counters.storm_disconnects += 1
                                disconnected_at = time.perf_counter()
                                break
                            if loop.time() < next_t:
                                self._wake.clear()  # spurious wake
                                continue
                            if next_t >= session_start:  # backlog flushed after a reconnect is not lag
                                self.counters.schedule_lag_ms.append((loop.time() - next_t) * 1000)
                            next_t += self.profile.interval_at(loop.time() - self.run_start)
                            await self._report(client, topic, faults.packet_loss, faults.malformed_rate)
                        if self._stopping:
                            await client.publish(topic, encode(Goodbye(self.device_id, self.seq)), qos=1)
                    finally:
                        self.counters.on_disconnect()
            except aiomqtt.MqttError:
                self.counters.on_connect_error()
                if disconnected_at is None:
                    disconnected_at = time.perf_counter()
                await self._sleep(backoff * self.rng.uniform(0.5, 1.5))
                backoff = min(backoff * 2, 5.0)

    async def _report(self, client: aiomqtt.Client, topic: str, loss: float, malformed_rate: float) -> None:
        self.seq += 1
        self.energy_kwh += self.rng.uniform(0.001, 0.02)
        if loss and self.rng.random() < loss:
            self.counters.on_drop()  # lost uplink frame: seq is consumed, nothing reaches the broker
            return
        reading = make_reading(self.device_id, self.seq, time.time(), self.rng, self.energy_kwh)
        await client.publish(topic, encode(reading), qos=self.profile.qos)
        self.counters.on_publish()
        if malformed_rate and self.rng.random() < malformed_rate:
            await client.publish(topic, malformed_payload(self.device_id, self.rng), qos=self.profile.qos)
            self.counters.on_malformed()
