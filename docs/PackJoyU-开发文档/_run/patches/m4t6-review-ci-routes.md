# 文档补丁 m4t6-review-ci-routes

任务：M4-T6
原分支：task/M4-T6
原 PR：584
依据：已上线聊天页须与中央角色表、安全回跳、登录和停机页既有回归一致。17节要求运营收件箱浏览器回归可在 CI 运行，保留 A3 精确收集分区。

## 差异与复验范围

- M2-T8：上游契约变化或本次审查目标
- M4-T14：上游契约变化或本次审查目标
- M4-T6：definition、effectivePaths
- M7-T1：上游契约变化或本次审查目标
- M7-T10：上游契约变化或本次审查目标
- M7-T4：上游契约变化或本次审查目标
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -1994,7 +1994,14 @@
         "src/lib/navigation/routes.ts",
         "messages/en.json",
         "messages/ru.json",
-        "e2e/chat-operator-inbox.spec.ts"
+        "e2e/chat-operator-inbox.spec.ts",
+        "src/lib/server/admin/layout-gate.ts",
+        "src/lib/admin/safe-callback.ts",
+        "tests/admin-login-form.test.ts",
+        "tests/admin-page-outage.test.ts",
+        "e2e/admin-login-ui.spec.ts",
+        ".github/workflows/ci.yml",
+        "tests/stats-route.test.ts"
       ],
       "outputPaths": [
         "src/app/admin/chat/",
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M4-T6：接通运营收件箱和只读会话页
沿用分支 task/M4-T6、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：ae5b2750f1f184277622bd1316199d6a54ae8c860bbc3d6dfec31a83f7d0bbc4
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 入口：后台Human conversations（admin-chat-link）→/admin/chat→真实行chat-thread-link-{id}→/admin/chat/[id]
数据源GET /api/admin/chat/conversations及id GET/POST read
点击真实持久会话可读body/author，已显示消息才read
新到未展示seq仍未读，筛选分页快照不当增量日志（E-31、E-34、E-79）。2) 复用3s/hidden/退避/单在途组件，切线程取消旧请求且乱序不覆盖
ADMIN/SALES读，EDITOR入口不可见且直达API403，已登录人员角色改EDITOR后下一poll/send测试请求均无body无写，UI清线程/停止计时器
访客threadId/seq/email变更仍无权（E-32、E-76、E-77、E-78）。3) 查询失败不是空items成功态，通知failed/unknown/disabled显示原真实状态且message received不变
不显示客服在线/已读承诺（E-35、E-41）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700
后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。
有效范围：
.github/workflows/ci.yml
e2e/admin-login-ui.spec.ts
e2e/chat-operator-inbox.spec.ts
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
src/components/admin/chat/InboxContainer.tsx
src/components/admin/chat/ThreadContainer.tsx
src/components/layout/SiteFooter.tsx
src/components/layout/SiteHeader.tsx
src/i18n/navigation.ts
src/i18n/routing.ts
src/lib/admin/safe-callback.ts
src/lib/client/chat-poller.ts
src/lib/client/chat.ts
src/lib/navigation/routes.ts
src/lib/server/admin/layout-gate.ts
src/lib/server/admin/page-access.ts
tests/admin-login-form.test.ts
tests/admin-page-outage.test.ts
tests/stats-route.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M4-T6:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
