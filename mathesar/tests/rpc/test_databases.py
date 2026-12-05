"""
This file tests the databases RPC functions.

Fixtures:
    rf(pytest-django): Provides mocked `Request` objects.
    monkeypatch(pytest): Lets you monkeypatch an object for testing.
"""
from contextlib import contextmanager

import pytest

from config.database_config import POSTGRES_ENGINE, PostgresConfig
from mathesar.models.base import Database, Server
from mathesar.models.users import User
from mathesar.rpc.databases import base


def _make_request(rf):
    request = rf.post('/api/rpc/v0/', data={})
    request.user = User(username='alice', password='pass1234')
    return request


def _internal_config():
    return PostgresConfig(
        dbname='mathesar_django',
        engine=POSTGRES_ENGINE,
        host='localhost',
        port=5432,
        role='mathesar',
        password='password',
        sslmode='prefer',
    )


def _make_database(name, host='localhost', port=5432):
    server = Server.objects.create(host=host, port=port)
    return Database.objects.create(name=name, server=server)


def _mock_user_connection(monkeypatch, database_id, username='alice'):
    @contextmanager
    def mock_connect(db_id, user):
        if db_id == database_id and user.username == username:
            yield 'user-conn'
        else:
            raise AssertionError('incorrect parameters passed')
    monkeypatch.setattr(base, 'connect', mock_connect)


def _internal_config_without_port():
    return PostgresConfig(
        dbname='mathesar_django',
        engine=POSTGRES_ENGINE,
        host='localhost',
        port=None,
        role='mathesar',
        password='password',
        sslmode='prefer',
    )


def _mock_delete_dependencies(
    monkeypatch, database, *, owner_oid=10, owns=True,
    role_privileges=(True, True), drop_error=None, internal_config=None,
    member_of_owner=None, owner_changed_during_drop=False,
):
    """Mock the connections and wrappers `base.delete` uses.

    Returns the recorded transfer calls, drop calls and connections.
    """
    if internal_config is None:
        internal_config = _internal_config
    internal_role_oid = 12345
    if member_of_owner is None:
        member_of_owner = owner_oid == internal_role_oid
    transfer_calls = []
    drop_calls = []
    connections = []
    member_checks = []
    restore_calls = []
    _mock_user_connection(monkeypatch, database.id)
    monkeypatch.setattr(
        base, 'get_internal_database_config', internal_config
    )
    monkeypatch.setattr(
        base,
        'get_database',
        lambda conn: {
            'oid': 16384,
            'name': database.name,
            'owner_oid': owner_oid,
            'current_role_priv': ['CONNECT'],
            'current_role_owns': owns,
        },
    )
    monkeypatch.setattr(
        base, 'get_role_oid', lambda rolename, conn: internal_role_oid
    )
    monkeypatch.setattr(
        base, 'get_role_privileges', lambda rolename, conn: role_privileges
    )

    def mock_is_member_of(member_oid, role_oid, conn):
        member_checks.append((member_oid, role_oid, conn))
        return member_of_owner

    monkeypatch.setattr(base, 'is_role_member_of', mock_is_member_of)
    monkeypatch.setattr(
        base,
        'transfer_database_ownership',
        lambda new_owner_oid, conn: transfer_calls.append((new_owner_oid, conn)),
    )

    def mock_restore(expected_owner_oid, new_owner_oid, conn):
        restore_calls.append((expected_owner_oid, new_owner_oid, conn))
        return not owner_changed_during_drop

    monkeypatch.setattr(
        base, 'transfer_database_ownership_if_owner', mock_restore
    )

    def mock_drop(database_name, conn):
        drop_calls.append((database_name, conn))
        if drop_error is not None:
            raise drop_error

    monkeypatch.setattr(base, 'drop_database_by_name', mock_drop)

    @contextmanager
    def mock_mathesar_connection(**kwargs):
        conn = f"conn-{kwargs['dbname']}"
        connections.append((kwargs, conn))
        yield conn

    monkeypatch.setattr(base, 'mathesar_connection', mock_mathesar_connection)
    return {
        'internal_role_oid': internal_role_oid,
        'transfer_calls': transfer_calls,
        'drop_calls': drop_calls,
        'connections': connections,
        'member_checks': member_checks,
        'restore_calls': restore_calls,
    }


def test_delete_database_on_internal_server(rf, monkeypatch):
    database = _make_database('user_db')
    request = _make_request(rf)
    mocks = _mock_delete_dependencies(monkeypatch, database)

    base.delete(database_id=database.id, request=request)

    assert mocks['transfer_calls'] == [
        (mocks['internal_role_oid'], 'conn-user_db')
    ]
    assert mocks['connections'][0][0] == {
        'host': 'localhost',
        'port': 5432,
        'dbname': 'user_db',
        'user': 'mathesar',
        'password': 'password',
        'sslmode': 'prefer',
        'application_name': 'mathesar.rpc.databases.base.delete',
    }
    assert mocks['drop_calls'] == [('user_db', 'conn-mathesar_django')]
    assert mocks['connections'][1][0]['dbname'] == 'mathesar_django'
    assert mocks['connections'][1][0]['user'] == 'mathesar'
    assert not Database.objects.filter(id=database.id).exists()


def test_delete_database_on_another_server(rf, monkeypatch):
    database = _make_database('user_db', host='other.example.com')
    request = _make_request(rf)
    monkeypatch.setattr(
        base, 'get_internal_database_config', _internal_config
    )

    with pytest.raises(
        Exception, match='Only databases on the internal server can be deleted.'
    ):
        base.delete(database_id=database.id, request=request)

    assert Database.objects.filter(id=database.id).exists()


def test_delete_internal_database(rf, monkeypatch):
    database = _make_database('mathesar_django')
    request = _make_request(rf)
    monkeypatch.setattr(
        base, 'get_internal_database_config', _internal_config
    )

    with pytest.raises(
        Exception, match='Only databases on the internal server can be deleted.'
    ):
        base.delete(database_id=database.id, request=request)

    assert Database.objects.filter(id=database.id).exists()


def test_delete_database_not_owned_by_current_role(rf, monkeypatch):
    database = _make_database('user_db')
    request = _make_request(rf)
    _mock_user_connection(monkeypatch, database.id)
    monkeypatch.setattr(
        base, 'get_internal_database_config', _internal_config
    )
    monkeypatch.setattr(
        base,
        'get_database',
        lambda conn: {
            'oid': 16384,
            'name': 'user_db',
            'owner_oid': 10,
            'current_role_priv': ['CONNECT'],
            'current_role_owns': False,
        },
    )
    transfer_calls = []
    monkeypatch.setattr(
        base,
        'transfer_database_ownership',
        lambda new_owner_oid, conn: transfer_calls.append((new_owner_oid, conn)),
    )
    drop_calls = []
    monkeypatch.setattr(
        base,
        'drop_database_by_name',
        lambda database_name, conn: drop_calls.append((database_name, conn)),
    )

    with pytest.raises(
        Exception, match='The current role does not own the database.'
    ):
        base.delete(database_id=database.id, request=request)

    assert transfer_calls == []
    assert drop_calls == []
    assert Database.objects.filter(id=database.id).exists()


def test_delete_database_with_omitted_server_port(rf, monkeypatch):
    database = _make_database('user_db', port=None)
    request = _make_request(rf)
    mocks = _mock_delete_dependencies(monkeypatch, database)

    base.delete(database_id=database.id, request=request)

    assert mocks['transfer_calls'] == [
        (mocks['internal_role_oid'], 'conn-user_db')
    ]
    assert mocks['drop_calls'] == [('user_db', 'conn-mathesar_django')]
    assert not Database.objects.filter(id=database.id).exists()


def test_delete_database_with_omitted_internal_port(rf, monkeypatch):
    database = _make_database('user_db')
    request = _make_request(rf)
    mocks = _mock_delete_dependencies(
        monkeypatch, database,
        internal_config=_internal_config_without_port,
    )

    base.delete(database_id=database.id, request=request)

    assert mocks['transfer_calls'] == [
        (mocks['internal_role_oid'], 'conn-user_db')
    ]
    assert mocks['drop_calls'] == [('user_db', 'conn-mathesar_django')]
    assert not Database.objects.filter(id=database.id).exists()


def test_delete_database_on_different_port(rf, monkeypatch):
    database = _make_database('user_db', port=5433)
    request = _make_request(rf)
    _mock_delete_dependencies(monkeypatch, database)

    with pytest.raises(
        Exception, match='Only databases on the internal server can be deleted.'
    ):
        base.delete(database_id=database.id, request=request)

    assert Database.objects.filter(id=database.id).exists()


def test_delete_database_restores_ownership_when_drop_fails(rf, monkeypatch):
    database = _make_database('user_db')
    request = _make_request(rf)
    mocks = _mock_delete_dependencies(
        monkeypatch, database, drop_error=RuntimeError('drop failed')
    )

    with pytest.raises(Exception, match='drop failed'):
        base.delete(database_id=database.id, request=request)

    assert mocks['transfer_calls'] == [
        (mocks['internal_role_oid'], 'conn-user_db')
    ]
    assert mocks['restore_calls'] == [
        (mocks['internal_role_oid'], 10, 'conn-user_db')
    ]
    assert mocks['drop_calls'] == [('user_db', 'conn-mathesar_django')]
    assert mocks['connections'][2][0]['dbname'] == 'user_db'
    assert Database.objects.filter(id=database.id).exists()


def test_delete_database_rejects_when_internal_role_cannot_transfer(
    rf, monkeypatch
):
    database = _make_database('user_db')
    request = _make_request(rf)
    mocks = _mock_delete_dependencies(
        monkeypatch, database, role_privileges=(False, False)
    )

    with pytest.raises(
        Exception,
        match='The internal role cannot transfer ownership of the database.',
    ):
        base.delete(database_id=database.id, request=request)

    assert mocks['transfer_calls'] == []
    assert mocks['drop_calls'] == []
    assert Database.objects.filter(id=database.id).exists()


def test_delete_database_when_internal_role_owns_database(rf, monkeypatch):
    database = _make_database('user_db')
    request = _make_request(rf)
    mocks = _mock_delete_dependencies(
        monkeypatch, database, owner_oid=12345, role_privileges=(False, True)
    )

    base.delete(database_id=database.id, request=request)

    assert mocks['transfer_calls'] == [
        (mocks['internal_role_oid'], 'conn-user_db')
    ]
    assert mocks['drop_calls'] == [('user_db', 'conn-mathesar_django')]
    assert not Database.objects.filter(id=database.id).exists()


def test_delete_database_rejects_when_pgport_differs_from_internal_port(
    rf, monkeypatch
):
    database = _make_database('user_db', port=None)
    request = _make_request(rf)
    monkeypatch.setenv('PGPORT', '5433')
    mocks = _mock_delete_dependencies(monkeypatch, database)

    with pytest.raises(
        Exception, match='Only databases on the internal server can be deleted.'
    ):
        base.delete(database_id=database.id, request=request)

    assert mocks['transfer_calls'] == []
    assert mocks['drop_calls'] == []
    assert Database.objects.filter(id=database.id).exists()


def test_delete_database_with_pgport_matching_internal_port(rf, monkeypatch):
    database = _make_database('user_db', port=None)
    request = _make_request(rf)
    monkeypatch.setenv('PGPORT', '5432')
    mocks = _mock_delete_dependencies(monkeypatch, database)

    base.delete(database_id=database.id, request=request)

    assert mocks['transfer_calls'] == [
        (mocks['internal_role_oid'], 'conn-user_db')
    ]
    assert mocks['drop_calls'] == [('user_db', 'conn-mathesar_django')]
    assert not Database.objects.filter(id=database.id).exists()


def test_delete_database_with_pgport_and_omitted_ports(rf, monkeypatch):
    database = _make_database('user_db', port=None)
    request = _make_request(rf)
    monkeypatch.setenv('PGPORT', '5433')
    mocks = _mock_delete_dependencies(
        monkeypatch, database,
        internal_config=_internal_config_without_port,
    )

    base.delete(database_id=database.id, request=request)

    assert mocks['transfer_calls'] == [
        (mocks['internal_role_oid'], 'conn-user_db')
    ]
    assert mocks['drop_calls'] == [('user_db', 'conn-mathesar_django')]
    assert not Database.objects.filter(id=database.id).exists()


def test_delete_database_with_explicit_port_ignores_pgport(rf, monkeypatch):
    database = _make_database('user_db', port=5432)
    request = _make_request(rf)
    monkeypatch.setenv('PGPORT', '5433')
    mocks = _mock_delete_dependencies(monkeypatch, database)

    base.delete(database_id=database.id, request=request)

    assert mocks['transfer_calls'] == [
        (mocks['internal_role_oid'], 'conn-user_db')
    ]
    assert mocks['drop_calls'] == [('user_db', 'conn-mathesar_django')]
    assert not Database.objects.filter(id=database.id).exists()


def test_delete_database_when_internal_role_inherits_ownership(
    rf, monkeypatch
):
    database = _make_database('user_db')
    request = _make_request(rf)
    mocks = _mock_delete_dependencies(
        monkeypatch, database,
        role_privileges=(False, True), member_of_owner=True,
    )

    base.delete(database_id=database.id, request=request)

    assert mocks['member_checks'] == [
        (mocks['internal_role_oid'], 10, 'conn-user_db')
    ]
    assert mocks['transfer_calls'] == [
        (mocks['internal_role_oid'], 'conn-user_db')
    ]
    assert mocks['drop_calls'] == [('user_db', 'conn-mathesar_django')]
    assert not Database.objects.filter(id=database.id).exists()


def test_delete_database_rejects_when_internal_role_not_member_of_owner(
    rf, monkeypatch
):
    database = _make_database('user_db')
    request = _make_request(rf)
    mocks = _mock_delete_dependencies(
        monkeypatch, database,
        role_privileges=(False, True), member_of_owner=False,
    )

    with pytest.raises(
        Exception,
        match='The internal role cannot transfer ownership of the database.',
    ):
        base.delete(database_id=database.id, request=request)

    assert mocks['transfer_calls'] == []
    assert mocks['drop_calls'] == []
    assert Database.objects.filter(id=database.id).exists()
