"""Bookings, idempotency records and the clock survive a hard provider restart (kill -9)."""

import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
import pytest

from tests.provider_mock.conftest import APP_TOKEN, CONTROL_TOKEN, TEST_DATABASE_URL
from tests.provider_mock.helpers import HOTEL, booking_body, current_offer, new_key, post_booking

pytestmark = pytest.mark.integration


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


@contextmanager
def mock_process(port: int) -> Iterator[subprocess.Popen[bytes]]:
    env = {
        **os.environ,
        "MOCK_DATABASE_URL": TEST_DATABASE_URL,
        "MOCK_TOKENS": f"{APP_TOKEN}:app",
        "MOCK_CONTROL_ENABLED": "true",
        "MOCK_CONTROL_TOKEN": CONTROL_TOKEN,
    }
    cmd = [sys.executable, "-m", "uvicorn", "provider_mock.main:create_app", "--factory"]
    proc = subprocess.Popen(
        [*cmd, "--port", str(port), "--log-level", "warning"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 20
        while True:
            try:
                httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=0.5).raise_for_status()
                break
            except httpx.HTTPError:
                if time.monotonic() > deadline or proc.poll() is not None:
                    raise RuntimeError("mock subprocess did not become healthy") from None
                time.sleep(0.1)
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


def test_bookings_keys_and_clock_survive_hard_restart(control: httpx.Client) -> None:
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    auth = {"Authorization": f"Bearer {APP_TOKEN}"}
    ctl = {"X-Control-Token": CONTROL_TOKEN}
    key = new_key()

    with mock_process(port) as proc:
        httpx.put(
            f"{base}/_control/clock", json={"now": "2030-06-01T12:00:00Z"}, headers=ctl
        ).raise_for_status()
        with httpx.Client(base_url=f"{base}/v1", headers=auth) as client:
            body = booking_body(current_offer(client, HOTEL))
            created = post_booking(client, body, key)
            assert created.status_code == 201
        proc.send_signal(signal.SIGKILL)
        proc.wait(timeout=10)

    with mock_process(port), httpx.Client(base_url=f"{base}/v1", headers=auth) as client:
        found = client.get(f"/bookings/by-reference/{body['clientReference']}")
        replay = post_booking(client, body, key)
        clock = httpx.get(f"{base}/_control/clock", headers=ctl).json()

    assert found.status_code == 200
    assert found.json() == created.json()
    assert replay.status_code == 200
    assert replay.json()["id"] == created.json()["id"]
    assert clock["now"] == "2030-06-01T12:00:00Z"
