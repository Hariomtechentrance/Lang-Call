"""Launch in India: consent records (Terms + Privacy Policy, 18+), complaints to the Grievance
Officer, and the 180-day record of deleted accounts.

Each step checks first, so it is safe on databases whose tables were created from models.py.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-27
"""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    user_cols = {c["name"] for c in insp.get_columns("users")}
    with op.batch_alter_table("users") as batch:
        if "consent_version" not in user_cols:
            batch.add_column(sa.Column("consent_version", sa.String(40), nullable=True))
        if "consent_at" not in user_cols:
            batch.add_column(sa.Column("consent_at", sa.DateTime(timezone=True), nullable=True))

    tables = set(insp.get_table_names())
    if "consent_records" not in tables:
        op.create_table(
            "consent_records",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("version", sa.String(40), nullable=False),
            sa.Column("age_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("language", sa.String(8), nullable=True),
            sa.Column("source", sa.String(16), nullable=True),
            sa.Column("app_info", sa.String(120), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_consent_records_user_id", "consent_records", ["user_id"])

    if "grievances" not in tables:
        op.create_table(
            "grievances",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("ticket", sa.String(16), nullable=False, unique=True),
            sa.Column("user_id", sa.Integer(), nullable=True),
            sa.Column("name", sa.String(100), nullable=False),
            sa.Column("email", sa.String(254), nullable=True),
            sa.Column("phone", sa.String(32), nullable=True),
            sa.Column("category", sa.String(24), nullable=False),
            sa.Column("description", sa.String(3000), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="open"),
            sa.Column("response", sa.String(3000), nullable=True),
            sa.Column("source", sa.String(16), nullable=True),
            sa.Column("handled_by", sa.String(254), nullable=True),
            sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_grievances_user_id", "grievances", ["user_id"])
        op.create_index("ix_grievances_status", "grievances", ["status"])
        op.create_index("ix_grievances_due_at", "grievances", ["due_at"])
        op.create_index("ix_grievances_created_at", "grievances", ["created_at"])

    if "deleted_accounts" not in tables:
        op.create_table(
            "deleted_accounts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(100), nullable=True),
            sa.Column("email", sa.String(254), nullable=True),
            sa.Column("phone", sa.String(32), nullable=True),
            sa.Column("firebase_uid", sa.String(128), nullable=True),
            sa.Column("registered_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("deleted_by", sa.String(260), nullable=False),
            sa.Column("deleted_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("purge_after", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_deleted_accounts_phone", "deleted_accounts", ["phone"])
        op.create_index("ix_deleted_accounts_purge_after", "deleted_accounts", ["purge_after"])


def downgrade() -> None:
    op.drop_table("deleted_accounts")
    op.drop_table("grievances")
    op.drop_table("consent_records")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("consent_at")
        batch.drop_column("consent_version")
