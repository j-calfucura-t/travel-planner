import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { ApiError, api } from "../api/client";
import type { Trip, TripCreate, TripSummary } from "../api/types";
import { ErrorNotice } from "../ui/ErrorNotice";
import { Field } from "../ui/Field";

export function TripsScreen({ onOpen }: { onOpen: (tripId: string) => void }) {
  const trips = useQuery({
    queryKey: ["trips"],
    queryFn: () => api<TripSummary[]>("GET", "/api/trips"),
  });

  return (
    <section>
      <h2>My trips</h2>
      {trips.isPending && <p>Loading…</p>}
      <ErrorNotice error={trips.error} />
      {trips.data?.length === 0 && <p>No trips yet. Create one below.</p>}
      <ul className="plain">
        {trips.data?.map((t) => (
          <li key={t.id}>
            <a href={`#/trips/${t.id}/plan`}>{t.name}</a>{" "}
            <span>
              {t.starts_on} → {t.ends_on} · you are {t.my_role}
            </span>
          </li>
        ))}
      </ul>
      <CreateTripForm onCreated={onOpen} />
    </section>
  );
}

type DestinationDraft = { name: string; starts_on: string; ends_on: string };
const emptyDestination: DestinationDraft = { name: "", starts_on: "", ends_on: "" };

function CreateTripForm({ onCreated }: { onCreated: (tripId: string) => void }) {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [origin, setOrigin] = useState("");
  const [travelers, setTravelers] = useState("1");
  const [budget, setBudget] = useState("");
  const [destinations, setDestinations] = useState<DestinationDraft[]>([emptyDestination]);

  const create = useMutation({
    mutationFn: (body: TripCreate) => api<Trip>("POST", "/api/trips", body),
    onSuccess: (trip) => {
      void queryClient.invalidateQueries({ queryKey: ["trips"] });
      onCreated(trip.id);
    },
  });
  const errors = create.error instanceof ApiError ? create.error.fieldErrors() : {};

  function submit(event: FormEvent) {
    event.preventDefault();
    // Budget stays the string the user typed: the server parses it as a decimal (no float).
    create.mutate({ name, origin, travelers: Number(travelers), budget, destinations });
  }

  function setDestination(index: number, change: Partial<DestinationDraft>) {
    setDestinations((ds) => ds.map((d, i) => (i === index ? { ...d, ...change } : d)));
  }

  return (
    <form onSubmit={submit}>
      <h3>New trip</h3>
      <ErrorNotice error={create.error} />
      <Field label="Trip name" value={name} onChange={setName} error={errors["name"]} />
      <Field label="Origin" value={origin} onChange={setOrigin} error={errors["origin"]} />
      <Field
        label="Travelers"
        type="number"
        value={travelers}
        onChange={setTravelers}
        error={errors["travelers"]}
      />
      <Field
        label="Budget (USD)"
        inputMode="decimal"
        value={budget}
        onChange={setBudget}
        error={errors["budget"]}
      />
      <fieldset>
        <legend>Destinations, in travel order</legend>
        {errors["destinations"] && <p className="field-error">{errors["destinations"]}</p>}
        {destinations.map((d, i) => (
          <div key={i} className="row">
            <Field
              label={`Destination ${i + 1}`}
              value={d.name}
              onChange={(v) => setDestination(i, { name: v })}
              error={errors[`destinations.${i}.name`]}
            />
            <Field
              label={`Destination ${i + 1} from`}
              type="date"
              value={d.starts_on}
              onChange={(v) => setDestination(i, { starts_on: v })}
              error={errors[`destinations.${i}.starts_on`]}
            />
            <Field
              label={`Destination ${i + 1} to`}
              type="date"
              value={d.ends_on}
              onChange={(v) => setDestination(i, { ends_on: v })}
              // A whole-destination error is the date-order check: it is about the end date.
              error={errors[`destinations.${i}.ends_on`] ?? errors[`destinations.${i}`]}
            />
            {destinations.length > 1 && (
              <button
                type="button"
                onClick={() => setDestinations((ds) => ds.filter((_, j) => j !== i))}
              >
                Remove destination {i + 1}
              </button>
            )}
          </div>
        ))}
        <button type="button" onClick={() => setDestinations((ds) => [...ds, emptyDestination])}>
          Add destination
        </button>
      </fieldset>
      <button type="submit" disabled={create.isPending}>
        {create.isPending ? "Saving…" : "Create trip"}
      </button>
    </form>
  );
}
