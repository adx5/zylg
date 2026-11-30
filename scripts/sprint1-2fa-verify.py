"""2FA 强制登录验收（需要第二个后端实例，ENFORCE_OTP=true）

流程：
  1. city_gov 登录 → 200 + otp_setup_required + otp_ticket
  2. /2fa/setup 取密钥
  3. 本地算 TOTP → /2fa/verify 绑定成功并拿到正式 token
  4. 再次登录（不带 otp） → need_otp
  5. 带正确 otp 登录 → 拿到 token
  6. 带错误 otp 登录 → 401
  7. 普通 worker 登录不受影响
测试结束后自动清空该账号的 otp 绑定，避免污染主实例。
"""
import os
import pathlib
import sys

import httpx
import psycopg
from dotenv import load_dotenv

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "backend"))
from services.totp import totp_now  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "backend" / ".env")
BASE = os.environ.get("OTP_BASE", "http://127.0.0.1:8890")
DB_URL = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")

results = []


def check(name, expected, actual, ok):
    results.append((name, expected, actual, ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name:<32} 预期:{expected:<18} 实际:{actual}")


def main():
    # 起始状态归零：确保该账号处于「未绑定」状态，避免上一轮残留影响断言
    with psycopg.connect(DB_URL, connect_timeout=20) as conn, conn.cursor() as cur:
        cur.execute("update users set otp_enabled=false, otp_secret=null, otp_bound_at=null "
                    "where phone='13900090002'")
        conn.commit()

    c = httpx.Client(timeout=20)

    r = c.post(f"{BASE}/api/auth/login", json={"phone": "13900090002", "target_role": "city_gov"})
    d = r.json().get("data", {})
    check("强制角色登录需绑定", "setup_required", "setup_required" if d.get("otp_setup_required") else "token",
          r.status_code == 200 and d.get("otp_setup_required") is True)
    ticket = d.get("otp_ticket", "")

    r = c.post(f"{BASE}/api/auth/2fa/setup", json={"otp_ticket": ticket})
    secret = r.json().get("data", {}).get("secret", "")
    check("获取 OTP 密钥", 200, r.status_code, r.status_code == 200 and len(secret) >= 16)

    code = totp_now(secret)
    r = c.post(f"{BASE}/api/auth/2fa/verify", json={"otp_ticket": ticket, "otp_code": code})
    ok = r.status_code == 200 and r.json().get("data", {}).get("otp_enabled") is True
    check("绑定并签发 token", 200, r.status_code, ok)

    r = c.post(f"{BASE}/api/auth/login", json={"phone": "13900090002", "target_role": "city_gov"})
    check("已绑定后需 otp", "need_otp", "need_otp" if r.json().get("data", {}).get("need_otp") else "token",
          r.json().get("data", {}).get("need_otp") is True)

    r = c.post(f"{BASE}/api/auth/login", json={
        "phone": "13900090002", "target_role": "city_gov", "otp_code": totp_now(secret)})
    check("正确 otp 登录", 200, r.status_code,
          r.status_code == 200 and bool(r.json().get("data", {}).get("token")))

    r = c.post(f"{BASE}/api/auth/login", json={
        "phone": "13900090002", "target_role": "city_gov",
        "otp_code": "000000" if code != "000000" else "111111"})
    check("错误 otp 被拒", 401, r.status_code, r.status_code == 401)

    r = c.post(f"{BASE}/api/auth/login", json={"phone": "13900010001", "target_role": "worker"})
    check("普通角色不受影响", 200, r.status_code,
          r.status_code == 200 and bool(r.json().get("data", {}).get("token")))

    # 清理：解除该账号的 OTP 绑定
    with psycopg.connect(DB_URL, connect_timeout=20) as conn, conn.cursor() as cur:
        cur.execute("update users set otp_enabled=false, otp_secret=null, otp_bound_at=null "
                    "where phone='13900090002'")
        cur.execute("delete from admin_otp_logs where user_id=(select id from users where phone='13900090002')")
        conn.commit()

    passed = sum(1 for x in results if x[3])
    print(f"\n2FA 验收：{passed}/{len(results)} 通过")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
