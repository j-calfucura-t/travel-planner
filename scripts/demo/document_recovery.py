"""demo-document-recovery: a document is ready only when its file is, and a damaged file is
never served (US-09, US-10).

With the worker stopped, a requested document stays `queued` and cannot be downloaded; asking
again returns the same document. When the worker comes back it is generated and the download
matches the recorded hash. If the stored file is then damaged on disk, the download is refused,
the document is marked `failed` with the reason, and asking again generates a new one.

A worker killed mid-generation is not part of this demo: the crash tests in
tests/documents/test_generation.py cover it (a crash before publishing leaves no ready
document; a crash after publishing but before the commit is not ready and is retried).
"""

import hashlib
from typing import Any

import httpx

from scripts.demo.harness import HOTEL, Env, Report, add_item, main, new_trip

TITLE = "Document recovery: ready only when the file is; a damaged file is never served"


def _code(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["code"])
    except (ValueError, KeyError, TypeError):
        return ""


def run(env: Env, report: Report) -> None:
    env.reset_provider()
    trip_id, version = new_trip(env, "Demo: document recovery", {"ben": "editor"})
    ben = env.login("ben")
    add_item(ben, trip_id, HOTEL, version)
    base = f"/trips/{trip_id}/documents"

    def document(document_id: str) -> dict[str, Any]:
        body: dict[str, Any] = ben.get(f"{base}/{document_id}").json()
        return body

    env.stop_worker()
    try:
        requested = ben.post(base)
        first = requested.json()
        report.step(
            "the worker is stopped; ben asks for the trip document",
            "202, queued",
            f"{requested.status_code}, {first.get('status')}",
            requested.status_code == 202 and first.get("status") == "queued",
        )
        doc_id = first["id"]

        moved = env.settle(lambda: document(doc_id)["status"] != "queued", timeout=5)
        waiting = document(doc_id)
        early = ben.get(f"{base}/{doc_id}/file")
        report.step(
            "a while later (up to 5 s), ben checks it and tries to download it",
            "still queued, 0 attempts, no download link; download 409 DOCUMENT_NOT_READY",
            f"{waiting['status']}, {waiting['attempts']} attempts, link "
            f"{waiting['download_url']}; download {early.status_code} {_code(early)}",
            not moved
            and waiting["status"] == "queued"
            and waiting["attempts"] == 0
            and waiting["download_url"] is None
            and early.status_code == 409
            and _code(early) == "DOCUMENT_NOT_READY",
        )

        again = ben.post(base)
        report.step(
            "ben asks again while it waits",
            "200 with the same document (not a second one)",
            f"{again.status_code}, {'same' if again.json().get('id') == doc_id else 'other'} "
            f"document, {len(ben.get(base).json())} document(s) listed",
            again.status_code == 200
            and again.json().get("id") == doc_id
            and len(ben.get(base).json()) == 1,
        )
    finally:
        env.start_worker()

    ready = env.settle(lambda: document(doc_id)["status"] in ("ready", "failed"))
    done = document(doc_id)
    report.step(
        "the worker comes back",
        "the same document becomes ready, with its hash and size",
        f"{done['status']} (settled: {ready}), sha256 {str(done['sha256'])[:12]}…, "
        f"{done['size_bytes']} bytes",
        done["status"] == "ready" and bool(done["sha256"]) and bool(done["size_bytes"]),
    )

    file = ben.get(f"{base}/{doc_id}/file")
    digest = hashlib.sha256(file.content).hexdigest()
    report.step(
        "ben downloads it",
        "200, the bytes hash to the recorded sha256",
        f"{file.status_code}, {len(file.content)} bytes, hash "
        f"{'matches' if digest == done['sha256'] else 'differs'}",
        file.status_code == 200
        and digest == done["sha256"]
        and len(file.content) == done["size_bytes"],
    )

    name = env.damage_document(doc_id, done["sha256"])
    report.note(f"disk fault: a byte was appended to {name} behind the app's back")
    damaged = ben.get(f"{base}/{doc_id}/file")
    after = document(doc_id)
    report.step(
        "ben downloads it again",
        "409 DOCUMENT_DAMAGED; the document is now failed with the reason, no download link",
        f"{damaged.status_code} {_code(damaged)}; {after['status']}, link "
        f"{after['download_url']}, error: {after['error']}",
        damaged.status_code == 409
        and _code(damaged) == "DOCUMENT_DAMAGED"
        and after["status"] == "failed"
        and after["download_url"] is None
        and bool(after["error"]),
    )

    regenerated = ben.post(base)
    new_id = regenerated.json().get("id")
    env.settle(lambda: document(new_id)["status"] in ("ready", "failed"))
    fresh = document(new_id)
    file = ben.get(f"{base}/{new_id}/file")
    listed = {d["id"]: d["status"] for d in ben.get(base).json()}
    report.step(
        "ben asks for the document again",
        "202 with a new document that becomes ready and downloads intact; the damaged one "
        "stays listed as failed",
        f"{regenerated.status_code}, {'new' if new_id != doc_id else 'same'} document "
        f"{fresh['status']}, download {file.status_code} hash "
        f"{'matches' if hashlib.sha256(file.content).hexdigest() == fresh['sha256'] else 'differs'}"
        f"; old one {listed.get(doc_id)}",
        regenerated.status_code == 202
        and new_id != doc_id
        and fresh["status"] == "ready"
        and file.status_code == 200
        and hashlib.sha256(file.content).hexdigest() == fresh["sha256"]
        and listed.get(doc_id) == "failed",
    )


if __name__ == "__main__":
    main(TITLE, run)
