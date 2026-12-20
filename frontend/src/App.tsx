import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";

import { ApiError, api, setUnauthorizedHandler } from "./api/client";
import type { User } from "./api/types";
import { LoginScreen } from "./auth/LoginScreen";
import { useRoute } from "./router";
import { TripPage } from "./trips/TripPage";
import { TripsScreen } from "./trips/TripsScreen";
import { ErrorNotice } from "./ui/ErrorNotice";

export function App() {
  const route = useRoute();
  const queryClient = useQueryClient();
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<User>("GET", "/api/auth/me") });

  // Forget the previous user's data, but keep the ["me"] query: this component observes it, and
  // clearing it from the cache would leave the screen on the old login state.
  const forgetOtherQueries = () =>
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" });

  useEffect(() => {
    // Any 401 (session expired, logged out elsewhere): forget cached data, show log in.
    setUnauthorizedHandler(() => {
      forgetOtherQueries();
      queryClient.setQueryData(["me"], null);
    });
  }, [queryClient]); // forgetOtherQueries only uses queryClient

  async function loggedIn() {
    forgetOtherQueries();
    await queryClient.refetchQueries({ queryKey: ["me"] });
  }

  async function logout() {
    await api("POST", "/api/auth/logout").catch(() => {});
    forgetOtherQueries();
    queryClient.setQueryData(["me"], null);
  }

  const loggedOut = me.data === null || (me.error instanceof ApiError && me.error.status === 401);
  return (
    <main>
      <header className="row">
        <h1>
          <a href="#/">Travel Planner</a>
        </h1>
        {me.data && (
          <span>
            {me.data.display_name} <button onClick={logout}>Log out</button>
          </span>
        )}
      </header>
      {me.isPending ? (
        <p>Loading…</p>
      ) : loggedOut ? (
        <LoginScreen onLoggedIn={loggedIn} />
      ) : me.error ? (
        <ErrorNotice error={me.error} />
      ) : route.name === "trip" ? (
        <TripPage tripId={route.tripId} tab={route.tab} />
      ) : (
        <TripsScreen onOpen={(id) => (window.location.hash = `#/trips/${id}/plan`)} />
      )}
    </main>
  );
}
