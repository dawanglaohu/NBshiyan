# 文档补丁 M6-T7-R1-ci-entry

任务：M6-T7
原分支：task/M6-T7
原 PR：581
依据：真实来源回归需进入 A3 收集与独立执行，补足共享门禁路径，并明确既有后台登录至看板的验收入口。

## 差异与复验范围

- M6-T7：definition、effectivePaths、task
- M7-T10：上游契约变化或本次审查目标
- M7-T3：上游契约变化或本次审查目标
- M7-T7：上游契约变化或本次审查目标
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### 04-执行/19-模块任务拆分.md

````diff
--- before/04-执行/19-模块任务拆分.md
+++ after/04-执行/19-模块任务拆分.md
@@ -83,7 +83,7 @@
 | M6-T4 | 交付可导航的核心数据看板页面 | M6 | M6-T6、M3-T7 | stats-core、后台壳、07页面入口与11样式密度 | stats-base-ui；后台stats-link、日期/产品/刷新与核心指标页面 | 1) 真登录后点击后台壳stats-link到/admin/stats；日期/产品/刷新控件发真实GET /api/admin/stats并渲染对应core DTO，授权浏览器/PV/产品/3D有真实来源，样本数与时区标签可见（E-61、E-63）。2) ADMIN/SALES/EDITOR页面仅呈其权限来源，直接请求越权仍403且响应不含隐藏计数；1920×1080、1440×900、390×844以真实会话留GIF与density=7/gutter16/gap16/pad16报告，work面按D1-D6且手机保留真实n/a（E-66）。 | 1.5d |
 | M6-T5 | 接入HTTP和邮件可靠性来源 | M6 | M6-T6、M4-T4 | stats-core、M3真实ApiDailyCounter、MailMessage与ChatNotification状态 | stats-reliability；明确覆盖的HTTP与通知计数适配器 | 1) 对已接线API产生真实2xx/5xx响应后GET /api/admin/stats的http来源，分母为同范围真实requestCount且错误为5xx；覆盖标签仅本轮instrumented routes，无分母为null、未接入为not_connected，禁止声称全站错误率（E-64）。2) 通过真实通知作业产生queued/sending/sent/failed/unknown结果，mail来源按真实尝试/SMTP接受计数，不把排队或咨询received算投递；某来源查询失败保留其原成功时间/旧值或显示无旧值失败，其他来源继续成功（E-51、E-52、E-53、E-64、E-67）。 | 1.5d |
 | M6-T6 | 接通受角色限制的真实统计HTTP入口 | M6 | M6-T1、M5-T4 | stats-query-rules、现行requireAdmin与scope、10 GET stats契约 | stats-core；GET /api/admin/stats与生产组合注册 | 1) 真实登录后GET /api/admin/stats→route→ops查询真实聚合，核HTTP状态、DTO与数据时间；同意→真实页面/产品访问→真实GLB start/terminal→已注册五分钟作业提交后，逐项核当日授权浏览器、PV、产品归因、3D次数，核心来源不能固定返回或未接入（E-61）。3D耗时均值须携有效终态样本数samples，耗时无样本时均值为null；成功率以同意后真实start为分母，零成功与无样本的输出按09节、E-63及M6-T1既有口径逐项核对，samples不作成功率分母。DTO须与M6-T1同源，不得用0冒充未知值，不得对每日均值再平均。2) 未登录401；ADMIN全来源、SALES既有业务范围、EDITOR仅公开流量/产品/3D；直接请求敏感系统来源403，混合来源在查询前裁剪且无隐藏计数（E-66）。3) 切换有效时区后返回当前revision与重算状态，仅保留期完整覆盖可重算；超30天历史保留原标签或明确不可重算，不拼接趋势；不同浏览器时区同站点日一致（E-55、E-58）。读取口径：M5-T12 新表与旧 rollup 按阶段合并不双计；product pageViews 返回 no_data 不填 0；0% 按 start 分母；M6 分类按 site 行＋day-state＋live marker（live/consumed 缺键按 0 比较），旧 revision 用行内 timezone；覆盖起点前 no_data/partial。 | 1.5d |
-| M6-T7 | 完成看板逐源状态与故障呈现 | M6 | M6-T4、M6-T2、M6-T5、M6-T3 | stats-base-ui、business/reliability/ops来源及10状态DTO | stats-ui；SourceCard状态、独立时间、趋势覆盖与安全重试 | 1) 从/admin/stats的真实GET响应分别验成功0、no_data、not_connected、无旧值query_failed、有旧值stale、单来源失败和重算partial；每源保留原dataThrough/lastSucceededAt，失败刷新不更新旧数据时间，其他指标可继续读取（E-49、E-50、E-51、E-52、E-53、E-67）。2) 查询成功但没有事件接收链路证据时，仅显示实际配置/最近接收/查询结果与未知或最后已知时间；零流量不产生健康心跳或全链路正常徽标（E-54）。3) 三尺寸真实页面复验D1-D6和可辨时间/来源标签、键盘刷新，保存GIF；手动刷新仅GET stats，不调cron/备份/发信。 | 1.5d |
+| M6-T7 | 完成看板逐源状态与故障呈现 | M6 | M6-T4、M6-T2、M6-T5、M6-T3 | stats-base-ui、business/reliability/ops来源及10状态DTO | stats-ui；SourceCard状态、独立时间、趋势覆盖与安全重试 | 1) 从/admin/stats的真实GET响应分别验成功0、no_data、not_connected、无旧值query_failed、有旧值stale、单来源失败和重算partial；每源保留原dataThrough/lastSucceededAt，失败刷新不更新旧数据时间，其他指标可继续读取（E-49、E-50、E-51、E-52、E-53、E-67）。2) 查询成功但没有事件接收链路证据时，仅显示实际配置/最近接收/查询结果与未知或最后已知时间；零流量不产生健康心跳或全链路正常徽标（E-54）。3) 从既有 /admin-login 完成真实登录，经后台侧栏「数据看板」进入 /admin/stats；三尺寸真实页面复验D1-D6和可辨时间/来源标签、键盘刷新，保存GIF；手动刷新仅GET stats，不调cron/备份/发信。 | 1.5d |
 | M7-T1 | 终验公开媒体与3D访客路径 | M7 | M1-T5、M2-T5、M2-T8 | docs/brand-media/static/selected-media-release.json与M1-T6/M1-T9实际发布清单、来源/帧报告、首页现有BRAND_MEDIA及产品GLB链；参考原件仅历史核对 | visitor-media-acceptance；真实访客浏览GIF与媒体来源终验报告 | 1) 先核docs/brand-media/static/selected-media-release.json的选定成品；en/ru首页点产品入口，加载真实GLB、拖动/复位并核productSlug和询盘入口；视频用选定v3及对应帧海报，工业场景用确认PNG/GIF，核src/网络文件SHA与选定发布清单一致，不加载旧参考附件/hero。回归暂停、隐藏/减少动态，1920/1440/390无媒体遮挡操作（E-21、E-24、E-104）。2) 复核M1对选定工业GIF的361帧品牌/透视、每帧时序/顺序、30.08秒/无限循环及同尺寸暂停帧；保留原附件SHA，只把旧原件作历史/时序证据，不强制新场景与参考画面相同；不用候选标（E-26、E-30）。3) 核实际授权渠道的输入/调用或软件操作/输出/SHA与成品证据；用Dot才核对应调用，未用不能否定已有授权成品。缺必需产物/核验逐项保持未完成，不补造渠道；PNG/GIF的已确认不代表公司工程/事实已完成（E-29、E-111）。 | 1.5d |
 | M7-T2 | 终验真实会话跨路径持久与撤销 | M7 | M3-T8、M3-T6、M3-T10、M3-T11、M3-T13 | 设备/API/UI及Auth.js锁定版本、17真实会话检查 | session-acceptance；初登/活动刷新/SSR/退出与浏览器恢复证据 | 1) 真实登录并核rememberDevice=false的2h活动滑动；实际活动POST /api/admin/account/session/activity写Set-Cookie续期而SSR只读不冒称已续；记住设备7d闲置与30d绝对边界的HTTP测试拒绝等号/过期，连续活动不越30d（E-01、E-02、E-69、E-71）。2) 有效记住cookie关闭重开同浏览器可恢复；分别实际改密码、重置验证器、退出所有设备、撤销设备、禁用/改sv后旧cookie下一真实受保护HTTP被拒，刷新不复活；普通Auth.js signOut同步撤销sid，数据库不可校验时拒绝；mode非法/未启用totp/非空recoveryCode均通用登录失败（E-03、E-04、E-70、E-96）。 | 1.5d |
 | M7-T3 | 终验同意到分析看板及统计日界线 | M7 | M5-T5、M5-T4、M6-T7、M2-T4、M5-T11、M5-T10、M2-T7 | analytics-ingest/aggregate/retention、真实产品event与最终stats-ui | analytics-acceptance；真实采集聚合、时区与保留授权链报告 | 1) 从真实同意控件→真实页面/产品/GLB start与唯一终态→计划聚合提交→/admin/stats读取同productSlug/viewId来源；拒绝或撤回不采集，成功率只用授权start，真实失败/超时不算success，无样本null且均值带samples（E-42、E-61、E-63）。分别核验耗时均值的samples与无样本null，以及成功率的零成功/无样本边界；按09节、E-63及M6-T1既有口径判定，成功率分母仅为同意后真实start，耗时samples不作成功率分母；结果与M6-T1/M6-T6同源。2) 专用PG与HTTP链覆盖DST23/25小时、午夜、48h迟到、同revision快照以及旧租约晚提交被拒；时区改变不拼接超原始覆盖趋势；原始30d/聚合13月候选边界可测，生产无保留授权时请求真实清理被拒且删除0（E-48、E-56、E-81、E-88）。终验读取口径：按阶段合并新旧聚合不双计；product pageViews no_data、0% 按 start 分母、live/consumed 缺键按 0 比较；旧 revision 用行内 timezone。 | 2d |
````

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -3338,7 +3338,11 @@
       ],
       "stage": "integration",
       "wiring": [],
-      "supportPaths": [],
+      "supportPaths": [
+        ".github/workflows/ci.yml",
+        "tests/stats-route.test.ts",
+        "tests/stats-reliability.test.ts"
+      ],
       "outputPaths": [
         "src/components/admin/stats/SourceCard.tsx",
         "src/components/admin/stats/StatsContainer.tsx",
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M6-T7：完成看板逐源状态与故障呈现
沿用分支 task/M6-T7、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：beafd9b27dd749dd8c86bfcb5161cf288b9bf2d674d12e0b91074d138b1b0f2b
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 从/admin/stats的真实GET响应分别验成功0、no_data、not_connected、无旧值query_failed、有旧值stale、单来源失败和重算partial
每源保留原dataThrough/lastSucceededAt，失败刷新不更新旧数据时间，其他指标可继续读取（E-49、E-50、E-51、E-52、E-53、E-67）。2) 查询成功但没有事件接收链路证据时，仅显示实际配置/最近接收/查询结果与未知或最后已知时间
零流量不产生健康心跳或全链路正常徽标（E-54）。3) 从既有 /admin-login 完成真实登录，经后台侧栏「数据看板」进入 /admin/stats
三尺寸真实页面复验D1-D6和可辨时间/来源标签、键盘刷新，保存GIF
手动刷新仅GET stats，不调cron/备份/发信。
有效范围：
.github/workflows/ci.yml
e2e/stats-source-states.spec.ts
src/components/admin/stats/SourceCard.tsx
src/components/admin/stats/StatsContainer.tsx
src/components/admin/stats/StatsTrend.tsx
tests/stats-reliability.test.ts
tests/stats-route.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M6-T7:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
