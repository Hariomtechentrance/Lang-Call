"""Brings the database up to date at server start-up.

  • Empty database          → every migration runs (tables are created).
  • Database from before Alembic (has tables but no alembic_version)
                            → the old in-place fixes below bring it to the baseline (0001),
                              it is stamped 0001, then the newer migrations run.
  • Up-to-date database     → nothing happens.

On PostgreSQL an advisory lock makes sure only one server instance migrates at a time
(during a deploy the new instance starts while the old one is still running).
Migrations must stay additive (new columns nullable, new tables, new indexes) so the old
instance keeps working against the new schema until it is replaced.
"""
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text

import models
from database import Base, engine
from phone_utils import to_e164

logger = logging.getLogger(__name__)

BASELINE = "0001"
_LOCK_KEY = 7283740001   # any constant shared by all instances of this app
_HERE = Path(__file__).resolve().parent


def _alembic_config(connection) -> Config:
    cfg = Config(str(_HERE / "alembic.ini"))
    cfg.set_main_option("script_location", str(_HERE / "migrations"))
    cfg.attributes["connection"] = connection
    return cfg


def upgrade_database() -> None:
    with engine.connect() as conn:
        postgres = conn.dialect.name == "postgresql"
        if postgres:
            conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _LOCK_KEY})
            conn.commit()
        try:
            tables = set(inspect(conn).get_table_names())
            cfg = _alembic_config(conn)
            if "users" in tables and "alembic_version" not in tables:
                logger.info("Database predates migrations: upgrading it in place to the baseline")
                _legacy_to_baseline(conn)
                conn.commit()
                command.stamp(cfg, BASELINE)
                conn.commit()
            command.upgrade(cfg, "head")
            conn.commit()
        finally:
            if postgres:
                conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": _LOCK_KEY})
                conn.commit()


def _legacy_to_baseline(conn) -> None:
    """The in-place schema fixes the server used to run at every start (before Alembic)."""
    # Tables added in later app versions (call_records, blocked_users …)
    Base.metadata.create_all(bind=conn)

    inspector = inspect(conn)
    existing = {col["name"] for col in inspector.get_columns("users")}
    additions = []
    for col, ddl in [
        ("phone", "VARCHAR"),
        ("fcm_token", "VARCHAR"),
        ("is_online", "BOOLEAN DEFAULT FALSE"),
        ("token_version", "INTEGER NOT NULL DEFAULT 0"),
        ("failed_login_attempts", "INTEGER NOT NULL DEFAULT 0"),
        ("locked_until", "TIMESTAMP WITH TIME ZONE"),
        ("phone_verified", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("firebase_uid", "VARCHAR"),
        ("auth_provider", "VARCHAR NOT NULL DEFAULT 'legacy'"),
    ]:
        if col not in existing:
            additions.append(f"ALTER TABLE users ADD COLUMN {col} {ddl}")
    cr_cols = {col["name"] for col in inspector.get_columns("call_records")}
    if "status" not in cr_cols:
        additions.append("ALTER TABLE call_records ADD COLUMN status VARCHAR DEFAULT 'completed'")
    for sql in additions:
        conn.execute(text(sql))
        logger.info(f"Migration: {sql}")

    # email and password_hash became optional (phone-only / Google-only accounts)
    if conn.dialect.name == "sqlite":
        cols = conn.execute(text("PRAGMA table_info(users)")).fetchall()   # cid,name,type,notnull,…
        notnull = {c[1]: c[3] for c in cols}
        if notnull.get("email") or notnull.get("password_hash"):
            # SQLite cannot drop NOT NULL in place: rebuild the table and copy the rows
            old_cols = [c[1] for c in cols]
            conn.execute(text("ALTER TABLE users RENAME TO users_old"))
            for (idx,) in conn.execute(text(
                    "SELECT name FROM sqlite_master WHERE type='index' "
                    "AND tbl_name='users_old' AND sql IS NOT NULL")).fetchall():
                conn.execute(text(f'DROP INDEX "{idx}"'))
            models.User.__table__.create(bind=conn)
            common = ", ".join(c.name for c in models.User.__table__.columns if c.name in old_cols)
            conn.execute(text(f"INSERT INTO users ({common}) SELECT {common} FROM users_old"))
            conn.execute(text("DROP TABLE users_old"))
            logger.info("Migration: users.email / users.password_hash now nullable (table rebuilt)")
    else:
        for col in ("email", "password_hash"):
            conn.execute(text(f"ALTER TABLE users ALTER COLUMN {col} DROP NOT NULL"))
    conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_firebase_uid ON users (firebase_uid)"))

    # Store every phone number in E.164 so lookups match verified Firebase numbers
    taken = {p for (p,) in conn.execute(text("SELECT phone FROM users WHERE phone LIKE '+%'")).fetchall()}
    for uid, phone in conn.execute(text(
            "SELECT id, phone FROM users WHERE phone IS NOT NULL AND phone NOT LIKE '+%'")).fetchall():
        e164 = to_e164(phone)
        if e164 and e164 not in taken:
            conn.execute(text("UPDATE users SET phone = :p WHERE id = :i"), {"p": e164, "i": uid})
            taken.add(e164)
    for bid, phone in conn.execute(text(
            "SELECT id, blocked_phone FROM blocked_users WHERE blocked_phone NOT LIKE '+%'")).fetchall():
        e164 = to_e164(phone)
        if e164:
            conn.execute(text("UPDATE blocked_users SET blocked_phone = :p WHERE id = :i"),
                         {"p": e164, "i": bid})
