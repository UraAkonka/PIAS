"""Outbox, inbox and consumer offset tables (ADR-004)."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_outbox_inbox"
down_revision = "50c90b12fc57"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table(
        'outbox_messages',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('event_id', sa.String(length=64), nullable=False),
        sa.Column('event_type', sa.String(length=64), nullable=False),
        sa.Column('aggregate_id', sa.String(length=64), nullable=False),
        sa.Column('aggregate_version', sa.Integer(), nullable=False),
        sa.Column('payload', sa.Text(), nullable=False),
        sa.Column('correlation_id', sa.String(length=128), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_outbox_messages')),
        sa.UniqueConstraint('event_id', name='uq_outbox_event_id'),
    )
    op.create_index('ix_outbox_messages_event_id', 'outbox_messages', ['event_id'], unique=False)
    op.create_index('ix_outbox_messages_event_type', 'outbox_messages', ['event_type'], unique=False)
    op.create_index('ix_outbox_messages_aggregate_id', 'outbox_messages', ['aggregate_id'], unique=False)
    op.create_index('ix_outbox_messages_created_at', 'outbox_messages', ['created_at'], unique=False)
    op.create_table(
        'inbox_messages',
        sa.Column('event_id', sa.String(length=64), nullable=False),
        sa.Column('event_type', sa.String(length=64), nullable=False),
        sa.Column('aggregate_id', sa.String(length=64), nullable=False),
        sa.Column('aggregate_version', sa.Integer(), nullable=False),
        sa.Column('consumer', sa.String(length=64), nullable=False),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('event_id', name=op.f('pk_inbox_messages')),
    )
    op.create_table(
        'consumer_offsets',
        sa.Column('consumer', sa.String(length=64), nullable=False),
        sa.Column('stream', sa.String(length=64), nullable=False),
        sa.Column('last_version', sa.Integer(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('consumer', 'stream', name=op.f('pk_consumer_offsets')),
    )


def downgrade() -> None:
    op.drop_table('consumer_offsets')
    op.drop_table('inbox_messages')
    op.drop_index('ix_outbox_messages_created_at', table_name='outbox_messages')
    op.drop_index('ix_outbox_messages_aggregate_id', table_name='outbox_messages')
    op.drop_index('ix_outbox_messages_event_type', table_name='outbox_messages')
    op.drop_index('ix_outbox_messages_event_id', table_name='outbox_messages')
    op.drop_table('outbox_messages')
