"""在独立 schema 中模拟 CI：只跑 alembic，验证能否建全表且无漂移"""
import os
import pathlib
import subprocess
import sys

import psycopg
from dotenv import load_dotenv
from urllib.parse import quote

ROOT = pathlib.Path(__file__).resolve().parent.parent
load_dotenv(ROOT / "backend" / ".env")
BASE = os.environ["DATABASE_URL"]
SCHEMA = "ci_probe"

raw = BASE.replace("postgresql+psycopg://", "postgresql://")
with psycopg.connect(raw, connect_timeout=25, autocommit=True) as conn, conn.cursor() as cur:
    cur.execute(f"drop schema if exists {SCHEMA} cascade")
    cur.execute(f"create schema {SCHEMA}")
    print(f"schema {SCHEMA} created")

sep = "&" if "?" in BASE else "?"
probe_url = f"{BASE}{sep}options={quote('-csearch_path=' + SCHEMA)}"
env = {**os.environ, "DATABASE_URL": probe_url}

ok = True
for cmd in (["alembic", "upgrade", "head"], ["alembic", "check"]):
    r = subprocess.run([sys.executable, "-m", *cmd], cwd=ROOT / "backend", env=env,
                       capture_output=True, text=True)
    tail = (r.stdout + r.stderr).strip().splitlines()[-4:]
    print(f"\n$ {' '.join(cmd)}  (exit {r.returncode})")
    for line in tail:
        print("   ", line)
    if r.returncode != 0:
        ok = False
        break

with psycopg.connect(raw, connect_timeout=25, autocommit=True) as conn, conn.cursor() as cur:
    cur.execute("""
        select count(*) from information_schema.tables
        where table_schema = %s
    """, (SCHEMA,))
    print("\n临时 schema 建表数:", cur.fetchone()[0])
    cur.execute(f"drop schema {SCHEMA} cascade")
    print("schema cleaned")

print("\n结论：", "CI 纯 alembic 建库可用" if ok else "仍有问题，需要修迁移")
sys.exit(0 if ok else 1)
