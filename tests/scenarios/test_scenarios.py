"""Each `make demo-*` scenario, run as a test: every step must observe what it expects."""

import pytest

from scripts.demo import (
    document_recovery,
    edit_conflict,
    lost_response,
    no_duplicates,
    permissions,
    price_change,
    supplier_down,
)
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


def test_changed_terms_need_confirmation_and_booked_price_is_kept(
    run_scenario: RunScenario,
) -> None:
    report = run_scenario(price_change.TITLE, price_change.run)
    assert report.ok, report.summary()


def test_a_stale_save_is_refused_with_current_state_and_nothing_is_lost(
    run_scenario: RunScenario,
) -> None:
    report = run_scenario(edit_conflict.TITLE, edit_conflict.run)
    assert report.ok, report.summary()


def test_viewer_and_outsider_get_exactly_their_access(run_scenario: RunScenario) -> None:
    report = run_scenario(permissions.TITLE, permissions.run)
    assert report.ok, report.summary()


def test_a_failing_supplier_gives_partial_results_and_a_down_provider_says_so(
    run_scenario: RunScenario,
) -> None:
    report = run_scenario(supplier_down.TITLE, supplier_down.run)
    assert report.ok, report.summary()


def test_documents_wait_for_the_worker_and_a_damaged_file_is_never_served(
    run_scenario: RunScenario,
) -> None:
    report = run_scenario(document_recovery.TITLE, document_recovery.run)
    assert report.ok, report.summary()
