// Response bodies shaped like the API's (typed against the generated schema).
import type { Itinerary, Item, SearchResponse, SearchResult, Trip } from "../api/types";

export function makeTrip(over: Partial<Trip> = {}): Trip {
  return {
    id: "t1",
    name: "Porto",
    origin: "Madrid",
    travelers: 2,
    budget: "2000.00",
    currency: "USD",
    starts_on: "2027-03-01",
    ends_on: "2027-03-04",
    destinations: [
      { position: 0, name: "Porto", starts_on: "2027-03-01", ends_on: "2027-03-04" },
    ],
    members: [],
    my_role: "editor",
    version: 7,
    created_at: "2027-01-01T00:00:00Z",
    updated_at: "2027-01-01T00:00:00Z",
    ...over,
  };
}

export function makeItem(id: string, title: string, over: Partial<Item> = {}): Item {
  return {
    id,
    title,
    position: 0,
    category: "activity",
    destination: "Porto",
    origin: null,
    starts_at: "2027-03-02T10:00:00+00:00",
    ends_at: "2027-03-02T12:00:00+00:00",
    price: { amount: "120.00", currency: "USD" },
    valid_until: "2027-02-01T00:00:00+00:00",
    available: true,
    restrictions: [],
    travelers: 2,
    offer_id: `off-${id}`,
    offer: {},
    provider_id: "act-lis",
    revision: "r1",
    added_at: "2027-01-02T00:00:00Z",
    added_by: "u1",
    booking: null,
    ...over,
  };
}

export function makeItinerary(items: Item[], over: Partial<Itinerary> = {}): Itinerary {
  return {
    trip_id: "t1",
    version: 7,
    items: items.map((item, position) => ({ ...item, position })),
    issues: [],
    rules: { OVERLAP: "Overlapping activities conflict." },
    budget: {
      currency: "USD",
      budget: "2000.00",
      confirmed: "0.00",
      at_risk: "0.00",
      estimate: "120.00",
      worst_case: "120.00",
      remaining_after_confirmed: "2000.00",
      remaining_worst_case: "1880.00",
      worst_case_percent_of_budget: "6.0",
      over_budget_confirmed: false,
      over_budget_worst_case: false,
      lines: items.map((i) => ({
        item_id: i.id,
        title: i.title,
        bucket: "estimate",
        amount: i.price.amount,
        quote_expired: false,
      })),
    },
    ...over,
  };
}

export function makeResult(offerId: string, title: string, over: Partial<SearchResult> = {}) {
  return {
    offer_id: offerId,
    title,
    rank: 1,
    category: "activity",
    description: "",
    destination: "Porto",
    origin: null,
    starts_at: "2027-03-02T10:00:00+00:00",
    ends_at: "2027-03-02T12:00:00+00:00",
    price: { amount: "80.00", currency: "USD" },
    valid_until: "2027-02-01T00:00:00+00:00",
    available: true,
    restrictions: ["Non-refundable"],
    travelers: 2,
    provider_id: "act-lis",
    revision: "r1",
    reasons: ["Fits the destination's dates.", "Within the remaining budget."],
    conflicts: [],
    fits_window: true,
    within_budget: true,
    ...over,
  } satisfies SearchResult;
}

export function makeSearch(over: Partial<SearchResponse> = {}): SearchResponse {
  return {
    status: "complete",
    query: {
      category: "activity",
      destination: "Porto",
      destination_position: 0,
      starts_on: "2027-03-01",
      ends_on: "2027-03-04",
      origin: null,
      travelers: 2,
    },
    results: [],
    warnings: [],
    failure: null,
    notice: "Prices are quotes, not bookings; they are checked again before booking.",
    searched_at: "2027-01-10T09:00:00Z",
    retrieved_at: "2027-01-10T09:00:01Z",
    quotes_valid_until: "2027-01-10T09:30:00Z",
    ...over,
  };
}
