import pytest

from erp_copilot.db_init import DEV_PASSWORD, init_db, resolve_readonly_password

REMOTE = "postgresql://owner:secret@ep-example-123.eu-central-1.aws.neon.tech/erp?sslmode=require"


def test_dev_password_only_for_local_databases():
    assert resolve_readonly_password("postgresql://erp_admin:erp_admin@localhost:5432/erp", None) == DEV_PASSWORD
    assert resolve_readonly_password("postgresql://erp_admin@/erp?host=/tmp/pg", None) == DEV_PASSWORD
    with pytest.raises(SystemExit, match="READONLY_PASSWORD is required"):
        resolve_readonly_password(REMOTE, None)


def test_remote_password_must_be_long():
    with pytest.raises(SystemExit, match="at least 16"):
        resolve_readonly_password(REMOTE, "short")
    assert resolve_readonly_password(REMOTE, "a-long-random-password-123") == "a-long-random-password-123"


@pytest.mark.db
def test_init_db_is_idempotent_on_a_loaded_database():
    result = init_db(password=DEV_PASSWORD)
    assert result["schema_already_loaded"] is True
    assert result["applied"] == ["00_extensions_roles.sql"]
