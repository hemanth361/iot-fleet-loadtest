import random

from fleetsim.collector import Collector
from fleetsim.telemetry import Goodbye, encode, make_reading, malformed_payload


def _frame(device, seq, ts=100.0):
    return encode(make_reading(device, seq, ts, random.Random(seq), 1.0))


def test_counts_gaps_in_the_middle():
    c = Collector()
    for seq in (0, 1, 4, 5):
        c.handle(_frame("a", seq), 100.0)
    assert c.received == 4
    assert c.missing() == 2


def test_goodbye_exposes_trailing_loss():
    c = Collector()
    for seq in (0, 1, 2):
        c.handle(_frame("a", seq), 100.0)
    assert c.missing() == 0
    c.handle(encode(Goodbye("a", 5)), 100.0)
    assert c.missing() == 3
    assert c.goodbyes == 1


def test_device_that_lost_everything_still_counts():
    c = Collector()
    c.handle(encode(Goodbye("silent", 3)), 100.0)
    assert c.missing() == 4


def test_duplicates_not_double_counted():
    c = Collector()
    c.handle(_frame("a", 0), 100.0)
    c.handle(_frame("a", 0), 100.0)
    assert (c.received, c.duplicates) == (1, 1)


def test_out_of_order_is_not_loss():
    c = Collector()
    for seq in (0, 2, 1):
        c.handle(_frame("a", seq), 100.0)
    assert c.missing() == 0


def test_malformed_frames_counted_and_ignored():
    c = Collector()
    rng = random.Random(1)
    for _ in range(5):
        c.handle(malformed_payload("a", rng), 100.0)
    assert (c.malformed, c.received) == (5, 0)


def test_latency_from_embedded_timestamp():
    c = Collector()
    for seq, delay in enumerate((0.001, 0.002, 0.010)):
        c.handle(_frame("a", seq, ts=100.0), 100.0 + delay)
    summary = c.latency_summary()
    assert round(summary["p50"], 3) == 2.0
    assert round(summary["max"], 3) == 10.0


def test_clock_skew_never_gives_negative_latency():
    c = Collector()
    c.handle(_frame("a", 0, ts=200.0), 100.0)
    assert c.latencies_ms == [0.0]


def test_prometheus_mirrors_counts():
    c = Collector()
    c.handle(_frame("a", 0), 100.0)
    c.handle(_frame("a", 3), 100.0)
    c.handle(b"junk", 100.0)
    reg = c.prom.registry
    assert reg.get_sample_value("fleet_readings_received_total") == 2
    assert reg.get_sample_value("fleet_sequence_gaps_total") == 2
    assert reg.get_sample_value("fleet_malformed_frames_detected_total") == 1
