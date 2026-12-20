"""US-01 trips persist with validated input; US-06 edits never silently overwrite each other."""

from collections import Counter
from typing import Any

import httpx
import pytest

from app.config import Settings as AppSettings
from tests.provider_mock.helpers import run_concurrently
from tests.support.app_server import CSRF, LiveServer, UserClientFactory
from tests.support.trips import create_trip, trip_body

pytestmark = pytest.mark.integration


def test_create_trip_records_destinations_dates_budget_travelers(
    as_user: UserClientFactory,
) -> None:
    trip = create_trip(as_user("ana"))

    assert trip["name"] == "Lisbon and Porto"
    assert trip["origin"] == "London"
    assert trip["travelers"] == 2
    assert trip["budget"] == "2500.00"
    assert trip["currency"] == "USD"
    assert (trip["starts_on"], trip["ends_on"]) == ("2030-06-10", "2030-06-16")
    assert [
        (d["position"], d["name"], d["starts_on"], d["ends_on"]) for d in trip["destinations"]
    ] == [
        (0, "Lisbon", "2030-06-10", "2030-06-13"),
        (1, "Porto", "2030-06-13", "2030-06-16"),
    ]
    assert trip["version"] == 1


def test_creator_is_organizer(as_user: UserClientFactory) -> None:
    trip = create_trip(as_user("ana"))
    assert trip["my_role"] == "organizer"
    assert [(m["user"]["handle"], m["role"]) for m in trip["members"]] == [("ana", "organizer")]


def test_trip_is_found_again_in_a_new_session(as_user: UserClientFactory) -> None:
    created = create_trip(as_user("ana"))

    later = as_user("ana")  # a new login, new cookie jar

    assert [t["id"] for t in later.get("/trips").json()] == [created["id"]]
    assert later.get(f"/trips/{created['id']}").json() == created


def test_trip_survives_app_restart(
    as_user: UserClientFactory, app_settings: AppSettings, user_ids: dict[str, str]
) -> None:
    created = create_trip(as_user("ana"))

    # A second app instance: new process state, new engine, same database.
    with (
        LiveServer(app_settings) as restarted,
        httpx.Client(base_url=f"{restarted.url}/api", headers=CSRF) as client,
    ):
        client.post("/auth/login", json={"user_id": user_ids["ana"]}).raise_for_status()
        reread = client.get(f"/trips/{created['id']}").json()

    assert reread == created


OVERLAPPING = [
    {"name": "Lisbon", "starts_on": "2030-06-10", "ends_on": "2030-06-14"},
    {"name": "Porto", "starts_on": "2030-06-13", "ends_on": "2030-06-16"},
]
BACKWARDS = [{"name": "Lisbon", "starts_on": "2030-06-13", "ends_on": "2030-06-10"}]


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"destinations": []}, "destinations"),
        ({"destinations": BACKWARDS}, "destinations"),
        ({"destinations": OVERLAPPING}, "destinations"),
        ({"budget": "12.345"}, "budget"),
        ({"budget": "-1.00"}, "budget"),
        ({"budget": 1500}, "budget"),
        ({"travelers": 0}, "travelers"),
        ({"travelers": 21}, "travelers"),
        ({"travelers": "2"}, "travelers"),
        ({"name": "   "}, "name"),
        ({"origin": ""}, "origin"),
        ({"surprise": True}, "surprise"),
    ],
)
def test_invalid_input_returns_actionable_422_and_saves_nothing(
    as_user: UserClientFactory, overrides: dict[str, Any], field: str
) -> None:
    client = as_user("ana")

    response = client.post("/trips", json=trip_body(**overrides))

    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_FAILED"
    assert any(f["loc"].startswith(field) for f in error["fields"]), error["fields"]
    assert all(f["msg"] for f in error["fields"])
    assert client.get("/trips").json() == []


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"budget": "-5"}, "amount in USD with two decimals"),
        ({"budget": "2500"}, "amount in USD with two decimals"),
        (
            {
                "destinations": [
                    {"name": "Lisbon", "starts_on": "2030-06-13", "ends_on": "2030-06-10"}
                ]
            },
            "end date must be on or after the start date",
        ),
    ],
    ids=["negative budget", "budget without cents", "dates reversed"],
)
def test_validation_messages_are_plain_language(
    as_user: UserClientFactory, overrides: dict[str, Any], expected: str
) -> None:
    """US-01: feedback a user can act on, not validator internals (regexes, "Value error,")."""
    response = as_user("ana").post("/trips", json=trip_body(**overrides))

    assert response.status_code == 422, response.text
    messages = [f["msg"] for f in response.json()["error"]["fields"]]
    assert any(expected in m for m in messages), messages
    assert not any("pattern" in m or "^" in m or "Value error" in m for m in messages), messages


def test_list_shows_only_my_trips(as_user: UserClientFactory) -> None:
    anas = create_trip(as_user("ana"), name="Ana's trip")
    bens = create_trip(as_user("ben"), name="Ben's trip")

    assert [(t["id"], t["my_role"]) for t in as_user("ana").get("/trips").json()] == [
        (anas["id"], "organizer")
    ]
    assert [t["id"] for t in as_user("ben").get("/trips").json()] == [bens["id"]]
    assert as_user("dev").get("/trips").json() == []


def test_update_trip_bumps_version(as_user: UserClientFactory) -> None:
    ana = as_user("ana")
    trip = create_trip(ana)

    response = ana.patch(f"/trips/{trip['id']}", json={"expected_version": 1, "budget": "3000.00"})

    assert response.status_code == 200, response.text
    assert response.json()["budget"] == "3000.00"
    assert response.json()["version"] == 2


def test_update_replaces_destinations(as_user: UserClientFactory) -> None:
    ana = as_user("ana")
    trip = create_trip(ana)
    lisbon_only = [{"name": "Lisbon", "starts_on": "2030-06-10", "ends_on": "2030-06-14"}]

    updated = ana.patch(
        f"/trips/{trip['id']}", json={"expected_version": 1, "destinations": lisbon_only}
    ).json()

    assert [d["name"] for d in updated["destinations"]] == ["Lisbon"]
    assert updated["ends_on"] == "2030-06-14"


def test_update_requires_expected_version(as_user: UserClientFactory) -> None:
    ana = as_user("ana")
    trip = create_trip(ana)

    response = ana.patch(f"/trips/{trip['id']}", json={"name": "No version"})

    assert response.status_code == 422
    assert [f["loc"] for f in response.json()["error"]["fields"]] == ["expected_version"]


def test_stale_version_returns_409_with_current_state(as_user: UserClientFactory) -> None:
    ana = as_user("ana")
    trip = create_trip(ana)
    ana.patch(f"/trips/{trip['id']}", json={"expected_version": 1, "name": "First"})

    stale = ana.patch(f"/trips/{trip['id']}", json={"expected_version": 1, "name": "Second"})

    assert stale.status_code == 409
    body = stale.json()
    assert body["error"]["code"] == "VERSION_CONFLICT"
    assert body["current"]["version"] == 2
    assert body["current"]["name"] == "First"
    assert ana.get(f"/trips/{trip['id']}").json()["name"] == "First"


def test_concurrent_trip_updates_one_wins(as_user: UserClientFactory) -> None:
    trip = create_trip(as_user("ana"))
    clients = [as_user("ana") for _ in range(10)]

    responses = run_concurrently(
        10,
        lambda i: clients[i].patch(
            f"/trips/{trip['id']}", json={"expected_version": 1, "name": f"Name {i}"}
        ),
    )

    assert Counter(r.status_code for r in responses) == {200: 1, 409: 9}
    winner = next(r.json() for r in responses if r.status_code == 200)
    final = clients[0].get(f"/trips/{trip['id']}").json()
    assert final["version"] == 2
    assert final["name"] == winner["name"]
