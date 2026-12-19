import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Attempt, Review } from "../api/types";
import { apiError, json, mockFetch } from "../test/fetch";
import { makeItem, makeItinerary, makeTrip } from "../test/fixtures";
import { renderWithQuery } from "../test/render";
import { BookingsTab } from "./BookingsTab";

const ITINERARY = "GET /api/trips/t1/itinerary";
const BOOKINGS = "GET /api/trips/t1/bookings";
const REVIEW = "GET /api/trips/t1/itinerary/items/i1/booking-review";
const BOOK = "POST /api/trips/t1/itinerary/items/i1/bookings";
const walk = makeItem("i1", "Old town walk");

function review(over: Partial<Review> = {}): Review {
  return {
    item_id: "i1",
    offer_id: "off-i1",
    quoted: { revision: "r1", price: { amount: "120.00", currency: "USD" }, valid_until: "2027-02-01T00:00:00Z" },
    current: {
      revision: "r1",
      price: { amount: "120.00", currency: "USD" },
      valid_until: "2027-02-01T00:00:00Z",
      available: true,
      starts_at: "2027-03-02T10:00:00+00:00",
      ends_at: "2027-03-02T12:00:00+00:00",
      travelers: 2,
    },
    changes: [],
    needs_confirmation: false,
    travelers_match: true,
    bookable: true,
    active_attempt: null,
    ...over,
  };
}

function attempt(status: Attempt["status"], over: Partial<Attempt> = {}): Attempt {
  return {
    id: "a1",
    trip_id: "t1",
    item_id: "i1",
    item_title: "Old town walk",
    offer_id: "off-i1",
    client_reference: "tp-a1",
    status,
    meaning: `meaning of ${status}`,
    next_steps: [`next step for ${status}`],
    active: !["failed", "rejected_changed", "rejected_unavailable", "failed_request"].includes(status),
    expected_revision: "r1",
    expected_price: { amount: "120.00", currency: "USD" },
    booked_price: { amount: "120.00", currency: "USD" },
    accepted_offer: null,
    provider_booking_id: status === "confirmed" ? "PB-1" : null,
    failure: null,
    requested_by: "u1",
    created_at: "2027-01-10T09:00:00Z",
    updated_at: "2027-01-10T09:00:00Z",
    events: [],
    ...over,
  };
}

function setup(routes: Record<string, object>, role = "editor") {
  const mock = mockFetch({ [ITINERARY]: makeItinerary([walk]), [BOOKINGS]: [], ...routes });
  renderWithQuery(<BookingsTab trip={makeTrip({ my_role: role })} />);
  return mock;
}

async function openReview() {
  await userEvent.click(await screen.findByRole("button", { name: "Review terms for Old town walk" }));
}

test("booking needs an explicit action after reviewing current terms, and sends exactly those terms", async () => {
  const { calls } = setup({ [REVIEW]: review(), [BOOK]: json(201, attempt("confirmed")) });

  await openReview();
  const panel = await screen.findByRole("region", { name: "Review Old town walk" });
  expect(panel.textContent).toContain("$120.00");
  expect(calls.some((c) => c.method === "POST")).toBe(false); // reviewing books nothing
  await userEvent.click(within(panel).getByRole("button", { name: "Book at $120.00" }));

  expect(calls.find((c) => c.method === "POST")!.body).toEqual({
    expected_offer_revision: "r1",
    expected_price: { amount: "120.00", currency: "USD" },
  });
  const result = await screen.findByRole("region", { name: "Booking for Old town walk" });
  expect(result.textContent).toContain("Booked");
  expect(result.textContent).toContain("meaning of confirmed");
});

test("a changed price must be confirmed before booking, and the new terms are what is sent", async () => {
  const { calls } = setup({
    [REVIEW]: review({
      changes: ["price"],
      needs_confirmation: true,
      current: { ...review().current, revision: "r2", price: { amount: "150.00", currency: "USD" } },
    }),
    [BOOK]: json(201, attempt("pending")),
  });

  await openReview();
  const panel = await screen.findByRole("region", { name: "Review Old town walk" });
  expect(panel.textContent).toContain("price changed");
  expect(panel.textContent).toContain("$120.00");
  expect(panel.textContent).toContain("$150.00");
  const book = within(panel).getByRole("button", { name: "Book at $150.00" });
  expect((book as HTMLButtonElement).disabled).toBe(true);
  await userEvent.click(within(panel).getByLabelText(/I accept the new terms/));
  await userEvent.click(book);

  expect(calls.find((c) => c.method === "POST")!.body).toEqual({
    expected_offer_revision: "r2",
    expected_price: { amount: "150.00", currency: "USD" },
  });
});

test("an unavailable option cannot be booked", async () => {
  const { calls } = setup({
    [REVIEW]: review({
      changes: ["availability"],
      needs_confirmation: true,
      bookable: false,
      current: { ...review().current, available: false },
    }),
  });

  await openReview();
  const panel = await screen.findByRole("region", { name: "Review Old town walk" });
  expect(panel.textContent).toMatch(/no longer available/i);
  expect(within(panel).queryByRole("button", { name: /^Book/ })).toBeNull();
  expect(calls.some((c) => c.method === "POST")).toBe(false);
});

test("the book button is disabled while the request is in flight (one request)", async () => {
  let answer: (r: Response) => void = () => {};
  const { calls } = setup({
    [REVIEW]: review(),
    [BOOK]: () => new Promise<Response>((resolve) => (answer = resolve)),
  });

  await openReview();
  const book = await screen.findByRole("button", { name: "Book at $120.00" });
  await userEvent.click(book);
  await userEvent.click(book);

  expect((book as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByText(/Booking… waiting for the provider/)).toBeTruthy();
  expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  answer(json(201, attempt("pending")));
  expect(await screen.findByRole("region", { name: "Booking for Old town walk" })).toBeTruthy();
});

test("no answer to the booking request is shown as unknown and rechecked, never as failed", async () => {
  let bookingsCalls = 0;
  setup({
    [REVIEW]: review(),
    [BOOK]: () => Promise.reject(new TypeError("Failed to fetch")),
    [BOOKINGS]: () => {
      bookingsCalls += 1;
      return json(200, []);
    },
  });

  await openReview();
  const before = bookingsCalls;
  await userEvent.click(await screen.findByRole("button", { name: "Book at $120.00" }));

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toMatch(/outcome is unknown/i);
  expect(alert.textContent).not.toMatch(/failed|not booked/i);
  expect(bookingsCalls).toBeGreaterThan(before); // refetched to find out what happened
});

test("each attempt shows its own status, meaning and next steps; uncertain ones can be checked again", async () => {
  const { calls } = setup({
    [BOOKINGS]: [
      attempt("unknown", { id: "a1" }),
      attempt("confirmed", { id: "a2", item_id: "i2", item_title: "Hotel" }),
      attempt("rejected_unavailable", { id: "a3", item_id: "i3", item_title: "Cruise" }),
    ],
    "POST /api/trips/t1/bookings/a1/check": json(200, attempt("confirmed", { id: "a1" })),
  });

  const unknown = (await screen.findByText("Old town walk", { selector: "h4" })).closest("article")!;
  expect(unknown.textContent).toMatch(/outcome unknown/i);
  expect(unknown.textContent).toContain("meaning of unknown");
  expect(unknown.textContent).toContain("next step for unknown");
  const hotel = screen.getByText("Hotel", { selector: "h4" }).closest("article")!;
  expect(hotel.textContent).toContain("Booked");
  expect(hotel.textContent).toContain("PB-1");
  const cruise = screen.getByText("Cruise", { selector: "h4" }).closest("article")!;
  expect(cruise.textContent).toMatch(/not booked/i);
  expect(within(cruise).queryByRole("button", { name: /check again/i })).toBeNull();

  await userEvent.click(within(unknown).getByRole("button", { name: "Check again" }));

  expect(calls.some((c) => c.method === "POST" && c.path === "/api/trips/t1/bookings/a1/check")).toBe(true);
  expect(await within(unknown).findByText("Booked")).toBeTruthy();
});

test("a refused request shows the server's reason", async () => {
  setup({
    [REVIEW]: review(),
    [BOOK]: apiError(422, "TRAVELERS_MISMATCH", "This option is for 3 travelers; the trip has 2."),
  });

  await openReview();
  await userEvent.click(await screen.findByRole("button", { name: "Book at $120.00" }));

  expect(await screen.findByText("This option is for 3 travelers; the trip has 2.")).toBeTruthy();
});

test("viewers see bookings but cannot review or book", async () => {
  setup({ [BOOKINGS]: [attempt("pending")] }, "viewer");

  await screen.findByText("Old town walk", { selector: "h4" });
  expect(screen.queryByRole("button", { name: /Review terms/ })).toBeNull();
  expect(screen.queryByRole("button", { name: /Check again/ })).toBeNull();
});
