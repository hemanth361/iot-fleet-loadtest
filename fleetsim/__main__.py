"""CLI: `python -m fleetsim run ...` and `python -m fleetsim certs DIR`."""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path

from prometheus_client import start_http_server

from . import aio
from .device import BrokerConn
from .gates import evaluate, load_gates
from .metrics import PromMetrics
from .profiles import load_profiles
from .runner import run_fleet
from .summary import load_reports, markdown_table
from .tls import client_context, generate_certs


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="fleetsim", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a load profile against a broker")
    r.add_argument("--profile", default="smoke")
    r.add_argument("--profiles", default="profiles.yaml")
    r.add_argument("--thresholds", default="thresholds.yaml")
    r.add_argument("--broker", default="127.0.0.1:1883", help="host:port")
    r.add_argument("--ca", help="CA file: enables TLS with full verification")
    r.add_argument("--embedded-broker", action="store_true", help="start an in-process amqtt broker")
    r.add_argument("--devices", type=int)
    r.add_argument("--duration", type=float, dest="duration_s")
    r.add_argument("--interval", type=float, dest="interval_s")
    r.add_argument("--metrics-port", type=int, help="expose Prometheus metrics on this port")
    r.add_argument("--seed", type=int, default=7)
    r.add_argument("--out", default="reports")
    c = sub.add_parser("certs", help="write a throwaway test CA and broker cert")
    c.add_argument("dir")
    s = sub.add_parser("summary", help="print report JSON files as a markdown table")
    s.add_argument("reports", nargs="+")
    return ap


async def _run(args: argparse.Namespace) -> dict:
    profile = load_profiles(args.profiles)[args.profile].with_overrides(
        devices=args.devices, duration_s=args.duration_s, interval_s=args.interval_s
    )
    sockets = profile.devices * (2 if args.embedded_broker else 1)
    if sys.platform == "win32" and sockets > WINDOWS_SOCKET_LIMIT:
        raise SystemExit(f"{profile.devices} meters need ~{sockets} sockets; Windows select() caps at 512. Use Linux.")
    host, _, port = args.broker.rpartition(":")
    tls = client_context(args.ca) if args.ca else None
    conn = BrokerConn(host, int(port), tls)
    prom = PromMetrics()
    if args.metrics_port:
        start_http_server(args.metrics_port, addr="0.0.0.0", registry=prom.registry)
    async with contextlib.AsyncExitStack() as stack:
        if args.embedded_broker:
            from .broker import EmbeddedBroker  # optional extra: amqtt is not needed against Mosquitto

            cert = key = None
            if args.ca:
                ca_dir = Path(args.ca).parent
                cert, key = ca_dir / "server.pem", ca_dir / "server.key"
            await stack.enter_async_context(EmbeddedBroker(int(port), host, cert, key))
        result = await run_fleet(profile, conn, seed=args.seed, prom=prom)
    report = result.report()
    report["broker_impl"] = "amqtt (embedded)" if args.embedded_broker else "external"
    return report


# Windows' selector loop uses select(), which caps a process at 512 sockets.
WINDOWS_SOCKET_LIMIT = 500


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.cmd == "certs":
        for name, path in generate_certs(args.dir).items():
            print(f"{name}: {path}")
        return 0
    if args.cmd == "summary":
        print(markdown_table(load_reports(args.reports)))
        return 0
    report = aio.run(_run(args))
    gates = evaluate(report, load_gates(args.thresholds, args.profile))
    report["gates"] = [g.__dict__ for g in gates]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{args.profile}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "gates"}, indent=2))
    for g in gates:
        print(g.line())
    failed = [g for g in gates if not g.passed]
    print(f"\n{len(gates) - len(failed)}/{len(gates)} gates passed -> {out / (args.profile + '.json')}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
