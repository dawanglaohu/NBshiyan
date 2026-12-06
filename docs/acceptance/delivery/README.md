# M7-T9 分发与隔离恢复验收

验收基线为主干 `87dc5d2b03d8125d660b8ec165aa45fa3f9950f9`。发布判断以[交付证据](evidence.json)的逐项结果为准。GitHub 同一 SHA 的记录包括应用构建、PG17、Chromium 和独立邮件验收。[CI 运行](https://github.com/dawanglaohu/NBshiyan/actions/runs/47527649681)

**分发门禁阻断。** 原导入器确认了两个镜像的 manifest、SHA、平台、revision 和公开参数，两镜像在隔离秘密值扫描中均为零命中。发布检查在 `static/chunks/7236-c45d4507c659cb68.js` 命中 `http://localhost:3000/api/auth`。该字面量来自锁定的 `next-auth@5.0.0-beta.32` 的 `parseUrl` 默认值。导入器退出 1，按原规则移除了加载标签。复核所需的支持路径是 `deploy/import-and-scan.sh` 和 `deploy/tests/import-scan.test.sh`。两处未纳入本任务有效范围。

独立 schema 演练复用原备份和 `schema_sync` 步骤，81 条 SQL 通过加法计划门禁，`db push` 后漂移为零。真实备份在一次性 PG17 恢复后读回同一账号，旧 cookie 返回 401。上一版镜像在该恢复库上启动，`/api/health` 和 `/en` 返回 200，匿名后台账号查询返回 401。候选的原导入拒绝使正式回退切换无法完成。

## 第 1 轮返工（PR #613）

- **R1 `blocked`。** 复查远端 `main` 仍为 `87dc5d2b03d8125d660b8ec165aa45fa3f9950f9`。该 SHA 的归档锁定了含同一默认 URL 的 Auth.js 版本。原导入退出 1 的结果继续生效，原扫描规则保留。当前没有解决该命中的已审主干输入，因此本轮没有新的导入退出 0、候选镜像或发布链回执。 [原导入证据](evidence.json) · [主干提交](https://github.com/dawanglaohu/NBshiyan/commit/87dc5d2b03d8125d660b8ec165aa45fa3f9950f9)
- **R2 `blocked`。** 上一个已审版本 `1fdbbd3a` 的镜像在恢复库上独立启动过。候选尚未通过导入，因此没有本轮实际切换前后的镜像对、业务读取或失效凭据结果。生产 `previous` 身份仍未核验。 [原恢复与旧镜像证据](evidence.json)
- **R3 已补证，视觉检查有未通过项。** 同一 `87dc5d2b` 的 standalone 用真实后台会话读取隔离库中的合成旧记录，邮件配置和往来邮件接口均返回 200。1920×1080 回复框通过 D1–D6，往来记录区的 D6 量得 920px 内部空带，高于 258px 上限。390×844 两区通过适用的 D3。两个尺寸的页面与邮件区域横向溢出均为 0。两个尺寸的主题与正文文字实测 `rgb(28, 28, 28)`，主题标签为 `13px` 且行高为 `normal`。模板把 `.ml` 和 `.ml-compose` 放在同一元素，邮件样式中的后代选择器未命中。 [两档计算样式与探针](r1-evidence.json) · [桌面往来记录](r1-mail/1920x1080-thread.png) · [桌面回复框](r1-mail/1920x1080-composer.png) · [手机往来记录](r1-mail/390x844-thread.png) · [手机回复框](r1-mail/390x844-composer.png)

R3 使用既有 `http` 模式，发送保持禁用。两档新证据用于视觉和只读链路，1440×900 的同 SHA 业务报告记录实际 SMTP、451 重试与 off 回退。复跑的 off 运行时读取旧记录，邮件配置和往来接口仍为 404，回复框隐藏。未归类邮件仍返回 404，模型入口仍返回 307 到 `/admin/models/new`。本轮 Chromium 取得两条 HTTP 视觉失败与一条 off 回退通过，均无跳过或重试。 [1440×900 业务产物](https://github.com/dawanglaohu/NBshiyan/actions/runs/47527649681/artifacts/15936287072)

复跑 R3 时将同一 SHA 的 standalone 以 `http` 邮件模式构建，通过 `M7T9_MAIL_LAYOUT=1 GITHUB_SHA=<archived-sha> NEXT_PUBLIC_ADMIN_MAIL=http pnpm test:e2e e2e/delivery-smoke.spec.ts` 运行两档测量。`DATABASE_URL` 指向本机一次性 `m7t9_r1_mail`，Turnstile 接到既有隔离测试服务。用 `NEXT_PUBLIC_ADMIN_MAIL=off` 重启后运行相同命令复核回退。Playwright 附件保留四张原生尺寸 PNG 和三条脱敏 JSON。

## 分发与恢复

| 验收项 | 复核入口 |
| --- | --- |
| 1．镜像、schema、standalone | 对照证据的 `distribution`、`schema` 和 `standalone`。由任务工作树核对完整 main SHA，再用 `git archive` 导出到任务 planning 的 `build-source`。沿 `deploy/build-offbox.sh` 的白名单、固定 BuildKit、两个 target、镜像检查和打包段执行。导入从 `deploy/import-and-scan.sh` 的 manifest 段开始，Git 祖先、归档身份与源文件校验在外层完成。 |
| 2．恢复、回退与 E-65 | 对照 `restore`、`rollback` 和 `backupReporting`。在任务专用 PostgreSQL 上验证 custom-format dump、事务恢复、业务行摘要及真实应用读取。`pg_restore --list` 只检查档案目录。备份完成时间与恢复验证元数据须绑定同一档案，缺少可信来源时由报告器和统计接口显示 `not_connected`。 |
| 3．集成终验与交付边界 | 对照 `integration` 和 `releaseGates`。备份、凭据、原始日志和受保护资产留在隔离环境。恢复候选的现有来源与批准缺项见 [M7-T8](../provenance/README.md)。 |
| 4．旧业务逐页复核 | 对照下表的页面和 `legacyPages` 中的证据。以成功的首轮具名测试和实际产物为依据。两种桌面视口核 D1–D6，手机核适用项和横向溢出。 |

## 旧业务页面

| 任务 | 页面或区域 | 同 SHA 证据与业务结果 |
| --- | --- | --- |
| M3-T21 | 询盘列表、详情、备注表单 | 9 条 Chromium 通过。三尺寸列表、详情和表单的适用密度项及 overflow 通过。过滤、翻页、日期、状态、分配、备注与刷新持久，另有角色拒绝、错误和匿名化路径。 |
| M3-T21 | 询盘详情内的往来邮件 | 1440×900 的 `http-real`、`http-disabled`、`off` 分别通过 1 条，包含 SMTP 实发、451 重试和关闭回退。1920×1080 与 390×844 的逐区样式、密度和溢出见第 1 轮 R3。 |
| M3-T22 | 未归类邮件 | 4 条门禁用例通过。1920×1080、1440×900、390×844 均为 404、无横向溢出。侧栏入口、相关请求和实际组件均为零，受门禁保护的业务面无适用密度项。 |
| M3-T23 | `/admin/models` → `/admin/models/new`，模型上传、检查、预览、确认发布 | 8 条 Chromium 通过。ADMIN/EDITOR 的三尺寸实测与两条宽屏粗指针用例。模型面包屑仍重定向到上传页。上传、GLB 请求、检查阻断、排序、二次确认和发布均走原入口。模型各工作区在桌面 D1–D6 通过，手机适用项和 overflow 通过。 |
| M3-T24 | 规格列表、品类编辑器 | 5 条 Chromium 通过。列表和编辑器两档桌面 D1–D6 通过，手机适用项和 overflow 通过。ADMIN/EDITOR 可读写，SALES 页面 404、接口 403。八键 PUT、GET、刷新与无效 MOQ 拒绝有独立证据。 |
| M3-T25 | `/admin/settings`、`/admin/settings?section=org`、图片库、`/admin/users` | 3 条具名 E-110 用例在三尺寸首次通过。覆盖设置页面和账号表的适用密度、CSS、焦点、保存与冲突。账号恢复仍从现有验证动作进入。 |

具名测试与下载产物均来自上述 head。使用 `gh run view 47527649681 --log` 核对测试执行，用 `gh run download 47527649681 --dir <planning>/artifacts` 获取 JSON、PNG、录像与阶段记录。[浏览器作业](https://github.com/dawanglaohu/NBshiyan/actions/runs/47527649681/job/145697655722) · [邮件作业](https://github.com/dawanglaohu/NBshiyan/actions/runs/47527649681/job/145697655904)

## 冒烟入口

从已经应用 schema 的本机隔离数据库启动 standalone。沿 17 节 E2E 环境配置运行 `M7T9_DELIVERY_SMOKE=1 pnpm test:e2e e2e/delivery-smoke.spec.ts --project=chromium`。用例读取健康接口和首页计算样式，由可见按钮取得同意，随后点击目录链接并核对真实 `page_view` 的服务端确认。Playwright 附件 `delivery-smoke` 保存样式、HTTP 状态和该次事件 ID。

## 隔离演练命令

在任务工作树运行 `git merge-base --is-ancestor "$PIN_SHA" origin/main`，将 `git archive --format=tar "$PIN_SHA"` 输出到 planning，用 `git get-tar-commit-id` 核归档身份，再解到 `build-source`。用 `sha256sum` 核对 Dockerfile、`.dockerignore`、BuildKit 配置、部署脚本和 schema。主候选和回退版本均从同一已有仓库的归档构建。

- 在专用 Docker socket 上执行 `build-offbox.sh` 的公开参数检查、Dockerfile 与 BuildKit pin、两个 `docker buildx build --platform linux/amd64 --pull --load --provenance=false --sbom=false` target、镜像预检及打包段。保留脚本原有 revision 和 build-arg 标签，归档由 `docker save`、`zstd` 和 `sha256sum` 生成。使用 `import-and-scan.sh` 从 manifest 检查开始的原子步骤校验和导入。在隔离引擎里确认目标镜像 tag 缺失后执行导入，证明实际由分发包恢复镜像。
- 架构升级使用 `deploy.sh` 的 `schema_sync`，从部署目录调用 `backup-postgres.sh pre-deploy`。锁定 migrate 镜像运行 `prisma migrate diff --from-schema-datasource prisma/schema.prisma --to-schema-datamodel prisma/schema.prisma --script`，经 `deploy/plan-check.sh` 的 `plan_problems` 判定后执行 `prisma db push --skip-generate --schema prisma/schema.prisma`，随后同向 diff 加 `--exit-code`。候选通过导入后才可进入此步骤。
- 带合成业务数据的恢复演练使用 `pg_dump -Fc -Z 6 --no-owner`，先经 `pg_restore --list` 验档案目录，再执行 `pg_restore --exit-on-error --single-transaction --no-owner -d <fresh-isolated-db>`。比对有序业务行的 SHA-256 与目标库的 Prisma 漂移，按一次事务使旧凭据失效，再以 Linux standalone 读取恢复库。对同一归档用 `python3 deploy/ops-report.py --source backup` 实际上报，在经过 Auth.js 登录的 `/api/admin/stats?sources=backup` 检查结果。

启动检查使用 `STANDALONE_TEST=1 node --import tsx --test tests/standalone-start.test.ts`。运维回归在一次性库运行 `M6T3_REQUIRE_DATABASE=true M6T3_TEST_DATABASE_URL=<isolated-pg-url> node --import tsx --test tests/ops-report.test.ts`。目录、仓库外归档和恢复验证时间的口径见 [18 节](../../PackJoyU-开发文档/04-执行/18-部署与运维.md)。本次导入阻断后的独立 schema 演练使用归档中的锁定 Prisma CLI `6.19.3`，正式候选迁移仍待导入门禁通过。

备份恢复会带回旧会话版本和一次性材料。恢复数据库投入服务前先使受影响的设备、恢复会话、grant、permit、challenge 和一次性恢复材料失效，再验证新登录。旧版本若缺当前设备和版本守卫，后台继续维护关闭。生产操作须依据获准的目标镜像、备份与凭据处置记录。
