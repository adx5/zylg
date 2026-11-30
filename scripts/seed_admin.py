"""scripts/seed_admin.py

创建 / 确保管理端测试账号存在。仅本地与测试环境使用，上线前删除整个 scripts 目录。

之所以要单独用脚本建号：backend/routers/auth.py 已禁止管理端角色自助注册
（否则任何人都能注册成 hq_ops），因此这些账号只能由受控脚本写入数据库。

用法：
    backend\\.venv\\Scripts\\python.exe scripts\\seed_admin.py
"""
import os
import pathlib
import sys

from dotenv import load_dotenv
import psycopg

ROOT = pathlib.Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "backend" / ".env")

CITY = os.environ.get("DEFAULT_CITY_ID", "410185")

# (手机号, 角色)  —— 角色必须在 core/security.py 的 ADMIN_ROLES 内
ACCOUNTS = [
    ("13900090001", "hq_ops"),     # 平台运营方（总台，可跨城）
    ("13900090002", "city_gov"),   # 合规监管方（属地）
    ("13900090003", "city_ops"),   # 经纪人 / 属地运营
]

# 冒烟专用的「未实名」求职者：每轮播种时重置，用于验证实名闸门
RESET_UNVERIFIED_PHONE = "13900010002"


def normalize_url(url: str) -> str:
    if url.startswith("postgresql+psycopg://"):
        return url.replace("postgresql+psycopg://", "postgresql://", 1)
    if url.startswith("postgresql+asyncpg://"):
        return url.replace("postgresql+asyncpg://", "postgresql://", 1)
    return url


def main() -> int:
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL 未设置", file=sys.stderr)
        return 1

    try:
        conn = psycopg.connect(normalize_url(url), connect_timeout=15)
    except Exception as exc:
        print(f"数据库连接失败: {exc}", file=sys.stderr)
        return 1

    with conn:
        with conn.cursor() as cur:
            for phone, role in ACCOUNTS:
                cur.execute("SELECT id FROM users WHERE phone = %s", (phone,))
                row = cur.fetchone()
                if row:
                    cur.execute(
                        "UPDATE users SET role = %s, available_roles = %s, "
                        "city_id = COALESCE(city_id, %s) WHERE id = %s",
                        (role, role, CITY, row[0]),
                    )
                    print(f"  · 已存在  {phone}  {role:<9} id={row[0]}")
                else:
                    cur.execute(
                        "INSERT INTO users (phone, nickname, role, available_roles, city_id, "
                        "token_version, total_points, verify_status, created_at) "
                        "VALUES (%s, %s, %s, %s, %s, 0, 0, 'unverified', now()) RETURNING id",
                        (phone, "管理员", role, role, CITY),
                    )
                    new_id = cur.fetchone()[0]
                    print(f"  · 已创建  {phone}  {role:<9} id={new_id}")

            # 重置未实名测试号（连同核验记录一起清掉，保证冒烟可重复执行）
            cur.execute("SELECT id FROM users WHERE phone = %s", (RESET_UNVERIFIED_PHONE,))
            row = cur.fetchone()
            if row:
                uid = row[0]
                cur.execute(
                    "UPDATE users SET verify_status = 'unverified', real_name = NULL, id_card = NULL "
                    "WHERE id = %s", (uid,))
                cur.execute("DELETE FROM verifications WHERE user_id = %s", (uid,))
                print(f"  · 已重置未实名测试号 {RESET_UNVERIFIED_PHONE} id={uid}")

            # 测试企业推广余额（避免结算时因余额不足不发奖励）
            cur.execute("""
                UPDATE cooperation_entities
                SET promotion_balance = 1000
                WHERE user_id = (SELECT id FROM users WHERE phone = '13900020001')
                  AND (promotion_balance IS NULL OR promotion_balance < 1000)
            """)
            print("  · 测试企业推广余额已就绪（1000 分）")
        conn.commit()

    print(f"  管理端账号就绪（城市 {CITY}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
