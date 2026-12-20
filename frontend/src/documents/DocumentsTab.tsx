import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import { canEdit, type DocumentStatus, type TripDocument, type Trip } from "../api/types";
import { formatDateTime } from "../format";
import { ErrorNotice } from "../ui/ErrorNotice";

const POLL_MS = 5_000;

export const DOCUMENT_STATUS: Record<DocumentStatus, { label: string; tone: string }> = {
  queued: { label: "Waiting to be generated", tone: "progress" },
  running: { label: "Generating…", tone: "progress" },
  ready: { label: "Ready", tone: "success" },
  failed: { label: "Failed", tone: "failed" },
};

function documentsKey(tripId: string) {
  return ["trip", tripId, "documents"];
}

function labelOf(doc: TripDocument): string {
  if (doc.status === "queued" && doc.attempts > 0) return "Retrying after an error";
  return DOCUMENT_STATUS[doc.status]?.label ?? `Status: ${doc.status}`;
}

/** Trip documents: generated in the background; a file is offered only once it is ready
 * (written, hashed and recorded: ADR 0013). Each shows the trip version it represents. */
export function DocumentsTab({ trip }: { trip: Trip }) {
  const queryClient = useQueryClient();
  const editable = canEdit(trip.my_role);
  const documents = useQuery({
    queryKey: documentsKey(trip.id),
    queryFn: () => api<TripDocument[]>("GET", `/api/trips/${trip.id}/documents`),
    refetchInterval: (query) =>
      query.state.data?.some((d) => d.status === "queued" || d.status === "running")
        ? POLL_MS
        : false,
  });
  const generate = useMutation({
    mutationFn: () => api<TripDocument>("POST", `/api/trips/${trip.id}/documents`),
    onSettled: () => queryClient.invalidateQueries({ queryKey: documentsKey(trip.id) }),
  });
  // The POST reply is a snapshot (usually "queued"); show the polled copy once the list has it.
  const requested = generate.data
    ? (documents.data?.find((d) => d.id === generate.data.id) ?? generate.data)
    : undefined;

  return (
    <section>
      <h3>Documents</h3>
      <p>
        <small>
          A document is a snapshot of the trip when it was asked for; later edits do not change
          it. Generation runs in the background, so you can keep working.
        </small>
      </p>
      {editable && (
        <button disabled={generate.isPending} onClick={() => generate.mutate()}>
          Generate a document
        </button>
      )}
      <ErrorNotice error={generate.error} />
      {requested && (
        <p className="saved">
          Requested: document for trip version {requested.trip_version} —{" "}
          {labelOf(requested)}.
        </p>
      )}
      <ErrorNotice error={documents.error} />
      {documents.data?.length === 0 && <p>No documents yet.</p>}
      {documents.data?.map((doc) => (
        <article key={doc.id} data-document={doc.id} className={`attempt ${DOCUMENT_STATUS[doc.status]?.tone ?? "uncertain"}`}>
          <p>
            <strong>{labelOf(doc)}</strong>
          </p>
          <p>
            Trip information as of {formatDateTime(doc.as_of)} (trip version {doc.trip_version})
          </p>
          {doc.error && (
            <p className="warn">
              {doc.status === "failed" ? `Failed after ${doc.attempts} attempts: ` : "Last error: "}
              {doc.error}
            </p>
          )}
          {doc.status === "ready" && doc.download_url && (
            <p>
              <a href={doc.download_url} download>
                Download (HTML, {Math.ceil((doc.size_bytes ?? 0) / 1024)} KB)
              </a>{" "}
              <small>SHA-256 {doc.sha256?.slice(0, 12)}…, checked on every download</small>
            </p>
          )}
          {doc.status === "failed" && editable && (
            <button disabled={generate.isPending} onClick={() => generate.mutate()}>
              Generate again
            </button>
          )}
          <small>requested {formatDateTime(doc.requested_at)}</small>
        </article>
      ))}
    </section>
  );
}
