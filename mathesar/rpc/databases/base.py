import os
from contextlib import suppress
from typing import Literal, TypedDict

from modernrpc.core import REQUEST_KEY

from config.database_config import get_internal_database_config, parse_port
from db.connection import mathesar_connection
from db.databases import drop_database_by_name, get_database
from db.roles import (
    get_role_oid,
    get_role_privileges,
    is_role_member_of,
    transfer_database_ownership,
    transfer_database_ownership_if_owner,
)
from mathesar.models.base import Database
from mathesar.rpc.utils import connect
from mathesar.rpc.decorators import mathesar_rpc_method


# The port libpq connects to when none is specified: the PGPORT
# environment variable, falling back to the compiled-in default.
DEFAULT_POSTGRES_PORT = 5432


def _effective_port(port):
    if port is not None:
        return port
    return parse_port(os.environ.get("PGPORT")) or DEFAULT_POSTGRES_PORT


class DatabaseInfo(TypedDict):
    """
    Information about a database current user privileges on it.

    Attributes:
        oid: The `oid` of the database on the server.
        name: The name of the database on the server.
        owner_oid: The `oid` of the owner of the database.
        current_role_priv: A list of privileges available to the user.
        current_role_owns: Whether the user is an owner of the database.
    """
    oid: int
    name: str
    owner_oid: int
    current_role_priv: list[Literal["CONNECT", "CREATE", "TEMPORARY"]]
    current_role_owns: bool

    @classmethod
    def from_dict(cls, d):
        return cls(
            oid=d["oid"],
            name=d["name"],
            owner_oid=d["owner_oid"],
            current_role_priv=d["current_role_priv"],
            current_role_owns=d["current_role_owns"]
        )


@mathesar_rpc_method(name="databases.get", auth="login")
def get(*, database_id: int, **kwargs) -> DatabaseInfo:
    """
    Get information about a database.

    Args:
        database_id: The Django id of the database.

    Returns:
        Information about the database, and the current user privileges.
    """
    user = kwargs.get(REQUEST_KEY).user
    with connect(database_id, user) as conn:
        db_info = get_database(conn)
    return DatabaseInfo.from_dict(db_info)


@mathesar_rpc_method(name="databases.delete")
def delete(*, database_id: int, **kwargs) -> None:
    """
    Drop a database from the internal server.

    The database must be on the internal server, and the requesting
    user must be a collaborator on it with a role that owns it.
    Ownership is transferred to the internal role before dropping.

    Args:
        database_id: The Django id of the database to delete.
    """
    user = kwargs.get(REQUEST_KEY).user
    database = Database.objects.get(id=database_id)
    conn_info = get_internal_database_config()
    if (
        database.server.host != conn_info.host
        or _effective_port(database.server.port)
        != _effective_port(conn_info.port)
        or database.name == conn_info.dbname
    ):
        raise ValueError("Only databases on the internal server can be deleted.")
    with connect(database_id, user) as conn:
        db_info = get_database(conn)
        if not db_info["current_role_owns"]:
            raise ValueError("The current role does not own the database.")
        internal_role_oid = get_role_oid(conn_info.role, conn)
    with mathesar_connection(
        host=conn_info.host,
        port=conn_info.port,
        dbname=database.name,
        user=conn_info.role,
        password=conn_info.password,
        sslmode=conn_info.sslmode,
        application_name="mathesar.rpc.databases.base.delete",
    ) as conn:
        # Transferring ownership requires the executing role to be a
        # superuser, or to own the database and have CREATEDB. Owning
        # includes being a member of the owner role. Membership in the
        # new owner is given, since the new owner is the internal role
        # itself. Reject here, before any change is made, when the
        # internal role cannot perform the transfer.
        is_superuser, has_createdb = get_role_privileges(conn_info.role, conn)
        owns_database = is_role_member_of(
            internal_role_oid, db_info["owner_oid"], conn
        )
        if not (is_superuser or (owns_database and has_createdb)):
            raise ValueError(
                "The internal role cannot transfer ownership of the database."
            )
        transfer_database_ownership(internal_role_oid, conn)
    try:
        with mathesar_connection(
            host=conn_info.host,
            port=conn_info.port,
            dbname=conn_info.dbname,
            user=conn_info.role,
            password=conn_info.password,
            sslmode=conn_info.sslmode,
            application_name="mathesar.rpc.databases.base.delete",
        ) as conn:
            drop_database_by_name(database.name, conn)
    except Exception:
        # The transfer already committed, so restore the original owner
        # to leave the database deletable — but only if the database
        # still belongs to the internal role, so a later ownership
        # transfer by someone else is not overwritten. The restore
        # itself is best-effort: the original error is what the caller
        # needs.
        with suppress(Exception):
            with mathesar_connection(
                host=conn_info.host,
                port=conn_info.port,
                dbname=database.name,
                user=conn_info.role,
                password=conn_info.password,
                sslmode=conn_info.sslmode,
                application_name="mathesar.rpc.databases.base.delete",
            ) as conn:
                transfer_database_ownership_if_owner(
                    internal_role_oid, db_info["owner_oid"], conn
                )
        raise
    database.delete()


@mathesar_rpc_method(name="databases.upgrade_sql")
def upgrade_sql(
        *, database_id: int, username: str = None, password: str = None
) -> None:
    """
    Install, Upgrade, or Reinstall the Mathesar SQL on a database.

    If no `username` and `password` are submitted, we will determine the
    role which owns the `msar` schema on the database, then use that role
    for the upgrade.

    Args:
        database_id: The Django id of the database.
        username: The username of the role used for upgrading.
        password: The password of the role used for upgrading.
    """
    database = Database.objects.get(id=database_id)
    database.install_sql(username=username, password=password)
