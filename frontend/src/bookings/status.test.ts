import openapi from "../api/openapi.json";
import { BOOKING_STATUS, statusView } from "./status";

// Read from the app's OpenAPI snapshot, so a status added on the server fails this test.
const serverStatuses: string[] = openapi.components.schemas.AttemptOut.properties.status.enum;

test("every booking status the server can return has a display", () => {
  expect(Object.keys(BOOKING_STATUS).sort()).toEqual([...serverStatuses].sort());
});

test("only confirmed looks successful", () => {
  const successful = serverStatuses.filter((s) => statusView(s).tone === "success");
  expect(successful).toEqual(["confirmed"]);
});

test("unknown and unresolved say the outcome is unknown, never booked or failed", () => {
  for (const status of ["unknown", "unresolved"]) {
    const view = statusView(status);
    expect(view.tone).toBe("uncertain");
    expect(view.label).toMatch(/unknown|unresolved/i);
    expect(view.label).not.toMatch(/booked|failed/i);
  }
});

test("in-progress states are not shown as booked", () => {
  for (const status of ["requesting", "pending", "not_accepted"]) {
    expect(statusView(status).tone).toBe("progress");
  }
});

test("every 'nothing was booked' outcome is a failure, distinct from unknown", () => {
  for (const status of ["failed", "rejected_changed", "rejected_unavailable", "failed_request"]) {
    expect(statusView(status).tone).toBe("failed");
    expect(statusView(status).label).toMatch(/not booked/i);
  }
});

test("a status the UI does not know is shown as uncertain, not hidden or successful", () => {
  expect(statusView("something_new")).toEqual({
    label: "Status: something_new",
    tone: "uncertain",
    checkable: true,
  });
});
