"""agents report what they watch and how delivery is going (agent >= 0.6)

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-13 18:30:00

Both JSONB, rewritten with every metrics batch: they are read whole, per agent, by the
Agents page, never queried inside.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agents", sa.Column("scope", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column(
        "agents", sa.Column("delivery", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("agents", "delivery")
    op.drop_column("agents", "scope")
