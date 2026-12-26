"""Minutes: a balance on each account, a history of what changed it, and which mobile numbers
have had their free minutes.

Each step checks first, so it is safe on databases whose tables were created from models.py.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-26
"""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    user_cols = {c["name"] for c in insp.get_columns("users")}
    with op.batch_alter_table("users") as batch:
        if "balance_seconds" not in user_cols:
            batch.add_column(sa.Column("balance_seconds", sa.Integer(), nullable=False, server_default="0"))
        if "free_minutes_at" not in user_cols:
            batch.add_column(sa.Column("free_minutes_at", sa.DateTime(timezone=True), nullable=True))

    tables = set(insp.get_table_names())
    if "wallet_entries" not in tables:
        op.create_table(
            "wallet_entries",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("kind", sa.String(16), nullable=False),
            sa.Column("seconds", sa.Integer(), nullable=False),
            sa.Column("ref", sa.String(80), nullable=True),
            sa.Column("label", sa.String(120), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_wallet_entries_user_id", "wallet_entries", ["user_id"])
        op.create_index("uq_wallet_entries_kind_ref", "wallet_entries", ["kind", "ref"], unique=True)
    if "free_minutes_claims" not in tables:
        op.create_table(
            "free_minutes_claims",
            sa.Column("phone_hash", sa.String(64), primary_key=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )


def downgrade() -> None:
    op.drop_table("free_minutes_claims")
    op.drop_index("uq_wallet_entries_kind_ref", table_name="wallet_entries")
    op.drop_index("ix_wallet_entries_user_id", table_name="wallet_entries")
    op.drop_table("wallet_entries")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("free_minutes_at")
        batch.drop_column("balance_seconds")
