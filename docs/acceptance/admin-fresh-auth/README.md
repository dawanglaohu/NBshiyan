# M7-T6 新鲜本人授权与忘密码隔离

## 复跑

使用 Node 22、pnpm 10、PostgreSQL 17 和项目锁定的 Playwright Chromium。为此任务准备空数据库 `m7t6_test`，沿用 CI 的本地 E2E 环境变量，使用测试账号及测试密钥。`AUTH_URL`、`APP_ORIGIN`、`NEXT_PUBLIC_SITE_URL` 和 `E2E_PORT` 指向同一测试服务。

```sh
pnpm install --frozen-lockfile
export DATABASE_URL='postgresql://postgres@127.0.0.1:5432/m7t6_test'
export M7T6_TEST_DATABASE_URL="$DATABASE_URL" M7T6_REQUIRE_DATABASE=true
pnpm exec prisma db push --skip-generate
node --import tsx --test tests/admin-action-grant-concurrency.db.test.ts
pnpm build
pnpm test:e2e e2e/admin-fresh-auth-integration.spec.ts --project=chromium --retries=0
```

浏览器入口为 `/en` 页脚的管理员登录。正常登录后，从后台导航打开个人信息并切换登录方式。忘记当前密码的场景在同一处打开改密验证，再沿忘密码链接进入恢复。恢复使用独立浏览器上下文，便于核对受限 cookie 空间和后台权限。`M7T6_FRAMES_DIR` 指向本地输出目录时，在三个视口保存脱敏操作帧。密度 JSON 在 Playwright 报告附件中。

## 验收映射

| 条款 | 检查 |
| --- | --- |
| E-72 | 浏览器提交登录已用的码、错误的当前密码、正确的当前密码与新码。核对拒绝无授权行、正确组合取得五分钟授权。PostgreSQL 并发测试用同一时间步申请两个用途，要求恰好签发一次且设备期限保持。 |
| E-73 | 两次同授权模式变更只提交一次，检查授权核销、凭证版本、撤销原因和审计次数。跨用途、跨目标、跨设备的拒绝保留相关状态。 |
| E-74 | 到期等号、撤销设备、凭证版本变化、禁用账号及管理员降权均有最终写入拒绝断言。浏览器另在授权签发前后对照原设备截止。 |
| E-08 | 浏览器从真实个人信息开关提交 PATCH，并核对旧会话失效及模式持久化。数据库测试核对两次并发切换后验证器和密码仍可用。绑定错码、绑定令牌过期、重放以及最终待确认记录、期限、版本检查复跑 `tests/admin-enroll-current-state.db.test.ts`。 |
| E-75 | 通过邮箱和 TOTP 登录并读取后台数据。仅会话及仅 TOTP 的重新验证和改密被拒，授权数与账号状态保持。独立的受限重绑只换验证器并记录恢复来源与结果，原密码保持有效。HTTP 多余密码字段由 `tests/admin-recovery-reentry.http.test.ts` 和 `tests/admin-recovery-confirm.db.test.ts` 的 R10 用例验证。 |

R1 覆盖 E-08 的过期验证码。现有 1920×1080 集成用例用合成账号走首次绑定，生成当期六位 TOTP，等待该码超出窗口后通过界面的「确认绑定」提交。绑定令牌与待确认记录保持有效，随后在同一记录上提交新码作正向对照。

2026-12-03（太平洋时间）以真实 standalone 和 PostgreSQL 17.5 实测。旧码跨过 2 个时间步时，绑定令牌和待确认记录分别剩余 86,347,477 毫秒和 548,316 毫秒。`POST /api/auth-admin/enroll/confirm` 返回 `401 bad_totp`。密码因素、待绑定验证器、恢复码、登录方式和凭证版本保持，失败次数增加 1。有效新码返回 200，启用验证器，保持无密码登录关闭，凭证版本增加 1，失败次数归零。[脱敏数据](evidence.json)

复核时，四条用例中的恢复绑定已返回 200，但 Chromium 无法再读取响应体。新鲜授权及恢复绑定现用浏览器收到的真实 JSON 摘要比对界面提交数据和库中记录。调整后的同次 Chromium 执行四条全部通过，零跳过、零重试。两次运行的计数及旧码、新码回执见 [evidence.json](evidence.json) 的 `reviewRound2`。

## 实测记录

2026-12-03（太平洋时间），使用 WSL、Node 22.17.0、pnpm 10.34.9、PostgreSQL 17.5 和 Next 15.5.28 standalone。应用源为 `61885a6f4e8cfd4902e8673508ac304ef8c59442`。Chromium 使用 Windows 上的 Chrome Headless Shell 156.0.8078.4，通过 WSL 本地连接执行项目 Playwright 用例。构建、lint、仓库类型检查、浏览器文件类型检查和知识库校验通过。

本卡 PostgreSQL 用例 9 条通过，相关既有用例 88 条通过。新 Chromium 用例 4 条及首次绑定 Chromium 用例 2 条通过，最终执行零跳过、零自动重试。三个视口均观察到已用时间步和错误密码返回 401，正确因子返回 200，授权到期与签发相距 300000 毫秒。模式切换返回 200，旧会话返回 401。无密码会话读取统计返回 200，仅会话和仅 TOTP 两种重新验证均返回 401，普通改密均返回 400，受限会话读取后台返回 401。新验证器完成绑定，原密码哈希保持，开始与完成审计均落库。

1920×1080 和 1440×900 的个人信息操作面 D1–D6 及 overflow 通过。恢复单卡的 D2 和 D6 为不适用，其余项通过。390×844 保留探针窄屏判定，D3 和 overflow 通过，本人模式开关达到 44px。固定定位验证弹层可见，边框、圆角、阴影、强调色和横向溢出通过 computed style 核对。探针在弹层内未识别内容区域，弹层密度保留原始诊断。

三份 GIF 各取同一运行中的五个真实页面状态，依次展示个人信息、本人验证、已用时间步提示、确认切换、返回登录。实录按视口保存：[1920×1080](https://github.com/dawanglaohu/NBshiyan/blob/9215d7d3d0df2f37e025055639023b399f2d9aec/m7t6-1920.gif?raw=true)、[1440×900](https://github.com/dawanglaohu/NBshiyan/blob/9215d7d3d0df2f37e025055639023b399f2d9aec/m7t6-1440.gif?raw=true)、[390×844](https://github.com/dawanglaohu/NBshiyan/blob/9215d7d3d0df2f37e025055639023b399f2d9aec/m7t6-390.gif?raw=true)。文件指纹、HTTP 回执、脱敏测量和计数见 [evidence.json](evidence.json)。

## CI 执行门禁

PG17 步骤对本任务启用必需数据库，按文件验证 9 条并发与失效用例通过、零跳过。A3 校验全部 322 条与 main 分区 291 条的完整性与互斥性。4 条本人验证浏览器用例在独立应用进程运行，逐条匹配收集标识、Chromium 项目和首次执行结果。其他 main 用例按原分段执行，其中主段为 251 条。
