from __future__ import annotations

import json

import httpx
import pytest

from community_scout.models import Community, SearchQuery
from community_scout.providers.base import MissingCredentialsError, ProviderError
from community_scout.providers.registry import create_discovery, create_enricher, provider_status
from tests.conftest import load_fixture, make_settings, mock_http

QUERIES = [SearchQuery(term="bass fishing", location="Texas", niche="fishing")]


def test_apify_runs_actor_polls_and_maps_items() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        path = request.url.path
        if path.endswith("/runs") and request.method == "POST":
            return httpx.Response(
                201, json={"data": {"id": "run1", "status": "RUNNING", "defaultDatasetId": "ds1"}}
            )
        if path.endswith("/actor-runs/run1"):
            return httpx.Response(
                200, json={"data": {"id": "run1", "status": "SUCCEEDED", "defaultDatasetId": "ds1"}}
            )
        if path.endswith("/datasets/ds1/items"):
            return httpx.Response(200, json=load_fixture("apify_items.json"))
        return httpx.Response(404)

    settings = make_settings(apify_token="apify-secret")
    provider = create_discovery("apify", settings, mock_http(handler))
    provider._sleep = lambda _: None  # type: ignore[attr-defined]
    result = provider.search(QUERIES, max_items=50, min_members=1000)

    start = calls[0]
    body = json.loads(start.content)
    assert start.url.params.get("waitForFinish") == "0"
    assert start.headers["authorization"] == "Bearer apify-secret"
    assert "topapi~facebook-groups-search-scraper" in start.url.path
    assert body["searchQueries"] == ["bass fishing"]
    assert body["locations"] == ["Texas"]
    assert body["maxItems"] == 50
    assert body["minMembers"] == 1000
    assert float(start.url.params["maxTotalChargeUsd"]) == pytest.approx(0.25)
    assert result.requests_made == 4

    assert len(result.communities) == 2
    bass, deer = result.communities
    assert bass.key == "bassanglerstx"
    assert bass.group_id == "437863180271381"
    assert bass.member_count == 79_692
    assert bass.posts_per_day == 15
    assert bass.privacy == "public"
    assert bass.locations == ["Dallas, Texas"]
    assert bass.details_included is True
    assert deer.member_count is None
    assert deer.privacy == "private"
    assert deer.details_included is False


def test_apify_cost_estimate_uses_details_price() -> None:
    provider = create_discovery("apify", make_settings())
    line = provider.estimate_cost(QUERIES, 1000)
    assert line.usd_low == pytest.approx(2.6)
    assert line.usd_high == pytest.approx(5.0)


def test_serpapi_maps_group_results_only() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=load_fixture("serpapi_response.json"))

    provider = create_discovery("serpapi", make_settings(serpapi_api_key="k"), mock_http(handler))
    result = provider.search(QUERIES, max_items=50)

    assert seen[0].url.params["q"] == "site:facebook.com/groups bass fishing Texas"
    assert seen[0].url.params["gl"] == "us"
    keys = [c.key for c in result.communities]
    assert keys == ["bassfishingusa", "123456789012345"]
    first, second = result.communities
    assert first.name == "Bass Fishing USA"
    assert first.member_count == 412_000
    assert first.posts_per_day == 80
    assert first.privacy == "public"
    assert second.member_count == 23_400
    assert second.privacy == "private"
    assert second.group_id == "123456789012345"


def test_brave_maps_results_and_strips_html() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-subscription-token"] == "brave-key"
        return httpx.Response(200, json=load_fixture("brave_response.json"))

    provider = create_discovery(
        "brave", make_settings(brave_search_api_key="brave-key"), mock_http(handler)
    )
    result = provider.search([SearchQuery(term="woodworking")], max_items=10)
    assert len(result.communities) == 1
    group = result.communities[0]
    assert group.snippet is not None and "<strong>" not in group.snippet
    assert group.member_count == 520_000
    assert group.posts_per_day == 150
    assert group.privacy == "public"


def test_scrapecreators_enriches_and_keeps_failures() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "sc-key"
        if "bad" in str(request.url):
            return httpx.Response(404, json={"success": False})
        return httpx.Response(200, json=load_fixture("scrapecreators_group.json"))

    enricher = create_enricher(
        "scrapecreators", make_settings(scrapecreators_api_key="sc-key"), mock_http(handler)
    )
    assert enricher is not None
    good = Community(
        key="bassfishingusa",
        name="Bass Fishing USA",
        url="https://www.facebook.com/groups/bassfishingusa/",
        source_provider="serpapi",
        member_count=412_000,
    )
    bad = good.model_copy(update={"key": "bad", "url": "https://www.facebook.com/groups/bad/"})
    result = enricher.enrich([good, bad])

    enriched, untouched = result.communities
    assert enriched.member_count == 412_386
    assert enriched.posts_per_day == 85.0
    assert enriched.group_id == "366190054572553"
    assert enriched.enriched_by == "scrapecreators"
    assert enriched.details_included is True
    assert untouched == bad
    assert len(result.warnings) == 1


def test_missing_key_raises_clear_error() -> None:
    provider = create_discovery("serpapi", make_settings())
    with pytest.raises(MissingCredentialsError, match="SERPAPI_API_KEY"):
        provider.search(QUERIES, max_items=5)


def test_bad_key_is_a_provider_error_without_leaking_it() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "Invalid API key"})

    provider = create_discovery(
        "serpapi", make_settings(serpapi_api_key="super-secret"), mock_http(handler)
    )
    with pytest.raises(ProviderError) as info:
        provider.search(QUERIES, max_items=5)
    assert "super-secret" not in str(info.value)


def test_http_retries_transient_errors() -> None:
    attempts = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] < 3:
            return httpx.Response(429)
        return httpx.Response(200, json=load_fixture("serpapi_response.json"))

    provider = create_discovery(
        "serpapi", make_settings(serpapi_api_key="k"), mock_http(handler, max_retries=3)
    )
    result = provider.search(QUERIES, max_items=5)
    assert attempts["n"] == 3
    assert result.communities


def test_unknown_provider_and_status() -> None:
    settings = make_settings(apify_token="x")
    with pytest.raises(ValueError, match="Unknown discovery provider"):
        create_discovery("tikhub", settings)
    assert create_enricher("none", settings) is None
    status = {(r["name"], r["role"]): r for r in provider_status(settings)}
    assert status[("apify", "discovery")]["configured"] is True
    assert status[("serpapi", "discovery")]["configured"] is False
    assert status[("fake", "discovery")]["active"] is True
