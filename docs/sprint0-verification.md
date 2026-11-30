# Sprint 0 验收报告

执行时间：2026-12-01 02:15:01　｜　目标：http://127.0.0.1:8888

**结果：17/17 通过**

| # | 检查项 | 预期 | 实际 | 结果 | 备注 |
|---:|---|---|---|---|---|
| 1 | 假 Token：无 Token | 401 | 401 | ✅ |  |
| 2 | 假 Token：乱码 Token | 401 | 401 | ✅ |  |
| 3 | 假 Token：错误密钥签发 | 401 | 401 | ✅ |  |
| 4 | 假 Token：alg=none | 401 | 401 | ✅ |  |
| 5 | 假 Token：已过期 | 401 | 401 | ✅ |  |
| 6 | 假 Token：缺少 user_id | 401 | 401 | ✅ |  |
| 7 | 假 Token：user_id 为字符串 | 401 | 401 | ✅ |  |
| 8 | 假 Token：篡改 payload | 401 | 401 | ✅ |  |
| 9 | 后台接口跨角色拦截 | 54/54 | 54/54 | ✅ | worker/merchant/provider × 18 个后台接口 |
| 10 | 管理端自身可访问 /admin/stats | 200 | 200 | ✅ |  |
| 11 | 手动触发定时任务 | 200 | 200 | ✅ | {'processed': 2, 'credited': 2, 'skipped': 1, 'error': '', 'lock': 'postgres_advisory'} |
| 12 | 单据被强制结单 status=8 | 8 | 8 | ✅ |  |
| 13 | 积分结算 50 分 | 50 | 50 | ✅ |  |
| 14 | 积分流水已写入 | 1 | 1 | ✅ |  |
| 15 | 重复触发不重复发积分 | 1 | 1 | ✅ | 第二次触发返回 {'processed': 1, 'credited': 1, 'skipped': 1, 'error': '', 'lock': 'postgres_advisory'} |
| 16 | withdrawals 已删除 | 不存在 | 不存在 | ✅ |  |
| 17 | profit_sharing_bills 已删除 | 不存在 | 不存在 | ✅ |  |