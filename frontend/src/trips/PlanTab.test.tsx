import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, json, mockFetch } from "../test/fetch";
import { makeItem, makeItinerary, makeTrip } from "../test/fixtures";
import { renderWithQuery } from "../test/render";
import { PlanTab } from "./PlanTab";

const walk = makeItem("i1", "Old town walk");
const cruise = makeItem("i2", "River cruise", { price: { amount: "45.50", currency: "USD" } });
const ITINERARY = "GET /api/trips/t1/itinerary";

test("shows each item's schedule, cost and whether it is an estimate or confirmed", async () => {
  const booked = makeItem("i3", "Hotel", {
    category: "accommodation",
    booking: {
      attempt_id: "a1",
      status: "confirmed",
      active: true,
      booked_price: { amount: "300.00", currency: "USD" },
    },
  });
  const itinerary = makeItinerary([walk, booked], {
    issues: [
      { code: "QUOTE_EXPIRED", severity: "warning", message: "Old town walk: quote expired.", item_ids: ["i1"] },
    ],
  });
  itinerary.budget.lines[0]!.quote_expired = true;
  itinerary.budget.lines[1]!.bucket = "confirmed";
  itinerary.budget.lines[1]!.amount = "300.00";
  itinerary.budget.confirmed = "300.00";
  mockFetch({ [ITINERARY]: itinerary });
  renderWithQuery(<PlanTab trip={makeTrip()} />);

  const walkRow = (await screen.findByText("Old town walk")).closest("li")!;
  expect(walkRow.textContent).toContain("$120.00");
  expect(walkRow.textContent).toContain("estimate");
  expect(walkRow.textContent).toContain("quote expired");
  expect(walkRow.textContent).toContain("2027-03-02 10:00");
  const hotelRow = screen.getByText("Hotel").closest("li")!;
  expect(hotelRow.textContent).toContain("$300.00");
  expect(hotelRow.textContent).toContain("confirmed");
  expect(screen.getByText("Old town walk: quote expired.")).toBeTruthy();
  const budget = screen.getByRole("table", { name: "Budget" });
  expect(within(budget).getByText("Confirmed").closest("tr")!.textContent).toContain("$300.00");
  expect(within(budget).getByText("Budget").closest("tr")!.textContent).toContain("$2,000.00");
});

test("writes send the version the screen was showing", async () => {
  const { calls } = mockFetch({
    [ITINERARY]: makeItinerary([walk, cruise]),
    "PUT /api/trips/t1/itinerary/order": json(200, makeItinerary([cruise, walk], { version: 8 })),
    "DELETE /api/trips/t1/itinerary/items/i1": json(200, makeItinerary([cruise], { version: 9 })),
  });
  renderWithQuery(<PlanTab trip={makeTrip()} />);

  await userEvent.click(await screen.findByRole("button", { name: "Move Old town walk down" }));
  await screen.findByText("Saved (version 8).");
  await userEvent.click(screen.getByRole("button", { name: "Remove Old town walk" }));
  await screen.findByText("Saved (version 9).");

  const reorder = calls.find((c) => c.method === "PUT")!;
  expect(reorder.body).toEqual({ expected_version: 7, item_ids: ["i2", "i1"] });
  const remove = calls.find((c) => c.method === "DELETE")!;
  expect(remove.query.get("expected_version")).toBe("8");
});

test("a conflict is not reported as saved: it explains and shows the current plan", async () => {
  const theirs = makeItinerary([walk, makeItem("i9", "Wine tasting")], { version: 8 });
  mockFetch({
    [ITINERARY]: makeItinerary([walk, cruise]),
    "DELETE /api/trips/t1/itinerary/items/i2": json(409, {
      error: { code: "VERSION_CONFLICT", message: "Someone else saved a change first." },
      request_id: "r1",
      current: theirs,
    }),
  });
  renderWithQuery(<PlanTab trip={makeTrip()} />);

  await userEvent.click(await screen.findByRole("button", { name: "Remove River cruise" }));

  const banner = await screen.findByRole("alert");
  expect(banner.textContent).toContain("Not saved");
  expect(banner.textContent).toContain("Someone else saved a change first.");
  expect(banner.textContent).toContain("Remove River cruise");
  expect(banner.textContent).toContain("version 8");
  expect(await screen.findByText("Wine tasting")).toBeTruthy(); // the current plan, from the 409
  expect(screen.queryByText(/^Saved/)).toBeNull();
  expect(banner.textContent).toContain("Reapply your change if you still want it.");
});

test("removing an option with an active booking explains why it stays", async () => {
  mockFetch({
    [ITINERARY]: makeItinerary([walk]),
    "DELETE /api/trips/t1/itinerary/items/i1": apiError(
      409,
      "BOOKING_ACTIVE",
      "This option has a booking that is confirmed or still being resolved, so it cannot be removed.",
      { current: makeItinerary([walk]) },
    ),
  });
  renderWithQuery(<PlanTab trip={makeTrip()} />);

  await userEvent.click(await screen.findByRole("button", { name: "Remove Old town walk" }));

  const banner = await screen.findByRole("alert");
  expect(banner.textContent).toContain("cannot be removed");
  expect(banner.textContent).not.toMatch(/reapply/i); // retrying would be refused again
  expect(screen.getByText("Old town walk")).toBeTruthy();
});

test("an option with an active booking offers no Remove button", async () => {
  const booked = makeItem("i3", "Hotel", {
    booking: { attempt_id: "a1", status: "confirmed", active: true, booked_price: { amount: "300.00", currency: "USD" } },
  });
  const released = makeItem("i4", "Ferry", {
    booking: { attempt_id: "a2", status: "failed", active: false, booked_price: { amount: "80.00", currency: "USD" } },
  });
  mockFetch({ [ITINERARY]: makeItinerary([walk, booked, released]) });
  renderWithQuery(<PlanTab trip={makeTrip()} />);

  await screen.findByText("Hotel");
  expect(screen.queryByRole("button", { name: "Remove Hotel" })).toBeNull();
  expect(screen.getByText("Hotel").closest("li")!.textContent).toMatch(/booked items stay in the plan/i);
  expect(screen.getByRole("button", { name: "Remove Ferry" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Remove Old town walk" })).toBeTruthy();
});

test("editing the trip sends the trip version; a conflict shows the current values", async () => {
  const { calls } = mockFetch({
    [ITINERARY]: makeItinerary([]),
    "PATCH /api/trips/t1": json(409, {
      error: { code: "VERSION_CONFLICT", message: "Someone else saved a change first." },
      request_id: "r2",
      current: makeTrip({ budget: "2500.00", version: 8 }),
    }),
  });
  renderWithQuery(<PlanTab trip={makeTrip()} />);

  const budget = await screen.findByLabelText("Budget (USD)");
  await userEvent.clear(budget);
  await userEvent.type(budget, "1800.00");
  await userEvent.click(screen.getByRole("button", { name: "Save trip details" }));

  expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({
    expected_version: 7,
    name: "Porto",
    origin: "Madrid",
    travelers: 2,
    budget: "1800.00",
  });
  const banner = await screen.findByRole("alert");
  expect(banner.textContent).toContain("Not saved");
  expect(banner.textContent).toContain("budget is now $2,500.00");
});

test("viewers see the plan without edit controls", async () => {
  mockFetch({ [ITINERARY]: makeItinerary([walk, cruise]) });
  renderWithQuery(<PlanTab trip={makeTrip({ my_role: "viewer" })} />);

  await screen.findByText("Old town walk");
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.queryByLabelText("Budget (USD)")).toBeNull();
});
