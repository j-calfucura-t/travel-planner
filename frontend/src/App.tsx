import { useRoute } from "./router";

export function App() {
  const route = useRoute();
  return (
    <main>
      <h1>Travel Planner</h1>
      <p>{route.name === "trips" ? "Trips" : `Trip ${route.tripId} — ${route.tab}`}</p>
    </main>
  );
}
