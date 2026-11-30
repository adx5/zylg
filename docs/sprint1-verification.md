# Sprint 1（第 1–3 步）验收报告

执行时间：2026-12-01 02:29:40

**结果：15/15 通过**

| # | 检查项 | 预期 | 实际 | 结果 | 备注 |
|---:|---|---|---|---|---|
| 1 | 0021 四张表已建 | 4/4 | 4/4 | ✅ |  |
| 2 | 代发发岗返回 200 + draft | 200/draft | 200/draft | ✅ |  |
| 3 | 代发路径默认非主档案 | false/zero_market | False/zero_market | ✅ |  |
| 4 | 未指定主档案退回草稿 | 200/MAIN_RECORD_NOT_ASSIGNED | 200/MAIN_RECORD_NOT_ASSIGNED | ✅ |  |
| 5 | 运营指定主档案 | 200 | 200 | ✅ |  |
| 6 | 无合同链退回草稿 | 200/CHAIN_MISSING | 200/CHAIN_MISSING | ✅ |  |
| 7 | 提交责任链 | 200/pending_review | 200/pending_review | ✅ |  |
| 8 | 伪造哈希被拒 | 400 | 400 | ✅ | 合同文件哈希与声明不一致（文件可能已被替换） |
| 9 | nodes 留空后端自动补全 | 200/pending_review | 200/pending_review | ✅ |  |
| 10 | 同路径重复提交被拒 | 409 | 409 | ✅ |  |
| 11 | 链有效可上架 | 200/active | 200/active | ✅ | 岗位已成功上架 |
| 12 | 文件被替换→哈希不一致 | 200/CHAIN_HASH_MISMATCH | 200/CHAIN_HASH_MISMATCH | ✅ |  |
| 13 | 岗位已退回草稿 | draft | draft | ✅ |  |
| 14 | 责任链标记 invalid | invalid | invalid | ✅ |  |
| 15 | GET 校验返回 hash_valid=false | False | False | ✅ |  |