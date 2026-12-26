"""Baseline: the schema as it was before migrations were introduced (commit 160eea5).

Frozen on purpose: never edit it to follow models.py. Databases created before Alembic are
brought to this shape by db_migrate.py and then stamped with this revision.

Revision ID: 0001
Revises:
Create Date: 2026-12-26
"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("email", sa.String(), nullable=True),
        sa.Column("phone", sa.String(), nullable=True),
        sa.Column("phone_verified", sa.Boolean(), nullable=False),
        sa.Column("firebase_uid", sa.String(), nullable=True),
        sa.Column("auth_provider", sa.String(), nullable=False),
        sa.Column("password_hash", sa.String(), nullable=True),
        sa.Column("preferred_language", sa.String(), nullable=True),
        sa.Column("fcm_token", sa.String(), nullable=True),
        sa.Column("is_online", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.Column("token_version", sa.Integer(), nullable=False),
        sa.Column("failed_login_attempts", sa.Integer(), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_users_id", "users", ["id"])
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_phone", "users", ["phone"], unique=True)
    op.create_index("ix_users_firebase_uid", "users", ["firebase_uid"], unique=True)

    op.create_table(
        "pending_calls",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("room_id", sa.String(), nullable=False),
        sa.Column("caller_id", sa.Integer(), nullable=False),
        sa.Column("caller_name", sa.String(), nullable=False),
        sa.Column("caller_language", sa.String(), nullable=False),
        sa.Column("callee_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.Column("answered", sa.Boolean(), nullable=True),
    )
    op.create_index("ix_pending_calls_id", "pending_calls", ["id"])

    op.create_table(
        "call_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("room_id", sa.String(), nullable=False),
        sa.Column("caller_id", sa.Integer(), nullable=False),
        sa.Column("callee_id", sa.Integer(), nullable=False),
        sa.Column("caller_name", sa.String(), nullable=False),
        sa.Column("callee_name", sa.String(), nullable=False),
        sa.Column("caller_language", sa.String(), nullable=False),
        sa.Column("callee_language", sa.String(), nullable=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_call_records_id", "call_records", ["id"])
    op.create_index("ix_call_records_room_id", "call_records", ["room_id"])

    op.create_table(
        "blocked_users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("blocker_id", sa.Integer(), nullable=False),
        sa.Column("blocked_phone", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
    )
    op.create_index("ix_blocked_users_id", "blocked_users", ["id"])
    op.create_index("ix_blocked_users_blocker_id", "blocked_users", ["blocker_id"])


def downgrade() -> None:
    for table in ("blocked_users", "call_records", "pending_calls", "users"):
        op.drop_table(table)
