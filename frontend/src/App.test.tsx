import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { App } from "./App";
import { apiError, json, mockFetch } from "./test/fetch";
import { renderWithQuery } from "./test/render";

const ana = { id: "u1", handle: "ana", display_name: "Ana (organizer)" };
const ben = { id: "u2", handle: "ben", display_name: "Ben (editor)" };

/** The session lives in an HttpOnly cookie, so /me is the only way to know who is logged in. */
function session(initial: typeof ana | null) {
  let current = initial;
  return {
    "GET /api/auth/me": () =>
      current ? json(200, current) : apiError(401, "NOT_AUTHENTICATED", "Log in first."),
    "GET /api/auth/users": [ana, ben],
    "POST /api/auth/login": () => {
      current = ana;
      return json(200, ana);
    },
    "POST /api/auth/logout": () => {
      current = null;
      return json(204, null);
    },
    "GET /api/trips": [],
  };
}

test("logging in leaves the login screen and shows the user's trips", async () => {
  mockFetch(session(null));
  renderWithQuery(<App />);

  await userEvent.click(await screen.findByRole("button", { name: /Ana \(organizer\)/ }));

  expect(await screen.findByRole("heading", { name: "My trips" })).toBeTruthy();
  expect(screen.queryByRole("heading", { name: "Log in as" })).toBeNull();
  expect(screen.getByText(/Ana \(organizer\)/)).toBeTruthy(); // shown in the header
});

test("logging out returns to the login screen", async () => {
  mockFetch(session(ana));
  renderWithQuery(<App />);
  await screen.findByRole("heading", { name: "My trips" });

  await userEvent.click(screen.getByRole("button", { name: "Log out" }));

  expect(await screen.findByRole("heading", { name: "Log in as" })).toBeTruthy();
  expect(screen.queryByRole("heading", { name: "My trips" })).toBeNull();
});
