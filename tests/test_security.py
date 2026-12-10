"""Tests de seguretat: SSRF a callbacks, força bruta i capçaleres."""
import dataclasses

import pytest
from fastapi.testclient import TestClient

from app.main import app, auth, settings
from app.printer import callback_host_ok

H = {"X-API-Key": "secret"}


@pytest.fixture()
def client():
    auth._fails.clear()
    with TestClient(app) as c:
        yield c
    auth._fails.clear()


def _strict():
    return dataclasses.replace(settings, callback_allow_private=False)


def test_callback_blocks_internal_hosts():
    s = _strict()
    for url in ("http://127.0.0.1/x", "http://localhost/x", "http://169.254.169.254/latest",
                "http://10.0.0.5/x", "http://192.168.1.10/x", "http://[::1]/x"):
        assert not callback_host_ok(url, s), url


def test_callback_allowlist():
    s = dataclasses.replace(_strict(), callback_allowed_hosts=("localhost",))
    assert callback_host_ok("http://localhost/x", s)


def test_failed_auth_is_rate_limited(client):
    codes = [client.get("/api/me", headers={"X-API-Key": "bad"}).status_code for _ in range(settings.auth_fail_limit + 3)]
    assert 429 in codes


def test_security_headers(client):
    r = client.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "default-src" in r.headers["content-security-policy"]
