import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { AssistantReply } from "../api/types";
import { apiError, json, mockFetch } from "../test/fetch";
import { makeTrip } from "../test/fixtures";
import { renderWithQuery } from "../test/render";
import { AssistantTab } from "./AssistantTab";

const ASK = "POST /api/trips/t1/assistant";

function reply(over: Partial<AssistantReply> = {}): AssistantReply {
  return {
    answer: "Tile workshop (offer o1) costs $80.00 and fits your dates.",
    complete: true,
    stopped: "answered",
    tool_calls: [
      { name: "get_trip", arguments: { trip_id: "t1" }, ok: true, summary: '{"name":"Porto"}' },
      { name: "search_options", arguments: { category: "activity" }, ok: false, summary: "Supplier down" },
    ],
    usage: { input_tokens: 1200, output_tokens: 80 },
    model: "gemini",
    notice: "The assistant is read-only: it does not book or change your trip.",
    ...over,
  };
}

async function ask(text: string) {
  await userEvent.type(screen.getByLabelText("Your question"), text);
  await userEvent.click(screen.getByRole("button", { name: "Ask" }));
}

test("shows the answer, each tool it used (and which failed), the model and the read-only notice", async () => {
  mockFetch({ [ASK]: json(200, reply()) });
  renderWithQuery(<AssistantTab trip={makeTrip()} />);

  expect(screen.getByText(/read-only/)).toBeTruthy(); // before any question
  await ask("Find an activity");

  expect(await screen.findByText(/Tile workshop \(offer o1\)/)).toBeTruthy();
  const tools = screen.getByRole("list", { name: "Tools used" });
  expect(tools.textContent).toContain("get_trip");
  expect(tools.textContent).toMatch(/search_options.*failed/);
  expect(tools.textContent).toContain("Supplier down");
  expect(screen.getByText(/answered by gemini/i)).toBeTruthy();
});

test("sends the conversation so far, ending with the new question", async () => {
  const { calls } = mockFetch({ [ASK]: json(200, reply({ answer: "First answer." })) });
  renderWithQuery(<AssistantTab trip={makeTrip()} />);

  await ask("First question");
  await screen.findByText("First answer.");
  await ask("Second question");
  await screen.findAllByText("First answer.");

  expect(calls.filter((c) => c.method === "POST")[1]!.body).toEqual({
    messages: [
      { role: "user", content: "First question" },
      { role: "assistant", content: "First answer." },
      { role: "user", content: "Second question" },
    ],
  });
});

test("at most the last 20 turns are sent, starting and ending with the user", async () => {
  let n = 0;
  const { calls } = mockFetch({
    [ASK]: () => json(200, reply({ answer: `Answer ${++n}` })),
  });
  renderWithQuery(<AssistantTab trip={makeTrip()} />);

  for (let i = 1; i <= 11; i++) {
    await ask(`Q${i}`);
    await screen.findByText(`Answer ${i}`);
  }

  const last = calls.filter((c) => c.method === "POST").at(-1)!.body as { messages: { role: string; content: string }[] };
  // 21 turns so far (Q1..Q11, A1..A10): the last 20 start with A1, which is dropped too.
  expect(last.messages).toHaveLength(19);
  expect(last.messages[0]).toEqual({ role: "user", content: "Q2" });
  expect(last.messages.at(-1)).toEqual({ role: "user", content: "Q11" });
});

test("an answer cut off by the step limit says it may be incomplete", async () => {
  mockFetch({ [ASK]: json(200, reply({ complete: false, stopped: "step_limit", answer: "I could not finish." })) });
  renderWithQuery(<AssistantTab trip={makeTrip()} />);

  await ask("Plan everything");

  expect((await screen.findByText(/may be incomplete/i)).textContent).toMatch(/step limit/i);
});

test("the demo model is labelled as such", async () => {
  mockFetch({ [ASK]: json(200, reply({ model: "fake" })) });
  renderWithQuery(<AssistantTab trip={makeTrip()} />);

  await ask("Hi");

  expect(await screen.findByText(/deterministic demo model/i)).toBeTruthy();
});

test("when the assistant is unavailable it says so, keeps the question and invents no answer", async () => {
  mockFetch({
    [ASK]: apiError(503, "ASSISTANT_UNAVAILABLE", "The assistant is unavailable right now.", {
      reason: "rate_limited",
      retry_after: 30,
    }),
  });
  renderWithQuery(<AssistantTab trip={makeTrip()} />);

  await ask("Find a hotel");

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("The assistant is unavailable right now.");
  expect(alert.textContent).toContain("30 s");
  expect((screen.getByLabelText("Your question") as HTMLTextAreaElement).value).toBe("Find a hotel");
  expect(screen.queryByRole("list", { name: "Tools used" })).toBeNull();
  expect(screen.queryByText("Find a hotel", { selector: ".turn *" })).toBeNull();
});

test("viewers can ask (the assistant is read-only for everyone), and replies offer no actions", async () => {
  mockFetch({ [ASK]: json(200, reply()) });
  renderWithQuery(<AssistantTab trip={makeTrip({ my_role: "viewer" })} />);

  await ask("Anything good?");
  await screen.findByText(/Tile workshop/);

  expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Ask"]);
});
