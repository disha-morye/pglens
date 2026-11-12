import pytest

from pglens.connection import (
    ReadOnlyGuardError,
    assert_read_only,
    fetch_all,
    normalize_sql,
    strip_literals,
)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "select count(*) from pg_stat_statements",
        "WITH top AS (SELECT 1) SELECT * FROM top",
        "EXPLAIN SELECT 1",
        "EXPLAIN ANALYZE SELECT 1",
        "SHOW statement_timeout",
        "values (1, 2)",
        "SELECT 'delete from users'",
        "SELECT 1 /* a comment with insert */ ; ",
        "SELECT 1; -- trailing comment",
    ],
)
def test_allowed_statements(sql):
    assert assert_read_only(sql) is not None


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO t VALUES (1)",
        "UPDATE t SET a = 1",
        "DELETE FROM t",
        "DROP TABLE t",
        "ALTER TABLE t ADD COLUMN c int",
        "CREATE TABLE t(a int)",
        "TRUNCATE t",
        "SET statement_timeout = 100",
        "SELECT 1; DROP TABLE t",
        "EXPLAIN ANALYZE DELETE FROM t",
        "SELECT pg_terminate_backend(123)",
        "SELECT set_config('x', 'y', false)",
        "SELECT nextval('seq')",
        "VACUUM",
    ],
)
def test_rejected_statements(sql):
    with pytest.raises(ReadOnlyGuardError):
        assert_read_only(sql)


def test_empty_statement_rejected():
    with pytest.raises(ReadOnlyGuardError):
        assert_read_only("   ")


def test_literal_stripping():
    assert "delete" not in normalize_sql("SELECT * FROM t WHERE note = 'delete'")


def test_stacked_statements_rejected_even_with_literals():
    with pytest.raises(ReadOnlyGuardError):
        assert_read_only("SELECT 'x; DROP TABLE t'; DROP TABLE t")


class _FakeCursor:
    def __init__(self, rows, description):
        self._rows = rows
        self._description = description

    @property
    def description(self):
        return self._description

    def execute(self, sql, params=None):
        self.executed = (sql, params)

    def fetchall(self):
        return self._rows

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeConn:
    def __init__(self, rows, columns, description):
        desc = []
        for name in columns:
            class _D:
                pass
            d = _D()
            d.name = name
            desc.append(d)
        self._cursor = _FakeCursor(rows, desc)

    def cursor(self):
        return self._cursor


def test_fetch_all_returns_dicts():
    conn = _FakeConn(
        [("a", 1), ("b", 2)],
        ["letter", "num"],
        [None, None],
    )
    rows = fetch_all(conn, "SELECT letter, num FROM t")
    assert rows == [{"letter": "a", "num": 1}, {"letter": "b", "num": 2}]


def test_fetch_all_rejects_write():
    with pytest.raises(ReadOnlyGuardError):
        fetch_all(_FakeConn([], ["x"], [None]), "DELETE FROM t")
