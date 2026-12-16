"""location data: spend and leads per region (geo_insights) and the lead-form city on leads

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-16 14:42:41.870887
"""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('geo_insights',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('agency_id', sa.Uuid(), nullable=False),
    sa.Column('ad_account_id', sa.Uuid(), nullable=False),
    sa.Column('adset_id', sa.Uuid(), nullable=True),
    sa.Column('meta_adset_id', sa.String(length=100), nullable=False),
    sa.Column('date', sa.Date(), nullable=False),
    sa.Column('dimension', sa.String(length=20), nullable=False),
    sa.Column('location', sa.String(length=200), nullable=False),
    sa.Column('spend', sa.Numeric(precision=18, scale=4), nullable=False),
    sa.Column('impressions', sa.BigInteger(), nullable=False),
    sa.Column('reach', sa.BigInteger(), nullable=False),
    sa.Column('clicks', sa.BigInteger(), nullable=False),
    sa.Column('leads', sa.BigInteger(), nullable=False),
    sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['ad_account_id'], ['ad_accounts.id'], ),
    sa.ForeignKeyConstraint(['adset_id'], ['ad_sets.id'], ),
    sa.ForeignKeyConstraint(['agency_id'], ['agencies.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('ad_account_id', 'meta_adset_id', 'date', 'dimension', 'location')
    )
    with op.batch_alter_table('geo_insights', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_geo_insights_ad_account_id'), ['ad_account_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_geo_insights_adset_id'), ['adset_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_geo_insights_agency_id'), ['agency_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_geo_insights_date'), ['date'], unique=False)

    with op.batch_alter_table('leads', schema=None) as batch_op:
        batch_op.add_column(sa.Column('city', sa.String(length=100), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('leads', schema=None) as batch_op:
        batch_op.drop_column('city')

    with op.batch_alter_table('geo_insights', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_geo_insights_date'))
        batch_op.drop_index(batch_op.f('ix_geo_insights_agency_id'))
        batch_op.drop_index(batch_op.f('ix_geo_insights_adset_id'))
        batch_op.drop_index(batch_op.f('ix_geo_insights_ad_account_id'))

    op.drop_table('geo_insights')
