# 登封 410185 单城测试脚手架

内部测试用，**上线时整个 `scripts/` 目录可直接删除**。
号段矩阵（139=登封 / 13X0001 求职者…）只存在于这些脚本里，不进入业务代码。

## 快速开始

```powershell
# 1. 启动后端（务必用这个脚本，直接 uvicorn 在本机会起不来）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/run-backend.ps1

# 2. 新开一个终端，播种测试账号（可反复执行）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/seed-dengfeng.ps1

# 3. 跑全链路冒烟（每次新建一个岗位，可反复回归）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/smoke-dengfeng.ps1
```

退出码：`smoke` 主链路全通过返回 `0`，有失败返回 `1`。

## 账号矩阵（登封 410185）

### 业务端（自助注册）

| 角色 | 手机号 | 说明 |
| :--- | :--- | :--- |
| 求职者 worker | `13900010001` | 实名 + 简历 + 投递 |
| 招聘方 merchant | `13900020001` | 企业备案 + 发岗 + 结单 |
| 服务商 provider | `13900030001` | 当前与招聘方权限等价，无专属接口 |
| 第二招聘方 merchant | `13900020002` | 仅用于跨租户越权探针（S7~S9） |

### 管理端（禁止自助注册，由 `seed_admin.py` 写入数据库）

| 角色 | 手机号 | 权限范围 |
| :--- | :--- | :--- |
| `hq_ops` 平台运营 | `13900090001` | 总台，全局可见 |
| `city_gov` 合规监管 | `13900090002` | 属地，仅本城数据 |
| `city_ops` 经纪人 | `13900090003` | 属地，仅本城数据 |

> 号码格式：`139` + `0001/0002/0003` + 4 位流水，共 11 位。
> 管理端账号之所以要脚本写入：`auth.py` 已限制自助注册白名单为 `worker/merchant/provider`，
> 否则任何人都能注册成 `hq_ops`，给管理接口加鉴权就形同虚设。

## 冒烟覆盖

**主链路 38 项**：建号 ×4 → 企业资料 → 备案 → 发岗(草稿) → 审核 → 上架 → C端可见 →
实名信息 → **人脸活体核验** → 简历 → 投递 → 收到投递 → 邀面试 → 同意面试 → 确认录用 →
申请完工 → 确认结单 → 积分 +50 → 评价 → 通知 → 时间线 →
**风控拦截 5 项** → **实名认证流程 6 项**。

**安全探针 10 项（当前全绿）**：

| 编号 | 探针 | 期望 | 防护点 |
| :--- | :--- | :--- | :--- |
| S1 | 匿名访问 `/api/admin/stats` | 401 | `admin_required` |
| S2 | 匿名调用 `/api/audit/verify` | 401 | `admin_required` |
| S3 | 求职者调招聘方接口 | 403 | `require_roles` |
| S4 | 城市代码越界 | 400 | 城市白名单 |
| S5 | 重复投递同一岗位 | 400 | 幂等保护 |
| S6 | 求职者 Token 访问管理端 | 403 | `admin_required` |
| S7 | 他店改我店工单状态 | 403 | B2 归属校验 |
| S8 | 他店给我店投递发面试 | 403 | B2 归属校验 |
| S9 | 他店给我店单据评价 | 403 | B2 归属校验 |
| S10 | 伪造 `fallback_` 广告凭证 | 400 | 降级模式防刷（只认本人 token + 每日上限） |

## 维护端注意事项

- **不能用** `uvicorn main:app` 直接启动，见下方两个坑。
- 管理端入口：登录页点击标题 5 次 → 出现「经纪人 / 运营方 / 监管方」→ 输入上表的管理员手机号。
  （已移除原来的假 Token `admin-mock-token-xyz`，现在走真实登录。）
- `/api/admin`、`/api/audit` 全部需要管理端 Token；属地角色只能看/审本城数据。
- 企业审核现在会写 `audit_logs` 留痕，且禁止审核自己名下的企业。

## 数据库迁移（Alembic）

schema 已由 Alembic 接管，`backend/migrations/versions/` 是唯一事实来源。

```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic current        # 当前版本
.\.venv\Scripts\python.exe -m alembic upgrade head   # 升到最新
.\.venv\Scripts\python.exe -m alembic check          # 校验模型与库是否一致（CI 用）
.\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "描述"
```

| 版本 | 内容 |
| :--- | :--- |
| `0001` | baseline：按当前 models 建全量表（仅用于全新环境；已有库用 `alembic stamp 0001`） |
| `0002` | `job_applications(job_id, worker_id)` 唯一约束 |
| `0003` | 回填 users / cooperation_entities / jobs / point_transactions 的 `city_id` |
| `0004` | 收敛 schema：补 17 个缺失索引、`uq_biz_ref` 唯一约束、`entity_certificates` 外键，并去重流水 |
| `0005` | 岗位风控字段 `risk_status` / `risk_checked_at` |
| `0006` | 实名认证记录表 `verifications` |

> **`backend/migrations/*.sql` 是接管前的历史手工脚本**，仅作存档，不再执行。

### 两个必须知道的坑

1. **`LEGACY_TABLES` 保护**
   库里有 14 张 `models.py` 从未声明的历史表（`ad_groups`、`points_buckets`、`sms_codes`、
   `admin_users`、`stores`、`verify_log`…）。`migrations/env.py` 用 `include_object`
   把它们排除在 autogenerate 之外，**否则一条自动迁移会把它们全 DROP 掉**。新增历史表时记得同步这个白名单。

2. **`create_all` 与 Alembic 的边界**
   应用启动时是否建表由 `DB_AUTO_CREATE` 控制：未配置时非生产环境开、生产环境关。
   生产部署流程必须是 `alembic upgrade head`，不要再依赖 `create_all`——
   它只建缺失的表，**从不补索引和约束**，这正是 `0004` 要还的历史债。

## C 端 UI（大字版）

设计来源：`0暂放资料/UI橙色大字  C端求职.html`（P5 首页 / P7 岗位详情）
令牌：主色 `#FF6B00`、背景 `#F5F7FA`、卡片 16px 圆角、标题 20px 800、标签橙底浅色。

| 页面 | 文件 | 状态 |
| :--- | :--- | :--- |
| 首页（城市切换 + 金刚区 + 精选图文 + 列表） | [WorkerHome.vue](frontend/src/views/worker/WorkerHome.vue) | ✅ |
| 岗位详情（封面 + 图文 + 投递 + 游客拦截） | [JobDetail.vue](frontend/src/views/worker/JobDetail.vue) | ✅ |
| P4 极简简历（标签编辑器 + 多条经历） | [WorkerResume.vue](frontend/src/views/worker/WorkerResume.vue) | ✅ |
| P5 同城服务（6 类目 + 师傅列表） | [WorkerService.vue](frontend/src/views/worker/WorkerService.vue) | ✅ |
| P6b 服务详情（看板 + 保障 + 评价预览 + 预约） | [ServiceDetail.vue](frontend/src/views/worker/ServiceDetail.vue) | ✅ |
| P6c 服务评价列表（星级分布 + 列表） | [ServiceReviews.vue](frontend/src/views/worker/ServiceReviews.vue) | ✅ |
| 我的（游客/登录两态、积分、投递数、功能入口） | [WorkerMine.vue](frontend/src/views/worker/WorkerMine.vue) | ✅ |
| P7b 投递确认弹窗 | [JobDetail.vue](frontend/src/views/worker/JobDetail.vue) | ✅ |
| P1 启动闪屏（每会话一次，可点击跳过） | [App.vue](frontend/src/App.vue) | ✅ |

> **主题规则**：未登录 = 蓝色门面，登录后 = 橙色大字版。
> 令牌在 [theme.css](frontend/src/assets/theme.css)，由 `main.js` 根据 `localStorage.token` 切换 `body.is-authed`。
> 登录页目前仍写死橙色（待蓝色登录 UI 就绪后改用 `var(--brand)`）。

底部导航：首页 / 找活 / 同城 / 我的（大字版）。

### 同城服务域接口（迁移 `0008`）

| 接口 | 说明 |
| :--- | :--- |
| `GET /api/services/categories` | 服务类目（按城市） |
| `GET /api/services/providers` | 师傅列表（类目/区镇/关键词） |
| `GET /api/services/providers/{id}` | 师傅详情 + 评分分布 + 近期评价 |
| `GET /api/services/providers/{id}/reviews` | 评价列表 |
| `POST /api/services/orders` | C 端下单（仅 worker/user 身份） |
| `GET /api/services/orders/my` | 我的服务订单 |
| `POST /api/services/reviews` | 订单完成后评价 |

演示数据播种：

```powershell
backend\.venv\Scripts\python.exe scripts\seed_services.py
```

> 数据表：`service_categories`、`provider_profiles`、`service_reviews`，并就地扩展了遗留的 `service_orders`（不再新增僵尸表）。

**游客模式**：未登录可浏览首页与岗位详情；点「立即报名」才跳登录，登录后回跳原页面
（`/login?redirect=/worker/job-detail/5`）。

**封面图**：`jobs.cover_image` 走企业图床（复用 `POST /api/upload/normal`）；为空时前端自动降级为占位图/首字渐变块。

**意图驱动登录（Intent-based Auth）**
角色选择页**保留**（新用户第一次不知道该选哪个身份）；只有从具体动作进来的请求才跳过选择，直达对应角色的手机号登录：

| 触发动作 | 跳转 | 说明 |
| :--- | :--- | :--- |
| 直接打开登录页 | `/#/login` | 显示「求职者 / 招聘方 / 服务商」三选一 |
| C 端「立即报名」 | `/login?role=worker&redirect=...` | 跳过选择，登录后回跳原岗位 |
| 首页「我要招人」 | `/login?role=merchant&redirect=/merchant/dash` | 绝不按求职者登进去 |

安全兜底：账号没有该身份时，`/auth/login` 返回 403 且提示具体缺什么（如「尚未开通商家身份，请先完成企业认证」）；
求职者强行调发岗接口 → 后端 403「请先完成商家认证后再发布岗位」。
企业审核通过时自动为企业主开通 `merchant` 身份；已登录用户可用 `POST /auth/switch-role` 切换。

**附近**：`jobs.district` 已建字段与索引，`/api/jobs/list?district=XX` 可用；
待补「求职者定位 → 区镇」的取数链路后开启 tab。

## 相关环境变量

| 变量 | 默认 | 说明 |
| :--- | :--- | :--- |
| `SECRET_KEY` | 无 | **生产环境必须配置**，缺失直接拒绝启动（fail-closed） |
| `ENFORCE_ADMIN_IP` | 生产=true / 其他=false | 管理端 IP 白名单开关；支持 CIDR，如 `10.0.0.0/8` |
| `ALLOWED_ADMIN_IPS` | `127.0.0.1,::1` | 逗号分隔，已修正前后空格问题 |
| `AUTO_FINISH_HOURS` | `0` | 超时自动结单阈值（小时）；配 `0` 即不启动该定时任务 |
| `DB_AUTO_CREATE` | 非生产=true / 生产=false | 启动时是否 `create_all`；生产应由 Alembic 管理 |
| `LIVENESS_PROVIDER` | `mock` | 人脸核验厂商：`mock` / `tencent` / `alipay`（后两者为占位实现） |
| `RISK_BLOCK_THRESHOLD` | `0.8` | 风控自动拦截阈值 |
| `RISK_REVIEW_THRESHOLD` | `0.5` | 风控转人工阈值 |
| `RISK_SALARY_MONTHLY_MAX` | `50000` | 月薪异常阈值（元） |
| `RISK_SALARY_DAILY_MAX` | `1500` | 日结单价异常阈值（元/天） |
| `ENABLE_VERIFY_UPLOAD` | `false` | 是否允许上传真实证件 |

## 风控与实名

### 岗位风控第一层（确定性规则）

[services/risk_rules.py](backend/services/risk_rules.py) 在**发岗时**执行，结果写入 `jobs.risk_status`：

| 规则 | 触发条件 | 分值 | 判定 |
| :--- | :--- | :--- | :--- |
| 敏感词 | 色情低俗 / 刷单诈骗 / 违规引流 / 违规收费 / 违法业务 | 0.85~0.98 | blocked |
| 联系方式外泄 | 手机号 / 微信号 / QQ 号 | 0.70 | review |
| 薪资异常 | 月薪 > 50k 或日结 > 1500/天 | 0.60~0.65 | review |
| 行业不匹配 | 岗位类目与企业行业明显冲突 | 0.55 | review |

- `blocked`：岗位强制存草稿，**上架接口返回 400**，须平台复核（`POST /api/admin/risk/jobs/{id}/review`）放行后才能上架。
- `review`：可正常上架，同时进 `/api/admin/risk/jobs?status=review` 待办队列。
- 每条命中都带 `evidence`（可解释），存于 `jobs.risk_points`。

> 第二层（LLM 语义）、第三层（行为建模）尚未实现，接口位置已预留。

### 实名认证

两步走，缺一步都不算 verified：

1. `POST /api/user/verify` —— 姓名 + 身份证 + 证件照 → `verify_status=pending`
2. `POST /api/user/verify/liveness` —— 人脸活体核验 → `verified / rejected / manual_review`

`manual_review` 进 `/api/admin/verifications` 人工队列，审核通过自动置 `verified`。

**闸门**：`POST /api/jobs/apply/{id}` 要求 `verify_status == verified`，未实名返回 403。

> Mock Provider 用 `face_image` 关键字控制结果：含 `reject/fail` → 拒绝；含 `manual/blur` → 转人工；其余 → 通过。
> 接腾讯云/支付宝时，实现 `services/liveness.py` 的同名 `verify()` 并注册即可，业务代码不动。

## 两个 Windows 必踩的坑（已由 run-backend.ps1 规避）

1. **psycopg 异步驱动不支持 ProactorEventLoop**
   `Psycopg cannot use the 'ProactorEventLoop' to run in async mode`
   → 启动前 `asyncio.set_event_loop_policy(WindowsSelectorEventLoopPolicy())`

2. **控制台 GBK 编码下 emoji 日志导致启动失败**
   `UnicodeEncodeError: 'gbk' codec can't encode character '\u2705'`
   → 设置 `PYTHONIOENCODING=utf-8`

3. **PS 5.1 响应解码坑（脚本内部已处理）**
   FastAPI 返回的 `application/json` 不带 `charset`，PS 5.1 会按 ISO-8859-1 解码，
   中文变成 `å...` 乱码。`_common.ps1` 已改为按 UTF-8 手工解码原始字节。

4. **PS 5.1 变量插值坑（写脚本时注意）**
   `"$id?status=5"` 会把 `$id?status` 当成变量名，得到 `/path/=5`。
   必须写 `"${id}?status=5"`。

5. **PS 5.1 单对象没有 `.Count`**
   `(@($arr) | Where-Object {...}).Count` 在只匹配到 1 个对象时返回 `$null`。
   要写成 `@($arr | Where-Object {...}).Count`。

## 测试数据清理

冒烟每次会新建 1 个岗位 + 1 条投递，长期跑会堆积。按外键顺序清理（子表先删）：

```sql
-- 1. 积分流水（order_id 是 application.id 的字符串）
DELETE FROM point_transactions
WHERE order_id IN (
  SELECT ja.id::text FROM job_applications ja
  JOIN jobs j ON j.id = ja.job_id
  WHERE j.title LIKE '冒烟岗位-%'
);

-- 2. 评价
DELETE FROM reviews
WHERE application_id IN (
  SELECT ja.id FROM job_applications ja
  JOIN jobs j ON j.id = ja.job_id
  WHERE j.title LIKE '冒烟岗位-%'
);

-- 3. 操作日志
DELETE FROM application_logs
WHERE application_id IN (
  SELECT ja.id FROM job_applications ja
  JOIN jobs j ON j.id = ja.job_id
  WHERE j.title LIKE '冒烟岗位-%'
);

-- 4. 面试（挂在 jobs 上）
DELETE FROM interviews
WHERE job_id IN (SELECT id FROM jobs WHERE title LIKE '冒烟岗位-%');

-- 5. 投递
DELETE FROM job_applications
WHERE job_id IN (SELECT id FROM jobs WHERE title LIKE '冒烟岗位-%');

-- 6. 岗位
DELETE FROM jobs WHERE title LIKE '冒烟岗位-%';
```
