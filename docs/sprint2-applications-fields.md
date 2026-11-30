# Sprint 2 准备③：C 端履约状态机 · 字段清单（待签字后写迁移）

> 目标：修复「完工断裂」，把并行单、超时结单、争议串成一条可取证链路。

## 一、`job_applications` 现有字段（已存在）

`id / job_id / worker_id / city_id / promoter_id / status / reject_reason /
settled_points / created_at / updated_at / invite_time / interview_confirm_time /
hired_time / finish_time / business_city_id`

## 二、需要新增的字段

| 字段 | 类型 | 默认 | 用途 | 索引 |
|---|---|---|---|---|
| `end_at` | TIMESTAMPTZ | NULL | **结单生效时间**：C 端发起结单即写入，解除并行单占用 | `(worker_id, end_at)` |
| `settle_source` | VARCHAR(20) | `manual` | `manual` / `auto` / `dispute`，区分结单来源 | — |
| `parallel_warning_id` | BIGINT | NULL | 指向 `parallel_warnings`，记录录用时的并行单预警 | 索引 |
| `finish_photo_url` | VARCHAR(255) | NULL | 完工证据图（纠纷取证） | — |
| `finish_note` | TEXT | NULL | 完工说明 | — |
| `reject_count` | SMALLINT | 0 | 结单被驳回次数（信用分依据） | — |
| `auto_settle_at` | TIMESTAMPTZ | NULL | 系统自动结单时间（= finish_time + 72h） | 索引 |

> 说明：`settled_points` 已存在，无需新增；`finish_time` 保留为「C 端申请时间」，`end_at` 为「正式结单时间」，两者语义分离。

## 三、新增表 `parallel_warnings`

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | BIGSERIAL | 主键 |
| `worker_id` | BIGINT | 工人 |
| `new_app_id` | BIGINT | 新录用单据 |
| `active_app_id` | BIGINT | 冲突中的未结单工单 |
| `merchant_id` | BIGINT | 录用方 |
| `city_id` | VARCHAR(10) | 属地 |
| `notified_merchant` | BOOLEAN | 已通知 B 端 |
| `notified_worker` | BOOLEAN | 已通知 C 端 |
| `notified_broker` | BOOLEAN | 已通知经纪人（代发路径） |
| `resolved_at` | TIMESTAMPTZ | 冲突解除时间（旧单结单时回填） |
| `created_at` | TIMESTAMPTZ | — |

索引：`(worker_id, resolved_at)`、`(city_id, created_at)`。

## 四、状态机（确认版）

```
1 待处理 → 2 待面试 → 3 面试同意 → 5 已录用
5 → 6 不合适（终态）
5 → 7 申请结单中（写 end_at，启动 72h 倒计时）
7 → 8 已完工（B 端确认 或 系统超时）
7 → 9 结单争议（B 端驳回）
9 → 8 仲裁结单（管理端）
任意 → 10 已失效（岗位下架/企业注销）
```

## 五、需要你确认的 2 点

1. **`end_at` 写入时机**：我建议「C 端发起结单」即写（解除并行占用），但此时 B 端可能驳回。是否接受「驳回后把 `end_at` 回滚为空」？
2. **72 小时从哪个时间起算**：`finish_time`（申请时间）还是 `updated_at`（最后一次变更）？建议 `finish_time`，避免 B 端反复操作刷新计时。
