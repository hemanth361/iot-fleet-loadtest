"""Smart-meter telemetry payloads: build, encode, validate, and corrupt on purpose."""

from __future__ import annotations

import json
import random
from dataclasses import asdict, dataclass

TOPIC_PREFIX = "meters"
SCHEMA_VERSION = 1


class MalformedPayload(ValueError):
    """Raised when a frame cannot be parsed into a valid Reading."""


@dataclass(frozen=True)
class Reading:
    device_id: str
    seq: int
    ts: float  # epoch seconds at publish time (used for end-to-end latency)
    energy_kwh: float
    voltage_v: float
    current_a: float
    power_factor: float
    v: int = SCHEMA_VERSION


@dataclass(frozen=True)
class Goodbye:
    """Last frame a meter sends on clean shutdown, so trailing gaps are detectable."""

    device_id: str
    last_seq: int


def telemetry_topic(device_id: str) -> str:
    return f"{TOPIC_PREFIX}/{device_id}/telemetry"


def make_reading(device_id: str, seq: int, ts: float, rng: random.Random, energy_kwh: float) -> Reading:
    voltage = rng.gauss(230.0, 2.5)
    current = max(0.0, rng.gauss(4.0, 1.5))
    return Reading(
        device_id=device_id,
        seq=seq,
        ts=ts,
        energy_kwh=round(energy_kwh, 4),
        voltage_v=round(voltage, 2),
        current_a=round(current, 3),
        power_factor=round(min(1.0, max(0.5, rng.gauss(0.95, 0.03))), 3),
    )


def encode(msg: Reading | Goodbye) -> bytes:
    body = asdict(msg)
    body["kind"] = "bye" if isinstance(msg, Goodbye) else "reading"
    return json.dumps(body, separators=(",", ":")).encode()


_READING_FIELDS = {
    "device_id": str,
    "seq": int,
    "ts": (int, float),
    "energy_kwh": (int, float),
    "voltage_v": (int, float),
    "current_a": (int, float),
    "power_factor": (int, float),
}


def decode(raw: bytes) -> Reading | Goodbye:
    """Parse and validate a frame. Anything off-schema raises MalformedPayload."""
    try:
        body = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MalformedPayload(f"not JSON: {exc}") from exc
    if not isinstance(body, dict):
        raise MalformedPayload("top-level value is not an object")
    kind = body.get("kind")
    if kind == "bye":
        if not isinstance(body.get("device_id"), str) or not _is_int(body.get("last_seq")):
            raise MalformedPayload("bad goodbye frame")
        return Goodbye(device_id=body["device_id"], last_seq=body["last_seq"])
    if kind != "reading":
        raise MalformedPayload(f"unknown kind {kind!r}")
    if body.get("v") != SCHEMA_VERSION:
        raise MalformedPayload(f"unsupported schema version {body.get('v')!r}")
    for name, typ in _READING_FIELDS.items():
        value = body.get(name)
        if isinstance(value, bool) or not isinstance(value, typ):
            raise MalformedPayload(f"field {name!r} missing or wrong type")
    if body["seq"] < 0:
        raise MalformedPayload("negative seq")
    if not 0.0 <= body["power_factor"] <= 1.0:
        raise MalformedPayload("power_factor out of range")
    if not 0.0 < body["voltage_v"] < 500.0:
        raise MalformedPayload("voltage out of range")
    return Reading(**{k: body[k] for k in (*_READING_FIELDS, "v")})


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


MALFORMED_KINDS = ("truncated", "not_json", "wrong_type", "missing_field", "out_of_range", "binary")


def malformed_payload(device_id: str, rng: random.Random, kind: str | None = None) -> bytes:
    """Produce a deliberately broken frame of a given (or random) kind."""
    kind = kind or rng.choice(MALFORMED_KINDS)
    good = encode(make_reading(device_id, 0, 0.0, rng, 0.0))
    if kind == "truncated":
        return good[: len(good) // 2]
    if kind == "not_json":
        return b"METER," + device_id.encode() + b",ERR"
    if kind == "binary":
        return bytes(rng.getrandbits(8) for _ in range(24))
    body = json.loads(good)
    if kind == "wrong_type":
        body["seq"] = "seven"
    elif kind == "missing_field":
        del body["voltage_v"]
    elif kind == "out_of_range":
        body["power_factor"] = 3.7
    else:
        raise ValueError(f"unknown malformed kind {kind!r}")
    return json.dumps(body).encode()
