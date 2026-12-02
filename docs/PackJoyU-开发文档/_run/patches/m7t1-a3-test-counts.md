# 文档补丁 m7t1-a3-test-counts

任务：M7-T1
原分支：task/M7-T1
原 PR：596
依据：PR #596 的 required build-and-audit 和 e2e 均执行 stats-route/stats-reliability 对 A3 旧计数的镜像断言；纳入两个必要支持文件并保留精确分区、执行与 PG17 断言。

## 差异与复验范围

- M3-T12：definition、effectivePaths
- M3-T13：上游契约变化或本次审查目标
- M3-T25：上游契约变化或本次审查目标
- M3-T8：上游契约变化或本次审查目标
- M3-T9：上游契约变化或本次审查目标
- M7-T1：definition、effectivePaths
- M7-T10：上游契约变化或本次审查目标
- M7-T2：上游契约变化或本次审查目标
- M7-T4：上游契约变化或本次审查目标
- M7-T5：上游契约变化或本次审查目标
- M7-T6：上游契约变化或本次审查目标
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -1330,7 +1330,14 @@
         "src/lib/navigation/routes.ts",
         "messages/en.json",
         "messages/ru.json",
-        "e2e/admin-personal-security.spec.ts"
+        "e2e/admin-personal-security.spec.ts",
+        "src/lib/server/admin/layout-gate.ts",
+        "tests/admin-login-form.test.ts",
+        "e2e/admin-login-ui.spec.ts",
+        "tests/admin-page-outage.test.ts",
+        ".github/workflows/ci.yml",
+        "tests/stats-route.test.ts",
+        "tests/stats-reliability.test.ts"
       ],
       "outputPaths": [
         "src/app/admin/account/page.tsx",
@@ -3424,6 +3431,8 @@
       "wiring": [],
       "supportPaths": [
         ".github/workflows/ci.yml",
+        "tests/stats-route.test.ts",
+        "tests/stats-reliability.test.ts",
         "docs/brand-media/static/verify-static-media.py",
         "docs/brand-media/static/selected_release_checks.py",
         "docs/brand-media/static/test_static_media.py",
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续复验已落地任务 M7-T1：终验公开媒体与3D访客路径
本任务有已落地历史，现在仅因契约变化待复验。代码依据是已合入 main 的当前代码与任务回填；历史 PR 只作为已合入实现和原验收的证据。
不要创建空 PR，不重新初始化旧任务分支，不向已经 MERGED 的原 PR 追加提交或要求再次合并。
## 项目
- 项目：PackJoyU 网站改版与运营能力升级　｜　技术栈：TypeScript / Next.js 15 / React 19 / Auth.js / Prisma PostgreSQL / next-intl / React Three Fiber；现有CSS与原生控件，不接线上AI判断层
- 开发文档：docs/PackJoyU-开发文档（知识库入口 docs/PackJoyU-开发文档/_MOC.md）

## 本任务
- 模块：M7　集成验收与交付：负责访客跨模块完整路径、后台权限与恢复路径、统计和可靠性完整链路的真实集成验收及交付证据收口；核对本轮复用的恢复来源，不重做 S1 已完成的取回和来源审计，也不自动合并恢复草稿。
- 输入：docs/brand-media/static/selected-media-release.json与M1-T6/M1-T9实际发布清单、来源/帧报告、首页现有BRAND_MEDIA及产品GLB链；参考原件仅历史核对
- 产出：visitor-media-acceptance；真实访客浏览GIF与媒体来源终验报告
- 预估：1.5 人天　｜　前置：M1-T5　集成己方公司内容与选定图稿；M2-T5　连接产品上下文到既有询盘表单；M2-T8　贯通产品咨询与人工收件回复（已落地）
任务契约版本：c7d4b3a6b2d2781f2f3bb1f0f3f858dc9de9eed4546bfe1bf818f14258822f27
先读 docs/PackJoyU-开发文档/图谱/任务/M7-T1.md 的代码位置、实施沉淀和已有落地记录，以及本次补丁的差异与复验清单（_run/revalidation.json 里本任务的 patches[].changedFields 列出了变化字段；只有共享章节变化时只核该章节对本任务的影响）。
若已有本次复验或修复的工作树、分支和开放 PR，沿用它们的实际标识；不假定它们仍是旧任务的分支或历史 PR。
仅核对变化条款及其直接影响，保留已有代码、回填和 done 历史，不按完整实施流程重做。
验收：
1) 先核docs/brand-media/static/selected-media-release.json的选定成品
en/ru首页点产品入口，加载真实GLB、拖动/复位并核productSlug和询盘入口
视频用选定v3及对应帧海报，工业PNG/GIF按选定清单复核归档
网页按04节核实际播放的工业MP4及响应式WebP，核src/网络文件SHA与各自发布记录一致，不加载旧参考附件/hero。回归暂停、隐藏/减少动态，1920/1440/390无媒体遮挡操作（E-21、E-24、E-104）。2) 复核M1对选定工业GIF的361帧品牌/透视、每帧时序/顺序、30.08秒/无限循环及同尺寸暂停帧
保留原附件SHA，只把旧原件作历史/时序证据，不强制新场景与参考画面相同
不用候选标（E-26、E-30）。3) 核实际授权渠道的输入/调用或软件操作/输出/SHA与成品证据
用Dot才核对应调用，未用不能否定已有授权成品。缺必需产物/核验逐项保持未完成，不补造渠道
PNG/GIF的已确认不代表公司工程/事实已完成（E-29、E-111）。
边界：
- E-104　产品复位与显示
  触发：任意旋转/缩放后点复位，或PC 1440/1920和窄屏查看　期望：以产品已有初始相机/缩放边界作基准，任意操控后复位需回到该值；在1440/1920及窄屏检查完整模型可见、名称及关键操作可辨；移除底部重复介绍后规格与询盘入口仍可见可用，不靠删内容消除裁切。
- E-111　公司图稿、可编辑源工程及品牌来源可追溯
  触发：公司区块图稿缺真实可编辑工程/Web图、来源或实际网页消费　期望：以已确认新素材复用/排版1–2幅公司图，逐件交真实可编辑工程/Web图/enru alt，登记选定输入path/SHA/用途、己方事实或示意依据、现用master、工程/导出SHA、实际软件版本/渠道/操作及网页位置。平面PNG/GIF不冒充工程；缺任一必需项未完成，素材已确认不等于工程或事实齐全。页面实际加载匹配图稿且主体完整，不扩大为25页目录或无依据厂房/证照。
- E-21　主页视频、JPG、GIF加载与控制
  触发：首屏正常访问　期望：用选定v3成片（约12.3秒，精确时长/帧数取成片记录）静音行内播放，提供可操作播放/暂停；JPG海报必须取该成片。自动播放受阻保留此海报和主动播放入口。
- E-24　主页视频、JPG、GIF加载与控制
  触发：用户暂停、模块离开视区或页面转到后台　期望：保持明确暂停状态，恢复可见时不擅自覆盖用户的暂停选择。
- E-26　自己的Logo与参考PDF事实边界
  触发：选定PNG/GIF的任一帧或透视平面发现旧品牌/漏标　期望：以已确认工业素材为当前输入并保留原件，逐帧核首尾/转场/透视/遮挡；仅残留缺陷需定点清理并用现用PackJoyU覆盖，不只改封面或模糊旧标，不从历史参考重做场景。
- E-29　自己的Logo与参考PDF事实边界
  触发：复用已确认素材、补齐图稿工程或实际采用授权工具制作　期望：先核选定成品及真实渠道记录；实际使用Dot才核其调用/操作/输出，不因未用Dot否定其他授权成果。缺必需制作/工程/成品/核验才逐项记未完成，不伪称调用或用计划代替产物。
- E-30　自己的Logo与参考PDF事实边界
  触发：选定工业GIF的时序、稳定性或品牌覆盖核验失败　期望：依已确认GIF/动画记录逐帧核时刻、顺序、30.08秒及无限循环，首尾/品牌/透视/遮挡恢复无漏标或修订新增错位抖动。缺陷只修当前副本，失败副本标未完成并排除发布；原JPG/GIF仅留历史/时序/制作回滚，绝不作网页回退src，不以原参考画面逼重做新场景。
有效范围：
.github/workflows/ci.yml
docs/acceptance/visitor-media/
docs/brand-content/source/verify_company_visuals.py
docs/brand-media/animation/verify-media-integrity.py
docs/brand-media/static/selected_release_checks.py
docs/brand-media/static/test_selected_release.py
docs/brand-media/static/test_static_media.py
docs/brand-media/static/verify-static-media.py
e2e/visitor-media-integration.spec.ts
tests/stats-reliability.test.ts
tests/stats-route.test.ts


## 前置留下的代码位置（直接用，不重造）

### M1-T5 集成己方公司内容与选定图稿
- `scripts/export-company-plate.mjs:17` — 从 5000×5800 源图导出全图 800/1600/2400 和裁切 480×429、960×858、1440×1287，WebP q80、smartSubsample，不写元数据
- `public/brand/company/company-introduction-v3-en-w800.77f0c95d.webp:1` — 全图 800×928
- `public/brand/company/company-introduction-v3-en-w1600.7033e7eb.webp:1` — 全图 1600×1856
- `public/brand/company/company-introduction-v3-en-w2400.fdff20de.webp:1` — 全图 2400×2784
- `public/brand/company/company-introduction-v3-en-crop-480.5094aa86.webp:1` — 裁切 480×429
- `public/brand/company/company-introduction-v3-en-crop-960.ee4a5713.webp:1` — 裁切 960×858
- `public/brand/company/company-introduction-v3-en-crop-1440.972e7f35.webp:1` — 裁切 1440×1287
- `src/lib/brand/company-media.ts:21` — 裁切三档
- `src/lib/brand/company-media.ts:27` — 全图三档
- `src/lib/brand/company-media.ts:33` — RELEASED 只含这 6 张；精确路径之外返回空（E-111）
- `src/lib/brand/company-media.ts:80` — en/ru 共用同一句 alt，未知语言不回退
- `src/components/about/CompanySummary.tsx:27` — 只有英文 about 使用全图 picture，其余只输出裁切图
- `src/components/about/CompanySummary.tsx:32` — kicker 使用站内 sx-eyebrow
- `src/components/about/CompanySummary.tsx:42` — 英文 about 的 picture：窄屏裁切，img 为全图 srcset
- `src/components/about/CompanySummary.tsx:66` — 首页与俄文 about 的单张裁切图
- `src/components/about/about.css:46` — 公司区块上下留白 64px
- `src/app/[locale]/page.tsx:49` — 首页始终渲染公司摘要（E-27）
- `src/app/[locale]/page.tsx:51` — 发布打开时不再渲染原来的首页 about 区块
- `src/app/[locale]/about/page.tsx:59` — about 页按 placement 选源
- `src/components/layout/SiteHeader.tsx:45` — about-link 仍由发布开关控制
- `src/components/layout/SiteFooter.tsx:33` — 页脚 about 仍由发布开关控制
- `src/components/layout/SiteFooter.tsx:34` — 页脚联系进入当前语言的联系页
- `src/components/layout/SiteFooter.tsx:35` — 页脚隐私沿用 privacy-link
- `src/lib/navigation/routes.ts:6` — 路由表里的 about 与 privacy
- `src/app/api/site-settings-revalidate/route.ts:10` — 仅在测试环境刷新站点设置缓存，不提供后台登录
- `messages/en.json:548` — 英文公司文案，无数字、无 YUHAO
- `messages/ru.json:548` — 俄文公司文案，标题为「Своя фабрика и единая цепочка поставок」
- `e2e/company-content.spec.ts:19` — 页脚联系、隐私和语言切换
- `e2e/company-content.spec.ts:114` — 390/1440 的 currentSrc、首屏 CLS、俄文 HTML 不含全图、首页只留一个 /about
- `tests/company-content.test.ts:27` — RELEASED 只有 6 张 WebP，任何 .png 路径返回空
- `tests/company-content.test.ts:250` — 导出脚本 --check 与已提交字节一致
- `docs/PackJoyU-开发文档/_run/task-contracts.json:198` — M1-T5 supportPaths 补上测试、页头、页脚和路由表
- `docs/brand-content/company-fact-map.json:5` — 页面字段对照己方确认条目（E-27）
- `docs/brand-content/company-page-trace.json:20` — 源 PNG 的追溯仍指向原文件，页面不再引用它（E-111、E-28）

### M2-T5 连接产品上下文到既有询盘表单
- `src/components/quote/InquireProductLink.tsx:8` — 产品卡询盘入口，`/contact?product=<slug>`，带 `inquire-product`/`data-slug`。
- `src/components/three/ProductGallery.tsx:53` — `Labels` 增可选 `inquire`；`:409` — `.actions` 内渲染入口，label 由页面传入 `Nav.quote`。
- `src/app/[locale]/products/page.tsx:30` — 取 `Nav` 命名空间；`:61` — 向 Gallery 传 `inquire: nav('quote')`。
- `src/components/inquiry/InquiryWizard.tsx:140-151` — 读 `product`，有效静态 slug 优先于陈旧本地清单；`from=quote` 直接返回，非法 product 不替换。
- `src/components/inquiry/InquiryWizard.tsx:300-302` — 规格取 `Products.specs.<slug>` 前三条；`:321-330` — 选中时显示名称与规格的 `inquiry-product-context`。
- `src/app/api/inquiries/route.ts:15-21` — 引入目录读取并建静态 slug 集合；`:82` — 正常询盘桶在 schema 通过后即计（非目录 400 也计数，429 边界见实施沉淀）；`:101-112` — 仅 WIZARD/CART 且无 `designId` 的条目按“静态 ∪ published READY `Model3D.productSlug`”校验，不匹配 400，读取失败向上抛。
- `src/app/globals.css:101-103` — `.wizard .iq-product-context` 作用域内的摘要样式。
- `e2e/product-inquiry.spec.ts:82` — EN 桌面真实提交；`:121` — RU 390 拖动/键盘零 POST 后真实提交；`:160` — EN 390 拖动/键盘零 POST、可见性、摘要与真实提交；`:202` — 非目录 400 与 `from=quote` CART；`:223` — 静态 category≠productSlug、published READY 与 designId 合并正例，页面数据引用本用例 modelId；`:322` — 非法 product＋旧 CART 不串预选。
- `e2e/product-cards.spec.ts:181-190` — `.actions` 三个子元素与入口可见；`:356-363` — 纯渲染夹具两个目录链接加一个询盘入口。
- `.github/workflows/ci.yml:564` — A3 分区标题；`:599-612` — 计数/并集/日志（all=239、main=208）；`:695` — A3 主段 208 例。
- `scripts/e2e-edge-auth.ts:7-14` — e2e 可信边缘密钥唯一来源：默认假值、`E2E_EDGE_AUTH_SECRET` 可覆盖；<32 字节 import 即抛错，避免服务端静默退回 untrusted。
- `e2e/edge-test-ip.ts:1,12` — 从 scripts 引入并再导出该密钥；密钥常量不在本文件定义。
- `e2e/edge-test-ip.ts:20-33` — 12 个询盘调用点 → 12 个冻结 IP（`198.18.10.1-12`）；`:50` — 加载断言唯一。
- `e2e/edge-test-ip.ts:53-58` — `trustedEdgeHeaders(site)` 产出 `x-edge-auth`/`cf-connecting-ip`；表外名字抛错。
- `playwright.config.ts:5` — 从 `scripts/e2e-edge-auth.ts` 引入同一份 `E2E_EDGE_AUTH_SECRET`（镜像上下文内）；`:54-55` — e2e webServer 注入 `EDGE_AUTH_SECRET`。
- `e2e/product-inquiry.spec.ts:3` — 引入 helper；`:85,125,165` — 三个表单用例各设 context 头；`:213,263` — 两处 `page.request.post` 显式头。
- `e2e/admin-legacy-inquiries-visual.spec.ts:7` — 引入 helper/类型；`:75-76` — `createSyntheticInquiry` 按 `site` 设 context 头；`:352,610,754,847,1000,1002,1179` — 7 个调用点各自 site（flow 循环 3 视口）。
- `.github/workflows/ci.yml:242` — e2e 作业 `timeout-minutes: 45`（其余 required/五段/步骤不变）。

### M2-T8 贯通产品咨询与人工收件回复
`src/app/[locale]/products/page.tsx:62` — 在实际目录页启用人工咨询入口。
`src/components/three/ProductGallery.tsx:475` — 当前产品决定唯一打开的面板。
`src/components/chat/ProductChatEntry.tsx:34` — 英俄文入口与产品名，按卡保留标签页内存草稿和会话。
`src/components/chat/ProductChatEntry.tsx:47` — 主动打开才挂载面板，传入当前卡片 slug、站内来源及带产品的询盘回退（E-40）。
`src/components/chat/ChatContainer.tsx:223` — 关窗重开可重试在途或回执未知的原请求（E-37）。
`src/components/chat/ChatContainer.tsx:873` — 首次建会使用现有人工咨询接口，保存确认后采用返回的消息标识（E-16、E-31）。
`src/components/chat/MessageList.tsx:57` — 在已接收回执保留服务端消息 ID、序号和时间。
`src/components/admin/chat/OperatorReplyComposer.tsx:61` — 运营在同一咨询下提交人工回复（E-16、E-31）。
`e2e/product-contact.spec.ts:171` — 英俄文三种视口从产品卡发送咨询，通过运营收件箱回复，逐项核对双端消息、通知和分析同意。
`e2e/product-contact.spec.ts:271` — 回执丢失后切换产品再重试，核对原始请求、消息 ID 和唯一通知（E-37）。
`e2e/product-contact.spec.ts:335` — 数据库拒写时保留草稿，手动重试成功后才显示已接收（E-31）。
`.github/workflows/ci.yml:1307` — 产品咨询专段使用独立 PostgreSQL 数据库与应用进程，第 1409 行核对五条通过记录。

运行 python "docs/PackJoyU-开发文档/_run/maintain_docs.py" "docs/PackJoyU-开发文档" status --task M7-T1 读取当前版本与证据模板。
契约复核完成后，用同一维护命令的 verify --task M7-T1 --evidence <证据JSON> 登记真实证据。verify 只登记文档契约复核，不证明代码验收或 CI 通过，也不清除代码复验标记。
无需代码修改时，直接复验已合入代码并记录必要检查结果，不为复验补开代码 PR。确有代码差异才按正常修复流程处理：沿用本次修复的工作树和开放 PR；没有时使用实际修复分支和新 PR，不继续已经 MERGED 的历史 PR。
只有代码完成实际验收、必要检查通过，且所需修复已确认合入 main 后，才运行 python "docs/PackJoyU-开发文档/_run/build_docs.py" "docs/PackJoyU-开发文档" --landed M7-T1 清除本任务的代码复验标记；没有代码差异时以当前已合入代码为依据。不能靠手点状态、删除标记或契约 pass 代替代码验收。
输出 VERDICT: pass | rework | doc-issue；列明变化条款、代码位置、必要检查结果和代码复验是否完成。剩余代码错误给精确 rework；普通岔路口交 Jev，只有授权红线才给用户，不因已有 done 历史自动判 pass。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M7-T1:landed-review" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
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
