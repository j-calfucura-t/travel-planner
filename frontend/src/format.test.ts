import { formatDateTime, formatUsd } from "./format";

test("formats the server's decimal strings as USD without converting to a float", () => {
  expect(formatUsd("1234.50")).toBe("$1,234.50");
  expect(formatUsd("0.10")).toBe("$0.10");
  expect(formatUsd("1234.5")).toBe("$1,234.50");
  expect(formatUsd("7")).toBe("$7.00");
  expect(formatUsd("-12.30")).toBe("-$12.30");
  // Beyond float precision: digits are kept exactly as sent.
  expect(formatUsd("90071992547409931.99")).toBe("$90,071,992,547,409,931.99");
  expect(formatUsd("12345678.905")).toBe("$12,345,678.905");
});

test("something that is not a decimal string is shown as it is, not as NaN", () => {
  expect(formatUsd("n/a")).toBe("n/a");
});

test("times keep the provider's local offset instead of converting to the browser's zone", () => {
  expect(formatDateTime("2027-03-01T10:30:00+01:00")).toBe("2027-03-01 10:30 (UTC+01:00)");
  expect(formatDateTime("2027-03-01T22:05:00Z")).toBe("2027-03-01 22:05 (UTC)");
  expect(formatDateTime("2027-03-01T22:05:00.123456+00:00")).toBe("2027-03-01 22:05 (UTC+00:00)");
});
