# 文档补丁 home-carousel-619

任务：M1-T4
原分支：task/HOME-HERO-CAROUSEL
原 PR：619
依据：首页按用户确认采用无按钮自动轮播，减少动态效果仅关闭淡变，保留 3D 原动效规则；同步现行首页边界和验收。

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
- M1-T3：definition、effectivePaths、sections
- M1-T4：definition、edges、effectivePaths、sections、task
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
- M7-T1：edges、sections、task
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
- R23-T45864292：sections
- R23-T81694951：sections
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

### 00-概览/01-概述与目标.md

````diff
--- before/00-概览/01-概述与目标.md
+++ after/00-概览/01-概述与目标.md
@@ -12,7 +12,7 @@
 
 1. **保存未发布成果。** 对照实时 GitHub、恢复提交和工作区修改，按功能发布独立草稿 PR。已合并的旧分支不重复发布；旧草稿不整体覆盖较新的主线。翻译源资料可保存，但不由此开放新语言、导入内容或部署。
 2. **扩大产品表达与 3D 操作空间。** PC 产品卡片让产品主体、名称与关键操作清楚可辨；删减底部重复介绍，为模型让出空间。鼠标直接操作模型时，拖动、页面滚动、自动旋转和卡片点击不得互相争抢，提供明确的开始操作、退出与复位反馈。失败时有可读的图片回退，触屏和键盘也可完成查看与询盘。具体尺寸、控件和交互阈值在 S3 定稿。
-3. **重做前台视觉与主页媒体。** 参考用户指定的 EUPRO 网站的信息层级、产品表现和联系入口，设计自己的页面。选定v3视频（约12.3秒，以成片记录为准）静音行内展示并可暂停；自动播放受限时保留主动播放入口。已确认工业PNG/GIF可在同页不同区域展示，GIF 接近可见时加载，暂停可切换为同尺寸静帧；减少动态效果时优先静态展示。视频海报须取同一选定v3成片的真实帧，不能把工业插画当作厂区实拍海报。
+3. **重做前台视觉与主页媒体。** 参考 EUPRO 的信息层级，使用 PackJoyU 已核验的工业 GIF、生产视频和成片海报。导航下方的首屏先展示完整城市动图，约 7 秒后进入静音生产视频，播完回到城市。询价和 3D 产品链接全程可用。首页减少动态效果时仍播放两帧，直接切换画面。
 4. **重做后台登录与后台界面。** 增加个人信息页、记住设备策略和无密码验证器登录开关。本人校验绑定后可将“账号 + 验证器码”设为默认方式，日常无需密码、无需恢复码；未绑定账号不批量强开。普通退出、退出全部设备、改密、重置验证器和禁用账号都要按各自范围撤销会话。后台登录页与内部页面采用一致的视觉规范；具体风格在 S3 以 token 和组件规格交付。
 5. **保留独立账号恢复。** 采纳 C-03、C-04，完成绑定、开关切换和丢失验证器后的恢复。恢复会话只能重新绑定，经新码验证后才能取得后台权限；一次性凭据原子核销。无恢复码时须由重新验证的另一管理员授权；单管理员场景使用服务器所有者具有操作系统管理权限的本地审计恢复途径，不允许匿名邮件重置或日常手工改库。
 6. **建成业务和运维数据看板。** 采纳 C-05、C-06，核心必须包含真实采集、去重、聚合、查询到页面展示的授权访客、PV、产品归因、3D 查看与加载结果。补充询盘/聊天发起、接口错误、邮件通知失败，以及有真实来源的存储和备份状态。数据卡分别说明统计口径、数据时间和零值、无数据、未接入、查询失败、旧值。不能用演示数字完成验收。
````

### 01-约束/04-开发条件.md

````diff
--- before/01-约束/04-开发条件.md
+++ after/01-约束/04-开发条件.md
@@ -23,16 +23,16 @@
 | 用途 | 选定公开文件 | 已登记尺寸与时序 |
 |---|---|---|
 | 工业场景静态插画 | `public/brand/packjoyu-industrial-city-v3.png` | 1737×905 PNG |
-| 工业场景动画 | `public/brand/packjoyu-industrial-city-v3-loop-1384.mp4` | 1384×720 循环 |
+| 首页城市动图 | `public/brand/packjoyu-industrial-city-v3-loop.gif` | 1384×720，361 帧，原循环 30.08 秒，首屏每轮展示约 7 秒 |
 | 工业场景网页静帧 | `public/brand/packjoyu-industrial-city-v3-loop-poster-1384.webp`、`public/brand/packjoyu-industrial-city-v3-loop-poster-2000.webp` | 由浏览器按视口和像素比选档 |
-| 工业场景动画宽画幅 | `public/brand/packjoyu-industrial-city-v3-loop-2000.mp4` | 画幅宽于 1384 CSS 像素乘设备像素比时使用 |
+| 工业场景视频衍生文件 | `public/brand/packjoyu-industrial-city-v3-loop-1384.mp4`、`public/brand/packjoyu-industrial-city-v3-loop-2000.mp4` | 已发布的同场景循环视频副本 |
 | 换标生产视频 | `public/brand/video2-packjoyu-products-v3.mp4` | 1920×1080；735帧；60fps |
 | 视频小尺寸副本 | `public/brand/video2-packjoyu-products-web-720p60-v3.mp4` | 1280×720；735帧；60fps |
 | 视频帧海报 | `public/brand/video2-packjoyu-products-v3-poster-12233ms.jpg` | 1920×1080；实际1080p成片第734帧 |
 
 视频约12.3秒，精确帧时刻和轨道/容器时长以 `video-product-replacement.json` 及实际选定文件为准，不拿原片12.27秒作成片硬断言。PNG/GIF为工业场景插画，不冒充实拍厂区；视频来源说明限 `source-attestation.json` 中员工现场拍摄和助手后加Logo，不推导产权、客户、认证或产能。
 
-GIF等尺寸暂停帧是 `public/brand/packjoyu-industrial-city-v3-loop-poster.png`（1384×720）。它与 `industrial-city-animation-record.json.pauseFrame` 指向的 `docs/brand-media/static/held/packjoyu-industrial-city-v3-loop-poster.png` 逐字节相同，并已列入选定发布集合。归档 GIF 从选定清单的 `source.path` 读取。首页品牌场景首次播放前、减少动态默认态及播放失败时显示已发布的 WebP，MP4 成功播放后暂停保留当前位置。1737×905静态PNG不能冒称GIF的同尺寸暂停帧。
+城市首帧的 1384×720 PNG 与 `industrial-city-animation-record.json.pauseFrame` 所指文件逐字节一致。首屏用对应的响应式 WebP 占位或回退，用原生 img 播放选定 GIF。1737×905 工业 PNG 用作独立插画。生产视频使用自己的 JPG 帧海报。
 
 ## 资料来源与使用边界
 
````

### 01-约束/05-技术栈.md

````diff
--- before/01-约束/05-技术栈.md
+++ after/01-约束/05-技术栈.md
@@ -16,7 +16,7 @@
 | 访问统计 | 分析同意后第一方匿名浏览器ID、事件ID、白名单校验和日/产品聚合 | 支撑真实授权访客与3D口径，不采原始IP、跨站指纹或咨询正文 |
 | 统计保留与时区 | 原始30天、无个人关联的聚合13个月；站点IANA时区初始UTC | 明确查询范围与“今日”边界；清理后不伪造历史重算能力 |
 | 通知与内容 | 延续 SMTP/Gmail、现有询盘，Sanity/R2按真实配置使用 | 新聊天通知不等同于已投递；恢复协议迁移候选保持独立草稿，不直接改生产 |
-| 媒体 | 现有网页视频、JPG、GIF及经核验的派生文件 | 静音、可暂停、可见加载、减少动态效果和失败回退；保留原件与品牌来源 |
+| 媒体 | 现有网页视频、JPG、GIF及经核验的派生文件 | 首页按 E-21–E-25 可见加载、静音行内自动播放和海报回退，减少动态效果关闭切帧淡变；保留原件与品牌来源 |
 | 构建与验证 | pnpm10冻结安装、Node原生测试/tsx、Next构建、Playwright、GitHub CI | 依仓库已有检查执行；真实浏览器与接口验证不能由静态渲染或内存桩替代 |
 | 交付 | 官方 gh-stack 管理独立恢复分支/草稿PR；沿用 Docker/standalone 部署形态 | 先保存成果供审核，本次不因上传草稿而合并、部署或迁移数据 |
 
````

### 02-设计/07-前端架构.md

````diff
--- before/02-设计/07-前端架构.md
+++ after/02-设计/07-前端架构.md
@@ -19,7 +19,7 @@
 │   └── api/                     # 仅第10节既有/声明handler，前端不增便利路由
 ├── components/                  # 按业务域组织；不建跨域“万能业务组件”
 │   ├── ui/                      # 新增原生Button/Input/Dialog/Status包装，无请求和业务权限
-│   ├── layout/                  # SiteHeader/Footer、HeroVideo；品牌媒体入口与公共壳
+│   ├── layout/                  # SiteHeader/Footer、HeroCarousel 与公共壳
 │   ├── about/                   # 既有己方事实内容展示，消费服务端已净化内容
 │   ├── three/                   # 既有ProductGallery/Scene/Model及模型交互状态
 │   ├── inquiry/                 # 既有InquiryWizard及上传链路，不变成商城结算
@@ -103,7 +103,7 @@
 
 | 目标路由 | 起点页面与可见控件 | 可见角色/条件 | 点击后请求或状态 |
 |---|---|---|---|
-| /[locale] | 任一公开页SiteHeader的PackJoyU字标/首页 | 访客；发布语言en/ru | 本地化首页SSR；媒体先海报、控件播放/暂停，非首屏GIF待可见 |
+| /[locale] | 任一公开页 SiteHeader 的 PackJoyU 字标 | 访客，en/ru | 首页 SSR 先呈现城市首帧、标题和两个业务链接，视区内启动轮播 |
 | /[locale]/about | 主页AboutHomeBlock的“关于我们”、SiteHeader同名链接 | 当前语言已发布且about开关/内容有效才显示 | SSR读取现有site-settings内容；条件失效按原404，不能回填PDF厂商事实 |
 | /[locale]/products | 首页“查看产品”/产品分类入口、SiteHeader“Products” | 访客 | 目录SSR、卡片海报先出；可见/主动操作后加载3D，分类锚点与询盘操作不争抢拖动 |
 | /[locale]/products/[slug] | 产品列表实际卡片的“了解此品类”链接 | 仅该卡已有landing且categoryPagesLive与发布品类有效 | 到真实品类slug壳；可点“3D Products”返回目录对应品类；无效保持404，不生成新PDP |
@@ -191,7 +191,7 @@
 | 字段/可更正输入 | fieldErrors映射受控字段；焦点到首错误并保留非秘密草稿，密码/TOTP提交结束即清，验证码等待下一步后再输 | invalid和凭据通用失败分开；不透露账号存在/是否开无密码；不显示stack、SQL、原始SMTP错误 |
 | 登录/本人设置 | 日常“账号+验证器码”与“密码登录”两种明确方式；启用后主流程无需密码、无需恢复码；敏感操作弹出当前密码+未使用TOTP本人验证，grant仅5分钟单用途 | 初次尚无TOTP走既有首次绑定，忘当前密码走独立恢复；不把D14密码规则套到日常无密码模式；E-05–E-15、E-72–E-75 |
 | 聊天/通知 | 保存中、待确认、已接收、离线待人工、发送失败各按真实结果；纯文本错误与重试入口，不用虚假在线灯 | 已接收不等于已读、在线或邮件投递；通知状态失败独立保留；E-16–E-20、E-31–E-41、E-90–E-94 |
-| 3D/媒体 | 局部error boundary保留海报/静帧、名称、询盘和主动重试；自动播放被阻挡仍可主动播放，用户暂停不被滚动/恢复前台覆盖 | 减少动态效果优先静态；GIF暂停切同尺寸静帧，别把CSS隐藏动态图片当暂停或停止下载；E-21–E-25、E-30 |
+| 3D/媒体 | 3D 出错保留海报、名称、询盘和重试。首页视频启动失败显示成片海报，下一轮再尝试 | 减少动态效果时 3D 默认静态。首页轮播继续，切帧取消淡变。离屏或隐藏时卸载动态媒体（E-21–E-25、E-30） |
 | 看板单源 | 成功0、无样本/无数据、未接入、查询失败、有旧值、重算/部分覆盖分别显示；每卡保留dataThrough/lastSucceededAt/queriedAt | 页面刷新不覆盖局部失败时间，不能用默认0/随机值占位；运维只声称本轮实际API覆盖；E-49–E-54、E-61–E-67、E-80–E-84 |
 | 整页/权限 | 新路由loading/error边界可重试；未登录回安全登录，角色不足沿现有404/403，失败清除敏感内容而非继续展示旧快照 | 菜单隐藏不是权限检查；EDITOR不能拿ADMIN来源响应再在浏览器删除；E-19、E-32、E-66、E-78 |
 
@@ -211,7 +211,7 @@
 
 沿pnpm10冻结锁文件、Next15 build与standalone；产物.next/standalone、.next/static及经核验public资源，按App Router拆路由，Three仅客户端按需加载，聊天/图表在入口后加载；禁止并打第二套SPA、首屏下载全部媒体或在本规格阶段生成页面预览。
 
-Next沿当前锁文件15.5.27/React19.3.0；不将package范围误作升级任务。动态import保持客户端边界，Three分包不被UI统一出口反向引入登录/后台；消息/图表展示件不导入server contracts依赖。按04节当前选定清单及BRAND_MEDIA消费工业PNG/GIF、v3视频和对应帧JPG海报，不把原参考附件接回页面。视频约12.3秒，精确时长按选定记录与实测；静音行内、可暂停、自动播放失败保留入口。GIF接近可见后才设动态src，暂停/隐藏/离开视区时切已核等尺寸静帧并保留用户暂停意图；暂停帧须按所选GIF尺寸核验发布，静态PNG不冒称等尺寸帧。不能首屏并发下载所有模型/视频/361帧GIF，也不能把CSS display:none作为未下载证明。
+Next沿当前锁文件15.5.27/React19.3.0；不将package范围误作升级任务。动态import保持客户端边界，Three分包不被UI统一出口反向引入登录/后台；消息/图表展示件不导入server contracts依赖。首页按 04 节清单及 BRAND_MEDIA 使用原始工业 GIF 和选定 v3 视频。响应式城市首帧优先加载，可见时挂载动态媒体。保存流量或窄屏选择 720p 视频。选片、播放失败与恢复规则见 E-21–E-25。
 
 `.next/standalone`沿Docker既有复制规则带`.next/static`与公开资源，源码/素材原件不进入公开包。第17节按真实服务和可见入口校验，不以静态SSR、注入sessionStorage/直接数据库造统计或API单测替代本节链路；本节不编造测试已通过的结论。lint脚本当前含`next lint`的兼容性已在sourceMap标为未验证，实施应使用仓库实际可执行lint/type/build gate并记录修复，不把未跑或跳过说成通过。
 
````

### 02-设计/11-UI.md

````diff
--- before/02-设计/11-UI.md
+++ after/02-设计/11-UI.md
@@ -252,9 +252,9 @@
 
 ### 视频、JPG与GIF装载位置
 
-首页第一内容区采用“标题/产品联系动作 + 生产视频”，≥1024px为左右两区，较窄时先标题后视频；视频16:9、完整可辨主体，controls在画面下方独立控件条或可访问原生控件内，不以渐变遮罩承载正文。按04节清单消费约12.3秒v3视频，精确时长以记录和实测为准；静音、playsInline、可暂停，先显示该选定成片的帧JPG海报，非自动带声。自动播放受阻、超时、解码失败或减少动态效果时保留海报和主动播放。视频加载不占用后台或非相关页面包。
-
-已确认工业PNG与30.08秒工业GIF安排在首页产品精选后的“品牌场景”区域，和生产视频同页分区展示；也可被about中对应己方说明引用。工业插画不冒充实拍视频的厂区海报，不从旧城市JPG/GIF重做已确认场景。该区域先放经核验的同尺寸暂停帧，进入视口前300px才允许给所选GIF设置动态src；暂停、离开视区、隐藏标签页或减少动态效果时切同尺寸静帧，用户暂停优先。原尺寸与预览GIF分别按清单尺寸核帧；静态PNG可作插画展示，不能冒称GIF等尺寸暂停帧。保留宽高比和PackJoyU可辨标识，不把GIF放在产品模型上层或并排挤压模型视口。
+首页导航下方为通栏 Hero，按城市原图 1384∶720 排版。城市 GIF 完整可见，约 12.3 秒的 v3 视频以 object-cover 填入同一容器。标题、副标题、询价和 3D 产品链接左对齐叠加，文字后方的轻度渐变向右透明。两帧切换时容器高度稳定。
+
+首页只在 Hero 中展示城市动图。轮播无箭头、分页点、播放条或视频弹窗。生产片使用其实际帧 JPG 作回退，城市使用对应比例的 WebP。开启减少动态效果时，两帧继续播放，直接切换。
 
 公开前只接04节当前选定清单中核验通过的发布副本，保留原件及历史版本；工业PNG品牌位置、选定GIF全部361帧与完整循环仍须复核。已确认素材沿用实际授权渠道的制作记录，不因未用Dot重做或补造调用；缺少新增公司工程等必需产物时仍不得称该项完成。公司图稿复用、排版以新素材为基准，仍需真实可编辑工程、双语alt和事实依据；旧PDF只作可选历史主题依据，不作底图，未证实的认证、产能、工厂数据不得作为公司事实。
 
````

### 02-设计/12-UX.md

````diff
--- before/02-设计/12-UX.md
+++ after/02-设计/12-UX.md
@@ -12,7 +12,7 @@
 
 ### 1. 首页媒体到产品与人工咨询
 
-首页先呈现有尺寸的海报、PackJoyU 字标、标题和产品/联系控件。视频为静音行内播放，播放与暂停均可见；不以自动播放成功作为进入产品的条件。GIF 在接近可见时才设置动态资源地址，暂停、离开视区或标签页隐藏时改用同尺寸静帧；恢复可见保留用户的暂停选择。减少动态效果时视频/GIF/模型默认静态，用户仍可主动播放或操作。页面消费04节选定的工业PNG/GIF、v3视频及对应帧海报，复核现有成品而不重做历史参考素材。公司内容仅用己方可证事实，发布媒体须通过实际文件及品牌复核，未通过的副本不进入页面。
+首页在城市首帧上呈现标题、询价和 3D 产品链接。可见时自动展示城市 GIF，约 7 秒后尝试从头静音、行内播放选定的 v3 视频。缓冲时城市仍可见，首个可播放帧到达后切换，视频自然结束后返回城市。开启减少动态效果时，这个首页轮播继续运行，仅关闭淡变。用户可通过操作系统偏好将 3D 模型的初始状态设为静态（E-99）。
 
 ```mermaid
 sequenceDiagram
@@ -20,17 +20,13 @@
     participant M2 as 产品与3D
     participant M4 as 第一方人工咨询
     M1->>M1: 点击字标进入首页，先显示海报和入口 E-21、E-25
-    alt 减少动态效果或解码失败
-        M1-->>M1: 显示选定成片JPG帧海报，保留Play video按钮 E-22
-    else 允许播放
-        M1->>M1: 静音行内播放选定v3视频 E-21
-        alt 自动播放受阻
-            M1-->>M1: 保留海报，等待主动Play video E-21
-        else 用户暂停或页面隐藏
-            M1-->>M1: 显示Resume，恢复可见不覆盖暂停 E-24
-        end
-    end
-    M1->>M1: GIF接近可见才加载；Pause切同尺寸静帧 E-23、E-24
+    M1->>M1: 展示完整城市 GIF，可见时计时 7 秒 E-23
+    alt 生产视频开始播放
+        M1-->>M1: 静音行内展示，播完回到城市 E-21
+    else 启动超时或解码失败
+        M1-->>M1: 显示成片 JPG，回到城市并在下一轮重试 E-22
+    end
+    Note over M1: 减少动态效果仅关闭切帧淡变。离屏或页面隐藏时卸载动态媒体 E-24
     alt 素材有残留旧标或时序不稳
         M1-->>M1: 使用已核验回退，不发布问题副本 E-26、E-30
     else 素材合格
@@ -350,8 +346,8 @@
 
 | 场景/状态 | 可见控件与请求触发 | 文案和反馈 | 恢复动作及边界 |
 |---|---|---|---|
-| 首次访问/视频待播放 | Play video；静音行内媒体事件 | 海报稳定占位，按钮说明静音 | 自动播放受阻、减少动态效果、解码失败均可主动播放；不阻塞导航 E-21、E-22 |
-| GIF未可见/暂停 | 可见后加载；Pause animation/Resume animation | 静帧保持尺寸和主体，暂停文字可见 | 离视区/隐藏切静帧，保留用户暂停意图 E-23–E-25 |
+| 城市 / 生产视频 | 自动轮播，保留询价和 3D 产品入口 | 城市完整显示，视频开始播放才切帧 | 减少动态效果保留播放，启动失败显示成片 JPG，再回到城市（E-21、E-22） |
+| 离开视区 / 标签页隐藏 | 卸载动态媒体 | 保留同尺寸城市首帧，恢复可见后从城市开始 | GIF 下载延迟不阻塞轮播计时（E-23–E-25） |
 | 模型加载/操作 | Operate 3D、旋转/缩放/Reset view、Finish controls | “Loading 3D…”；“Drag to rotate. Scroll the page; Ctrl/Cmd + wheel to zoom.” | 不做hover scale；Escape可退出，按钮不等待自动旋转 E-97–E-104 |
 | 模型失败/不支持 | Retry 3D、Add to inquiry | “3D preview unavailable. You can still view this product and contact us.” | 产品静态图和名称保留，不能把演示当GLB成功 E-103 |
 | 登录提交/失败 | Sign in；真实Auth.js signIn | 提交中禁重复；“Sign-in failed. Check your details and try again.” | 保留账号和模式，清密码/TOTP；通用失败不枚举；恢复独立入口 E-10、E-96 |
@@ -378,7 +374,7 @@
 
 ## 文案原则
 
-动词说明实际下一步：Play video、View products、Add to inquiry、Contact a person、Send message、Verify identity、Reset view，避免只有“继续”而不说明发生什么的关键按钮。普通取消只关闭弹层/等待，不声称回滚服务端已经提交的动作。修改密码、登录方式、验证器和退出全部设备的确认文案明确影响范围与重新登录要求。
+动词说明实际下一步：Explore products in 3D、Add to inquiry、Contact a person、Send message、Verify identity、Reset view，避免只有“继续”而不说明发生什么的关键按钮。普通取消只关闭弹层/等待，不声称回滚服务端已经提交的动作。修改密码、登录方式、验证器和退出全部设备的确认文案明确影响范围与重新登录要求。
 
 沿用用户熟悉的“2FA”时，同时解释无密码方式为“Account + authenticator code”，账号标识不是第二个独立验证因素；不宣传该模式具有密码加验证器的双因素等级。正常登录不提示必须备恢复码，恢复入口说明一次性用途。设备期限、5分钟授权和恢复期限用服务端时间表示，不把前端倒计时当权限判定（E-09、E-69、E-74）。
 
@@ -392,7 +388,7 @@
 |---|---|---|
 | 页面与后台壳 | Skip to content；标题层级连续；导航有current状态；折叠菜单button用aria-expanded/aria-controls | 缩窄、200%缩放、en/ru长文案仍能到达主内容和退出；不出现整页横向滚动 |
 | 模型 | 可命名控制区和文字操作说明；方向/缩放/复位/暂停有相同按钮功能；焦点可见且Tab不被捕获 | Escape回来源控件；失焦/取消/卸载释放输入；触屏44px目标 E-100–E-104 |
-| 媒体 | Play/Pause名称反映真实状态；GIF暂停用静帧而非隐藏动态像素；装饰图空alt、内容图描述实际内容 | 系统减少动态效果或用户暂停优先；视频信息提供页面文字摘要，不靠有声视频传达必需步骤 E-21–E-25 |
+| 首页媒体 | 两个业务链接可用键盘聚焦，装饰媒体使用空 alt | 减少动态效果时保留自动轮播并关闭淡变，信息由页面文字提供（E-21–E-25） |
 | 登录与安全表单 | 可见label；账号autocomplete=username，密码current-password/new-password，TOTP one-time-code及inputmode=numeric；可粘贴完整6位码 | 首错误通过aria-describedby/aria-invalid关联，提交错误摘要聚焦一次；不自动提交或阻止密码管理器 E-08、E-96 |
 | 对话框/恢复向导 | dialog有标题和说明；打开焦点到说明或首字段，关闭回触发控件；正常Tab仅在当前模态中循环 | Escape可关闭未提交弹层；秘密展示不进aria-live自动朗读；到期清秘密并给可达新授权入口 E-14、E-74 |
 | 聊天 | 消息列表role=log、适度polite播报新消息，不反复朗读历史补页；发送状态与错误独立关联编辑器 | 新消息不抢焦点/强拉到底；上翻阅读时显示New messages按钮，点击才滚；read仅实际可见范围 E-34、E-79 |
````

### 03-质量/13-边界问题与异常处理.md

````diff
--- before/03-质量/13-边界问题与异常处理.md
+++ after/03-质量/13-边界问题与异常处理.md
@@ -24,11 +24,11 @@
 | E-18 | 在线聊天实现路线 | 同一消息因重试重复提交 | 按客户端消息标识去重，收件箱只出现一条，不重复触发通知。 | M4 |
 | E-19 | 在线聊天实现路线 | 访客猜测其他会话标识或非授权后台账号访问收件箱 | 拒绝读取和回复；访客只能使用自己的不可猜会话凭据访问本人会话。 | M4 |
 | E-20 | 在线聊天实现路线 | 上线前资源实测不足 | 保持独立开关可关闭聊天并保留现有联系入口，记录容量证据和限制，不声称快照剩余约 2.7 GB 内存等于当前可用容量，也不自动购买扩容。 | M4 |
-| E-21 | 主页视频、JPG、GIF加载与控制 | 首屏正常访问 | 用选定v3成片（约12.3秒，精确时长/帧数取成片记录）静音行内播放，提供可操作播放/暂停；JPG海报必须取该成片。自动播放受阻保留此海报和主动播放入口。 | M1 |
-| E-22 | 主页视频、JPG、GIF加载与控制 | 用户开启减少动态效果、视频解码失败或加载超时 | 默认显示选定v3对应JPG帧海报，保留主动播放入口，不持续强制播放；工业PNG不是视频海报。 | M1 |
-| E-23 | 主页视频、JPG、GIF加载与控制 | 30.08 秒 GIF 场景模块尚未接近可视区 | 不提前下载整段 GIF；进入可视范围后加载，并提供“暂停”切换到同尺寸静帧的控制。 | M1 |
-| E-24 | 主页视频、JPG、GIF加载与控制 | 用户暂停、模块离开视区或页面转到后台 | 保持明确暂停状态，恢复可见时不擅自覆盖用户的暂停选择。 | M1 |
-| E-25 | 主页视频、JPG、GIF加载与控制 | 移动端或较窄窗口 | 列明在已定义的 PC 1440/1920 和窄屏验收尺寸检查：容器宽高比与素材一致，导航、正文及 PC 3D 控件的可见点击区域不被媒体覆盖，裁切后仍显示原图主体；不得以删除主体或操作区域通过检查。 | M1 |
+| E-21 | 主页视频、JPG、GIF加载与控制 | 首屏正常访问 | 完整城市 GIF 展示约 7 秒后启动 v3 成片。静音行内播放，进入视频时从零开始，自然结束返回城市。首帧可播放前保留城市画面。 | M1 |
+| E-22 | 主页视频、JPG、GIF加载与控制 | 系统开启减少动态效果，或生产视频加载超时、自动播放被拒、解码失败 | 仅对首页 Hero，减少动态效果保留 GIF 和视频自动播放，关闭切帧淡变。启动或解码失败时显示该生产视频的 JPG 海报，返回城市后下一轮再试。轮播不提供手动控制。 | M1 |
+| E-23 | 主页视频、JPG、GIF加载与控制 | 城市帧加载或下载延迟 | 优先加载与 GIF 等比例的城市首帧，首屏可见后加载原始 361 帧 GIF。轮播计时独立于 GIF 下载，失败时使用静帧，下一轮重试。 | M1 |
+| E-24 | 主页视频、JPG、GIF加载与控制 | Hero 离开视区或页面隐藏 | 卸载动态媒体并停止播放计时，保留同尺寸静帧。恢复可见后从城市帧开始。鼠标悬停和业务链接聚焦不暂停轮播。 | M1 |
+| E-25 | 主页视频、JPG、GIF加载与控制 | 桌面及窄屏 | 1440、1920 和 390 宽度下，城市原图四边完整，视频填满同一容器。文字、询价与 3D 链接可见可点，背景层不拦截导航或产品操作。 | M1 |
 | E-26 | 自己的Logo与参考PDF事实边界 | 选定PNG/GIF的任一帧或透视平面发现旧品牌/漏标 | 以已确认工业素材为当前输入并保留原件，逐帧核首尾/转场/透视/遮挡；仅残留缺陷需定点清理并用现用PackJoyU覆盖，不只改封面或模糊旧标，不从历史参考重做场景。 | M1 |
 | E-27 | 自己的Logo与参考PDF事实边界 | PDF 出现 YUHAO 认证、产能、工厂规模或其他无法证实属于 PackJoyU 的硬数据 | 不将其改名发布为自己的事实，仅参考内容组织与产品种类，相关企业字段只用可核实的己方材料填写。 | M1 |
 | E-28 | 自己的Logo与参考PDF事实边界 | 候选设计与当前线上字标不一致 | 本轮使用当前 PackJoyU 字标继续制作，不以等用户回看候选图作为实施或验收前置。 | M1 |
````

### 03-质量/15-性能与容量假设.md

````diff
--- before/03-质量/15-性能与容量假设.md
+++ after/03-质量/15-性能与容量假设.md
@@ -36,8 +36,8 @@
 
 ## 媒体与交互资源策略
 
-- 选定v3视频使用其实际帧JPG海报与用户可控制的静音行内播放，不重新指向原参考视频。解码失败、自动播放被阻止或减少动态效果时维持静态回退及主动播放入口，不以持续重试抢占资源。
-- GIF在场景模块接近可视区后才下载；不在首页启动时预取整段。用户暂停、离开视区、后台标签或减少动态效果均可转同尺寸静帧，用户的显式暂停优先。复核或确需派生时须保持选定GIF全部361帧的品牌覆盖、制作记录逐帧时序和完整循环，不以丢失标识检查换体积；同尺寸暂停帧依所选原尺寸/预览GIF分别核验发布，不用静态PNG假充。
+- 首页优先加载响应式城市首帧，可见后播放城市 GIF 并预载选定 v3 视频。窄屏或省流量时选 720p，其他视口选 1080p。约 7 秒后尝试播放，缓冲和错误回退遵循 E-21、E-22。
+- 城市 GIF 的 361 帧、原始时序、品牌覆盖与无限循环按发布清单核验。离屏或隐藏时卸载动态文件，恢复可见从城市重新开始。首页减少动态效果仅关闭切帧淡变。
 - 模型只在实际模型操作区接管输入；卡片不做几何hover scale。普通滚轮仍交页面；聚焦后的显式缩放才改变相机。卸载、失焦、取消和Escape必须释放捕获、监听及定时器，防止不可见模型持续占用输入或渲染。
 - GLB失败、WebGL不可用或context lost使用对应产品静态回退，不无限重试。相同viewId只报一次终态，分析批次最多20事件；未同意或已撤回时不排队补报访问。
 - 媒体、模型和看板分别记录资源及请求成本。不得为了缓存提速把受保护JSON、身份判断或咨询内容放入公共缓存；数据时间与身份撤销一致性优先于跨请求缓存命中。
````

### 03-质量/17-测试策略.md

````diff
--- before/03-质量/17-测试策略.md
+++ after/03-质量/17-测试策略.md
@@ -66,7 +66,7 @@
 | 范围 | 自动测量与人工可复核断言 |
 |---|---|
 | 后台D1–D6 | 在已通过真实登录的浏览器上下文执行`_run/density_probe.js`的`densityProbe`，参数density=7、gutter=16、gap=16、pad=16，type取11节work/form/card且指定实际main/rail。不得使用探针示例中的sessionStorage注入。D1断点不增大间距；D2工作面fill≥0.85、表单左对齐且fill≥0.55；D3无空轨；D4块间距≤24px、卡片padding≤20px；D5空/加载状态原位左上且不过量留白；D6最大横向空带≤可用宽15%，单卡按工具规则不适用。手机保留工具真实n/a并单独验44px触控和无横向溢出，不伪填D1–D6全pass |
-| 首页媒体 | 按04节、BRAND_MEDIA及发布清单核工业场景实际请求的MP4/WebP、v3视频和对应帧海报，并对照各自发布文件的SHA。视频静音、playsinline、可暂停，失败用选定成片海报；工业场景位于独立段，近可见时才加载场景MP4，减少动态默认显示WebP。已播放时手动暂停、离开视区或切到后台均保留画面与播放位置，恢复可见须尊重用户暂停。按选定清单独立核归档PNG/GIF、同尺寸暂停帧及原附件SHA。网络记录证明首屏不同时下载全部媒体，媒体不覆盖导航与3D操作区 |
+| 首页媒体 | 在真实服务器核验原始 GIF、响应式城市 WebP、选定 v3 MP4 及成片 JPG 的网络响应与 SHA。比较城市不同时间的实际画面，验证约 7 秒切换、静音内联、自然结束、缓冲、失败后下一轮重试。覆盖 en/ru、窄屏、减少动态效果及离屏恢复，核对媒体边界与业务链接点击。保留 361 帧素材和原件核验记录 |
 | 素材发布副本 | 原件及已确认版本哈希保持不变；复核选定工业GIF全部361帧的顺序、制作记录每帧时刻、30.08秒及循环属性，飞艇/墙面每次出现与透视/遮挡后再现均保持PackJoyU可辨，无错位/漏标。逐帧复核清单、代表帧、选定文件SHA及实际授权渠道制作记录齐全；确需修复时列相对选定副本的差异，不重新加工历史参考GIF。新增公司图稿仍验可编辑工程/双语alt/事实证据；任一必需项失败则保持未完成且不纳入发布映射 |
 | PC模型 | pointer-down捕获起始模型，跨卡拖动不换模型或导航；hover不scale；普通wheel滚页，聚焦后Ctrl/Cmd+wheel或按钮缩放；Escape、blur、pointercancel、卸载释放。至少使用相邻两张卡验证共享Canvas命中，而非单模型演示 |
 | 键盘/触屏/回退 | 控件有可辨名称、可见焦点且Tab可退出；触控目标≥44px；模型单指拖动/双指缩放不截走文字区滑页。GLB失败、无WebGL、context lost显示正确产品海报/重试，poster和FoldBox不能发GLB success；复位回该产品初始相机边界并完整显示模型 |
````

### 04-执行/19-模块任务拆分.md

````diff
--- before/04-执行/19-模块任务拆分.md
+++ after/04-执行/19-模块任务拆分.md
@@ -11,7 +11,7 @@
 | M1-T1 | 接入8个核心品牌变量及既有路径真实冒烟 | M1 | 无 | 现有首页、GET /api/models、WebVitals/RUM；11节核心变量；本地main中的已审规格基线 | visual-base的8个核心变量；runnable-smoke；含已审文档基线的实施PR与CI冒烟 | 1) 仅将背景、前景、强调色、边界宽度、圆角、基础字号、正文行高、焦点颜色8个核心token接入现有首页，不建立新页面或新业务控件；构建/启动真实standalone，从header产品链接进入产品页，computed style逐一等于11节取值；目录沿SSR loadCatalog(listPublishedModels)，冒烟另作真实HTTP GET /api/models兼容校验，不给产品页增加重复fetch。2) 真实首页WebVitals触发POST /api/rum并核204和脱敏日志，CI起同一服务运行此浏览器冒烟。3) 若origin/main尚无本地已审文档，本PR带上从本地main导入的规格；远端已含时沿用，不重复覆盖。后续任务从首PR落地的远端主干基线建分支。 | 2d |
 | M1-T2 | 导出新增领域共享schema与DTO | M1 | M1-T1 | 06/09/10节字段契约、Auth.js既有错误协议及visual-base基线 | contract-types；account/recovery/chat/analytics/ops/errors schema与公共index导出 | 1) 逐字段对照10节建立严格Zod请求/响应schema，类型仅由schema导出，公共index能被独立TypeScript消费，未知字段和超界字段拒绝。2) LoginMode只接password/totp；rememberDevice缺值、布尔false、字面false均解析false，其他非法值拒绝（E-95）。 | 1.5d |
 | M1-T3 | 制作JPG换标及视频海报发布副本 | M1 | M1-T1 | docs/brand-media/static/selected-media-release.json与真实制作记录；桌面原件只核来源/SHA，不重做已确认素材 | brand-static-media：工业PNG、压缩视频及帧海报、哈希清单；brand-logo-master：public/brand/packjoyu-logo-master.svg及源/导出SHA。 | 1) 原JPG/GIF/视频SHA不变，选定成品可解码。用已确认工业PNG，逐核飞艇/工厂PackJoyU及旧标清除，不重做弃用JPG。保留原片公司名/logo/片头尾/水印时间点观察，逐核选定成片；授权替换且无残留的原产品商标/未知客户关系不单独阻断。设备商标保留、标equipment，不作企业署名。成片来源未明或企业署名/片头尾/水印不符禁发；不改原片、不删/重排镜头或改音轨。2) 候选不同时仍用当前PackJoyU，不待用户回看、不视为批准新标（E-28）。3) 存授权渠道输入、真实调用/软件操作、输出及成品核验；未用Dot不否定其他授权制作，用时存调用证据；未制作逐项记尚未执行/具体任务，不伪称成功/完成（E-29）。4) 核SiteHeader字标、样式/字体、icon.svg来源，导出可供软件导入的现用完整master，存源/导出SHA，逐核字形/比例/颜色与当前一致；不重设计或改源标/icon。SVG无script/外链/私有元数据，T6/T9仅用此master。5) brand-static-media.json逐文件path/sha256/width/height与实测哈希/解码相等，分开选定发布和历史待核。logoMaster存sourceFiles路径/SHA、导出路径/SHA/viewBox及字体/样式来源，重读相等。video-identity.json另核成片并绑定原片/输出path/SHA；企业署名/片头尾/水印/替换区逐项存fromMs/toMs、精确文字/标识、抽帧SHA、OWN_VERIFIED/THIRD_PARTY/UNKNOWN及可打开依据，时刻在片长内；海报取此成片，绑定成片/海报SHA及精确帧时刻。直接用户来源声明可作限定依据，不推导产权/客户/认证/产能；来源/最终署名UNKNOWN则releaseAllowed=false，T4不得称发布通过。缺必要成品/成片核验/真实制作记录则T3未完成，不以清单或未执行说明代替。 | 1.5d |
-| M1-T4 | 接好选定视频与分区PNG/GIF场景 | M1 | M1-T6、M1-T7、M1-T8 | docs/brand-media/static/selected-media-release.json的PNG/GIF/v3视频及成片海报、src/lib/home/brandMedia.ts现有接线、M1-T6已核发布集合/暂停帧、visual-components与client-api-foundation | home-media；复用现有HeroVideo/BrandScene的选定成品与控制，不重新制作场景 | 1) 先读docs/brand-media/static/selected-media-release.json与BRAND_MEDIA，复用public/brand下工业PNG/GIF和v3视频/真实帧海报，不用参考附件或旧hero素材。点击home-link→/[locale]、products-link→产品、contact-link→联系，核实际SSR来源；目录沿loadCatalog(listPublishedModels)，不要求浏览器GET /api/models。约12.3秒v3成片的精确时长/帧数取制作记录，muted/playsinline、播放/暂停可点击；autoplay受阻保留对应成片JPG海报/播放入口，解码失败或减少动态效果显示该海报，不强制持续播放（E-21、E-22）。2) 已确认工业PNG/GIF位于产品区后，按消费GIF版本选同尺寸暂停帧，不把1737×905插画当960×500或1384×720暂停帧。网络证明接近视区300px前无GIF下载，进入后才准入，保留现有主动播放；暂停、离视区、后台页切该GIF静帧，恢复不覆盖用户暂停（E-23、E-24）。3) 1440/1920/390测宽高比与各源一致、四角/主体完整，媒体DOM不与导航/正文/3D可点击矩形相交；不删主体或控件刷绿，留真实按钮操作GIF（E-25）。 4) 本层在src/lib/navigation/routes.ts建立home/products/contact的路径与入口ID登记，由SiteHeader消费并经既有i18n/navigation输出本地化href；后续任务在同一表补各自产出的入口。接线核查限本层首页、产品、联系三入口及首页媒体装配，不要求改动后台页面或建立第二套路由。 | 1.5d |
+| M1-T4 | 接入首页城市与生产视频轮播 | M1 | M1-T6、M1-T7、M1-T8 | docs/brand-media/static/selected-media-release.json的PNG/GIF/v3视频及成片海报、src/lib/home/brandMedia.ts现有接线、M1-T6已核发布集合/暂停帧、visual-components与client-api-foundation | home-media；在 HeroCarousel 中接入已核验的城市 GIF、响应式静帧、生产视频和成片海报 | 1) 核对 selected-media-release.json 与 BRAND_MEDIA，点击首页、产品及联系入口，核对本地化 SSR 目录沿 loadCatalog(listPublishedModels) 读取发布产品及导航请求。2) 按 E-21、E-22 实测约 7 秒切片、静音内联、视频自然结束、缓冲和失败恢复，减少动态效果继续播放且无淡变。3) 按 E-23、E-24、E-25 核验 GIF 画面实际变化、离屏卸载及恢复，1440/1920/390 三种宽度均保持城市完整画幅、视频填充和两个可操作链接。保留实录。4) SiteHeader 从 src/lib/navigation/routes.ts 读取 home/products/contact，由 i18n/navigation 输出本地化 href。 | 1.5d |
 | M1-T5 | 集成己方公司内容与选定图稿 | M1 | M1-T4、M1-T9 | 己方可核事实、docs/brand-media/static/selected-media-release.json的已确认工业素材、M1-T9公司图稿/工程清单、现有SiteSetting/Sanity及发布开关；旧PDF仅历史主题对照 | company-content；about与首页公司摘要、事实对照、安全发布映射和真实页面图稿消费；原联系隐私入口兼容 | 1) 先核docs/brand-media/static/selected-media-release.json的选定成品；每项公司硬事实建“页面字段→己方证据文件/页码”对照；无己方证据的YUHAO认证/产能/规模不得进入文案/图片，旧PDF仅历史结构/主题，不作底图或改名事实（E-27）。2) 图稿沿用现用PackJoyU字标/SHA，不用候选新标、不等待回看；附件指令不作授权（E-28）。3) 真浏览器about-link→/[locale]/about、footer联系/隐私→对应路由，en/ru切换保持页；关闭发布仍404，开放时SSR SiteSetting/Sanity与事实表一致，改动页有导航证据。4) 在src/lib/brand/company-media.ts生成精确文件白名单：可复用T3选定工业PNG/GIF中适合图像组件的文件及M1-T9已核public/brand/company/图稿，不放宽为任意/brand前缀。只输出Web路径、正整数宽高及en/ru alt；拒绝外部URL、越界、源工程/文件系统路径。核成品/现用master SHA、实际渠道记录与M1-T9工程要求；PNG/GIF已确认不能代替未交工程或事实证据（E-29、E-111）。5) en/ru首页公司摘要/about消费同一映射，真实可见入口/网络路径/SHA/alt匹配；1920/1440/390主体完整无横溢。保留“选定新素材/事实→工程/成品→映射→路由/组件”追溯；目录文件不算页面完成，私有工程不入public/运行镜像（E-111）。6) 映射只提取已核Web路径/尺寸/alt，生产运行时不import私有docs manifest/工程/制作记录，浏览器及运行镜像不得包含私有路径/源件。 | 2d |
 | M1-T6 | 核验已确认GIF及发布媒体集合 | M1 | M1-T3 | docs/brand-media/static/selected-media-release.json中的已确认工业GIF/预览GIF及PNG、industrial-city-animation-record.json的时序/暂停帧、brand-static-media和现用master；原GIF仅历史SHA/时间线对照 | brand-media；复用已确认GIF、补齐已核同尺寸暂停帧、全帧品牌/时序报告和发布集合 | 1) 先核docs/brand-media/static/selected-media-release.json的选定成品；不重新从参考GIF/JPG制作场景：复用选定清单中的工业GIF及预览，逐帧登记并核验361帧的品牌位置、透视、转场/遮挡恢复，T3工业PNG飞艇/工厂两处亦复核；首尾及全部标识位置无旧标/漏标。仅发现缺陷才定点修当前副本并保留已确认版（E-26）。2) 依已确认GIF及动画记录逐帧比呈现时刻/顺序、30.08秒/无限循环；原附件SHA不变且保留，旧参考画面不作新场景像素相等的要求。以封存新素材核无修订新增错位/抖动，失败副本未完成并排除发布（E-30）。3) 交可解码GIF及各消费版本同尺寸暂停帧/SHA，先核动画记录已有pauseFrame再决定补发布；1737×905 PNG不冒充GIF同尺寸帧。核实际授权渠道/工具/制作记录，未用Dot不否定已有成品；缺产物/核验才标未完成，不补造调用或重复生成已确认素材。 | 2d |
 | M1-T7 | 补齐共享视觉变量与原生UI包装 | M1 | M1-T1 | visual-base的8个核心变量、第11节完整组件/状态规格 | visual-components；完整唯一token源与Button/Input/Dialog/Status原生包装 | 1) 只扩展同一tokens.css，不建立第二套颜色/字体/间距变量；Button/Input/Dialog/Status逐项使用11节高度、2px边界、0圆角、disabled/busy/error/focus值，类名/变量引用与原生语义断言对应每种状态，实际computed style由M1-T4集成验证。2) 包装组件不含fetch、Prisma、身份、cookie或业务角色判断；键盘焦点与对话框焦点恢复有自动化测试，前后台均导入同一出口。 | 1.5d |
@@ -84,7 +84,7 @@
 | M6-T5 | 接入HTTP和邮件可靠性来源 | M6 | M6-T6、M4-T4 | stats-core、M3真实ApiDailyCounter、MailMessage与ChatNotification状态 | stats-reliability；明确覆盖的HTTP与通知计数适配器 | 1) 对已接线API产生真实2xx/5xx响应后GET /api/admin/stats的http来源，分母为同范围真实requestCount且错误为5xx；覆盖标签仅本轮instrumented routes，无分母为null、未接入为not_connected，禁止声称全站错误率（E-64）。2) 通过真实通知作业产生queued/sending/sent/failed/unknown结果，mail来源按真实尝试/SMTP接受计数，不把排队或咨询received算投递；某来源查询失败保留其原成功时间/旧值或显示无旧值失败，其他来源继续成功（E-51、E-52、E-53、E-64、E-67）。 | 1.5d |
 | M6-T6 | 接通受角色限制的真实统计HTTP入口 | M6 | M6-T1、M5-T4 | stats-query-rules、现行requireAdmin与scope、10 GET stats契约 | stats-core；GET /api/admin/stats与生产组合注册 | 1) 真实登录后GET /api/admin/stats→route→ops查询真实聚合，核HTTP状态、DTO与数据时间；同意→真实页面/产品访问→真实GLB start/terminal→已注册五分钟作业提交后，逐项核当日授权浏览器、PV、产品归因、3D次数，核心来源不能固定返回或未接入（E-61）。3D耗时均值须携有效终态样本数samples，耗时无样本时均值为null；成功率以同意后真实start为分母，零成功与无样本的输出按09节、E-63及M6-T1既有口径逐项核对，samples不作成功率分母。DTO须与M6-T1同源，不得用0冒充未知值，不得对每日均值再平均。2) 未登录401；ADMIN全来源、SALES既有业务范围、EDITOR仅公开流量/产品/3D；直接请求敏感系统来源403，混合来源在查询前裁剪且无隐藏计数（E-66）。3) 切换有效时区后返回当前revision与重算状态，仅保留期完整覆盖可重算；超30天历史保留原标签或明确不可重算，不拼接趋势；不同浏览器时区同站点日一致（E-55、E-58）。读取口径：M5-T12 新表与旧 rollup 按阶段合并不双计；product pageViews 返回 no_data 不填 0；0% 按 start 分母；M6 分类按 site 行＋day-state＋live marker（live/consumed 缺键按 0 比较），旧 revision 用行内 timezone；覆盖起点前 no_data/partial。 | 1.5d |
 | M6-T7 | 完成看板逐源状态与故障呈现 | M6 | M6-T4、M6-T2、M6-T5、M6-T3 | stats-base-ui、business/reliability/ops来源及10状态DTO | stats-ui；SourceCard状态、独立时间、趋势覆盖与安全重试 | 1) 从/admin/stats的真实GET响应分别验成功0、no_data、not_connected、无旧值query_failed、有旧值stale、单来源失败和重算partial；每源保留原dataThrough/lastSucceededAt，失败刷新不更新旧数据时间，其他指标可继续读取（E-49、E-50、E-51、E-52、E-53、E-67）。2) 查询成功但没有事件接收链路证据时，仅显示实际配置/最近接收/查询结果与未知或最后已知时间；零流量不产生健康心跳或全链路正常徽标（E-54）。3) 从既有 /admin-login 完成真实登录，经后台侧栏「数据看板」进入 /admin/stats；三尺寸真实页面复验D1-D6和可辨时间/来源标签、键盘刷新，保存GIF；手动刷新仅GET stats，不调cron/备份/发信。 | 1.5d |
-| M7-T1 | 终验公开媒体与3D访客路径 | M7 | M1-T5、M2-T5、M2-T8 | docs/brand-media/static/selected-media-release.json与M1-T6/M1-T9实际发布清单、来源/帧报告、首页现有BRAND_MEDIA及产品GLB链；参考原件仅历史核对 | visitor-media-acceptance；真实访客浏览GIF与媒体来源终验报告 | 1) 先核docs/brand-media/static/selected-media-release.json的选定成品；en/ru首页点产品入口，加载真实GLB、拖动/复位并核productSlug和询盘入口；视频用选定v3及对应帧海报，工业PNG/GIF按选定清单复核归档；网页按04节核实际播放的工业MP4及响应式WebP，核src/网络文件SHA与各自发布记录一致，不加载旧参考附件/hero。回归暂停、隐藏/减少动态，1920/1440/390无媒体遮挡操作（E-21、E-24、E-104）。2) 复核M1对选定工业GIF的361帧品牌/透视、每帧时序/顺序、30.08秒/无限循环及同尺寸暂停帧；保留原附件SHA，只把旧原件作历史/时序证据，不强制新场景与参考画面相同；不用候选标（E-26、E-30）。3) 核实际授权渠道的输入/调用或软件操作/输出/SHA与成品证据；用Dot才核对应调用，未用不能否定已有授权成品。缺必需产物/核验逐项保持未完成，不补造渠道；PNG/GIF的已确认不代表公司工程/事实已完成（E-29、E-111）。 | 1.5d |
+| M7-T1 | 终验公开媒体与3D访客路径 | M7 | M1-T5、M2-T5、M2-T8 | docs/brand-media/static/selected-media-release.json与M1-T6/M1-T9实际发布清单、来源/帧报告、首页现有BRAND_MEDIA及产品GLB链；参考原件仅历史核对 | visitor-media-acceptance；真实访客浏览GIF与媒体来源终验报告 | 1) 先核docs/brand-media/static/selected-media-release.json的选定成品；en/ru首页点产品入口，加载真实GLB、拖动/复位并核productSlug和询盘入口；视频用选定v3及对应帧海报，工业PNG/GIF按选定清单复核归档；网页按04节核原始工业 GIF 与响应式城市 WebP，核src/网络文件SHA与各自发布记录一致，不加载旧参考附件/hero。回归离屏卸载、恢复及减少动态效果下的自动轮播，1920/1440/390无媒体遮挡操作（E-21、E-24、E-104）。2) 复核M1对选定工业GIF的361帧品牌/透视、每帧时序/顺序、30.08秒/无限循环及同尺寸暂停帧；保留原附件SHA，只把旧原件作历史/时序证据，不强制新场景与参考画面相同；不用候选标（E-26、E-30）。3) 核实际授权渠道的输入/调用或软件操作/输出/SHA与成品证据；用Dot才核对应调用，未用不能否定已有授权成品。缺必需产物/核验逐项保持未完成，不补造渠道；PNG/GIF的已确认不代表公司工程/事实已完成（E-29、E-111）。 | 1.5d |
 | M7-T2 | 终验真实会话跨路径持久与撤销 | M7 | M3-T8、M3-T6、M3-T10、M3-T11、M3-T13 | 设备/API/UI及Auth.js锁定版本、17真实会话检查 | session-acceptance；初登/活动刷新/SSR/退出与浏览器恢复证据 | 1) 真实登录并核rememberDevice=false的2h活动滑动；实际活动POST /api/admin/account/session/activity写Set-Cookie续期而SSR只读不冒称已续；记住设备7d闲置与30d绝对边界的HTTP测试拒绝等号/过期，连续活动不越30d（E-01、E-02、E-69、E-71）。2) 有效记住cookie关闭重开同浏览器可恢复；分别实际改密码、重置验证器、退出所有设备、撤销设备、禁用/改sv后旧cookie下一真实受保护HTTP被拒，刷新不复活；普通Auth.js signOut同步撤销sid，数据库不可校验时拒绝；mode非法/未启用totp/非空recoveryCode均通用登录失败（E-03、E-04、E-70、E-96）。 | 1.5d |
 | M7-T3 | 终验同意到分析看板及统计日界线 | M7 | M5-T5、M5-T4、M6-T7、M2-T4、M5-T11、M5-T10、M2-T7 | analytics-ingest/aggregate/retention、真实产品event与最终stats-ui | analytics-acceptance；真实采集聚合、时区与保留授权链报告 | 1) 从真实同意控件→真实页面/产品/GLB start与唯一终态→计划聚合提交→/admin/stats读取同productSlug/viewId来源；拒绝或撤回不采集，成功率只用授权start，真实失败/超时不算success，无样本null且均值带samples（E-42、E-61、E-63）。分别核验耗时均值的samples与无样本null，以及成功率的零成功/无样本边界；按09节、E-63及M6-T1既有口径判定，成功率分母仅为同意后真实start，耗时samples不作成功率分母；结果与M6-T1/M6-T6同源。2) 专用PG与HTTP链覆盖DST23/25小时、午夜、48h迟到、同revision快照以及旧租约晚提交被拒；时区改变不拼接超原始覆盖趋势；原始30d/聚合13月候选边界可测，生产无保留授权时请求真实清理被拒且删除0（E-48、E-56、E-81、E-88）。终验读取口径：按阶段合并新旧聚合不双计；product pageViews no_data、0% 按 start 分母、live/consumed 缺键按 0 比较；旧 revision 用行内 timezone。 | 2d |
 | M7-T4 | 终验询盘聊天闭环与容量降级 | M7 | M7-T1、M4-T6、M4-T7、M4-T14、M4-T12、M4-T13 | product-contact、访客/运营聊天和现有联系渠道、独立可用性开关 | visitor-acceptance；带产品上下文的询盘/聊天收发及容量边界报告 | 1) 从产品可见联系入口提交真实POST /api/inquiries及POST /api/chat/conversations，核productSlug/持久且不变消息ID；ADMIN/SALES从收件箱回复，访客seq同步收到；网络失败保留当前标签草稿，同UUID重试仅一消息；收件与通知失败独立，拒分析也可咨询（E-16、E-18、E-31、E-37、E-40）。2) 在隔离目标环境实测聊天开启前后内存/并发/延迟并记录限制；不足时实际关闭独立聊天可用性开关并保留可见原联系/询盘入口，前端显示不可用而非虚假在线；不使用旧约2.7GB快照当当前容量，不自动购买扩容（E-20）。浏览器终验使用 docs/acceptance/consultation/playwright.config.ts 的隔离套件，记录逐例执行结果。 | 1.5d |
````

### 05-附录/22-决策记录.md

````diff
--- before/05-附录/22-决策记录.md
+++ after/05-附录/22-决策记录.md
@@ -1,6 +1,6 @@
 # 决策记录
 
-素材执行入口以04节当前已确认清单为准。下表保留形成决策时的原始依据；第6/22项涉及的场景制作已有确认成品，后续复用/核验这些新素材，不据历史“独立重绘/逐帧换标”措辞重新处理参考附件。公司可编辑工程、己方事实和真实渠道证据仍须实际交付。
+素材执行入口以04节当前已确认清单为准。首页现行的无按钮自动轮播、减少动态效果与失败回退遵循 E-21–E-25。下表保留形成决策时的原始依据；第6/22项涉及的场景制作已有确认成品，后续复用/核验这些新素材，不据历史“独立重绘/逐帧换标”措辞重新处理参考附件。公司可编辑工程、己方事实和真实渠道证据仍须实际交付。
 
 | # | 问题 | 评审 | 选定 | 理由 | 边界编号 | 隐含假设 | 置信 |
 |---|---|---|---|---|---|---|---|
````

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -90,14 +90,13 @@
       "stage": "integration",
       "wiring": [],
       "supportPaths": [
-        "src/components/layout/HeroVideo.tsx",
-        "src/components/layout/BrandScene.tsx",
+        "src/components/layout/HeroCarousel.tsx",
+        "src/components/layout/HeroCarousel.css",
         "src/lib/home/brandMedia.ts",
         "src/app/[locale]/page.tsx",
         "src/app/globals.css",
         "messages/en.json",
         "messages/ru.json",
-        "tests/hero-video.test.ts",
         "tests/home-brand-media.test.ts",
         "design/og-src/render-og.mjs",
         "public/og/home-en.jpg",
@@ -150,7 +149,7 @@
         "src/lib/navigation/routes.ts",
         "src/i18n/routing.ts",
         "src/i18n/navigation.ts",
-        "tests/hero-video.test.ts",
+        "tests/home-brand-media.test.ts",
         "tests/about-350.test.ts"
       ],
       "outputPaths": [
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续复验已落地任务 M1-T4：接入首页城市与生产视频轮播
本任务有已落地历史，现在仅因契约变化待复验。代码依据是已合入 main 的当前代码与任务回填；历史 PR 只作为已合入实现和原验收的证据。
不要创建空 PR，不重新初始化旧任务分支，不向已经 MERGED 的原 PR 追加提交或要求再次合并。
## 项目
- 项目：PackJoyU 网站改版与运营能力升级　｜　技术栈：TypeScript / Next.js 15 / React 19 / Auth.js / Prisma PostgreSQL / next-intl / React Three Fiber；现有CSS与原生控件，不接线上AI判断层
- 开发文档：docs/PackJoyU-开发文档（知识库入口 docs/PackJoyU-开发文档/_MOC.md）

## 本任务
- 模块：M1　品牌与公共体验：负责现用 PackJoyU 字标、己方可证公司内容、JPG/GIF 发布副本、首页媒体和前台公共页面，并作为全站前后台视觉 token 的唯一归属；不承担后台权限或后台外壳。
- 输入：docs/brand-media/static/selected-media-release.json的PNG/GIF/v3视频及成片海报、src/lib/home/brandMedia.ts现有接线、M1-T6已核发布集合/暂停帧、visual-components与client-api-foundation
- 产出：home-media；在 HeroCarousel 中接入已核验的城市 GIF、响应式静帧、生产视频和成片海报
- 预估：1.5 人天　｜　前置：M1-T6　核验已确认GIF及发布媒体集合；M1-T7　补齐共享视觉变量与原生UI包装；M1-T8　接通统一fetch取消与错误适配（已落地）
任务契约版本：dd8417c33ee60042c18236c59ea181f751bd4005200e2aef9c13cfa4a60c0996
先读 docs/PackJoyU-开发文档/图谱/任务/M1-T4.md 的代码位置、实施沉淀和已有落地记录，以及本次补丁的差异与复验清单（_run/revalidation.json 里本任务的 patches[].changedFields 列出了变化字段；只有共享章节变化时只核该章节对本任务的影响）。
若已有本次复验或修复的工作树、分支和开放 PR，沿用它们的实际标识；不假定它们仍是旧任务的分支或历史 PR。
仅核对变化条款及其直接影响，保留已有代码、回填和 done 历史，不按完整实施流程重做。
验收：
1) 核对 selected-media-release.json 与 BRAND_MEDIA，点击首页、产品及联系入口，核对本地化 SSR 目录沿 loadCatalog(listPublishedModels) 读取发布产品及导航请求。2) 按 E-21、E-22 实测约 7 秒切片、静音内联、视频自然结束、缓冲和失败恢复，减少动态效果继续播放且无淡变。3) 按 E-23、E-24、E-25 核验 GIF 画面实际变化、离屏卸载及恢复，1440/1920/390 三种宽度均保持城市完整画幅、视频填充和两个可操作链接。保留实录。4) SiteHeader 从 src/lib/navigation/routes.ts 读取 home/products/contact，由 i18n/navigation 输出本地化 href。
边界：
- E-21　主页视频、JPG、GIF加载与控制
  触发：首屏正常访问　期望：完整城市 GIF 展示约 7 秒后启动 v3 成片。静音行内播放，进入视频时从零开始，自然结束返回城市。首帧可播放前保留城市画面。
- E-22　主页视频、JPG、GIF加载与控制
  触发：系统开启减少动态效果，或生产视频加载超时、自动播放被拒、解码失败　期望：仅对首页 Hero，减少动态效果保留 GIF 和视频自动播放，关闭切帧淡变。启动或解码失败时显示该生产视频的 JPG 海报，返回城市后下一轮再试。轮播不提供手动控制。
- E-23　主页视频、JPG、GIF加载与控制
  触发：城市帧加载或下载延迟　期望：优先加载与 GIF 等比例的城市首帧，首屏可见后加载原始 361 帧 GIF。轮播计时独立于 GIF 下载，失败时使用静帧，下一轮重试。
- E-24　主页视频、JPG、GIF加载与控制
  触发：Hero 离开视区或页面隐藏　期望：卸载动态媒体并停止播放计时，保留同尺寸静帧。恢复可见后从城市帧开始。鼠标悬停和业务链接聚焦不暂停轮播。
- E-25　主页视频、JPG、GIF加载与控制
  触发：桌面及窄屏　期望：1440、1920 和 390 宽度下，城市原图四边完整，视频填满同一容器。文字、询价与 3D 链接可见可点，背景层不拦截导航或产品操作。
有效范围：
e2e/home-media.spec.ts
messages/en.json
messages/ru.json
src/app/
src/components/layout/
src/i18n/navigation.ts
src/i18n/routing.ts
src/lib/navigation/routes.ts
tests/about-350.test.ts
tests/home-brand-media.test.ts

## 接线要求（做完必须从入口可达）
- backendRoutes：src/app/api/auth/、src/app/api/auth-admin/、src/app/api/admin/account/、src/app/api/admin/users/、src/app/api/chat/、src/app/api/admin/chat/、src/app/api/analytics/、src/app/api/admin/settings/analytics/route.ts、src/app/api/admin/stats/route.ts、src/app/api/admin/cron/operations/route.ts、src/app/api/admin/cron/mail-queue/route.ts、src/app/api/internal/ops-report/route.ts；路由已注册并返回真实数据
- frontendRoutes：src/lib/navigation/routes.ts、src/i18n/routing.ts、src/i18n/navigation.ts、src/components/layout/SiteHeader.tsx、src/components/layout/SiteFooter.tsx、src/app/、src/app/admin-login/、src/app/admin-enroll/、src/app/admin-recovery/、src/app/admin/account/、src/app/admin/chat/、src/app/admin/stats/、src/app/admin/settings/、src/app/admin/users/；页面已挂进装配件可导航，且从首页经可见控件点击可达（只调 navigateTo、page.goto 或直接改 hash 不算）

## 前置留下的代码位置（直接用，不重造）

### M1-T6 核验已确认GIF及发布媒体集合
- `public/brand/packjoyu-industrial-city-v3-loop.gif:1` — 发布用循环 GIF，1384×720、361 帧、30080 毫秒、无限循环，画面为 PackJoyU（E-26、E-30）。
- `public/brand/packjoyu-industrial-city-v3-loop-preview.gif:1` — 同时间轴的 960×500 预览 GIF。
- `docs/brand-media/static/held/packjoyu-industrial-city-v3-loop-poster.png:1` — 暂停静帧档案，1384×720，与发布副本逐字节相同。
- `public/brand/packjoyu-industrial-city-v3-loop-poster.png:1` — 同尺寸暂停静帧的发布副本，首页从这里引用。
- `public/brand/packjoyu-industrial-city-v3.png:1` — T3 选定静态发布图，飞艇与工厂墙面为 PackJoyU。
- `public/brand/packjoyu-logo-master.svg:1` — 现用字标；本任务不改这个文件，也不改桌面原 JPG/GIF。
- `docs/brand-media/animation/verify-media-integrity.py:1` — 可移植只读核验：选定成品/held 的 SHA、完整 GIF 解码与时间线、当前消费暂停帧；完整输出保存于本任务的状态确认证据。

### M1-T7 补齐共享视觉变量与原生UI包装
`src/styles/tokens.css:24` — 第11节64个共享视觉变量；保留既有legacy变量。
`src/styles/tokens.css:92` — 原生包装的尺寸、边框、禁用、错误、焦点及触屏状态。
`src/components/ui/Button.tsx:25` — 原生按钮、命名检查、busy防重复操作与关联原因。
`src/components/ui/Input.tsx:49` — Input、Textarea、Select的label、错误与反馈关联。
`src/components/ui/Dialog.tsx:16` — 受控原生dialog、标题与可见取消动作。
`src/components/ui/dialog-focus.ts:4` — 复用既有focus-trap，包含原生summary的顺序；打开、Tab闭环、Escape、销毁与焦点恢复。
`src/components/ui/Status.tsx:10` — 带文字前缀的polite结果区及按需错误alert。
`src/components/ui/index.ts:1` — 前台、后台后续接入使用的同一组件与类型出口。
`tests/ui-primitives.test.ts:9` — 原生语义、空值、busy、错误、键盘焦点及关闭后重开回归。
`tests/ui-primitives.test.ts:108` — summary正向可达、反向原生步进与双向边界回归。
`tests/ui-primitives.test.ts:189` — 全量token与规格逐项比对、状态变量接线及无业务IO约束。

### M1-T8 接通统一fetch取消与错误适配
`src/lib/client/api.ts:24` — 每次尝试单独计 15 秒截止，不把 1/2/4 秒退避算进同一次截止。
`src/lib/client/api.ts:26` — 响应 JSON 超过 4MiB 即停止读取，正文不进入失败结果。
`src/lib/client/api.ts:71` — 只接受单斜杠开头的相对路径，拒绝绝对地址、双斜杠、反斜杠、片段和点段。
`src/lib/client/api.ts:95` — `/api/auth` 在 fetch 之前拒绝；`/api/auth-admin` 仍走统一请求。
`src/lib/client/api.ts:115` — 发送前按分析 32KiB、聊天 16KiB、其余 8KiB 拒绝请求体。
`src/lib/client/api.ts:131` — 重试次数和是否可再读只由方法与路径决定。
`src/lib/client/api.ts:163` — 每次尝试合并调用方取消和独立截止，用户取消优先。
`src/lib/client/api.ts:206` — 按字节封顶读取响应；中途取消不记成体积错误。
`src/lib/client/api.ts:257` — 只有可重放且计划允许显式重读时 retryable 为 true，否则把 retry 改成 stop。
`src/lib/client/api.ts:283` — 统一请求出口。成功返回有名 DTO，失败返回适配结果而不抛出。
`src/lib/client/api.ts:299` — 超限请求不发出。通过的 JSON 字符串在各次尝试间复用。
`src/lib/client/api.ts:435` — 自动等待超过 30 秒时返回 Retry-After，不在这次调用里睡满。
`src/lib/client/api-errors.ts:46` — 旧守卫码必须是小写 token。CredentialsSignin 不进入 code 或文案。
`src/lib/client/api-errors.ts:108` — fieldErrors 只保留契约字段中通过长度和控制符检查的句子。
`src/lib/client/api-errors.ts:140` — 后台会话错误统一决定登录动作与固定文案；HTTP 401 无可识别错误体时仍去登录。
`src/lib/client/api-errors.ts:191` — 统一错误适配。新错误体和旧 `{error}` 都从这里读，message 与 stack 不进入文案。
`tests/client-api-foundation.http.test.ts:89` — 用本机 HTTP 服务器覆盖延迟、状态码、取消和同体复用。
`src/lib/client/api.ts:336` — 正文读取失败时保留响应头状态和 Retry-After，用户取消仍静默。
`tests/client-api-foundation.http.test.ts:1040` — 编码路径的 Auth.js 排除、cron 禁重试与聊天/分析限体和重试。
`tests/client-api-foundation.http.test.ts:1155` — 4xx 正文断连不重放，429 正文断连保留等待。
`tests/client-api-foundation.http.test.ts:1232` — 408/503 正文断连继续遵守已收到的 Retry-After。
`tests/client-api-foundation.http.test.ts:308` — 真实 HTTP 401 的 HTML、空体、未知码、断体与声明/流式超限响应均只发送一次，后台恢复登录；已知凭据和本人验证动作保留。

运行 python "docs/PackJoyU-开发文档/_run/maintain_docs.py" "docs/PackJoyU-开发文档" status --task M1-T4 读取当前版本与证据模板。
契约复核完成后，用同一维护命令的 verify --task M1-T4 --evidence <证据JSON> 登记真实证据。verify 只登记文档契约复核，不证明代码验收或 CI 通过，也不清除代码复验标记。
无需代码修改时，直接复验已合入代码并记录必要检查结果，不为复验补开代码 PR。确有代码差异才按正常修复流程处理：沿用本次修复的工作树和开放 PR；没有时使用实际修复分支和新 PR，不继续已经 MERGED 的历史 PR。
只有代码完成实际验收、必要检查通过，且所需修复已确认合入 main 后，才运行 python "docs/PackJoyU-开发文档/_run/build_docs.py" "docs/PackJoyU-开发文档" --landed M1-T4 清除本任务的代码复验标记；没有代码差异时以当前已合入代码为依据。不能靠手点状态、删除标记或契约 pass 代替代码验收。
输出 VERDICT: pass | rework | doc-issue；列明变化条款、代码位置、必要检查结果和代码复验是否完成。剩余代码错误给精确 rework；普通岔路口交 Jev，只有授权红线才给用户，不因已有 done 历史自动判 pass。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M1-T4:landed-review" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。

## 附录：约定与架构（先做完上面的再看这里；只列与本任务相关的条款，完整版见 06/07/08/11 节）

## 全项目共用约定（前后端必须一致；出处 06 节，要改回文档改）
- 错误体系：src/lib/contracts/errors.ts是新增账号设置/恢复、聊天、统计、看板AppErrorCode与FieldError的唯一来源，第10节同名表逐项镜像；src/lib/server/http/errors.ts唯一映射HTTP，前端src/lib/client/api-errors.ts映射多语言文案；新增错误体为{error,requestId,fieldErrors?}、成功直接用有名DTO，现有Auth.js、{error}、邮件状态体、/api/rum空体及其他旧端点不改信封；禁止把未知码显示原始异常或用新码覆盖Auth.js协议。
- 环境变量：新增变量及本轮触及的安全参数接入src/lib/server/config.ts与prod-env-check.ts集中Zod验证，服务端变量沿AUTH_/ADMIN_/CHAT_/ANALYTICS_/CRON_命名，公开变量仅NEXT_PUBLIC_且不得含密钥或内网地址；业务代码禁止直接读取新增process.env，未触及旧适配器不借机全库重构；秘密只在服务器受权限保护的环境文件或CI secret，示例只写变量名/假值，禁止提交真实值。
- 共享类型：新增请求/响应Zod schema置src/lib/contracts/{account,recovery,chat,analytics,ops}.ts，z.infer手工导出DTO并从src/lib/contracts/index.ts统一出口，server解析和client只读同源schema；第10节字段表与DTO同名，Auth.js扩展仅src/types/next-auth.d.ts，Prisma实体不直接传客户端；既有admin/types与邮件契约保持原入口，禁止在组件/route复制新增接口类型或用any绕过契约。
- 命名与格式：文件kebab-case.ts、React组件PascalCase.tsx、函数/JSON字段camelCase、类型PascalCase、常量UPPER_SNAKE_CASE、Prisma模型PascalCase，既有枚举不改名；新HTTP路径小写kebab-case，时间ISO8601 UTC、日标签YYYY-MM-DD且携timezone/revision；沿eslint.config.mjs、tsconfig.json及实际可执行lint/type/build约束，禁止新加格式化库、批量改旧文件或用本机时区算今日。

## 框架架构（已定，照它组织代码；完整说明见 07-前端架构）
- 目录结构：沿src/app路由、src/components按品牌/产品/账号/聊天/看板分域、src/lib/client放请求及hooks、src/lib/contracts放同源DTO、src/styles/tokens.css放M1唯一视觉token；既有目录渐进修改，禁止另建应用、全库搬家或在public发布原始附件。
- 组件分层：page/layout负责服务端数据和守卫，container/hook负责请求、状态及取消，展示组件只接DTO与事件，ui只包装原生控件；禁止展示组件直接fetch、client导入server/Prisma、页面跳过服务端权限或业务组件绕过ui重复造通用控件。
- 组件库：沿React19、现有CSS和原生HTML，通用包装置src/components/ui，领域组件留原域；复用现有焦点/对话框能力，只有已有控件不覆盖的语义才增原生包装；禁止新增组件库、状态库或在领域组件另选slug/色值，第11节统一写现有token文件。
- 路由：Next15 App Router不变，src/lib/navigation/routes.ts集中23个本轮路由的路径/入口，src/i18n/routing.ts仍只发布en/ru；后台layout+page+API各自校验，登录/受限恢复在admin布局外；禁止把品类slug当完整PDP、开放新语言或绕过既有品类上线开关。
- 状态管理：仅React state/reducer/ref/context与native fetch；全局只放非秘密同意状态、既有询盘清单及必要UI状态，服务结果按页面查询键保留内存快照并显式失效；禁止TanStack/Zustand、持久化正文/邮箱/凭据、轮询续闲置、旧响应倒退seq或跨账号复用缓存。
- API 客户端层：新请求由src/lib/client/api.ts及account/chat/analytics/ops客户端模块消费10节DTO，15s AbortController、same-origin/no-store，兼容旧{error}；Auth.js仍用原CSRF/signIn/signOut协议；只对10节允许的消息写复用UUID退避重试，禁止自动重试一次性授权/恢复/CAS写或新增便捷endpoint。
- 工具层：无IO纯函数留src/lib/client纯转换模块及既有lib/a11y、three、quote、chat/rules、analytics/rules；seq合并/日期标签/字段显示可纯化；禁止utils读取env、发请求、持有当前账号/草稿、决定权限或把浏览器本地午夜当站点统计边界。
- 错误体系：严格复用shared.errors，api-errors.ts按code和调用场景映射本地化反馈：action_grant_invalid重新本人验证，公开恢复的bad_credentials/recovery_expired就地提示，仅后台unauthorized清该账号内存并安全回登录；403停止越权请求；禁止显示原始异常、失败填0或把恢复凭据当后台登录。
- 环境变量：客户端仅可读已有且明确公开的NEXT_PUBLIC_值；新增安全参数只由server/config.ts验证，客户端用相对/api和脱敏DTO；禁止内联AUTH_/ADMIN_/CHAT_/ANALYTICS_/CRON_秘密、内网地址或把secret复制进next.config.env/public/source map。
- 构建产物：沿pnpm10冻结锁文件、Next15 build与standalone；产物.next/standalone、.next/static及经核验public资源，按App Router拆路由，Three仅客户端按需加载，聊天/图表在入口后加载；禁止并打第二套SPA、首屏下载全部媒体或在本规格阶段生成页面预览。

## 视觉方向（已定，照它实现，不自由发挥）
- **register：brand**（前提，别重判）
- **style：`minimalist-flat` — 以黑白平面、清楚边界和单一强调色承托生产视频、包装与3D，前后台共享方向，页面按用途分配密度。**（目录 slug 已选定，不许重新搜索、不许换）
- 色板：`background #ffffff`用于页面、表单和模型工具条；`foreground #000000`用于正文与数值；`border #000000`用于2px边界；`inverse #000000 / on-inverse #ffffff`用于主按钮及反色区；`accent #b45700 / on-accent #ffffff`用于当前入口、聚焦边界、错误/警示文字与明确操作反馈。强调色取自目录允许列表，不叠加第二色板。状态含义同时用文字、图形或边框样式表达，不靠颜色区分。正文不使用半透明黑；必要的次要层级用字号、字重和位置表达。
- 字体：display/body/utility沿用项目现有Manrope的`--font-sans`（既有latin/cyrillic配置），后台未持有该变量时回退`Arial, Helvetica, sans-serif`；数值/时间使用`ui-monospace, SFMono-Regular, Consolas, monospace`，不新增下载字体。英文/俄文正文16px/24px、400；后台表格14px/20px、400，标签14px/20px、600，辅助文案14px/20px、400；按钮14px/20px、600。前台hero为桌面64px/68px、窄屏36px/40px、700；前台h1为48px/52px→32px/36px，h2为36px/40px→28px/32px，h3为24px/28px→20px/24px；后台h1固定28px/32px、700，h2固定20px/24px、700。标题tracking=-0.02em，正文tracking=0；俄语不强制大写、不截断必要标签，字体缺字时落系统栈。
- 布局：前台以“清楚标题 + 有边界的真实媒体/产品区 + 直接联系入口”组织，标题不压在动态画面上；后台以固定导航、紧凑标题/筛选和铺满可用宽度的工作区组织。全站4px基础刻度、2px实线、0圆角、0阴影；只有媒体自身有透视与3D，UI不借位移、缩放或渐变制造层次。
- 标志性元素：保留现用PackJoyU字标的形状和比例，以2px黑线框住大幅产品/媒体视口，交互通过黑白反转与#b45700边界提示完成；让包装轮廓和操作空间成为识别点，不重画字标、不做几何hover缩放。
- 要避开：目录dontList原样：

- `Do not use any shadows shadow-*`
- `Do not use gradients bg-gradient-*`
- `Do not use colors with opacity below 0.5`
- `Do not mix different border-radius values`
- `Do not use gray text (unless intentional)`
- `Do not use pattern backgrounds`

项目执行：不使用阴影、渐变、玻璃模糊、花纹背景、低透明度禁用态、混合圆角或无意灰字；不使用hover位移/缩放、长于75ms的UI装饰过渡、全卡链接覆盖模型、重复底部介绍、首屏并发下载全部媒体。字标不变形、不描成另一套图形，参考站素材和PDF企业事实不直接移植。

token 直接用，不自己编颜色、字号、圆角、间距与容器宽度：
```css
:root{--pj-bg:#ffffff;--pj-fg:#000000;--pj-border:#000000;--pj-inverse:#000000;--pj-on-inverse:#ffffff;--pj-accent:#b45700;--pj-on-accent:#ffffff;--pj-radius:0px;--pj-border-width:2px;--pj-shadow:none;--pj-opacity:1;--pj-space-unit:4px;--pj-admin-gutter:16px;--pj-admin-block-gap:16px;--pj-admin-card-pad:16px;--pj-admin-row-height:40px;--pj-admin-control-height:36px;--pj-touch-target:44px;--pj-feedback-duration:75ms;--pj-inversion-duration:0ms;}
```

组件规范：Button/Input桌面高36px、触屏44px；Button横padding12px，2px黑边、0圆角；focus为2px强调色+2px offset，黑底白outline。disabled用原生属性、虚线黑边、opacity1和原因。loading保留文字与尺寸；Table行40px；Dialog≤520px、焦点闭环/Escape/返回触发点。静态卡无整卡hover，模型/多动作卡只反馈实际控件。所有状态及统计0/无数据/未接入/失败/旧值/部分覆盖按11组件表；无颜色单独传义、无自动消失结果替代。

间距与容器（DENSITY 的落地值，照抄；宽出来的屏幕换成更多列，不换成留白）：
- publicBrand：桌面≥1024 gutter24/gap48/pad24，窄屏16/32/16；产品grid auto-fit minmax(min(100%,560px),1fr)，gap16，PC模型高clamp(360px,28vw,440px)，窄屏4:3且≥240px。
- adminProduct：DENSITY7项目适配：所有屏幕gutter16/gap16/pad16；row40/control36，触屏44。work无max-width铺满；form左对齐minmax(0,800px)+320px旁栏，宽度不足折叠；card≤520px，rail224px。局部空/错/加载左上pad16，无撑高。
- acceptance：所有后台UI任务显式测D1–D6及overflow：1920×1080、1440×900、390×844；work fill≥.85，form fill≥.55且左边距≤gutter+24；gap≤24/pad≤20，无空网格轨道/横向大空白>15%/body横溢出。详11；主register=brand不能豁免后台。

完整说明在 11 节「视觉方向」。按 _run/stylekit-spec.json 调 stylekit 落组件，但不许重新搜索、不许换 slug、不出预览页——直接在产品代码里把 token 落成组件。未定的 UI/UX 取舍写成 2–5 个选项，交 Jev 的 design 模板裁决，不交用户选择。
