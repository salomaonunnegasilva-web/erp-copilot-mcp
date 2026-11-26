"""Settings, read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache


def load_dotenv(path: str = ".env") -> None:
    """Minimal .env loader (KEY=VALUE lines). Real environment variables always win."""
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key, value = key.strip().removeprefix("export ").strip(), value.strip().strip("'\"")
            if key and key not in os.environ:
                os.environ[key] = value


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def _bool(name: str, default: bool = False) -> bool:
    value = _env(name)
    return default if value is None else value.strip().lower() in {"1", "true", "yes", "on"}


def _list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in (_env(name, default) or "").split(",") if item.strip()]


def _allowed_hosts() -> list[str]:
    """Hosts accepted in the Host header (DNS-rebinding protection). On Render, the service's public
    hostname (RENDER_EXTERNAL_HOSTNAME, set by the platform) is added automatically."""
    hosts = _list("MCP_ALLOWED_HOSTS", "localhost:*,127.0.0.1:*")
    platform_host = _env("RENDER_EXTERNAL_HOSTNAME")
    if platform_host:
        hosts += [h for h in (platform_host, f"{platform_host}:*") if h not in hosts]
    return hosts


@dataclass(frozen=True)
class Settings:
    # Database: the server only ever uses the read-only role. The admin URL is for ingestion and eval oracles.
    database_url: str = "postgresql://copilot_ro:copilot_ro@localhost:5432/erp"
    admin_database_url: str = "postgresql://erp_admin:erp_admin@localhost:5432/erp"
    readonly_role: str = "copilot_ro"
    statement_timeout_ms: int = 5000
    max_rows: int = 200

    # Documents and retrieval
    docs_dir: str = "docs/sample"
    embedding_provider: str = "hash"  # hash | openai | local
    embedding_dim: int = 384
    openai_embedding_model: str = "text-embedding-3-small"
    local_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    # Audit
    audit_log_path: str = "logs/audit.jsonl"

    # Remote (streamable HTTP) transport
    http_host: str = "127.0.0.1"
    http_port: int = 8000
    public_url: str = "http://localhost:8000"
    allowed_hosts: list[str] = field(default_factory=lambda: ["localhost:*", "127.0.0.1:*"])
    allow_insecure_http: bool = False

    # Auth: either a static dev token, or OAuth 2.1 JWT access tokens validated against your IdP's JWKS.
    dev_token: str | None = None
    oauth_issuer: str | None = None
    oauth_audience: str | None = None
    oauth_jwks_url: str | None = None
    oauth_required_scopes: list[str] = field(default_factory=list)

    # Evals
    evals_dir: str = "evals"

    @property
    def auth_enabled(self) -> bool:
        return bool(self.dev_token or (self.oauth_issuer and self.oauth_jwks_url))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv(os.environ.get("ERP_COPILOT_ENV_FILE", ".env"))
    d = Settings()
    return Settings(
        database_url=_env("DATABASE_URL", d.database_url),
        admin_database_url=_env("ADMIN_DATABASE_URL", d.admin_database_url),
        readonly_role=_env("READONLY_ROLE", d.readonly_role),
        statement_timeout_ms=int(_env("STATEMENT_TIMEOUT_MS", str(d.statement_timeout_ms))),
        max_rows=int(_env("MAX_ROWS", str(d.max_rows))),
        docs_dir=_env("DOCS_DIR", d.docs_dir),
        embedding_provider=_env("EMBEDDING_PROVIDER", d.embedding_provider).lower(),
        embedding_dim=int(_env("EMBEDDING_DIM", str(d.embedding_dim))),
        openai_embedding_model=_env("OPENAI_EMBEDDING_MODEL", d.openai_embedding_model),
        local_embedding_model=_env("LOCAL_EMBEDDING_MODEL", d.local_embedding_model),
        audit_log_path=_env("AUDIT_LOG_PATH", d.audit_log_path),
        http_host=_env("MCP_HOST", d.http_host),
        http_port=int(_env("MCP_PORT", str(d.http_port))),
        public_url=_env("MCP_PUBLIC_URL") or _env("RENDER_EXTERNAL_URL") or d.public_url,
        allowed_hosts=_allowed_hosts(),
        allow_insecure_http=_bool("ALLOW_INSECURE_HTTP", False),
        dev_token=_env("MCP_DEV_TOKEN"),
        oauth_issuer=_env("OAUTH_ISSUER"),
        oauth_audience=_env("OAUTH_AUDIENCE"),
        oauth_jwks_url=_env("OAUTH_JWKS_URL"),
        oauth_required_scopes=_list("OAUTH_REQUIRED_SCOPES"),
        evals_dir=_env("EVALS_DIR", d.evals_dir),
    )
