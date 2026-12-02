# 文档补丁 M4-T14-a3-count-tests

任务：M4-T14
原分支：task/M4-T14
原 PR：592
依据：R1 精确收集数由同一工作流及 tests/stats-route.test.ts、tests/stats-reliability.test.ts 联合约束，两处已有计数回归随工作流同步更新。仅补齐这两个文件的支持路径。

## 差异与复验范围

- M2-T8：上游契约变化或本次审查目标
- M4-T14：definition、effectivePaths
- M7-T1：上游契约变化或本次审查目标
- M7-T10：上游契约变化或本次审查目标
- M7-T4：上游契约变化或本次审查目标
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -2395,6 +2395,8 @@
         "frontendRoutes"
       ],
       "supportPaths": [
+        "tests/stats-route.test.ts",
+        "tests/stats-reliability.test.ts",
         ".github/workflows/ci.yml",
         "src/components/admin/chat/ThreadContainer.tsx",
         "src/lib/client/chat.ts",
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M4-T14：在真实双端会话接通人工回复与关闭
沿用分支 task/M4-T14、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：0bf02f03b159919f85f07257e37a0661f5ddbdfd681c0c889474edc03f20a422
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 入口：访客contact窗口Send→received，运营后台Human conversations→实际会话行→Send reply（operator-chat-send）
数据源POST /api/admin/chat/conversations/[id]/messages及双方GET
点发后真实保存作者body，访客轮询显示同条人工消息，期间无AI生成回复
DB保存失败没有received（E-16、E-31）。2) 两名真实运营并发回复各保留seq/author，点击Close conversation（operator-chat-close）PATCH expectedVersion，冲突读最新不自动改写、关闭后两端发信409
撤权下一send403且无新行
通知失败只改变通知态（E-33、E-35、E-41、E-78）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700
后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。
有效范围：
.github/workflows/ci.yml
e2e/chat-human-roundtrip.spec.ts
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
src/components/admin/chat/CloseConversation.tsx
src/components/admin/chat/OperatorReplyComposer.tsx
src/components/admin/chat/ThreadContainer.tsx
src/components/layout/SiteFooter.tsx
src/components/layout/SiteHeader.tsx
src/i18n/navigation.ts
src/i18n/routing.ts
src/lib/client/chat.ts
src/lib/navigation/routes.ts
tests/stats-reliability.test.ts
tests/stats-route.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M4-T14:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
