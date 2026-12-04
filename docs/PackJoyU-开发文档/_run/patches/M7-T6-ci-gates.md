# 文档补丁 M7-T6-ci-gates

任务：M7-T6
原分支：task/M7-T6
原 PR：None
依据：PG17 与 A3 固定清单需登记本任务的独立数据库、四条浏览器用例及无跳过执行门禁；当前 GitHub 尚无本任务 PR。

## 差异与复验范围

- M7-T10：上游契约变化或本次审查目标
- M7-T5：上游契约变化或本次审查目标
- M7-T6：definition、effectivePaths
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -3681,7 +3681,11 @@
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
         "e2e/admin-fresh-auth-integration.spec.ts",
         "tests/admin-action-grant-concurrency.db.test.ts",
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M7-T6：终验新鲜本人授权与忘密码隔离
沿用分支 task/M7-T6、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：537add8dbf8eb5f1817a7288d4d3f0ad03f4817136da903b2caada2a03641e8f
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 从真实个人信息操作发POST /api/admin/account/reauth，当前密码+新TOTP才得5min grant
同TOTP步并发最多一成功，同grant并发最多一变更，跨purpose/target/device、过期或撤销后变更均拒且状态未变（E-72、E-73、E-74）。2) 用真实绑定/模式切换入口分别提交错码、过期码、重放与两次并发切换，最终事务重查pending/期限/sv且错误不提交、并发最多一成功，失败后仍有至少一种已验证方式（E-08）。3) 已启用无密码且忘现密码者可正常email+totp登录处理非敏感业务
仅会话或仅TOTP请求reauth及直接敏感变更均被拒且不签普通grant，界面引导独立受限恢复
受限路径只允许新绑定并有审计，HTTP不能写pendingPasswordHash（E-75）。
有效范围：
.github/workflows/ci.yml
docs/acceptance/admin-fresh-auth/
e2e/admin-fresh-auth-integration.spec.ts
tests/admin-action-grant-concurrency.db.test.ts
tests/stats-reliability.test.ts
tests/stats-route.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M7-T6:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
