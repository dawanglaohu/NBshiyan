# 文档补丁 m4t13-retention-test-support

任务：M4-T13
原分支：task/M4-T13
原 PR：583
依据：第17节要求专用 PostgreSQL 17 且零环境跳过。M4-T13 的新并发用例缺少 CI 工作流支持路径。验收 2 明确复用 M4-T9 与 M4-T4，需为两处既有真实场景的 retainUntil 断言登记支持路径。核查并行 PR #582，改动位于不同区段。

## 差异与复验范围

- M4-T13：definition、effectivePaths
- M7-T10：上游契约变化或本次审查目标
- M7-T4：上游契约变化或本次审查目标
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -2322,7 +2322,10 @@
         "src/lib/server/chat/retention-policy.ts",
         "src/lib/server/jobs/registry.ts",
         "src/lib/server/composition.ts",
-        "tests/chat-retention-concurrency.db.test.ts"
+        "tests/chat-retention-concurrency.db.test.ts",
+        ".github/workflows/ci.yml",
+        "e2e/chat-polling-network.spec.ts",
+        "tests/chat-notification-smtp.integration.test.ts"
       ],
       "outputPaths": [
         "src/lib/server/chat/retention-service.ts",
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M4-T13：在隔离授权策略下原子匿名化过期咨询
沿用分支 task/M4-T13、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：9d121be421a4ccd6cf114573e1b8b2566e988ebc201df624c79273f2e1513710
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 调用方/接线点：既有chat-retention→当前授权策略分支→事务重读lastActivityAt/retainUntil/policyVersion
只用隔离授权数据执行，扫描后新成功收发使旧候选跳过
未变的过期目标正文/email/敏感context匿名化并禁继续回复（E-87）。2) 复用M4-T9隐藏轮询/断网与M4-T4通知重试前置，仅新增retainUntil断言：重复GET刷新、隐藏页轮询、read、SMTP通知重试/回执均不改90d截止，成功保存访客消息或人工回复才推进
cookie到期不级联删内容
外键Restrict，全部咨询匿名化后才回收空session
无明确授权仍拒绝真实写且deletedCount0，既有询盘/分析/恢复/备份不变（E-86、E-88、E-89）。
有效范围：
.github/workflows/ci.yml
deploy/cron.nbshiyan
e2e/chat-polling-network.spec.ts
src/auth.ts
src/lib/server/chat/retention-policy.ts
src/lib/server/chat/retention-repo.ts
src/lib/server/chat/retention-service.ts
src/lib/server/composition.ts
src/lib/server/db.ts
src/lib/server/jobs/registry.ts
tests/chat-notification-smtp.integration.test.ts
tests/chat-retention-concurrency.db.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M4-T13:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
