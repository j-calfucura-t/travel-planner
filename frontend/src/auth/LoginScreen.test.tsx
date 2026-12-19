import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { json, mockFetch } from "../test/fetch";
import { renderWithQuery } from "../test/render";
import { LoginScreen } from "./LoginScreen";

const users = [
  { id: "u1", handle: "ana", display_name: "Ana (organizer)" },
  { id: "u2", handle: "ben", display_name: "Ben (editor)" },
];

test("lists the test identities and logs in as the chosen one", async () => {
  const { calls } = mockFetch({
    "GET /api/auth/users": users,
    "POST /api/auth/login": json(200, users[1]),
  });
  const onLoggedIn = vi.fn();
  renderWithQuery(<LoginScreen onLoggedIn={onLoggedIn} />);

  await userEvent.click(await screen.findByRole("button", { name: /Ben \(editor\)/ }));

  expect(calls.find((c) => c.method === "POST")!.body).toEqual({ user_id: "u2" });
  expect(onLoggedIn).toHaveBeenCalledOnce();
});
