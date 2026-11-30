"""责任链哈希服务（Sprint 1）

两个职责：
  1. 合同文件真实哈希：前端传来的 sha256 不可信，必须由后端拉取文件流重算
  2. 链哈希：nodes + 文件哈希 规范化后 SHA256，任何变动都会导致校验失败
"""
import hashlib
import json
from typing import Iterable

import httpx

MAX_FILE_BYTES = 20 * 1024 * 1024      # 单文件 20MB
MAX_FILES = 10                          # 单链最多 10 份
FETCH_TIMEOUT = 20.0


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def fetch_file_sha256(url: str, max_bytes: int = MAX_FILE_BYTES) -> str:
    """拉取远端文件并计算真实 sha256（超限直接报错）"""
    total = 0
    h = hashlib.sha256()
    async with httpx.AsyncClient(timeout=FETCH_TIMEOUT, follow_redirects=True) as client:
        async with client.stream("GET", url) as resp:
            resp.raise_for_status()
            async for chunk in resp.aiter_bytes(8192):
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(f"文件超过 {max_bytes // (1024 * 1024)}MB 限制")
                h.update(chunk)
    return h.hexdigest()


def normalize_nodes(nodes: Iterable[dict]) -> list[dict]:
    """按 level 排序并只保留影响法律关系的字段"""
    keep = ("level", "role", "user_id", "entity_id", "cert_no", "name", "signed_at")
    out = []
    for n in nodes or []:
        out.append({k: n.get(k) for k in keep if n.get(k) is not None})
    out.sort(key=lambda x: (x.get("level", 0), str(x.get("role", ""))))
    return out


def normalize_files(files: Iterable[dict]) -> list[dict]:
    keep = ("node_level", "type", "url", "sha256")
    out = []
    for f in files or []:
        out.append({k: f.get(k) for k in keep})
    out.sort(key=lambda x: (x.get("node_level", 0), str(x.get("sha256", ""))))
    return out


def canonical_payload(job_id: int, path_type: str, nodes: list, contract_files: list) -> str:
    return json.dumps(
        {
            "job_id": job_id,
            "path_type": path_type,
            "nodes": normalize_nodes(nodes),
            "contract_files": normalize_files(contract_files),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def compute_chain_hash(job_id: int, path_type: str, nodes: list, contract_files: list) -> str:
    payload = canonical_payload(job_id, path_type, nodes, contract_files)
    return sha256_bytes(payload.encode("utf-8"))


async def verify_contract_files(contract_files: list) -> tuple[bool, list[dict]]:
    """逐个重新下载并比对哈希。

    返回 (全部一致?, 每份文件的核验结果)
    """
    results = []
    all_ok = True
    for f in contract_files or []:
        url = f.get("url")
        declared = f.get("sha256")
        try:
            actual = await fetch_file_sha256(url)
        except Exception as exc:
            results.append({"url": url, "actual": "", "declared": declared,
                            "ok": False, "error": str(exc)[:120]})
            all_ok = False
            continue
        ok = bool(declared) and actual == declared
        results.append({"url": url, "actual": actual, "declared": declared, "ok": ok})
        if not ok:
            all_ok = False
    return all_ok, results
