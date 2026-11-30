"""Sprint 0 · 清理违规历史表

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-30

按合规要求下线「资金池」相关表：
  · withdrawals          提现表
  · profit_sharing_bills 分账账单表

两张表均为 0 行、models.py 已移除、代码零引用。
DROP 前已用 alembic 记录的建表语句可回滚（见 downgrade）。
"""
import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS withdrawals")
    op.execute("DROP TABLE IF EXISTS profit_sharing_bills")


def downgrade() -> None:
    # 仅恢复结构（原表为 0 行，无数据丢失）
    op.create_table(
        "withdrawals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("city_id", sa.String(length=10), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("amount", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=True),
        sa.Column("reviewer_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_withdrawals_city_id", "withdrawals", ["city_id"])

    op.create_table(
        "profit_sharing_bills",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("city_id", sa.String(length=10), nullable=True),
        sa.Column("bill_no", sa.String(length=100), nullable=True),
        sa.Column("amount", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_profit_sharing_bills_city_id", "profit_sharing_bills", ["city_id"])
