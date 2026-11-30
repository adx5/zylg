"""岗位招聘人数与曝光计数

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-27

B 端工作台需要真实数据：
  · headcount 招聘人数 → 「已招 X/Y 人」进度
  · views     累计曝光 → C 端每次打开详情 +1
"""
import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("headcount", sa.Integer(), server_default="10", nullable=True))
    op.add_column("jobs", sa.Column("views", sa.Integer(), server_default="0", nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "views")
    op.drop_column("jobs", "headcount")
