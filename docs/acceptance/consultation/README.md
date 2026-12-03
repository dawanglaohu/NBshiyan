# M7-T4 询盘与人工咨询终验

## 独立部署开关

`CHAT_AVAILABLE` 是服务端运行时配置。未设置或设为 `1` 时启用，`0` 时停用。其他值拒绝启动。修改后重启部署实例，同一个 standalone 构建可以在两态运行。

产品目录保持 60 秒 ISR。页面挂载后，所有产品卡共用一次同源 GET /site/chat-availability.txt；它只返回 0 或 1，不缓存，也不创建会话。询盘入口随目录一同渲染，聊天入口在收到启用值后出现。联系页在请求时读取启动配置。停用时，产品卡和联系页显示人工咨询不可用。产品询盘和联系页的邮箱入口仍可操作。页内原开关仅在启用态显示。已经打开的标签页需要刷新来更新页面提示，服务端写入口按当前部署配置执行。

停用时，访客会话、咨询首条消息及已有会话追加的 POST 返回 `503 service_unavailable` 与 `Cache-Control: private, no-store`。部署门禁在会话、限流及写入业务前执行，旧 cookie 不能继续写消息或产生出箱。已有会话可读，运营和已入队通知仍沿各自原来的入口处理。

## 验收入口

从英文或俄文首页的可见产品入口打开 3D 目录，在 `corrugated-boxes` 卡进入询盘或人工咨询。启用态使用真实拒绝同意、Auth.js 登录及 ADMIN/SALES 收件箱操作，覆盖 1920×1080、1440×900 和 390×844。另跑丢失回执、同 UUID 重放及 TLS 拒绝通知。

停用态先用启用部署签发的 cookie 读取原会话，再尝试三类写入并核对数据库。浏览器从产品卡进入联系页，通过原邮箱入口聚焦邮箱字段，提交真实询盘并核对同一产品 slug。

## 复现

在仓库根目录，使用 Node 22、冻结 pnpm 依赖、Chromium 和隔离 PostgreSQL 17。数据库名为 `m7t4_consultation_e2e`，应用及数据库地址使用 loopback。沿仓库 E2E 约定设置合成 Auth.js、TOTP、CRON 和 Turnstile 配置。独立 Turnstile 夹具默认使用 3984，单独启动 standalone 时将 `TURNSTILE_VERIFY_URL` 指向同端口。构建时使用测试 Turnstile site key。

SMTP 故障用例需要独立本机 TLS 接收端、合成发件配置与 `CHAT_NOTIFICATION_TO`。接收端出示未受信的证书，应用按正常路径校验证书并记录拒绝。通知链接使用合成 HTTPS 站点，Auth.js 和浏览器仍使用隔离 HTTP origin。

```sh
pnpm install --frozen-lockfile
pnpm exec prisma db push --skip-generate
pnpm exec playwright install chromium --only-shell
pnpm build
CHAT_AVAILABLE=1 pnpm test:e2e --config docs/acceptance/consultation/playwright.config.ts
```

容量测量先在启用态运行 `M7T4_CAPACITY_MODE=seed`，通过真实 HTTP 得到 33 个访客会话与持久消息。将 `M7T4_CAPACITY_SESSIONS` 指向仓库外私有目录中的新文件，文件含短期测试 cookie，完成后由测试环境回收。

```sh
M7T4_CAPACITY_MODE=seed node --import tsx docs/acceptance/consultation/capacity.ts
```

复用同一 standalone 构建及数据库，先启动 `CHAT_AVAILABLE=0` 测停用，确认所有咨询表计数为零增量，再重启 `CHAT_AVAILABLE=1` 测启用。每次测量设置实际 `M7T4_APP_PID`、`M7T4_PG_PID`、`M7T4_PG_VERSION`，并将模式设为 `disabled` 或 `enabled`。

```sh
M7T4_CAPACITY_MODE=disabled node --import tsx docs/acceptance/consultation/capacity.ts
M7T4_DEPLOY_MODE=disabled CHAT_AVAILABLE=0 pnpm test:e2e --config docs/acceptance/consultation/playwright.config.ts
```

每态同档并发、每档 5 波。每个客户端顺序请求同一产品联系页、申请新访客会话、用原 cookie 提交首条消息、用原 cookie 向原会话追加。对照使用相同初始咨询表计数和相同已签发的会话，记录每端点状态与 p50/p95/p99、峰值在途、应用 RSS 和数据库 postmaster RSS。启用态相应新增会话、咨询正文和通知，停用态四张咨询表保持零增量。独立浏览器套件记录用例执行结果，默认 A3 继续收集既有清单。

## 容量与限制

该对照衡量隔离 Linux 下短时 loopback HTTP 负载。数据库 RSS 只覆盖 postmaster 主进程。真实流量分布、应用多实例、运营轮询、SMTP 连续投递和媒体下载容量需按部署环境实测。开关作用在访客新写入，历史读取依然可用。

<!-- r1-results:begin -->

| 并发 | 停用 POST 状态 | 启用 POST 状态 | 联系页 p95 停用 / 启用 (ms) | 首消息 p95 停用 / 启用 (ms) | 应用峰值 RSS 停用 / 启用 (MiB) |
| --- | --- | --- | --- | --- | --- |
| 1 | 503 | 200 | 158.2 / 85.3 | 25.1 / 175.6 | 240.9 / 249.1 |
| 8 | 503 | 200 | 505.6 / 451.7 | 91.9 / 368.8 | 266.4 / 278.4 |
| 24 | 503 | 200 | 1277.3 / 1485.5 | 184.7 / 1111.3 | 367.0 / 408.0 |

每态采集 660 次 HTTP 请求。四张聊天表的初始计数均为 33。停用零增量，启用新增 165 个会话凭据、165 条咨询、330 条消息与 330 条通知。

启用态四条、停用态一条浏览器用例均通过，retry 为 0。逐例状态、分位延迟、在途并发、接收回执和数据库计数见 [R1 机器可读证据](r1-evidence.json)。

启用态首轮 3/4。英文桌面询盘链接的请求返回 200，客户端导航超过原断言的 7 秒窗口；点击前登记精确目的 URL 的导航等待后，随后一次复跑在目标收件箱行显示前执行了密度测量。等该行可见后再按原 D1–D6 指标测量，在新 schema 上完整复跑启用与停用两组。

<!-- r1-results:end -->

首次终验的浏览器及旧开关复现保留在 [初次证据](evidence.json)。
