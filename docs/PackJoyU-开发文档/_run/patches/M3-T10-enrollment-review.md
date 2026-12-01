# 文档补丁 M3-T10-enrollment-review

任务：M3-T10
原分支：task/M3-T10
原 PR：588
依据：第07节首次绑定入口和第17节真实浏览器门禁所需的旧测试、既有界面文案及工作流支持路径漏列。

## 差异与复验范围

- M3-T10：definition、effectivePaths
- M7-T10：definition、effectivePaths
- M7-T2：上游契约变化或本次审查目标
- M7-T7：definition、effectivePaths
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -1203,7 +1203,14 @@
         "src/lib/navigation/routes.ts",
         "messages/en.json",
         "messages/ru.json",
-        "e2e/admin-enrollment-ui.spec.ts"
+        "e2e/admin-enrollment-ui.spec.ts",
+        "src/lib/admin/enroll.ts",
+        "tests/admin-enroll-p1.test.ts",
+        "tests/admin-enroll-347-fe.test.ts",
+        "e2e/admin-enroll.spec.ts",
+        ".github/workflows/ci.yml",
+        "tests/stats-route.test.ts",
+        "tests/stats-reliability.test.ts"
       ],
       "outputPaths": [
         "src/app/admin-enroll/",
@@ -3647,7 +3654,9 @@
       ],
       "stage": "integration",
       "wiring": [],
-      "supportPaths": [],
+      "supportPaths": [
+        "e2e/stats-source-states.spec.ts"
+      ],
       "outputPaths": [
         "e2e/operations-sources-integration.spec.ts",
         "tests/chat-notification-restart.integration.test.ts",
@@ -3782,7 +3791,9 @@
         "buildPipeline",
         "sharedTypes"
       ],
-      "supportPaths": [],
+      "supportPaths": [
+        "patches/zod@4.6.7.patch"
+      ],
       "outputPaths": [
         "package.json",
         "pnpm-lock.yaml",
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续复验已落地任务 M3-T10：接通首次绑定表单与一次展示材料
本任务有已落地历史，现在仅因契约变化待复验。代码依据是已合入 main 的当前代码与任务回填；历史 PR 只作为已合入实现和原验收的证据。
不要创建空 PR，不重新初始化旧任务分支，不向已经 MERGED 的原 PR 追加提交或要求再次合并。
## 项目
- 项目：PackJoyU 网站改版与运营能力升级　｜　技术栈：TypeScript / Next.js 15 / React 19 / Auth.js / Prisma PostgreSQL / next-intl / React Three Fiber；现有CSS与原生控件，不接线上AI判断层
- 开发文档：docs/PackJoyU-开发文档（知识库入口 docs/PackJoyU-开发文档/_MOC.md）

## 本任务
- 模块：M3　后台访问与账号：负责统一后台登录页和后台公共外壳、个人设置、设备会话、验证器绑定与登录方式切换、会话撤销及独立受限恢复，并负责既有后台页面的共享视觉迁移/回归；不改其询盘/邮件/规格/模型业务，消费 M1 的唯一视觉 token。
- 输入：M3-T2现有enroll安全后端、M3-T6登录页、M1唯一token。
- 产出：/admin-enroll表单与登录页首次绑定入口、有效token内存导入/清URL。
- 预估：0.5 人天　｜　前置：M3-T6　接通唯一登录页和明确方式字段；M3-T2　校验登录方式并原子核销当前验证器时间步（已落地）
任务契约版本：1dc7eb5812144d86b845b8e6fc0c17af50e1fcd616526fda00bd0cefc0202cdd
先读 docs/PackJoyU-开发文档/图谱/任务/M3-T10.md 的代码位置、实施沉淀和已有落地记录，以及本次补丁的差异与复验清单（_run/revalidation.json 里本任务的 patches[].changedFields 列出了变化字段；只有共享章节变化时只核该章节对本任务的影响）。
若已有本次复验或修复的工作树、分支和开放 PR，沿用它们的实际标识；不假定它们仍是旧任务的分支或历史 PR。
仅核对变化条款及其直接影响，保留已有代码、回填和 done 历史，不按完整实施流程重做。
验收：
1) 入口：/admin-login的First authenticator setup（login-enroll）→/admin-enroll
数据源POST /api/auth-admin/enroll、POST /api/auth-admin/enroll/confirm
真实既有token/email/password表单→URI→下一未用新码确认→恢复码一次显示
未确认前无密码开关仍false，绑定错误/过期/重放不变更（E-05、E-08）。2) token/URI/码仅内存，历史fragment读入立即清URL，pagehide清秘密
已确认码不再提交登录，回login用下一步新码完成真实登录
无有效token仅输入email不得绑定（E-10）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700
后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。
边界：
- E-05　C-03 验证器绑定与无密码默认开关
  触发：账号尚未绑定验证器　期望：继续使用现有可用登录方式并进入绑定流程；只有正确验证新验证器后才能启用无密码默认登录，不批量强开。
- E-08　C-03 验证器绑定与无密码默认开关
  触发：绑定码错误、已过期、重复提交或并发切换　期望：把四种触发分别测试，并在最终事务复核待绑定记录、有效期和当前凭证版本；错误/过期/重放不提交，两个并发切换最多一个成功，失败后查询仍存在至少一种已验证登录方式。沿09节规则，不另造登录方式。
- E-10　C-04 验证器丢失与单管理员恢复
  触发：正常登录　期望：不显示为必填恢复码，单独“无法使用验证器”进入恢复流程；仅填写账号或邮箱不能获得重置权限。
有效范围：
.github/workflows/ci.yml
e2e/admin-enroll.spec.ts
e2e/admin-enrollment-ui.spec.ts
messages/en.json
messages/ru.json
src/app/
src/app/admin-enroll/
src/app/admin-login/
src/app/admin-recovery/
src/app/admin/account/
src/app/admin/chat/
src/app/admin/settings/
src/app/admin/stats/
src/app/admin/users/
src/components/admin/AdminShell.tsx
src/components/admin/auth/LoginForm.tsx
src/components/admin/enroll/EnrollWizard.tsx
src/components/layout/SiteFooter.tsx
src/components/layout/SiteHeader.tsx
src/i18n/navigation.ts
src/i18n/routing.ts
src/lib/admin/enroll.ts
src/lib/navigation/routes.ts
tests/admin-enroll-347-fe.test.ts
tests/admin-enroll-p1.test.ts
tests/stats-reliability.test.ts
tests/stats-route.test.ts

## 接线要求（做完必须从入口可达）
- frontendRoutes：src/lib/navigation/routes.ts、src/i18n/routing.ts、src/i18n/navigation.ts、src/components/layout/SiteHeader.tsx、src/components/layout/SiteFooter.tsx、src/components/admin/AdminShell.tsx、src/app/、src/app/admin-login/、src/app/admin-enroll/、src/app/admin-recovery/、src/app/admin/account/、src/app/admin/chat/、src/app/admin/stats/、src/app/admin/settings/、src/app/admin/users/；页面已挂进装配件可导航，且从首页经可见控件点击可达（只调 navigateTo、page.goto 或直接改 hash 不算）

## 前置留下的代码位置（直接用，不重造）

### M3-T6 接通唯一登录页和明确方式字段
- `src/components/layout/SiteFooter.tsx:42` — 公开页脚按路由表标识进入独立登录页。
- `src/app/admin-login/page.tsx:23` — 读取登录页回跳参数并将规范化路径与当前语言传给表单。
- `src/components/admin/auth/LoginForm.tsx:48` — 按登录方式构造 Auth.js 表单字段；仅密码模式提交密码。
- `src/components/admin/auth/LoginForm.tsx:250` — 使用当前会话读取账号与角色，供登录后的导航使用。
- `src/components/admin/auth/LoginForm.tsx:333` — 显示账号标识与验证器码的安全说明。
- `src/components/admin/auth/LoginForm.tsx:484` — 恢复页未上线前以不可交互说明替代恢复链接，保留首次绑定入口。
- `src/auth.ts:36` — 显式指定登录方式时保留空白 `rememberDevice` 交共享契约拒绝，仅未指定方式的旧默认表单继续兼容空白字段。
- `src/auth.ts:122` — Auth.js 将登录入口设为独立的 `/admin-login`。
- `src/lib/navigation/routes.ts:30` — 复用共享 `AccountRole` 声明当前已上线后台回跳路由及角色表。
- `src/lib/admin/safe-callback.ts:75` — 静态页面精确匹配；模型新增页、已知规格品类及询盘详情按各自的子路径匹配。
- `src/lib/admin/safe-callback.ts:89` — 将未上线后台路由、非站内地址及无角色权限回跳统一收口到 `/admin/stats`。
- `src/app/admin/page.tsx:2` — 后台默认入口跳到核心数据看板。
- `e2e/stats-source-states.spec.ts:154` — 通过密码方式登录至询盘页，再点击后台导航触发看板首读。

### M3-T2 校验登录方式并原子核销当前验证器时间步
- `src/auth.ts:21` — 去掉 Auth.js 传输字段和空密码后再解析登录契约，6 位验证码保持字符串（E-96）
- `src/auth.ts:69` — 真实 Credentials 调用 `authorizeLogin`；失败抛同一 `CredentialsSignin`，成功后才打开设备（E-06、E-96）
- `src/lib/server/admin/login.ts:100` — 按当前密文、`totpEnabled`、`sessionVersion` 和时间步原子核销（E-72、E-08）
- `src/lib/server/admin/login.ts:102` — `checkDelta` 和时间步共用一次取样
- `src/lib/server/admin/login.ts:120` — 6 位验证码交给时间步核销；恢复码仍只给重新验证
- `src/lib/server/admin/login.ts:156` — password 模式校验当前密码和验证码；非空恢复码和未知 mode 走通用失败（E-06、E-96）
- `src/lib/server/admin/login.ts:170` — totp 模式要求本人已开启且已绑定，否则与未知账号相同且不核销时间步（E-06、E-96）
- `src/lib/server/admin/enroll-guard.ts:63` — 签发待确认密钥时复核令牌、期限、会话版本和当前密钥，不写 `passwordlessEnabled`（E-05、E-08）
- `src/lib/server/admin/enroll-guard.ts:75` — 确认写入在令牌条件上再要求当前 `sessionVersion` 和 `totpPendingUntil`（E-05、E-08）
- `src/app/api/auth-admin/enroll/route.ts:51` — enroll 的最终写入走 `commitPendingSecret`（E-05、E-08）
- `src/app/api/auth-admin/enroll/confirm/route.ts:53` — 确认前先核销这一步验证码（E-72、E-08）
- `src/app/api/auth-admin/enroll/confirm/route.ts:58` — 令牌条件字面量交给 `commitEnrollConfirmation`，成功体仍是 `{recoveryCodes}`，不写 `passwordlessEnabled`（E-05、E-08）

## 相关契约（照它实现，改要走文档补丁）
| POST | /api/auth-admin/enroll | 现有email/password/token | 既有{otpauthUri}，只修最终当前token/sv CAS | 现有一次性绑定凭据 |
| POST | /api/auth-admin/enroll/confirm | 现有email/password/token/totp | 既有{recoveryCodes} | 现有绑定窗口及单次新码 |
运行 python "docs/PackJoyU-开发文档/_run/maintain_docs.py" "docs/PackJoyU-开发文档" status --task M3-T10 读取当前版本与证据模板。
契约复核完成后，用同一维护命令的 verify --task M3-T10 --evidence <证据JSON> 登记真实证据。verify 只登记文档契约复核，不证明代码验收或 CI 通过，也不清除代码复验标记。
无需代码修改时，直接复验已合入代码并记录必要检查结果，不为复验补开代码 PR。确有代码差异才按正常修复流程处理：沿用本次修复的工作树和开放 PR；没有时使用实际修复分支和新 PR，不继续已经 MERGED 的历史 PR。
只有代码完成实际验收、必要检查通过，且所需修复已确认合入 main 后，才运行 python "docs/PackJoyU-开发文档/_run/build_docs.py" "docs/PackJoyU-开发文档" --landed M3-T10 清除本任务的代码复验标记；没有代码差异时以当前已合入代码为依据。不能靠手点状态、删除标记或契约 pass 代替代码验收。
输出 VERDICT: pass | rework | doc-issue；列明变化条款、代码位置、必要检查结果和代码复验是否完成。剩余代码错误给精确 rework；普通岔路口交 Jev，只有授权红线才给用户，不因已有 done 历史自动判 pass。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M3-T10:landed-review" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。

## 附录：约定与架构（先做完上面的再看这里；只列与本任务相关的条款，完整版见 06/07/08/11 节）

## 全项目共用约定（前后端必须一致；出处 06 节，要改回文档改）
- 错误体系：src/lib/contracts/errors.ts是新增账号设置/恢复、聊天、统计、看板AppErrorCode与FieldError的唯一来源，第10节同名表逐项镜像；src/lib/server/http/errors.ts唯一映射HTTP，前端src/lib/client/api-errors.ts映射多语言文案；新增错误体为{error,requestId,fieldErrors?}、成功直接用有名DTO，现有Auth.js、{error}、邮件状态体、/api/rum空体及其他旧端点不改信封；禁止把未知码显示原始异常或用新码覆盖Auth.js协议。
- 环境变量：新增变量及本轮触及的安全参数接入src/lib/server/config.ts与prod-env-check.ts集中Zod验证，服务端变量沿AUTH_/ADMIN_/CHAT_/ANALYTICS_/CRON_命名，公开变量仅NEXT_PUBLIC_且不得含密钥或内网地址；业务代码禁止直接读取新增process.env，未触及旧适配器不借机全库重构；秘密只在服务器受权限保护的环境文件或CI secret，示例只写变量名/假值，禁止提交真实值。
- 共享类型：新增请求/响应Zod schema置src/lib/contracts/{account,recovery,chat,analytics,ops}.ts，z.infer手工导出DTO并从src/lib/contracts/index.ts统一出口，server解析和client只读同源schema；第10节字段表与DTO同名，Auth.js扩展仅src/types/next-auth.d.ts，Prisma实体不直接传客户端；既有admin/types与邮件契约保持原入口，禁止在组件/route复制新增接口类型或用any绕过契约。
- 命名与格式：文件kebab-case.ts、React组件PascalCase.tsx、函数/JSON字段camelCase、类型PascalCase、常量UPPER_SNAKE_CASE、Prisma模型PascalCase，既有枚举不改名；新HTTP路径小写kebab-case，时间ISO8601 UTC、日标签YYYY-MM-DD且携timezone/revision；沿eslint.config.mjs、tsconfig.json及实际可执行lint/type/build约束，禁止新加格式化库、批量改旧文件或用本机时区算今日。

## 框架架构（已定，照它组织代码；完整说明见 08-后端架构）
- 目录结构：src/app/api/**/route.ts保留路由、src/auth.ts保留Auth.js组合；src/lib/server/admin/{device-session,action-grant,recovery}.ts属M3，chat/属M4，analytics/属M5，ops/属M6，jobs/放固定作业；src/lib/contracts/放新契约，prisma/schema.prisma仍是数据源；禁止另建应用或迁移无关旧模块。
- 分层与调用方向：新路径route→service→repo单向；route收发HTTP和调用守卫，service管业务/事务，repo接显式Prisma依赖执行查询；M6只读M4/M5查询，禁止repo反调service、service返回NextResponse、客户端导入server、统计或聊天反调看板；未改旧路径不强制重分层。
- 数据层：复用db.ts唯一PrismaClient；新查询集中模块repo，锁/聚合用Prisma.sql参数化，禁止service拼SQL及拼接queryRawUnsafe；每实例connection_limit=5、pool_timeout=10s，总连接不超过数据库可用额度；schema只经现有deploy.sh备份/diff/plan-check/db push/零drift，禁止accept-data-loss、删改旧列或把prisma/sql参考计划当已执行迁移。
- 中间件链：后台新入口按requestId/脱敏计时→requireAdmin(当前User/sv/sid/角色)→写操作精确同源→await限流→限体/Zod strict→service→HTTP错误映射；公开聊天先同源/限流再cookie范围校验，恢复先限流再凭据，cron仅Bearer；既有邮件gate仍最先；禁止仅靠layout鉴权、漏await、日志含验证码/token/正文/email。
- 事务边界：仅service或顶层use-case开事务，嵌套调用复用tx，禁止事务内SMTP/HTTP/文件IO与嵌套事务；一次性凭据核销+动作、恢复核销+sv/设备撤销+受限session、消息+seq+出箱均原子；敏感写最终重查账号/设备/授权；固定User→Device→Grant锁序，聚合整组原子替换并核作业代次，禁止先报成功再补关键写。
- 工具层：contracts及lib/chat/rules.ts、lib/analytics/rules.ts只放无IO的schema/枚举/纯转换；授权、同意准入、时钟、cookie、加密、存储与通知留server；禁止将带请求/状态的业务判断塞入utils或从纯模块读env。
- 错误体系：新AppError仅含受控code/fieldErrors，service抛领域错误，repo只转已识别唯一冲突；仅server/http/errors.ts映射新HTTP，未知错误脱敏记录；Auth.js CredentialsSignin、旧{error}/邮件状态/rum空体保持协议；禁止全库换信封或外泄Prisma/SMTP原始异常。
- 配置装载：server/config.ts首次Node运行组合时集中读env、Zod验证并冻结，沿instrumentation.ts与startup/env-check.ts生产检查；测试显式传配置；环境改动需重启，站点时区从版本化SiteSetting按同一revision读取；禁止业务散读新增env、构建内联秘密或静默热改安全策略。
- 依赖注入：不加DI库；server/composition.ts组装createService({repo,config,clock,tokenCrypto,mailer})供route使用；仅Prisma、冻结配置与无请求状态服务可为进程级对象；禁止全局当前用户/恢复凭据/消息/计数和以Map代替跨实例事实；依赖测试显式注入。
- 后台任务：jobs/registry.ts固定注册聊天通知、5min分析聚合、分析/聊天保留、运维采样及既有mail-queue包装，deploy/cron.nbshiyan真实调度；复用service/repo，持久租约+代次、batch≤500、截止55s；ChatNotification与消息同事务，SMTP事务外且稳定Message-ID/至少一次有界重试；禁止setInterval、after承担持久交付、看板GET跑作业或只写接口不接调度。
