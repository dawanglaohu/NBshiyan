# M7-T4 询盘与人工咨询终验

## 验收入口

从英文或俄文首页的可见产品入口打开 3D 产品目录，在 `corrugated-boxes` 产品卡提交 **询盘** 和 **人工咨询**。访客通过真实同意界面拒绝分析。运营从页脚登录，经后台收件箱进入该咨询。浏览器覆盖 1920×1080、1440×900 和 390×844，涵盖 ADMIN 与 SALES。

[浏览器套件](../../../e2e/visitor-consultation-integration.spec.ts)关联真实 HTTP 响应、PostgreSQL 持久行和页面状态。容量探针使用同一 standalone 的真实 HTTP 接口。

| 边界 | 可核查的行为 |
| --- | --- |
| E-16、E-31 | 两个产品动作保留同一 slug。收到首条消息后显示服务端回执。运营持久化回复后，页面通过 `afterSeq=1` 得到 seq 2 的人工消息。 |
| E-18、E-37 | 浏览器在服务端真实提交成功后丢弃首次响应。当前标签页保留正文和 UUID，重试取得原回执。库中保留一条消息及一条通知记录，收件箱保留一行。 |
| E-31 | 隔离 TLS 接收端拒绝通知，真实 operations 作业记录 `FAILED`，两个界面仍显示同一消息的收件状态。前置产品咨询套件另验证数据库拒写时无回执。 |
| E-40 | 拒绝分析后仍可咨询。检查必要 HttpOnly cookie、浏览器存储、分析网络请求和第三方聊天域名。 |
| E-20 | 容量结果涵盖当前服务上的无聊天负载和有聊天负载。真实部署级聊天停用、停用容量和停用后的业务路径仍待验证。 |

## 实测结果

生产构建来自 `99919cdf6e32` 的应用源码。真实 standalone、Chromium 156 和隔离 PostgreSQL 17.5 在 WSL2 运行。验证码使用仓库本机 Turnstile 夹具，SMTP 故障来自独立本机 TLS 端口。

- M7-T4 浏览器核对 4/4。三视口闭环在同一次执行通过。丢回执用例首次在自动重放未结束时超时，修正观察窗口后定点复跑通过。所有最终成功用例的 Playwright retry 均为 0。
- 定向 Node / PostgreSQL 测试通过 115/115。默认 A3 实际收集为 304 条，全量集合的主分区为 273 条，专用配置独立收集 4 条。
- 仓库 lint、新增文件 lint、专用 TypeScript 检查和 `pnpm build` 通过。仓库原有 lint warnings 见构建日志。
- 前置产品咨询与联系页开关回归验证 7/7，仍未通过 0。首轮有 3 项超时。定点复跑使用独立 schema、用例自己的真实登录和 30 秒默认断言等待，保留各次状态。

共采集 825 个 HTTP 样本，无效 0 个。WSL 提供 8 个逻辑 CPU，应用 cgroup 无独立内存上限，压测期间 WSL 可用内存最低 4.87 GiB。

[执行证据](evidence.json)记录完整状态、样本和 p50/p95/p99。表中每一档同一进程先测联系页，再测加入聊天流量。

| 并发客户端 | 联系页单独 p95（ms） | 联系页加聊天 p95（ms） | 聊天首消息 p95（ms） | 应用峰值 RSS（仅联系 / 加聊，MiB） |
| --- | --- | --- | --- | --- |
| 1 | 15.2 | 17.6 | 133.5 | 354.3 / 354.6 |
| 8 | 68.6 | 71.3 | 251.6 | 354.7 / 377.6 |
| 24 | 191.8 | 229.1 | 633.6 | 380.4 / 394.4 |

旧开关两态现场验证为 `aria-checked=false` 时 POST 200, `aria-checked=true` 时 POST 200。两次均出现可编辑聊天框，询盘和邮箱入口同时可见。

## 复现

从仓库根目录运行。使用 Node 22、冻结 pnpm 安装和隔离 PostgreSQL 17，数据库名为 `m7t4_consultation_e2e`，数据库地址及站点地址使用 loopback。沿现有 E2E 约定设置合成 Auth.js 密钥和 `ADMIN_TOTP_KEY`，`AUTH_URL` 与 `APP_ORIGIN` 指向 `http://localhost:$E2E_PORT`。`CRON_SECRET` 使用独立合成值。专用配置的 Turnstile 夹具默认在 3984，可通过 M7T4_TURNSTILE_PORT 改端口。已单独启动的 standalone 应使用相同的 TURNSTILE_VERIFY_URL。构建时使用测试站点 key，询盘 POST 和数据库写入仍走应用。

通知故障套件需要为 standalone 配置本机 SMTP 域名、465 端口、合成发件配置和 `CHAT_NOTIFICATION_TO`。将该域名仅在应用进程环境中解析到隔离 TLS 监听器，由未信任证书触发真实 SMTP 握手失败。保留证书校验。邮件中的咨询链接使用合成 HTTPS `NEXT_PUBLIC_SITE_URL`，浏览器和 Auth.js 仍使用隔离 HTTP origin。

```sh
pnpm install --frozen-lockfile
pnpm exec prisma db push --skip-generate
pnpm exec playwright install chromium --only-shell
pnpm build
pnpm test:e2e --config docs/acceptance/consultation/playwright.config.ts
```

配置使用仓库现有 standalone 启动器并选择专用测试文件。可设置 `M7T4_EVIDENCE_DIR` 导出三视口的可见状态截图、密度 D1–D6 指标、控件样式和精确消息 ID。故障案例只在专用数据库和 SMTP 环境执行。应单独查看四条用例的执行结果，默认 A3 的收集和执行范围不包含这一专用套件。

## 容量与降级

在 Linux 启动同一构建的 standalone 和隔离数据库。提供实际进程 PID 和数据库版本，使用 `connection_limit=5&pool_timeout=10`。探针从 `E2E_PORT` 读取端口，在相同进程下为每档并发先测产品联系页 GET，再测相同 GET 加聊天会话、首消息与回读。每档 5 波，单次请求上限 15 秒。JSON 记录状态、无效样本、p50/p95/p99、RSS 和系统可用内存。数据库 postmaster RSS 仅衡量主进程。结果反映 loopback 的合成用户请求，生产体量、真实旺季流量、运营轮询、媒体传输和 SMTP 连续失败容量需要单独实测。

```sh
M7T4_APP_PID=<app-pid> M7T4_PG_PID=<postmaster-pid> M7T4_PG_VERSION=<version> \
  node --import tsx docs/acceptance/consultation/capacity.ts > consultation-capacity.json
```

E-20 待补生产支持路径。联系页的 `HumanContactNotice` 只切换本地状态与说明，联系页始终单独渲染 `ContactChatEntry`，产品卡有自己的 `ProductChatEntry`。访客会话与首消息处理器均未读取部署级可用性配置。仅操作该本地按钮无法关闭访客聊天 HTTP 路径。后续终验需用已有部署配置流程接入独立开关，覆盖真实可用性反馈与访客端新增工作门禁，再在同等负载下重跑启用与关闭两组，确认产品询盘和原联系方式依然可达。
