# 文档补丁 M7T2-CI-SESSION-605

任务：M7-T2
原分支：task/M7-T2
原 PR：605
依据：第17节真实会话终验和实施/复核裁决均要求专用 PostgreSQL 17 与 standalone CI 门禁。为两套具名测试登记必需工作流支撑路径。

## 差异与复验范围

- M3-T25：definition、effectivePaths
- M7-T10：上游契约变化或本次审查目标
- M7-T2：definition、effectivePaths
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -3493,7 +3493,9 @@
       ],
       "stage": "integration",
       "wiring": [],
-      "supportPaths": [],
+      "supportPaths": [
+        ".github/workflows/ci.yml"
+      ],
       "outputPaths": [
         "e2e/admin-session-integration.spec.ts",
         "tests/admin-session-http-integration.test.ts",
@@ -4141,8 +4143,17 @@
         }
       ],
       "supportPaths": [
+        ".github/workflows/ci.yml",
+        "e2e/admin-about-images.spec.ts",
         "e2e/admin-legacy-settings-users-visual.spec.ts",
-        "tests/admin-legacy-settings-users-style.test.ts"
+        "tests/about-images-350.test.ts",
+        "tests/admin-enroll-347-fe.test.ts",
+        "tests/admin-enroll-link-panel-347.test.ts",
+        "tests/admin-legacy-settings-users-style.test.ts",
+        "tests/admin-p3-350.test.ts",
+        "tests/admin-settings-qa-373.test.ts",
+        "tests/stats-reliability.test.ts",
+        "tests/stats-route.test.ts"
       ],
       "stage": "integration",
       "wiring": [],
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M7-T2：终验真实会话跨路径持久与撤销
沿用分支 task/M7-T2、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：403a202c29b775002b1e76b5dff42b50311bc0090b24459b732bca37ccd74592
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 真实登录并核rememberDevice=false的2h活动滑动
实际活动POST /api/admin/account/session/activity写Set-Cookie续期而SSR只读不冒称已续
记住设备7d闲置与30d绝对边界的HTTP测试拒绝等号/过期，连续活动不越30d（E-01、E-02、E-69、E-71）。2) 有效记住cookie关闭重开同浏览器可恢复
分别实际改密码、重置验证器、退出所有设备、撤销设备、禁用/改sv后旧cookie下一真实受保护HTTP被拒，刷新不复活
普通Auth.js signOut同步撤销sid，数据库不可校验时拒绝
mode非法/未启用totp/非空recoveryCode均通用登录失败（E-03、E-04、E-70、E-96）。
有效范围：
.github/workflows/ci.yml
docs/acceptance/admin-session/
e2e/admin-session-integration.spec.ts
tests/admin-session-http-integration.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M7-T2:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
