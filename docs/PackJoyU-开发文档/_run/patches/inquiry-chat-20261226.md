# 文档补丁 inquiry-chat-20261226

任务：M4-T14
原分支：task/INQUIRY-CHAT
原 PR：None
依据：访客咨询直接进入人工聊天，原后台询盘入口提供会话列表、回复及历史询盘。同步 3.11.3 的入口声明和验收。

## 差异与复验范围

- M1-T1：sectionRefs、sections、sourceVersion
- M1-T2：sectionRefs、sections、sourceVersion
- M1-T3：sectionRefs、sections、sourceVersion
- M1-T4：sectionRefs、sections、sourceVersion
- M1-T5：sectionRefs、sections、sourceVersion
- M1-T6：sectionRefs、sections、sourceVersion
- M1-T7：sectionRefs、sections、sourceVersion
- M1-T8：sectionRefs、sections、sourceVersion
- M1-T9：sectionRefs、sections、sourceVersion
- M2-T1：sectionRefs、sections、sourceVersion
- M2-T2：sectionRefs、sections、sourceVersion
- M2-T3：sectionRefs、sections、sourceVersion
- M2-T4：sectionRefs、sections、sourceVersion
- M2-T5：definition、effectivePaths、sectionRefs、sections、sourceVersion、task
- M2-T6：sectionRefs、sections、sourceVersion
- M2-T7：sectionRefs、sections、sourceVersion
- M2-T8：sectionRefs、sections、sourceVersion
- M3-T1：sectionRefs、sections、sourceVersion
- M3-T10：sectionRefs、sections、sourceVersion
- M3-T11：sectionRefs、sections、sourceVersion
- M3-T12：sectionRefs、sections、sourceVersion
- M3-T13：sectionRefs、sections、sourceVersion
- M3-T14：sectionRefs、sections、sourceVersion
- M3-T15：sectionRefs、sections、sourceVersion
- M3-T16：sectionRefs、sections、sourceVersion
- M3-T17：sectionRefs、sections、sourceVersion
- M3-T18：sectionRefs、sections、sourceVersion
- M3-T19：sectionRefs、sections、sourceVersion
- M3-T2：sectionRefs、sections、sourceVersion
- M3-T20：sectionRefs、sections、sourceVersion
- M3-T21：definition、effectivePaths、sectionRefs、sections、sourceVersion、task
- M3-T22：sectionRefs、sections、sourceVersion
- M3-T23：sectionRefs、sections、sourceVersion
- M3-T24：sectionRefs、sections、sourceVersion
- M3-T25：sectionRefs、sections、sourceVersion
- M3-T3：sectionRefs、sections、sourceVersion
- M3-T4：sectionRefs、sections、sourceVersion
- M3-T5：sectionRefs、sections、sourceVersion
- M3-T6：sectionRefs、sections、sourceVersion
- M3-T7：sectionRefs、sections、sourceVersion
- M3-T8：sectionRefs、sections、sourceVersion
- M3-T9：sectionRefs、sections、sourceVersion
- M4-T1：sectionRefs、sections、sourceVersion
- M4-T10：sectionRefs、sections、sourceVersion
- M4-T11：sectionRefs、sections、sourceVersion
- M4-T12：sectionRefs、sections、sourceVersion
- M4-T13：sectionRefs、sections、sourceVersion
- M4-T14：definition、effectivePaths、sectionRefs、sections、sourceVersion、task
- M4-T15：sectionRefs、sections、sourceVersion、task
- M4-T2：sectionRefs、sections、sourceVersion
- M4-T3：sectionRefs、sections、sourceVersion
- M4-T4：sectionRefs、sections、sourceVersion
- M4-T5：definition、effectivePaths、sectionRefs、sections、sourceVersion、task
- M4-T6：definition、effectivePaths、sectionRefs、sections、sourceVersion、task
- M4-T7：sectionRefs、sections、sourceVersion
- M4-T8：sectionRefs、sections、sourceVersion
- M4-T9：sectionRefs、sections、sourceVersion
- M5-T1：sectionRefs、sections、sourceVersion
- M5-T10：sectionRefs、sections、sourceVersion
- M5-T11：sectionRefs、sections、sourceVersion
- M5-T12：sectionRefs、sections、sourceVersion
- M5-T2：sectionRefs、sections、sourceVersion
- M5-T3：sectionRefs、sections、sourceVersion
- M5-T4：sectionRefs、sections、sourceVersion
- M5-T5：sectionRefs、sections、sourceVersion
- M5-T6：sectionRefs、sections、sourceVersion
- M5-T7：sectionRefs、sections、sourceVersion
- M5-T8：sectionRefs、sections、sourceVersion
- M5-T9：sectionRefs、sections、sourceVersion
- M6-T1：sectionRefs、sections、sourceVersion
- M6-T2：sectionRefs、sections、sourceVersion
- M6-T3：sectionRefs、sections、sourceVersion
- M6-T4：sectionRefs、sections、sourceVersion
- M6-T5：sectionRefs、sections、sourceVersion
- M6-T6：sectionRefs、sections、sourceVersion
- M6-T7：sectionRefs、sections、sourceVersion
- M7-T1：sectionRefs、sections、sourceVersion
- M7-T10：sectionRefs、sections、sourceVersion
- M7-T2：sectionRefs、sections、sourceVersion
- M7-T3：sectionRefs、sections、sourceVersion
- M7-T4：sectionRefs、sections、sourceVersion
- M7-T5：sectionRefs、sections、sourceVersion
- M7-T6：sectionRefs、sections、sourceVersion
- M7-T7：sectionRefs、sections、sourceVersion
- M7-T8：sectionRefs、sections、sourceVersion
- M7-T9：sectionRefs、sections、sourceVersion

### 00-概览/01-概述与目标.md

````diff
--- before/00-概览/01-概述与目标.md
+++ after/00-概览/01-概述与目标.md
@@ -1,6 +1,6 @@
 # 概述与目标

-PackJoyU（保乐优）是面向海外客户的包装产品展示与询盘网站。本次升级让访客更直观地看产品、操作 3D、了解公司并联系人工客服，同时让运营人员能稳定登录后台、管理咨询和查看真实访问数据。它沿用现有项目，成果以可审阅的代码、真实浏览器验证和可追溯素材交付。
+PackJoyU（保乐优）是面向海外客户的包装产品展示与在线咨询网站。本次升级让访客更直观地看产品、操作 3D、了解公司并联系人工客服，同时让运营人员能稳定登录后台、管理咨询和查看真实访问数据。它沿用现有项目，成果以可审阅的代码、真实浏览器验证和可追溯素材交付。

 ## 使用者与当前基线

@@ -16,7 +16,7 @@
 4. **重做后台登录与后台界面。** 增加个人信息页、记住设备策略和无密码验证器登录开关。本人校验绑定后可将“账号 + 验证器码”设为默认方式，日常无需密码、无需恢复码；未绑定账号不批量强开。普通退出、退出全部设备、改密、重置验证器和禁用账号都要按各自范围撤销会话。后台登录页与内部页面采用一致的视觉规范；具体风格在 S3 以 token 和组件规格交付。
 5. **保留独立账号恢复。** 采纳 C-03、C-04，完成绑定、开关切换和丢失验证器后的恢复。恢复会话只能重新绑定，经新码验证后才能取得后台权限；一次性凭据原子核销。无恢复码时须由重新验证的另一管理员授权；单管理员场景使用服务器所有者具有操作系统管理权限的本地审计恢复途径，不允许匿名邮件重置或日常手工改库。
 6. **建成业务和运维数据看板。** 采纳 C-05、C-06，核心必须包含真实采集、去重、聚合、查询到页面展示的授权访客、PV、产品归因、3D 查看与加载结果。补充询盘/聊天发起、接口错误、邮件通知失败，以及有真实来源的存储和备份状态。数据卡分别说明统计口径、数据时间和零值、无数据、未接入、查询失败、旧值。不能用演示数字完成验收。
-7. **用第一方人工聊天替代原工具。** 采纳 C-01、C-02，在现有 Next.js/PostgreSQL 中提供访客会话、ADMIN/SALES 收件箱、人工回复、未读及离线留言。消息成功保存才显示已接收；通知失败不丢咨询，网络重试不重复收件。访客可主动留邮箱，未发送草稿仅保存在当前标签页内存。必要聊天会话与分析同意分别处理。
+7. **打开咨询入口即可与客服对话。** 英俄访客从首页、产品页或悬浮按钮进入聊天，输入消息即可发送。ADMIN 和 SALES 从后台「在线客服」选择客户并在线回复。原询盘页 `/admin/inquiries` 承载会话列表和回复窗口。「历史询盘」保留原始记录与邮件往来，详细报价表单作为备用联系渠道。消息成功保存才显示已接收；通知失败不丢咨询，网络重试不重复收件。访客可主动留邮箱，未发送草稿仅保存在当前标签页内存。必要聊天会话与分析同意分别处理。
 8. **复用已确认品牌素材。** 以selected-media-release.json的工业PNG/GIF、v3视频与真实帧海报为当前素材，沿用现用PackJoyU字标；后续核验、集成和补缺工程，不从旧参考附件重做已确认场景。原件/SHA保留，GIF核361帧与30.08秒循环，实际授权渠道留证，未用Dot不否定已有成果。公司内容只用己方可证事实，PDF仅历史组织/产品主题，认证/产能等不得改名使用。

 ## 统计口径与完成定义
````

### 02-设计/07-前端架构.md

````diff
--- before/02-设计/07-前端架构.md
+++ after/02-设计/07-前端架构.md
@@ -77,19 +77,19 @@
 | /[locale]/about | src/app/[locale]/about/page.tsx，既有 | 己方可证事实与品牌素材；沿现有发布/内容完整度开关 |
 | /[locale]/products | src/app/[locale]/products/page.tsx，既有 | 现有产品列表、扩大卡片、模型操作与产品上下文；访客 |
 | /[locale]/products/[slug] | src/app/[locale]/products/[slug]/page.tsx，既有 | 保留条件上线的品类壳与返回3D目录入口；不是完整单产品PDP |
-| /[locale]/contact | src/app/[locale]/contact/page.tsx，既有 | 既有询盘、第一方人工聊天/离线留言入口；访客 |
+| /[locale]/contact | src/app/[locale]/contact/page.tsx，既有 | 默认打开聊天，访客可展开邮件报价表单 |
 | /[locale]/privacy | src/app/[locale]/privacy/page.tsx，既有 | 仅同步第一方聊天、必要cookie、分析同意和期限说明；不改既有noindex完整度规则 |
 | /admin-login | src/app/admin-login/page.tsx，新增 | Auth.js自定义登录UI，未登录可见；不继承受保护admin布局 |
 | /admin-enroll | src/app/admin-enroll/page.tsx，既有 | 首次绑定向导，与登录/后台统一token；需有效既有绑定凭据 |
 | /admin-recovery | src/app/admin-recovery/page.tsx，新增 | 独立恢复/受限重绑同页步骤；不授后台权限 |
 | /admin/account | src/app/admin/account/page.tsx，新增 | 本人信息、登录方式、改密/验证器安全设置；全部后台角色 |
 | /admin/account/devices | src/app/admin/account/devices/page.tsx，新增 | 本人设备列表、撤销、退出全部设备；全部后台角色 |
-| /admin/chat | src/app/admin/chat/page.tsx，新增 | 收件箱快照、未读、筛选；ADMIN/SALES |
+| /admin/chat | src/app/admin/chat/page.tsx，兼容 | 与在线客服共用 ChatWorkspace，ADMIN/SALES 可用 |
 | /admin/chat/[id] | src/app/admin/chat/[id]/page.tsx，新增 | 已获权限的会话正文、回复、已读、关闭；ADMIN/SALES |
 | /admin/stats | src/app/admin/stats/page.tsx，新增 | 业务聚合与ADMIN运维分区；ADMIN全部、SALES业务、EDITOR公开流量/3D |
 | /admin/settings | src/app/admin/settings/page.tsx，既有扩展 | 新增section=analytics时区分区，about/org原流程保留；ADMIN |
 | /admin/users | src/app/admin/users/page.tsx，既有接缝 | 目标账号受验证恢复授权，替换旧直接重置旁路；ADMIN且不能自授权 |
-| /admin/inquiries | src/app/admin/inquiries/page.tsx，既有 | 询盘列表/筛选/分页/匿名化标签视觉；ADMIN/SALES，原服务端scope不变 |
+| /admin/inquiries | src/app/admin/inquiries/page.tsx，既有 | 在线客服、会话回复与历史询盘，ADMIN/SALES 可用 |
 | /admin/inquiries/[id] | src/app/admin/inquiries/[id]/page.tsx，既有 | 详情/状态/分配/笔记/历史/邮件往来视觉；ADMIN或获原scope授权SALES；匿名化限制不变 |
 | /admin/models | src/app/admin/models/page.tsx，既有redirect | 保留重定向/admin/models/new；不新建模型列表，目标页当前角色守卫继续生效 |
 | /admin/models/new | src/app/admin/models/new/page.tsx，既有 | 模型上传/检查/预览/发布确认视觉；ADMIN/EDITOR；原大小与READY限制不变 |
@@ -107,19 +107,19 @@
 | /[locale]/about | 主页AboutHomeBlock的“关于我们”、SiteHeader同名链接 | 当前语言已发布且about开关/内容有效才显示 | SSR读取现有site-settings内容；条件失效按原404，不能回填PDF厂商事实 |
 | /[locale]/products | 首页“查看产品”/产品分类入口、SiteHeader“Products” | 访客 | 目录SSR、卡片海报先出；可见/主动操作后加载3D，分类锚点与询盘操作不争抢拖动 |
 | /[locale]/products/[slug] | 产品列表实际卡片的“了解此品类”链接 | 仅该卡已有landing且categoryPagesLive与发布品类有效 | 到真实品类slug壳；可点“3D Products”返回目录对应品类；无效保持404，不生成新PDP |
-| /[locale]/contact | 主页/公共导航“Request a quote”、产品卡“加入询盘”后清单“发送询盘” | 访客；产品上下文仅已发布slug | 打开既有InquiryWizard；原POST /api/inquiries保持；点“联系人工”才POST /api/chat/session，发送才创建会话 |
+| /[locale]/contact | 首页或导航 Chat with us / Написать в чат、产品卡、询价清单 | 访客，product 仅接受已发布 slug，from=quote 优先 | 直接显示可编辑的聊天窗口。首发先建立必要会话再提交消息。email=1 或聊天停用时展开原报价表单，表单仍走 POST /api/inquiries |
 | /[locale]/privacy | SiteFooter及Cookie设置面板的“Privacy policy” | 所有访客；拒绝分析仍可进入 | 读取现有本地化隐私文本，第一方必要聊天与分析同意分列；无分析采集副作用 |
 | /admin-login | SiteFooter“管理员登录”；后台壳“退出登录”后同页“重新登录” | 未登录；退出控件对全部后台角色 | 打开独立登录UI；提交仍走Auth.js Credentials/CSRF；通用失败，不查询账号存在/登录方式；成功回安全站内路径 |
 | /admin-enroll | 登录页“首次绑定验证器” | 拿到管理员/服务器所有者签发的现有首次绑定令牌者 | 显示绑定表单，可粘贴既有token至内存字段；依次POST既有enroll/confirm；历史fragment导入后立刻清URL；无有效token不能启用 |
 | /admin-recovery | 登录页“无法使用验证器”；个人信息“更换验证器”完成本人验证后“继续重绑” | 未登录持恢复码/permit；或本人持SELF_REAUTH受限cookie | start→受限cookie→enroll→confirm，均第10节接口；SELF_REAUTH跳过start直接用受限cookie；成功只一次显示新恢复码并回正常登录 |
 | /admin/account | 后台壳账号菜单“个人信息” | ADMIN/SALES/EDITOR | GET /api/admin/account；切换开关/改密/重绑先reauth，按purpose消费grant；普通无密码登录不因此增加密码字段 |
 | /admin/account/devices | 个人信息页“已登录设备” | ADMIN/SALES/EDITOR，仅本人 | GET devices游标页；点指定DeviceRow“退出此设备”先本人验证再revoke，退出全部同理；普通退出当前设备走Auth.js signOut及服务端撤销 |
-| /admin/chat | 后台壳“人工咨询”及未读徽标 | ADMIN/SALES；EDITOR不显示 | GET conversations快照；可见3秒轮询；筛选重置分页；通知失败不隐藏已收件会话 |
-| /admin/chat/[id] | 收件箱真实会话行“查看咨询” | 当前ADMIN/SALES且该行可读 | GET对应id的seq增量；实际可见消息后POST read；回复复用clientMessageId，关闭用expectedVersion，未读与收件分离 |
+| /admin/chat | 旧收件箱书签和登录回跳 | ADMIN/SALES，EDITOR 不可见 | 共用会话列表和未读徽标，选中会话后进入 /admin/inquiries?conversation={id} |
+| /admin/chat/[id] | 既有消息通知链接或已保存的会话地址 | ADMIN/SALES 且该会话可读 | GET 增量读取同一会话。实际看到消息才提交 read，回复复用 clientMessageId，关闭检查 expectedVersion |
 | /admin/stats | 后台壳“数据看板”（解除原禁用占位） | ADMIN/SALES/EDITOR；运维分区仅ADMIN | GET stats按日期/产品/授权sources；ADMIN点“运维”仍查同一接口受限sources，逐源显示状态与数据时间；手动刷新不调用cron |
 | /admin/settings | 后台壳“站点设置”→分区“统计时区” | ADMIN | GET settings/analytics；显示当前version/timezone/recomputableFrom；提交PATCH带expectedVersion，冲突读取最新不自动覆盖 |
 | /admin/users | 后台壳“账号权限”→目标账号行“授权恢复” | ADMIN，目标不是自己；目标行当前可管理 | 当前密码+新TOTP获得RECOVERY_AUTHORIZE grant，POST recovery-authorizations一次展示permit；不直接重置对方因素或替其登录 |
-| /admin/inquiries | 已登录后台壳“询盘” | ADMIN/SALES | GET /api/admin/inquiries，用户筛选取GET /api/admin/users；保留q/date/status/assignee/page及原scope |
+| /admin/inquiries | 后台「在线客服」及未读徽标，另列「历史询盘」 | ADMIN/SALES，EDITOR 无入口且服务端拦截 | 无参数显示聊天收件箱，conversation 指定会话。view=history 或已有筛选链接显示原 InquiryList，沿用 GET /api/admin/inquiries、GET /api/admin/users 及原授权范围 |
 | /admin/inquiries/[id] | 原询盘列表中的实际编号链接/可键盘行 | ADMIN及原scope可见SALES；真实持久id | GET /api/admin/inquiries/[id]及history；状态/负责人PATCH同id，笔记POST notes；mail/config允许时沿既有GET/POST mail与status/retry |
 | /admin/models | 上传页“3D 模型”面包屑 | 可访问上传页的ADMIN/EDITOR | 点击后仍重定向/admin/models/new；无新模型列表请求 |
 | /admin/models/new | 后台壳“3D 模型”；或上述重定向目标 | ADMIN/EDITOR | 原POST /api/admin/models上传、GET/PATCH /api/admin/models/[id]，POST process/publish；本轮不引入新后台接口 |
@@ -135,7 +135,7 @@

 新后台page设`force-dynamic`、`enforceAdminPage`与服务端当前角色；后台导航只是体验层。`prefetch=false`用于新增敏感后台入口，不能预取本角色不可见的内容。公开目录与about保留既有SSR/60秒/tag失效，公开入口跟随真实可见性；动态模型/聊天不扩大整页Client Component边界。

-`GalleryScene`维持`next/dynamic`的客户端分包；海报/标题/询盘入口先SSR，Canvas只在产品相关路由且可见时按需挂载，PC视口内可直接按下操作。退出产品页释放监听/计时器/交互捕获，不把整个站点包引入Three。访客聊天窗口在主动点击入口后加载客户端包，后台聊天与看板按路由分包，关闭浮层/隐藏标签页暂停轮询；没有新增WebSocket/SSE。`/[locale]/s/[id]`仍是sourceMap确认的共享设计占位，本轮不接其定制设计预览或新增设计编辑功能。
+`GalleryScene`维持`next/dynamic`的客户端分包；海报/标题/询盘入口先SSR，Canvas只在产品相关路由且可见时按需挂载，PC视口内可直接按下操作。退出产品页释放监听/计时器/交互捕获，不把整个站点包引入Three。联系页首屏展示聊天编辑器，产品浮层在主动打开后加载。后台聊天与看板按路由分包。可见标签页收起聊天后保留未读提醒，隐藏标签页暂停轮询。`/[locale]/s/[id]`仍是sourceMap确认的共享设计占位，本轮不接其定制设计预览或新增设计编辑功能。

 产品输入由`ProductGallery`及同域`use-product-interaction.ts`统一持有，状态为未操作、加载、可操作、正在操作、回退；`GalleryScene/OrbitControls`只消费当前activeSlug和回调，不再各自依靠悬停计时争夺滚轮。PC悬停可显示提示，实际按下拖动或“操作3D”才进入操作，pointer capture只属于当前模型；操作时暂停自动旋转，拖动不触发卡片跳转/加入询盘。普通滚轮始终交给页面；Ctrl/Cmd+wheel仅在真实焦点归属某模型视口/命名工具条且指针命中同一模型视口/工具条时缩放该模型，用户点明确缩放控件仍可缩放；其他区域不拦截并保留浏览器默认行为，不使用整张卡片或缓存焦点代替准入判定，完整规则见[第12节](12-UX.md)；pointercancel、退出、Esc、失焦和卸载都释放捕获，触屏退出后恢复页面滚动。可见“完成/退出”“复位”及已有开盖/刀模按钮走同一状态机，键盘无需拖动也能查看与询盘；卡片名称/动作独立于Canvas点击区域，减去重复介绍不删除必要名称和操作。尺寸、触控阈值及反馈文案由第11/12节规定。分析事件从真实已发布条目的查看/模型发起及最终成功/失败回调产生，导航只记录page_view；品类slug不能未经映射就冒充单产品或GLB加载成功。

@@ -147,15 +147,15 @@
 |---|---|---|
 | 登录/本人验证/恢复 | 对应向导React state/ref；密码/TOTP/token/otpauth/恢复码/ActionGrant仅内存，成功、过期、pagehide和卸载清空 | 不放URL query、localStorage、sessionStorage、IndexedDB、日志、埋点；恢复码只一次显示，应用不自动写本地文件；旧首次绑定fragment只读一次立即替换URL；E-08、E-10–E-15、E-72–E-75 |
 | 后台身份 | server判定当前账号/角色；UI只持安全摘要和effectiveExpiresAt，401/登出/角色变化清本账号快照、表单及在途请求 | 不持sid/token副本，不用React context断言服务端权限，不用session.update修改role/sv/remembered；E-03、E-68–E-71 |
-| 询盘上下文 | 沿既有QuoteProvider及已发布slug，点击后进入InquiryWizard | 不扩为购物车结账；不把联系人、聊天正文或认证凭据塞询盘清单/分析；原行为未触及部分按sourceMap保留 |
+| 询盘上下文 | 沿用 QuoteProvider。单个已发布产品随首条消息传入，多个产品可由访客添加到消息。详细报价表单按原规格预填 | 不扩为购物车结账；不把联系人、聊天正文或认证凭据塞询盘清单/分析；原行为未触及部分按sourceMap保留 |
 | 产品与3D | ProductGallery持当前activeSlug、视图/加载/失败/用户暂停；每次真实查看生成viewId，对应终态只一次 | 一个区域拥有输入；拖动不触发卡片导航；退出/失焦释放capture及滚轮，失败留海报；不能把图片或FoldBox回退算真实GLB成功；E-25、E-46、E-63 |
-| 访客聊天 | 打开窗口后才session；conversationId是内存定位符，cookie是唯一凭据；草稿/body/email/幂等ID随标签页内存留存直到明确收件 | 消息失败不清草稿；不承诺刷新恢复，不写永久JS存储，不以相同邮箱恢复历史；E-18、E-37–E-40、E-85、E-89 |
+| 访客聊天 | 显式打开入口或首次发送才申请必要 cookie。联系页和全站悬浮窗用本地 `pj-chat-conversation` 定位上次会话，读取仍由 HttpOnly cookie 鉴权。切换产品时不向其他产品的会话追加 | 发送失败后，正文、邮箱和重试标识只保留在当前标签页内存。邮箱不能用于恢复历史；E-18、E-37–E-40、E-85、E-89 |
 | 消息同步 | 每会话reducer按id/seq去重；保存最后完整接收范围，hasMore立即补下一页；可见3s、隐藏暂停、1/2/4/8/16/30s退避、单在途 | 请求generation与conversationId一起核对；切线程中止旧请求并忽略旧响应；缺口取snapshot不跳seq；read只取当前实际可见完整消息最大seq；E-33–E-34、E-76–E-79 |
 | 收件箱/设备列表 | 各页按筛选键和服务端cursor持内存；列表翻页按id去重，整页快照刷新与消息seq分开；写成功重读当前快照 | 筛选变化清cursor；旧快照不能追加冒充增量；新消息到来不得把尚未展示消息标read；E-34、E-77 |
 | 分析 | pj-consent只保存非秘密偏好与版本；服务器同意cookie成功后才产事件，待发队列仅内存；撤回清队列/停止采集并调用consent清cookie | analytics=false或未知不生成分析ID/事件；不补发拒绝期间访问；原chat偏好不作为第一方必要咨询开关；E-40、E-42–E-48 |
 | 看板/时区 | StatsContainer按账号/角色、日期、产品、sources、timezoneRevision形成查询键；同键保留逐源lastGoodSnapshot，换键清空；设置保留服务端version | 不跨角色缓存；不以旧值冒新值；时区保存成功使stats查询失效并重读，旧revision明确标签不混算；E-49–E-60、E-66–E-67、E-80–E-84 |

-“关闭聊天窗口”仅关闭UI、停止计时器；不等于撤回分析，也不擅自删除必要HttpOnly cookie。浏览器禁用/清除聊天必要cookie导致会话不可用时，显示无法保持咨询及既有询盘/邮箱替代入口；不把它解释为analytics=false，不试图通过JS清除HttpOnly cookie或邮箱找回。Cookie设置移除Tawk.to可选聊天开关与“撤回分析即关闭聊天”的旧文案，沿现有偏好读取做兼容；新增第一方会话只在访客主动打开联系时建立。隐私页和en/ru文案同时反映此变化，且不改既有询盘保存/删除政策。
+收起聊天窗口后，未展示的回复保留未读状态；不等于撤回分析，也不擅自删除必要HttpOnly cookie。浏览器禁用/清除聊天必要cookie导致会话不可用时，显示无法保持咨询及既有询盘/邮箱替代入口；不把它解释为analytics=false，不试图通过JS清除HttpOnly cookie或邮箱找回。Cookie设置移除Tawk.to可选聊天开关与“撤回分析即关闭聊天”的旧文案，沿现有偏好读取做兼容；新增第一方会话只在访客主动联系时建立。隐私页和en/ru文案同时反映此变化，且不改既有询盘保存/删除政策。

 ## api

````

### 02-设计/11-UI.md

````diff
--- before/02-设计/11-UI.md
+++ after/02-设计/11-UI.md
@@ -12,7 +12,7 @@
 | /[locale]/about | 阅读己方可证公司信息 | 标题；公司正文；事实/产品主题；品牌素材；联系入口 | About内容区、事实条目、BrandMedia、联系按钮 | 第07节现有已净化site-settings/bodyHtml与发布开关；经核验己方素材，不把参考PDF厂商信息改名使用 | 工作面（品牌正文） |
 | /[locale]/products | 看清包装、直接操作3D并选择询盘上下文 | 品类导航；放大产品网格；每卡模型视口；必要规格；独立动作；询盘清单 | ProductGallery、ProductCard、ModelViewport、模型工具条、Quote入口 | 第07节现有公开目录/已发布slug与GLB/对应产品图片；第10节已有询盘链路；真实模型回调供分析，不用看板API反推产品状态 | 工作面（品牌产品目录） |
 | /[locale]/products/[slug] | 阅读已上线品类说明并回到对应3D目录 | 品类标题；现有品类内容；对应目录入口；询盘入口 | Category内容区、品类图片、3D Products链接、Inquiry入口 | 第07节现有品类SSR及categoryPagesLive/发布状态；非新增单产品PDP | 工作面（品牌品类） |
-| /[locale]/contact | 提交询盘或联系人工 | 询盘表单；产品上下文；人工咨询入口/窗口；真实联系方式 | 既有InquiryWizard、ChatContainer、MessageList、Composer、可选邮箱字段 | 既有POST /api/inquiries；第10节POST /api/chat/session、conversations及对应messages/read/增量GET；来源明确的联系资料 | 操作面（联系表单） |
+| /[locale]/contact | 直接与包装团队聊天 | 产品上下文、对话记录、编辑器、收起与未读、可展开的邮件报价表单 | ContactChatEntry、ChatContainer、MessageList、Composer、InquiryWizard | 第10节会话、消息、已读和增量 GET，详细报价独立 POST /api/inquiries | 操作面 |
 | /[locale]/privacy | 理解必要聊天与分析选择 | 本地化正文；章节导航；Cookie设置入口 | Privacy正文、目录、同意设置面板 | 现有en/ru隐私文案；第10节POST /api/analytics/consent；进入此页不产生分析副作用 | 工作面（长文） |
 | /admin-login | 按账号已启用方式登录并选择记住设备 | PackJoyU字标；方式切换；账号/验证码字段；记住设备；首次绑定/独立恢复入口 | LoginForm、原生Input/Button/Checkbox、登录结果区 | 第10节Auth.js GET/POST /api/auth/[...nextauth]原协议；不查询匿名账号是否存在或是否启用无密码 | 单卡页 |
 | /admin-enroll | 以现有一次性凭据完成首次绑定 | 绑定步骤；凭据表单；验证器设置；新码校验；一次性恢复码 | Enroll表单、步骤标题、验证码输入、一次性材料区 | 第10节既有POST /api/auth-admin/enroll及enroll/confirm；otpauthUri/recoveryCodes仅内存 | 单卡页 |
@@ -24,7 +24,7 @@
 | /admin/stats | 查看真实业务和运维结果 | 后台壳；日期/产品筛选；站点时区/数据水位；业务指标；趋势/来源表；ADMIN运维分区 | StatsContainer、SourceCard、SVG趋势与同DTO数据表、来源状态、重试 | 第10节GET /api/admin/stats的StatsDTO；逐角色/来源裁剪；刷新只读GET，不调用cron | 工作面 |
 | /admin/settings | 配置统计时区并保留现有设置 | 后台壳；既有about/org分区；analytics分区表单；可重算范围/当前版本旁栏 | 原设置页、AnalyticsSettingsContainer、Timezone字段、版本冲突提示 | 第10节GET/PATCH /api/admin/settings/analytics；既有about/org接口；仅ADMIN | 操作面 |
 | /admin/users | 从实际目标账号授权恢复 | 后台壳；既有账号表；目标账号动作；本人验证；一次性permit | 既有用户表、授权恢复按钮、ReauthDialog、permit结果区 | 既有用户管理；第10节reauth及recovery-authorizations；ADMIN且目标不是本人；旧无验证reset旁路停用 | 工作面（含授权操作区） |
-| /admin/inquiries | 扫描和筛选原询盘 | 后台壳；状态/搜索/日期/产品/负责人；真实列表；分页；匿名化标签 | InquiryList、DateRange、StatusBadge、DeletedTag、AdminTime | 既有GET inquiries/users，原scope及筛选协议 | 工作面 |
+| /admin/inquiries | 接待客户并在线回复 | 会话列表、状态与未读筛选、当前消息与回复框、历史询盘入口 | ChatWorkspace、InboxContainer、ThreadContainer、OperatorReplyComposer、InquiryList | 第10节运营聊天读写接口，历史列表保留原授权和筛选 | 工作面 |
 | /admin/inquiries/[id] | 阅读与处理原询盘 | 标题/返回；状态/负责人；正文/产品；笔记/历史；原邮件区；匿名化提示 | InquiryDetail、InquiryHistory、anonymized、MailThread、MailParts | 既有详情/history/notes/reply/PATCH；邮件由config及原gate限制 | 工作面（含原处理操作区） |
 | /admin/models | 保持原上传入口重定向 | 无独立页面区域 | Next redirect | 既有redirect('/admin/models/new')；不增加列表API | 重定向（无独立密度测量） |
 | /admin/models/new | 维持模型上传到发布流程 | 步骤；文件/大小反馈；检查结果；GLB预览；确认；取消 | ModelUpload、ModelPreview、models.css | 既有upload/get/update/process/publish HTTP及实际GLB | 操作面（左对齐，可用预览旁栏） |
@@ -33,6 +33,31 @@
 | /admin/mail/unassigned | 保持现有关闭能力和预留组件视觉一致 | 当前不渲染业务区；组件内原分类/列表/详情/归类/忽略状态只作组件层检查 | UnassignedInbox、UnassignedNav、mail.css共享值 | 当前无可调用后端，入口隐藏/路由404/零请求；不得开gate | 条件关闭；工作面仅为组件结构，真实密度记gate-off/not-rendered |

 每个参数路由从第07节对应的实际品类链接或会话行进入。页头/页脚和后台壳沿真实角色显示入口；目录行、卡片名称、模型操作区和询盘按钮各有独立语义，不能把整卡做成与拖动重叠的链接。
+
+## 咨询窗口布局
+
+前台沿用品牌页浅底、黑色实线和琥珀色焦点。窄屏先展示对话和编辑器，再显示邮件报价入口。客服工作台沿用后台视觉变量，桌面左右分栏，宽度至多 900px 时选中会话即切到正文。返回收件箱后保留筛选和页码。选择客户前仅提示操作，首次打开列表不自动标记任何会话已读。
+
+```layout-blueprint
+{
+  "layoutBlueprints": {
+    "contact": {
+      "archetype": "editorial",
+      "primaryFocus": "直接输入包装问题",
+      "zones": {"thread": "对话与真实保存回执", "composer": "消息、可选邮箱与发送", "email": "详细报价表单"},
+      "metricOwnership": {"thread": ["消息序号", "收件时间"]},
+      "surfaceTiers": ["在线聊天", "邮件报价"]
+    },
+    "support": {
+      "archetype": "workbench-split",
+      "primaryFocus": "选择客户并回复当前会话",
+      "zones": {"inbox": "筛选、会话列表和分页", "thread": "消息、回复与关闭"},
+      "metricOwnership": {"inbox": ["未读消息数"], "thread": ["消息时间", "通知结果"]},
+      "surfaceTiers": ["收件箱与当前会话", "历史询盘与邮件"]
+    }
+  }
+}
+```

 ## 视觉方向

@@ -214,7 +239,7 @@
 | 首页 | 前台工作面 | 从 min-width 1489px 起按 publicBrand 铺满，宽度等于视口减去两侧24px；首页品牌媒体区同一门槛。1488px及以下，包括1440×900、1280、1024和390，仍是居中的1240px上限 |
 | 产品列表、品类页 | 前台工作面 | 铺满未实施，待定事项，当前保持居中的1240px上限。是否改为铺满，留到第3批收口通过之后再定。产品网格按560px最小卡宽自适应，不固定列数 |
 | about、privacy | 前台工作面/长文 | publicBrand；正文≤75ch左对齐，可并列目录/事实，不把整页缩成居中窄卡。待理顺：实际实现是 1240，随产品列表和品类页是否铺满的讨论一起定 |
-| contact询盘主体 | 前台操作面 | 左对齐`minmax(0,800px)`表单+320px联系方式/产品上下文；窄屏顺序堆叠；聊天浮层不改页面类型 |
+| contact聊天主体 | 前台操作面 | 对话与编辑器共用最宽 800px 的自适应单列，窄屏两侧各留 16px，次级邮件报价表单按需展开 |
 | admin-login、admin-enroll、admin-recovery | 后台单卡页 | 卡宽`min(520px,100%)`，≤560px；页面gutter16px，卡内padding16px；可居中，长步骤从顶部可滚动且不裁动作 |
 | admin/account、admin/settings | 后台操作面 | 左对齐`minmax(0,800px)`表单+320px当前有效值/来源摘要旁栏；空间不足折叠旁栏；不采用居中max-width外壳 |
 | admin/account/devices、admin/chat、admin/chat/[id]、admin/stats、admin/users | 后台工作面 | main无max-width，填满导航旁可用区；咨询正文内可读消息块可限宽，工作区及回复操作仍填满；卡/来源网格auto-fit，不留下空轨道 |
@@ -267,7 +292,7 @@
 | 768–1023px | 标题后视频；产品按可用宽度换行 | 导航抽屉，单列主操作+可展开摘要 | 触屏目标44px；无只靠hover才出现的操作 |
 | <768px，390×844对照 | 单列；模型4:3且≥240px，名称/规格可换行；媒体保持比例 | 单列；抽屉；原生表单；表格内滚或语义列表 | safe-area不盖动作；软件键盘打开时回复/提交可达；页面无横向溢出 |

-此处为响应式Web，不建立原生App或手机专用H5。公开聊天窗口桌面宽400px且不盖主要联系动作，窄屏宽度为可用宽度减32px、高度不超过可视区减32px并考虑safe-area；关闭、标题和输入始终可达，软键盘改变可视区时不得把发送按钮压出视口。媒体、模型、按钮和表格均须测长英文/俄文、键盘、触屏、减少动态效果与状态切换；对比度验收以最终computed style为准，静态黑白/强调色取值不构成全站验证。
+此处为响应式Web，不建立原生App或手机专用H5。联系页聊天窗口随正文宽度伸缩。独立聊天浮窗桌面宽400px且不盖主要联系动作，窄屏宽度为可用宽度减32px、高度不超过可视区减32px并考虑safe-area；关闭、标题和输入始终可达，软键盘改变可视区时不得把发送按钮压出视口。媒体、模型、按钮和表格均须测长英文/俄文、键盘、触屏、减少动态效果与状态切换；对比度验收以最终computed style为准，静态黑白/强调色取值不构成全站验证。

 ## 派发摘要

````

### 02-设计/12-UX.md

````diff
--- before/02-设计/12-UX.md
+++ after/02-设计/12-UX.md
@@ -39,8 +39,8 @@
     else 品类未上线
         M2-->>M2: 保留目录查看，不生成失效链接或新PDP
     end
-    M2->>M1: Add to inquiry后从清单Send inquiry到Contact
-    M1->>M4: 点击Contact a person，才建立必要咨询会话 E-40、E-85
+    M2->>M1: 产品卡或询价清单进入联系页，展示产品上下文
+    M1->>M4: 主动打开浮窗或首次发送，建立必要咨询会话 E-40、E-85
     alt 聊天可用且访客发送
         M4-->>M1: 保存后显示Received或Waiting for a person E-16、E-31、E-36
     else 未接通、关闭或发送失败
@@ -232,7 +232,11 @@

 ### 6. 访客发起、运营回复、补齐与通知

-访客主动点“Contact a person”才加载聊天包并签必要 cookie；不因分析拒绝关闭咨询，也不在仅浏览 Contact 页时建会话。窗口说明是人工服务，可离线留言，不显示没有真实来源的在线绿点。首次发送与后续发送各有稳定动作 UUID；只有收到持久化结果才显示 Received。可选邮箱不是身份凭据，不能用同邮箱找回旧咨询。关闭窗口只停 UI 和轮询，不删除 cookie 或改分析偏好。
+访客在英文页点 **Chat with us**，在俄语页点 **Написать в чат**。联系页直接显示可输入的聊天窗口，访客也可从悬浮按钮或产品卡原地打开窗口。发送只要求消息正文。邮箱可选，供人工跟进。Enter 发送，Shift+Enter 换行，输入法选词时回车保留在编辑器中。只浏览联系页不申请新凭据。拒绝分析仍可咨询。
+
+客服用 ADMIN 或 SALES 账号进入「在线客服」，选择客户后核对消息和产品，输入回复，按 Enter 或点 **Send reply**。访客在同一窗口看到人工回复。客服可以关闭会话。原地址 `/admin/chat/[id]` 继续打开通知对应的对话。
+
+保存成功只表示系统收到消息。无人值守时可留言，界面不推断客服在线或保证答复时间。首发和追加各有稳定动作 UUID。收起窗口不改变分析偏好。需要结构化参数或聊天停用时可用邮件报价渠道。客服从「历史询盘」检索和处理这些记录。

 ```mermaid
 sequenceDiagram
@@ -240,7 +244,7 @@
     participant M4 as 第一方人工咨询
     participant M3 as 后台账号与权限
     participant M6 as 通知结果展示
-    M1->>M4: 主动Contact a person，建立必要cookie E-40、E-85
+    M1->>M4: 主动打开浮窗或首次发送，核验必要 cookie E-40、E-85
     alt cookie不可用或聊天关闭
         M4-->>M1: 无法保持咨询；保留既有询盘和联系邮箱 E-20、E-85
     else 可用且主动提交消息
@@ -252,7 +256,7 @@
         else 超时且结果未知
             M4-->>M1: Pending confirmation，按原key有界退避核实 E-18、E-37
         end
-        M3->>M4: ADMIN或SALES从后台人工咨询入口读取收件箱 E-32
+        M3->>M4: ADMIN 或 SALES 在原询盘页打开在线客服收件箱 E-32
         alt EDITOR、撤销角色或猜测他人会话
             M4-->>M3: 服务端拒绝并停止返回内容 E-19、E-32、E-78
         else 当前权限有效
@@ -276,7 +280,7 @@

 消息发送网络/408/429/5xx 可按原 UUID 和原载荷以 1/2/4 秒最多重试 3 次，429 尊重 Retry-After；幂等冲突不偷偷换 key。首次 cookie bootstrap 响应丢失不循环创建，未确认必要会话前不发消息；下一次明确联系才允许新建。401/403/404、已关闭、已匿名化与身份失效停止旧线程，不把草稿自动重发到新咨询。消息草稿和可选邮箱仅在当前标签页内存，刷新、关闭、崩溃后不保证保留（E-18、E-37–E-40）。

-可见窗口正常 3 秒增量轮询，隐藏/关闭暂停，恢复立即补齐；连续失败按 1/2/4/8/16/30 秒退避，始终单在途。按消息 id/seq 合并，旧响应不倒退游标，切线程后中止并忽略旧回调。没有加载完整的范围不推进；收件箱整页快照不是正文增量日志。GET 不代表客服阅读：read 只推进到当前实际可见的完整消息最大 seq，新到但未展示的消息仍未读，不能用后台轮询制造“客服在线”或“已读”（E-33、E-34、E-76–E-79）。
+可见标签页正常每 3 秒增量轮询。收起联系页或全站聊天窗口后继续提示未读，标签页隐藏时暂停，恢复可见时立即补齐；连续失败按 1/2/4/8/16/30 秒退避，始终单在途。按消息 id/seq 合并，旧响应不倒退游标，切线程后中止并忽略旧回调。没有加载完整的范围不推进；收件箱整页快照不是正文增量日志。GET 不代表客服阅读：read 只推进到当前实际可见的完整消息最大 seq，新到但未展示的消息仍未读，不能用后台轮询制造“客服在线”或“已读”（E-33、E-34、E-76–E-79）。

 运营可从正文“Close conversation”关闭线程，携当前 expectedVersion；冲突读最新状态后再确认，不自动覆盖。关闭后历史只读，访客可明确“Start a new conversation”，旧草稿不自动跨会话发送。必要 cookie 为 7 天闲置/30 天绝对期限，到期不能访问旧线程；内容仍在 90 天策略内时 ADMIN/SALES 可继续按权处理。90 天按成功咨询收发计，轮询、read、通知重试不续期；清理与新收发并发须重检活动和策略版本。本规格只授权设计、实现及隔离测试，生产、恢复和备份实际不可逆清理仍须另行明确授权，不连带改变既有询盘或分析策略（E-85–E-89）。

@@ -357,7 +361,7 @@
 | 单用途授权失效/冲突 | 变更返回action_grant_invalid/版本冲突 | “Verify your identity again.”或“Settings changed. Review the latest values.” | 丢grant或安全重读后显式确认，不自动重放 E-08、E-73、E-74 |
 | 恢复待确认/过期 | Continue setup、Confirm recovery；受限enroll/confirm | 显示原expiresAt；“This recovery session has expired.” | 有效窗口仅重入原材料；过期重新独立授权，不能进入admin E-11、E-14 |
 | 恢复成功/响应未知 | 保存恢复码提示、Return to sign in | 成功一次展示；未知：“We couldn't confirm the result. Try signing in with your new authenticator code.” | 下一时间步普通登录核实；不重复confirm取码 E-15、E-72 |
-| 聊天首次/离线 | Contact a person、Send message、可选Email | “Leave a message for our team.”；“Email is optional.” | 主动联系才bootstrap；必要cookie与分析独立 E-36、E-39、E-40 |
+| 聊天首次/留言 | Chat with us、Send message、可选 Email | 可直接发消息，保存后显示 Received, awaiting human handling | 主动联系才签发必要 cookie，拒绝分析仍可发送 E-36、E-39、E-40 |
 | 消息发送/待确认 | Send message；原动作UUID请求 | “Sending…”；超时“Pending confirmation” | 只在当前标签页留草稿，原key有界重试 E-18、E-37、E-38 |
 | 已接收/等待人工 | 稳定id/seq收件响应 | “Received”或“Received. Waiting for a person.” | 与已读、在线、邮件结果区分，保存失败不得出现 E-31、E-35、E-36 |
 | 无消息/收件箱空 | 查询成功空items；筛选控件 | “No conversations yet.”或“No conversations match these filters.” | 清筛选可回全列表；失败不显示空态 E-34、E-52 |
@@ -374,7 +378,7 @@

 ## 文案原则

-动词说明实际下一步：Explore products in 3D、Add to inquiry、Contact a person、Send message、Verify identity、Reset view，避免只有“继续”而不说明发生什么的关键按钮。普通取消只关闭弹层/等待，不声称回滚服务端已经提交的动作。修改密码、登录方式、验证器和退出全部设备的确认文案明确影响范围与重新登录要求。
+动词说明实际下一步：Explore products in 3D、Add to quote、Chat with us、Send message、Verify identity、Reset view，避免只有“继续”而不说明发生什么的关键按钮。普通取消只关闭弹层/等待，不声称回滚服务端已经提交的动作。修改密码、登录方式、验证器和退出全部设备的确认文案明确影响范围与重新登录要求。

 沿用用户熟悉的“2FA”时，同时解释无密码方式为“Account + authenticator code”，账号标识不是第二个独立验证因素；不宣传该模式具有密码加验证器的双因素等级。正常登录不提示必须备恢复码，恢复入口说明一次性用途。设备期限、5分钟授权和恢复期限用服务端时间表示，不把前端倒计时当权限判定（E-09、E-69、E-74）。

@@ -407,7 +411,7 @@
 | 公开首屏 | 优先SSR标题、海报、名称与联系入口，预留媒体尺寸；目标p75 LCP≤2.5s、INP≤200ms、CLS≤0.1 | 模型/视频/GIF/聊天按需分包和装载，失败不阻塞主任务；目标未达保留实测原因，不虚报通过 |
 | 普通接口 | 沿第10节15s客户端截止；加载时有局部busy/骨架，不用虚假百分比 | 离页Abort取消客户端等待；不等于回滚已提交事务；幂等与一次性写严格按第10节分流 |
 | 消息保存 | 发出即显示Sending，收到持久化结果才Received | 15s结果未知显示Pending confirmation，按原key 1/2/4s最多3次，429遵Retry-After；非可重试错误停发 |
-| 新消息发现 | 可见正常3s轮询；hasMore立即有界补页；隐藏/关闭零轮询，恢复可见立即补齐 | 连续失败1/2/4/8/16/30s退避、单在途；状态文案不承诺毫秒实时或客服在线 E-76–E-79 |
+| 新消息发现 | 可见时每 3 秒轮询，hasMore 立即有界补页。隐藏标签页或会话终止后暂停，恢复可见时立即补齐 | 连续失败1/2/4/8/16/30s退避、单在途；状态文案不承诺毫秒实时或客服在线 E-76–E-79 |
 | 会话活动 | 真实可见活动后按15min节流且单在途，期限只采用服务器返回 | 不用定时器、GET/SSR、聊天轮询续闲置；结果未知只安全读取，不重放activity E-68–E-71 |
 | 看板刷新 | 查询期间同键逐源保留已标旧值；目标让日期/产品控件持续可操作 | 换查询键取消旧请求，旧响应不得覆盖新键；首次失败无0占位，局部失败不拖垮其他源 E-51、E-53、E-67 |
 | 聚合数据更新 | 正常调度每5min一轮，页面展示真实watermark和覆盖范围 | 故障/未注册/重启后未成功均显示旧值或未知；手动GET不假装触发作业 E-80–E-84 |
````

### 03-质量/17-测试策略.md

````diff
--- before/03-质量/17-测试策略.md
+++ after/03-质量/17-测试策略.md
@@ -49,6 +49,13 @@

 ## 端到端冒烟

+### 在线客服与历史询盘
+
+1. 从首页和产品卡分别进入英俄联系页，确认只有一个聊天窗口，消息可输入且报价向导默认收起。访客拒绝分析并留空邮箱，直接按 Enter 发送。在隔离 PostgreSQL 中核对会话编号、消息正文和首条序号。仅打开页面时无新会话写入。
+2. 另用独立浏览器登录 ADMIN 和 SALES。从「在线客服」进入 `/admin/inquiries`，确认未选择会话时无回复框。选中会话后 URL 包含 `conversation`，回复出现在原访客窗口。核对不同作者、连续序号、收起后未读、刷新恢复、数据库写入失败、关闭版本冲突和撤权。见 `e2e/chat-human-roundtrip.spec.ts`、`e2e/chat-operator-inbox.spec.ts`。
+3. 从邮件通知旧地址打开同一会话。打开「历史询盘」，按原权限筛选并进入详情，返回与清空筛选后仍在历史页。核对 `/admin/inquiries/[id]` 与聊天消息分开读取。
+4. 聊天停用时打开报价表单。手动选择邮件渠道、提交产品规格、核对询盘编号和原始产品。覆盖 `e2e/contact-chat-switch.spec.ts`、`e2e/product-inquiry.spec.ts` 和 `e2e/visitor-consultation-integration.spec.ts`。
+
 实施新增一条由CI `e2e` job执行的主冒烟，运行真实构建后的Next服务和专用PostgreSQL。每个可见控件使用语义role/name或稳定testid定位；禁止通过sessionStorage、localStorage或直接写业务表伪造登录、同意、消息、事件、看板数字。可读取安全业务状态核对结果，但创建业务事实必须经过对应产品入口和HTTP。

 1. 新浏览器打开`/en`，等待真实CSS加载；断言11节token在元素computed style生效：白底/黑色文字、主控件2px边框、0圆角、无阴影，以及实际字号/行高。通过导航进入`/en/products`，确认真实目录/模型数据加载与真实接口响应，保存请求method/path、状态码及安全业务id；不能只断言SSR有文字。
````

### 04-执行/19-模块任务拆分.md

````diff
--- before/04-执行/19-模块任务拆分.md
+++ after/04-执行/19-模块任务拆分.md
@@ -1,6 +1,6 @@
 # 模块任务拆分

-85项任务均以0.5–2人日作为估算目标，尚未实施；估算不等于性能、工期或产品通过证据。模块表描述基础能力方向，具体界面目标的可见性顺序以任务DAG为准；模块服务不得反向导入，任务依赖按实际提供方排序。
+86 项原任务均以 0.5–2 人日作为估算目标，实际状态由交接台核验；估算不等于性能、工期或产品通过证据。模块表描述基础能力方向，具体界面目标的可见性顺序以任务DAG为准；模块服务不得反向导入，任务依赖按实际提供方排序。

 M1-T1是唯一起点：从origin/main新建任务工作树后，若该远端基线尚无规格，先从已合并的本地main导入本目录及根AGENTS/CLAUDE，随首个实施PR提交；已含规格时沿用该版本。后续从其落地的远端主干取得文档。换机器先传送已提交的本地规格基线，不假定origin/main已有；不依赖临时规格分支。

@@ -21,7 +21,7 @@
 | M2-T2 | 修正模型直接拖动与滚轮焦点 | M2 | M2-T1 | 现有真实GLB和OrbitControls、D20 | 可取消的精确指针/焦点控制 | 1) 从产品卡模型viewport直接pointer-down捕获当前模型，hover停自转且不几何缩放；普通wheel始终页面滚动；Ctrl/Cmd+wheel仅在真实DOM焦点归属本模型视口/命名工具条且指针命中同一模型视口/工具条时缩放该相机，zoom控件点击仍可缩放；标题/说明/规格/链接与跨模型命中不缩放任一模型并保留浏览器行为，不以整张卡片或缓存焦点代替判定，不先强制激活（E-97、E-98、E-99）。2) pointercancel/blur/Escape/卸载均释放，重新操作正确目标且不残留锁页；用户暂停优先于隐藏/显示恢复；测试保留修改前失败与修改后通过（E-100）。 | 2d |
 | M2-T3 | 接通模型键盘触屏与复位控件 | M2 | M2-T2 | model-pointer、每产品初始相机/缩放边界与现有大卡 | model-accessibility；键盘/单指/双指/复位与44px控件 | 1) Tab逐个到达命名控件且焦点可见，方向/缩放/复位与鼠标功能相同；Escape退出并回来源控件，不锁Tab、不自动跳产品链接（E-101）。2) 分别测试模型单指拖动、双指min/max内缩放、文字区页面滚动，所有操作只在模型区接管且不提交询盘；逐个测点击目标≥44 CSS px（E-102）。3) 任意旋转/缩放后复位等于该产品初始相机/边界；1440/1920及窄屏完整模型可见、名称/关键控件符合11节字号且规格/询盘仍可见，不通过删内容消除裁切（E-104）。 | 1.5d |
 | M2-T4 | 定义模型分析事件生命周期纯规则 | M2 | M1-T2 | contract-types中的事件白名单、navigationId/viewId与durationMs约束 | model-event-rules；start/terminal去重及取消/重试转换的纯函数 | 1) 录制输入序列验证每viewId最多一个success/failure，timeout为failure，poster/FoldBox不产生GLB success，重试新尝试使用新viewId；函数不读DOM/env/cookie且不fetch。2) 事件输出必须通过M1共享schema；durationMs取注入单调时钟差，产品/导航关联原样保留，乱序/重复终态不覆盖已定终态；真实浏览器生产者由M2-T7消费。 | 1d |
-| M2-T5 | 连接产品上下文到既有询盘表单 | M2 | M2-T6、M1-T8 | model-fallback、现有InquiryWizard与POST /api/inquiries协议 | product-inquiry；产品卡至联系页询盘的上下文链 | 1) 点击产品卡inquire-product→/[locale]/contact，真实POST /api/inquiries携服务器认可productSlug并保存真实Inquiry编号，表单的产品/规格等于来源卡片，不改旧询盘协议。2) en/ru和390窄屏分别走该入口，提交前从模型拖动/键盘控制不产生询盘POST；名称、规格、询盘入口仍可见且能完成提交，保留一条真实路径GIF。 | 1d |
+| M2-T5 | 连接产品上下文到既有询盘表单 | M2 | M2-T6、M1-T8 | model-fallback、现有InquiryWizard与POST /api/inquiries协议 | product-inquiry；产品卡至在线聊天及邮件报价的上下文链 | 1) 点击产品卡inquire-product→/[locale]/contact，先显示对应产品及可输入的聊天窗口，再主动展开邮件报价。真实POST /api/inquiries携服务器认可productSlug并保存真实Inquiry编号，表单的产品/规格等于来源卡片，不改旧询盘协议。2) en/ru和390窄屏分别走该入口，提交前从模型拖动/键盘控制不产生询盘POST；名称、规格、询盘入口仍可见且能完成提交，保留一条真实路径GIF。 | 1d |
 | M2-T6 | 接通真实模型失败与海报回退 | M2 | M2-T3 | model-accessibility、对应产品poster与真实GLB来源 | model-fallback；GLB/WebGL/context失败的静态回退和重试入口 | 1) 分别注入GLB下载失败、WebGL不支持、context lost和仅poster/FoldBox，显示对应产品海报及可点击重试/询盘；不无限重试、不把其他产品图片充当回退。2) 重试建立新的实际加载尝试，卸载取消旧监听/加载回调；纯展示状态只上报加载结果回调，不在本任务创建分析成功事件，统计完整集成由M2-T7完成。 | 1d |
 | M2-T7 | 把真实GLB生命周期接入分析采集 | M2 | M2-T4、M2-T6、M5-T6、M5-T7、M5-T3 | model-event-rules、model-fallback、analytics-ingest与analytics-consent-ui | model-events；页面/产品访问与真实GLB start/terminal生产者接线 | 1) 真浏览器产品卡发起GLB后POST /api/analytics/events分别保存产品访问、model_view_start及成功/失败；仅进入产品路由且没有真实GLB加载尝试时无start；可视区自动加载或主动操作确实发起GLB时均产生start，不要求额外激活点击；未同意/拒绝分析时模型仍可用且无分析请求（E-42、E-46）。2) 分别注入GLB下载失败/WebGL不支持/context lost/poster或FoldBox，仅对应产品静态回退、重试及询盘可用；poster/演示无GLB success；同viewId最多一种终态，新实际重试按规则新viewId（E-103）。3) 成功/失败/超时两次尝试与切卡取消逐项核关联及真实durationMs，分母仅同意后真实start、timeout为failure、不补拒绝样本（E-63）；平均耗时与samples、无样本null、零成功0%由 M6-T1 计算、M6-T6 输出、M7-T3 终验，不在本任务重复验收。 | 1.5d |
 | M2-T8 | 贯通产品咨询与人工收件回复 | M2 | M2-T5、M2-T7、M4-T5、M4-T6、M4-T9、M4-T14 | product-inquiry、chat-visitor-ui、chat-operator-ui与model-events | product-contact；带产品上下文的访客/运营人工咨询链 | 1) 产品卡chat-product打开窗口，POST /api/chat/conversations保存同一productSlug/持久且不变消息编号后才显示已接收；运营真实收件箱可读该消息并人工回复，访客收到同一回复；网络中无AI答复接口或自动生成答复（E-16、E-31）。2) 拒绝分析仍可咨询且不建分析ID/第三方聊天脚本；提交超时/响应丢失后同clientMessageId重试返回原收件结果，收件箱/通知各一项；当前标签草稿保留，en/ru/390路径有真实GIF（E-37、E-40）。 | 1.5d |
@@ -45,7 +45,7 @@
 | M3-T18 | 提供受OS权限保护的本地恢复预授权CLI | M3 | M3-T4 | M3-T4同源permit持久规则与既有初始密码脚本guard/Argon参数。 | scripts/admin-authorize-recovery.mjs；显式target/role/reason、TTY隐式密码预授权及安全审计。 | 1) 真实CLI仅OS管理权限下针对明确target、当前role、reason签15min一次性permit；非TTY或不明目标拒绝且无记录，输出凭据一次、审计只actor/target/source/time/reason无秘密；无第二管理员且无恢复码的隔离账号取得有效permit（E-12）。2) 可选改密在TTY隐藏输入并确认，沿既有Argon规则只写pendingPasswordHash，原password/TOTP此时不变；原初始密码脚本ADMIN/未绑定/未停用/TTY guard原样，不能先清因素绕过；HTTP不得提交pendingPasswordHash（E-75）。 | 1d |
 | M3-T19 | 原子核销恢复码或permit为受限会话 | M3 | M3-T4、M3-T1 | M3-T4 permit与M3-T1设备撤销；现有恢复码hash；09/10 start锁序。 | AdminRecoverySession；POST /api/auth-admin/recovery/start与受限HttpOnly cookie。 | 1) 调用方/接线点：真实POST start→User锁后重读当前recoveryCodes/permit→核销+sv递增+旧sid/旧恢复会话撤销+10min restricted session+审计同事务；同码并发仅一次，不同码并发也不复活已用码；email单独/旧凭据拒绝（E-10、E-11）。2) 受限cookie仅Path=/api/auth-admin/recovery、Secure/HttpOnly/SameSite=Strict，不能请求后台、换Auth.js session或带ADMIN角色；原有效TOTP/password/defaultMode保持，中断/过期无新因素提交；SERVER_OWNER permit的预授权hash仅服务器事务转入session，HTTP body不接（E-14）。 | 1.5d |
 | M3-T20 | 将本人换验证器接入受限重绑 | M3 | M3-T5、M3-T3 | M3-T3 TOTP_RESET grant与M3-T5受限重绑。 | POST /api/admin/account/2fa/reset的SELF_REAUTH受限session与旧响应兼容。 | 1) 调用方/接线点：真实2fa/reset→当前设备+TOTP_RESET grant事务消费→SELF_REAUTH受限cookie及enrollLink；兼容currentPassword+totp同强度且recoveryCode拒绝，原因素在最终confirm前不清除，受限cookie后台请求401（E-14）。2) 未提供现密码且仅无密码session/TOTP时签grant或直接reset均拒绝且绑定不变；取得合法本人grant后受限enroll/confirm完成新绑定并留审计，忘密仅能另走OS-owner预授权，不经HTTP自设密码（E-75）。 | 0.5d |
-| M3-T21 | 迁移原询盘列表、详情与往来邮件视觉 | M3 | M1-T7、M3-T7 | 现有/admin/inquiries及详情、真实Inquiry/API、MailThread/MailParts、匿名化状态；11锁定风格。 | legacy-inquiries-ui；询盘列表/详情与既有邮件往来统一视觉和回归证据，不修改询盘业务。 | 1) 真实ADMIN/SALES登录后点后台“询盘”→/admin/inquiries，搜索/日期/状态/负责人/分页均发送既有GET /api/admin/inquiries及GET /api/admin/users；点击真实行编号进入/admin/inquiries/[id]，GET对应详情/history保持原scope，返回列表与筛选仍有效。真实POST /api/inquiries先建合成询盘，不用数据库插入冒充业务链。 2) 详情保留状态PATCH、负责人分配、POST notes、既有回复路径及匿名化只读限制；在隔离PG/SMTP中从可见控件核原method/body和持久结果，SALES不能读取他人询盘。既有邮件开启且后端mail/config允许时MailThread沿GET/POST /api/admin/inquiries/[id]/mail、status/retry显示真实状态；关闭时不发信且原回退可见，不改变gate。 3) 把InquiryDetail的内联conic-gradient、anonymized.tsx的4/999px圆角/1px边界及InquiryHistory/StatusBadge/DateRange/InquiryNotFound的旧视觉改为11节同源组件/样式。已匿名化正文/邮箱不重新显示、状态/历史/结果文字不因去色或删环图而消失；保留数值与标签。必读07/11/12，消费唯一minimalist-flat和M1视觉组件，不重搜或改slug。实际服务真实登录，在1920×1080、1440×900、390×844记录真实操作GIF、computed style（2px黑边、0圆角、无阴影/渐变、强调色#b45700）、D1–D6/overflow；density7/gutter16/gap16/pad16，work铺满/form左对齐，44px触屏目标，loading/empty/error/success/disabled/focus逐态可判。权限和业务动作、旧API/邮件gate均保持。（E-106） | 2d |
+| M3-T21 | 迁移原询盘列表、详情与往来邮件视觉 | M3 | M1-T7、M3-T7 | 现有/admin/inquiries及详情、真实Inquiry/API、MailThread/MailParts、匿名化状态；11锁定风格。 | legacy-inquiries-ui；询盘列表/详情与既有邮件往来统一视觉和回归证据，不修改询盘业务。 | 1) 真实ADMIN/SALES登录后点后台「历史询盘」→/admin/inquiries?view=history，搜索/日期/状态/负责人/分页均发送既有GET /api/admin/inquiries及GET /api/admin/users；点击真实行编号进入/admin/inquiries/[id]，GET对应详情/history保持原scope，返回列表与筛选仍有效。真实POST /api/inquiries先建合成询盘，不用数据库插入冒充业务链。 2) 详情保留状态PATCH、负责人分配、POST notes、既有回复路径及匿名化只读限制；在隔离PG/SMTP中从可见控件核原method/body和持久结果，SALES不能读取他人询盘。既有邮件开启且后端mail/config允许时MailThread沿GET/POST /api/admin/inquiries/[id]/mail、status/retry显示真实状态；关闭时不发信且原回退可见，不改变gate。 3) 把InquiryDetail的内联conic-gradient、anonymized.tsx的4/999px圆角/1px边界及InquiryHistory/StatusBadge/DateRange/InquiryNotFound的旧视觉改为11节同源组件/样式。已匿名化正文/邮箱不重新显示、状态/历史/结果文字不因去色或删环图而消失；保留数值与标签。必读07/11/12，消费唯一minimalist-flat和M1视觉组件，不重搜或改slug。实际服务真实登录，在1920×1080、1440×900、390×844记录真实操作GIF、computed style（2px黑边、0圆角、无阴影/渐变、强调色#b45700）、D1–D6/overflow；density7/gutter16/gap16/pad16，work铺满/form左对齐，44px触屏目标，loading/empty/error/success/disabled/focus逐态可判。权限和业务动作、旧API/邮件gate均保持。（E-106） | 2d |
 | M3-T22 | 迁移未归类邮件样式并保持关闭门禁 | M3 | M1-T7、M3-T7、M3-T21 | 现有UnassignedInbox/UnassignedNav与mail.css；UNASSIGNED_MAIL_LIVE=false、相关HTTP后端不存在的源码事实。 | legacy-unassigned-ui；未归类组件样式统一及真实关闭门禁/零请求证据；不开放邮件功能。 | 1) 保留UNASSIGNED_MAIL_LIVE=false和MAIL_ATTACHMENTS_LIVE=false；真实ADMIN登录点击现有询盘导航，侧栏没有未归类邮件入口；直达/admin/mail/unassigned仍404，网络记录无/mail/unassigned、assign-lookup、assign、ignore或附件请求。不新增后端、不开gate、不以mock数据宣称运营收件闭环。 2) UnassignedInbox/UnassignedNav及其mail.css专属选择器沿11节同源值替换独立色板/8/12/999px圆角/1px边界，保留现有切分类/选择/归类/忽略/撤销/过期说明回调及禁止附件入口；组件层状态断言注明组件证据，不能冒称真实API完成。 3) 在真实服务1920×1080、1440×900、390×844记录原询盘导航到受门禁拒绝页面的GIF和零请求断言；关闭组件没有渲染时D1–D6/overflow/computed style明确记gate-off/not-rendered，不能填通过。共享MailParts/MailThread可见样式复用T21实际服务密度/GIF，组件层验证各状态的2px边界/0圆角/单强调色和44px目标，不开启隐藏界面造证据。必读07/11/12、锁定minimalist-flat。（E-107） | 0.5d |
 | M3-T23 | 迁移既有模型上传和预览工作流视觉 | M3 | M1-T7、M3-T7 | 现有/admin/models重定向与/admin/models/new、ModelUpload/ModelPreview、models.css及真实models-http。 | legacy-model-admin-ui；既有模型上传/检查/预览/发布控件统一视觉，列表重定向不变。 | 1) 真实ADMIN/EDITOR登录点“3D 模型”→/admin/models/new；点击上传页“3D 模型”面包屑→/admin/models后仍按现状重定向/new，不新建列表。用隔离合成GLB/海报走原POST /api/admin/models、GET/PATCH /api/admin/models/[id]、POST process/publish，真实结果仍受既有大小/READY/发布确认约束，不能因样式改造跳过检查。 2) models.css与ModelUpload/ModelPreview的旧背景/圆角/按钮/步骤条沿唯一token；预览Canvas仍显示真实GLB与既有主题能力，不把预览本身变成界面装饰；上传/处理/错误/阻断原因/预览/确认各步骤动作、文件输入可访问名称及取消返回询盘保留。必读07/11/12，消费唯一minimalist-flat和M1视觉组件，不重搜或改slug。实际服务真实登录，在1920×1080、1440×900、390×844记录真实操作GIF、computed style（2px黑边、0圆角、无阴影/渐变、强调色#b45700）、D1–D6/overflow；density7/gutter16/gap16/pad16，work铺满/form左对齐，44px触屏目标，loading/empty/error/success/disabled/focus逐态可判。权限和业务动作、旧API/邮件gate均保持。（E-108） | 1d |
 | M3-T24 | 迁移规格列表及品类编辑器视觉 | M3 | M1-T7、M3-T7 | 现有/admin/specs SSR categoryMeta列表、品类SpecEditor和specs.css，既有GET/PUT规格接口。 | legacy-specs-ui；SSR规格导航及原编辑表单统一视觉，不变规格业务。 | 1) 真实ADMIN和EDITOR分别登录，点击后台“产品规格”到/admin/specs；服务端HTML中categoryMeta每个key恰有一个/admin/specs/{key}链接。点击corrugated-boxes链接后pathname=/admin/specs/corrugated-boxes，GET /api/admin/specs/corrugated-boxes=200，JSON.category=corrugated-boxes且Cache-Control含no-store；点击“全部品类”后pathname=/admin/specs。登录SALES直接开这两页均404，GET/PUT规格接口403；ADMIN请求未知category的GET/PUT为404、error=not_found。 2) 在隔离数据库通过原编辑控件设置material en=Visual test EN、material ru=Visual test RU、notes en=note EN、notes ru=note RU，size min的l/w/h=10/20/30、size max=40/50/60、单位mm，moq value=123、单位pcs，lead time min/max=7/14、单位day，样品费选择free；清空认证，贸易术语只选FOB。点击唯一submit“保存”只发一次PUT /api/admin/specs/corrugated-boxes，body恰含size/material/moq/sampleFee/leadTime/certifications/tradeTerms/notes八键，各嵌套值等于上述输入，certifications=null、sampleFee={free:true}、tradeTerms=[FOB]。响应200，category等于corrugated-boxes、updatedAt为ISO时间，八字段逐项等于body；随后真实GET=200且八字段及updatedAt逐项等于PUT响应。刷新浏览器触发GET后material/notes、六尺寸、MOQ、交期、free与FOB控件值逐项等于上述输入，status结果区可见已保存文案。 3) 在同一表单只将moq value改0并点击保存，观察1秒PUT请求增加0，role=alert含1与100000000的范围提示，material en和moq value仍分别为Visual test EN和0。服务端原错误协议复用既有API用例：ADMIN同源PUT含moq.value=0返回400/error=invalid，issues中含path=moq.value；随后GET的moq.value仍123。测试只消费现有规则，不增加端点、字段、品类或PDP。 4) 必读07/11/12，只消费minimalist-flat。1920×1080、1440×900、390×844逐项记录真实列表→编辑→保存→返回GIF和GET/PUT网络证据。对.spec-sec、material en输入和保存按钮测border各边=2px且rgb(0,0,0)、borderRadius各角=0px、boxShadow=none、backgroundImage=none；Tab到material en后document.activeElement就是该input，focus-visible的outlineWidth=2px/offset=2px/color=rgb(180,87,0)。桌面按钮/单行输入高36px、触屏目标矩形至少44×44px，单行输入字号16px、表格标签14px/20px；D1–D6/overflow按列表work、编辑form记录，gutter/gap/pad=16px、work fill≥0.85、form fill≥0.55且左边缘≤gutter+24px、block gap≤24px/card pad≤20px、页面scrollWidth≤clientWidth。在相同表单数据/展开状态下比较迁移前后，六尺寸、MOQ、费用、认证与双语字段的DOM数量相等，必要文字可换行；loading/empty/error/success/disabled/focus逐态留下断言，不删字段或动作取得通过。（E-109） | 1d |
@@ -54,8 +54,8 @@
 | M4-T2 | 读取访客消息页并单调推进读位置 | M4 | M4-T1、M4-T8 | M4-T1持久seq消息与M4-T8必要cookie；09/10分页和read MAX。 | GET /api/chat/conversations/[id]与POST /api/chat/conversations/[id]/read，访客范围/稳定分页。 | 1) 调用方/接线点：真实GET/read handlers→cookie范围repo；仅本人，afterSeq升序max100，页间插入后补齐ID恰一次，read MAX不越lastSeq、不回退，轮询仅receipt不标用户read；猜ID/seq/email无权（E-19、E-34、E-77、E-79）。2) 先以已完成POST conversations真实存首消息，再记录retainUntil/lastActivityAt；反复GET/POST read前后90d截止不变；复用M4-T8期限前置，过期cookie请求401且保留中的消息记录与正文不变（E-85）。 | 1d |
 | M4-T3 | 查询当前授权运营的收件箱及读状态 | M4 | M4-T2、M3-T1 | 真实聊天事实与M3当前角色；09/10共享聊天范围及运营read cursor。 | GET /api/admin/chat/conversations、GET /api/admin/chat/conversations/[id]、POST /api/admin/chat/conversations/[id]/read。 | 1) 调用方/接线点：真实后台read handlers→requireAdmin(ADMIN/SALES)→inbox服务；未登录/EDITOR/撤权账号/访客直接读取不返回正文；当前角色每次重验、不会凭隐藏按钮放行（E-19、E-32、E-78）。2) 列表快照按updatedAt/id游标、正文seq分页max100，插页消息完整恰一次；本人read MAX不影响另一运营游标，未展示的新seq仍未读；真实queued/sending/sent/failed/unknown/disabled通知独立返回，不改received（E-34、E-35、E-79）。3) GET/read/通知不延长90d，cookie失效仅访客401，ADMIN/SALES仍读期内咨询；通知失败不改变收件箱可处理状态（E-41、E-86、E-89）。 | 1d |
 | M4-T4 | 消费持久聊天通知并注册每分钟作业 | M4 | M4-T1、M5-T1、M5-T8 | 原子聊天出箱、M5固定作业基础与现有SMTP安全适配。 | chat-notifications固定job、独立SMTP内容适配/稳定Message-ID、真实每分钟cron；不包含旧mail-queue包装。 | 1) 调用方/接线点：每分钟真实cron POST /api/admin/cron/operations(jobKey=chat-notifications)→registry→持久通知服务；保存后重启仍消费、无Bearer触发拒绝；messageId唯一出箱不因重试增项，通知只收件事实/受保护链接（E-90、E-94）。2) leaseOwner/leaseVersion原子认领并清空requestStartedAt，领取不计次；发送前以同一有效租约CAS写requestStartedAt并递增attempts，该CAS为0行不发送；SMTP事务外20s。清扫与结果写回用同一注入时钟并在取锁后判定：过期且本次标记为空→QUEUED、次数不增且立即可领，非空→UNKNOWN；写回须核status=SENDING、leaseOwner/leaseVersion及lockedUntil>当前时钟；过期＝lockedUntil<=当前时钟，等于即视为已释放，清扫只处理过期行，时钟在取锁后采样；写入方等锁期间跨过期点的写回为0行，旧worker亦不能覆盖新租约；worker确知未调用SMTP按已知失败处理、不记UNKNOWN。未达上限时，隔离SMTP接收后中断→UNKNOWN→重启后复用同stable Message-ID有界重试；首次发送后最多重试3次，最多4次已标记开始的发送尝试，明确允许SMTP重复（E-91、E-92）。3) 失败或未知结果写入时availableAt=该次写入时钟+1m/5m/30m（attempts=1/2/3），隔离测试含延迟清扫，下一档从清扫写入起算；认领与UNKNOWN提升均须attempts<4且availableAt到期；连续4次暂拒时第4次确知失败在同一结果CAS直写FAILED、不经QUEUED且lastErrorCode为脱敏码，另测第4次SMTP接收后写回前中断→UNKNOWN且停止自动重试，两案均无第5次自动尝试，全程最多4次已开始尝试；任何时刻不存在attempts>=4的QUEUED，人为植入该行时不认领、不发送、不自动迁移，按不变量违例检出。SMTP缺配置时仅attempts=0且未标记的QUEUED置DISABLED，不为同一messageId补建通知；已有UNKNOWN与attempts>0的QUEUED在缺配置期间不发送、不提升，状态与availableAt不变，恢复后按到期与上限继续；DISABLED在恢复后保持原状态。不可达/暂拒等真实状态脱敏持久保存，重启按出箱恢复；body/email/token不进通知/日志，失败不撤聊天received，HTTP触发未知不自动再触发（E-35、E-41、E-93）。 | 2d |
-| M4-T5 | 接通访客聊天打开与消息编辑器 | M4 | M4-T10、M4-T15、M1-T8、M5-T6、M5-T7 | M4必要session/首消息/追加/读取API，M1 UI/client基础、既有InquiryWizard。 | ContactChatEntry/ChatContainer/Composer/MessageList，主动打开、首次/后续提交和明确Refresh messages读取；自动同步另由M4-T9交付。 成功收件后的同意门控chat_start生产者，复用M5客户端队列与当前navigationId。 | 1) 入口：主页Request a quote→/[locale]/contact→Contact a person（contact-human-chat）；点开才POST /api/chat/session；Send message（chat-send）调用POST /api/chat/conversations或对应messages，数据源还含GET /api/chat/conversations/[id]；实际点击断言id/seq/receivedAt，成功前不显示received（E-31）。2) 服务可达但无人值守显示Offline message，无在线灯，保存成功文案Received, awaiting human handling且无即时答复承诺；email空/省略可发、非法/超长错误保留消息，关闭未发送草稿不持久化（E-17、E-36、E-38、E-39）。3) 首次cookie401/404或关闭线程时停止旧提交并显示Start a new conversation按钮，不自动把旧草稿发新会话；拒分析照常咨询且网络无第三方脚本（E-40、E-85）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700；后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。 4) 当前导航首次新咨询收件成功且当时有效同意后，POST /api/analytics/events发kind=chat_start、原navigationId、随机eventId/occurredAt及可选已发布productSlug/净化path；同次成功回调/响应重试复用eventId且只计一次。回复、失败、仅开窗口、拒绝/撤回及后补同意不补发历史；事件不含email/body/会话或消息ID/cookie凭据。真实聊天→事件→聚合chatStarts有端到端断言，必要聊天不依赖分析同意（E-40、E-47）。 | 1.5d |
-| M4-T6 | 接通运营收件箱和只读会话页 | M4 | M4-T3、M3-T7、M4-T9 | M4运营读取API、M3后台壳、已完成seq轮询组件。 | /admin/chat、/admin/chat/[id]读容器、实际未读导航/分页/状态；人工发送控制由M4-T14添加。 | 1) 入口：后台Human conversations（admin-chat-link）→/admin/chat→真实行chat-thread-link-{id}→/admin/chat/[id]；数据源GET /api/admin/chat/conversations及id GET/POST read；点击真实持久会话可读body/author，已显示消息才read；新到未展示seq仍未读，筛选分页快照不当增量日志（E-31、E-34、E-79）。2) 复用3s/hidden/退避/单在途组件，切线程取消旧请求且乱序不覆盖；ADMIN/SALES读，EDITOR入口不可见且直达API403，已登录人员角色改EDITOR后下一poll/send测试请求均无body无写，UI清线程/停止计时器；访客threadId/seq/email变更仍无权（E-32、E-76、E-77、E-78）。3) 查询失败不是空items成功态，通知failed/unknown/disabled显示原真实状态且message received不变；不显示客服在线/已读承诺（E-35、E-41）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700；后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。 | 1d |
+| M4-T5 | 接通访客聊天打开与消息编辑器 | M4 | M4-T10、M4-T15、M1-T8、M5-T6、M5-T7 | M4必要session/首消息/追加/读取API，M1 UI/client基础、既有InquiryWizard。 | ContactChatEntry/ChatContainer/Composer/MessageList，主动打开、首次/后续提交和明确Refresh messages读取；自动同步另由M4-T9交付。 成功收件后的同意门控chat_start生产者，复用M5客户端队列与当前navigationId。 | 1) 入口：首页 Chat with us → /[locale]/contact，输入框直接可用，邮件报价默认收起。访客主动打开浮窗或首次发送才 POST /api/chat/session。Send message（chat-send）调用POST /api/chat/conversations或对应messages，数据源还含GET /api/chat/conversations/[id]；实际点击断言id/seq/receivedAt，成功前不显示received（E-31）。2) 服务可用时显示 Live chat，可留言等待人工处理，服务可用与客服在席分别处理，无在线灯，保存成功文案Received, awaiting human handling且无即时答复承诺；email空/省略可发、非法/超长错误保留消息，关闭未发送草稿不持久化（E-17、E-36、E-38、E-39）。3) 首次cookie401/404或关闭线程时停止旧提交并显示Start a new conversation按钮，不自动把旧草稿发新会话；拒分析照常咨询且网络无第三方脚本（E-40、E-85）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700；后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。 4) 当前导航首次新咨询收件成功且当时有效同意后，POST /api/analytics/events发kind=chat_start、原navigationId、随机eventId/occurredAt及可选已发布productSlug/净化path；同次成功回调/响应重试复用eventId且只计一次。回复、失败、仅开窗口、拒绝/撤回及后补同意不补发历史；事件不含email/body/会话或消息ID/cookie凭据。真实聊天→事件→聚合chatStarts有端到端断言，必要聊天不依赖分析同意（E-40、E-47）。 | 1.5d |
+| M4-T6 | 接通运营收件箱和只读会话页 | M4 | M4-T3、M3-T7、M4-T9 | M4运营读取API、M3后台壳、已完成seq轮询组件。 | /admin/inquiries 在线客服收件箱，兼容 /admin/chat、/admin/chat/[id]，实际未读导航/分页/状态；人工发送控制由M4-T14添加。 | 1) 入口：后台在线客服（admin-chat-link）→/admin/inquiries→真实行chat-thread-link-{id}→/admin/inquiries?conversation={id}；数据源GET /api/admin/chat/conversations及id GET/POST read；点击真实持久会话可读body/author，已显示消息才read；新到未展示seq仍未读，筛选分页快照不当增量日志（E-31、E-34、E-79）。2) 复用3s/hidden/退避/单在途组件，切线程取消旧请求且乱序不覆盖；ADMIN/SALES读，EDITOR入口不可见且直达API403，已登录人员角色改EDITOR后下一poll/send测试请求均无body无写，UI清线程/停止计时器；访客threadId/seq/email变更仍无权（E-32、E-76、E-77、E-78）。3) 查询失败不是空items成功态，通知failed/unknown/disabled显示原真实状态且message received不变；不显示客服在线/已读承诺（E-35、E-41）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700；后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。 | 1d |
 | M4-T7 | 注册聊天保留候选与默认拒绝真实清理 | M4 | M4-T3、M5-T1、M5-T8 | 聊天活动/retainUntil、M5固定job和生产清理另行授权边界。 | chat-retention每日cron、只读候选计数、策略version、默认dry-run与授权门禁。 | 1) 调用方/接线点：每日真实cron POST /api/admin/cron/operations(jobKey=chat-retention)→registry→候选查询；无另行保留授权或开关未启用时仅dry-run，真实删除请求拒绝且deletedCount=0，文档/模型/派发不能作授权；隔离库前后行内容hash不变（E-88）。2) 查询候选按90d retainUntil，7d/30d cookie失效不提前选中期内内容，read/轮询/通知不延长期限；结果只计数/安全时间无正文/email，既有询盘730d/分析/备份不纳入查询（E-85、E-86）。 | 1d |
 | M4-T8 | 建立主动联系才签发的必要cookie | M4 | M3-T14、M1-T2 | 共享HTTP/config和ChatSessionDTO；09/10必要会话/同源/期限。 | ChatVisitorSession；POST /api/chat/session及cookie校验/有限touch。 | 1) 调用方/接线点：真实POST /api/chat/session→visitor-session；主动联系才创建随机256bit token/hash库记录，Secure/HttpOnly/SameSite=Lax/Path=/api/chat、无Domain/PII；缺/拒分析不阻止，GET普通网页不签聊天cookie（E-40）。2) 7d闲置/首次30d绝对、等号/撤销即拒，先验有效再touch；有效cookie可复用，无cookie结果未知不自动循环创建，相同email不恢复旧session；精确Origin和10次/10min cookie、20次/10min IP-HMAC限流生效（E-85）。 | 1d |
 | M4-T9 | 集成聊天轮询、断网重试与失权停止 | M4 | M4-T5、M4-T11 | M4-T5实际访客UI、全部消息API，09/10 seq与1/2/4/8/16/30s协议。 | chat-poller与ChatContainer真实装配；3s同步、原key消息重试、失效/断网分支。 | 1) 入口：/contact联系人工→chat窗口；数据源GET /api/chat/conversations/[id]、POST messages/read；可见正常3s、hidden零轮询、恢复即补页，单在途，慢网失败退避1/2/4/8/16/30s；乱序/跨页插入每ID恰一次、seq不退、read仅实际可见最大完整seq（E-76、E-77）。2) 实际服务成功存消息后截断响应，UI待确认保留原UUID/body/email，点chat-retry重发原payload返回原receipt；运营实际GET只有一消息/出箱一条；未落库断网草稿仅标签页内存、刷新不承诺恢复（E-18、E-37、E-38）。3) cookie过期/撤销及运营角色撤权后下一poll和send均服务器拒绝且无正文/无写；改threadId/seq/email不能越权，UI停止定时器和旧发送、保留当前草稿并显示明确新咨询，不自动换UUID或跨线程重发（E-78、E-85）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700；后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。 | 1.5d |
@@ -63,8 +63,8 @@
 | M4-T11 | 保存真实人工回复并关闭咨询 | M4 | M4-T3、M4-T10 | M4-T3运营权限/读取与M4-T10消息追加。 | POST /api/admin/chat/conversations/[id]/messages、PATCH /api/admin/chat/conversations/[id]；当前作者、双端同步的 authors 和关闭CAS。 | 1) 调用方/接线点：真实ADMIN/SALES message handler→当前身份→共享消息追加；author来自session，两人并发回复各保留唯一seq和作者，重复UUID同载荷只一条，客户端自报author不采信（E-33）。2) 访客POST保存后运营GET实际读取、POST人工回复后访客GET读到相同body/作者，整个过程无AI自动回复；先落库才received。双端按10节 authors 对应本页两名真实作者及正文，核对跨页隔离（E-16、E-31、E-33）。3) close以expectedVersion CAS，竞争只有匹配者成功，关闭后访客/人工消息409；撤权后下一poll/send均无正文无写入，threadId/seq/email篡改不得读他人（E-32、E-78）。CI 的 PostgreSQL 17 步骤须实际运行运营写入 HTTP 用例，逐文件核验有通过用例且零跳过。 | 1d |
 | M4-T12 | 注册既有邮件队列真实POST调度 | M4 | M5-T1、M5-T8 | 现有mail-queue handler/worker、mail gate、M5 JobState；不修改旧邮件状态协议。 | 既有POST /api/admin/cron/mail-queue每分钟cron与同源固定JobState摘要。 | 1) 调用方/接线点：deploy/cron.nbshiyan每分钟POST旧mail-queue→既有mail gate/Bearer→worker，重启后受控SMTP实际消费已提交邮件；原stale/sent/failed/deferred/dropped字段不改，不以GET预取触发（E-94）。2) GET/POST兼容入口共享租约/JobState摘要，HTTP超时不自动重放或换方法探测，SMTP结果未知保留旧unknown_delivery协议；无权限/未启用不发信，失败不冒SENT（E-35、E-41）。终态写回只在同一事务内以完整守卫（id/status/attempts/redactedAt=null）单条CAS完成，attempt 取自本次领取；提交未确认不重放、不计数。队列领取/处理受整轮预算约束，数据库收尾用独立短窗且不占用告警截止；告警调用前按正常 budget deadline 自查，过期则跳过；检查到调用非原子，不承诺 sendMail 的实际起始时刻。 | 0.5d |
 | M4-T13 | 在隔离授权策略下原子匿名化过期咨询 | M4 | M4-T7、M4-T11、M4-T4、M4-T9 | M4-T7保留策略/固定job、M4-T11真实活动写入与09事务再校验。 | retention-service/repo匿名化分支、策略version及新活动竞争保护；仍默认dry-run且不执行生产清理。 | 1) 调用方/接线点：既有chat-retention→当前授权策略分支→事务重读lastActivityAt/retainUntil/policyVersion；只用隔离授权数据执行，扫描后新成功收发使旧候选跳过；未变的过期目标正文/email/敏感context匿名化并禁继续回复（E-87）。2) 复用M4-T9隐藏轮询/断网与M4-T4通知重试前置，仅新增retainUntil断言：重复GET刷新、隐藏页轮询、read、SMTP通知重试/回执均不改90d截止，成功保存访客消息或人工回复才推进；cookie到期不级联删内容；外键Restrict，全部咨询匿名化后才回收空session；无明确授权仍拒绝真实写且deletedCount0，既有询盘/分析/恢复/备份不变（E-86、E-88、E-89）。 | 1d |
-| M4-T14 | 在真实双端会话接通人工回复与关闭 | M4 | M4-T6、M4-T11、M4-T4 | M4-T6真实收件页、M4-T11人工写API、M4-T9访客同步、通知job。 | OperatorReplyComposer/关闭控件、访客到运营到访客的真实可操作闭环。 | 1) 入口：访客contact窗口Send→received，运营后台Human conversations→实际会话行→Send reply（operator-chat-send）；数据源POST /api/admin/chat/conversations/[id]/messages及双方GET；点发后真实保存作者body，访客轮询显示同条人工消息，期间无AI生成回复；DB保存失败没有received（E-16、E-31）。2) 两名真实运营并发回复各保留seq/author，点击Close conversation（operator-chat-close）PATCH expectedVersion，冲突读最新不自动改写、关闭后两端发信409；撤权下一send403且无新行；通知失败只改变通知态（E-33、E-35、E-41、E-78）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700；后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。 | 1d |
-| M4-T15 | 移除Tawk接线并说明必要人工咨询 | M4 | M1-T2、M1-T8、M1-T1、M1-T7 | 现有useTawk/FloatingActions/CookieConsent、en/ru隐私内容；第一方必要聊天与可选分析规则。 | Tawk零请求运行接线；公共contact/隐私可见说明、独立聊天开关和保留原询盘/邮箱入口。 | 1) 入口：公共FloatingActions联系控件（floating-human-contact）→/[locale]/contact，页脚Privacy policy→/[locale]/privacy；数据源现有InquiryWizard及本地Privacy messages，不需分析API；拒分析访问两页零Tawk请求/零分析ID，Cookie设置区分必要人工联系与可选分析（E-40）。2) 独立chat关闭时仍能点击既有询盘提交入口/邮箱链接，不自动采购或声称旧2.7GB快照等于现容量；隐私说明7d/30d cookie与90d设计默认但真实清理未启用，不改变既有询盘保留（E-20）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700；后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。 | 0.5d |
+| M4-T14 | 在真实双端会话接通人工回复与关闭 | M4 | M4-T6、M4-T11、M4-T4 | M4-T6真实收件页、M4-T11人工写API、M4-T9访客同步、通知job。 | OperatorReplyComposer/关闭控件、访客到运营到访客的真实可操作闭环。 | 1) 入口：访客contact窗口Send→received，运营后台在线客服→/admin/inquiries 选择真实会话→Enter 或 Send reply（operator-chat-send）；数据源POST /api/admin/chat/conversations/[id]/messages及双方GET；点发后真实保存作者body，访客轮询显示同条人工消息，期间无AI生成回复；DB保存失败没有received（E-16、E-31）。2) 两名真实运营并发回复各保留seq/author，点击Close conversation（operator-chat-close）PATCH expectedVersion，冲突读最新不自动改写、关闭后两端发信409；撤权下一send403且无新行；通知失败只改变通知态（E-33、E-35、E-41、E-78）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700；后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。 | 1d |
+| M4-T15 | 移除Tawk接线并说明必要人工咨询 | M4 | M1-T2、M1-T8、M1-T1、M1-T7 | 现有useTawk/FloatingActions/CookieConsent、en/ru隐私内容；第一方必要聊天与可选分析规则。 | Tawk零请求运行接线；公共contact/隐私可见说明、独立聊天开关和保留原询盘/邮箱入口。 | 1) 入口：公共 FloatingActions 联系控件（floating-human-contact）打开聊天，联系页 /[locale]/contact 直接显示编辑器，页脚Privacy policy→/[locale]/privacy；数据源现有InquiryWizard及本地Privacy messages，不需分析API；拒分析访问两页零Tawk请求/零分析ID，Cookie设置区分必要人工联系与可选分析（E-40）。2) 独立chat关闭时仍能点击既有询盘提交入口/邮箱链接，不自动采购或声称旧2.7GB快照等于现容量；隐私说明7d/30d cookie与90d设计默认但真实清理未启用，不改变既有询盘保留（E-20）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700；后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。 | 0.5d |
 | M5-T1 | 建立JobState租约与代次仓储原语 | M5 | M1-T2 | contract-types、09节JobState和数据库时间/条件更新规则 | job-leases；JobState schema、原子领取/续租/完成与安全状态读取 | 1) 在真实隔离PostgreSQL中并发领取同key只有一项成功，租约90s后可新代次领取；旧owner/generation完成写拒绝，新结果不被旧写覆盖。2) summary只接白名单计数/时间/版本，lastSucceededAt只在成功提交推进，失败保留原成功时间；没有任意脚本执行能力；此原语由M5-T8在生产组合点接入真实作业。 | 1d |
 | M5-T2 | 接通服务端分析同意签名cookie | M5 | M1-T2、M3-T1、M3-T14 | contract-types、M3当前HTTP防护与09节同意cookie规则 | analytics-consent-api；POST /api/analytics/consent及同意验签服务 | 1) 真实HTTP POST /api/analytics/consent在精确同源/限流后解析strict Boolean；首次true签随机ID与版本/原期限cookie，已有有效同版本true响应保留原ID/期限；false/重复false清cookie且不生成身份。2) 伪签名、过期或缺cookie均不能通过同意验证，响应无原始IP/邮箱/正文；此任务只实现后端准入，UI撤回与生产者停采由M5-T7集成。 | 1d |
 | M5-T3 | 以一致快照重算并原子替换日聚合 | M5 | M5-T6、M5-T1、M5-T9 | analytics-ingest、job-leases、analytics-settings-domain及完整原始覆盖边界 | analytics-aggregate；AnalyticsDaily日/产品聚合服务与watermark发布 | 1) 真Postgres同一重复事件仅计一次，聚合固定RepeatableRead快照/cutoff，新到事件留下一轮；同navigationId去重，整组目标日数据与watermark一次事务替换，进程中断保留上组（E-80、E-81）。2) 并发旧generation或旧timezoneRevision提交拒绝；只重算dayStart不早于完整原始覆盖起点的日，48h迟到重算该日，超范围保留原完整值并返回partial/unavailable及原口径，不延长原始保留、不用残片变小（E-82、E-83）。3) 聚合按站点IANA左闭右开日计算23/25小时DST及午夜单归属；变时区只用仍保留事件重算，30天外保留原标签/不可重算状态（E-56、E-57、E-58）。本服务由M5-T8接真实5分钟调度。 | 2d |
````

### 05-附录/23-变更记录.md

````diff
--- before/05-附录/23-变更记录.md
+++ after/05-附录/23-变更记录.md
@@ -5,3 +5,4 @@
 | 1.0 | 2026-10-19 | 首版24节开发规格、105条边界、78项任务及源驱动阅读器/知识库；明确恢复PR基线、品牌/媒体、账号、人工聊天、分析和运维来源 | 网站改版及运营能力升级；本地文档交付与产品实施分开验收 | 1-20 |
 | 1.1 | 2026-10-19 | 用户复查补齐旧后台视觉覆盖、公司图稿制作与Web消费；新增6任务和6边界，合计84任务/111边界/23路由模式，纠正SSR目录来源及真实3D加载口径 | 原有范围的责任和验收漏项修正，沿用已选StyleKit方向 | 6,19-22 |
 | 1.2 | 2026-10-24 | 新增 M7-T10：zod 3 升到不低于 4.6.6 并删除 GHSA-mrhx-c7xc-m3w5 临时豁免，到期日 2026-11-30 | 修复只在 zod 4.x，本次不迁移；到期后依赖扫描必须重新失败 | DEP-AUDIT-1 |
+| 1.3 | 2026-12-26 | 前台咨询直接进入人工聊天，后台原询盘入口改为在线客服。历史询盘与邮件报价独立保留。交接工具迁至 3.11.3，明确 23 条路由与页面归属，保留原批次、返工与遗留事项 | 访客直接提问，客服在同一会话回复 | C-01、C-02、7、15 |
````

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -2031,7 +2031,9 @@
         "e2e/run-auth.ts",
         "playwright.config.ts",
         "scripts/e2e-edge-auth.ts",
-        "tests/e2e-run-auth.test.ts"
+        "tests/e2e-run-auth.test.ts",
+        "e2e/inquiry.spec.ts",
+        "e2e/visitor-media-integration.spec.ts"
       ],
       "wiring": [
         "frontendRoutes"
@@ -4583,7 +4585,8 @@
         "e2e/admin-legacy-specs-visual.spec.ts",
         "tests/evidence/admin-legacy-inquiries-mail.spec.ts",
         "tests/evidence/mail-evidence.config.ts",
-        "tests/evidence/local-smtp.mjs"
+        "tests/evidence/local-smtp.mjs",
+        "src/lib/navigation/routes.ts"
       ],
       "wiring": []
     },
@@ -7222,7 +7225,15 @@
         "src/lib/client/chat.ts",
         "messages/en.json",
         "messages/ru.json",
-        "e2e/chat-human-roundtrip.spec.ts"
+        "e2e/chat-human-roundtrip.spec.ts",
+        "src/app/admin/inquiries/page.tsx",
+        "src/components/admin/chat/ChatWorkspace.tsx",
+        "src/app/admin/chat/chat.css",
+        "src/components/admin/AdminShell.tsx",
+        "src/lib/navigation/routes.ts",
+        "src/components/admin/chat/InboxContainer.tsx",
+        "e2e/product-contact.spec.ts",
+        "e2e/visitor-consultation-integration.spec.ts"
       ],
       "wiring": [
         "frontendRoutes"
@@ -7947,7 +7958,22 @@
         "src/lib/navigation/routes.ts",
         "messages/en.json",
         "messages/ru.json",
-        "e2e/chat-visitor-composer.spec.ts"
+        "e2e/chat-visitor-composer.spec.ts",
+        "src/app/[locale]/contact/page.tsx",
+        "src/app/[locale]/contact/contact-chat.css",
+        "src/app/globals.css",
+        "src/components/chat/ProductChatEntry.tsx",
+        "src/components/quote/QuoteProvider.tsx",
+        "src/components/quote/FloatingActions.tsx",
+        "src/components/quote/InquireProductLink.tsx",
+        "e2e/contact-chat-switch.spec.ts",
+        "e2e/contact-email-jump.spec.ts",
+        "e2e/chat-consent-migration.spec.ts",
+        "e2e/consent-writes.spec.ts",
+        "tests/inquiry-a11y-308.test.ts",
+        "e2e/home-media.spec.ts",
+        "e2e/seo.spec.ts",
+        "tests/about-350.test.ts"
       ],
       "wiring": [
         "frontendRoutes",
@@ -8154,7 +8180,10 @@
         "e2e/admin-login-ui.spec.ts",
         ".github/workflows/ci.yml",
         "tests/stats-route.test.ts",
-        "tests/stats-reliability.test.ts"
+        "tests/stats-reliability.test.ts",
+        "src/app/admin/inquiries/page.tsx",
+        "src/components/admin/chat/ChatWorkspace.tsx",
+        "e2e/operator-inbox.ts"
       ],
       "wiring": [
         "frontendRoutes"
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 本次升级与原任务

本次升级使用独立分支 `task/INQUIRY-CHAT`，复用 M4-T14 的接口和测试。原任务已由 PR #592 合并。历史契约与本次条款的差异以同名 JSON 保存。当前复核进度从交接台读取。
