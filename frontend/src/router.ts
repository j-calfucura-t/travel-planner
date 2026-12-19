// Hash routes: #/ (trips) and #/trips/<id>/<tab>. No router library (ADR 0016).
import { useEffect, useState } from "react";

export const TABS = ["plan", "members", "search", "bookings", "documents", "assistant"] as const;
export type Tab = (typeof TABS)[number];

export type Route = { name: "trips" } | { name: "trip"; tripId: string; tab: Tab };

export function parseRoute(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  if (parts[0] === "trips" && parts[1]) {
    const tab = TABS.find((t) => t === parts[2]) ?? "plan";
    return { name: "trip", tripId: parts[1], tab };
  }
  return { name: "trips" };
}

export function hrefFor(route: Route): string {
  return route.name === "trips" ? "#/" : `#/trips/${route.tripId}/${route.tab}`;
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parseRoute(window.location.hash));
  useEffect(() => {
    const onChange = () => setRoute(parseRoute(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}
