"""screen detection actions

Revision ID: 99eeddc2b0b1
Revises: 80c14be1985b
Create Date: 2026-11-26 04:17:31.188252

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '99eeddc2b0b1'
down_revision: Union[str, Sequence[str], None] = '80c14be1985b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('screen_detections', sa.Column('action', sa.String(length=16), nullable=False, server_default='viewed'))
    op.add_column('screen_detections', sa.Column('purchase_id', sa.BigInteger(), nullable=True))
    op.create_foreign_key('fk_screen_detections_purchase', 'screen_detections', 'purchase_history', ['purchase_id'], ['id'], ondelete='SET NULL')
    op.create_check_constraint('ck_screen_detections_action', 'screen_detections', "action IN ('viewed','added_to_cart','bought')")
    # Purchases confirmed in the screen assistant are stored with source 'screen'.
    op.drop_constraint('purchase_history_source_check', 'purchase_history', type_='check')
    op.create_check_constraint('purchase_history_source_check', 'purchase_history',
                               "source IN ('checkout','seed_demo','simulated','screen')")


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('purchase_history_source_check', 'purchase_history', type_='check')
    op.execute("DELETE FROM purchase_history WHERE source = 'screen'")
    op.create_check_constraint('purchase_history_source_check', 'purchase_history',
                               "source IN ('checkout','seed_demo','simulated')")
    op.drop_constraint('ck_screen_detections_action', 'screen_detections', type_='check')
    op.drop_constraint('fk_screen_detections_purchase', 'screen_detections', type_='foreignkey')
    op.drop_column('screen_detections', 'purchase_id')
    op.drop_column('screen_detections', 'action')
