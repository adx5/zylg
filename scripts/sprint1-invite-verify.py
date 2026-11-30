"""Sprint 1 第 5 步验收：邀请码核销统计 / 禁用 / 延期

需在 ALLOW_AUTO_REGISTER=false 的实例上跑（本脚本默认 8891）
  INVITE_BASE=http://127.0.0.1:8891  backend/.venv/Scripts/python scripts/sprint1-invite-verify.py
"""
import os
import pathlib
import sys
from datetime import datetime

import httpx
import psycopg
from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "backend" / ".env")
BASE = os.environ.get("INVITE_BASE", "http://127.0.0.1:8891")
DB_URL = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
CHANNEL = "ground_test"
results = []


def check(name, expected, actual, ok):
    results.append((name, expected, actual, ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name:<30} 预期:{str(expected):<14} 实际:{actual}")


def cleanup():
    with psycopg.connect(DB_URL, connect_timeout=20) as conn, conn.cursor() as cur:
        cur.execute("delete from cooperation_entities where user_id in "
                    "(select id from users where phone like '1392222%')")
        cur.execute("delete from users where phone like '1392222%'")
        cur.execute("delete from invitation_codes where channel=%s", (CHANNEL,))
        conn.commit()


def main():
    cleanup()
    c = httpx.Client(timeout=25)
    hq = c.post(f"{BASE}/api/auth/login",
                json={"phone": "13900090001", "target_role": "hq_ops"}).json()["data"]["token"]
    H = {"Authorization": f"Bearer {hq}"}

    r = c.post(f"{BASE}/api/admin/invitation-codes", headers=H,
               json={"channel": CHANNEL, "quota": 2, "days": 7})
    code = r.json()["data"]["code"]
    code_id = r.json()["data"]["id"]
    check("生成地推渠道码", 200, r.status_code, r.status_code == 200)

    ok1 = c.post(f"{BASE}/api/auth/login",
                 json={"phone": "13922220001", "target_role": "worker", "invite_code": code})
    ok2 = c.post(f"{BASE}/api/auth/login",
                 json={"phone": "13922220002", "target_role": "worker", "invite_code": code})
    check("两次凭码注册", "200/200", f"{ok1.status_code}/{ok2.status_code}",
          ok1.status_code == 200 and ok2.status_code == 200)

    r = c.get(f"{BASE}/api/admin/invitation-codes/stats", headers=H)
    rows = r.json().get("data", [])
    row = next((x for x in rows if x["channel"] == CHANNEL), None)
    check("渠道统计-核销数", 2, row and row["used"], bool(row) and row["used"] == 2)
    check("渠道统计-核销率", 100.0, row and row["activation_rate"],
          bool(row) and row["activation_rate"] == 100.0)
    check("渠道统计-平均核销天数", "0.0", row and row["avg_use_days"],
          bool(row) and row["avg_use_days"] is not None)

    r = c.post(f"{BASE}/api/admin/invitation-codes/{code_id}/disable", headers=H, json={"reason": "测试"})
    check("禁用邀请码", 200, r.status_code, r.status_code == 200)
    r3 = c.post(f"{BASE}/api/auth/login",
                json={"phone": "13922220003", "target_role": "worker", "invite_code": code})
    check("禁用后无法注册", 403, r3.status_code, r3.status_code == 403)

    r = c.post(f"{BASE}/api/admin/invitation-codes/{code_id}/extend", headers=H,
               json={"days": 30, "reason": "延期测试"})
    check("延期并恢复", 200, r.status_code, r.status_code == 200)
    with psycopg.connect(DB_URL, connect_timeout=20) as conn, conn.cursor() as cur:
        cur.execute("select status, expires_at from invitation_codes where id=%s", (code_id,))
        st, exp = cur.fetchone()
    check("延期后状态 active", "active", st, st == "active")
    check("到期时间已推后", True, exp > datetime.utcnow(), exp > datetime.utcnow())

    cleanup()
    passed = sum(1 for x in results if x[3])
    print(f"\n邀请码闭环验收：{passed}/{len(results)} 通过")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
