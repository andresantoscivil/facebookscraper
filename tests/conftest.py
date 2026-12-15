from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from community_scout.audience.profile import AudienceProfile, load_audience
from community_scout.config import Secrets, Settings, load_settings
from community_scout.http import HttpClient
from community_scout.service import ScoutService
from community_scout.storage.sqlite import SqliteStore

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(ROOT)
    for var in (
        "APIFY_TOKEN",
        "SERPAPI_API_KEY",
        "BRAVE_SEARCH_API_KEY",
        "SCRAPECREATORS_API_KEY",
        "SCOUT_PROVIDER",
        "SCOUT_ENRICHER",
        "SCOUT_MAX_SPEND_USD",
        "SCOUT_CONFIG",
        "SCOUT_HOME",
        "CURSOR_APP_ID",
        "VERCEL",
        "CURSOR_APP_IDENTITY_ISSUER",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("SCOUT_DB_PATH", str(tmp_path / "scout.db"))


@pytest.fixture
def profile() -> AudienceProfile:
    return load_audience("us_men_35_plus", ROOT / "config/audiences")


def make_settings(**secrets: Any) -> Settings:
    return load_settings(ROOT / "config/settings.yaml", Secrets(_env_file=None, **secrets))


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return make_settings(scout_db_path=str(tmp_path / "scout.db"))


@pytest.fixture
def service(settings: Settings) -> ScoutService:
    return ScoutService(settings, store=SqliteStore(":memory:"))


Handler = Callable[[httpx.Request], httpx.Response]


def mock_http(handler: Handler, max_retries: int = 2) -> HttpClient:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return HttpClient(max_retries=max_retries, client=client, sleep=lambda _: None)
