"""Bearer-token auth for the remote (streamable HTTP) transport.

The server acts as an OAuth 2.1 *resource server*: it publishes Protected Resource Metadata and
validates access tokens issued by your identity provider (Auth0, Okta, Entra ID, Keycloak, WorkOS...).
It never issues tokens itself. A static dev token is supported for local testing only.
"""

from __future__ import annotations

import hmac
from typing import Any

import anyio
import jwt
from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings

from .config import Settings


class DevTokenVerifier:
    """Accepts one static token. For local development and demos only."""

    def __init__(self, token: str, scopes: list[str] | None = None):
        if len(token) < 16:
            raise ValueError("MCP_DEV_TOKEN must be at least 16 characters.")
        self._token = token
        self._scopes = scopes or []

    async def verify_token(self, token: str) -> AccessToken | None:
        if hmac.compare_digest(token.encode(), self._token.encode()):
            return AccessToken(token=token, client_id="dev-client", scopes=self._scopes, subject="dev-user")
        return None


def scopes_from_claims(claims: dict[str, Any]) -> list[str]:
    """Collect scopes from the usual claim names: scope (RFC 8693), scp (Okta/Entra), permissions (Auth0)."""
    found: list[str] = []
    for key in ("scope", "scp", "permissions"):
        value = claims.get(key)
        if isinstance(value, str):
            found.extend(value.split())
        elif isinstance(value, list):
            found.extend(str(v) for v in value)
    return sorted(set(found))


class JWTTokenVerifier:
    """Validates RS256/ES256/PS256 JWT access tokens against the issuer's JWKS."""

    ALGORITHMS = ["RS256", "RS384", "RS512", "ES256", "ES384", "PS256"]

    def __init__(
        self,
        issuer: str,
        audience: str,
        jwks_url: str,
        required_scopes: list[str] | None = None,
        jwks_client: jwt.PyJWKClient | None = None,
    ):
        self.issuer = issuer
        self.audience = audience
        self.required_scopes = set(required_scopes or [])
        self._jwks = jwks_client or jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)

    async def verify_token(self, token: str) -> AccessToken | None:
        try:
            signing_key = await anyio.to_thread.run_sync(self._jwks.get_signing_key_from_jwt, token)
            claims = jwt.decode(
                token,
                signing_key.key,
                algorithms=self.ALGORITHMS,
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["exp", "iss", "aud"]},
                leeway=30,
            )
        except (jwt.PyJWTError, jwt.PyJWKClientError, ValueError):
            return None
        scopes = scopes_from_claims(claims)
        if not self.required_scopes.issubset(scopes):
            return None
        return AccessToken(
            token=token,
            client_id=str(claims.get("azp") or claims.get("client_id") or claims.get("cid") or "unknown"),
            scopes=scopes,
            expires_at=claims.get("exp"),
            subject=claims.get("sub"),
            resource=self.audience,
            claims={k: claims[k] for k in ("iss", "aud", "sub") if k in claims},
        )


def build_auth(settings: Settings) -> tuple[TokenVerifier | None, AuthSettings | None]:
    """Return (token_verifier, auth_settings) for MCPServer, or (None, None) when auth is not configured."""
    scopes = settings.oauth_required_scopes or None
    if settings.oauth_issuer and settings.oauth_jwks_url:
        verifier = JWTTokenVerifier(
            issuer=settings.oauth_issuer,
            audience=settings.oauth_audience or settings.public_url,
            jwks_url=settings.oauth_jwks_url,
            required_scopes=settings.oauth_required_scopes,
        )
        auth = AuthSettings(
            issuer_url=settings.oauth_issuer,
            resource_server_url=settings.public_url,
            required_scopes=scopes,
            validate_token_resource=False,  # the JWT verifier checks the audience itself
        )
        return verifier, auth
    if settings.dev_token:
        verifier = DevTokenVerifier(settings.dev_token, scopes=settings.oauth_required_scopes)
        auth = AuthSettings(
            issuer_url=settings.public_url,
            resource_server_url=settings.public_url,
            required_scopes=scopes,
            validate_token_resource=False,
        )
        return verifier, auth
    return None, None
