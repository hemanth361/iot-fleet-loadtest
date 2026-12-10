"""In-process amqtt broker so tests and quick runs work without Docker."""

from __future__ import annotations

import logging
from pathlib import Path

from amqtt.broker import Broker


class EmbeddedBroker:
    def __init__(self, port: int, host: str = "127.0.0.1", cert: Path | None = None, key: Path | None = None) -> None:
        listener: dict[str, object] = {"type": "tcp", "bind": f"{host}:{port}", "max_connections": 0}
        if cert and key:
            listener.update({"ssl": True, "certfile": str(cert), "keyfile": str(key)})
        self._config = {
            "listeners": {"default": listener},
            "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}},
        }
        self._broker: Broker | None = None
        for name in ("amqtt", "transitions"):
            logging.getLogger(name).setLevel(logging.ERROR)

    async def __aenter__(self) -> EmbeddedBroker:
        self._broker = Broker(self._config)
        await self._broker.start()
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._broker is not None:
            await self._broker.shutdown()
