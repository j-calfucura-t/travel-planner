// Live updates for one trip (ADR 0014, 0016). Events are hints, not data: every event, every
// `ready` and every (re)connection refetches the trip's queries, so a missed or replayed
// notification can never leave the screen wrong. The browser reconnects by itself and sends
// Last-Event-ID; the server then replays what was missed without a `ready`, hence the refetch
// on every open as well.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

const CLOSED = 2; // EventSource.CLOSED
const CHANGE_KINDS = ["trip", "itinerary", "booking", "document", "members"] as const;

export type LiveState = "connecting" | "live" | "reconnecting" | "revoked";

export function useTripEvents(tripId: string): LiveState {
  const queryClient = useQueryClient();
  const [state, setState] = useState<LiveState>("connecting");

  useEffect(() => {
    const refetch = () => void queryClient.invalidateQueries({ queryKey: ["trip", tripId] });
    const source = new EventSource(`/api/trips/${tripId}/events`);
    source.onopen = () => {
      setState("live");
      refetch();
    };
    source.onerror = () => {
      // CLOSED means the browser gave up (e.g. 404 after losing access): refetch to show why.
      if (source.readyState === CLOSED) refetch();
      setState((s) => (s === "revoked" ? s : "reconnecting"));
    };
    source.addEventListener("ready", refetch);
    for (const kind of CHANGE_KINDS) source.addEventListener(kind, refetch);
    source.addEventListener("revoked", () => {
      source.close();
      setState("revoked");
      refetch();
    });
    return () => source.close();
  }, [queryClient, tripId]);

  return state;
}

const LABELS: Record<LiveState, string> = {
  connecting: "Connecting to live updates…",
  live: "Live updates on",
  reconnecting: "Reconnecting… the page refreshes its data when back",
  revoked: "You are no longer a member of this trip",
};

export function LiveStatus({ state }: { state: LiveState }) {
  return (
    <small className={`live ${state}`} aria-live="polite">
      {LABELS[state]}
    </small>
  );
}
