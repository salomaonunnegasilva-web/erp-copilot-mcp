import os

from erp_copilot.config import Settings, get_settings, load_dotenv


def test_dotenv_loads_without_overriding_real_env(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# comment\nMAX_ROWS=42\nexport EMBEDDING_PROVIDER='hash'\nSTATEMENT_TIMEOUT_MS=1234\n")
    monkeypatch.delenv("MAX_ROWS", raising=False)
    monkeypatch.setenv("STATEMENT_TIMEOUT_MS", "999")
    load_dotenv(str(env))
    assert os.environ["MAX_ROWS"] == "42"
    assert os.environ["EMBEDDING_PROVIDER"] == "hash"
    assert os.environ["STATEMENT_TIMEOUT_MS"] == "999"  # real environment wins
    monkeypatch.delenv("MAX_ROWS")


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", "erp.example.com, localhost:*")
    monkeypatch.setenv("OAUTH_REQUIRED_SCOPES", "erp.read,erp.search")
    monkeypatch.setenv("MCP_DEV_TOKEN", "x" * 20)
    get_settings.cache_clear()
    s = get_settings()
    assert s.allowed_hosts == ["erp.example.com", "localhost:*"]
    assert s.oauth_required_scopes == ["erp.read", "erp.search"]
    assert s.auth_enabled is True
    assert Settings().auth_enabled is False
