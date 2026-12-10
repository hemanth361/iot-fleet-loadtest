import json
import random

import pytest

from fleetsim.telemetry import (
    MALFORMED_KINDS,
    Goodbye,
    MalformedPayload,
    Reading,
    decode,
    encode,
    make_reading,
    malformed_payload,
    telemetry_topic,
)


def test_reading_round_trips():
    r = make_reading("meter-00001", 42, 1_700_000_000.5, random.Random(1), 1234.5678)
    assert decode(encode(r)) == r


def test_goodbye_round_trips():
    assert decode(encode(Goodbye("meter-00001", 9))) == Goodbye("meter-00001", 9)


def test_reading_values_are_physically_plausible():
    rng = random.Random(3)
    for seq in range(500):
        r = make_reading("m", seq, 0.0, rng, 10.0)
        assert 200 < r.voltage_v < 260
        assert r.current_a >= 0
        assert 0.5 <= r.power_factor <= 1.0


def test_topic_layout():
    assert telemetry_topic("meter-7") == "meters/meter-7/telemetry"


@pytest.mark.parametrize("kind", MALFORMED_KINDS)
def test_every_malformed_kind_is_rejected(kind):
    with pytest.raises(MalformedPayload):
        decode(malformed_payload("meter-1", random.Random(0), kind))


def test_random_malformed_frames_never_parse():
    rng = random.Random(11)
    for _ in range(300):
        with pytest.raises(MalformedPayload):
            decode(malformed_payload("meter-1", rng))


def _body(**changes):
    body = json.loads(encode(make_reading("m", 1, 1.0, random.Random(0), 1.0)))
    body.update(changes)
    return json.dumps(body).encode()


@pytest.mark.parametrize(
    "changes",
    [
        {"seq": True},  # bool is an int subclass; must still be rejected
        {"seq": -1},
        {"v": 2},
        {"kind": "firmware"},
        {"voltage_v": 0},
        {"device_id": 5},
    ],
)
def test_schema_edge_cases_rejected(changes):
    with pytest.raises(MalformedPayload):
        decode(_body(**changes))


def test_non_object_json_rejected():
    with pytest.raises(MalformedPayload):
        decode(b"[1, 2, 3]")


def test_bad_goodbye_rejected():
    with pytest.raises(MalformedPayload):
        decode(b'{"kind": "bye", "device_id": "m"}')


def test_unknown_malformed_kind_is_a_programming_error():
    with pytest.raises(ValueError):
        malformed_payload("m", random.Random(0), "nope")


def test_reading_is_hashable_value_object():
    assert isinstance(hash(Reading("m", 1, 0.0, 1.0, 230.0, 1.0, 0.9)), int)
