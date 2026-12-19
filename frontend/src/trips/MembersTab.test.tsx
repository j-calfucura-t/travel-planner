import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Trip } from "../api/types";
import { apiError, json, mockFetch } from "../test/fetch";
import { renderWithQuery } from "../test/render";
import { MembersTab } from "./MembersTab";

const ana = { id: "u1", handle: "ana", display_name: "Ana" };
const ben = { id: "u2", handle: "ben", display_name: "Ben" };
const cleo = { id: "u3", handle: "cleo", display_name: "Cleo" };

function trip(myRole: string): Trip {
  return {
    id: "t1",
    name: "Porto",
    origin: "Madrid",
    travelers: 2,
    budget: "1000.00",
    currency: "USD",
    starts_on: "2027-03-01",
    ends_on: "2027-03-04",
    destinations: [],
    members: [
      { user: ana, role: "organizer" },
      { user: ben, role: "editor" },
    ],
    my_role: myRole,
    version: 1,
    created_at: "2027-01-01T00:00:00Z",
    updated_at: "2027-01-01T00:00:00Z",
  } as Trip;
}

test("the organizer changes a role, adds a member and removes one", async () => {
  const { calls } = mockFetch({
    "GET /api/auth/users": [ana, ben, cleo],
    "PUT /api/trips/t1/members/u2": json(200, trip("organizer")),
    "PUT /api/trips/t1/members/u3": json(200, trip("organizer")),
    "DELETE /api/trips/t1/members/u2": json(204, null),
  });
  renderWithQuery(<MembersTab trip={trip("organizer")} />);

  const benRow = screen.getByText("Ben").closest("li")!;
  await userEvent.selectOptions(within(benRow).getByLabelText("Role of Ben"), "viewer");
  await userEvent.selectOptions(await screen.findByLabelText("Add person"), "u3");
  await userEvent.selectOptions(screen.getByLabelText("New member role"), "editor");
  await userEvent.click(screen.getByRole("button", { name: "Add" }));
  await userEvent.click(within(benRow).getByRole("button", { name: "Remove Ben" }));

  const writes = calls.filter((c) => c.method !== "GET");
  expect(writes.map((c) => `${c.method} ${c.path}`)).toEqual([
    "PUT /api/trips/t1/members/u2",
    "PUT /api/trips/t1/members/u3",
    "DELETE /api/trips/t1/members/u2",
  ]);
  expect(writes[0]!.body).toEqual({ role: "viewer" });
  expect(writes[1]!.body).toEqual({ role: "editor" });
});

test("the organizer's own row cannot be changed", () => {
  mockFetch({ "GET /api/auth/users": [ana, ben] });
  renderWithQuery(<MembersTab trip={trip("organizer")} />);

  const anaRow = screen.getByText("Ana").closest("li")!;
  expect(within(anaRow).queryByRole("combobox")).toBeNull();
  expect(within(anaRow).queryByRole("button")).toBeNull();
});

test("editors and viewers see the members read-only", () => {
  mockFetch({});
  renderWithQuery(<MembersTab trip={trip("editor")} />);

  expect(screen.getByText("Ben").closest("li")!.textContent).toContain("editor");
  expect(screen.queryByRole("combobox")).toBeNull();
  expect(screen.queryByRole("button")).toBeNull();
});

test("a refused change shows the server's reason", async () => {
  mockFetch({
    "GET /api/auth/users": [ana, ben],
    "DELETE /api/trips/t1/members/u2": apiError(
      409,
      "CANNOT_CHANGE_ORGANIZER",
      "The organizer cannot be removed or given another role.",
    ),
  });
  renderWithQuery(<MembersTab trip={trip("organizer")} />);

  await userEvent.click(screen.getByRole("button", { name: "Remove Ben" }));

  expect(
    await screen.findByText("The organizer cannot be removed or given another role."),
  ).toBeTruthy();
});
