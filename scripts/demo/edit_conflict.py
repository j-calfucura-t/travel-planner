"""demo-edit-conflict: concurrent edits never silently discard a saved change (US-06).

ana and ben open the same version of the plan. ben saves first. ana's save, still based on the
old version, is refused with 409 and the current state, so she sees ben's change and reapplies
hers. Both changes survive; the version moves exactly once per saved change.
"""

from scripts.demo.harness import HOTEL, Env, Report, main, new_trip

TITLE = "Edit conflict: a stale save is refused with the current state; nothing is lost"
TRAM = "act-lis-tram-p2"


def run(env: Env, report: Report) -> None:
    env.reset_provider()
    trip_id, _ = new_trip(env, "Demo: edit conflict", {"ben": "editor"})
    ana, ben = env.login("ana"), env.login("ben")
    seen_by_ana = ana.get(f"/trips/{trip_id}/itinerary").json()["version"]
    seen_by_ben = ben.get(f"/trips/{trip_id}/itinerary").json()["version"]
    report.step(
        "ana (organizer) and ben (editor) open the plan",
        "both see the same version",
        f"ana v{seen_by_ana}, ben v{seen_by_ben}",
        seen_by_ana == seen_by_ben,
    )
    base = seen_by_ana

    saved = ben.post(
        f"/trips/{trip_id}/itinerary/items", json={"offer_id": HOTEL, "expected_version": base}
    )
    report.step(
        f"ben adds the hotel (expected_version {base})",
        f"201, version {base + 1}",
        f"{saved.status_code}, version {saved.json().get('version')}",
        saved.status_code == 201 and saved.json().get("version") == base + 1,
    )

    stale = ana.post(
        f"/trips/{trip_id}/itinerary/items", json={"offer_id": TRAM, "expected_version": base}
    )
    body = stale.json()
    current = body.get("current", {})
    titles = [i["title"] for i in current.get("items", [])]
    report.step(
        f"ana adds the tram tour, still based on version {base}",
        f"409 VERSION_CONFLICT with the current plan (version {base + 1}, ben's hotel in it)",
        f"{stale.status_code} {body.get('error', {}).get('code')}, current version "
        f"{current.get('version')}, items {titles}",
        stale.status_code == 409
        and body.get("error", {}).get("code") == "VERSION_CONFLICT"
        and current.get("version") == base + 1
        and len(titles) == 1,
    )
    report.note(f"the message ana sees: {body.get('error', {}).get('message')}")

    plan = ben.get(f"/trips/{trip_id}/itinerary").json()
    report.step(
        "the refused save changed nothing",
        f"version {base + 1}, only ben's hotel",
        f"version {plan['version']}, {len(plan['items'])} item(s)",
        plan["version"] == base + 1 and len(plan["items"]) == 1,
    )

    retry = ana.post(
        f"/trips/{trip_id}/itinerary/items",
        json={"offer_id": TRAM, "expected_version": current.get("version")},
    )
    report.step(
        f"ana reapplies her change on version {base + 1}",
        f"201, version {base + 2}",
        f"{retry.status_code}, version {retry.json().get('version')}",
        retry.status_code == 201 and retry.json().get("version") == base + 2,
    )
    plan = ben.get(f"/trips/{trip_id}/itinerary").json()
    report.step(
        "the plan both now see",
        f"both changes kept: 2 items, version {base + 2}",
        f"{len(plan['items'])} item(s): {[i['title'] for i in plan['items']]}, "
        f"version {plan['version']}",
        len(plan["items"]) == 2 and plan["version"] == base + 2,
    )

    trip = ana.patch(f"/trips/{trip_id}", json={"expected_version": base, "budget": "3000.00"})
    tbody = trip.json()
    report.step(
        f"ana edits the budget from a stale screen (version {base})",
        f"409 with the current trip (version {base + 2}, budget unchanged at 2500.00)",
        f"{trip.status_code}, current version {tbody.get('current', {}).get('version')}, "
        f"budget {tbody.get('current', {}).get('budget')}",
        trip.status_code == 409
        and tbody.get("current", {}).get("version") == base + 2
        and tbody.get("current", {}).get("budget") == "2500.00",
    )


if __name__ == "__main__":
    main(TITLE, run)
