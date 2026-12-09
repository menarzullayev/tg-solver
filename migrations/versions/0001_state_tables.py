"""State tables: create only what is missing, never drop data.

Revision ID: 0001
Revises:
Create Date: 2026-12-09

The tables are the live state.db ones (0008.43): a file written by any earlier build keeps its rows.
The downgrade is a no-op on purpose: removing the state tables would destroy the bot's history.
"""

from alembic import op

from tgsolver import mirror
from tgsolver.modules.storage.application import retry
from tgsolver.modules.storage.infrastructure import store

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    for md in (store.metadata, retry.metadata, mirror.metadata):
        md.create_all(bind=bind, checkfirst=True)


def downgrade() -> None:
    pass  # never drops data: see the module docstring
