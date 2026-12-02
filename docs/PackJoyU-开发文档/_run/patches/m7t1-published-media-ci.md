# 文档补丁 m7t1-published-media-ci

任务：M7-T1
原分支：task/M7-T1
原 PR：596
依据：SEO-6、CITY-STILL-WEBP 和 POST-LAUNCH-P3 已切换工业场景发布格式；保留归档逐帧、时序及原件核验，补齐 M7-T1 浏览器用例的 required CI 支持路径。

## 差异与复验范围

- ANALYTICS-ROLLUP：sections
- BACKFILL-MJS：sections
- BE-350A：sections
- BE-350B：sections
- BE-I18N-P0：sections
- BE-RATELIMIT-P3：sections
- BE-RESET-STDIN-TTY：sections
- BE-RESET-TTY：sections
- CATALOG-MERGE：sections
- CI-DB-TESTS：sections
- CI-DEVICE-SERIAL：sections
- CITY-STILL-WEBP：sections
- CLIENT-API-DEADLINE：sections
- DEP-AUDIT-1：sections
- DEPLOY-FIX-1：sections
- DOCKER-UPLOADS-1：sections
- E2E-CONSENT-FIX：sections
- FE-347：sections
- FE-378：sections
- FE-404-TITLE：sections
- FE-FAB-390：sections
- GATE-HARDEN：sections
- GATE-HARDEN-2：sections
- GATE-PATHS-1：sections
- GATE-PATHS-2：sections
- GIFT-CARD-ASSETS：sections
- GIFT-CARDS-RENAME：sections
- GUARD-503：sections
- HOTFIX-LOGIN-EMPTY：sections
- M1-T1：sections
- M1-T2：sections
- M1-T3：sections
- M1-T4：sections
- M1-T5：sections
- M1-T6：sections
- M1-T7：sections
- M1-T8：sections
- M1-T9：sections
- M2-T1：sections
- M2-T2：sections
- M2-T3：sections
- M2-T4：sections
- M2-T5：sections
- M2-T6：sections
- M2-T7：sections
- M2-T8：sections
- M3-T1：sections
- M3-T10：sections
- M3-T11：sections
- M3-T12：sections
- M3-T13：sections
- M3-T14：sections
- M3-T15：sections
- M3-T16：sections
- M3-T17：sections
- M3-T18：sections
- M3-T19：sections
- M3-T2：sections
- M3-T20：sections
- M3-T21：sections
- M3-T22：sections
- M3-T23：sections
- M3-T24：sections
- M3-T25：sections
- M3-T3：sections
- M3-T4：sections
- M3-T5：sections
- M3-T6：sections
- M3-T7：sections
- M3-T8：sections
- M3-T9：sections
- M4-T1：sections
- M4-T10：sections
- M4-T11：sections
- M4-T12：sections
- M4-T13：sections
- M4-T14：sections
- M4-T15：sections
- M4-T2：sections
- M4-T3：sections
- M4-T4：sections
- M4-T5：sections
- M4-T6：sections
- M4-T7：sections
- M4-T8：sections
- M4-T9：sections
- M5-T1：sections
- M5-T10：sections
- M5-T11：sections
- M5-T12：sections
- M5-T2：sections
- M5-T3：sections
- M5-T4：sections
- M5-T5：sections
- M5-T6：sections
- M5-T7：sections
- M5-T8：sections
- M5-T9：sections
- M6-T1：sections
- M6-T2：sections
- M6-T3：sections
- M6-T4：sections
- M6-T5：sections
- M6-T6：sections
- M6-T7：sections
- M7-T1：definition、effectivePaths、sections、task
- M7-T10：sections
- M7-T2：sections
- M7-T3：sections
- M7-T4：sections
- M7-T5：sections
- M7-T6：sections
- M7-T7：sections
- M7-T8：sections
- M7-T9：sections
- MAIN-E2E-FIX：sections
- POST-LAUNCH-P3：sections
- R3-T09233008：sections
- R3-T09598683：sections
- R3-T12074461：sections
- R3-T21757567：sections
- R3-T22883505：sections
- R3-T56876634：sections
- R3-T71889698：sections
- R3-T75625096：sections
- R3-T86511435：sections
- R3-T87287564：sections
- R3-T92231765：sections
- R4-T16305211：sections
- R4-T64765902：sections
- R4-T76958784：sections
- R4-T78812657：sections
- R5-T10248697：sections
- R5-T59021355：sections
- R7-T14077261：sections
- R7-T21418022：sections
- R7-T31416198：sections
- R9-T71605271：sections
- RETENTION-CLEANUP：sections
- SEO-1：sections
- SEO-2：sections
- SEO-3：sections
- SEO-4：sections
- SEO-5：sections
- SEO-6：sections
- SEO-7：sections

### 01-约束/04-开发条件.md

````diff
--- before/01-约束/04-开发条件.md
+++ after/01-约束/04-开发条件.md
@@ -24,7 +24,7 @@
 |---|---|---|
 | 工业场景静态插画 | `public/brand/packjoyu-industrial-city-v3.png` | 1737×905 PNG |
 | 工业场景动画 | `public/brand/packjoyu-industrial-city-v3-loop-1384.mp4` | 1384×720 循环 |
-| 工业场景动画暂停帧 | `public/brand/packjoyu-industrial-city-v3-loop-poster.png` | 1384×720 PNG；与 1384 动画同画幅 |
+| 工业场景网页静帧 | `public/brand/packjoyu-industrial-city-v3-loop-poster-1384.webp`、`public/brand/packjoyu-industrial-city-v3-loop-poster-2000.webp` | 由浏览器按视口和像素比选档 |
 | 工业场景动画宽画幅 | `public/brand/packjoyu-industrial-city-v3-loop-2000.mp4` | 画幅宽于 1384 CSS 像素乘设备像素比时使用 |
 | 换标生产视频 | `public/brand/video2-packjoyu-products-v3.mp4` | 1920×1080；735帧；60fps |
 | 视频小尺寸副本 | `public/brand/video2-packjoyu-products-web-720p60-v3.mp4` | 1280×720；735帧；60fps |
@@ -32,7 +32,7 @@
 
 视频约12.3秒，精确帧时刻和轨道/容器时长以 `video-product-replacement.json` 及实际选定文件为准，不拿原片12.27秒作成片硬断言。PNG/GIF为工业场景插画，不冒充实拍厂区；视频来源说明限 `source-attestation.json` 中员工现场拍摄和助手后加Logo，不推导产权、客户、认证或产能。
 
-GIF等尺寸暂停帧是 `public/brand/packjoyu-industrial-city-v3-loop-poster.png`（1384×720）。它与 `industrial-city-animation-record.json.pauseFrame` 指向的 `docs/brand-media/static/held/packjoyu-industrial-city-v3-loop-poster.png` 逐字节相同，并已列入选定发布集合。首页品牌场景用这个公开路径做暂停静帧。1737×905静态PNG不能冒称GIF的同尺寸暂停帧。
+GIF等尺寸暂停帧是 `public/brand/packjoyu-industrial-city-v3-loop-poster.png`（1384×720）。它与 `industrial-city-animation-record.json.pauseFrame` 指向的 `docs/brand-media/static/held/packjoyu-industrial-city-v3-loop-poster.png` 逐字节相同，并已列入选定发布集合。归档 GIF 从选定清单的 `source.path` 读取。首页品牌场景首次播放前、减少动态默认态及播放失败时显示已发布的 WebP，MP4 成功播放后暂停保留当前位置。1737×905静态PNG不能冒称GIF的同尺寸暂停帧。
 
 ## 资料来源与使用边界
 
````

### 03-质量/17-测试策略.md

````diff
--- before/03-质量/17-测试策略.md
+++ after/03-质量/17-测试策略.md
@@ -66,7 +66,7 @@
 | 范围 | 自动测量与人工可复核断言 |
 |---|---|
 | 后台D1–D6 | 在已通过真实登录的浏览器上下文执行`_run/density_probe.js`的`densityProbe`，参数density=7、gutter=16、gap=16、pad=16，type取11节work/form/card且指定实际main/rail。不得使用探针示例中的sessionStorage注入。D1断点不增大间距；D2工作面fill≥0.85、表单左对齐且fill≥0.55；D3无空轨；D4块间距≤24px、卡片padding≤20px；D5空/加载状态原位左上且不过量留白；D6最大横向空带≤可用宽15%，单卡按工具规则不适用。手机保留工具真实n/a并单独验44px触控和无横向溢出，不伪填D1–D6全pass |
-| 首页媒体 | 以04节当前清单及BRAND_MEDIA核实际工业PNG/GIF、v3视频和对应帧海报，不使用历史参考附件。视频静音、playsinline、可暂停，失败用选定成片海报；工业场景位于独立段，GIF近可见才设动态src，隐藏/减少动态/手动暂停切已核同尺寸静帧；静态PNG不冒称该帧，用户暂停不能被滚动恢复覆盖。网络记录证明首屏不同时下载全部媒体，媒体不覆盖导航与3D操作区 |
+| 首页媒体 | 按04节、BRAND_MEDIA及发布清单核工业场景实际请求的MP4/WebP、v3视频和对应帧海报，并对照各自发布文件的SHA。视频静音、playsinline、可暂停，失败用选定成片海报；工业场景位于独立段，近可见时才加载场景MP4，减少动态默认显示WebP。已播放时手动暂停、离开视区或切到后台均保留画面与播放位置，恢复可见须尊重用户暂停。按选定清单独立核归档PNG/GIF、同尺寸暂停帧及原附件SHA。网络记录证明首屏不同时下载全部媒体，媒体不覆盖导航与3D操作区 |
 | 素材发布副本 | 原件及已确认版本哈希保持不变；复核选定工业GIF全部361帧的顺序、制作记录每帧时刻、30.08秒及循环属性，飞艇/墙面每次出现与透视/遮挡后再现均保持PackJoyU可辨，无错位/漏标。逐帧复核清单、代表帧、选定文件SHA及实际授权渠道制作记录齐全；确需修复时列相对选定副本的差异，不重新加工历史参考GIF。新增公司图稿仍验可编辑工程/双语alt/事实证据；任一必需项失败则保持未完成且不纳入发布映射 |
 | PC模型 | pointer-down捕获起始模型，跨卡拖动不换模型或导航；hover不scale；普通wheel滚页，聚焦后Ctrl/Cmd+wheel或按钮缩放；Escape、blur、pointercancel、卸载释放。至少使用相邻两张卡验证共享Canvas命中，而非单模型演示 |
 | 键盘/触屏/回退 | 控件有可辨名称、可见焦点且Tab可退出；触控目标≥44px；模型单指拖动/双指缩放不截走文字区滑页。GLB失败、无WebGL、context lost显示正确产品海报/重试，poster和FoldBox不能发GLB success；复位回该产品初始相机边界并完整显示模型 |
````

### 04-执行/19-模块任务拆分.md

````diff
--- before/04-执行/19-模块任务拆分.md
+++ after/04-执行/19-模块任务拆分.md
@@ -84,7 +84,7 @@
 | M6-T5 | 接入HTTP和邮件可靠性来源 | M6 | M6-T6、M4-T4 | stats-core、M3真实ApiDailyCounter、MailMessage与ChatNotification状态 | stats-reliability；明确覆盖的HTTP与通知计数适配器 | 1) 对已接线API产生真实2xx/5xx响应后GET /api/admin/stats的http来源，分母为同范围真实requestCount且错误为5xx；覆盖标签仅本轮instrumented routes，无分母为null、未接入为not_connected，禁止声称全站错误率（E-64）。2) 通过真实通知作业产生queued/sending/sent/failed/unknown结果，mail来源按真实尝试/SMTP接受计数，不把排队或咨询received算投递；某来源查询失败保留其原成功时间/旧值或显示无旧值失败，其他来源继续成功（E-51、E-52、E-53、E-64、E-67）。 | 1.5d |
 | M6-T6 | 接通受角色限制的真实统计HTTP入口 | M6 | M6-T1、M5-T4 | stats-query-rules、现行requireAdmin与scope、10 GET stats契约 | stats-core；GET /api/admin/stats与生产组合注册 | 1) 真实登录后GET /api/admin/stats→route→ops查询真实聚合，核HTTP状态、DTO与数据时间；同意→真实页面/产品访问→真实GLB start/terminal→已注册五分钟作业提交后，逐项核当日授权浏览器、PV、产品归因、3D次数，核心来源不能固定返回或未接入（E-61）。3D耗时均值须携有效终态样本数samples，耗时无样本时均值为null；成功率以同意后真实start为分母，零成功与无样本的输出按09节、E-63及M6-T1既有口径逐项核对，samples不作成功率分母。DTO须与M6-T1同源，不得用0冒充未知值，不得对每日均值再平均。2) 未登录401；ADMIN全来源、SALES既有业务范围、EDITOR仅公开流量/产品/3D；直接请求敏感系统来源403，混合来源在查询前裁剪且无隐藏计数（E-66）。3) 切换有效时区后返回当前revision与重算状态，仅保留期完整覆盖可重算；超30天历史保留原标签或明确不可重算，不拼接趋势；不同浏览器时区同站点日一致（E-55、E-58）。读取口径：M5-T12 新表与旧 rollup 按阶段合并不双计；product pageViews 返回 no_data 不填 0；0% 按 start 分母；M6 分类按 site 行＋day-state＋live marker（live/consumed 缺键按 0 比较），旧 revision 用行内 timezone；覆盖起点前 no_data/partial。 | 1.5d |
 | M6-T7 | 完成看板逐源状态与故障呈现 | M6 | M6-T4、M6-T2、M6-T5、M6-T3 | stats-base-ui、business/reliability/ops来源及10状态DTO | stats-ui；SourceCard状态、独立时间、趋势覆盖与安全重试 | 1) 从/admin/stats的真实GET响应分别验成功0、no_data、not_connected、无旧值query_failed、有旧值stale、单来源失败和重算partial；每源保留原dataThrough/lastSucceededAt，失败刷新不更新旧数据时间，其他指标可继续读取（E-49、E-50、E-51、E-52、E-53、E-67）。2) 查询成功但没有事件接收链路证据时，仅显示实际配置/最近接收/查询结果与未知或最后已知时间；零流量不产生健康心跳或全链路正常徽标（E-54）。3) 从既有 /admin-login 完成真实登录，经后台侧栏「数据看板」进入 /admin/stats；三尺寸真实页面复验D1-D6和可辨时间/来源标签、键盘刷新，保存GIF；手动刷新仅GET stats，不调cron/备份/发信。 | 1.5d |
-| M7-T1 | 终验公开媒体与3D访客路径 | M7 | M1-T5、M2-T5、M2-T8 | docs/brand-media/static/selected-media-release.json与M1-T6/M1-T9实际发布清单、来源/帧报告、首页现有BRAND_MEDIA及产品GLB链；参考原件仅历史核对 | visitor-media-acceptance；真实访客浏览GIF与媒体来源终验报告 | 1) 先核docs/brand-media/static/selected-media-release.json的选定成品；en/ru首页点产品入口，加载真实GLB、拖动/复位并核productSlug和询盘入口；视频用选定v3及对应帧海报，工业场景用确认PNG/GIF，核src/网络文件SHA与选定发布清单一致，不加载旧参考附件/hero。回归暂停、隐藏/减少动态，1920/1440/390无媒体遮挡操作（E-21、E-24、E-104）。2) 复核M1对选定工业GIF的361帧品牌/透视、每帧时序/顺序、30.08秒/无限循环及同尺寸暂停帧；保留原附件SHA，只把旧原件作历史/时序证据，不强制新场景与参考画面相同；不用候选标（E-26、E-30）。3) 核实际授权渠道的输入/调用或软件操作/输出/SHA与成品证据；用Dot才核对应调用，未用不能否定已有授权成品。缺必需产物/核验逐项保持未完成，不补造渠道；PNG/GIF的已确认不代表公司工程/事实已完成（E-29、E-111）。 | 1.5d |
+| M7-T1 | 终验公开媒体与3D访客路径 | M7 | M1-T5、M2-T5、M2-T8 | docs/brand-media/static/selected-media-release.json与M1-T6/M1-T9实际发布清单、来源/帧报告、首页现有BRAND_MEDIA及产品GLB链；参考原件仅历史核对 | visitor-media-acceptance；真实访客浏览GIF与媒体来源终验报告 | 1) 先核docs/brand-media/static/selected-media-release.json的选定成品；en/ru首页点产品入口，加载真实GLB、拖动/复位并核productSlug和询盘入口；视频用选定v3及对应帧海报，工业PNG/GIF按选定清单复核归档；网页按04节核实际播放的工业MP4及响应式WebP，核src/网络文件SHA与各自发布记录一致，不加载旧参考附件/hero。回归暂停、隐藏/减少动态，1920/1440/390无媒体遮挡操作（E-21、E-24、E-104）。2) 复核M1对选定工业GIF的361帧品牌/透视、每帧时序/顺序、30.08秒/无限循环及同尺寸暂停帧；保留原附件SHA，只把旧原件作历史/时序证据，不强制新场景与参考画面相同；不用候选标（E-26、E-30）。3) 核实际授权渠道的输入/调用或软件操作/输出/SHA与成品证据；用Dot才核对应调用，未用不能否定已有授权成品。缺必需产物/核验逐项保持未完成，不补造渠道；PNG/GIF的已确认不代表公司工程/事实已完成（E-29、E-111）。 | 1.5d |
 | M7-T2 | 终验真实会话跨路径持久与撤销 | M7 | M3-T8、M3-T6、M3-T10、M3-T11、M3-T13 | 设备/API/UI及Auth.js锁定版本、17真实会话检查 | session-acceptance；初登/活动刷新/SSR/退出与浏览器恢复证据 | 1) 真实登录并核rememberDevice=false的2h活动滑动；实际活动POST /api/admin/account/session/activity写Set-Cookie续期而SSR只读不冒称已续；记住设备7d闲置与30d绝对边界的HTTP测试拒绝等号/过期，连续活动不越30d（E-01、E-02、E-69、E-71）。2) 有效记住cookie关闭重开同浏览器可恢复；分别实际改密码、重置验证器、退出所有设备、撤销设备、禁用/改sv后旧cookie下一真实受保护HTTP被拒，刷新不复活；普通Auth.js signOut同步撤销sid，数据库不可校验时拒绝；mode非法/未启用totp/非空recoveryCode均通用登录失败（E-03、E-04、E-70、E-96）。 | 1.5d |
 | M7-T3 | 终验同意到分析看板及统计日界线 | M7 | M5-T5、M5-T4、M6-T7、M2-T4、M5-T11、M5-T10、M2-T7 | analytics-ingest/aggregate/retention、真实产品event与最终stats-ui | analytics-acceptance；真实采集聚合、时区与保留授权链报告 | 1) 从真实同意控件→真实页面/产品/GLB start与唯一终态→计划聚合提交→/admin/stats读取同productSlug/viewId来源；拒绝或撤回不采集，成功率只用授权start，真实失败/超时不算success，无样本null且均值带samples（E-42、E-61、E-63）。分别核验耗时均值的samples与无样本null，以及成功率的零成功/无样本边界；按09节、E-63及M6-T1既有口径判定，成功率分母仅为同意后真实start，耗时samples不作成功率分母；结果与M6-T1/M6-T6同源。2) 专用PG与HTTP链覆盖DST23/25小时、午夜、48h迟到、同revision快照以及旧租约晚提交被拒；时区改变不拼接超原始覆盖趋势；原始30d/聚合13月候选边界可测，生产无保留授权时请求真实清理被拒且删除0（E-48、E-56、E-81、E-88）。终验读取口径：按阶段合并新旧聚合不双计；product pageViews no_data、0% 按 start 分母、live/consumed 缺键按 0 比较；旧 revision 用行内 timezone。 | 2d |
 | M7-T4 | 终验询盘聊天闭环与容量降级 | M7 | M7-T1、M4-T6、M4-T7、M4-T14、M4-T12、M4-T13 | product-contact、访客/运营聊天和现有联系渠道、独立可用性开关 | visitor-acceptance；带产品上下文的询盘/聊天收发及容量边界报告 | 1) 从产品可见联系入口提交真实POST /api/inquiries及POST /api/chat/conversations，核productSlug/持久且不变消息ID；ADMIN/SALES从收件箱回复，访客seq同步收到；网络失败保留当前标签草稿，同UUID重试仅一消息；收件与通知失败独立，拒分析也可咨询（E-16、E-18、E-31、E-37、E-40）。2) 在隔离目标环境实测聊天开启前后内存/并发/延迟并记录限制；不足时实际关闭独立聊天可用性开关并保留可见原联系/询盘入口，前端显示不可用而非虚假在线；不使用旧约2.7GB快照当当前容量，不自动购买扩容（E-20）。 | 1.5d |
````

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -3412,13 +3412,25 @@
           "capability": "company-content"
         },
         {
+          "task": "M2-T5",
+          "capability": "product-inquiry"
+        },
+        {
           "task": "M2-T8",
           "capability": "product-contact"
         }
       ],
       "stage": "integration",
       "wiring": [],
-      "supportPaths": [],
+      "supportPaths": [
+        ".github/workflows/ci.yml",
+        "docs/brand-media/static/verify-static-media.py",
+        "docs/brand-media/static/selected_release_checks.py",
+        "docs/brand-media/static/test_static_media.py",
+        "docs/brand-media/static/test_selected_release.py",
+        "docs/brand-media/animation/verify-media-integrity.py",
+        "docs/brand-content/source/verify_company_visuals.py"
+      ],
       "outputPaths": [
         "e2e/visitor-media-integration.spec.ts",
         "docs/acceptance/visitor-media/"
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M7-T1：终验公开媒体与3D访客路径
沿用分支 task/M7-T1、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：924943504f8d185c3fd1ae1958d489ee85b3249657c29c831ace8b2b5b43b378
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 先核docs/brand-media/static/selected-media-release.json的选定成品
en/ru首页点产品入口，加载真实GLB、拖动/复位并核productSlug和询盘入口
视频用选定v3及对应帧海报，工业PNG/GIF按选定清单复核归档
网页按04节核实际播放的工业MP4及响应式WebP，核src/网络文件SHA与各自发布记录一致，不加载旧参考附件/hero。回归暂停、隐藏/减少动态，1920/1440/390无媒体遮挡操作（E-21、E-24、E-104）。2) 复核M1对选定工业GIF的361帧品牌/透视、每帧时序/顺序、30.08秒/无限循环及同尺寸暂停帧
保留原附件SHA，只把旧原件作历史/时序证据，不强制新场景与参考画面相同
不用候选标（E-26、E-30）。3) 核实际授权渠道的输入/调用或软件操作/输出/SHA与成品证据
用Dot才核对应调用，未用不能否定已有授权成品。缺必需产物/核验逐项保持未完成，不补造渠道
PNG/GIF的已确认不代表公司工程/事实已完成（E-29、E-111）。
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
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M7-T1:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
