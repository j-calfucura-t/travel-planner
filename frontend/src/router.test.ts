import { hrefFor, parseRoute } from "./router";

test("parses the screens from the hash", () => {
  expect(parseRoute("")).toEqual({ name: "trips" });
  expect(parseRoute("#/")).toEqual({ name: "trips" });
  expect(parseRoute("#/trips/abc")).toEqual({ name: "trip", tripId: "abc", tab: "plan" });
  expect(parseRoute("#/trips/abc/bookings")).toEqual({
    name: "trip",
    tripId: "abc",
    tab: "bookings",
  });
});

test("an unknown tab or path falls back instead of breaking", () => {
  expect(parseRoute("#/trips/abc/nope")).toEqual({ name: "trip", tripId: "abc", tab: "plan" });
  expect(parseRoute("#/elsewhere")).toEqual({ name: "trips" });
});

test("hrefFor round-trips", () => {
  const route = { name: "trip", tripId: "t1", tab: "documents" } as const;
  expect(parseRoute(hrefFor(route))).toEqual(route);
});
