"""Run the `make demo-*` scenarios against the in-process test servers. No worker runs here,
so `settle` performs one pass of the worker's sweeps itself, a little in the future so that
retries scheduled after a backoff are due."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings as AppSettings
from app.db import make_engine, make_session_factory
from app.providers.client import ProviderClient
from app.providers.deps import make_provider_client
from app.worker import run_document_sweep, run_sweep
from scripts.demo.harness import Env, Report, Scenario
from tests.support.app_server import APP_TEST_DATABASE_URL

pytestmark = pytest.mark.integration


class InProcessEnv(Env):
    def __init__(
        self,
        api_url: str,
        control: httpx.Client,
        sessions: sessionmaker[Session],
        provider: ProviderClient,
        settings: AppSettings,
    ) -> None:
        super().__init__(api_url, control)
        self.sessions, self.provider, self.settings = sessions, provider, settings

    def settle(self, done: Callable[[], bool], timeout: float = 30) -> bool:
        for _ in range(5):
            if done():
                return True
            later = datetime.now(UTC) + timedelta(seconds=3)  # past the app's first backoff
            run_sweep(self.sessions, self.provider, self.settings, now=later)
            run_document_sweep(self.sessions, self.settings, now=later)
        return done()


@pytest.fixture
def scenario_env(
    app_url: str, clean_app_db: None, control: httpx.Client, app_settings: AppSettings
) -> Iterator[InProcessEnv]:
    engine = make_engine(APP_TEST_DATABASE_URL)
    with make_provider_client(app_settings) as provider:
        env = InProcessEnv(
            f"{app_url}/api", control, make_session_factory(engine), provider, app_settings
        )
        yield env
        env.close()
    engine.dispose()


RunScenario = Callable[[str, Scenario], Report]


@pytest.fixture
def run_scenario(scenario_env: InProcessEnv) -> RunScenario:
    def run(title: str, scenario: Scenario) -> Report:
        report = Report(title)
        scenario(scenario_env, report)
        return report

    return run
