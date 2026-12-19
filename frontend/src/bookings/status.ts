// How each booking status reads. The server's own `meaning` and `next_steps` are shown next to
// this; the label and tone only make the four kinds of outcome impossible to confuse:
// booked, in progress, nothing booked, and unknown (may or may not be booked).
import type { BookingStatus } from "../api/types";

export type Tone = "success" | "progress" | "failed" | "uncertain";
export type StatusView = { label: string; tone: Tone; checkable: boolean };

export const BOOKING_STATUS: Record<BookingStatus, StatusView> = {
  confirmed: { label: "Booked", tone: "success", checkable: false },
  requesting: { label: "Requesting…", tone: "progress", checkable: true },
  pending: { label: "Pending: accepted, not confirmed yet", tone: "progress", checkable: true },
  not_accepted: { label: "Waiting: provider busy, retrying", tone: "progress", checkable: true },
  failed: { label: "Not booked: declined by the provider", tone: "failed", checkable: false },
  rejected_changed: { label: "Not booked: terms changed", tone: "failed", checkable: false },
  rejected_unavailable: { label: "Not booked: no longer available", tone: "failed", checkable: false },
  failed_request: { label: "Not booked: request refused", tone: "failed", checkable: false },
  unknown: { label: "Outcome unknown: checking with the provider", tone: "uncertain", checkable: true },
  unresolved: { label: "Unresolved: outcome still unknown", tone: "uncertain", checkable: true },
};

export function statusView(status: string): StatusView {
  return (
    BOOKING_STATUS[status as BookingStatus] ?? {
      label: `Status: ${status}`,
      tone: "uncertain",
      checkable: true,
    }
  );
}
