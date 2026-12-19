import { useQuery } from "@tanstack/react-query";

import { ApiError, api } from "../api/client";
import { AssistantTab } from "../assistant/AssistantTab";
import { BookingsTab } from "../bookings/BookingsTab";
import { DocumentsTab } from "../documents/DocumentsTab";
import { LiveStatus, useTripEvents } from "../events/useTripEvents";
import type { Trip } from "../api/types";
import { TABS, hrefFor, type Tab } from "../router";
import { ErrorNotice } from "../ui/ErrorNotice";
import { MembersTab } from "./MembersTab";
import { PlanTab } from "./PlanTab";
import { SearchTab } from "./SearchTab";

const TAB_LABELS: Record<Tab, string> = {
  plan: "Plan & budget",
  members: "Members",
  search: "Search",
  bookings: "Bookings",
  documents: "Documents",
  assistant: "Assistant",
};

export function TripPage({ tripId, tab }: { tripId: string; tab: Tab }) {
  const trip = useQuery({
    queryKey: ["trip", tripId],
    queryFn: () => api<Trip>("GET", `/api/trips/${tripId}`),
  });

  if (trip.isPending) return <p>Loading…</p>;
  if (trip.error) {
    if (trip.error instanceof ApiError && trip.error.status === 404) {
      return (
        <p role="alert">
          Trip not found, or you are not a member of it. <a href="#/">Back to my trips</a>
        </p>
      );
    }
    return <ErrorNotice error={trip.error} />;
  }

  return <TripView trip={trip.data} tab={tab} />;
}

/** Rendered only once the trip loaded (so only members open the live stream). */
function TripView({ trip: t, tab }: { trip: Trip; tab: Tab }) {
  const live = useTripEvents(t.id);
  const tripId = t.id;
  return (
    <section>
      <h2>{t.name}</h2>
      <p>
        {t.origin} · {t.travelers} traveler{t.travelers === 1 ? "" : "s"} · {t.starts_on} →{" "}
        {t.ends_on} · you are <strong>{t.my_role}</strong> · <LiveStatus state={live} />
      </p>
      <nav role="tablist" className="tabs">
        {TABS.map((name) => (
          <a
            key={name}
            role="tab"
            aria-selected={name === tab}
            href={hrefFor({ name: "trip", tripId, tab: name })}
          >
            {TAB_LABELS[name]}
          </a>
        ))}
      </nav>
      {tab === "plan" ? (
        <PlanTab trip={t} />
      ) : tab === "members" ? (
        <MembersTab trip={t} />
      ) : tab === "search" ? (
        <SearchTab trip={t} />
      ) : tab === "bookings" ? (
        <BookingsTab trip={t} />
      ) : tab === "documents" ? (
        <DocumentsTab trip={t} />
      ) : (
        <AssistantTab trip={t} />
      )}
    </section>
  );
}
