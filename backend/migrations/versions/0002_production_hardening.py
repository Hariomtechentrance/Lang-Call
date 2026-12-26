"""Production hardening: indexes for call lookups, one block per number, account suspension.

Each step checks first, so it is safe on databases that already have some of these
(e.g. tables created from models.py before migrations existed).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-26
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

INDEXES = [
    # (name, table, columns, unique)
    ("ix_pending_calls_room_id", "pending_calls", ["room_id"], False),       # every call/socket lookup
    ("ix_pending_calls_callee_id", "pending_calls", ["callee_id"], False),   # "any calls for me?"
    ("ix_pending_calls_created_at", "pending_calls", ["created_at"], False), # hourly clean-up
    ("ix_call_records_caller_id", "call_records", ["caller_id"], False),     # call history
    ("ix_call_records_callee_id", "call_records", ["callee_id"], False),
    ("uq_blocked_users_blocker_phone", "blocked_users", ["blocker_id", "blocked_phone"], True),
]


# Databases from older app versions got users.phone through a plain ALTER TABLE, so they never
# got its unique index: nothing stopped two accounts sharing a number, and lookups were slow
USER_INDEXES = [("ix_users_phone", "phone"), ("ix_users_email", "email"), ("ix_users_firebase_uid", "firebase_uid")]


def _existing_indexes(table: str) -> set:
    return {ix["name"] for ix in sa.inspect(op.get_bind()).get_indexes(table)}


def _unique_on(table: str, column: str) -> bool:
    insp = sa.inspect(op.get_bind())
    return any(ix["column_names"] == [column] and ix.get("unique") for ix in insp.get_indexes(table)) or \
        any(uc["column_names"] == [column] for uc in insp.get_unique_constraints(table))


def upgrade() -> None:
    bind = op.get_bind()
    user_cols = {c["name"] for c in sa.inspect(bind).get_columns("users")}
    if "disabled_at" not in user_cols:
        op.add_column("users", sa.Column("disabled_at", sa.DateTime(timezone=True), nullable=True))

    # A number blocked twice (a double tap before this rule existed) would stop the unique index
    op.execute(
        "DELETE FROM blocked_users WHERE id NOT IN "
        "(SELECT keep FROM (SELECT MIN(id) AS keep FROM blocked_users GROUP BY blocker_id, blocked_phone) AS k)"
    )
    for name, table, cols, unique in INDEXES:
        if name not in _existing_indexes(table):
            op.create_index(name, table, cols, unique=unique)

    for name, column in USER_INDEXES:
        if _unique_on("users", column) or name in _existing_indexes("users"):
            continue
        dupes = bind.execute(sa.text(
            f"SELECT {column} FROM users WHERE {column} IS NOT NULL GROUP BY {column} HAVING COUNT(*) > 1"
        )).fetchall()
        if dupes:
            # Never delete accounts here: index without uniqueness and leave it for a person to sort out
            print(f"WARNING: {len(dupes)} value(s) of users.{column} are shared by several accounts; "
                  f"{name} created without the unique rule")
        op.create_index(name, "users", [column], unique=not dupes)


def downgrade() -> None:
    for name, table, _cols, _unique in reversed(INDEXES):
        if name in _existing_indexes(table):
            op.drop_index(name, table_name=table)
    with op.batch_alter_table("users") as batch:
        batch.drop_column("disabled_at")
