from __future__ import annotations

import socket
from pathlib import Path

import pytest

from fleetsim.tls import generate_certs

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def port() -> int:
    return free_port()


@pytest.fixture(scope="session")
def certs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return generate_certs(tmp_path_factory.mktemp("certs"))
