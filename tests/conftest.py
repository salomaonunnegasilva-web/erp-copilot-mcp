import psycopg
import pytest

from erp_copilot.config import get_settings


def _db_ready() -> bool:
    try:
        with psycopg.connect(get_settings().database_url, connect_timeout=3) as conn:
            conn.execute("SELECT 1 FROM docs.chunks LIMIT 1")
        return True
    except Exception:
        return False


DB_READY = _db_ready()


def pytest_collection_modifyitems(config, items):
    if DB_READY:
        return
    skip = pytest.mark.skip(reason="needs Postgres with db/init loaded and `erp-copilot ingest` run")
    for item in items:
        if "db" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def audit_log(tmp_path, monkeypatch):
    """Send audit events to a per-test file."""
    path = tmp_path / "audit.jsonl"
    monkeypatch.setenv("AUDIT_LOG_PATH", str(path))
    get_settings.cache_clear()
    yield path
    get_settings.cache_clear()
