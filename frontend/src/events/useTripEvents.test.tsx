import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";

import { LiveStatus, useTripEvents } from "./useTripEvents";

/** A stand-in for the browser's EventSource that the test drives by hand. */
class FakeEventSource {
  static instances: FakeEventSource[] = [];
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  readyState = 0;
  closed = false;
  private listeners = new Map<string, ((e: MessageEvent) => void)[]>();
  constructor(readonly url: string) {
    FakeEventSource.instances.push(this);
  }
  addEventListener(type: string, fn: (e: MessageEvent) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), fn]);
  }
  close() {
    this.closed = true;
    this.readyState = 2;
  }
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
  drop() {
    this.readyState = 0; // the browser reconnects by itself, sending Last-Event-ID
    this.onerror?.();
  }
  emit(type: string, data: object = {}) {
    for (const fn of this.listeners.get(type) ?? []) fn(new MessageEvent(type, { data: JSON.stringify(data) }));
  }
}

function Probe({ tripId }: { tripId: string }) {
  return <LiveStatus state={useTripEvents(tripId)} />;
}

function setup() {
  FakeEventSource.instances = [];
  vi.stubGlobal("EventSource", FakeEventSource);
  const client = new QueryClient();
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const view = render(
    <QueryClientProvider client={client}>
      <Probe tripId="t1" />
    </QueryClientProvider>,
  );
  const source = FakeEventSource.instances[0]!;
  const tripRefetches = () =>
    invalidate.mock.calls.filter(([f]) => JSON.stringify(f?.queryKey) === '["trip","t1"]').length;
  return { source, tripRefetches, view };
}

test("opens one stream for the trip", () => {
  const { source } = setup();
  expect(FakeEventSource.instances).toHaveLength(1);
  expect(source.url).toBe("/api/trips/t1/events");
});

test("ready and every reconnect refetch the trip's data (no event is assumed delivered)", () => {
  const { source, tripRefetches } = setup();

  act(() => source.open());
  act(() => source.emit("ready", { latest_id: 3 }));
  const afterReady = tripRefetches();
  expect(afterReady).toBeGreaterThanOrEqual(1);

  act(() => source.drop());
  expect(screen.getByText(/reconnecting/i)).toBeTruthy();
  act(() => source.open()); // resumed with Last-Event-ID: the server sends no `ready`
  expect(tripRefetches()).toBeGreaterThan(afterReady);
  expect(screen.getByText(/live updates on/i)).toBeTruthy();
});

test("each kind of change refetches the trip's data", () => {
  const { source, tripRefetches } = setup();
  act(() => source.open());
  const before = tripRefetches();

  for (const kind of ["trip", "itinerary", "booking", "document", "members"]) {
    act(() => source.emit(kind, { kind, ref_id: "x", at: "2027-01-01T00:00:00Z" }));
  }

  expect(tripRefetches() - before).toBe(5);
});

test("revoked closes the stream and refetches (which then shows no access)", () => {
  const { source, tripRefetches } = setup();
  act(() => source.open());
  const before = tripRefetches();

  act(() => source.emit("revoked", { reason: "You are no longer a member of this trip." }));

  expect(source.closed).toBe(true);
  expect(tripRefetches()).toBeGreaterThan(before);
  expect(screen.getByText(/no longer a member/i)).toBeTruthy();
});

test("leaving the trip page closes the stream", () => {
  const { source, view } = setup();
  view.unmount();
  expect(source.closed).toBe(true);
});
