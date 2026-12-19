// The only way the UI talks to the API: same-origin fetch with the session cookie, the CSRF
// header on mutations (ADR 0006), a timeout, and one error shape for every failure.

const CSRF_HEADER = "X-Requested-With";
const CSRF_VALUE = "travel-planner";
const DEFAULT_TIMEOUT_MS = 30_000;

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export class ApiError extends Error {
  constructor(
    readonly status: number, // 0 when there was no answer (network failure or timeout)
    readonly code: string,
    message: string,
    readonly requestId: string | null = null,
    readonly fields: { loc: string; msg: string }[] = [],
    readonly body: Record<string, unknown> = {}, // extra top-level details, e.g. current state
  ) {
    super(message);
  }

  /** Field errors by location ("budget", "destinations.0.starts_on"). */
  fieldErrors(): Record<string, string> {
    return Object.fromEntries(this.fields.map((f) => [f.loc, f.msg]));
  }
}

let onUnauthorized: () => void = () => {};

export function setUnauthorizedHandler(handler: () => void): void {
  onUnauthorized = handler;
}

export async function api<T>(
  method: Method,
  path: string,
  body?: unknown,
  { timeoutMs = DEFAULT_TIMEOUT_MS }: { timeoutMs?: number } = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET") headers[CSRF_HEADER] = CSRF_VALUE;
  if (body !== undefined) headers["Content-Type"] = "application/json";

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
      signal: controller.signal,
    });
  } catch (error) {
    // No answer: the request may or may not have reached the server. Never call it failed.
    const timedOut = error instanceof DOMException && error.name === "AbortError";
    throw new ApiError(
      0,
      timedOut ? "TIMEOUT" : "NETWORK",
      timedOut
        ? "No answer from the server in time. The operation may still have completed; check its status."
        : "Could not reach the server. If you were changing something, it may still have been applied; reload to check.",
    );
  } finally {
    clearTimeout(timer);
  }

  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => null);
  if (response.ok) return data as T;

  if (response.status === 401) onUnauthorized();
  throw toApiError(response.status, data);
}

function toApiError(status: number, data: unknown): ApiError {
  if (data && typeof data === "object" && "error" in data) {
    const { error, request_id, ...rest } = data as {
      error: { code: string; message: string; fields?: { loc: string; msg: string }[] };
      request_id?: string;
    };
    return new ApiError(status, error.code, error.message, request_id ?? null, error.fields, rest);
  }
  return new ApiError(status, `HTTP_${status}`, `The server answered ${status}. Try again shortly.`);
}
