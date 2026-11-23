# add retry times to reminders and event sync jobs

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "20261227_0001"
down_revision: Union[str, Sequence[str], None] = "20261128_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "reminders",
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
    )
    for table in ("reminders", "event_sync_jobs"):
        op.add_column(
            table,
            sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        )


def downgrade() -> None:
    for table in ("event_sync_jobs", "reminders"):
        op.drop_column(table, "next_attempt_at")
    op.drop_column("reminders", "attempts")
