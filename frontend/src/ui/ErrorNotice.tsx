import { ApiError } from "../api/client";

/** Shows what went wrong as the server said it, with the request id for diagnosis. */
export function ErrorNotice({ error }: { error: unknown }) {
  if (!error) return null;
  const apiError = error instanceof ApiError ? error : null;
  return (
    <div role="alert" className="error">
      <strong>{apiError ? apiError.message : String(error)}</strong>
      {apiError && (
        <small>
          {" "}
          ({apiError.code}
          {apiError.requestId ? `, request ${apiError.requestId}` : ""})
        </small>
      )}
    </div>
  );
}
