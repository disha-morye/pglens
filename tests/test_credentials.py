import pytest

from pglens.credentials import (
    CredentialError,
    describe_dsn,
    mask_dsn,
    resolve_dsn,
)


def test_explicit_dsn_wins():
    assert resolve_dsn("postgresql://u:p@db1/prod", env={}) == "postgresql://u:p@db1/prod"


def test_pglens_dsn_env():
    env = {"PGLENS_DSN": "postgresql://u:p@db1:5433/app"}
    assert resolve_dsn(env=env) == "postgresql://u:p@db1:5433/app"


def test_component_env():
    env = {"PGHOST": "localhost", "PGUSER": "disha", "PGDATABASE": "app",
           "PGPORT": "5433", "PGPASSWORD": "secret"}
    dsn = resolve_dsn(env=env)
    assert dsn.startswith("postgresql://disha:secret@localhost:5433/app")


def test_component_env_special_chars_escaped():
    env = {"PGHOST": "localhost", "PGUSER": "me@corp", "PGDATABASE": "app",
           "PGPASSWORD": "p@ss/w0rd"}
    dsn = resolve_dsn(env=env)
    assert "me%40corp" in dsn
    assert "p%40ss%2Fw0rd" in dsn


def test_missing_credentials_raise():
    with pytest.raises(CredentialError):
        resolve_dsn(env={"PGHOST": "localhost"})


def test_mask_dsn_url():
    assert mask_dsn("postgresql://me:supersecret@db:5432/app") == "postgresql://me:****@db:5432/app"


def test_mask_dsn_keyword():
    assert mask_dsn("host=db user=me password=supersecret dbname=app") == (
        "host=db user=me password=**** dbname=app"
    )


def test_mask_dsn_no_password_url():
    assert mask_dsn("postgresql://me@db/app") == "postgresql://me@db/app"


def test_describe_dsn_url():
    info = describe_dsn("postgresql://me:pw@db.example.com:5433/shop")
    assert info["host"] == "db.example.com"
    assert info["port"] == 5433
    assert info["database"] == "shop"
    assert info["user"] == "me"
    assert "password" not in info
