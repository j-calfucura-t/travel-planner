"""Shared pieces of the failure demos (`make demo-*`).

A scenario is `run(env, report)`. It drives the application only through its public API as
test identities, and uses the provider mock's `/_control` to inject failures (allowed here:
demo code, never application code). The same function runs:

- from the command line against the docker compose stack, through nginx (`ComposeEnv`); the
  real worker does background work and `settle` waits for it;
- from tests/scenarios against the in-process test servers, where `settle` runs one pass of
  the worker's sweeps itself.
"""

import hashlib
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

CSRF = {"X-Requested-With": "travel-planner"}

# A trip the provider's catalogue has offers for (Lisbon, then Porto).
TRIP: dict[str, Any] = {
    "origin": "London",
    "travelers": 2,
    "budget": "2500.00",
    "destinations": [
        {"name": "Lisbon", "starts_on": "2030-06-10", "ends_on": "2030-06-13"},
        {"name": "Porto", "starts_on": "2030-06-13", "ends_on": "2030-06-16"},
    ],
}
HOTEL = "htl-lis-central-p2"  # Lisbon hotel for 2 travelers


@dataclass
class Report:
    title: str
    steps: int = 0
    failures: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        print(f"\n== {self.title} ==")

    def step(self, action: str, expected: str, observed: Any, ok: bool) -> bool:
        self.steps += 1
        print(f"[{self.steps}] {action}")
        print(f"    expected: {expected}")
        print(f"    observed: {observed}")
        print(f"    {'OK' if ok else 'FAIL'}")
        if not ok:
            self.failures.append(f"[{self.steps}] {action}: expected {expected}, got {observed}")
        return ok

    def note(self, text: str) -> None:
        print(f"    · {text}")

    @property
    def ok(self) -> bool:
        return not self.failures

    def summary(self) -> str:
        if self.ok:
            return f"PASS: {self.title} ({self.steps} steps)"
        return f"FAIL: {self.title}\n  " + "\n  ".join(self.failures)


class Env:
    """How a scenario reaches the system. Subclasses say how background work happens."""

    def __init__(self, api_url: str, control: httpx.Client, mcp_url: str) -> None:
        self.api_url = api_url.rstrip("/")
        self.control = control
        self.mcp_url = mcp_url  # the API's MCP endpoint (nginx does not expose it)
        self._clients: list[httpx.Client] = []
        self.user_ids = {
            u["handle"]: u["id"] for u in httpx.get(f"{self.api_url}/auth/users").json()
        }

    def login(self, handle: str) -> httpx.Client:
        """A client logged in as a seeded test identity (cookie session + CSRF header)."""
        client = httpx.Client(base_url=self.api_url, headers=CSRF, timeout=30)
        client.post("/auth/login", json={"user_id": self.user_ids[handle]}).raise_for_status()
        self._clients.append(client)
        return client

    def anonymous(self) -> httpx.Client:
        client = httpx.Client(base_url=self.api_url, headers=CSRF, timeout=30)
        self._clients.append(client)
        return client

    def reset_provider(self) -> None:
        """Fresh provider fixtures, no faults, provider clock set to now (running)."""
        self.control.post("/reset").raise_for_status()
        now = datetime.now(UTC).isoformat()
        self.control.put("/clock", json={"now": now, "frozen": False}).raise_for_status()

    def provider_bookings(self, client_reference: str | None = None) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = self.control.get("/bookings").json()
        if client_reference is None:
            return rows
        return [r for r in rows if r["clientReference"] == client_reference]

    def settle(self, done: Callable[[], bool], timeout: float = 30) -> bool:
        """Let background work (the worker) happen until `done()` or timeout."""
        raise NotImplementedError

    def stop_worker(self) -> None:
        """Stop the background worker (bookings and documents) until `start_worker`."""
        raise NotImplementedError

    def start_worker(self) -> None:
        raise NotImplementedError

    def damage_document(self, document_id: str, sha256: str) -> str:
        """Change one byte's worth of this document's stored file, behind the app's back (a
        disk fault). Returns the file's name."""
        raise NotImplementedError

    def close(self) -> None:
        for client in self._clients:
            client.close()


def damage_file(root: Path, document_id: str, sha256: str) -> str:
    """Append a byte to this document's file under `root` (named `<document_id>.*`, checked
    against the recorded hash); return its name. Rendering is deterministic, so another
    document can have the same bytes: the hash alone does not identify the file."""
    for path in sorted(root.rglob(f"{document_id}.*")):
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sha256:
            with path.open("ab") as file:
                file.write(b" ")
            return path.name
    raise FileNotFoundError(f"no file for document {document_id} with sha256 {sha256}")


# The same function, run inside the worker container (which owns the documents volume).
_DAMAGE_IN_CONTAINER = (
    "import hashlib, pathlib, sys\n"
    "for p in sorted(pathlib.Path(sys.argv[1]).rglob(sys.argv[2] + '.*')):\n"
    "    if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest() == sys.argv[3]:\n"
    "        p.open('ab').write(b' '); print(p.name); break\n"
    "else:\n"
    "    sys.exit('no file for that document with that hash')\n"
)


class ComposeEnv(Env):
    """The docker compose stack; the real worker runs in its own container."""

    def settle(self, done: Callable[[], bool], timeout: float = 30) -> bool:
        deadline = time.monotonic() + timeout
        while not done():
            if time.monotonic() > deadline:
                return False
            time.sleep(0.5)
        return True

    def _compose(self, *args: str) -> str:
        done = subprocess.run(["docker", "compose", *args], capture_output=True, text=True)
        if done.returncode != 0:
            raise RuntimeError(f"docker compose {' '.join(args)} failed: {done.stderr.strip()}")
        return done.stdout.strip()

    def stop_worker(self) -> None:
        self._compose("stop", "worker")

    def start_worker(self) -> None:
        self._compose("up", "-d", "--wait", "worker")

    def damage_document(self, document_id: str, sha256: str) -> str:
        return self._compose(
            "exec",
            "-T",
            "worker",
            "python",
            "-c",
            _DAMAGE_IN_CONTAINER,
            "/srv/var/documents",
            document_id,
            sha256,
        )


def new_trip(env: Env, name: str, members: dict[str, str]) -> tuple[str, int]:
    """ana creates a trip and adds `members` ({handle: role}). Returns (trip id, version)."""
    ana = env.login("ana")
    response = ana.post("/trips", json={"name": name, **TRIP})
    response.raise_for_status()
    trip = response.json()
    for handle, role in members.items():
        ana.put(f"/trips/{trip['id']}/members/{env.user_ids[handle]}", json={"role": role})
    return trip["id"], int(trip["version"])


def add_item(client: httpx.Client, trip_id: str, offer_id: str, version: int) -> tuple[str, int]:
    response = client.post(
        f"/trips/{trip_id}/itinerary/items",
        json={"offer_id": offer_id, "expected_version": version},
    )
    response.raise_for_status()
    body = response.json()
    return body["items"][-1]["id"], int(body["version"])


def book_reviewed(client: httpx.Client, trip_id: str, item_id: str) -> httpx.Response:
    """Review the current terms, then book exactly those."""
    review = client.get(f"/trips/{trip_id}/itinerary/items/{item_id}/booking-review").json()
    current = review["current"]
    return client.post(
        f"/trips/{trip_id}/itinerary/items/{item_id}/bookings",
        json={
            "expected_offer_revision": current["revision"],
            "expected_price": {"amount": current["price"]["amount"], "currency": "USD"},
        },
    )


Scenario = Callable[[Env, Report], None]


def main(title: str, scenario: Scenario) -> None:
    """Run one scenario against the compose stack (through nginx) and exit 1 on a mismatch."""
    api = os.environ.get("DEMO_API_URL", "http://localhost:8080/api")
    control_url = os.environ.get("DEMO_CONTROL_URL", "http://localhost:4010/_control")
    token = os.environ.get("DEMO_CONTROL_TOKEN", "control-demo-token")
    mcp = os.environ.get("DEMO_MCP_URL", "http://localhost:8000/mcp/")
    with httpx.Client(base_url=control_url, headers={"X-Control-Token": token}, timeout=30) as ctl:
        env = ComposeEnv(api, ctl, mcp)
        report = Report(title)
        try:
            scenario(env, report)
        finally:
            env.close()
            ctl.delete("/faults")
    print("\n" + report.summary())
    sys.exit(0 if report.ok else 1)
