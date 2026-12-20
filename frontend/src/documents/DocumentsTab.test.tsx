import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import openapi from "../api/openapi.json";
import type { TripDocument } from "../api/types";
import { json, mockFetch } from "../test/fetch";
import { makeTrip } from "../test/fixtures";
import { renderWithQuery } from "../test/render";
import { DOCUMENT_STATUS, DocumentsTab } from "./DocumentsTab";

const LIST = "GET /api/trips/t1/documents";
const REQUEST = "POST /api/trips/t1/documents";

function doc(id: string, status: TripDocument["status"], over: Partial<TripDocument> = {}): TripDocument {
  return {
    id,
    trip_id: "t1",
    status,
    trip_version: 7,
    as_of: "2027-01-10T09:00:00Z",
    requested_at: "2027-01-10T09:00:00Z",
    requested_by: "u1",
    attempts: status === "queued" ? 0 : 1,
    error: null,
    sha256: status === "ready" ? "ab".repeat(32) : null,
    size_bytes: status === "ready" ? 2048 : null,
    download_url: status === "ready" ? `/api/trips/t1/documents/${id}/file` : null,
    ...over,
  };
}

function card(id: string) {
  return document.querySelector(`[data-document="${id}"]`) as HTMLElement;
}

test("every document status the server can return has a label", () => {
  const statuses: string[] = openapi.components.schemas.DocumentOut.properties.status.enum;
  expect(Object.keys(DOCUMENT_STATUS).sort()).toEqual([...statuses].sort());
});

test("shows waiting, generating, ready and failed differently, with the point in time each represents", async () => {
  mockFetch({
    [LIST]: [
      doc("d1", "queued"),
      doc("d2", "running"),
      doc("d3", "ready"),
      doc("d4", "failed", { error: "Disk full", attempts: 3 }),
    ],
  });
  renderWithQuery(<DocumentsTab trip={makeTrip()} />);

  await screen.findAllByText(/trip version 7/);
  expect(card("d1").textContent).toMatch(/waiting/i);
  expect(card("d2").textContent).toMatch(/generating/i);
  expect(card("d3").textContent).toMatch(/ready/i);
  expect(card("d3").textContent).toContain("2027-01-10 09:00 (UTC)");
  expect(card("d4").textContent).toMatch(/failed/i);
  expect(card("d4").textContent).toContain("Disk full");
});

test("a download link exists only for a ready document", async () => {
  mockFetch({ [LIST]: [doc("d1", "queued"), doc("d2", "running"), doc("d3", "ready"), doc("d4", "failed")] });
  renderWithQuery(<DocumentsTab trip={makeTrip({ my_role: "viewer" })} />);

  await screen.findAllByText(/trip version 7/);
  for (const id of ["d1", "d2", "d4"]) expect(within(card(id)).queryByRole("link")).toBeNull();
  const link = within(card("d3")).getByRole("link", { name: /download/i });
  expect(link.getAttribute("href")).toBe("/api/trips/t1/documents/d3/file");
});

test("a retrying document says it is retrying and why", async () => {
  mockFetch({ [LIST]: [doc("d1", "queued", { attempts: 1, error: "Timed out writing" })] });
  renderWithQuery(<DocumentsTab trip={makeTrip()} />);

  await screen.findByText(/trip version 7/);
  expect(card("d1").textContent).toMatch(/retrying/i);
  expect(card("d1").textContent).toContain("Timed out writing");
});

test("requesting a document shows what the server queued", async () => {
  const { calls } = mockFetch({ [LIST]: [], [REQUEST]: json(202, doc("d9", "queued")) });
  renderWithQuery(<DocumentsTab trip={makeTrip()} />);

  await userEvent.click(await screen.findByRole("button", { name: "Generate a document" }));

  expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  expect((await screen.findByText(/Requested/)).textContent).toMatch(/waiting/i);
});

test("the request confirmation follows the document's live status, not the status at request time", async () => {
  let requested = false;
  mockFetch({
    [LIST]: () => json(200, requested ? [doc("d9", "ready")] : []),
    [REQUEST]: () => {
      requested = true;
      return json(202, doc("d9", "queued"));
    },
  });
  renderWithQuery(<DocumentsTab trip={makeTrip()} />);

  await userEvent.click(await screen.findByRole("button", { name: "Generate a document" }));

  await waitFor(() => expect(card("d9").textContent).toMatch(/ready/i));
  const confirmation = screen.getByText(/Requested/).textContent;
  expect(confirmation).not.toMatch(/waiting/i);
  expect(confirmation).toMatch(/ready/i);
});

test("a failed document offers to generate again", async () => {
  const { calls } = mockFetch({
    [LIST]: [doc("d4", "failed", { error: "Disk full" })],
    [REQUEST]: json(202, doc("d5", "queued")),
  });
  renderWithQuery(<DocumentsTab trip={makeTrip()} />);

  await userEvent.click(await within(await waitForCard("d4")).findByRole("button", { name: "Generate again" }));

  expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
});

test("viewers can download but not generate", async () => {
  mockFetch({ [LIST]: [doc("d3", "ready"), doc("d4", "failed")] });
  renderWithQuery(<DocumentsTab trip={makeTrip({ my_role: "viewer" })} />);

  await screen.findAllByText(/trip version 7/);
  expect(screen.queryByRole("button", { name: /generate/i })).toBeNull();
  expect(within(card("d3")).getByRole("link", { name: /download/i })).toBeTruthy();
});

async function waitForCard(id: string) {
  await screen.findAllByText(/trip version 7/);
  return card(id);
}
