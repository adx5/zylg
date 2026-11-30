"""邀请码 / 地推渠道码

Revision ID: 0020
Revises: 0019
Create Date: 2026-11-30

生产环境关闭「任意手机号自动注册」后，新用户必须凭邀请码/地推渠道码注册。
"""
import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "invitation_codes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("channel", sa.String(length=40), nullable=True),
        sa.Column("city_id", sa.String(length=10), nullable=True),
        sa.Column("role_hint", sa.String(length=20), nullable=True),
        sa.Column("quota", sa.Integer(), nullable=True),
        sa.Column("used_count", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_invitation_codes_id", "invitation_codes", ["id"])
    op.create_index("ix_invitation_codes_code", "invitation_codes", ["code"], unique=True)
    op.create_index("ix_invitation_codes_city_id", "invitation_codes", ["city_id"])
    op.create_index("ix_invitation_codes_status", "invitation_codes", ["status"])


def downgrade() -> None:
    op.drop_index("ix_invitation_codes_status", table_name="invitation_codes")
    op.drop_index("ix_invitation_codes_city_id", table_name="invitation_codes")
    op.drop_index("ix_invitation_codes_code", table_name="invitation_codes")
    op.drop_index("ix_invitation_codes_id", table_name="invitation_codes")
    op.drop_table("invitation_codes")
