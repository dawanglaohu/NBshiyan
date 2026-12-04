# M7-T2 后台会话终验

## 复跑

使用 Node 22、冻结锁文件、PostgreSQL 17 和 Playwright Chromium。准备两个独立的空测试库 `m7t2_session_http` 和 `m7t2_session_e2e`。库名可追加下划线和小写字母或数字后缀。为 standalone 和 Playwright 提供现有 CI 的本地 E2E 配置，所有密钥和账号均使用测试值。Playwright 的 `AUTH_URL`、`APP_ORIGIN`、`NEXT_PUBLIC_SITE_URL` 和 `E2E_PORT` 指向同一个本地服务。

```sh
pnpm install --frozen-lockfile
export M7T2_TEST_DATABASE_URL='postgresql://postgres@127.0.0.1:5432/m7t2_session_http'
export DATABASE_URL='postgresql://postgres@127.0.0.1:5432/m7t2_session_e2e'
DATABASE_URL="$M7T2_TEST_DATABASE_URL" pnpm exec prisma db push --skip-generate
pnpm exec prisma db push --skip-generate
pnpm build
M7T2_REQUIRE_HTTP=1 node --import tsx --test tests/admin-session-http-integration.test.ts
M7T2_E2E=1 pnpm test:e2e e2e/admin-session-integration.spec.ts
```

HTTP 测试启动独立的 Next standalone 进程，使用随机测试签名密钥和本机 PostgreSQL。IPC 控制该进程的 `Date`，用于测试到期前 1ms、到期等号和到期后 1ms。数据库断连仅切断该进程的 TCP 连接，核对用连接保持可用。显式启用 HTTP 测试时，缺少专用地址会使测试失败。

Chromium 通过 `/en` 页脚进入实际登录表单，选中记住设备。首次续期前将隔离测试设备的整条时间线前移 16 分钟，保留创建、活动及截止时间的先后关系。聚焦后台页面并按 Shift 产生一次 activity 请求。测试从页面的原生 Fetch 响应复制这次回执，将原响应交给应用，并核对浏览器保存的 cookie。随后关闭整个浏览器进程，再用原磁盘 profile 启动。两个拒绝用例在浏览器关闭后分别前移服务端设备时间线、经真实 Auth.js `signout` 撤销 sid。重开后 Chromium 仍持有服务器原先签发的未过期 cookie，因此第一次受保护请求可以独立验证服务端拒绝。

设 `M7T2_GIF_FRAMES` 可记录 1440×900 的四个实际页面状态。Playwright 报告所附 JSON 记录脱敏的 HTTP 状态、到期时间、computed style 和密度探针。登录材料、恢复材料、cookie 值和浏览器 profile 不进入提交。

## 对应条款

| 条款 | 验收路径 |
| --- | --- |
| E-01、E-02、E-69 | 真实 Credentials 分别签发普通与记住设备会话。核对 JWT `exp`、`Expires`、`Max-Age`、设备硬截止和 API 回执。连续活动后仍在普通 12h、记住设备 30d 截止拒绝；普通 2h、记住设备 7d 闲置在等号和之后拒绝。每次拒绝保持 `lastActivityAt`，活动和 Auth.js session 刷新无法复活原凭据。 |
| E-71 | 初登、活动和退出经过本库锁定的同一 Auth.js beta。SSR 读取有真实页面响应，无会话 Set-Cookie 和活动写入。Auth.js GET session 保持原有效截止。设备行锁阻塞撤销时，普通 signOut 尚未发出响应；锁释放后，撤销提交、响应清除 cookie，第二设备保持可用。 |
| E-03、E-70 | 实际改密、验证器重绑、退出全部、撤销指定设备、禁用和角色修改引起凭证版本变化。两份真实旧会话分别核验账号 API、活动及 Auth.js session；单设备撤销保留其余有效设备。验证器重绑另经受限 enrollment 和 confirm，检验新因素登录。数据库断连返回 503，SSR 隐藏受保护内容。 |
| E-04 | 同一真实 Chromium 磁盘 profile 关闭、重开后，分别观察有效会话同 sid 恢复、服务端过期和撤销时的 401、清除 cookie 与重新登录。 |
| E-96 | 比对已知与未知账号在非法 mode、未启用 TOTP 及携带非空恢复码时的通用 Auth.js 响应。检测账号限流协议和验证码未核销，并保留合法密码和本人开启后的 TOTP 登录。 |

## 实测记录

2026-12-03（太平洋时间）使用 WSL、PostgreSQL 17.5、Next 15.5.28 standalone 和 Auth.js 5.0.0-beta.32 验收。应用构建来自 `49bd70ac553b70991d2229857990a14beb475029`。独立 HTTP 通过 13 条，Chromium 会话终验通过 5 条，前置 Node 回归通过 84 条，前置 Chromium 回归按最终用例结果通过 29 条。以上用例均完成。

前置 Chromium 套件共用一个进程时触发登录 IP 限流。参照 CI 的独立执行段，四个受影响的测试文件在各自的应用进程和测试库中复跑通过。JSON 保留组合运行和隔离复跑的计数。

1920×1080 和 1440×900 的设备工作面 D1–D6 和 overflow 通过。登录单卡的 D2 与 D6 按探针记为不适用，其他项通过。390×844 两页的 D3 和 overflow 通过，其余密度项按窄屏规则记为不适用，登录提交控件达到 44px。

脱敏 JSON 包含各路径状态、期限、三个尺寸的密度及真实录屏的文件指纹。录屏由 1440×900 一次连续操作的四个状态编码，依次为选中记住设备、活动续期后打开账号页、重开浏览器恢复设备页、普通退出。 [查看验收 JSON](evidence.json)

## CI 接入

CI 的 `e2e` 作业在 A3 分区核对后，用同一次 standalone 构建和两个独立的 PostgreSQL 17 库运行本任务。HTTP 步骤启用 `M7T2_REQUIRE_HTTP=1`，要求 13 条通过且无跳过或取消。Chromium 步骤启用 `M7T2_E2E=1`，核对浏览器与构建同源，要求三个尺寸的有效会话恢复和两个失效会话用例均在首次运行通过。这五例由专用步骤收集。
