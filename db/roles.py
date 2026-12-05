import json
from psycopg import sql

from db import connection as db_conn


def list_roles(conn):
    return db_conn.exec_msar_func(conn, 'list_roles').fetchone()[0]


def get_current_role_from_db(conn):
    return db_conn.exec_msar_func(conn, 'get_current_role').fetchone()[0]


def list_db_priv(conn):
    return db_conn.exec_msar_func(conn, 'list_db_priv').fetchone()[0]


def list_schema_privileges(schema_oid, conn):
    return db_conn.exec_msar_func(
        conn, 'list_schema_privileges', schema_oid
    ).fetchone()[0]


def list_table_privileges(table_oid, conn):
    return db_conn.exec_msar_func(
        conn, 'list_table_privileges', table_oid
    ).fetchone()[0]


def create_role(rolename, password, login, conn):
    return db_conn.exec_msar_func(
        conn, 'create_role', rolename, password, login
    ).fetchone()[0]


def create_init_login_role(rolename, password, conn):
    """Create a role without relying on msar schema."""
    stmt = sql.SQL('CREATE USER {} ENCRYPTED PASSWORD {}').format(
        sql.Identifier(rolename),
        sql.Literal(password),
    )
    conn.execute(stmt)


def drop_role(role_oid, conn):
    db_conn.exec_msar_func(conn, 'drop_role', role_oid)


def set_members_to_role(parent_role_oid, members, conn):
    return db_conn.exec_msar_func(
        conn, 'set_members_to_role', parent_role_oid, members
    ).fetchone()[0]


def get_role_oid(rolename, conn):
    return conn.execute(
        "SELECT oid FROM pg_catalog.pg_roles WHERE rolname = %s",
        (rolename,),
    ).fetchone()[0]


def get_role_privileges(rolename, conn):
    """
    Get whether a role is a superuser and has CREATEDB privilege.

    Returns a tuple of (is_superuser, has_createdb).
    """
    return conn.execute(
        "SELECT rolsuper, rolcreatedb FROM pg_catalog.pg_roles"
        " WHERE rolname = %s",
        (rolename,),
    ).fetchone()


def is_role_member_of(member_oid, role_oid, conn):
    """
    Check whether a role is a member of another role, directly or
    indirectly. A role is a member of itself.
    """
    if member_oid == role_oid:
        return True
    return conn.execute(
        "WITH RECURSIVE members AS ("
        " SELECT member FROM pg_catalog.pg_auth_members WHERE roleid = %s"
        " UNION"
        " SELECT m.member FROM pg_catalog.pg_auth_members m"
        " JOIN members ON m.roleid = members.member"
        ")"
        " SELECT EXISTS (SELECT 1 FROM members WHERE member = %s)",
        (role_oid, member_oid),
    ).fetchone()[0]


def transfer_database_ownership_if_owner(expected_owner_oid, new_owner_oid, conn):
    """
    Transfer ownership of the current database to a new owner, but only
    if the database is still owned by the expected role.

    The ownership check and the transfer run in one transaction, with
    the database's catalog row locked, so a concurrent ownership
    transfer cannot slip in between them.

    Returns True if the ownership was transferred, False otherwise.
    """
    with conn.cursor() as cur:
        cur.execute(
            "SELECT datdba FROM pg_catalog.pg_database"
            " WHERE datname = pg_catalog.current_database() FOR UPDATE"
        )
        current_owner_oid = cur.fetchone()[0]
        if current_owner_oid != expected_owner_oid:
            return False
    transfer_database_ownership(new_owner_oid, conn)
    return True


def transfer_database_ownership(new_owner_oid, conn):
    return db_conn.exec_msar_func(
        conn, 'transfer_database_ownership', new_owner_oid
    ).fetchone()[0]


def transfer_schema_ownership(schema_oid, new_owner_oid, conn):
    return db_conn.exec_msar_func(
        conn, 'transfer_schema_ownership', schema_oid, new_owner_oid
    ).fetchone()[0]


def transfer_table_ownership(table_oid, new_owner_oid, conn):
    return db_conn.exec_msar_func(
        conn, 'transfer_table_ownership', table_oid, new_owner_oid
    ).fetchone()[0]


def replace_database_privileges_for_roles(conn, privileges):
    return db_conn.exec_msar_func(
        conn, 'replace_database_privileges_for_roles', json.dumps(privileges)
    ).fetchone()[0]


def replace_schema_privileges_for_roles(conn, schema_oid, privileges):
    return db_conn.exec_msar_func(
        conn, 'replace_schema_privileges_for_roles',
        schema_oid, json.dumps(privileges)
    ).fetchone()[0]


def replace_table_privileges_for_roles(conn, table_oid, privileges):
    return db_conn.exec_msar_func(
        conn, 'replace_table_privileges_for_roles',
        table_oid, json.dumps(privileges)
    ).fetchone()[0]
