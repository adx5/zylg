"""邀请码核销时间：first_used_at / last_used_at

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-01

地推渠道统计需要「平均核销天数」，必须记录首次核销时间。
"""
import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("invitation_codes", sa.Column("first_used_at", sa.DateTime(), nullable=True))
    op.add_column("invitation_codes", sa.Column("last_used_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("invitation_codes", "last_used_at")
    op.drop_column("invitation_codes", "first_used_at")
