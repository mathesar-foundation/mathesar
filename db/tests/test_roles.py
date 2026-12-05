import json
from unittest.mock import patch
from db import connection, roles


def test_list_roles():
    with patch.object(connection, 'exec_msar_func') as mock_exec:
        mock_exec.return_value.fetchone = lambda: ('a', 'b')
        result = roles.list_roles('conn')
    mock_exec.assert_called_once_with('conn', 'list_roles')
    assert result == 'a'


def test_list_schema_privileges():
    with patch.object(connection, 'exec_msar_func') as mock_exec:
        mock_exec.return_value.fetchone = lambda: ('a', 'b')
        result = roles.list_schema_privileges(123456, 'conn')
    mock_exec.assert_called_once_with('conn', 'list_schema_privileges', 123456)
    assert result == 'a'


def test_replace_database_privileges_for_roles():
    priv_spec = [{"role_oid": 1234, "privileges": ["CONNECT", "CREATE"]}]
    with patch.object(connection, 'exec_msar_func') as mock_exec:
        mock_exec.return_value.fetchone = lambda: ('a', 'b')
        result = roles.replace_database_privileges_for_roles('conn', priv_spec)
    mock_exec.assert_called_once_with(
        'conn', 'replace_database_privileges_for_roles', json.dumps(priv_spec)
    )
    assert result == 'a'


def test_replace_schema_privileges_for_roles():
    schema_oid = 12345
    priv_spec = [{"role_oid": 1234, "privileges": ["UPDATE", "CREATE"]}]
    with patch.object(connection, 'exec_msar_func') as mock_exec:
        mock_exec.return_value.fetchone = lambda: ('a', 'b')
        result = roles.replace_schema_privileges_for_roles(
            'conn', schema_oid, priv_spec
        )
    mock_exec.assert_called_once_with(
        'conn', 'replace_schema_privileges_for_roles',
        schema_oid, json.dumps(priv_spec)
    )
    assert result == 'a'


class _FakeCursor:
    """A minimal stand-in for a psycopg cursor."""

    def __init__(self, conn, row):
        self._conn = conn
        self.row = row

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, query, params=None):
        self._conn.executed.append((query, params))
        return self

    def fetchone(self):
        return self.row


class _FakeConn:
    """A minimal stand-in for a psycopg connection."""

    def __init__(self, row):
        self.row = row
        self.executed = []

    def execute(self, query, params=None):
        self.executed.append((query, params))
        return self

    def fetchone(self):
        return self.row

    def cursor(self):
        return _FakeCursor(self, self.row)


def test_is_role_member_of_self():
    conn = _FakeConn(row=(True,))
    assert roles.is_role_member_of(123, 123, conn) is True
    assert conn.executed == []


def test_is_role_member_of_member():
    conn = _FakeConn(row=(True,))
    assert roles.is_role_member_of(12345, 10, conn) is True
    assert conn.executed[0][1] == (10, 12345)
    assert 'pg_auth_members' in conn.executed[0][0]


def test_is_role_member_of_non_member():
    conn = _FakeConn(row=(False,))
    assert roles.is_role_member_of(12345, 10, conn) is False


def test_transfer_database_ownership_if_owner_when_owner_matches():
    conn = _FakeConn(row=(12345,))
    with patch.object(roles, 'transfer_database_ownership') as mock_transfer:
        result = roles.transfer_database_ownership_if_owner(12345, 10, conn)
    assert result is True
    mock_transfer.assert_called_once_with(10, conn)
    assert 'FOR UPDATE' in conn.executed[0][0]


def test_transfer_database_ownership_if_owner_when_owner_changed():
    conn = _FakeConn(row=(999,))
    with patch.object(roles, 'transfer_database_ownership') as mock_transfer:
        result = roles.transfer_database_ownership_if_owner(12345, 10, conn)
    assert result is False
    mock_transfer.assert_not_called()
