from psycopg import sql

from db import connection as db_conn


def get_database(conn):
    return db_conn.exec_msar_func(conn, 'get_current_database_info').fetchone()[0]


def drop_database(database_oid, conn):
    cursor = conn.cursor()
    conn.autocommit = True
    drop_database_query = db_conn.exec_msar_func(
        conn,
        'drop_database_query',
        database_oid
    ).fetchone()[0]
    cursor.execute(sql.SQL(drop_database_query))
    cursor.close()
    conn.autocommit = False


def drop_database_by_name(database_name, conn):
    conn.autocommit = True
    conn.execute(
        sql.SQL('DROP DATABASE {}').format(sql.Identifier(database_name))
    )
    conn.autocommit = False


def create_database(database_name, conn, owner=None):
    """Use the given connection to create a database."""
    conn.autocommit = True
    stmt = sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database_name))
    if owner is not None:
        stmt += sql.SQL(' OWNER {}').format(sql.Identifier(owner))
    conn.execute(stmt)
    conn.autocommit = False
