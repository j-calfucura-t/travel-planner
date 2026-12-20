import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, json, mockFetch } from "../test/fetch";
import { renderWithQuery } from "../test/render";
import { TripsScreen } from "./TripsScreen";

const summary = {
  id: "t1",
  name: "Porto weekend",
  starts_on: "2027-03-01",
  ends_on: "2027-03-04",
  my_role: "viewer",
  version: 3,
};

async function fillValidTrip() {
  await userEvent.type(screen.getByLabelText("Trip name"), "Lisbon");
  await userEvent.type(screen.getByLabelText("Origin"), "Madrid");
  await userEvent.clear(screen.getByLabelText("Travelers"));
  await userEvent.type(screen.getByLabelText("Travelers"), "2");
  await userEvent.type(screen.getByLabelText("Budget (USD)"), "1500.50");
  await userEvent.type(screen.getByLabelText("Destination 1"), "Lisbon");
  await userEvent.type(screen.getByLabelText("Destination 1 from"), "2027-05-01");
  await userEvent.type(screen.getByLabelText("Destination 1 to"), "2027-05-05");
}

test("lists my trips with my role on each", async () => {
  mockFetch({ "GET /api/trips": [summary] });
  renderWithQuery(<TripsScreen onOpen={() => {}} />);

  const row = (await screen.findByText("Porto weekend")).closest("li")!;
  expect(within(row).getByText(/viewer/)).toBeTruthy();
  expect(within(row).getByText(/2027-03-01 → 2027-03-04/)).toBeTruthy();
});

test("creating a trip sends the budget as a decimal string and opens the new trip", async () => {
  const { calls } = mockFetch({
    "GET /api/trips": [],
    "POST /api/trips": json(201, { ...summary, id: "t9", name: "Lisbon" }),
  });
  const onOpen = vi.fn();
  renderWithQuery(<TripsScreen onOpen={onOpen} />);

  await fillValidTrip();
  await userEvent.click(screen.getByRole("button", { name: "Create trip" }));

  expect(calls.find((c) => c.method === "POST")!.body).toEqual({
    name: "Lisbon",
    origin: "Madrid",
    travelers: 2,
    budget: "1500.50",
    destinations: [{ name: "Lisbon", starts_on: "2027-05-01", ends_on: "2027-05-05" }],
  });
  expect(onOpen).toHaveBeenCalledWith("t9");
});

test("invalid input shows the server's field errors and never claims the trip was created", async () => {
  mockFetch({
    "GET /api/trips": [],
    "POST /api/trips": json(422, {
      error: {
        code: "VALIDATION_FAILED",
        message: "Some fields are invalid.",
        fields: [
          { loc: "budget", msg: "Budget must be positive" },
          { loc: "destinations.0.ends_on", msg: "Ends before it starts" },
        ],
      },
      request_id: "req-1",
    }),
  });
  const onOpen = vi.fn();
  renderWithQuery(<TripsScreen onOpen={onOpen} />);

  await fillValidTrip();
  await userEvent.click(screen.getByRole("button", { name: "Create trip" }));

  expect(await screen.findByText("Some fields are invalid.")).toBeTruthy();
  expect(screen.getByText("Budget must be positive")).toBeTruthy();
  expect(screen.getByText("Ends before it starts")).toBeTruthy();
  expect(screen.getByLabelText("Budget (USD)").getAttribute("aria-invalid")).toBe("true");
  expect(onOpen).not.toHaveBeenCalled();
  expect(screen.queryByText(/created/i)).toBeNull();
});

test("a destination-level date error is shown on the end date, the field it is about", async () => {
  mockFetch({
    "GET /api/trips": [],
    // The server checks the date order on the destination as a whole (loc "destinations.0").
    "POST /api/trips": json(422, {
      error: {
        code: "VALIDATION_FAILED",
        message: "Some fields are invalid.",
        fields: [{ loc: "destinations.0", msg: "The end date must be on or after the start date." }],
      },
      request_id: "req-1",
    }),
  });
  renderWithQuery(<TripsScreen onOpen={() => {}} />);

  await fillValidTrip();
  await userEvent.click(screen.getByRole("button", { name: "Create trip" }));

  await screen.findByText("The end date must be on or after the start date.");
  expect(screen.getByLabelText("Destination 1 to").getAttribute("aria-invalid")).toBe("true");
  expect(screen.getByLabelText("Destination 1 from").getAttribute("aria-invalid")).toBeNull();
});

test("a failed list says so instead of showing an empty list", async () => {
  mockFetch({ "GET /api/trips": apiError(503, "NOT_READY", "Database unreachable.") });
  renderWithQuery(<TripsScreen onOpen={() => {}} />);

  expect(await screen.findByText("Database unreachable.")).toBeTruthy();
  expect(screen.queryByText(/no trips yet/i)).toBeNull();
});
