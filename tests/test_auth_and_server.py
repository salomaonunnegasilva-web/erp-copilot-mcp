import asyncio
import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from starlette.testclient import TestClient

from erp_copilot.auth import DevTokenVerifier, JWTTokenVerifier, build_auth, scopes_from_claims
from erp_copilot.config import Settings
from erp_copilot.server import create_server

ISSUER, AUDIENCE = "https://idp.example.com/", "https://erp-copilot.example.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeJWKS:
    def get_signing_key_from_jwt(self, token):
        return SimpleNamespace(key=KEY.public_key())


def make_token(**overrides):
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "user-42",
        "azp": "claude",
        "iat": now,
        "exp": now + 600,
        "scope": "erp.read openid",
    }
    claims.update(overrides)
    return jwt.encode(claims, KEY, algorithm="RS256")


def verify(token, scopes=("erp.read",)):
    v = JWTTokenVerifier(ISSUER, AUDIENCE, "unused", list(scopes), jwks_client=FakeJWKS())
    return asyncio.run(v.verify_token(token))


def test_jwt_valid_token():
    at = verify(make_token())
    assert at.subject == "user-42" and at.client_id == "claude" and "erp.read" in at.scopes


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "someone-else"},
        {"iss": "https://evil.example.com/"},
        {"exp": int(time.time()) - 3600},
        {"scope": "openid"},
    ],
)
def test_jwt_rejections(overrides):
    assert verify(make_token(**overrides)) is None


def test_jwt_garbage_token():
    assert verify("not-a-jwt") is None


def test_scope_claim_variants():
    assert scopes_from_claims({"scp": ["a", "b"], "permissions": ["c"], "scope": "d a"}) == ["a", "b", "c", "d"]


def test_dev_token_verifier():
    v = DevTokenVerifier("x" * 24)
    assert asyncio.run(v.verify_token("x" * 24)).subject == "dev-user"
    assert asyncio.run(v.verify_token("y" * 24)) is None
    with pytest.raises(ValueError):
        DevTokenVerifier("short")


def test_build_auth_modes():
    assert build_auth(Settings()) == (None, None)
    verifier, auth = build_auth(Settings(dev_token="t" * 20))
    assert isinstance(verifier, DevTokenVerifier) and str(auth.resource_server_url).startswith("http://localhost:8000")
    verifier, auth = build_auth(
        Settings(
            oauth_issuer=ISSUER,
            oauth_jwks_url="https://idp.example.com/jwks",
            oauth_audience=AUDIENCE,
            oauth_required_scopes=["erp.read"],
        )
    )
    assert isinstance(verifier, JWTTokenVerifier) and auth.required_scopes == ["erp.read"]


def test_all_tools_registered_and_read_only():
    tools = asyncio.run(create_server(Settings()).list_tools())
    assert {t.name for t in tools} == {
        "list_tables",
        "describe_table",
        "run_readonly_query",
        "get_open_orders",
        "get_low_stock",
        "get_customer_summary",
        "search_documents",
    }
    for t in tools:
        assert t.annotations.read_only_hint is True and t.annotations.destructive_hint is False
        assert t.description and t.input_schema["type"] == "object"


def test_http_transport_requires_bearer_token():
    token = "dev-token-0123456789abcdef"
    app = create_server(Settings(dev_token=token)).streamable_http_app()
    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}},
    }
    accept = {"Accept": "application/json, text/event-stream"}
    with TestClient(app, base_url="http://localhost:8000") as client:
        r = client.post("/mcp", json=init, headers=accept)
        assert r.status_code == 401
        assert "resource_metadata" in r.headers["www-authenticate"]
        assert client.post("/mcp", json=init, headers={**accept, "Authorization": "Bearer wrong"}).status_code == 401
        assert client.post("/mcp", json=init, headers={**accept, "Authorization": f"Bearer {token}"}).status_code == 200
        prm = client.get("/.well-known/oauth-protected-resource").json()
        assert prm["resource"] == "http://localhost:8000"
        assert client.get("/healthz").json()["status"] == "ok"


def test_audit_events_can_go_to_stderr(capsys):
    from erp_copilot.audit import write_event

    write_event({"tool": "list_tables", "status": "ok"}, path="-")
    assert '"tool": "list_tables"' in capsys.readouterr().err
