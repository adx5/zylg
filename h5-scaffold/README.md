# 众业领工 · H5「赚零花」独立工程（脚手架）

> **本目录是独立仓库的初始化模板，不属于主仓库。**
> Sprint 2 开工时：`git init` 后推送到独立仓库（如 `linggong-h5`），
> 与主仓库的部署流水线、安全组、限流策略**完全隔离**。

## 为什么物理隔离

1. H5 承载高并发微任务流量，需要独立限流与防刷；
2. 外部广告联盟被审核或 DDoS 时，不能连累主 App 的找工作业务；
3. 主后端只对 H5 开放 `/api/h5/*` 命名空间（已在 `backend/routers/h5.py` 占位）。

## 技术栈

Vue3 + Vite（单页，移动端 375 宽），无 SSR。

## 目录约定

```
src/
  main.js
  App.vue
  api/h5.js          # 统一访问 /api/h5/*，带 AccessTicket
  views/Tasks.vue    # 任务列表
  views/Sign.vue     # 电子签约（手写签名板）
```

## 关键约束（Sprint 2 实现）

| 约束 | 说明 |
|---|---|
| AccessTicket | App 通过 webview 注入一次性票据，后端校验后立即销毁 |
| killPage() | 票据失效或离开 App → 白屏，**不弹报错** |
| 电子签约 | 未签《灵活用工协议》强制拉起签名板，落 `h5_agreement_logs` |
| 广告链路 | H5 → JSBridge → App 原生拉起穿山甲 → 回调 `POST /api/h5/task/callback` |
| 频控 | 单日上限 500 分 / 单日广告 10 次 |

## 本地启动（Sprint 2）

```bash
npm install
npm run dev
# 代理 /api 到主后端（本地 8888）
```

## CI

独立的 `.github/workflows/ci.yml`，只跑本仓库的构建与单测，
**不引用主仓库 workflow**，互不阻塞。
