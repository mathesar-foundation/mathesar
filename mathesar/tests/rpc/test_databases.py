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


def test_delete_database_on_internal_server(rf, monkeypatch):
    database = _make_database('user_db')
    request = _make_request(rf)
    _internal_role_oid = 12345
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
            'current_role_owns': True,
        },
    )
    monkeypatch.setattr(
        base, 'get_role_oid', lambda rolename, conn: _internal_role_oid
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
    connections = []

    @contextmanager
    def mock_mathesar_connection(**kwargs):
        conn = f"conn-{kwargs['dbname']}"
        connections.append((kwargs, conn))
        yield conn

    monkeypatch.setattr(base, 'mathesar_connection', mock_mathesar_connection)

    base.delete(database_id=database.id, request=request)

    assert transfer_calls == [(_internal_role_oid, 'conn-user_db')]
    assert connections[0][0] == {
        'host': 'localhost',
        'port': 5432,
        'dbname': 'user_db',
        'user': 'mathesar',
        'password': 'password',
        'sslmode': 'prefer',
        'application_name': 'mathesar.rpc.databases.base.delete',
    }
    assert drop_calls == [('user_db', 'conn-mathesar_django')]
    assert connections[1][0]['dbname'] == 'mathesar_django'
    assert connections[1][0]['user'] == 'mathesar'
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
