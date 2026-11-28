"""experiment_events: experiment name and version

A second Flagsmith experiment (Shopping vs Budget Intelligence) shares the event copy table with the recommendation
experiment. Existing rows keep NULL (= the original recommendation experiment).

Revision ID: e6a3c9d4f2b8
Revises: d5f2b8c3e1a7
Create Date: 2026-11-29 14:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e6a3c9d4f2b8"
down_revision: Union[str, Sequence[str], None] = "d5f2b8c3e1a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("experiment_events", sa.Column("experiment", sa.String(64)))
    op.add_column("experiment_events", sa.Column("experiment_version", sa.String(16)))
    op.create_index("ix_experiment_events_experiment", "experiment_events", ["experiment", "variant", "event_name"])


def downgrade() -> None:
    op.drop_index("ix_experiment_events_experiment", "experiment_events")
    op.drop_column("experiment_events", "experiment_version")
    op.drop_column("experiment_events", "experiment")
