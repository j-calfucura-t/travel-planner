import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ApiError, api } from "../api/client";
import { canEdit, type Attempt, type Itinerary, type Review, type Trip } from "../api/types";
import { formatDateTime, formatUsd } from "../format";
import { itineraryKey } from "../trips/PlanTab";
import { ErrorNotice } from "../ui/ErrorNotice";
import { statusView } from "./status";

const POLL_MS = 5_000;

export function bookingsKey(tripId: string) {
  return ["trip", tripId, "bookings"];
}

/** Booking: review current terms, confirm explicitly, then follow each attempt's outcome.
 * Every status shown is the server's; a request with no answer is "unknown", not failed. */
export function BookingsTab({ trip }: { trip: Trip }) {
  const editable = canEdit(trip.my_role);
  const [reviewing, setReviewing] = useState<{ itemId: string; title: string } | null>(null);
  const itinerary = useQuery({
    queryKey: itineraryKey(trip.id),
    queryFn: () => api<Itinerary>("GET", `/api/trips/${trip.id}/itinerary`),
  });
  const bookings = useQuery({
    queryKey: bookingsKey(trip.id),
    queryFn: () => api<Attempt[]>("GET", `/api/trips/${trip.id}/bookings`),
    // While anything is still being resolved, keep asking (live events refresh it sooner).
    refetchInterval: (query) =>
      query.state.data?.some((a) => a.active && statusView(a.status).checkable) ? POLL_MS : false,
  });

  const bookable = itinerary.data?.items.filter((i) => !i.booking?.active) ?? [];
  return (
    <section>
      {editable && (
        <>
          <h3>Book an option</h3>
          <p>
            <small>
              Booking checks the provider's current price and availability first; nothing is
              booked until you confirm.
            </small>
          </p>
          <ErrorNotice error={itinerary.error} />
          {itinerary.data && bookable.length === 0 && <p>Every option in the plan has a booking.</p>}
          <ul className="plain">
            {bookable.map((item) => (
              <li key={item.id}>
                <span>{item.title}</span> · {formatUsd(item.price.amount)} (quoted){" "}
                <button onClick={() => setReviewing({ itemId: item.id, title: item.title })}>
                  Review terms for {item.title}
                </button>
              </li>
            ))}
          </ul>
          {reviewing && (
            <ReviewPanel
              key={reviewing.itemId}
              tripId={trip.id}
              itemId={reviewing.itemId}
              title={reviewing.title}
              onClose={() => setReviewing(null)}
            />
          )}
        </>
      )}

      <h3>Booking attempts</h3>
      <ErrorNotice error={bookings.error} />
      {bookings.data?.length === 0 && <p>No bookings requested yet.</p>}
      {bookings.data?.map((a) => (
        <AttemptCard
          key={a.id}
          tripId={trip.id}
          attempt={a}
          canCheck={editable}
          onReviewAgain={
            editable && a.status === "rejected_changed"
              ? () => setReviewing({ itemId: a.item_id, title: a.item_title })
              : undefined
          }
        />
      ))}
    </section>
  );
}

function ReviewPanel({
  tripId,
  itemId,
  title,
  onClose,
}: {
  tripId: string;
  itemId: string;
  title: string;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [accepted, setAccepted] = useState(false);
  const [result, setResult] = useState<Attempt | null>(null);
  const review = useQuery({
    queryKey: ["trip", tripId, "review", itemId],
    queryFn: () =>
      api<Review>("GET", `/api/trips/${tripId}/itinerary/items/${itemId}/booking-review`),
    staleTime: 0,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const book = useMutation({
    mutationFn: (r: Review) =>
      api<Attempt>("POST", `/api/trips/${tripId}/itinerary/items/${itemId}/bookings`, {
        // Exactly the terms the user saw and accepted.
        expected_offer_revision: r.current.revision,
        expected_price: { amount: r.current.price.amount, currency: "USD" },
      }),
    onSuccess: (attempt) => setResult(attempt),
    onSettled: () => {
      // Also after no answer: the attempt was stored before the provider call, so the list
      // shows what is known about it.
      void queryClient.invalidateQueries({ queryKey: bookingsKey(tripId) });
      void queryClient.invalidateQueries({ queryKey: itineraryKey(tripId) });
    },
  });
  const noAnswer = book.error instanceof ApiError && book.error.status === 0;

  return (
    <section aria-label={`Review ${title}`} className="panel">
      <h4>Review: {title}</h4>
      {review.isPending && <p>Checking current price and availability with the provider…</p>}
      <ErrorNotice error={review.error} />
      {review.data && !result && (
        <ReviewDetails
          review={review.data}
          accepted={accepted}
          onAccept={setAccepted}
          booking={book.isPending}
          onBook={() => book.mutate(review.data)}
        />
      )}
      {book.isPending && <p>Booking… waiting for the provider.</p>}
      {noAnswer ? (
        <div role="alert" className="uncertain">
          <strong>No answer from the provider, so the outcome is unknown.</strong> It may have been
          booked. We keep checking it; its status appears under Booking attempts. Do not book this
          option elsewhere yet.
        </div>
      ) : (
        <ErrorNotice error={book.error} />
      )}
      {result && (
        <section aria-label={`Booking for ${title}`}>
          <AttemptCard tripId={tripId} attempt={result} canCheck />
        </section>
      )}
      <button onClick={onClose}>Close</button>
    </section>
  );
}

function ReviewDetails({
  review,
  accepted,
  onAccept,
  booking,
  onBook,
}: {
  review: Review;
  accepted: boolean;
  onAccept: (accepted: boolean) => void;
  booking: boolean;
  onBook: () => void;
}) {
  const { quoted, current, changes } = review;
  const price = formatUsd(current.price.amount);
  return (
    <>
      <table>
        <tbody>
          <tr>
            <th scope="row">Quoted when added</th>
            <td>{formatUsd(quoted.price.amount)}</td>
          </tr>
          <tr>
            <th scope="row">Current price</th>
            <td>
              {price} for {current.travelers} travelers, whole option
            </td>
          </tr>
          <tr>
            <th scope="row">Schedule</th>
            <td>
              {formatDateTime(current.starts_at)} → {formatDateTime(current.ends_at)}
            </td>
          </tr>
          <tr>
            <th scope="row">Availability</th>
            <td>{current.available ? "available" : "not available"}</td>
          </tr>
        </tbody>
      </table>
      {changes.length > 0 && (
        <ul className="warn">
          {changes.map((c) => (
            <li key={c}>
              {c === "price"
                ? `price changed: was ${formatUsd(quoted.price.amount)}, now ${price}`
                : `${c} changed since it was added`}
            </li>
          ))}
        </ul>
      )}
      {!review.bookable ? (
        <div className="warn">
          {!current.available && <p>This option is no longer available. Choose another option.</p>}
          {!review.travelers_match && (
            <p>This option is quoted for a different number of travelers than the trip.</p>
          )}
          {review.active_attempt && (
            <p>
              This option already has a booking ({statusView(review.active_attempt.status).label}
              ); see Booking attempts.
            </p>
          )}
        </div>
      ) : (
        <>
          {review.needs_confirmation && (
            <label>
              <input
                type="checkbox"
                checked={accepted}
                onChange={(e) => onAccept(e.target.checked)}
              />{" "}
              I accept the new terms: {price}, {formatDateTime(current.starts_at)} →{" "}
              {formatDateTime(current.ends_at)}
            </label>
          )}{" "}
          <button disabled={booking || (review.needs_confirmation && !accepted)} onClick={onBook}>
            Book at {price}
          </button>
        </>
      )}
    </>
  );
}

function AttemptCard({
  tripId,
  attempt: initial,
  canCheck,
  onReviewAgain,
}: {
  tripId: string;
  attempt: Attempt;
  canCheck: boolean;
  onReviewAgain?: () => void;
}) {
  const queryClient = useQueryClient();
  const [checked, setChecked] = useState<Attempt | null>(null);
  const attempt = checked && checked.updated_at >= initial.updated_at ? checked : initial;
  const check = useMutation({
    mutationFn: () => api<Attempt>("POST", `/api/trips/${tripId}/bookings/${attempt.id}/check`),
    onSuccess: (next) => {
      setChecked(next);
      queryClient.setQueryData<Attempt[]>(bookingsKey(tripId), (list) =>
        list?.map((a) => (a.id === next.id ? next : a)),
      );
      void queryClient.invalidateQueries({ queryKey: itineraryKey(tripId) });
    },
  });
  const view = statusView(attempt.status);
  const confirmed = attempt.status === "confirmed";

  return (
    <article className={`attempt ${view.tone}`}>
      <h4>{attempt.item_title}</h4>
      <p>
        <strong>{view.label}</strong> — {attempt.meaning}
      </p>
      {attempt.next_steps.length > 0 && (
        <ul>
          {attempt.next_steps.map((s) => (
            <li key={s}>{s}</li>
          ))}
        </ul>
      )}
      <p>
        {confirmed
          ? `Booked price ${formatUsd(attempt.booked_price.amount)} (kept even if the provider's price changes later).`
          : `Requested at ${formatUsd(attempt.expected_price.amount)}.`}{" "}
        <small>
          Reference {attempt.client_reference}
          {attempt.provider_booking_id && `, provider booking ${attempt.provider_booking_id}`} ·
          requested {formatDateTime(attempt.created_at)}
        </small>
      </p>
      {attempt.failure && <p className="warn">Provider said: {attempt.failure.message}</p>}
      {attempt.events.length > 0 && (
        <details>
          <summary>History ({attempt.events.length})</summary>
          <ol>
            {attempt.events.map((e, i) => (
              <li key={i}>
                {formatDateTime(e.at)} · {e.status} · {e.observation}
                {e.http_status ? ` (HTTP ${e.http_status})` : ""}
                {e.detail ? ` — ${e.detail}` : ""}
              </li>
            ))}
          </ol>
        </details>
      )}
      <ErrorNotice error={check.error} />
      {canCheck && view.checkable && (
        <button disabled={check.isPending} onClick={() => check.mutate()}>
          {check.isPending ? "Checking…" : "Check again"}
        </button>
      )}
      {onReviewAgain && <button onClick={onReviewAgain}>Review the new terms</button>}
    </article>
  );
}
