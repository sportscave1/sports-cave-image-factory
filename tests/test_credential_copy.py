import sys
from types import SimpleNamespace

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

import credential_copy_api as api
import shared_credentials as credentials


@pytest.fixture
def setup(monkeypatch):
    user = {"id": "fixture", "role": "worker", "page_permissions": ["credential_instagram"]}
    audits = []
    monkeypatch.setitem(sys.modules, "os_accounts", SimpleNamespace(
        DEFAULT_STORE=SimpleNamespace(get_user=lambda _: dict(user)),
        is_admin=lambda u: u.get("role") == "admin",
        is_reporting_owner=lambda u: u.get("owner", False),
        permission_keys=lambda u: u.get("page_permissions", []),
    ))
    monkeypatch.setitem(sys.modules, "files_upload_api", SimpleNamespace(
        _request_user=lambda r, **kw: dict(user),
        _same_origin=lambda r: r.headers.get("origin") == str(r.base_url).rstrip("/"),
        FilesUploadError=type("FilesUploadError", (Exception,), {}),
    ))
    monkeypatch.setattr(credentials, "record_credential_audit", lambda *a, **kw: audits.append((a, kw)))
    monkeypatch.setenv("IG_PASSWORD", "fixture </script> λ ' \" &\npassword")
    monkeypatch.setenv("IG_USERNAME", "fixture-user")
    monkeypatch.setenv("ADOBE_PASSWORD", "different-fixture")
    app = Starlette(routes=[Route(path, fn, methods=methods) for path, fn, methods in api.ROUTES])
    return TestClient(app), user, audits


def test_exact_selected_fields_and_no_secret_in_page(setup):
    client, _, audits = setup
    page = client.get("/api/os/credentials/instagram/copy")
    assert page.status_code == 200
    assert "fixture-user" not in page.text and "fixture </script>" not in page.text
    for field, expected in (("password", "fixture </script> λ ' \" &\npassword"), ("username", "fixture-user")):
        response = client.post(f"/api/os/credentials/instagram/copy/{field}", headers={"Origin": "http://testserver"})
        assert response.json() == {"value": expected}
        assert response.headers["cache-control"] == "private, no-store"
        assert audits[-1][0][2] == "instagram"
        assert audits[-1][1]["field"] == field


def test_revoked_and_other_service_denied(setup):
    client, user, _ = setup
    headers = {"Origin": "http://testserver"}
    assert client.post("/api/os/credentials/adobe/copy/password", headers=headers).status_code == 403
    user["page_permissions"] = []
    assert client.post("/api/os/credentials/instagram/copy/password", headers=headers).status_code == 403
    assert client.get("/api/os/credentials/instagram/copy").status_code == 403


@pytest.mark.parametrize("origin", [None, "https://untrusted.example"])
def test_requires_same_origin_post(setup, origin):
    client, _, audits = setup
    response = client.post("/api/os/credentials/instagram/copy/password", headers={"Origin": origin} if origin else {})
    assert response.status_code == 403
    assert not audits
    assert client.get("/api/os/credentials/instagram/copy/password").status_code == 405


def test_unconfigured_and_invalid_field(setup, monkeypatch):
    client, _, _ = setup
    monkeypatch.delenv("IG_PASSWORD")
    headers = {"Origin": "http://testserver"}
    assert client.post("/api/os/credentials/instagram/copy/password", headers=headers).status_code == 404
    assert client.post("/api/os/credentials/instagram/copy/token", headers=headers).status_code == 400


def test_mygov_stays_owner_only(setup):
    client, user, _ = setup
    user["role"] = "admin"
    assert client.get("/api/os/credentials/mygov/copy").status_code == 403


def test_legacy_session_still_works_for_shared_credentials(setup):
    client, user, _ = setup
    user.update(id="legacy-master-admin", role="admin")
    assert client.get("/api/os/credentials/instagram/copy").status_code == 200
    assert client.get("/api/os/credentials/mygov/copy").status_code == 403
