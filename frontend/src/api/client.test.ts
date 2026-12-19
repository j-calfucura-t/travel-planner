import { apiError, json, mockFetch } from "../test/fetch";
import { ApiError, api, setUnauthorizedHandler } from "./client";

afterEach(() => setUnauthorizedHandler(() => {}));

test("mutations send the CSRF header and same-origin credentials", async () => {
  const { calls, fetchMock } = mockFetch({ "POST /api/trips": json(201, { id: "t1" }) });

  await api("POST", "/api/trips", { name: "Porto" });

  expect(calls[0]!.headers.get("X-Requested-With")).toBe("travel-planner");
  expect(calls[0]!.headers.get("Content-Type")).toBe("application/json");
  expect(calls[0]!.body).toEqual({ name: "Porto" });
  expect(fetchMock.mock.calls[0]![1]!.credentials).toBe("same-origin");
});

test("errors keep status, code, message, field errors, request id and extra details", async () => {
  mockFetch({
    "PATCH /api/trips/t1": json(409, {
      error: { code: "VERSION_CONFLICT", message: "The trip changed." },
      request_id: "req-9",
      current: { version: 4 },
    }),
    "POST /api/trips": json(422, {
      error: {
        code: "VALIDATION_FAILED",
        message: "Some fields are invalid.",
        fields: [{ loc: "destinations.0.starts_on", msg: "Input should be a valid date" }],
      },
      request_id: "req-10",
    }),
  });

  const conflict = await api("PATCH", "/api/trips/t1", {}).catch((e: unknown) => e);
  expect(conflict).toBeInstanceOf(ApiError);
  expect(conflict).toMatchObject({
    status: 409,
    code: "VERSION_CONFLICT",
    message: "The trip changed.",
    requestId: "req-9",
    body: { current: { version: 4 } },
  });

  const invalid = (await api("POST", "/api/trips", {}).catch((e: unknown) => e)) as ApiError;
  expect(invalid.fieldErrors()).toEqual({
    "destinations.0.starts_on": "Input should be a valid date",
  });
});

test("a non-JSON error (e.g. the proxy's 502 page) still becomes an ApiError", async () => {
  mockFetch({ "GET /api/trips": () => new Response("<html>Bad Gateway</html>", { status: 502 }) });

  const error = await api("GET", "/api/trips").catch((e: unknown) => e);

  expect(error).toMatchObject({ status: 502, code: "HTTP_502" });
  expect((error as ApiError).message).toContain("502");
});

test("a network failure says the outcome is unknown, not that it failed", async () => {
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));

  const error = await api("POST", "/api/trips", {}).catch((e: unknown) => e);

  expect(error).toMatchObject({ status: 0, code: "NETWORK" });
  expect((error as ApiError).message).toMatch(/may still have (been applied|completed)/);
});

test("a request with no answer within the timeout is aborted as TIMEOUT", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      (_: unknown, init: RequestInit) =>
        new Promise((_resolve, reject) =>
          init.signal!.addEventListener("abort", () =>
            reject(new DOMException("aborted", "AbortError")),
          ),
        ),
    ),
  );

  const error = await api("GET", "/api/trips", undefined, { timeoutMs: 10 }).catch(
    (e: unknown) => e,
  );

  expect(error).toMatchObject({ status: 0, code: "TIMEOUT" });
});

test("401 calls the unauthorized handler (back to log in)", async () => {
  const onUnauthorized = vi.fn();
  setUnauthorizedHandler(onUnauthorized);
  mockFetch({ "GET /api/trips": apiError(401, "UNAUTHENTICATED", "Log in first.") });

  await expect(api("GET", "/api/trips")).rejects.toMatchObject({ status: 401 });
  expect(onUnauthorized).toHaveBeenCalledOnce();
});

test("204 resolves to undefined", async () => {
  mockFetch({ "DELETE /api/trips/t1/members/u2": json(204, null) });

  await expect(api("DELETE", "/api/trips/t1/members/u2")).resolves.toBeUndefined();
});
