from __future__ import annotations

from community_scout.http import HttpError
from community_scout.providers.apify import (
    APIFY_BILLING_MSG,
    ApifyProvider,
    _apify_http_error,
    _billing_message_from_run,
)
from community_scout.providers.base import ProviderContext


def test_apify_http_error_detects_billing() -> None:
    err = HttpError("payment required", status_code=402, body="usage limit")
    assert _apify_http_error(err).args[0] == APIFY_BILLING_MSG


def test_billing_message_from_failed_run() -> None:
    msg = _billing_message_from_run({"status": "FAILED", "statusMessage": "Monthly usage exceeded"})
    assert msg == APIFY_BILLING_MSG


def test_account_usage_parses_limits() -> None:
    class FakeHttp:
        def get_json(self, url: str, **kwargs: object) -> dict:
            assert "users/me/limits" in url
            return {"data": {"currentUsageUsd": 2.5, "maxMonthlyUsageUsd": 20.0}}

    ctx = ProviderContext(name="apify", api_key="tok", options={}, http=FakeHttp(), pricing={})
    provider = ApifyProvider(ctx)
    usage = provider.account_usage()
    assert usage["used_usd"] == 2.5
    assert usage["limit_usd"] == 20.0
