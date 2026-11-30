"""责任链哈希单测（不依赖数据库与网络）

覆盖：
  1. 节点顺序无关 → 哈希一致
  2. 文件顺序无关 → 哈希一致
  3. 任一节点/文件变化 → 哈希变化
  4. 规范化后只保留法律相关字段（多余字段不影响哈希）

用法：backend/.venv/Scripts/python scripts/test-chain-hash.py
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "backend"))

from services.chain_hash import canonical_payload, compute_chain_hash  # noqa: E402

FAIL = 0


def expect(name, cond):
    global FAIL
    if not cond:
        FAIL += 1
    print(f"[{'PASS' if cond else 'FAIL'}] {name}")


nodes_a = [
    {"level": 0, "role": "zero_market", "user_id": 1, "name": "零工市场"},
    {"level": 1, "role": "cert_broker", "user_id": 88, "cert_no": "HR-001"},
    {"level": 2, "role": "employer", "user_id": 43},
]
nodes_a_shuffled = [nodes_a[2], nodes_a[0], nodes_a[1]]

files_a = [
    {"node_level": 0, "type": "red_seal_contract", "url": "https://x/a.pdf", "sha256": "a" * 64},
    {"node_level": 1, "type": "red_seal_contract", "url": "https://x/b.pdf", "sha256": "b" * 64},
]
files_a_shuffled = [files_a[1], files_a[0]]

h1 = compute_chain_hash(100, "zero_market", nodes_a, files_a)
h2 = compute_chain_hash(100, "zero_market", nodes_a_shuffled, files_a_shuffled)
expect("节点/文件顺序无关", h1 == h2)

h3 = compute_chain_hash(100, "zero_market", nodes_a, files_a[:1])
expect("缺少合同文件哈希变化", h1 != h3)

nodes_changed = [dict(n) for n in nodes_a]
nodes_changed[1]["cert_no"] = "HR-999"
h4 = compute_chain_hash(100, "zero_market", nodes_changed, files_a)
expect("节点证照号变化哈希变化", h1 != h4)

h5 = compute_chain_hash(100, "cert_broker", nodes_a, files_a)
expect("路径类型变化哈希变化", h1 != h5)

nodes_extra = [dict(n) for n in nodes_a]
nodes_extra[0]["avatar"] = "https://x/avatar.png"
h6 = compute_chain_hash(100, "zero_market", nodes_extra, files_a)
expect("无关字段不影响哈希", h1 == h6)

payload = canonical_payload(100, "zero_market", nodes_a, files_a)
expect("规范化 JSON 无空格", " " not in payload and '"job_id":100' in payload)

print(f"\n单测结果：{'全部通过' if FAIL == 0 else str(FAIL) + ' 项失败'}")
sys.exit(1 if FAIL else 0)
