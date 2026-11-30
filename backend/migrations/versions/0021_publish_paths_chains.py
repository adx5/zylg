"""Sprint 1 第 1 步：三轨制 + 责任链 + 经纪人证照 + 2FA

Revision ID: 0021
Revises: 0020
Create Date: 2026-11-30

新增：
  · job_publish_paths      发岗三轨（企业直发 / 持证经纪人 / 属地零工市场）
  · responsibility_chains  红章合同链（chain_hash 防篡改）
  · broker_licenses        持证经纪人证照（独立表，支持到期扫描索引）
  · admin_otp_logs         管理端 2FA 留痕
  · users                  增加 otp_secret / otp_enabled / otp_bound_at
  · jobs                   增加 main_path_type / chain_status 快照
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "job_publish_paths",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("jobs.id"), nullable=False),
        sa.Column("path_type", sa.String(length=20), nullable=False),
        sa.Column("is_main_record", sa.Boolean(), nullable=True),
        sa.Column("publisher_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("publisher_entity_id", sa.Integer(),
                  sa.ForeignKey("cooperation_entities.id"), nullable=True),
        sa.Column("city_id", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=True),
        sa.Column("reject_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "path_type IN ('enterprise_self','cert_broker','zero_market')",
            name="ck_path_type"),
        sa.CheckConstraint(
            "status IN ('draft','pending_review','active','rejected','stopped')",
            name="ck_path_status"),
    )
    op.create_index("ix_job_publish_paths_job_id", "job_publish_paths", ["job_id"])
    op.create_index("ix_job_publish_paths_path_type", "job_publish_paths", ["path_type"])
    op.create_index("ix_job_publish_paths_city_id", "job_publish_paths", ["city_id"])
    op.create_index("ix_job_publish_paths_status", "job_publish_paths", ["status"])
    op.create_index("ix_job_publish_paths_is_main_record", "job_publish_paths", ["is_main_record"])
    op.create_index("ix_job_publish_paths_publisher_user_id", "job_publish_paths", ["publisher_user_id"])
    # 同一岗位只能一条主档案
    op.create_index("uq_job_path_main", "job_publish_paths", ["job_id"],
                    unique=True, postgresql_where=sa.text("is_main_record"))
    # 同一岗位同一路径类型不可重复
    op.create_index("uq_job_path_type", "job_publish_paths", ["job_id", "path_type"], unique=True)

    op.create_table(
        "responsibility_chains",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_id", sa.Integer(), sa.ForeignKey("jobs.id"), nullable=False),
        sa.Column("publish_path_id", sa.Integer(),
                  sa.ForeignKey("job_publish_paths.id"), nullable=False),
        sa.Column("city_id", sa.String(length=10), nullable=False),
        sa.Column("chain_level", sa.Integer(), nullable=True),
        sa.Column("nodes", JSONB, nullable=True),
        sa.Column("contract_files", JSONB, nullable=True),
        sa.Column("chain_hash", sa.String(length=64), nullable=False),
        sa.Column("hash_algo", sa.String(length=16), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=True),
        sa.Column("verified_at", sa.DateTime(), nullable=True),
        sa.Column("verified_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint("chain_level BETWEEN 0 AND 999", name="ck_chain_level"),
        sa.CheckConstraint(
            "status IN ('pending_review','verified','rejected','invalid')",
            name="ck_chain_status"),
    )
    op.create_index("ix_responsibility_chains_job_id", "responsibility_chains", ["job_id"])
    op.create_index("ix_responsibility_chains_city_id", "responsibility_chains", ["city_id"])
    op.create_index("ix_responsibility_chains_publish_path_id", "responsibility_chains", ["publish_path_id"])
    op.create_index("ix_responsibility_chains_status", "responsibility_chains", ["status"])
    op.create_index("uq_chain_path", "responsibility_chains", ["publish_path_id"], unique=True)

    op.create_table(
        "broker_licenses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("city_id", sa.String(length=10), nullable=False),
        sa.Column("cert_no", sa.String(length=64), nullable=False),
        sa.Column("license_type", sa.String(length=40), nullable=True),
        sa.Column("file_url", sa.String(length=255), nullable=True),
        sa.Column("issued_at", sa.DateTime(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_broker_licenses_user_id", "broker_licenses", ["user_id"])
    op.create_index("ix_broker_licenses_city_id", "broker_licenses", ["city_id"])
    op.create_index("ix_broker_licenses_cert_no", "broker_licenses", ["cert_no"])
    op.create_index("ix_broker_licenses_expires_at", "broker_licenses", ["expires_at"])
    op.create_index("ix_broker_licenses_status", "broker_licenses", ["status"])

    op.create_table(
        "admin_otp_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.String(length=20), nullable=False),
        sa.Column("ip", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.Text(), nullable=True),
        sa.Column("success", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_admin_otp_logs_user_id", "admin_otp_logs", ["user_id"])

    op.add_column("users", sa.Column("otp_secret", sa.String(length=64), nullable=True))
    op.add_column("users", sa.Column("otp_enabled", sa.Boolean(),
                                     server_default=sa.text("false"), nullable=True))
    op.add_column("users", sa.Column("otp_bound_at", sa.DateTime(), nullable=True))

    op.add_column("jobs", sa.Column("main_path_type", sa.String(length=20), nullable=True))
    op.add_column("jobs", sa.Column("chain_status", sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "chain_status")
    op.drop_column("jobs", "main_path_type")

    op.drop_column("users", "otp_bound_at")
    op.drop_column("users", "otp_enabled")
    op.drop_column("users", "otp_secret")

    op.drop_table("admin_otp_logs")
    op.drop_table("broker_licenses")
    for idx in ("uq_chain_path", "ix_responsibility_chains_status",
                "ix_responsibility_chains_publish_path_id", "ix_responsibility_chains_city_id",
                "ix_responsibility_chains_job_id"):
        op.drop_index(idx, table_name="responsibility_chains")
    op.drop_table("responsibility_chains")

    for idx in ("uq_job_path_type", "uq_job_path_main", "ix_job_publish_paths_publisher_user_id",
                "ix_job_publish_paths_is_main_record",
                "ix_job_publish_paths_status", "ix_job_publish_paths_city_id",
                "ix_job_publish_paths_path_type", "ix_job_publish_paths_job_id"):
        op.drop_index(idx, table_name="job_publish_paths")
    op.drop_table("job_publish_paths")
