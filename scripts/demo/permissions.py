"""demo-permissions: every role gets exactly its access, on every surface (US-02, US-12).

cai is a viewer: they can read the plan, list and download documents and ask the assistant,
but adding an item, booking and generating a document are refused with 403. dev is not a
member: the trip, its event stream, a document download and the assistant all answer 404,
exactly like a trip that does not exist. The MCP endpoint refuses a caller without a token.
"""

import httpx

from scripts.demo.harness import HOTEL, Env, Report, add_item, main, new_trip

TITLE = "Permissions: viewers read only; outsiders cannot tell the trip exists"
MISSING = "00000000-0000-0000-0000-000000000000"


def _code(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["code"])
    except (ValueError, KeyError, TypeError):
        return ""


def _seen(response: httpx.Response) -> str:
    return f"{response.status_code} {_code(response)}".rstrip()


def run(env: Env, report: Report) -> None:
    env.reset_provider()
    trip_id, version = new_trip(env, "Demo: permissions", {"ben": "editor", "cai": "viewer"})
    ana, ben, cai, dev = env.login("ana"), env.login("ben"), env.login("cai"), env.login("dev")
    item_id, version = add_item(ben, trip_id, HOTEL, version)
    requested = ben.post(f"/trips/{trip_id}/documents")
    requested.raise_for_status()
    document_id = requested.json()["id"]
    ready = env.settle(
        lambda: ana.get(f"/trips/{trip_id}/documents/{document_id}").json()["status"] == "ready"
    )
    report.note(f"setup: ben (editor) added the hotel and generated a document (ready: {ready})")
    base = f"/trips/{trip_id}"

    # The viewer reads everything...
    reads = {
        "trip": cai.get(base),
        "itinerary": cai.get(f"{base}/itinerary"),
        "bookings": cai.get(f"{base}/bookings"),
        "documents": cai.get(f"{base}/documents"),
        "download": cai.get(f"{base}/documents/{document_id}/file"),
    }
    report.step(
        "cai (viewer) reads the trip, plan, bookings and documents, and downloads the document",
        "200 for each",
        ", ".join(f"{name} {r.status_code}" for name, r in reads.items()),
        all(r.status_code == 200 for r in reads.values()),
    )

    asked = cai.post(
        f"{base}/assistant", json={"messages": [{"role": "user", "content": "What is booked?"}]}
    )
    # A 503 means the model itself was unavailable: authorization already let the viewer in.
    allowed = asked.status_code == 200 or (
        asked.status_code == 503 and _code(asked).startswith("ASSISTANT_")
    )
    report.step(
        "cai (viewer) asks the assistant about the trip",
        "let in: 200 (or 503 ASSISTANT_* if the model is down), never 403/404",
        _seen(asked),
        allowed,
    )

    # ...and changes nothing.
    writes = {
        "add item": cai.post(
            f"{base}/itinerary/items", json={"offer_id": HOTEL, "expected_version": version}
        ),
        "book": cai.post(
            f"{base}/itinerary/items/{item_id}/bookings",
            json={
                "expected_offer_revision": 1,
                "expected_price": {"amount": "1.00", "currency": "USD"},
            },
        ),
        "generate document": cai.post(f"{base}/documents"),
        "rename trip": cai.patch(base, json={"name": "mine", "expected_version": version}),
    }
    report.step(
        "cai (viewer) adds an item, books, generates a document and renames the trip",
        "403 FORBIDDEN for each",
        ", ".join(f"{name} {_seen(r)}" for name, r in writes.items()),
        all(r.status_code == 403 and _code(r) == "FORBIDDEN" for r in writes.values()),
    )
    after = ana.get(f"{base}/itinerary").json()
    documents = ana.get(f"{base}/documents").json()
    report.step(
        "ana checks the trip after the viewer's attempts",
        f"still version {version}, 1 item, 1 document, no provider booking",
        f"version {after['version']}, {len(after['items'])} item(s), {len(documents)} "
        f"document(s), {len(env.provider_bookings())} provider booking(s)",
        after["version"] == version
        and len(after["items"]) == 1
        and len(documents) == 1
        and not env.provider_bookings(),
    )

    # The outsider cannot tell the trip from one that does not exist.
    with dev.stream("GET", f"{base}/events") as stream:
        if stream.status_code == 200:
            events = "200 stream opened"  # a member's stream never ends: do not read it
        else:
            stream.read()
            events = _seen(stream)
    outsider = {
        "trip": _seen(dev.get(base)),
        "itinerary": _seen(dev.get(f"{base}/itinerary")),
        "events": events,
        "download": _seen(dev.get(f"{base}/documents/{document_id}/file")),
        "assistant": _seen(
            dev.post(
                f"{base}/assistant",
                json={"messages": [{"role": "user", "content": "What is booked?"}]},
            )
        ),
        "add item": _seen(
            dev.post(
                f"{base}/itinerary/items", json={"offer_id": HOTEL, "expected_version": version}
            )
        ),
    }
    report.step(
        "dev (not a member) opens the trip, plan, event stream, download, assistant; adds an item",
        "404 NOT_FOUND for each (no 403 that would confirm the trip exists)",
        ", ".join(f"{name} {seen}" for name, seen in outsider.items()),
        all(seen == "404 NOT_FOUND" for seen in outsider.values()),
    )
    missing = _seen(dev.get(f"/trips/{MISSING}"))
    report.step(
        "dev opens a trip id that does not exist",
        "the same answer as the real trip: 404 NOT_FOUND",
        missing,
        missing == outsider["trip"],
    )
    listed = [t["id"] for t in dev.get("/trips").json()]
    report.step(
        "dev lists their trips",
        "the demo trip is not listed",
        "listed" if trip_id in listed else "not listed",
        trip_id not in listed,
    )

    nobody = env.anonymous().get(base)
    report.step(
        "someone not logged in opens the trip", "401", _seen(nobody), nobody.status_code == 401
    )
    mcp = httpx.post(
        env.mcp_url,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={"Accept": "application/json, text/event-stream"},
        timeout=10,
    )
    report.step(
        "a caller without a token calls the MCP endpoint (tools/list)",
        "401",
        mcp.status_code,
        mcp.status_code == 401,
    )


if __name__ == "__main__":
    main(TITLE, run)
