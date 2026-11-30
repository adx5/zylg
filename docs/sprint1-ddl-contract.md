# Sprint 1 · 三轨制 / 合同链 · 建表 DDL 与接口契约

> 状态：**待 PM 签字**（签字后才落库写代码）
> 版本：v1.0　日期：2026-11-30
> 对应决策：三轨制、红章合同链、200+draft 柔性兜底、多租户 2FA

---

## 一、ER 关系总览

```mermaid
erDiagram
    JOBS ||--o{ JOB_PUBLISH_PATHS : "job_id"
    JOB_PUBLISH_PATHS ||--o| RESPONSIBILITY_CHAINS : "publish_path_id"
    JOBS ||--o{ RESPONSIBILITY_CHAINS : "job_id"
    USERS ||--o{ JOB_PUBLISH_PATHS : "publisher_user_id"
    COOPERATION_ENTITIES ||--o{ JOB_PUBLISH_PATHS : "publisher_entity_id"
    USERS ||--o| USERS : "otp_secret/otp_enabled"
    INVITATION_CODES ||--o{ USERS : "注册来源"
```

设计原则：

- **副档案不独立对外**：`job_publish_paths` 多行挂同一 `job_id`，只有 `is_main_record = true` 的一条对外展示；
- **合同链一对一**：每条代发路径必须且只能有一条责任链（企业直发不需要）；
- **城市强隔离**：两张新表都带 `city_id` 且必填，DAO 层强制 `WHERE city_id = ?`。

---

## 二、DDL（PostgreSQL 16）

### 2.1 `job_publish_paths` 发岗路径表

```sql
CREATE TABLE job_publish_paths (
    id                  BIGSERIAL PRIMARY KEY,
    job_id              BIGINT      NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    path_type           VARCHAR(20) NOT NULL,
    is_main_record      BOOLEAN     NOT NULL DEFAULT FALSE,
    publisher_user_id   BIGINT      NOT NULL REFERENCES users(id),
    publisher_entity_id BIGINT      REFERENCES cooperation_entities(id) ON DELETE SET NULL,
    city_id             VARCHAR(10) NOT NULL,
    status              VARCHAR(20) NOT NULL DEFAULT 'draft',
    reject_reason       TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ,

    CONSTRAINT ck_path_type CHECK (path_type IN ('enterprise_self', 'cert_broker', 'zero_market')),
    CONSTRAINT ck_path_status CHECK (status IN ('draft', 'pending_review', 'active', 'rejected', 'stopped'))
);

-- 同一岗位只能有一条主档案
CREATE UNIQUE INDEX uq_job_path_main ON job_publish_paths (job_id) WHERE is_main_record;
-- 同一岗位同一路径类型不可重复
CREATE UNIQUE INDEX uq_job_path_type ON job_publish_paths (job_id, path_type);
-- 属地大盘 / 审核队列查询
CREATE INDEX ix_job_path_city_status ON job_publish_paths (city_id, status);
CREATE INDEX ix_job_path_publisher ON job_publish_paths (publisher_user_id);
```

**字段说明**

| 字段 | 说明 |
|---|---|
| `path_type` | `enterprise_self` 企业直发 / `cert_broker` 持证经纪人代发 / `zero_market` 属地零工市场代发 |
| `is_main_record` | 主副档案标识。企业直发永远为主；代发场景由平台运营指定主档案，其余为副档案 |
| `status` | 单条路径的独立状态，最终对外状态取主档案 |
| `reject_reason` | 驳回原因，C/B 端可见 |

### 2.2 `responsibility_chains` 责任链表

```sql
CREATE TABLE responsibility_chains (
    id              BIGSERIAL PRIMARY KEY,
    job_id          BIGINT      NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    publish_path_id BIGINT      NOT NULL REFERENCES job_publish_paths(id) ON DELETE CASCADE,
    city_id         VARCHAR(10) NOT NULL,
    chain_level     SMALLINT    NOT NULL DEFAULT 0,
    nodes           JSONB       NOT NULL DEFAULT '[]'::jsonb,
    contract_files  JSONB       NOT NULL DEFAULT '[]'::jsonb,
    chain_hash      CHAR(64)    NOT NULL,
    hash_algo       VARCHAR(16) NOT NULL DEFAULT 'sha256',
    status          VARCHAR(20) NOT NULL DEFAULT 'pending_review',
    verified_at     TIMESTAMPTZ,
    verified_by     BIGINT      REFERENCES users(id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT ck_chain_level CHECK (chain_level BETWEEN 0 AND 999),
    CONSTRAINT ck_chain_status CHECK (status IN ('pending_review', 'verified', 'rejected', 'invalid'))
);

-- 一条代发路径只能有一条责任链
CREATE UNIQUE INDEX uq_chain_path ON responsibility_chains (publish_path_id);
-- 防篡改校验 / 反查
CREATE INDEX ix_chain_hash ON responsibility_chains (chain_hash);
CREATE INDEX ix_chain_city_status ON responsibility_chains (city_id, status);
```

**`nodes` 结构（0~999 级，支持任意层级）**

```json
[
  { "level": 0, "role": "zero_market", "user_id": 901, "entity_id": 12, "name": "登封零工市场", "signed_at": "2026-11-30T10:00:00Z" },
  { "level": 1, "role": "cert_broker", "user_id": 88,  "entity_id": 33, "name": "张三劳务", "cert_no": "HR-410185-0012", "signed_at": "2026-11-30T10:05:00Z" },
  { "level": 2, "role": "employer",    "user_id": 43,  "entity_id": 21, "name": "中部物流园", "signed_at": "2026-11-30T10:10:00Z" }
]
```

**`contract_files` 结构**

```json
[
  { "node_level": 0, "type": "red_seal_contract", "url": "https://cdn/.../a.pdf", "sha256": "…", "uploaded_by": 901 },
  { "node_level": 1, "type": "red_seal_contract", "url": "https://cdn/.../b.pdf", "sha256": "…", "uploaded_by": 88 }
]
```

**`chain_hash` 计算规则（后端唯一实现，写入后不可变）**

```
payload = json.dumps({
    "job_id": job_id,
    "path_type": path_type,
    "nodes": nodes_sorted_by_level,
    "contract_files": sorted(contract_files, key=lambda x: (x["node_level"], x["sha256"]))
}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

chain_hash = sha256(payload.encode("utf-8")).hexdigest()
```

校验时机：① 提交上架时；② 平台审核读取时；③ Gov 导出取证时。
`chain_hash` 与重算结果不一致 → 责任链标记 `invalid`，岗位退回 `draft`。

### 2.3 多租户 2FA

```sql
ALTER TABLE users ADD COLUMN otp_secret  VARCHAR(64);
ALTER TABLE users ADD COLUMN otp_enabled BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE users ADD COLUMN otp_bound_at TIMESTAMPTZ;

CREATE TABLE admin_otp_logs (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    action      VARCHAR(20) NOT NULL,          -- setup / verify / disable / failed
    ip          VARCHAR(64),
    user_agent  TEXT,
    success     BOOLEAN     NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_otp_logs_user ON admin_otp_logs (user_id, created_at DESC);
```

**强制范围（PM 已定）**：`hq_admin`（超管）、`hq_finance`（财务）登录必须携带 `otp_code`；
其余管理角色可自愿开启。未绑定 OTP 的上述角色，登录返回 `otp_binding_required`，只放行绑定接口。

### 2.4 配套改动（已有表）

```sql
-- 岗位表增加主路径快照，避免列表页多表 JOIN
ALTER TABLE jobs ADD COLUMN main_path_type VARCHAR(20);
ALTER TABLE jobs ADD COLUMN chain_status   VARCHAR(20);
CREATE INDEX ix_jobs_main_path ON jobs (city_id, main_path_type, publish_status);
```

---

## 三、状态机与「200 + draft」契约

### 3.1 岗位状态

```
draft ──上架请求──► pending_review ──审核通过──► active
  ▲                      │
  └──────审核驳回────────┘
active ──下架──► stopped ──重新上架──► pending_review
```

### 3.2 柔性兜底规则（**严禁 403**）

| 场景 | HTTP | 响应 |
|---|---|---|
| 资质过期 / 资料不全 / 合同链缺失 | **200** | `{"code":0,"status":"draft","reason":"QUALIFICATION_EXPIRED","message":"已暂存草稿，更新资质后自动上架"}` |
| 合同链哈希校验失败 | **200** | `{"code":0,"status":"draft","reason":"CHAIN_HASH_MISMATCH","message":"合同材料校验未通过，已暂存草稿"}` |
| 内容审核拦截（AI/规则） | **200** | `{"code":0,"status":"draft","reason":"CONTENT_BLOCKED","message":"内容需调整，已暂存草稿：<原因>"}` |
| 权限/身份不符（越权） | 403 | 保持 403（这是安全边界，不是业务兜底） |

前端据此统一处理：`status === 'draft'` 时提示 message，并展示「去完善资质 / 去修改内容」按钮。

---

## 四、API 契约（OpenAPI 3.0 摘要）

完整文件见 `docs/sprint1-openapi.yaml`，可直接导入 Swagger UI。

### 4.1 发岗（三轨制）

```yaml
POST /api/jobs/create:
  summary: 创建岗位（自动挂主路径）
  requestBody:
    required: true
    content:
      application/json:
        schema:
          type: object
          required: [title, salary, location, path_type]
          properties:
            title: { type: string }
            salary: { type: string }
            location: { type: string }
            path_type:
              type: string
              enum: [enterprise_self, cert_broker, zero_market]
            publisher_entity_id: { type: integer, nullable: true }
            promotion_points: { type: integer, default: 0 }
  responses:
    '200':
      description: 一律返回草稿（新增统一落 draft）
      content:
        application/json:
          example:
            code: 0
            status: draft
            job_id: 1024
            path_id: 88
            message: 已保存到草稿箱，完成资质与合同链后可上架
```

### 4.2 责任链提交

```yaml
POST /api/jobs/{job_id}/responsibility-chain:
  summary: 提交红章合同链（代发路径必填）
  parameters:
    - { name: job_id, in: path, required: true, schema: { type: integer } }
  requestBody:
    content:
      application/json:
        schema:
          type: object
          required: [publish_path_id, nodes, contract_files]
          properties:
            publish_path_id: { type: integer }
            nodes:
              type: array
              minItems: 1
              items:
                type: object
                required: [level, role, user_id]
                properties:
                  level: { type: integer, minimum: 0, maximum: 999 }
                  role:  { type: string, enum: [zero_market, cert_broker, employer] }
                  user_id: { type: integer }
                  entity_id: { type: integer }
                  cert_no: { type: string }
            contract_files:
              type: array
              minItems: 1
              items:
                type: object
                required: [node_level, type, url, sha256]
                properties:
                  node_level: { type: integer }
                  type:       { type: string, enum: [red_seal_contract, authorization_letter] }
                  url:        { type: string, format: uri }
                  sha256:     { type: string }
  responses:
    '200':
      description: 已受理并等待审核
      content:
        application/json:
          example:
            code: 0
            status: pending_review
            chain_id: 301
            chain_hash: 9f2c...e7
    '409':
      description: 该路径已有责任链（重复提交）

GET /api/jobs/{job_id}/responsibility-chain:
  summary: 查询责任链（B 端本人 / 管理端 / Gov 取证）
  responses:
    '200':
      content:
        application/json:
          example:
            code: 0
            data:
              chain_id: 301
              chain_hash: 9f2c...e7
              hash_valid: true
              nodes: [...]
              contract_files: [...]
              status: verified
```

### 4.3 上架（200 + draft 契约）

```yaml
POST /api/jobs/{job_id}/publish:
  summary: 上架（触发资质校验 + 合同链校验 + 内容审核）
  responses:
    '200':
      description: 成功或柔性退回草稿，均为 200
      content:
        application/json:
          examples:
            activated:
              value: { code: 0, status: active, risk_status: pass, message: 岗位已上架 }
            fallback_draft:
              value:
                code: 0
                status: draft
                reason: QUALIFICATION_EXPIRED
                message: 已暂存草稿，更新资质后自动上架
    '403':
      description: 仅身份越权时返回（非业务兜底）
```

### 4.4 登录 + 2FA + 邀请码

```yaml
POST /api/auth/login:
  summary: 登录（生产环境关闭自动注册，新用户必须带邀请码）
  requestBody:
    content:
      application/json:
        schema:
          type: object
          required: [phone, target_role]
          properties:
            phone: { type: string }
            target_role: { type: string, enum: [worker, merchant, provider] }
            invite_code: { type: string, description: 生产环境新用户必填 }
            otp_code:    { type: string, description: 超管/财务必填 }
  responses:
    '200':
      content:
        application/json:
          examples:
            normal:
              value: { code: 0, data: { token: "...", roles: ["worker"], home: "/worker/home" } }
            need_otp:
              value: { code: 0, data: { need_otp: true, otp_binding_required: false } }
    '401': { description: OTP 验证失败 }
    '403': { description: 邀请码无效 / 自动注册已关闭 }

POST /api/auth/2fa/setup:
  summary: 生成 OTP 绑定（返回 otpauth:// 二维码 URI + 一次性恢复码）
POST /api/auth/2fa/verify:
  summary: 校验 6 位动态码并完成绑定
```

### 4.5 录用防死锁（并行单）

```yaml
POST /api/jobs/application/{app_id}/hire:
  summary: 录用（检测工人是否有未结单的 hired 工单）
  responses:
    '200':
      content:
        application/json:
          examples:
            ok:
              value: { code: 0, status: hired }
            conflict_warning:
              value:
                code: 0
                status: hired
                warning:
                  code: PARALLEL_ORDER
                  message: 该工人名下有 1 个未结单工单，已强制录用并记录预警
                  active_app_id: 77
      description: 允许强制录用，后台写预警记录，C 端展示提醒
```

---

## 五、新增数据字典

| 枚举 | 取值 |
|---|---|
| `path_type` | `enterprise_self` / `cert_broker` / `zero_market` |
| `path.status` | `draft` / `pending_review` / `active` / `rejected` / `stopped` |
| `chain.status` | `pending_review` / `verified` / `rejected` / `invalid` |
| `publish 返回 reason` | `QUALIFICATION_EXPIRED` / `CHAIN_HASH_MISMATCH` / `CHAIN_MISSING` / `CONTENT_BLOCKED` / `OK` |

---

## 六、开发顺序（签字后执行）

| 步骤 | 内容 | 预估 |
|---|---|---|
| 1 | 迁移 `0021`：三张新表 + jobs 两个快照字段 | 0.5d |
| 2 | 责任链哈希服务 + 单测（同一 nodes 不同顺序哈希一致） | 0.5d |
| 3 | 发岗三轨制接口 + 上架 200+draft 改造 | 1d |
| 4 | 2FA（TOTP）+ 登录改造 + 强制范围 | 1d |
| 5 | 邀请码注册闭环（已完成 70%）+ 地推渠道统计 | 0.5d |
| 6 | 前端：发岗三轨选择、合同链上传、草稿提示、OTP 绑定 | 2d |
| 7 | 回归：sprint0-verify + 新增 sprint1-verify | 0.5d |

---

## 七、需要 PM 确认的 4 个细节

1. **主档案指定权**：多路径并存时，谁把某条设为 `is_main_record`？我建议**运营在审核后台指定**，B 端不可自选。
2. **持证经纪人资质字段**：`cert_no` 来源是现有 `cooperation_entities.ext_info` 还是要单开经纪人证照表？（当前无独立经纪人证照存储）
3. **2FA 强制范围**：除超管/财务，`city_gov` 是否也强制？政务账号被撞库风险更高。
4. **合同链文件上限**：单链最多几份红章文件、单文件大小上限？（建议 ≤10 份 / ≤20MB，走对象存储）
