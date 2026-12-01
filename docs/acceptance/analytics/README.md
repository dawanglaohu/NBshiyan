# M7-T3 分析链终验

## 复跑

准备 PostgreSQL 17 的两个空数据库。浏览器套件使用独立的 `m7t3_analytics_e2e` 和应用进程，按现有 Playwright 配置启动同一分支的 Next standalone。数据库套件使用 `m7t3_analytics_db`，每次创建随机 schema，校验连接和 PostgreSQL 版本后才写入。两个库名都可追加小写字母或数字后缀。

```sh
pnpm install --frozen-lockfile
M7T3_TEST_DATABASE_URL='postgresql://postgres@127.0.0.1:5432/m7t3_analytics_db' \
M7T3_REQUIRE_DATABASE=true node --import tsx --test tests/analytics-time-integration.db.test.ts
```

按 CI 的 E2E 配置提供隔离数据库、Auth.js、TOTP、同意签名和 cron 测试参数。应用的 `AUTH_URL`、`APP_ORIGIN` 与 `E2E_PORT` 对应。保留模式设为 `dry-run`，浏览器使用已安装的 Chromium。

```sh
export DATABASE_URL='postgresql://postgres@127.0.0.1:5432/m7t3_analytics_e2e'
pnpm prisma db push --skip-generate
pnpm build
M7T3_E2E=1 pnpm test:e2e e2e/analytics-integration.spec.ts
```

`M7T3_GIF_FRAMES` 指定可选录制目录。每次录制使用空的专用库和独立应用进程。Playwright 结果包含链路 JSON 和三个视口的密度探针 JSON。浏览器测试由 `M7T3_E2E=1` 注册。

## CI 验收

- **M7-T3 PostgreSQL 17 分析链验收** 使用独立的 `m7t3_analytics_db`，要求 `analytics-time-integration.db.test.ts` 通过 6 条，失败、跳过、取消和 TODO 均为 0。
- **M7-T3 Chromium 分析链验收** 使用空的 `m7t3_analytics_e2e` 与新启动的 standalone 应用，启用 `M7T3_E2E=1`。Playwright JSON 必须记录 `analytics-integration.spec.ts` 在 Chromium 首次运行通过 1 条，跳过、失败和不稳定用例均为 0。
- 主干加入两项首次绑定用例后，默认 A3 清点为全量 274、主段 243。M7-T3 由独立步骤收集。M7-T3 的原始 TAP、Playwright JSON、应用日志与端口检查归档在 `playwright-report` 的 `e2e-evidence` 下。[PR #587 当前提交的 CI 检查](https://github.com/dawanglaohu/NBshiyan/pull/587/checks)

## 证据对应

| 边界 | 核验路径 |
| --- | --- |
| E-42 | 从首页拒绝及后来撤回，经可见 Products 导航驱动实际 GLB 控件。观测浏览器发出的分析 POST、同意 cookie 和库内事件。 |
| E-61 | 从可见同意与产品入口记下原始 `productSlug/viewId`，调用部署表中的五分钟作业 POST。以可见管理员登录及后台导航进入看板，比较整站和产品筛选 GET、实际日聚合与原始行。 |
| E-63 | 在真实下载路径分别中断、挂起和放行 GLB，检查每个 `viewId` 的终态及耗时样本。独立用例只提交 start，再补第二个 start 和一个终态，以区分 0%、无分母 null 和耗时样本数。 |
| E-56 | 纽约春秋两次 DST 切换使用固定服务端时钟和真实入库。检查当地午夜及相邻毫秒、回拨的两个 01:30、恰好迟到 48 小时和多 1 毫秒。 |
| E-81 | 在同一 revision 中保留已提交的数据和水位，使用真实租约重领，在新作业完成后调用旧代次写入路径，复核行和水位。 |
| E-48、E-88 | 比对 30 天和 13 个自然月候选的前一毫秒、等号和后一毫秒，检查 dry-run、未授权删除拒绝、失效后查询范围和旧事件重放拒绝。HTTP 回执的候选数沿用旧三表口径，新日聚合候选在同一 PostgreSQL 候选查询中分项核对。 |

时区设为东京后，早于原始覆盖的范围在新 revision 无数据。显式查询旧 revision 使用行内纽约时区。分阶段聚合只在受信任的切换日期前补缺，同日现代聚合优先。UTC 日 live/consumed marker 的缺键以 0 比较。


## 本轮结果

2026-11-30（太平洋时间）在 WSL 运行 Next.js 15.5.28 standalone、Chromium 156.0.8078.4 和 PostgreSQL 17.5。应用运行时代码来自 `9ea4849775e6dd6f429702a1eadd21bec3a3e4a3`。后台使用测试账号经公开登录入口进入，再从可见后台导航打开看板。部署模板的 `*/5` 固定作业由测试发送相同的真实 POST 请求。下载中断与挂起仅作用于 GLB 网络请求，采集、聚合、Auth.js 与统计 GET 使用应用本身。

| 站点日 2026-12-01（UTC，revision 1） | 整站 | corrugated-boxes |
| --- | ---: | ---: |
| 授权匿名浏览器 | 1 | 1 |
| 页面 PV | 4 | null（no_data） |
| 产品归因访问 | 10 | 2 |
| GLB 发起 / 成功 / 失败 | 11 / 3 / 8 | 3 / 1 / 2 |
| 有效耗时样本 / 均值 | 11 / 11249.18 ms | 3 / 10384 ms |

8 个失败终态中一半为 LOAD_ERROR，一半为 TIMEOUT。拒绝和撤回期间浏览器零分析 POST。无发起时成功率与平均耗时均为 null。只发生失败的作业轮次显示 0%。看板来源时间对应日聚合的发布时间，JobState 的成功时间记录稍后的事务完成。证据包含 viewId、产品 slug、发布和完成时刻、两个统计范围和三组密度读数。[浏览器证据 JSON](browser-evidence.json) · [操作录屏](consent-to-stats.gif)

1920×1080 与 1440×900 的 D1–D6 及 overflow 全部通过。390×844 是窄屏对照，D3 和 overflow 通过，探针将其余 D 项标记为不适用。三个视口的横向溢出均为 0。

- 新增 PostgreSQL/HTTP 套件 6/6 通过。旧 revision 的 UTC marker 在行内纽约时区下判定覆盖。新作业在旧 GET 读取日行之后提交，旧请求保持完整的旧快照，随后请求读取完整的新快照。过期租约回写被拒绝。
- 保留候选包含 2 条原始事件和 2 条现代日聚合。默认 dry-run 删除 0，`dryRun:false` 在隔离库返回 `FAILED/forbidden` 且删除 0。浏览器运行使用实际生产形态的 cron 路由，未授权请求同样返回 `FAILED`、删除 0。
- M2-T7 浏览器回归 5/5，M6-T6 统计 HTTP 浏览器回归 1/1，前置 PostgreSQL 与规则回归 129/129。上述测试均无跳过。Linux `pnpm build`、`pnpm lint`、两套新增用例的 ESLint 和知识库校验通过。
- Playwright 默认清点 272，A3 主段 241，显式启用后单独清点 M7-T3 1 条。以上清点来自本地 Playwright `--list`。

前置回归命令使用各用例已有的专用 PostgreSQL URL，并显式启用必需数据库门禁。

```sh
node --import tsx --test tests/model-event-rules.test.ts \
  tests/analytics-day-boundaries.test.ts tests/analytics-retention-plan.test.ts \
  tests/analytics-retention.db.test.ts tests/analytics-settings.http.test.ts \
  tests/jobs-runtime.http.test.ts tests/stats-query.db.test.ts
pnpm test:e2e e2e/model-events.spec.ts --grep '真实浏览器|未同意|下载失败|超时|同页接受'
pnpm test:e2e e2e/stats-core-api.spec.ts
```
