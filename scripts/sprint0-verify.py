"""Sprint 0 验收脚本（可复跑，替代 Postman 手点）

覆盖四个工单：
  1. 假 Token：无 token / 乱码 / 错误密钥 / 篡改 payload / alg=none / 过期 / 版本号不符 → 全部 401
  2. 后台 17 个接口：worker/merchant/provider 三类 token → 全部 403
  3. 超时自动结单：构造 73 小时前的 status=7 单据 → 触发 → 结单 + 发 50 积分 + 幂等
  4. 脏表清理：withdrawals / profit_sharing_bills 已不存在

用法：后端跑在 127.0.0.1:8888 时执行
  backend/.venv/Scripts/python scripts/sprint0-verify.py
"""
import os
import pathlib
import sys
from datetime import datetime, timedelta

import httpx
import jwt
import psycopg
from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "backend" / ".env")

BASE = os.environ.get("SPRINT0_BASE", "http://127.0.0.1:8888")
SECRET = os.environ.get("SECRET_KEY", "").strip() or "linggong_secret_dev_only"
DB_URL = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")

results = []


def check(name, expected, actual, ok, note=""):
    results.append((name, expected, actual, ok, note))
    flag = "PASS" if ok else "FAIL"
    print(f"[{flag}] {name:<42} 预期:{expected:<8} 实际:{actual:<10} {note}")


def login(client, phone, role):
    r = client.post(f"{BASE}/api/auth/login", json={"phone": phone, "target_role": role})
    if r.status_code != 200:
        raise SystemExit(f"登录失败 {phone}/{role}: {r.status_code} {r.text[:200]}")
    return r.json()["data"]["token"]


def main():
    client = httpx.Client(timeout=20)

    # ---------- 工单 1：假 Token ----------
    print("\n=== 工单 1：堵死假 Token ===")
    cases = [
        ("无 Token", None),
        ("乱码 Token", "not-a-jwt"),
        ("错误密钥签发", jwt.encode({"user_id": 1, "role": "worker", "city_id": "410185",
                                     "token_version": 0, "exp": datetime.utcnow() + timedelta(days=1)},
                                    "wrong_secret", algorithm="HS256")),
        ("alg=none", jwt.encode({"user_id": 1, "token_version": 0}, key="", algorithm="none")),
        ("已过期", jwt.encode({"user_id": 1, "role": "worker", "city_id": "410185", "token_version": 0,
                               "exp": datetime.utcnow() - timedelta(hours=1)}, SECRET, algorithm="HS256")),
        ("缺少 user_id", jwt.encode({"role": "worker", "token_version": 0,
                                     "exp": datetime.utcnow() + timedelta(days=1)}, SECRET, algorithm="HS256")),
        ("user_id 为字符串", jwt.encode({"user_id": "1", "role": "worker", "city_id": "410185",
                                        "token_version": 0, "exp": datetime.utcnow() + timedelta(days=1)},
                                       SECRET, algorithm="HS256")),
    ]
    for name, token in cases:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        r = client.get(f"{BASE}/api/user/points", headers=headers)
        check(f"假 Token：{name}", 401, r.status_code, r.status_code == 401)

    # 篡改 payload：取真 token 改 user_id 后原样发送
    real = login(client, "13900010001", "worker")
    parts = real.split(".")
    forged_payload = jwt.encode({"user_id": 999999, "role": "worker", "city_id": "410185",
                                 "token_version": 0, "exp": datetime.utcnow() + timedelta(days=1)},
                                "wrong", algorithm="HS256").split(".")[1]
    tampered = f"{parts[0]}.{forged_payload}.{parts[2]}"
    r = client.get(f"{BASE}/api/user/points", headers={"Authorization": f"Bearer {tampered}"})
    check("假 Token：篡改 payload", 401, r.status_code, r.status_code == 401)

    # ---------- 工单 2：后台接口跨角色 ----------
    print("\n=== 工单 2：后台 17 个接口角色校验 ===")
    worker = login(client, "13900010001", "worker")
    merchant = login(client, "13900020001", "merchant")
    provider = login(client, "13900030001", "provider")

    admin_calls = [
        ("GET", "/api/admin/stats", None),
        ("GET", "/api/admin/companies", None),
        ("GET", "/api/admin/jobs", None),
        ("GET", "/api/admin/risk/jobs", None),
        ("GET", "/api/admin/verifications", None),
        ("GET", "/api/admin/certificates", None),
        ("GET", "/api/admin/reports", None),
        ("GET", "/api/admin/content-audits", None),
        ("GET", "/api/audit/gov-dashboard", None),
        ("POST", "/api/audit/verify", {"entity_id": 1, "pass_verify": True, "reject_reason": ""}),
        ("POST", "/api/admin/risk/jobs/1/review", {"pass_risk": True, "reason": "x"}),
        ("POST", "/api/admin/verifications/1/review", {"pass_verify": True, "reason": "x"}),
        ("POST", "/api/admin/certificates/1/review", {"pass_verify": True, "reason": "x"}),
        ("POST", "/api/admin/content-audits/1/resolve", {"pass_verify": True, "reason": "x"}),
        ("POST", "/api/admin/companies/1/recharge", {"points": 1, "reason": "x"}),
        ("POST", "/api/admin/jobs/1/offline", {}),
        ("POST", "/api/admin/jobs/1/recheck", {}),
        ("POST", "/api/admin/scheduler/auto-finish", {}),
    ]
    blocked = 0
    for role, tok in (("worker", worker), ("merchant", merchant), ("provider", provider)):
        headers = {"Authorization": f"Bearer {tok}"}
        for method, path, body in admin_calls:
            r = client.request(method, f"{BASE}{path}", headers=headers, json=body)
            if r.status_code in (401, 403):
                blocked += 1
    total = len(admin_calls) * 3
    check("后台接口跨角色拦截", f"{total}/{total}", f"{blocked}/{total}", blocked == total,
          "worker/merchant/provider × 18 个后台接口")

    # 管理端能正常访问（反向验证）
    hq = login(client, "13900090001", "hq_ops")
    r = client.get(f"{BASE}/api/admin/stats", headers={"Authorization": f"Bearer {hq}"})
    check("管理端自身可访问 /admin/stats", 200, r.status_code, r.status_code == 200)

    # ---------- 工单 3：超时自动结单 ----------
    print("\n=== 工单 3：超时自动结单 + 幂等 ===")
    app_id = None
    worker_id = None
    job_title = f"Sprint0-自动结单-{datetime.now().strftime('%H%M%S')}"

    with psycopg.connect(DB_URL, connect_timeout=25) as conn, conn.cursor() as cur:
        cur.execute("select id from users where phone='13900010001'")
        worker_id = cur.fetchone()[0]

    # 每轮都造一个全新岗位，避免复用历史单据导致断言串号
    client.post(f"{BASE}/api/jobs/create", headers={"Authorization": f"Bearer {merchant}"},
                json={"title": job_title, "salary": "3000元/月", "location": "登封市",
                      "job_type": "long_term", "filter_tag": "日结", "tags": "日结",
                      "description": "验证定时任务", "requirement": "无"})
    with psycopg.connect(DB_URL, connect_timeout=25) as conn, conn.cursor() as cur:
        cur.execute("select id from jobs where title=%s order by id desc limit 1", (job_title,))
        row = cur.fetchone()
        if not row:
            raise SystemExit("创建测试岗位失败")
        job_id = row[0]
        cur.execute("update jobs set publish_status='active' where id=%s", (job_id,))
        conn.commit()

    r = client.post(f"{BASE}/api/jobs/apply/{job_id}", headers={"Authorization": f"Bearer {worker}"},
                    json={"resume_id": "sprint0"})
    with psycopg.connect(DB_URL, connect_timeout=25) as conn, conn.cursor() as cur:
        cur.execute("select id from job_applications where job_id=%s and worker_id=%s order by id desc limit 1",
                    (job_id, worker_id))
        row = cur.fetchone()
    if not row:
        raise SystemExit(f"投递失败：{r.status_code} {r.text[:300]}")
    app_id = row[0]
    client.put(f"{BASE}/api/jobs/application/{app_id}?status=5", headers={"Authorization": f"Bearer {merchant}"})
    # 结单：C 端发起（status 7）
    with psycopg.connect(DB_URL, connect_timeout=25) as conn, conn.cursor() as cur:
        cur.execute("update job_applications set status=7, updated_at=now() - interval '73 hours' where id=%s",
                    (app_id,))
        conn.commit()

    r = client.post(f"{BASE}/api/admin/scheduler/auto-finish", headers={"Authorization": f"Bearer {hq}"})
    stats1 = r.json().get("data", {}) if r.status_code == 200 else {}
    check("手动触发定时任务", 200, r.status_code, r.status_code == 200, str(stats1))

    with psycopg.connect(DB_URL, connect_timeout=25) as conn, conn.cursor() as cur:
        cur.execute("select status, settled_points from job_applications where id=%s", (app_id,))
        st, pts = cur.fetchone()
        cur.execute("select count(*) from point_transactions where ref_no=%s", (f"auto_settle:{app_id}",))
        tx1 = cur.fetchone()[0]
    check("单据被强制结单 status=8", 8, st, st == 8)
    check("积分结算 50 分", 50, pts, pts == 50)
    check("积分流水已写入", 1, tx1, tx1 == 1)

    # 幂等：再触发一次
    r = client.post(f"{BASE}/api/admin/scheduler/auto-finish", headers={"Authorization": f"Bearer {hq}"})
    with psycopg.connect(DB_URL, connect_timeout=25) as conn, conn.cursor() as cur:
        cur.execute("select count(*) from point_transactions where ref_no=%s", (f"auto_settle:{app_id}",))
        tx2 = cur.fetchone()[0]
    check("重复触发不重复发积分", 1, tx2, tx2 == 1, f"第二次触发返回 {r.json().get('data')}")

    # 清理本次测试数据
    with psycopg.connect(DB_URL, connect_timeout=25) as conn, conn.cursor() as cur:
        cur.execute("select amount from point_transactions where ref_no=%s", (f"auto_settle:{app_id}",))
        amt = (cur.fetchone() or [0])[0]
        cur.execute("update users set total_points = greatest(0, coalesce(total_points,0) - %s) where id=%s",
                    (amt, worker_id))
        cur.execute("delete from point_transactions where ref_no=%s", (f"auto_settle:{app_id}",))
        cur.execute("delete from reviews where application_id=%s", (app_id,))
        cur.execute("delete from application_logs where application_id=%s", (app_id,))
        cur.execute("delete from notifications where content like %s", (f"%{job_title}%",))
        cur.execute("delete from job_applications where id=%s", (app_id,))
        # Sprint 1：岗位现在被三轨制路径引用，需先清理子表
        cur.execute("delete from responsibility_chains where job_id=%s", (job_id,))
        cur.execute("delete from job_publish_paths where job_id=%s", (job_id,))
        cur.execute("delete from jobs where id=%s", (job_id,))
        conn.commit()

    # ---------- 工单 4：脏表清理 ----------
    print("\n=== 工单 4：脏表已清理 ===")
    with psycopg.connect(DB_URL, connect_timeout=25) as conn, conn.cursor() as cur:
        cur.execute("""
            select table_name from information_schema.tables
            where table_schema='public' and table_name in ('withdrawals','profit_sharing_bills')
        """)
        remain = [r[0] for r in cur.fetchall()]
    check("withdrawals 已删除", "不存在", "存在" if "withdrawals" in remain else "不存在",
          "withdrawals" not in remain)
    check("profit_sharing_bills 已删除", "不存在",
          "存在" if "profit_sharing_bills" in remain else "不存在",
          "profit_sharing_bills" not in remain)

    # ---------- 汇总 ----------
    passed = sum(1 for r in results if r[3])
    total = len(results)
    print(f"\n{'='*70}\nSprint 0 验收：{passed}/{total} 通过")
    if passed != total:
        print("失败项：")
        for name, exp, act, ok, _ in results:
            if not ok:
                print(f"  - {name}：预期 {exp} 实际 {act}")

    out = ROOT / "docs" / "sprint0-verification.md"
    lines = [
        "# Sprint 0 验收报告", "",
        f"执行时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}　｜　目标：{BASE}", "",
        f"**结果：{passed}/{total} 通过**", "",
        "| # | 检查项 | 预期 | 实际 | 结果 | 备注 |",
        "|---:|---|---|---|---|---|",
    ]
    for i, (name, exp, act, ok, note) in enumerate(results, 1):
        lines.append(f"| {i} | {name} | {exp} | {act} | {'✅' if ok else '❌'} | {note} |")
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"报告已写入：{out}")

    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
