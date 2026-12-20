"""Each `make demo-*` scenario, run as a test: every step must observe what it expects."""

import pytest

from scripts.demo import lost_response, no_duplicates
from tests.scenarios.conftest import RunScenario

pytestmark = pytest.mark.integration


def test_lost_response_becomes_unknown_then_reconciles_to_one_booking(
    run_scenario: RunScenario,
) -> None:
    report = run_scenario(lost_response.TITLE, lost_response.run)
    assert report.ok, report.summary()


def test_concurrent_and_retried_bookings_make_one_provider_booking(
    run_scenario: RunScenario,
) -> None:
    report = run_scenario(no_duplicates.TITLE, no_duplicates.run)
    assert report.ok, report.summary()
