"""Render a snapshot as a self-contained, printable HTML document. Pure and deterministic:
the same snapshot always gives the same bytes (no render-time clock). Every value from the
snapshot is escaped; offer text comes from the provider and is untrusted."""

from collections.abc import Mapping
from datetime import UTC, datetime
from html import escape
from typing import Any

BOOKING_LABELS = {
    None: "Not booked (estimate)",
    "requesting": "Booking requested",
    "pending": "Booking pending",
    "confirmed": "Booked",
    "failed": "Booking failed",
    "rejected_changed": "Not booked: terms changed",
    "rejected_unavailable": "Not booked: unavailable",
    "not_accepted": "Booking not accepted yet (retrying)",
    "failed_request": "Booking request refused",
    "unknown": "Booking outcome unknown (being checked)",
    "unresolved": "Booking outcome unresolved",
}
STYLE = """
body{font-family:system-ui,sans-serif;margin:2rem;color:#1b1b1b;max-width:60rem}
h1{margin-bottom:.2rem}.meta{color:#555;margin-top:0}
table{border-collapse:collapse;width:100%;margin:.5rem 0 1.5rem}
th,td{border-bottom:1px solid #ddd;padding:.35rem .5rem;text-align:left;vertical-align:top}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
.note{font-size:.9rem;color:#555}
@media print{body{margin:0}}
""".strip()


def _e(value: object) -> str:
    return escape(str(value), quote=True)


def _when(iso: str) -> str:
    moment = datetime.fromisoformat(iso)
    offset = moment.strftime("%z")
    return f"{moment:%Y-%m-%d %H:%M} ({offset[:3]}:{offset[3:]})"


def _as_of(iso: str) -> str:
    return f"{datetime.fromisoformat(iso).astimezone(UTC):%Y-%m-%d %H:%M} UTC"


def _money(amount: str) -> str:
    return f"{_e(amount)} USD"


def _items(items: list[Mapping[str, Any]]) -> str:
    if not items:
        return "<p>No options selected yet.</p>"
    rows = []
    for item in items:
        booking = item["booking"]
        status = BOOKING_LABELS.get(booking["status"] if booking else None, "Unknown status")
        if booking and booking["status"] == "confirmed":
            price = f"{_money(booking['booked_price']['amount'])} (booked price)"
        else:
            price = f"{_money(item['price']['amount'])} (estimate)"
        restrictions = "; ".join(_e(r) for r in item["restrictions"]) or "None"
        rows.append(
            "<tr>"
            f"<td>{_e(_when(item['starts_at']))}<br>to {_e(_when(item['ends_at']))}</td>"
            f"<td>{_e(item['title'])}<br><span class=note>{_e(item['category'])}, "
            f"{_e(item['destination'])}</span></td>"
            f"<td class=num>{price}</td>"
            f"<td>{_e(status)}</td>"
            f"<td class=note>{restrictions}</td>"
            "</tr>"
        )
    return (
        "<table><thead><tr><th>When (local time)</th><th>Option</th><th class=num>Price</th>"
        "<th>Booking</th><th>Restrictions</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table>"
    )


def _budget(budget: Mapping[str, Any]) -> str:
    rows = [
        ("Budget", budget["budget"]),
        ("Confirmed (booked prices)", budget["confirmed"]),
        ("At risk (bookings not settled yet)", budget["at_risk"]),
        ("Estimates (not booked; prices may change)", budget["estimate"]),
        ("Worst case total", budget["worst_case"]),
        ("Remaining after worst case", budget["remaining_worst_case"]),
    ]
    body = "".join(
        f"<tr><td>{_e(label)}</td><td class=num>{_money(v)}</td></tr>" for label, v in rows
    )
    percent = budget["worst_case_percent_of_budget"]
    share = f"<p class=note>Worst case is {_e(percent)}% of the budget.</p>" if percent else ""
    return f"<table><tbody>{body}</tbody></table>{share}"


def _issues(issues: list[Mapping[str, Any]]) -> str:
    if not issues:
        return "<p>No open issues.</p>"
    return "<ul>" + "".join(f"<li>{_e(i['message'])}</li>" for i in issues) + "</ul>"


def render_html(snapshot: Mapping[str, Any]) -> bytes:
    trip = snapshot["trip"]
    destinations = "".join(
        f"<li>{_e(d['name'])}: {_e(d['starts_on'])} to {_e(d['ends_on'])}</li>"
        for d in trip["destinations"]
    )
    page = (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        f"<title>{_e(trip['name'])}: trip summary</title>"
        f"<style>{STYLE}</style></head><body>"
        f"<h1>{_e(trip['name'])}</h1>"
        f"<p class=meta>Trip information as of {_e(_as_of(snapshot['as_of']))}, "
        f"trip version {_e(snapshot['trip_version'])}. Later changes to the trip are not "
        "reflected in this document.</p>"
        f"<p>{_e(trip['travelers'])} travelers from {_e(trip['origin'])}, "
        f"{_e(trip['starts_on'])} to {_e(trip['ends_on'])}. All amounts in USD.</p>"
        f"<h2>Destinations</h2><ul>{destinations}</ul>"
        f"<h2>Itinerary</h2>{_items(snapshot['items'])}"
        f"<h2>Costs</h2>{_budget(snapshot['budget'])}"
        f"<h2>Open issues</h2>{_issues(snapshot['issues'])}"
        "<p class=note>Booked prices are the prices the provider accepted. Estimates are the "
        "last quoted prices and are not guaranteed.</p>"
        "</body></html>\n"
    )
    return page.encode("utf-8")
