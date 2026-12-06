# M7-T9 分发与隔离恢复验收

**隔离交付验收通过。** 主干基线为 `26e488e2360a34c1d3bf2f37fd8f4d8819d79cb4`。原导入器通过双镜像扫描并提升候选，候选和固定旧镜像均读回了同一恢复账号。本次未提供可核验的生产备份，清单将该来源登记为 `not_connected`。生产上一版镜像身份仍待核验。[机器可读证据](evidence.json) · [主干 CI](https://github.com/dawanglaohu/NBshiyan/actions/runs/47668589521)

## 镜像、schema 与回退

| 检查 | 实测结果 |
|---|---|
| 构建与导入 | `git archive` 归档头与主干 SHA 一致。runner、migrate 均为 `linux/amd64`。包 SHA-256 为 `939d35ea312867299c86007f4a5715ef883230986323249816ec6ac789e2d8d8`。原 `deploy/import-and-scan.sh` 退出 0，归档内容、镜像 ID、平台、revision、公开参数及两镜像秘密值扫描均通过。 |
| Schema | 从历史 14 表 fixture 开始，部署前备份完成。锁定的 migrate 镜像生成 81 条加法语句，原 `plan_problems` 放行，`db push --skip-generate` 后漂移退出 0。 |
| Standalone | 用只读运行的候选 ID 启动。Chromium 实测首页白底、黑字、2px 黑边、0 圆角、无阴影。同意后点击目录，服务端确认了该次 `/en/products` 的 `page_view`。TLS 入口和应用均在本机隔离环境。 |
| 备份恢复 | 从已登录的合成管理员与已收到分析事件的源库制作真实归档。一次性 PG17 执行单事务恢复，源库与恢复库业务行摘要一致，恢复库漂移退出 0。 |
| 凭据与实际切换 | 恢复库投入服务前，在一个事务中使旧凭据失效。候选上旧 cookie 返回 401，新登录读回同一账号。停候选并启动固定旧镜像后，旧 cookie 仍为 401，恢复后会话读取同一账号返回 200，正常退出后返回 401。两侧数据库 OID 均为 `17758`。 |
| E-65 | `deploy/ops-report.py --source backup` 上报后，通过管理员 `GET /api/admin/stats?sources=backup` 核对。只有归档时为 `not_connected/unavailable`。绑定完成元数据后为 `ok/partial`。同档验证后为 `ok/full`。后两次均显示归档完成时间 `2026-12-06T16:03:21.109Z`。 |

候选应用 ID 为 `sha256:0097748f6a416cf17a305993667b65c4fc60e7e4c8d3432cc599db0d9ce10f71`，固定旧镜像 ID 为 `sha256:aaa3bdd8206a2552b67bce77dfe1025c9811844a9b6c0773283ceb006dce9c82`，旧镜像源码为 `1fdbbd3afa6e318a811063cb8f9da9a5338619c7`。两次启动使用不同容器、相同恢复数据库和相同凭据配置。完整版本、实际 ID、归档摘要、命令、回执与时间见[交付证据](evidence.json)。

## 旧业务页面

| 任务与页面 | 同一主干 SHA 的验证 |
|---|---|
| M3-T21 询盘列表、详情、备注 | 9 个 Chromium 用例。过滤、分页、状态、分配、备注、角色限制和匿名化沿原业务 API。两档桌面和手机的适用密度、overflow 均通过。[视觉产物](https://github.com/dawanglaohu/NBshiyan/actions/runs/47668589521/artifacts/15998160939) |
| M3-T21 详情内往来邮件、回复框 | 1920×1080 的往来记录 D6 空白带为 0px，上限 258px。390×844 两区 D3 通过，两档页面和区域 overflow 为 0。主题与正文为黑色，标签为 14px/20px。1440×900 的真实发送、451 后手动重试、禁发和 off 回退在独立 SMTP 作业通过。[邮件业务产物](https://github.com/dawanglaohu/NBshiyan/actions/runs/47668589521/artifacts/15995523299) |
| M3-T22 未归类邮件 | 三尺寸及门禁共 4 例。未归类入口隐藏，直达 404，无相关请求。关闭页面不参与业务区域密度判定。[浏览器报告](https://github.com/dawanglaohu/NBshiyan/actions/runs/47668589521/artifacts/15997517848) |
| M3-T23 模型上传和预览 | 8 例。两角色的上传、检查、预览、确认发布与宽屏触控通过。`/admin/models` 实测 307 到 `/admin/models/new`。[视觉产物](https://github.com/dawanglaohu/NBshiyan/actions/runs/47668589521/artifacts/15998160939) |
| M3-T24 规格列表、品类编辑器 | 5 例。角色访问、八键 PUT/GET、刷新持久和无效 MOQ 拒绝通过，列表/编辑器三档适用密度和溢出通过。[视觉产物](https://github.com/dawanglaohu/NBshiyan/actions/runs/47668589521/artifacts/15998160939) |
| M3-T25 站点设置、组织设置、图片库、账号表 | E-110 三档均通过，覆盖布局、焦点、保存及冲突。[具名结果](https://github.com/dawanglaohu/NBshiyan/actions/runs/47668589521/artifacts/15997517848) |

邮件桌面截图见[往来记录](mail-after/1920x1080-thread.png)与[回复框](mail-after/1920x1080-composer.png)。手机截图见[往来记录](mail-after/390x844-thread.png)与[回复框](mail-after/390x844-composer.png)。合成历史邮件用于真实读取与渲染，发送保持禁用。SMTP 业务证据来自同一 SHA 的独立作业。

## 集成覆盖与生产边界

访客媒体、产品咨询、后台收件、会话、恢复、再授权、分析和旧业务逐页证据均绑定主干 `26e488e2360a`。运维补跑覆盖备份来源状态、服务重启后的 cron 消费与受保护角色拒绝。专用咨询 disabled-load 和 lost-response/TLS 变体沿用 M7-T4 历史证据。同头用例、对应产物和未完成项见[集成清单](evidence.json)。

生产部署仍需核验实际备份、上一版镜像及 M7-T8 的来源批准。演练使用一次性数据库、隔离 Docker 引擎与本机 HTTPS 转发。备份、密钥、会话和原始认证日志均留在隔离环境。[来源与批准](../provenance/README.md)

## 复跑入口

1. 在当前任务工作树核对完整 SHA 已合入主干，以 `git archive --format=tar` 导出至 planning 的 `build-source`，用 `git get-tar-commit-id`、干净索引和源文件摘要核对归档。沿 `deploy/build-offbox.sh` 已审公开参数、BuildKit、双 target、预检和打包步骤执行。清除本次预检留下的 SHA 标签后，以原 `deploy/import-and-scan.sh` 校验并导入分发包。
2. 在隔离 PG17 执行原 `deploy.sh` 的 `schema_sync`，使用导入通过的 migrate 镜像。顺序为 `backup-postgres.sh pre-deploy`、Prisma diff、`plan_problems`、`prisma db push --skip-generate`、同向 diff 加 `--exit-code`。
3. 从有真实业务读取和分析回执的数据库执行 `deploy/backup-postgres.sh daily`。对同一归档执行 `pg_restore --list` 和 `pg_restore --exit-on-error --single-transaction --no-owner -d <fresh-db>`。比对有序业务行摘要。在恢复库完成会话版本提升、设备/恢复会话撤销、一次性材料核销。依次运行候选和固定旧镜像，核对健康、相同账号与旧凭据。
4. 独立的本机 standalone 使用 17 节 E2E 配置。以 `M7T9_DELIVERY_SMOKE=1 pnpm test:e2e e2e/delivery-smoke.spec.ts` 核首页和真实事件。用 `M7T9_MAIL_LAYOUT=1 GITHUB_SHA=<sha> NEXT_PUBLIC_ADMIN_MAIL=http pnpm test:e2e e2e/delivery-smoke.spec.ts --project=chromium` 运行邮件两档，再以 `off` 重启复核关闭行为。邮件视觉用例限定本机一次性 `m7t9_r1_mail` 数据库。

修复前的 `87dc5d2b` 导入及旧镜像诊断见[原始分发记录](https://github.com/dawanglaohu/NBshiyan/blob/662661a9f9ccdc41e578def333407f826817bdf4/docs/acceptance/delivery/evidence.json)。原始视觉失败、截图校验和与关闭回退见[历史实测](r1-evidence.json)。
