import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { SearchResponse } from "../api/types";
import { apiError, json, mockFetch } from "../test/fetch";
import { makeItinerary, makeResult, makeSearch, makeTrip } from "../test/fixtures";
import { renderWithQuery } from "../test/render";
import { SearchTab } from "./SearchTab";

const SEARCH = "GET /api/trips/t1/search";
const ITINERARY = "GET /api/trips/t1/itinerary";

async function searchWith(response: SearchResponse, role = "editor") {
  const mock = mockFetch({ [SEARCH]: response, [ITINERARY]: makeItinerary([]) });
  renderWithQuery(<SearchTab trip={makeTrip({ my_role: role })} />);
  await userEvent.selectOptions(screen.getByLabelText("What"), "activity");
  await userEvent.selectOptions(screen.getByLabelText("Where"), "0");
  await userEvent.click(screen.getByRole("button", { name: "Search" }));
  return mock;
}

test("asks for the chosen category and destination position", async () => {
  const { calls } = await searchWith(makeSearch());
  await screen.findByText(/searched at/i);
  const search = calls.find((c) => c.path === "/api/trips/t1/search")!;
  expect(search.query.get("category")).toBe("activity");
  expect(search.query.get("destination")).toBe("0");
});

test("a complete search shows prices, schedule, availability, restrictions and why it ranks", async () => {
  await searchWith(makeSearch({ results: [makeResult("o1", "Tile workshop")] }));

  const row = (await screen.findByText("Tile workshop")).closest("li")!;
  expect(row.textContent).toContain("$80.00");
  expect(row.textContent).toContain("2027-03-02 10:00");
  expect(row.textContent).toContain("available");
  expect(row.textContent).toContain("Non-refundable");
  expect(row.textContent).toContain("Fits the destination's dates");
  expect(screen.getByRole("status").textContent).toMatch(/all suppliers answered/i);
});

test("ranking reasons read as sentences, without doubled punctuation", async () => {
  // The server writes each reason as a full sentence (app/search/ranking.py).
  const reasons = ["Fits Porto dates (2027-03-01 to 2027-03-05).", "Within the remaining budget (900.00 USD left)."];
  await searchWith(makeSearch({ results: [makeResult("o1", "Tile workshop", { reasons })] }));

  const row = (await screen.findByText("Tile workshop")).closest("li")!;
  expect(row.textContent).toContain(
    "Fits Porto dates (2027-03-01 to 2027-03-05). Within the remaining budget (900.00 USD left).",
  );
  expect(row.textContent).not.toContain(".;");
});

test("shows freshness: when it was searched and until when the quotes hold, not as bookings", async () => {
  await searchWith(makeSearch({ results: [makeResult("o1", "Tile workshop")] }));

  const freshness = await screen.findByText(/searched at/i);
  expect(freshness.textContent).toContain("2027-01-10 09:00 (UTC)");
  expect(freshness.textContent).toContain("2027-01-10 09:30 (UTC)");
  expect(screen.getByText(/quotes, not bookings/)).toBeTruthy();
});

test("partial results name the supplier that failed and still show the others", async () => {
  await searchWith(
    makeSearch({
      status: "partial",
      results: [makeResult("o1", "Tile workshop")],
      warnings: [{ code: "SUPPLIER_UNAVAILABLE", provider_id: "act-por", message: "Supplier act-por did not answer." }],
    }),
  );

  expect((await screen.findByRole("status")).textContent).toMatch(/partial/i);
  expect(screen.getByText(/act-por did not answer/)).toBeTruthy();
  expect(screen.getByText("Tile workshop")).toBeTruthy();
});

test("an empty search says nothing was found", async () => {
  await searchWith(makeSearch({ status: "empty" }));
  expect((await screen.findByRole("status")).textContent).toMatch(/no options/i);
});

test("a failed search says it failed and when to retry, not that nothing exists", async () => {
  await searchWith(
    makeSearch({
      status: "failed",
      searched_at: null,
      quotes_valid_until: null,
      failure: { code: "RATE_LIMITED", message: "The provider is rate limiting us.", retry_after: 20 },
    }),
  );

  const status = await screen.findByRole("status");
  expect(status.textContent).toMatch(/search failed/i);
  expect(status.textContent).toContain("The provider is rate limiting us.");
  expect(status.textContent).toContain("20 s");
  expect(status.textContent).not.toMatch(/no options/i);
});

test("adding a result sends the plan version and says it is an estimate", async () => {
  const { calls } = mockFetch({
    [SEARCH]: makeSearch({ results: [makeResult("o1", "Tile workshop")] }),
    [ITINERARY]: makeItinerary([]),
    "POST /api/trips/t1/itinerary/items": json(201, makeItinerary([], { version: 8 })),
  });
  renderWithQuery(<SearchTab trip={makeTrip()} />);
  await userEvent.selectOptions(screen.getByLabelText("What"), "activity");
  await userEvent.click(screen.getByRole("button", { name: "Search" }));
  await userEvent.click(await screen.findByRole("button", { name: "Add Tile workshop to the plan" }));

  expect(calls.find((c) => c.method === "POST")!.body).toEqual({
    offer_id: "o1",
    expected_version: 7,
  });
  expect((await screen.findByText(/Added to the plan/)).textContent).toMatch(/estimate/i);
});

test("an add the server refuses shows why and does not say added", async () => {
  mockFetch({
    [SEARCH]: makeSearch({ results: [makeResult("o1", "Tile workshop")] }),
    [ITINERARY]: makeItinerary([]),
    "POST /api/trips/t1/itinerary/items": apiError(409, "OFFER_UNAVAILABLE", "This option is no longer available."),
  });
  renderWithQuery(<SearchTab trip={makeTrip()} />);
  await userEvent.selectOptions(screen.getByLabelText("What"), "activity");
  await userEvent.click(screen.getByRole("button", { name: "Search" }));
  await userEvent.click(await screen.findByRole("button", { name: "Add Tile workshop to the plan" }));

  expect(await screen.findByText("This option is no longer available.")).toBeTruthy();
  expect(screen.queryByText(/Added to the plan/)).toBeNull();
});

test("viewers can search but not add", async () => {
  await searchWith(makeSearch({ results: [makeResult("o1", "Tile workshop")] }), "viewer");
  await screen.findByText("Tile workshop");
  expect(screen.queryByRole("button", { name: /Add .* to the plan/ })).toBeNull();
});
