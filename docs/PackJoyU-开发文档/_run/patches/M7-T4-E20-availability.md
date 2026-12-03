# 文档补丁 M7-T4-E20-availability

任务：M7-T4
原分支：task/M7-T4
原 PR：602
依据：第13节 E-20、第19节要求实际停用访客聊天。当前产品、联系页及访客写入口未读取独立可用性配置，补齐必要支持路径并保留专项浏览器验收。

## 差异与复验范围

- M3-T13：definition、effectivePaths
- M7-T10：上游契约变化或本次审查目标
- M7-T2：上游契约变化或本次审查目标
- M7-T4：definition、effectivePaths、task
- M7-T5：上游契约变化或本次审查目标
- M7-T6：上游契约变化或本次审查目标
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### 04-执行/19-模块任务拆分.md

````diff
--- before/04-执行/19-模块任务拆分.md
+++ after/04-执行/19-模块任务拆分.md
@@ -87,7 +87,7 @@
 | M7-T1 | 终验公开媒体与3D访客路径 | M7 | M1-T5、M2-T5、M2-T8 | docs/brand-media/static/selected-media-release.json与M1-T6/M1-T9实际发布清单、来源/帧报告、首页现有BRAND_MEDIA及产品GLB链；参考原件仅历史核对 | visitor-media-acceptance；真实访客浏览GIF与媒体来源终验报告 | 1) 先核docs/brand-media/static/selected-media-release.json的选定成品；en/ru首页点产品入口，加载真实GLB、拖动/复位并核productSlug和询盘入口；视频用选定v3及对应帧海报，工业PNG/GIF按选定清单复核归档；网页按04节核实际播放的工业MP4及响应式WebP，核src/网络文件SHA与各自发布记录一致，不加载旧参考附件/hero。回归暂停、隐藏/减少动态，1920/1440/390无媒体遮挡操作（E-21、E-24、E-104）。2) 复核M1对选定工业GIF的361帧品牌/透视、每帧时序/顺序、30.08秒/无限循环及同尺寸暂停帧；保留原附件SHA，只把旧原件作历史/时序证据，不强制新场景与参考画面相同；不用候选标（E-26、E-30）。3) 核实际授权渠道的输入/调用或软件操作/输出/SHA与成品证据；用Dot才核对应调用，未用不能否定已有授权成品。缺必需产物/核验逐项保持未完成，不补造渠道；PNG/GIF的已确认不代表公司工程/事实已完成（E-29、E-111）。 | 1.5d |
 | M7-T2 | 终验真实会话跨路径持久与撤销 | M7 | M3-T8、M3-T6、M3-T10、M3-T11、M3-T13 | 设备/API/UI及Auth.js锁定版本、17真实会话检查 | session-acceptance；初登/活动刷新/SSR/退出与浏览器恢复证据 | 1) 真实登录并核rememberDevice=false的2h活动滑动；实际活动POST /api/admin/account/session/activity写Set-Cookie续期而SSR只读不冒称已续；记住设备7d闲置与30d绝对边界的HTTP测试拒绝等号/过期，连续活动不越30d（E-01、E-02、E-69、E-71）。2) 有效记住cookie关闭重开同浏览器可恢复；分别实际改密码、重置验证器、退出所有设备、撤销设备、禁用/改sv后旧cookie下一真实受保护HTTP被拒，刷新不复活；普通Auth.js signOut同步撤销sid，数据库不可校验时拒绝；mode非法/未启用totp/非空recoveryCode均通用登录失败（E-03、E-04、E-70、E-96）。 | 1.5d |
 | M7-T3 | 终验同意到分析看板及统计日界线 | M7 | M5-T5、M5-T4、M6-T7、M2-T4、M5-T11、M5-T10、M2-T7 | analytics-ingest/aggregate/retention、真实产品event与最终stats-ui | analytics-acceptance；真实采集聚合、时区与保留授权链报告 | 1) 从真实同意控件→真实页面/产品/GLB start与唯一终态→计划聚合提交→/admin/stats读取同productSlug/viewId来源；拒绝或撤回不采集，成功率只用授权start，真实失败/超时不算success，无样本null且均值带samples（E-42、E-61、E-63）。分别核验耗时均值的samples与无样本null，以及成功率的零成功/无样本边界；按09节、E-63及M6-T1既有口径判定，成功率分母仅为同意后真实start，耗时samples不作成功率分母；结果与M6-T1/M6-T6同源。2) 专用PG与HTTP链覆盖DST23/25小时、午夜、48h迟到、同revision快照以及旧租约晚提交被拒；时区改变不拼接超原始覆盖趋势；原始30d/聚合13月候选边界可测，生产无保留授权时请求真实清理被拒且删除0（E-48、E-56、E-81、E-88）。终验读取口径：按阶段合并新旧聚合不双计；product pageViews no_data、0% 按 start 分母、live/consumed 缺键按 0 比较；旧 revision 用行内 timezone。 | 2d |
-| M7-T4 | 终验询盘聊天闭环与容量降级 | M7 | M7-T1、M4-T6、M4-T7、M4-T14、M4-T12、M4-T13 | product-contact、访客/运营聊天和现有联系渠道、独立可用性开关 | visitor-acceptance；带产品上下文的询盘/聊天收发及容量边界报告 | 1) 从产品可见联系入口提交真实POST /api/inquiries及POST /api/chat/conversations，核productSlug/持久且不变消息ID；ADMIN/SALES从收件箱回复，访客seq同步收到；网络失败保留当前标签草稿，同UUID重试仅一消息；收件与通知失败独立，拒分析也可咨询（E-16、E-18、E-31、E-37、E-40）。2) 在隔离目标环境实测聊天开启前后内存/并发/延迟并记录限制；不足时实际关闭独立聊天可用性开关并保留可见原联系/询盘入口，前端显示不可用而非虚假在线；不使用旧约2.7GB快照当当前容量，不自动购买扩容（E-20）。 | 1.5d |
+| M7-T4 | 终验询盘聊天闭环与容量降级 | M7 | M7-T1、M4-T6、M4-T7、M4-T14、M4-T12、M4-T13 | product-contact、访客/运营聊天和现有联系渠道、独立可用性开关 | visitor-acceptance；带产品上下文的询盘/聊天收发及容量边界报告 | 1) 从产品可见联系入口提交真实POST /api/inquiries及POST /api/chat/conversations，核productSlug/持久且不变消息ID；ADMIN/SALES从收件箱回复，访客seq同步收到；网络失败保留当前标签草稿，同UUID重试仅一消息；收件与通知失败独立，拒分析也可咨询（E-16、E-18、E-31、E-37、E-40）。2) 在隔离目标环境实测聊天开启前后内存/并发/延迟并记录限制；不足时实际关闭独立聊天可用性开关并保留可见原联系/询盘入口，前端显示不可用而非虚假在线；不使用旧约2.7GB快照当当前容量，不自动购买扩容（E-20）。浏览器终验使用 docs/acceptance/consultation/playwright.config.ts 的隔离套件，记录逐例执行结果。 | 1.5d |
 | M7-T5 | 终验受限恢复与单管理员兜底 | M7 | M7-T6、M3-T9、M3-T11、M3-T18、M3-T20 | 已交付恢复向导/OS-owner CLI、一次性码和受限cookie协议 | admin-acceptance；恢复并发、不可越权及本地兜底证据 | 1) 从独立恢复入口POST /api/auth-admin/recovery/start→enroll→confirm；同码、不同码并发核销不复活已用码，restricted cookie不能访问后台；中断/过期保留旧有效因素，重入返回同URI/期限，新确认才替换因素且必须普通登录（E-10、E-11、E-14）。2) 无第二管理员且恢复码丢失时，隔离服务器OS-owner实际TTY CLI明确target/reason生成permit，隐藏密码预授权只在新TOTP最终确认提交且审计；旧首次绑定reset脚本guard不放宽，匿名浏览器不能签permit/改密码；最终confirm撤销旧会话/旧绑定/旧恢复材料、新恢复码仅展示一次，旧设备下一请求被拒（E-15）。 | 2d |
 | M7-T6 | 终验新鲜本人授权与忘密码隔离 | M7 | M3-T7、M3-T9、M3-T12、M3-T13 | reauth-dialog、单用途ActionGrant、安全变更与受限恢复入口 | fresh-auth-acceptance；新鲜授权/并发核销/无现密码负例报告 | 1) 从真实个人信息操作发POST /api/admin/account/reauth，当前密码+新TOTP才得5min grant；同TOTP步并发最多一成功，同grant并发最多一变更，跨purpose/target/device、过期或撤销后变更均拒且状态未变（E-72、E-73、E-74）。2) 用真实绑定/模式切换入口分别提交错码、过期码、重放与两次并发切换，最终事务重查pending/期限/sv且错误不提交、并发最多一成功，失败后仍有至少一种已验证方式（E-08）。3) 已启用无密码且忘现密码者可正常email+totp登录处理非敏感业务；仅会话或仅TOTP请求reauth及直接敏感变更均被拒且不签普通grant，界面引导独立受限恢复；受限路径只允许新绑定并有审计，HTTP不能写pendingPasswordHash（E-75）。 | 1.5d |
 | M7-T7 | 终验运维来源与通知重启消费 | M7 | M6-T7、M4-T4、M5-T1、M5-T8 | stats-reliability/ops-sources、真实cron与独立聊天SMTP适配器 | operations-acceptance；来源异常及真实通知调度报告 | 1) 隔离SMTP接收真实聊天通知，核attempt/sent/failed/unknown与HTTP计数的明确覆盖；停止单辅助来源后stats保留原成功时间/旧值或未接入且核心继续可读，未验证备份不标可恢复（E-64、E-65、E-67）。2) 直接以未登录/EDITOR会话调用人工通知相关受保护入口被拒，cron仅Bearer；chat-notifications独立受限适配器不扩旧mail UI，实际cron每分钟登记，保存消息后重启并等待计划消费持久出箱；不能只手动调HTTP或写空注册，保存received不受通知失败回滚（E-94）。 | 1.5d |
````

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -1401,7 +1401,11 @@
         "src/lib/client/account.ts",
         "messages/en.json",
         "messages/ru.json",
-        "e2e/admin-signout-all.spec.ts"
+        "e2e/admin-signout-all.spec.ts",
+        "src/components/admin/account/ReauthDialog.tsx",
+        ".github/workflows/ci.yml",
+        "tests/stats-route.test.ts",
+        "tests/stats-reliability.test.ts"
       ],
       "outputPaths": [
         "src/components/admin/account/SignOutAllDevices.tsx"
@@ -3581,7 +3585,24 @@
       ],
       "stage": "integration",
       "wiring": [],
-      "supportPaths": [],
+      "supportPaths": [
+        "src/lib/server/config.ts",
+        "prod-env-check.ts",
+        "src/app/api/chat/session/post.ts",
+        "src/app/api/chat/conversations/route.ts",
+        "src/app/api/chat/conversations/[id]/messages/route.ts",
+        "src/app/[locale]/contact/page.tsx",
+        "src/app/[locale]/contact/HumanContactNotice.tsx",
+        "src/app/[locale]/products/page.tsx",
+        "src/components/three/ProductGallery.tsx",
+        "src/components/chat/ProductChatEntry.tsx",
+        "src/components/chat/ContactChatEntry.tsx",
+        "messages/en.json",
+        "messages/ru.json",
+        "tests/prod-env-check.test.ts",
+        "e2e/contact-chat-switch.spec.ts",
+        "src/app/site/chat-availability.txt/route.ts"
+      ],
       "outputPaths": [
         "e2e/visitor-consultation-integration.spec.ts",
         "docs/acceptance/consultation/"
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M7-T4：终验询盘聊天闭环与容量降级
沿用分支 task/M7-T4、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：b679fd0f973a986e968f17de26033009e2aed4a2e6bca7b39d80c845bfcb8978
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 从产品可见联系入口提交真实POST /api/inquiries及POST /api/chat/conversations，核productSlug/持久且不变消息ID
ADMIN/SALES从收件箱回复，访客seq同步收到
网络失败保留当前标签草稿，同UUID重试仅一消息
收件与通知失败独立，拒分析也可咨询（E-16、E-18、E-31、E-37、E-40）。2) 在隔离目标环境实测聊天开启前后内存/并发/延迟并记录限制
不足时实际关闭独立聊天可用性开关并保留可见原联系/询盘入口，前端显示不可用而非虚假在线
不使用旧约2.7GB快照当当前容量，不自动购买扩容（E-20）。浏览器终验使用 docs/acceptance/consultation/playwright.config.ts 的隔离套件，记录逐例执行结果。
有效范围：
docs/acceptance/consultation/
e2e/contact-chat-switch.spec.ts
e2e/visitor-consultation-integration.spec.ts
messages/en.json
messages/ru.json
prod-env-check.ts
src/app/[locale]/contact/HumanContactNotice.tsx
src/app/[locale]/contact/page.tsx
src/app/[locale]/products/page.tsx
src/app/api/chat/conversations/[id]/messages/route.ts
src/app/api/chat/conversations/route.ts
src/app/api/chat/session/post.ts
src/app/site/chat-availability.txt/route.ts
src/components/chat/ContactChatEntry.tsx
src/components/chat/ProductChatEntry.tsx
src/components/three/ProductGallery.tsx
src/lib/server/config.ts
tests/prod-env-check.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M7-T4:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
