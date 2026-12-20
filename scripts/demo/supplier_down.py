"""demo-supplier-down: a supplier failure is shown, never hidden as "no options" (US-03).

One supplier fails: the search is `partial`, a warning names that supplier, and the other
suppliers' results are still shown. A supplier too slow to answer is reported the same way.
When the whole provider is rate-limited or down, the search is `failed` with the reason (and
when to retry), not an empty list. Once the faults clear, the search is complete again.
"""

from typing import Any

import httpx

from scripts.demo.harness import Env, Report, main, new_trip

TITLE = "Supplier down: partial results name the failing supplier; a down provider says so"


def _search(client: httpx.Client, trip_id: str) -> dict[str, Any]:
    response = client.get(
        f"/trips/{trip_id}/search", params={"category": "accommodation", "destination": 0}
    )
    response.raise_for_status()  # search always answers 200; its status tells the outcome
    body: dict[str, Any] = response.json()
    return body


def _providers(body: dict[str, Any]) -> set[str]:
    return {r["provider_id"] for r in body["results"]}


def _warnings(body: dict[str, Any]) -> list[str]:
    return [f"{w['provider_id']} {w['code']}" for w in body["warnings"]]


def run(env: Env, report: Report) -> None:
    env.reset_provider()
    trip_id, _ = new_trip(env, "Demo: supplier down", {})
    ana = env.login("ana")

    baseline = _search(ana, trip_id)
    suppliers = sorted(_providers(baseline))
    report.step(
        "ana searches Lisbon hotels, all suppliers healthy",
        "complete, no warnings, results from at least two suppliers",
        f"{baseline['status']}, warnings {_warnings(baseline)}, {len(baseline['results'])} "
        f"results from {suppliers}",
        baseline["status"] == "complete" and not baseline["warnings"] and len(suppliers) >= 2,
    )
    if len(suppliers) < 2:
        return
    down, slow = suppliers[0], suppliers[1]
    others = set(suppliers) - {down}

    env.control.put(f"/suppliers/{down}", json={"mode": "fail"}).raise_for_status()
    partial = _search(ana, trip_id)
    report.step(
        f"supplier {down} fails; ana searches again",
        f"partial, warning '{down} PROVIDER_UNAVAILABLE', results from {sorted(others)} still "
        f"shown, none from {down}",
        f"{partial['status']}, warnings {_warnings(partial)}, results from "
        f"{sorted(_providers(partial))}",
        partial["status"] == "partial"
        and _warnings(partial) == [f"{down} PROVIDER_UNAVAILABLE"]
        and _providers(partial) == others,
    )

    env.control.put(f"/suppliers/{down}", json={"mode": "ok"}).raise_for_status()
    env.control.put(f"/suppliers/{slow}", json={"mode": "slow", "delayMs": 5000}).raise_for_status()
    timed_out = _search(ana, trip_id)
    report.step(
        f"supplier {slow} is too slow (5 s, past the provider's 2 s budget); ana searches",
        f"partial, warning '{slow} PROVIDER_TIMEOUT', the other suppliers' results shown",
        f"{timed_out['status']}, warnings {_warnings(timed_out)}, results from "
        f"{sorted(_providers(timed_out))}",
        timed_out["status"] == "partial"
        and _warnings(timed_out) == [f"{slow} PROVIDER_TIMEOUT"]
        and _providers(timed_out) == set(suppliers) - {slow},
    )
    env.control.delete("/faults").raise_for_status()

    env.control.put(
        "/operations/searchOffers", json={"mode": "rate_limit", "retryAfter": 7}
    ).raise_for_status()
    limited = _search(ana, trip_id)
    failure = limited["failure"] or {}
    report.step(
        "the provider rate-limits searches (429, Retry-After 7); ana searches",
        "failed, RATE_LIMITED, retry_after 7, no results (not 'no options found')",
        f"{limited['status']}, {failure.get('code')}, retry_after {failure.get('retry_after')}, "
        f"{len(limited['results'])} results",
        limited["status"] == "failed"
        and failure.get("code") == "RATE_LIMITED"
        and failure.get("retry_after") == 7
        and not limited["results"],
    )

    env.control.put("/operations/searchOffers", json={"mode": "unavailable"}).raise_for_status()
    unavailable = _search(ana, trip_id)
    failure = unavailable["failure"] or {}
    report.step(
        "the provider is down (503); ana searches",
        "failed, PROVIDER_UNAVAILABLE, no provider search time, no results",
        f"{unavailable['status']}, {failure.get('code')}, searched_at "
        f"{unavailable['searched_at']}, {len(unavailable['results'])} results",
        unavailable["status"] == "failed"
        and failure.get("code") == "PROVIDER_UNAVAILABLE"
        and unavailable["searched_at"] is None
        and not unavailable["results"],
    )

    env.control.delete("/faults").raise_for_status()
    recovered = _search(ana, trip_id)
    report.step(
        "the faults clear; ana searches again",
        f"complete, no warnings, results from all of {suppliers} again",
        f"{recovered['status']}, warnings {_warnings(recovered)}, results from "
        f"{sorted(_providers(recovered))}",
        recovered["status"] == "complete"
        and not recovered["warnings"]
        and sorted(_providers(recovered)) == suppliers,
    )


if __name__ == "__main__":
    main(TITLE, run)
