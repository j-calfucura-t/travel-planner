import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { ApiError, api } from "../api/client";
import {
  canEdit,
  type Category,
  type Itinerary,
  type SearchResponse,
  type SearchResult,
  type Trip,
} from "../api/types";
import { formatDateTime, formatUsd } from "../format";
import { ErrorNotice } from "../ui/ErrorNotice";
import { itineraryKey } from "./PlanTab";

const CATEGORIES: Category[] = ["transport", "accommodation", "activity"];

type Params = { category: Category; destination: string; n: number };

/** Live provider search for one destination of the trip (no cache: ADR 0012). */
export function SearchTab({ trip }: { trip: Trip }) {
  const queryClient = useQueryClient();
  const [category, setCategory] = useState<Category | "">("");
  const [destination, setDestination] = useState("0");
  const [params, setParams] = useState<Params | null>(null);
  const [added, setAdded] = useState<string | null>(null);

  const search = useQuery({
    queryKey: ["trip", trip.id, "search", params],
    queryFn: () =>
      api<SearchResponse>(
        "GET",
        `/api/trips/${trip.id}/search?category=${params!.category}&destination=${params!.destination}`,
      ),
    enabled: params !== null,
    staleTime: Infinity, // a search is a snapshot in time; it is redone only on request
    refetchOnWindowFocus: false,
  });
  const itinerary = useQuery({
    queryKey: itineraryKey(trip.id),
    queryFn: () => api<Itinerary>("GET", `/api/trips/${trip.id}/itinerary`),
    enabled: canEdit(trip.my_role),
  });
  const add = useMutation({
    mutationFn: (result: SearchResult) =>
      api<Itinerary>("POST", `/api/trips/${trip.id}/itinerary/items`, {
        offer_id: result.offer_id,
        expected_version: itinerary.data!.version,
      }),
    onMutate: () => setAdded(null),
    onSuccess: (next, result) => {
      queryClient.setQueryData(itineraryKey(trip.id), next);
      void queryClient.invalidateQueries({ queryKey: ["trip", trip.id], exact: true });
      setAdded(
        `Added to the plan: ${result.title}, as an estimate (version ${next.version}). ` +
          "It is not booked; its terms are checked again when you book.",
      );
    },
    onError: (error) => {
      const current = error instanceof ApiError ? (error.body.current as Itinerary | undefined) : undefined;
      if (current) queryClient.setQueryData(itineraryKey(trip.id), current);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!category) return;
    setAdded(null);
    add.reset();
    setParams({ category, destination, n: (params?.n ?? 0) + 1 });
  }

  const editable = canEdit(trip.my_role);
  return (
    <section>
      <form onSubmit={submit} className="row">
        <label>
          What{" "}
          <select value={category} onChange={(e) => setCategory(e.target.value as Category)}>
            <option value="">choose…</option>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
        <label>
          Where{" "}
          <select value={destination} onChange={(e) => setDestination(e.target.value)}>
            {trip.destinations.map((d) => (
              <option key={d.position} value={String(d.position)}>
                {d.name} ({d.starts_on} → {d.ends_on})
              </option>
            ))}
          </select>
        </label>
        <button type="submit" disabled={!category || search.isFetching}>
          Search
        </button>
      </form>

      {search.isFetching && <p>Searching the provider…</p>}
      <ErrorNotice error={search.error} />
      {added && <p className="saved">{added}</p>}
      <ErrorNotice error={add.error} />
      {search.data && !search.isFetching && (
        <SearchResults
          data={search.data}
          canAdd={editable && itinerary.data !== undefined}
          adding={add.isPending}
          onAdd={(r) => add.mutate(r)}
        />
      )}
    </section>
  );
}

function SearchResults({
  data,
  canAdd,
  adding,
  onAdd,
}: {
  data: SearchResponse;
  canAdd: boolean;
  adding: boolean;
  onAdd: (result: SearchResult) => void;
}) {
  const q = data.query;
  return (
    <>
      <p>
        {q.category} in {q.destination}, {q.starts_on} → {q.ends_on}, {q.travelers} travelers
      </p>
      <StatusLine data={data} />
      {data.warnings.length > 0 && (
        <ul>
          {data.warnings.map((w, i) => (
            <li key={i} className="warn">
              {w.message}
            </li>
          ))}
        </ul>
      )}
      {data.searched_at && (
        <p>
          Searched at {formatDateTime(data.searched_at)}
          {data.quotes_valid_until &&
            `; quoted prices hold until ${formatDateTime(data.quotes_valid_until)}`}
          .
        </p>
      )}
      <p>
        <small>{data.notice}</small>
      </p>
      <ol>
        {data.results.map((r) => (
          <li key={r.offer_id}>
            <strong>{r.title}</strong> <small>(rank {r.rank}, {r.provider_id})</small>
            <br />
            {formatUsd(r.price.amount)} for the whole option, {r.travelers} travelers ·{" "}
            {formatDateTime(r.starts_at)} → {formatDateTime(r.ends_at)} ·{" "}
            {r.available ? "available" : <span className="warn">unavailable</span>}
            {!r.within_budget && <span className="warn"> · over the remaining budget</span>}
            {!r.fits_window && <span className="warn"> · outside the destination's dates</span>}
            {r.restrictions.length > 0 && <div>Restrictions: {r.restrictions.join("; ")}</div>}
            {r.reasons.length > 0 && <div>Why here: {r.reasons.join("; ")}</div>}
            {r.conflicts.length > 0 && (
              <div className="warn">Conflicts: {r.conflicts.join("; ")}</div>
            )}
            {canAdd && (
              <button disabled={adding} onClick={() => onAdd(r)}>
                Add {r.title} to the plan
              </button>
            )}
          </li>
        ))}
      </ol>
    </>
  );
}

function StatusLine({ data }: { data: SearchResponse }) {
  let text: string;
  switch (data.status) {
    case "complete":
      text = `Complete: all suppliers answered. ${data.results.length} options.`;
      break;
    case "partial":
      text = `Partial results: some suppliers did not answer. ${data.results.length} options from the others.`;
      break;
    case "empty":
      text = "No options found for these dates and travelers.";
      break;
    case "failed": {
      const retry = data.failure?.retry_after ? ` Try again in ${data.failure.retry_after} s.` : " Try again shortly.";
      text = `Search failed: ${data.failure?.message ?? "the provider did not answer."}${retry}`;
      break;
    }
  }
  return (
    <p role="status" className={data.status === "complete" ? undefined : "warn"}>
      {text}
    </p>
  );
}
