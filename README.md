# iot-fleet-loadtest

[![CI](https://github.com/hemanth361/iot-fleet-loadtest/actions/workflows/ci.yml/badge.svg)](https://github.com/hemanth361/iot-fleet-loadtest/actions/workflows/ci.yml)

Simulates a fleet of smart electricity meters publishing telemetry over **MQTT/TLS**, breaks things on purpose
(lost uplink frames, corrupt payloads, reconnect storms), and **fails the build** when delivery, loss detection,
latency or reconnect time miss their thresholds. Live throughput and p95 go to **Prometheus + Grafana**.

Built from day-job territory: I test device-to-cloud communication for smart meters. This is a public,
from-scratch version of that kind of harness: no employer code or data.

## What it checks

| Question | How it's answered | Gate |
|---|---|---|
| Does everything a meter publishes reach the backend? | Collector counts unique `(meter, seq)` pairs vs. meter-side publish count (QoS 1) | `delivery_ratio >= 0.999` |
| Would we notice lost uplink frames? | Meters drop a % of readings *before* sending; each drop leaves a sequence gap. A goodbye frame with `last_seq` exposes trailing gaps too | found gaps == injected drops |
| Does the ingest side reject garbage? | 6 kinds of corrupt frames (truncated, non-JSON, binary, wrong type, missing field, out of range) are injected | every bad frame rejected, none parsed |
| How fast is the pipe? | Publish timestamp in each reading → end-to-end latency at the collector | `p95 <= 250 ms` |
| Does the fleet recover from a mass disconnect? | At `storm_at_s`, a share of meters drop their session at once and reconnect | reconnect `p95 <= 3000 ms` |
| Did the load generator itself keep up? | Readings sent vs. readings the schedule called for, and how late each one went out (a saturated load tool reports its own queueing as "broker latency") | `schedule_ratio >= 0.95`, `schedule_lag_p95_ms <= 250` |

## Architecture

```mermaid
flowchart LR
    subgraph sim["fleetsim (Python asyncio, 1 process)"]
        M1["meter-00000"] & M2["meter-00001"] & MN["meter-0NNNN"]
        F["fault injector<br/>loss · bad frames · storm"]
        C["collector<br/>seq gaps · dupes · latency"]
        P["/metrics :9108"]
    end
    F -.-> M1 & M2 & MN
    M1 & M2 & MN -- "MQTT 3.1.1 / TLS, QoS 1<br/>meters/{id}/telemetry" --> B[("Mosquitto 2<br/>:8883 TLS")]
    B -- "meters/+/telemetry" --> C
    C --> R["reports/&lt;profile&gt;.json<br/>+ gates (exit 1 on fail)"]
    C & M1 --> P
    P -- scrape 5s --> PR[Prometheus] --> G[Grafana dashboard]
```

Each meter is its own MQTT session (own client ID, own TLS handshake) like a real device, not a shared connection.
Meters verify the broker against a throwaway test CA, with hostname checking on.

## Quick start

No Docker needed for the test suite. It runs real MQTT round trips against an in-process [amqtt](https://github.com/Yakifo/amqtt) broker.

```bash
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest -q                                             # 67 tests, ~20 s
python -m fleetsim certs certs
python -m fleetsim run --profile smoke --embedded-broker --broker 127.0.0.1:18883 --ca certs/ca.pem
```

Full stack (Mosquitto + Prometheus + Grafana):

```bash
python -m fleetsim certs deploy/certs
docker compose -f deploy/docker-compose.yml up -d
python -m fleetsim run --profile chaos --broker 127.0.0.1:8883 --ca deploy/certs/ca.pem --metrics-port 9108
# Grafana: http://127.0.0.1:3000 -> "Smart-meter fleet load test"
python -m fleetsim summary reports/*.json             # markdown results table
```

Override any profile from the CLI: `--devices 5000 --duration 120 --interval 1`.

## Load profiles ([profiles.yaml](profiles.yaml))

Real meters report every 15 to 60 minutes. These profiles compress time, so a 60 s run stresses the broker the way a much larger fleet would.

| Profile | Meters | Interval | Shape | Faults |
|---|---|---|---|---|
| `smoke` | 50 | 1 s | 1 s ramp | 2% loss, 1% bad frames, 20% storm at 5 s |
| `steady` | 1000 | 2 s | 10 s ramp | none |
| `peak_demand` | 1000 | 2 s → 1 s | 2x reporting rate from 25 s to 45 s | none |
| `chaos` | 1000 | 2 s | 10 s ramp | 5% loss, 2% bad frames, 30% of the fleet reconnecting at 30 s |

Gates live in [thresholds.yaml](thresholds.yaml). A missing or NaN metric fails closed.

## Results

### Local: Windows laptop, embedded amqtt broker, TLS, 200 meters (measured 2026-12-10)

Each 60 s profile ran with `--devices 200 --embedded-broker --ca certs/ca.pem`. Broker, meters and collector shared one Python process, so this is a harness self-check, not a broker benchmark.

| Profile | Broker | Meters | Duration s | Published | Throughput msg/s | p50 ms | p95 ms | p99 ms | Delivery | Injected drops found | Bad frames caught | Storm reconnect p95 ms | Gates |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| steady | amqtt (embedded) / mqtts | 200 | 60 | 5500 | 91.7 | 3.3 | 6.52 | 10.58 | 1.0 | 0/0 | 0/0 | - | 6/6 |
| peak_demand | amqtt (embedded) / mqtts | 200 | 60 | 11313 | 188.6 | 6.31 | 13.5 | 15.99 | 1.0 | 0/0 | 0/0 | - | 6/6 |
| chaos | amqtt (embedded) / mqtts | 200 | 60 | 5233 | 87.2 | 3.24 | 7.35 | 11.88 | 1.0 | 268/268 | 94/94 | 163.4 | 7/7 |

Every injected drop and corrupt frame was detected, with zero false positives, and no QoS 1 message was lost. These runs predate the `schedule_lag_p95_ms` gate, which is why the gate counts are one lower than in CI.

### CI: Mosquitto 2 over TLS, 1000 meters

Measured on a GitHub-hosted `ubuntu-latest` runner, with Mosquitto in Docker and the meters on the host, [run 48586950143](https://github.com/hemanth361/iot-fleet-loadtest/actions/runs/48586950143). The `mosquitto-load` job writes this table to its job summary on every push. Generator schedule lag p95 was 1.0 to 1.1 ms in all three runs, so these latencies belong to the broker path, not the harness.

| Profile | Broker | Meters | Duration s | Published | Throughput msg/s | p50 ms | p95 ms | p99 ms | Delivery | Injected drops found | Bad frames caught | Storm reconnect p95 ms | Gates |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| steady | Mosquitto 2.0.20 / mqtts | 1000 | 60 | 27503 | 458.4 | 0.83 | 1.73 | 2.77 | 1.0 | 0/0 | 0/0 | - | 7/7 |
| peak_demand | Mosquitto 2.0.20 / mqtts | 1000 | 60 | 37503 | 625.0 | 1.01 | 2.58 | 4.97 | 1.0 | 0/0 | 0/0 | - | 7/7 |
| chaos | Mosquitto 2.0.20 / mqtts | 1000 | 60 | 26130 | 435.5 | 0.85 | 1.83 | 11.14 | 1.0 | 1372/1372 | 498/498 | 474.4 | 8/8 |

## Findings

**One Python process saturates at about 2,000 TLS publishes/s, before Mosquitto does.**
The first CI run of `peak_demand` used a 4x burst (1000 meters at 0.5 s, so about 2000 publishes/s, plus 2000 receives/s on the collector in the same event loop).
Every reading was still delivered (56,502 of 56,502), and `schedule_ratio` was 1.0 because the generator caught up after the burst. But end-to-end latency went to **p50 1,760 ms / p95 6,876 ms**, against **p95 1.9 ms** in `steady` on the same runner and broker
([run 48585468962](https://github.com/hemanth361/iot-fleet-loadtest/actions/runs/48585468962)).
A p50 in the seconds with zero loss is queueing, and the queue was in the harness's own event loop, not in the broker.
Two changes came out of it:

1. A `schedule_lag_p95_ms` gate, so a saturated generator fails as **"generator saturated"** instead of passing off its own backlog as broker latency. A test asks one process for 50k msg/s and asserts that this gate fails.
2. `peak_demand` now uses a 2x burst, which one process sustains. Getting back to 4x and beyond needs the multi-process generator on the roadmap.

## Design notes and limits

- **"Packet loss" is application-level.** A dropped reading consumes a sequence number and is never sent: a lost uplink frame as the backend sees it. Network-level loss (`tc netem` on the broker container) is on the roadmap. With QoS 1, TCP would mask most of it anyway; that difference is the point of the experiment.
- **Latency is publish → collector on one host**, so both ends share a clock. Across hosts you'd need synced clocks or a round-trip design.
- **One Python process drives the whole fleet.** The `schedule_ratio` gate exists so the generator can't silently fall behind and report flattering latency. Past a few thousand msg/s, shard it across processes.
- **Windows:** paho needs a selector event loop, and Windows `select()` caps a process at 512 sockets. The CLI refuses runs above that. Use Linux or WSL for 1000+ meters. CI runs on Linux.
- Readings that come due while a meter is disconnected are sent in a burst after reconnect (store-and-forward, as real meters do).
- TLS is server-auth only. Per-meter client certificates (mTLS) are the next step.

## Roadmap

- mTLS with per-meter certs + ACLs per topic
- `tc netem` packet loss and latency on the broker network
- Multi-process generator (meters and collector in separate processes) to restore the 4x peak and reach 10k+ meters
- Mosquitto `$SYS` broker metrics on the dashboard

## License

MIT
