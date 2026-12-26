"""Remember when a call stopped ringing (declined, caller hung up, no answer).

So an abandoned call can no longer be answered, and the callee's phone stops ringing.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-26
"""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("pending_calls")}
    if "ended_at" not in columns:
        with op.batch_alter_table("pending_calls") as batch:
            batch.add_column(sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("pending_calls") as batch:
        batch.drop_column("ended_at")
