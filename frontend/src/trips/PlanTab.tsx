import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { ApiError, api } from "../api/client";
import { canEdit, type Itinerary, type Item, type Trip } from "../api/types";
import { formatDateTime, formatUsd } from "../format";
import { ErrorNotice } from "../ui/ErrorNotice";
import { Field } from "../ui/Field";

const BUCKET_LABELS: Record<string, string> = {
  estimate: "estimate",
  confirmed: "confirmed",
  at_risk: "booking unresolved (counted at risk)",
};

export function itineraryKey(tripId: string) {
  return ["trip", tripId, "itinerary"];
}

type Outcome =
  | { kind: "saved"; version: number }
  | { kind: "refused"; label: string; error: ApiError; now: string };

/** The plan: items, issues, budget and trip details. Every write sends the version on screen;
 * the server's answer (saved, or refused with the current state) is what the screen shows. */
export function PlanTab({ trip }: { trip: Trip }) {
  const queryClient = useQueryClient();
  const editable = canEdit(trip.my_role);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const itinerary = useQuery({
    queryKey: itineraryKey(trip.id),
    queryFn: () => api<Itinerary>("GET", `/api/trips/${trip.id}/itinerary`),
  });

  const write = useMutation({
    mutationFn: ({ run }: { label: string; run: (version: number) => Promise<Itinerary> }) =>
      run(itinerary.data!.version),
    onSuccess: (next) => {
      queryClient.setQueryData(itineraryKey(trip.id), next);
      void queryClient.invalidateQueries({ queryKey: ["trip", trip.id], exact: true });
      setOutcome({ kind: "saved", version: next.version });
    },
    onError: (error, { label }) => {
      const current = error instanceof ApiError ? (error.body.current as Itinerary | undefined) : undefined;
      if (current) queryClient.setQueryData(itineraryKey(trip.id), current);
      if (error instanceof ApiError && error.status === 409) {
        const now = current ? `The plan below is the current one (version ${current.version}).` : "";
        setOutcome({ kind: "refused", label, error, now });
      } else {
        setOutcome(null);
      }
    },
    onMutate: () => setOutcome(null),
  });

  const base = `/api/trips/${trip.id}/itinerary`;
  function move(items: Item[], index: number, by: -1 | 1) {
    const ids = items.map((i) => i.id);
    [ids[index], ids[index + by]] = [ids[index + by]!, ids[index]!];
    const item = items[index]!;
    write.mutate({
      label: `Move ${item.title} ${by < 0 ? "up" : "down"}`,
      run: (version) => api("PUT", `${base}/order`, { expected_version: version, item_ids: ids }),
    });
  }
  function remove(item: Item) {
    write.mutate({
      label: `Remove ${item.title}`,
      run: (version) =>
        api("DELETE", `${base}/items/${item.id}?expected_version=${version}`),
    });
  }

  if (itinerary.isPending) return <p>Loading…</p>;
  if (itinerary.error) return <ErrorNotice error={itinerary.error} />;
  const { items, issues, budget, rules } = itinerary.data;
  const lines = new Map(budget.lines.map((l) => [l.item_id, l]));

  return (
    <section>
      <OutcomeNotice outcome={outcome} />
      {write.error && !(write.error instanceof ApiError && write.error.status === 409) && (
        <ErrorNotice error={write.error} />
      )}

      <h3>Itinerary</h3>
      {items.length === 0 && <p>Nothing planned yet. Add options from Search.</p>}
      <ol>
        {items.map((item, index) => {
          const line = lines.get(item.id);
          return (
            <li key={item.id}>
              <strong>{item.title}</strong> · {item.category} · {item.destination}
              <br />
              {formatDateTime(item.starts_at)} → {formatDateTime(item.ends_at)}
              <br />
              {line ? formatUsd(line.amount) : formatUsd(item.price.amount)}{" "}
              <em>{line ? BUCKET_LABELS[line.bucket] ?? line.bucket : "estimate"}</em>
              {line?.quote_expired && <span className="warn"> · quote expired</span>}
              {!item.available && <span className="warn"> · unavailable when last quoted</span>}
              {item.booking && <span> · booking {item.booking.status}</span>}
              {editable && (
                <span className="actions">
                  {index > 0 && (
                    <button disabled={write.isPending} onClick={() => move(items, index, -1)}>
                      Move {item.title} up
                    </button>
                  )}
                  {index < items.length - 1 && (
                    <button disabled={write.isPending} onClick={() => move(items, index, 1)}>
                      Move {item.title} down
                    </button>
                  )}
                  {item.booking?.active ? (
                    <small> Booked items stay in the plan; see Bookings.</small>
                  ) : (
                    <button disabled={write.isPending} onClick={() => remove(item)}>
                      Remove {item.title}
                    </button>
                  )}
                </span>
              )}
            </li>
          );
        })}
      </ol>

      {issues.length > 0 && (
        <>
          <h3>Needs attention</h3>
          <ul>
            {issues.map((issue, i) => (
              <li key={i} className={issue.severity}>
                <span>{issue.message}</span> <small>({issue.severity})</small>
              </li>
            ))}
          </ul>
        </>
      )}

      <h3>Budget (USD)</h3>
      <table aria-label="Budget">
        <tbody>
          <MoneyRow label="Budget" amount={budget.budget} />
          <MoneyRow label="Confirmed" amount={budget.confirmed} />
          <MoneyRow label="Unresolved bookings (at risk)" amount={budget.at_risk} />
          <MoneyRow label="Estimates (not booked)" amount={budget.estimate} />
          <MoneyRow label="Worst case total" amount={budget.worst_case} />
          <MoneyRow
            label="Remaining after confirmed"
            amount={budget.remaining_after_confirmed}
            warn={budget.over_budget_confirmed}
          />
          <MoneyRow
            label="Remaining in the worst case"
            amount={budget.remaining_worst_case}
            warn={budget.over_budget_worst_case}
          />
        </tbody>
      </table>
      <p>
        <small>
          Estimates are quoted prices and can change; confirmed amounts are what the provider
          booked. Totals are computed by the server in exact decimals.
        </small>
      </p>

      <details>
        <summary>How the plan is checked</summary>
        <dl>
          {Object.entries(rules).map(([code, text]) => (
            <div key={code}>
              <dt>{code}</dt>
              <dd>{String(text)}</dd>
            </div>
          ))}
        </dl>
      </details>

      {editable && <TripDetailsForm key={trip.version} trip={trip} onOutcome={setOutcome} />}
    </section>
  );
}

function MoneyRow({ label, amount, warn }: { label: string; amount: string; warn?: boolean }) {
  return (
    <tr className={warn ? "warn" : undefined}>
      <th scope="row">{label}</th>
      <td>
        {formatUsd(amount)}
        {warn ? " (over budget)" : ""}
      </td>
    </tr>
  );
}

function OutcomeNotice({ outcome }: { outcome: Outcome | null }) {
  if (!outcome) return null;
  if (outcome.kind === "saved") return <p className="saved">Saved (version {outcome.version}).</p>;
  return (
    <div role="alert" className="error">
      <strong>Not saved: {outcome.label}.</strong> {outcome.error.message} {outcome.now}
      {/* Only a stale version is worth retrying; other refusals (BOOKING_ACTIVE) would repeat. */}
      {outcome.error.code === "VERSION_CONFLICT" && " Reapply your change if you still want it."}
    </div>
  );
}

function TripDetailsForm({
  trip,
  onOutcome,
}: {
  trip: Trip;
  onOutcome: (outcome: Outcome | null) => void;
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState(trip.name);
  const [origin, setOrigin] = useState(trip.origin);
  const [travelers, setTravelers] = useState(String(trip.travelers));
  const [budget, setBudget] = useState(trip.budget);

  const save = useMutation({
    mutationFn: () =>
      api<Trip>("PATCH", `/api/trips/${trip.id}`, {
        expected_version: trip.version,
        name,
        origin,
        travelers: Number(travelers),
        budget, // the typed decimal string; never a float
      }),
    onMutate: () => onOutcome(null),
    onSuccess: (next) => {
      queryClient.setQueryData(["trip", trip.id], next);
      void queryClient.invalidateQueries({ queryKey: itineraryKey(trip.id) });
      onOutcome({ kind: "saved", version: next.version });
    },
    onError: (error) => {
      const current = error instanceof ApiError ? (error.body.current as Trip | undefined) : undefined;
      if (error instanceof ApiError && error.status === 409 && current) {
        queryClient.setQueryData(["trip", trip.id], current);
        void queryClient.invalidateQueries({ queryKey: itineraryKey(trip.id) });
        const now =
          `Current trip (version ${current.version}): budget is now ${formatUsd(current.budget)}, ` +
          `${current.travelers} travelers, name "${current.name}", origin "${current.origin}".`;
        onOutcome({ kind: "refused", label: "trip details", error, now });
      }
    },
  });
  const errors = save.error instanceof ApiError ? save.error.fieldErrors() : {};

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }

  return (
    <form onSubmit={submit}>
      <h3>Trip details</h3>
      {save.error && !(save.error instanceof ApiError && save.error.status === 409) && (
        <ErrorNotice error={save.error} />
      )}
      <Field label="Name" value={name} onChange={setName} error={errors["name"]} />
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
      <button type="submit" disabled={save.isPending}>
        {save.isPending ? "Saving…" : "Save trip details"}
      </button>
    </form>
  );
}
