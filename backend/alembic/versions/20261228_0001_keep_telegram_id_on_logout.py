# keep the telegram id of a user who logs out of the mini app

from __future__ import annotations

import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "20261228_0001"
down_revision: Union[str, Sequence[str], None] = "20261128_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")

REMOVED_USER_TELEGRAM_ID = -(2**62)

users = sa.table(
    "users",
    sa.column("id", sa.BigInteger()),
    sa.column("telegram_id", sa.BigInteger()),
    sa.column("miniapp_logged_out_at", sa.DateTime(timezone=True)),
)
other = users.alias("other")


def _opposite_id_is_free():
    return ~sa.exists().where(other.c.telegram_id == -users.c.telegram_id)


# minus their own id marks users who never had a telegram account
def _logged_out_the_old_way():
    return sa.and_(
        users.c.telegram_id < 0,
        users.c.telegram_id != -users.c.id,
        users.c.telegram_id != REMOVED_USER_TELEGRAM_ID,
    )


def upgrade() -> None:
    for name in ("miniapp_logged_out_at", "numer_unlinked_at"):
        op.add_column(
            "users", sa.Column(name, sa.DateTime(timezone=True), nullable=True)
        )
    bind = op.get_bind()
    repaired = bind.execute(
        users.update()
        .where(_logged_out_the_old_way(), _opposite_id_is_free())
        .values(
            telegram_id=-users.c.telegram_id,
            miniapp_logged_out_at=sa.func.now(),
        )
    ).rowcount
    left = bind.scalar(
        sa.select(sa.func.count()).select_from(users).where(_logged_out_the_old_way())
    )
    logger.info(
        "logged out users: %s repaired, %s left because their telegram id is in use",
        repaired,
        left,
    )


def downgrade() -> None:
    op.execute(
        users.update()
        .where(
            users.c.miniapp_logged_out_at.is_not(None),
            users.c.telegram_id > 0,
            _opposite_id_is_free(),
        )
        .values(telegram_id=-users.c.telegram_id)
    )
    op.drop_column("users", "numer_unlinked_at")
    op.drop_column("users", "miniapp_logged_out_at")
