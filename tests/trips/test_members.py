"""US-02 organizers share a trip with editors and viewers; access follows membership."""

import uuid

import pytest

from tests.support.app_server import UserClientFactory
from tests.support.trips import add_member, create_trip

pytestmark = pytest.mark.integration


def test_organizer_adds_editor_and_viewer(
    as_user: UserClientFactory, user_ids: dict[str, str]
) -> None:
    ana = as_user("ana")
    trip = create_trip(ana)

    add_member(ana, trip["id"], user_ids["ben"], "editor")
    add_member(ana, trip["id"], user_ids["cai"], "viewer")

    members = {
        m["user"]["handle"]: m["role"] for m in ana.get(f"/trips/{trip['id']}").json()["members"]
    }
    assert members == {"ana": "organizer", "ben": "editor", "cai": "viewer"}
    assert as_user("ben").get(f"/trips/{trip['id']}").json()["my_role"] == "editor"
    assert as_user("cai").get(f"/trips/{trip['id']}").json()["my_role"] == "viewer"


def test_change_role(as_user: UserClientFactory, user_ids: dict[str, str]) -> None:
    ana = as_user("ana")
    trip = create_trip(ana)
    add_member(ana, trip["id"], user_ids["ben"], "editor")

    add_member(ana, trip["id"], user_ids["ben"], "viewer")

    assert as_user("ben").get(f"/trips/{trip['id']}").json()["my_role"] == "viewer"


def test_removed_member_loses_access_on_next_request(
    as_user: UserClientFactory, user_ids: dict[str, str]
) -> None:
    ana = as_user("ana")
    trip = create_trip(ana)
    add_member(ana, trip["id"], user_ids["cai"], "viewer")
    cai = as_user("cai")
    assert cai.get(f"/trips/{trip['id']}").status_code == 200

    assert ana.delete(f"/trips/{trip['id']}/members/{user_ids['cai']}").status_code == 204

    assert cai.get(f"/trips/{trip['id']}").status_code == 404
    assert cai.get("/trips").json() == []


def test_cannot_remove_or_demote_organizer(
    as_user: UserClientFactory, user_ids: dict[str, str]
) -> None:
    ana = as_user("ana")
    trip = create_trip(ana)

    demote = ana.put(f"/trips/{trip['id']}/members/{user_ids['ana']}", json={"role": "viewer"})
    remove = ana.delete(f"/trips/{trip['id']}/members/{user_ids['ana']}")

    assert demote.status_code == 409
    assert demote.json()["error"]["code"] == "CANNOT_CHANGE_ORGANIZER"
    assert remove.status_code == 409
    assert ana.get(f"/trips/{trip['id']}").json()["my_role"] == "organizer"


def test_role_must_be_editor_or_viewer(
    as_user: UserClientFactory, user_ids: dict[str, str]
) -> None:
    ana = as_user("ana")
    trip = create_trip(ana)

    response = ana.put(f"/trips/{trip['id']}/members/{user_ids['ben']}", json={"role": "organizer"})

    assert response.status_code == 422


def test_unknown_user_returns_404(as_user: UserClientFactory) -> None:
    ana = as_user("ana")
    trip = create_trip(ana)

    response = ana.put(f"/trips/{trip['id']}/members/{uuid.uuid4()}", json={"role": "viewer"})

    assert response.status_code == 404


def test_only_the_organizer_manages_members(
    as_user: UserClientFactory, user_ids: dict[str, str]
) -> None:
    ana = as_user("ana")
    trip = create_trip(ana)
    add_member(ana, trip["id"], user_ids["ben"], "editor")
    add_member(ana, trip["id"], user_ids["cai"], "viewer")
    path = f"/trips/{trip['id']}/members/{user_ids['dev']}"

    assert as_user("ben").put(path, json={"role": "viewer"}).status_code == 403
    assert as_user("cai").put(path, json={"role": "viewer"}).status_code == 403
    assert as_user("dev").put(path, json={"role": "viewer"}).status_code == 404


def test_member_changes_do_not_bump_trip_version(
    as_user: UserClientFactory, user_ids: dict[str, str]
) -> None:
    ana = as_user("ana")
    trip = create_trip(ana)

    add_member(ana, trip["id"], user_ids["ben"], "editor")

    assert ana.get(f"/trips/{trip['id']}").json()["version"] == 1
