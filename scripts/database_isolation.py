"""PostgreSQL database-level isolation for independently owned services.

Each service database must grant CONNECT only to its own runtime role (and
explicitly approved backup roles). PostgreSQL grants CONNECT to PUBLIC by
default; without revoking that privilege, separate database names alone do
not prevent a peer service role from opening a session on the same cluster.
"""
from __future__ import annotations

import re
from collections.abc import Iterable

from psycopg import sql

_ROLE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class DatabaseIsolationError(RuntimeError):
    """A service runtime role violates the database ownership boundary."""


def _validate_role(role: str, label: str) -> str:
    value = role.strip()
    if not _ROLE.fullmatch(value):
        raise DatabaseIsolationError(f"{label} contains an invalid PostgreSQL role name")
    return value


def enforce_database_connect_isolation(
    conn,
    *,
    runtime_role: str,
    peer_roles: Iterable[str] = (),
    additional_allowed_roles: Iterable[str] = (),
    peer_database_names: Iterable[str] = (),
) -> dict[str, object]:
    """Revoke PUBLIC/peer CONNECT and allow only the owning runtime and approved roles.

    The migration connection must be a non-privileged owner of this service database. This function is called only by explicit
    production migration --apply commands that also grant the runtime role.
    """
    runtime = _validate_role(runtime_role, "runtime role")
    peers = sorted({_validate_role(role, "peer role") for role in peer_roles if role.strip()})
    extras = sorted(
        {_validate_role(role, "additional allowed role") for role in additional_allowed_roles if role.strip()}
    )
    peer_databases = sorted({name.strip() for name in peer_database_names if name.strip()})
    if runtime in peers:
        raise DatabaseIsolationError("runtime role cannot also be listed as a peer role")
    if runtime in extras:
        raise DatabaseIsolationError("runtime role cannot also be an additional backup role")
    if set(extras) & set(peers):
        raise DatabaseIsolationError("an allowed backup role cannot also be a peer role")

    with conn.transaction():
        migration_owner = conn.execute(
            """SELECT r.rolname, r.rolsuper, r.rolcreatedb, r.rolcreaterole,
                      r.rolreplication, r.rolbypassrls, r.rolcanlogin,
                      (d.datdba = r.oid) AS owns_database
               FROM pg_database d
               JOIN pg_roles r ON r.rolname = current_user
               WHERE d.datname = current_database()"""
        ).fetchone()
        if not migration_owner or not migration_owner["owns_database"] or not migration_owner["rolcanlogin"] or any(
            bool(migration_owner[key])
            for key in ("rolsuper", "rolcreatedb", "rolcreaterole", "rolreplication", "rolbypassrls")
        ):
            raise DatabaseIsolationError(
                "migration connection must be a non-privileged owner of only its service database"
            )

        owner_membership = conn.execute(
            """WITH RECURSIVE inherited(role_oid) AS (
                 SELECT oid FROM pg_roles WHERE rolname = current_user
                 UNION
                 SELECT am.roleid
                 FROM pg_auth_members am
                 JOIN inherited i ON am.member = i.role_oid
               )
               SELECT parent.rolname
               FROM pg_auth_members am
               JOIN pg_roles parent ON parent.oid = am.roleid
               WHERE am.member IN (SELECT role_oid FROM inherited)
               LIMIT 1"""
        ).fetchone()
        if owner_membership:
            raise DatabaseIsolationError("migration owner must not inherit other PostgreSQL roles")

        owner_membership = conn.execute(
            """WITH RECURSIVE inherited(role_oid) AS (
                 SELECT oid FROM pg_roles WHERE rolname = current_user
                 UNION
                 SELECT am.roleid
                 FROM pg_auth_members am
                 JOIN inherited i ON am.member = i.role_oid
               )
               SELECT parent.rolname
               FROM pg_auth_members am
               JOIN pg_roles parent ON parent.oid = am.roleid
               WHERE am.member IN (SELECT role_oid FROM inherited)
               LIMIT 1"""
        ).fetchone()
        if owner_membership:
            raise DatabaseIsolationError("migration owner must not inherit other PostgreSQL roles")

        peer_database_owners = conn.execute(
            """SELECT d.datname, r.rolname, r.rolsuper, r.rolcreatedb,
                      r.rolcreaterole, r.rolreplication, r.rolbypassrls,
                      r.rolcanlogin
               FROM pg_database d
               JOIN pg_roles r ON r.oid = d.datdba
               WHERE d.datname = ANY(%s)""",
            (peer_databases,),
        ).fetchall()
        owner_names = {row["rolname"] for row in peer_database_owners}
        if owner_names & ({migration_owner["rolname"], runtime} | set(peers) | set(extras)):
            raise DatabaseIsolationError(
                "migration, runtime and backup roles must not own another service database"
            )
        for owner in peer_database_owners:
            if (
                owner["rolsuper"] or owner["rolcreatedb"] or owner["rolcreaterole"]
                or owner["rolreplication"] or owner["rolbypassrls"] or not owner["rolcanlogin"]
            ):
                raise DatabaseIsolationError(
                    f"peer database owner {owner['rolname']!r} is privileged or invalid"
                )

        current = conn.execute(
            """SELECT d.datname, r.rolname, r.rolsuper, r.rolcreatedb,
                      r.rolcreaterole, r.rolreplication, r.rolbypassrls, r.rolcanlogin,
                      (d.datdba = r.oid) AS owns_database
               FROM pg_database d
               JOIN pg_roles r ON r.rolname = %s
               WHERE d.datname = current_database()""",
            (runtime,),
        ).fetchone()
        if not current:
            raise DatabaseIsolationError(f"runtime role {runtime!r} does not exist")
        if not current["rolcanlogin"] or any(
            bool(current[key])
            for key in ("rolsuper", "rolcreatedb", "rolcreaterole", "rolreplication", "rolbypassrls", "owns_database")
        ):
            raise DatabaseIsolationError(
                f"runtime role {runtime!r} must not be privileged or own the service database"
            )

        role_security = conn.execute(
            """SELECT r.rolname, r.rolsuper, r.rolcreatedb, r.rolcreaterole,
                      r.rolreplication, r.rolbypassrls, r.rolcanlogin,
                      (d.datdba = r.oid) AS owns_database
               FROM pg_roles r CROSS JOIN pg_database d
               WHERE d.datname = current_database()
                 AND r.rolname = ANY(%s)""",
            (peers + extras + sorted(owner_names),),
        ).fetchall()
        for role_info in role_security:
            if (
                role_info["rolsuper"] or role_info["rolcreatedb"]
                or role_info["rolcreaterole"] or role_info["rolreplication"]
                or role_info["rolbypassrls"] or not role_info["rolcanlogin"]
                or role_info["owns_database"]
            ):
                raise DatabaseIsolationError(
                    f"peer/backup role {role_info['rolname']!r} is privileged or owns this database"
                )
        for checked_role in [runtime, *sorted((set(peers) | owner_names) & {
            row["rolname"] for row in role_security
        }), *extras]:
            memberships = conn.execute(
                """WITH RECURSIVE inherited(role_oid) AS (
                     SELECT oid FROM pg_roles WHERE rolname = %s
                     UNION
                     SELECT am.roleid
                     FROM pg_auth_members am
                     JOIN inherited i ON am.member = i.role_oid
                   )
                   SELECT parent.rolname
                   FROM pg_auth_members am
                   JOIN pg_roles parent ON parent.oid = am.roleid
                   WHERE am.member IN (SELECT role_oid FROM inherited)
                   LIMIT 1""",
                (checked_role,),
            ).fetchone()
            if memberships:
                raise DatabaseIsolationError(
                    f"database role {checked_role!r} must not inherit other PostgreSQL roles"
                )

        existing = {
            row["rolname"]
            for row in conn.execute(
                "SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)",
                (peers + extras + sorted(owner_names),),
            ).fetchall()
        }
        missing_extras = set(extras) - existing
        if missing_extras:
            raise DatabaseIsolationError(
                "approved additional database roles do not exist: " + ", ".join(sorted(missing_extras))
            )

        database = sql.Identifier(current["datname"])
        conn.execute(
            sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(database)
        )
        effective_peers = sorted((set(peers) | owner_names) & existing)
        for peer in effective_peers:
            if peer in existing:
                conn.execute(
                    sql.SQL("REVOKE CONNECT ON DATABASE {} FROM {}").format(
                        database, sql.Identifier(peer)
                    )
                )
        conn.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                database, sql.Identifier(runtime)
            )
        )
        for role in extras:
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    database, sql.Identifier(role)
                )
            )

        public_connect = conn.execute(
            """SELECT EXISTS (
                 SELECT 1
                 FROM pg_database d
                 CROSS JOIN LATERAL aclexplode(
                   COALESCE(d.datacl, acldefault('d', d.datdba))
                 ) acl
                 WHERE d.datname = current_database()
                   AND acl.grantee = 0
                   AND acl.privilege_type = 'CONNECT'
               ) AS allowed"""
        ).fetchone()["allowed"]
        if public_connect:
            raise DatabaseIsolationError("PUBLIC still has CONNECT on the service database")

        for peer in effective_peers:
            if peer in existing and conn.execute(
                "SELECT has_database_privilege(%s, current_database(), 'CONNECT') AS allowed",
                (peer,),
            ).fetchone()["allowed"]:
                raise DatabaseIsolationError(
                    f"peer runtime role {peer!r} can still CONNECT to this service database"
                )

        if not conn.execute(
            "SELECT has_database_privilege(%s, current_database(), 'CONNECT') AS allowed",
            (runtime,),
        ).fetchone()["allowed"]:
            raise DatabaseIsolationError("owning runtime role was not granted CONNECT")

        for role in extras:
            if not conn.execute(
                "SELECT has_database_privilege(%s, current_database(), 'CONNECT') AS allowed",
                (role,),
            ).fetchone()["allowed"]:
                raise DatabaseIsolationError(f"approved role {role!r} was not granted CONNECT")

    return {
        "database": current["datname"],
        "runtime_role": runtime,
        "peer_roles_revoked": effective_peers,
        "migration_owner": migration_owner["rolname"],
        "peer_database_owners": sorted(owner_names),
        "additional_allowed_roles": extras,
        "public_connect": False,
    }
