# 文档补丁 M7-T7-stats-retry-support

任务：M7-T7
原分支：task/M7-T7
原 PR：586
依据：首轮隔离 Chromium 在 e2e/stats-source-states.spec.ts:202 复现正常收件箱轮询混入统计重试断言。仅纳入这一个既有测试为支持路径，保留原业务验收、独立轮询和写操作约束。

## 差异与复验范围

- M7-T10：definition、effectivePaths
- M7-T7：definition、effectivePaths
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -3647,7 +3647,9 @@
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
@@ -3782,7 +3784,9 @@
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

# 继续原任务 M7-T7：终验运维来源与通知重启消费
沿用分支 task/M7-T7、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：ccbfb1a16ea659423236e05476d40c301978c303c03e51f03f126cf4a954aef4
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 隔离SMTP接收真实聊天通知，核attempt/sent/failed/unknown与HTTP计数的明确覆盖
停止单辅助来源后stats保留原成功时间/旧值或未接入且核心继续可读，未验证备份不标可恢复（E-64、E-65、E-67）。2) 直接以未登录/EDITOR会话调用人工通知相关受保护入口被拒，cron仅Bearer
chat-notifications独立受限适配器不扩旧mail UI，实际cron每分钟登记，保存消息后重启并等待计划消费持久出箱
不能只手动调HTTP或写空注册，保存received不受通知失败回滚（E-94）。
有效范围：
docs/acceptance/operations/
e2e/operations-sources-integration.spec.ts
e2e/stats-source-states.spec.ts
tests/chat-notification-restart.integration.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M7-T7:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
