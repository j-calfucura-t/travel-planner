import { screen } from "@testing-library/react";

import { apiError, mockFetch } from "../test/fetch";
import { renderWithQuery } from "../test/render";
import { TripPage } from "./TripPage";

test("a trip that does not exist or that I am not on says so (the API answers 404 for both)", async () => {
  mockFetch({ "GET /api/trips/t404": apiError(404, "NOT_FOUND", "Trip not found.") });
  renderWithQuery(<TripPage tripId="t404" tab="plan" />);

  expect(await screen.findByText(/not found, or you are not a member/i)).toBeTruthy();
  expect(screen.queryByRole("tab")).toBeNull();
});
