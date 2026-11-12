from unittest import mock

from click.testing import CliRunner

from pglens.cli import main
from pglens.credentials import CredentialError


def test_doctor_missing_credentials():
    runner = CliRunner(env={"PGLENS_DSN": ""})
    # ensure env vars are clean
    with mock.patch.dict("os.environ", {}, clear=True):
        result = runner.invoke(main, ["doctor"])
    assert result.exit_code == 2
    assert "no database credentials" in result.output


def test_doctor_connection_failure():
    runner = CliRunner()
    with mock.patch("pglens.cli.connect", side_effect=RuntimeError("boom")):
        result = runner.invoke(main, ["doctor", "--dsn", "postgresql://u:p@localhost/db"])
    assert result.exit_code == 1
    assert "could not connect" in result.output
    assert "boom" in result.output


def test_doctor_success():
    runner = CliRunner()

    class _FakeConn:
        def close(self):
            pass

    with mock.patch("pglens.cli.connect", return_value=_FakeConn()), mock.patch(
        "pglens.cli.fetch_all", return_value=[{"version": "PostgreSQL 16.3"}]
    ):
        result = runner.invoke(main, ["doctor", "--dsn", "postgresql://u:p@localhost/db"])
    assert result.exit_code == 0
    assert "connected (read-only)" in result.output
    assert "p@localhost" not in result.output
