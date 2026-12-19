import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { ApiError, api } from "../api/client";
import type { AssistantReply, Trip, Turn } from "../api/types";

const MAX_TURNS = 20; // the API's limit
const MAX_CHARS = 4000;
const TIMEOUT_MS = 90_000; // the server gives up after APP_ASSISTANT_TIMEOUT_SECONDS (60 s)

type Exchange = { question: string; reply: AssistantReply };

/** The last turns the API accepts, starting with a user turn and ending with the question. */
export function historyFor(exchanges: Exchange[], question: string): Turn[] {
  const turns: Turn[] = exchanges.flatMap(({ question: q, reply }) => [
    { role: "user", content: q },
    { role: "assistant", content: reply.answer.slice(0, MAX_CHARS) },
  ]);
  turns.push({ role: "user", content: question });
  const recent = turns.slice(-MAX_TURNS);
  while (recent[0]?.role === "assistant") recent.shift();
  return recent;
}

/** Read-only assistant (ADR 0015): it looks things up through MCP tools and recommends; it
 * never books or edits. The conversation lives only in this tab. */
export function AssistantTab({ trip }: { trip: Trip }) {
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [question, setQuestion] = useState("");
  const askMutation = useMutation({
    mutationFn: (q: string) =>
      api<AssistantReply>(
        "POST",
        `/api/trips/${trip.id}/assistant`,
        { messages: historyFor(exchanges, q) },
        { timeoutMs: TIMEOUT_MS },
      ),
    onSuccess: (reply, q) => {
      setExchanges((xs) => [...xs, { question: q, reply }]);
      setQuestion("");
    },
    // On failure the question stays in the box to retry; nothing is added to the conversation.
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const q = question.trim();
    if (q) askMutation.mutate(q);
  }

  return (
    <section>
      <p className="notice">
        <small>
          The assistant is read-only: it looks up this trip and the provider's offers, explains
          and recommends. It does not book or change anything; prices it quotes can change before
          booking.
        </small>
      </p>
      {exchanges.map((x, i) => (
        <div key={i} className="turn">
          <p>
            <strong>You:</strong> {x.question}
          </p>
          <AssistantAnswer reply={x.reply} />
        </div>
      ))}
      {askMutation.isPending && <p>Thinking… looking things up (this can take a while).</p>}
      {askMutation.error && <AssistantError error={askMutation.error} />}
      <form onSubmit={submit}>
        <label htmlFor="assistant-question">Your question</label>
        <textarea
          id="assistant-question"
          rows={3}
          maxLength={MAX_CHARS}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="e.g. Which activity fits my dates and budget in Porto?"
        />
        <button type="submit" disabled={askMutation.isPending || !question.trim()}>
          Ask
        </button>
      </form>
    </section>
  );
}

function AssistantAnswer({ reply }: { reply: AssistantReply }) {
  return (
    <div className="answer">
      <p style={{ whiteSpace: "pre-wrap" }}>
        <strong>Assistant:</strong> {reply.answer}
      </p>
      {reply.stopped === "step_limit" && (
        <p className="warn">
          Stopped at the step limit before finishing: this answer may be incomplete.
        </p>
      )}
      {reply.tool_calls.length > 0 && (
        <details>
          <summary>
            {reply.tool_calls.length} lookups
            {reply.tool_calls.some((c) => !c.ok) ? ", some failed" : ""}
          </summary>
          <ul aria-label="Tools used">
            {reply.tool_calls.map((c, i) => (
              <li key={i} className={c.ok ? undefined : "warn"}>
                <code>{c.name}</code> {c.ok ? "ok" : "failed"}: <small>{c.summary}</small>
              </li>
            ))}
          </ul>
        </details>
      )}
      <p>
        <small>
          {reply.model === "fake"
            ? "Answered by the deterministic demo model (no AI; set APP_LLM_PROVIDER=gemini)."
            : `Answered by ${reply.model}.`}{" "}
          {reply.notice}
        </small>
      </p>
    </div>
  );
}

function AssistantError({ error }: { error: Error }) {
  const api = error instanceof ApiError ? error : null;
  const retry = typeof api?.body.retry_after === "number" ? ` Try again in ${api.body.retry_after} s.` : "";
  const reason = typeof api?.body.reason === "string" ? ` (${api.body.reason})` : "";
  return (
    <div role="alert" className="error">
      <strong>{error.message}</strong>
      {reason}
      {retry} Your question is still in the box.
    </div>
  );
}
