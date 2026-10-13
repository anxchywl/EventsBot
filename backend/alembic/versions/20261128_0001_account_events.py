# add processed numer account events and the removed user

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "20261128_0001"
down_revision: Union[str, Sequence[str], None] = "20261127_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# telegram ids are positive and provisioned users take -id, so neither reaches this
REMOVED_USER_TELEGRAM_ID = -(2**62)

users = sa.table(
    "users",
    sa.column("id", sa.BigInteger()),
    sa.column("telegram_id", sa.BigInteger()),
    sa.column("first_name", sa.String()),
    sa.column("role", sa.String()),
    sa.column("is_blocked", sa.Boolean()),
    sa.column("is_verified", sa.Boolean()),
)
events = sa.table("events", sa.column("creator_user_id", sa.BigInteger()))


def upgrade() -> None:
    op.create_table(
        "processed_account_events",
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_processed_account_events"),
    )
    op.bulk_insert(
        users,
        [
            {
                "telegram_id": REMOVED_USER_TELEGRAM_ID,
                "first_name": "Removed user",
                "role": "user",
                "is_blocked": True,
                "is_verified": False,
            }
        ],
    )


def downgrade() -> None:
    bind = op.get_bind()
    removed_id = bind.scalar(
        sa.select(users.c.id).where(users.c.telegram_id == REMOVED_USER_TELEGRAM_ID)
    )
    if removed_id is not None:
        owned = bind.scalar(
            sa.select(sa.func.count())
            .select_from(events)
            .where(events.c.creator_user_id == removed_id)
        )
        if owned:
            raise RuntimeError(
                f"{owned} events belong to the removed user; reassign them first"
            )
        op.execute(users.delete().where(users.c.id == removed_id))
    op.drop_table("processed_account_events")
