"""清理测试/违规测试岗位（默认只预览，加 --apply 才真正执行）

用途：冒烟测试每轮会创建
  · 冒烟岗位-运营助理-xxxx
  · 高薪诚聘KTV陪酒人员-xxxx（风控用例，复核放行后会被上架）
这些数据会污染 C 端列表，用本脚本统一下架。

用法：
  python scripts/purge-test-jobs.py            # 预览
  python scripts/purge-test-jobs.py --apply    # 真正下架
"""
import os
import pathlib
import sys

import psycopg
from dotenv import load_dotenv

BACKEND = pathlib.Path(__file__).resolve().parent.parent / "backend"
load_dotenv(BACKEND / ".env")

URL = os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")

# 测试数据特征
PATTERNS = ["冒烟岗位%", "%KTV陪酒%", "AI审核-%", "草稿策略测试-%", "上限测试%", "删除测试-%"]

APPLY = "--apply" in sys.argv


def main():
    with psycopg.connect(URL, connect_timeout=25) as conn, conn.cursor() as cur:
        cond = " OR ".join(["title LIKE %s"] * len(PATTERNS))
        params = list(PATTERNS)

        cur.execute(
            f"SELECT id, publish_status, left(title, 40) FROM jobs WHERE ({cond}) ORDER BY id DESC",
            params,
        )
        rows = cur.fetchall()
        active = [r for r in rows if r[1] == "active"]

        print(f"命中测试岗位 {len(rows)} 个，其中在招 {len(active)} 个")
        for jid, st, title in rows[:20]:
            print(f"  #{jid:<5} {st:<8} {title}")
        if len(rows) > 20:
            print(f"  ... 其余 {len(rows) - 20} 个略")

        if not APPLY:
            print("\n预览模式，未修改。加 --apply 执行下架。")
            return

        cur.execute(
            f"UPDATE jobs SET publish_status = 'stopped' WHERE ({cond}) AND publish_status = 'active'",
            params,
        )
        print(f"\n已下架 {cur.rowcount} 个测试岗位")
        conn.commit()


if __name__ == "__main__":
    main()
