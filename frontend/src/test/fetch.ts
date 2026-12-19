// Test helper: stub window.fetch with a table of "METHOD /path" handlers (no network).
import { vi } from "vitest";

export type Call = {
  method: string;
  path: string;
  query: URLSearchParams;
  body: unknown;
  headers: Headers;
};
type Handler = (call: Call) => Response | Promise<Response>;

export function json(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

export function apiError(status: number, code: string, message: string, extra: object = {}) {
  return json(status, { error: { code, message }, request_id: "req-1", ...extra });
}

/** Routes match on "METHOD /path" (query string ignored). A route is a handler, a Response, or
 * a plain value returned as a 200 JSON body. Unmatched requests fail the test loudly. */
export function mockFetch(routes: Record<string, Handler | object>) {
  const calls: Call[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(String(input), "http://localhost");
    const method = (init.method ?? "GET").toUpperCase();
    const body = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
    const headers = new Headers(init.headers);
    const call = { method, path: url.pathname, query: url.searchParams, body, headers };
    calls.push(call);
    const route = routes[`${method} ${url.pathname}`];
    if (route === undefined) throw new Error(`unexpected request ${method} ${url.pathname}`);
    if (typeof route === "function") return (route as Handler)(call);
    if (route instanceof Response) return route.clone(); // clone: a route may be hit twice
    return json(200, route);
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}
