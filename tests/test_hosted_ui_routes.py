from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from community_scout.interfaces.hosted_ui import mount_hosted_ui


def test_get_run_search_redirects_home_instead_of_405() -> None:
    app = FastAPI()
    mount_hosted_ui(app)
    client = TestClient(app)
    response = client.get("/run-search", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
