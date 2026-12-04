# M7-T5 受限恢复与单管理员兜底

## 复跑

使用 Node 22、pnpm 10、PostgreSQL 17、Python 3 和项目锁定的 Chromium。在隔离 Linux 实例内运行，TTY 套件由实例的 OS owner 执行。创建空库 `m7t5_recovery_http` 和 `m7t5_recovery_e2e`。两套验证共用同一个 standalone 构建，各自使用独立数据库。沿用 CI 的 E2E 测试配置和测试密钥，让 `AUTH_URL`、`APP_ORIGIN`、`NEXT_PUBLIC_SITE_URL` 和 `E2E_PORT` 指向同一个本地地址。

```sh
pnpm install --frozen-lockfile
export E2E_PORT=3100
export AUTH_URL=http://localhost:3100 APP_ORIGIN=http://localhost:3100 NEXT_PUBLIC_SITE_URL=http://localhost:3100
export DATABASE_URL='postgresql://postgres:postgres@127.0.0.1:5432/m7t5_recovery_http'
pnpm exec prisma db push --skip-generate
pnpm build
cp -r .next/static .next/standalone/.next/
cp -r public .next/standalone/
PORT="$E2E_PORT" HOSTNAME=127.0.0.1 node .next/standalone/server.js
```

在第二个终端载入相同测试配置，运行 HTTP、数据库和真实终端套件。每次重跑使用重新创建的空 HTTP 测试库。测试会从受保护账号接口确认工作进程读取了同一数据库。

```sh
export M7T5_TEST_DATABASE_URL='postgresql://postgres:postgres@127.0.0.1:5432/m7t5_recovery_http'
M7T5_REQUIRE_HTTP=1 node --import tsx --test tests/admin-recovery-concurrency.db.test.ts
```

结束 HTTP 实例后，在同一构建端口运行浏览器 suite。Playwright 会启动 standalone 并准备静态资源。令 `M7T5_FRAMES_DIR` 指向任务的本地 planning 目录，可选保存六帧脱敏 PNG。Playwright JSON 报告中的 `m7t5-recovery-evidence` 记录状态码和原始探针结果。

```sh
export DATABASE_URL='postgresql://postgres:postgres@127.0.0.1:5432/m7t5_recovery_e2e'
pnpm exec prisma db push --skip-generate
M7T5_E2E=1 pnpm test:e2e e2e/admin-recovery-integration.spec.ts --project=chromium --retries=0
```

浏览器可见入口为 `/en` 页脚的管理员登录，随后点击 “Cannot use your authenticator?”。本地 CLI 驱动通过终端送入两次合成密码，验证回显关闭，并把一次性 permit 交给同一测试进程。原始终端文本、密码、URI、一次性码和 session cookie 均不进入验收记录。

## 验收映射

| 条款 | 可观察证据 |
| --- | --- |
| E-10 | 登录表单无恢复码字段。入口独立，邮箱单独提交无法建立受限会话。无材料选项只展示服务器所有者路径。匿名账号授权与改密路由返回 401，库中无新 permit 或会话。 |
| E-11 | 两个真实请求在 PostgreSQL 的同一 User 锁上等待。相同码返回 200 和 401，各异的码均返回 200，重放均返回 401。异码场景按最终会话版本验证只有最新受限会话可 enroll。受限 cookie 具有 Secure、HttpOnly、SameSite 和路径限制。把实际收到的受限 cookie 送到后台 API 和 SSR，分别观察拒绝和回登录。 |
| E-14 | 重载后重新 enroll 得到同 URI 和期限，DB 验证原密码、验证器保持。将一次性测试库中的受限期限置为已过，真实 confirm 返回 401 并提交撤销，旧有效因素保持。过期 cookie 和已用码拒绝，剩余码启动新流程。 |
| E-15 | 空库只建立一个活动 ADMIN，恢复码为零。真实无 TTY 命令拒绝，旧初始化改密命令在真实 TTY 中拒绝已绑定账号。OS owner 的 permit 绑定目标、原因、版本与 15 分钟期限。旧密码在签发、开始和错码后保持，最终新 TOTP 提交才生效，并写入签发、开始、完成审计。旧设备下一请求拒绝，已用 permit、旧恢复码及已完成 cookie 均不可使用。十枚新码一次展示并对应持久哈希，离页、后退和刷新无法取回。新因素随后经普通登录进入后台。 |

## 实测

2026-12-04（太平洋时间）使用 WSL 中的 Next 15.5.28 standalone、PostgreSQL 17.5 和 Linux OS-owner TTY。WSL 测试进程连接 Windows 上同版本的 Playwright Chromium 156.0.8078.4，使用独立上下文和合成管理员。

新增 HTTP 与 TTY 套件 4 条通过，既有 Node 回归 82 条通过。新增 Chromium 套件在 1920×1080、1440×900、390×844 各通过一条，零跳过和零重试。三个视口的测量覆盖入口、无材料提示、错误、提交中、受限状态、恢复重入和一次展示。移动视口保留探针原始不适用项，并单独检查 44px 触控目标。浏览器录像来自同次通过的真实请求与交互，录制时遮盖输入、URI、二维码与恢复码。构建身份、请求状态、计算样式、完整密度测量和 GIF 指纹见 [脱敏证据](evidence.json)。

三份实录可按视口查看。[1920×1080](https://github.com/dawanglaohu/NBshiyan/blob/4e179e993eaa0d0c9956ddec8e9f63fdb78a0807/m7t5-1920.gif?raw=true)、[1440×900](https://github.com/dawanglaohu/NBshiyan/blob/4e179e993eaa0d0c9956ddec8e9f63fdb78a0807/m7t5-1440.gif?raw=true)、[390×844](https://github.com/dawanglaohu/NBshiyan/blob/4e179e993eaa0d0c9956ddec8e9f63fdb78a0807/m7t5-390.gif?raw=true)。

既有浏览器回归 10 条通过。其中过期用例首轮在首页导航超时，在独立数据库和应用实例上按原超时设置复跑通过。默认 A3 收集 322 条。

第 1 轮复跑中，1920×1080 在最终普通登录后等待后台导航超时，另两个视口通过。服务端已记录该账号恢复后的登录成功。见[分视口结果和审计时间](review-round-1.json)。 修复后，测试先等登录回调和导航前的账号读取完成，再验证后台导航及独立账号请求。在专用 PG17 上三个视口一次全部通过。见[受控对照与正式运行时序](review-round-1-resolution.json)。

## CI 接线

CI 的 `e2e` 作业在 standalone 构建后创建两个专用 PostgreSQL 17 数据库。`M7T5_REQUIRE_HTTP=1` 在 Linux OS-owner 身份下运行四条 HTTP 与 TTY 用例。浏览器步骤设置 `M7T5_E2E=1`，按三个具名视口核对 Chromium 结果，每个视口须一次通过。默认 A3 仍收集 322 条。通过后的脱敏截图保存在该次作业的 `m7t5-recovery-frames` 产物中。
