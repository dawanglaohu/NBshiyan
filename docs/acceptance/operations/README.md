# M7-T7 运维来源与通知重启终验

## 运行入口

在隔离 Linux 环境使用 Node 22、锁定的 pnpm 10、PostgreSQL 17 和本项目的 Chromium。为两个用例分别准备空的 loopback 数据库，库名以 `m7t7_` 开头。按第 17 节设置测试应用变量，使用专用测试凭据和真实 Auth.js 登录。设置绝对路径 `M7T7_RUNTIME_DIR` 指向私有临时目录，并给 `CRON_SECRET` 配置至少 32 字符的测试值。

使用 `NEXT_PUBLIC_ADMIN_MAIL=off` 构建，设置 `NEXT_PUBLIC_ADMIN_API=http`。重启用例需要端口 3000、465，需在独立网络环境把 `M7T7_SMTP_HOST` 指向只解析到 `127.0.0.1` 的 `.test` 域名，并提供 OpenSSL 与带 `crond` 的 BusyBox。可用 `M7T7_BUSYBOX` 指定 BusyBox 路径。测试进程需能绑定 465 和启动该环境的私有 crontab。

```sh
pnpm install --frozen-lockfile
pnpm build

# DATABASE_URL 指向第一个新建的隔离库
pnpm exec prisma db push --skip-generate
M7T7_OPERATIONS_ACCEPTANCE=1 pnpm test:e2e e2e/operations-sources-integration.spec.ts

# DATABASE_URL 指向第二个新建的隔离库
pnpm exec prisma db push --skip-generate
M7T7_RESTART_ACCEPTANCE=1 node --import tsx --test tests/chat-notification-restart.integration.test.ts
```

浏览器用例通过 Playwright 配置启动 standalone 并复制静态资源。单独运行重启用例前需把 `.next/static` 和 `public` 放入 standalone 产物的对应目录。M7-T7 的浏览器用例显式加入隔离运行。A3 默认收集实测仍为 272 条。

## 证据判定

| 边界 | 观察结果 |
| --- | --- |
| E-64 | 通过独立管理员会话对照真实统计 GET。HTTP 分母包含已接线的 2xx、4xx 和 5xx，分子只增加 5xx，旧 Auth.js CSRF 路由排除。统计返回 `instrumented_routes`、`partial`。隔离 SMTP 对三封聊天通知分别在 DATA 后给出 250、554 和断开连接，持久出箱各累计一次真实发送尝试。统计按 `sent=1`、`failed=1`、`unknown=1` 投影。 |
| E-65 | 缺少备份目录时，备份来源显示未接入。仅含未做恢复验证的归档元数据时，保留归档元数据的完成时间，覆盖为 `partial`。归档夹具用于验证展示语义，恢复演练由 M7-T9 单独验收。 |
| E-67 | 受控上传目录变得不可用后，运维上报器返回失败结果。看板继续展示 2 KiB 旧值与原始成功时间，真实询盘和核心统计读取继续成功。 |
| E-94 | 未登录和真实 EDITOR 会话直接调用带通知状态的聊天接口，分别收到 401、403。cron 拒绝仅带会话或错误 Bearer 的请求。关闭既有邮件功能时，既有邮件页面和配置接口返回 404，独立聊天适配器仍发送包含受保护会话链接的通知。三条已提交出箱在重启后由真实分钟 cron 消费，访客重放获得相同消息 ID 和接收时间。 |

部署行的五段时间表达式和 Node 请求由 BusyBox crond 原样执行。隔离应用直接监听部署命令使用的 loopback 端口，替代容器内的 `docker exec`。通过作业开始时间、原出箱主键、SMTP `Message-ID` 和统计结果关联证据。用例仅保存汇总，邮件正文和凭据留在进程内。

浏览器运行将 JSON 附在 `operations-source-evidence`。重启用例在 TAP 诊断中输出分钟触发时间、HTTP 结果、代次和投递计数。

## 隔离实测记录

2026-11-30（PST），Node 22.17、PostgreSQL 17.5、Chromium 和 Next.js standalone。两项新增验收各通过 1 条，均无跳过。表中时间为 UTC。

| 观测 | 实测结果 |
| --- | --- |
| 分钟调度 | 2026-12-01 01:44:00.616 触发，01:44:01.635 完成，HTTP 200，作业代次 1。应用重启前已提交三条出箱。 |
| SMTP 与投影 | 三次 SMTP 尝试各关联一条原出箱。看板返回 sent、failed、unknown 各 1，queued、sending 均为 0。既有 mail 来源为 not_connected。 |
| 受保护入口 | 匿名 401，EDITOR 403。仅带管理员会话或错误 Bearer 调用 cron 均返回 401。访客重放三条原消息，接收时间和消息 ID 保持一致。 |
| 单源中断 | 存储从 ok 进入 stale，2048 字节及成功时间 2026-12-01 01:48:04.388 保留。真实询盘计数仍为 1，访客核心源继续返回 no_data。 |
| 备份 | 待恢复验证的元数据保留完成时间 2026-12-01 01:46:08.386。浏览器只显示部分覆盖。 |
| HTTP 计数 | 分母增加 3，5xx 分子增加 1。结果为 1/11，标为 partial 和 instrumented_routes。 |

关联回归在隔离 PostgreSQL 上通过 99 条，另有逐源状态和可靠性 API 两条 Chromium 用例通过。逐源状态用例在统计重试响应待交付时触发后台收件箱轮询，核对轮询返回 200、统计 GET 恰好一次，以及旧值与原成功时间。

使用 Zod 4.6.7 的生产代码（`900ef19e`）和验收用例（`37050279`）在 PostgreSQL 17.5 上复跑，两项终验与两项 Chromium 回归全部通过。分钟作业于 2026-12-01 06:29:00.807 UTC 启动，三条原出箱均尝试一次，投递成功、明确失败和结果未知各一条。存储中断后仍显示 2048 字节，成功时间保持 06:28:23.251 UTC，未验证备份仍为部分覆盖。生产审计使用空豁免，high 与 critical 均为 0。
