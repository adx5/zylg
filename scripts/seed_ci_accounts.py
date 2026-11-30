"""scripts/seed_ci_accounts.py —— CI/全新环境业务测试账号播种

与 seed_admin.py（管理端三角）配套使用：
  · 13900010001 求职者（已实名）
  · 13900010002 求职者（未实名，用于实名闸门用例）
  · 13900020001 招聘方（企业已备案 active）
  · 13900030001 服务商（已实名 + 服务商档案）

可重复执行（幂等）。仅测试环境使用，上线前随 scripts 目录一并删除。
"""
import os
import pathlib

import psycopg
from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "backend" / ".env")

RAW = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
CITY = os.environ.get("DEFAULT_CITY_ID", "410185")


def upsert_user(cur, phone, role, nickname, verified, city=CITY):
    cur.execute("""
        INSERT INTO users (phone, nickname, role, available_roles, city_id,
                           token_version, total_points, verify_status, created_at)
        VALUES (%s, %s, %s, %s, %s, 0, 0, %s, now())
        ON CONFLICT (phone) DO UPDATE
           SET role = EXCLUDED.role,
               available_roles = EXCLUDED.available_roles,
               verify_status = EXCLUDED.verify_status,
               city_id = COALESCE(users.city_id, EXCLUDED.city_id)
        RETURNING id
    """, (phone, nickname, role, role, city, "verified" if verified else "unverified"))
    return cur.fetchone()[0]


def main():
    with psycopg.connect(RAW, connect_timeout=25) as conn, conn.cursor() as cur:
        worker_id = upsert_user(cur, "13900010001", "worker", "求职者01", True)
        upsert_user(cur, "13900010002", "worker", "求职者02", False)
        merchant_id = upsert_user(cur, "13900020001", "merchant", "中部物流园", True)
        provider_id = upsert_user(cur, "13900030001", "provider", "王师傅", True)

        # 企业备案（active，才能上架岗位）
        cur.execute("SELECT id FROM cooperation_entities WHERE user_id = %s", (merchant_id,))
        if cur.fetchone():
            cur.execute("""
                UPDATE cooperation_entities
                   SET status='active', name='中部物流园', type='company', city_id=%s
                 WHERE user_id=%s
            """, (CITY, merchant_id))
        else:
            cur.execute("""
                INSERT INTO cooperation_entities
                    (user_id, name, type, status, city_id, credit_score, deposit_amount,
                     promotion_balance, ext_info, created_at)
                VALUES (%s, '中部物流园', 'company', 'active', %s, 100, 0, 1000,
                        '{"industry":"物流仓储","district":"嵩阳街道"}', now())
            """, (merchant_id, CITY))

        # 服务商档案
        cur.execute("SELECT id FROM provider_profiles WHERE user_id=%s", (provider_id,))
        if not cur.fetchone():
            cur.execute("SELECT id FROM service_categories LIMIT 1")
            row = cur.fetchone()
            cat_id = row[0] if row else None
            cur.execute("""
                INSERT INTO provider_profiles
                    (user_id, display_name, avatar, intro, category_id, district,
                     rating, orders_done, verify_status, city_id, created_at)
                VALUES (%s, '王师傅', '', '十年家政经验', %s, '嵩阳街道', 4.9, 10,
                        'verified', %s, now())
            """, (provider_id, cat_id, CITY))

        conn.commit()
        print(f"业务测试账号就绪：worker={worker_id} merchant={merchant_id} provider={provider_id}")


if __name__ == "__main__":
    main()
