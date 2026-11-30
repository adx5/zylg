"""scripts/seed_services.py

播种同城服务演示数据：类目 + 师傅档案 + 评价。仅本地/测试环境使用。

幂等：按手机号/名称判断，已存在则跳过。
用法：
    backend\\.venv\\Scripts\\python.exe scripts\\seed_services.py
"""
import os
import pathlib
import sys

from dotenv import load_dotenv
import psycopg

ROOT = pathlib.Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "backend" / ".env")

CITY = os.environ.get("DEFAULT_CITY_ID", "410185")

CATEGORIES = [
    ("家政保洁", "🧹", 1),
    ("维修安装", "🔧", 2),
    ("搬家搬运", "🚚", 3),
    ("水电维修", "💡", 4),
    ("开锁换锁", "🔑", 5),
    ("上门理发", "💇", 6),
]

# (手机号, 姓名, 类目名, 区镇, 评分, 完成单数, 简介)
PROVIDERS = [
    ("13900030011", "王师傅", "家政保洁", "嵩阳街道", 4.9, 236,
     "十年家政经验，擅长深度保洁、开荒保洁、玻璃清洗，工具自带、不满意免费返工。"),
    ("13900030012", "李师傅", "维修安装", "中岳街道", 4.8, 158,
     "空调、热水器、油烟机安装维修，持证上岗，先报价后施工。"),
    ("13900030013", "张师傅", "搬家搬运", "嵩阳街道", 4.7, 312,
     "小型搬家、家具拆装、长途搬运，2-4 人团队，市区内 1 小时上门。"),
    ("13900030014", "刘师傅", "水电维修", "少林街道", 4.9, 421,
     "水电改造、漏水检测、电路检修，20 年工龄，明码标价无隐形收费。"),
    ("13900030015", "陈师傅", "开锁换锁", "嵩阳街道", 5.0, 189,
     "公安备案开锁，换锁芯、配钥匙，24 小时上门。"),
    ("13900030016", "赵师傅", "上门理发", "中岳街道", 4.6, 97,
     "老人小孩上门理发，工具消毒，可预约周末。"),
]

REVIEWS = [
    ("王师傅", 5, "阿姨很细心，厨房油污擦得干干净净，下次还找她。"),
    ("王师傅", 4, "整体不错，就是来得稍微晚了一点。"),
    ("李师傅", 5, "空调装得很规范，走的时候还把垃圾清理了。"),
    ("张师傅", 5, "三个人搬得很快，家具一点没磕碰。"),
    ("刘师傅", 5, "查漏水查得准，报价也实在。"),
]


def main() -> int:
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL 未设置", file=sys.stderr)
        return 1
    url = url.replace("postgresql+psycopg://", "postgresql://")

    try:
        conn = psycopg.connect(url, connect_timeout=20)
    except Exception as exc:
        print(f"数据库连接失败: {exc}", file=sys.stderr)
        return 1

    with conn:
        with conn.cursor() as cur:
            # 1. 类目
            cat_ids = {}
            for name, icon, sort_no in CATEGORIES:
                cur.execute(
                    "SELECT id FROM service_categories WHERE name = %s AND city_id = %s",
                    (name, CITY))
                row = cur.fetchone()
                if row:
                    cat_ids[name] = row[0]
                    print(f"  · 类目已存在 {name}")
                else:
                    cur.execute(
                        "INSERT INTO service_categories (city_id, name, icon, sort_no, status, created_at) "
                        "VALUES (%s, %s, %s, %s, 'active', now()) RETURNING id",
                        (CITY, name, icon, sort_no))
                    cat_ids[name] = cur.fetchone()[0]
                    print(f"  · 类目已创建 {name}")

            # 2. 师傅账号 + 档案
            for phone, name, cat, district, rating, done, intro in PROVIDERS:
                cur.execute("SELECT id FROM users WHERE phone = %s", (phone,))
                row = cur.fetchone()
                if row:
                    uid = row[0]
                else:
                    cur.execute(
                        "INSERT INTO users (phone, nickname, role, available_roles, city_id, "
                        "token_version, total_points, verify_status, created_at) "
                        "VALUES (%s, %s, 'provider', 'provider', %s, 0, 0, 'verified', now()) RETURNING id",
                        (phone, name, CITY))
                    uid = cur.fetchone()[0]

                cur.execute("SELECT id FROM provider_profiles WHERE user_id = %s", (uid,))
                if cur.fetchone():
                    # 补齐实名信息（资质与实名认证页展示用）
                    cur.execute(
                        "UPDATE users SET real_name = COALESCE(real_name, %s), "
                        "id_card = COALESCE(id_card, %s), verify_status = 'verified' WHERE id = %s",
                        (name, "4101**********1234", uid))
                    print(f"  · 师傅已存在 {name}")
                    continue

                cur.execute(
                    "INSERT INTO provider_profiles "
                    "(user_id, city_id, display_name, category_id, avatar, intro, district, "
                    " rating, orders_done, verify_status, created_at) "
                    "VALUES (%s, %s, %s, %s, '', %s, %s, %s, %s, 'verified', now())",
                    (uid, CITY, name, cat_ids.get(cat), intro, district, rating, done))
                print(f"  · 师傅已创建 {name}（{cat} / {district}）")

            # 3. 评价
            cur.execute("SELECT count(*) FROM service_reviews")
            if cur.fetchone()[0] == 0:
                for name, stars, content in REVIEWS:
                    cur.execute(
                        "SELECT p.user_id FROM provider_profiles p WHERE p.display_name = %s LIMIT 1",
                        (name,))
                    row = cur.fetchone()
                    if not row:
                        continue
                    cur.execute(
                        "INSERT INTO service_reviews "
                        "(city_id, order_id, provider_id, customer_id, customer_name, rating, content, images, created_at) "
                        "VALUES (%s, NULL, %s, NULL, '匿名用户', %s, %s, '[]'::jsonb, now())",
                        (CITY, row[0], stars, content))
                print("  · 评价已写入")
            else:
                print("  · 评价已存在，跳过")

        conn.commit()

    print("  同城服务演示数据就绪")
    return 0


if __name__ == "__main__":
    sys.exit(main())
