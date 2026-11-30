"""Sprint 1（第 1–3 步）验收：三轨制 / 责任链 / 200+draft / 哈希防篡改

覆盖 PM 的三条验收标准：
  1. 0021 迁移无漂移（由 alembic check 保证，本脚本复查表存在）
  2. 代发无合同链 → 200 + draft
  3. 挑战测试：合同文件被替换 → CHAIN_HASH_MISMATCH 并退回草稿

用法：后端跑在 127.0.0.1:8888
  backend/.venv/Scripts/python scripts/sprint1-verify.py
"""
import hashlib
import http.server
import os
import pathlib
import socketserver
import sys
import tempfile
import threading
from datetime import datetime

import httpx
import psycopg
from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "backend" / ".env")
BASE = os.environ.get("SPRINT1_BASE", "http://127.0.0.1:8888")
DB_URL = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")

results = []


def check(name, expected, actual, ok, note=""):
    results.append((name, expected, actual, ok, note))
    print(f"[{'PASS' if ok else 'FAIL'}] {name:<40} 预期:{expected:<22} 实际:{actual:<22} {note}")


def login(c, phone, role):
    r = c.post(f"{BASE}/api/auth/login", json={"phone": phone, "target_role": role})
    r.raise_for_status()
    return r.json()["data"]["token"]


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def start_static_server(directory):
    handler = lambda *a, **kw: Handler(*a, directory=directory, **kw)  # noqa: E731
    srv = socketserver.TCPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def main():
    c = httpx.Client(timeout=40)
    merchant = login(c, "13900020001", "merchant")
    hq = login(c, "13900090001", "hq_ops")
    MH = {"Authorization": f"Bearer {merchant}"}
    HH = {"Authorization": f"Bearer {hq}"}

    title = f"Sprint1-三轨-{datetime.now().strftime('%H%M%S')}"

    # ---------- 1. 0021 表存在 ----------
    with psycopg.connect(DB_URL, connect_timeout=25) as conn, conn.cursor() as cur:
        cur.execute("""
            select table_name from information_schema.tables
            where table_schema='public' and table_name in
            ('job_publish_paths','responsibility_chains','broker_licenses','admin_otp_logs')
        """)
        tables = {r[0] for r in cur.fetchall()}
    check("0021 四张表已建", "4/4", f"{len(tables)}/4", len(tables) == 4)

    # ---------- 2. 代发发岗 → 200 draft，且非主档案 ----------
    r = c.post(f"{BASE}/api/jobs/create", headers=MH, json={
        "title": title, "salary": "3000元/月", "location": "登封市",
        "job_type": "long_term", "filter_tag": "日结", "tags": "日结",
        "description": "三轨制验收", "requirement": "无",
        "path_type": "zero_market",
    })
    body = r.json()
    job_id, path_id = body.get("job_id"), body.get("path_id")
    check("代发发岗返回 200 + draft", "200/draft", f"{r.status_code}/{body.get('status')}",
          r.status_code == 200 and body.get("status") == "draft")

    with psycopg.connect(DB_URL, connect_timeout=25) as conn, conn.cursor() as cur:
        cur.execute("select is_main_record, path_type from job_publish_paths where id=%s", (path_id,))
        row = cur.fetchone()
    check("代发路径默认非主档案", "false/zero_market", f"{row[0]}/{row[1]}",
          row[0] is False and row[1] == "zero_market")

    # ---------- 3. 未指定主档案 → draft 兜底 ----------
    r = c.put(f"{BASE}/api/jobs/{job_id}/publish", headers=MH)
    b = r.json()
    check("未指定主档案退回草稿", "200/MAIN_RECORD_NOT_ASSIGNED",
          f"{r.status_code}/{b.get('reason')}",
          r.status_code == 200 and b.get("status") == "draft"
          and b.get("reason") == "MAIN_RECORD_NOT_ASSIGNED")

    # ---------- 4. 运营指定主档案 ----------
    r = c.post(f"{BASE}/api/admin/publish-paths/{path_id}/set-main", headers=HH)
    check("运营指定主档案", 200, r.status_code, r.status_code == 200)

    # ---------- 5. 无合同链 → CHAIN_MISSING ----------
    r = c.put(f"{BASE}/api/jobs/{job_id}/publish", headers=MH)
    b = r.json()
    check("无合同链退回草稿", "200/CHAIN_MISSING", f"{r.status_code}/{b.get('reason')}",
          r.status_code == 200 and b.get("reason") == "CHAIN_MISSING")

    # ---------- 6. 上传合同并提交责任链（本地静态服务） ----------
    tmpdir = tempfile.mkdtemp()
    contract = pathlib.Path(tmpdir) / "contract.pdf"
    contract.write_bytes(b"%PDF-1.4 sprint1 contract v1")
    srv, port = start_static_server(tmpdir)
    url = f"http://127.0.0.1:{port}/contract.pdf"
    real_sha = hashlib.sha256(contract.read_bytes()).hexdigest()

    r = c.post(f"{BASE}/api/jobs/{job_id}/responsibility-chain", headers=MH, json={
        "publish_path_id": path_id,
        "nodes": [
            {"level": 0, "role": "zero_market", "user_id": 1, "name": "登封零工市场"},
            {"level": 1, "role": "employer", "user_id": 43, "name": "中部物流园"},
        ],
        "contract_files": [
            {"node_level": 0, "type": "red_seal_contract", "url": url, "sha256": real_sha}
        ],
    })
    chain = r.json()
    check("提交责任链", "200/pending_review", f"{r.status_code}/{chain.get('status')}",
          r.status_code == 200 and chain.get("status") == "pending_review")

    # 客户端声明错误哈希 → 必须被后端真实哈希拦下（用另一条路径，避免 409）
    title2 = title + "-伪造"
    r2 = c.post(f"{BASE}/api/jobs/create", headers=MH, json={
        "title": title2, "salary": "3000元/月", "location": "登封市",
        "job_type": "long_term", "filter_tag": "日结", "tags": "日结",
        "description": "伪造哈希用例", "requirement": "无", "path_type": "zero_market",
    }).json()
    job2_id, path2_id = r2.get("job_id"), r2.get("path_id")
    r = c.post(f"{BASE}/api/jobs/{job2_id}/responsibility-chain", headers=MH, json={
        "publish_path_id": path2_id, "nodes": [{"level": 0, "role": "employer", "user_id": 43}],
        "contract_files": [{"node_level": 0, "type": "red_seal_contract", "url": url,
                            "sha256": "0" * 64}],
    })
    check("伪造哈希被拒", 400, r.status_code, r.status_code == 400,
          (r.json().get("detail") or "")[:30])

    # 前端路径：nodes 留空时由后端按路径自动补全
    r = c.post(f"{BASE}/api/jobs/{job2_id}/responsibility-chain", headers=MH, json={
        "publish_path_id": path2_id, "nodes": [],
        "contract_files": [{"node_level": 0, "type": "red_seal_contract", "url": url,
                            "sha256": real_sha}],
    })
    check("nodes 留空后端自动补全", "200/pending_review",
          f"{r.status_code}/{r.json().get('status')}",
          r.status_code == 200 and r.json().get("status") == "pending_review")

    # 同一路径重复提交 → 409（业务预期）
    r = c.post(f"{BASE}/api/jobs/{job_id}/responsibility-chain", headers=MH, json={
        "publish_path_id": path_id, "nodes": [{"level": 0, "role": "employer", "user_id": 43}],
        "contract_files": [{"node_level": 0, "type": "red_seal_contract", "url": url,
                            "sha256": real_sha}],
    })
    check("同路径重复提交被拒", 409, r.status_code, r.status_code == 409)

    # ---------- 7. 正常上架（链有效） ----------
    r = c.put(f"{BASE}/api/jobs/{job_id}/publish", headers=MH)
    b = r.json()
    check("链有效可上架", "200/active", f"{r.status_code}/{b.get('status')}",
          r.status_code == 200 and b.get("status") == "active",
          b.get("message", "")[:24])

    # ---------- 8. 挑战测试：替换合同文件内容 ----------
    contract.write_bytes(b"%PDF-1.4 TAMPERED contract v2")
    r = c.put(f"{BASE}/api/jobs/{job_id}/publish", headers=MH)
    b = r.json()
    check("文件被替换→哈希不一致", "200/CHAIN_HASH_MISMATCH",
          f"{r.status_code}/{b.get('reason')}",
          r.status_code == 200 and b.get("reason") == "CHAIN_HASH_MISMATCH")

    with psycopg.connect(DB_URL, connect_timeout=25) as conn, conn.cursor() as cur:
        cur.execute("select publish_status from jobs where id=%s", (job_id,))
        st = cur.fetchone()[0]
        cur.execute("select status from responsibility_chains where job_id=%s", (job_id,))
        ch = cur.fetchone()[0]
    check("岗位已退回草稿", "draft", st, st == "draft")
    check("责任链标记 invalid", "invalid", ch, ch == "invalid")

    # ---------- 9. GET 校验接口 ----------
    r = c.get(f"{BASE}/api/jobs/{job_id}/responsibility-chain?verify=true", headers=MH)
    d = r.json().get("data", {})
    check("GET 校验返回 hash_valid=false", "False", str(d.get("hash_valid")),
          d.get("hash_valid") is False)

    # ---------- 清理 ----------
    srv.shutdown()
    with psycopg.connect(DB_URL, connect_timeout=25) as conn, conn.cursor() as cur:
        cur.execute("delete from responsibility_chains where job_id in (%s, %s)", (job_id, job2_id))
        cur.execute("delete from job_publish_paths where job_id in (%s, %s)", (job_id, job2_id))
        cur.execute("delete from content_audits where biz_type='job' and biz_id in (%s, %s)",
                    (job_id, job2_id))
        cur.execute("delete from jobs where id in (%s, %s)", (job_id, job2_id))
        conn.commit()

    passed = sum(1 for x in results if x[3])
    total = len(results)
    print(f"\n{'='*70}\nSprint 1（1–3 步）验收：{passed}/{total} 通过")

    out = ROOT / "docs" / "sprint1-verification.md"
    lines = [
        "# Sprint 1（第 1–3 步）验收报告", "",
        f"执行时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", "",
        f"**结果：{passed}/{total} 通过**", "",
        "| # | 检查项 | 预期 | 实际 | 结果 | 备注 |", "|---:|---|---|---|---|---|",
    ]
    for i, (name, exp, act, ok, note) in enumerate(results, 1):
        lines.append(f"| {i} | {name} | {exp} | {act} | {'✅' if ok else '❌'} | {note} |")
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"报告已写入：{out}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
