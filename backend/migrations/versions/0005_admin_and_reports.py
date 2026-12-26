"""Admin panel: reports from users, the admin audit log, and per-account last-seen / app version /
suspension reason.

Each step checks first, so it is safe on databases whose tables were created from models.py.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-26
"""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    user_cols = {c["name"] for c in insp.get_columns("users")}
    with op.batch_alter_table("users") as batch:
        if "disabled_reason" not in user_cols:
            batch.add_column(sa.Column("disabled_reason", sa.String(300), nullable=True))
        if "last_seen_at" not in user_cols:
            batch.add_column(sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))
        if "app_info" not in user_cols:
            batch.add_column(sa.Column("app_info", sa.String(120), nullable=True))

    tables = set(insp.get_table_names())
    if "reports" not in tables:
        op.create_table(
            "reports",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("reporter_id", sa.Integer(), nullable=False),
            sa.Column("reported_id", sa.Integer(), nullable=False),
            sa.Column("room_id", sa.String(64), nullable=True),
            sa.Column("reason", sa.String(24), nullable=False),
            sa.Column("details", sa.String(500), nullable=True),
            sa.Column("status", sa.String(16), nullable=False, server_default="open"),
            sa.Column("action", sa.String(24), nullable=True),
            sa.Column("admin_note", sa.String(500), nullable=True),
            sa.Column("handled_by", sa.String(254), nullable=True),
            sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_reports_reporter_id", "reports", ["reporter_id"])
        op.create_index("ix_reports_reported_id", "reports", ["reported_id"])
        op.create_index("ix_reports_status", "reports", ["status"])
        op.create_index("ix_reports_created_at", "reports", ["created_at"])
    if "admin_actions" not in tables:
        op.create_table(
            "admin_actions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("admin_email", sa.String(254), nullable=False),
            sa.Column("action", sa.String(40), nullable=False),
            sa.Column("target_user_id", sa.Integer(), nullable=True),
            sa.Column("details", sa.String(500), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
        op.create_index("ix_admin_actions_target_user_id", "admin_actions", ["target_user_id"])
        op.create_index("ix_admin_actions_created_at", "admin_actions", ["created_at"])


def downgrade() -> None:
    op.drop_table("admin_actions")
    op.drop_table("reports")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("app_info")
        batch.drop_column("last_seen_at")
        batch.drop_column("disabled_reason")
