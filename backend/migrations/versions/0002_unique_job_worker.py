"""防重复投递：job_applications(job_id, worker_id) 唯一约束

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-19

原实现仅靠应用层 SELECT 查重，并尝试捕获一个永远不会触发的 duplicate key，
并发请求下会产生重复投递。这里落成数据库级约束。

注：0001 基线用 Base.metadata.create_all 建表，当前 models 已包含该约束，
因此升级前必须先判存，否则在全新库上会 DuplicateTable。
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

CHECK_SQL = sa.text(
    """
    select 1 from pg_constraint c
    join pg_class t on t.oid = c.conrelid
    where t.relname = 'job_applications' and c.conname = 'uq_job_worker'
    """
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.execute(CHECK_SQL).scalar():
        return
    op.create_unique_constraint(
        "uq_job_worker", "job_applications", ["job_id", "worker_id"]
    )


def downgrade() -> None:
    bind = op.get_bind()
    if not bind.execute(CHECK_SQL).scalar():
        return
    op.drop_constraint("uq_job_worker", "job_applications", type_="unique")
