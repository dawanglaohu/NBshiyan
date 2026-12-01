# 文档补丁 M3-T10-enrollment-review

任务：M3-T10
原分支：task/M3-T10
原 PR：588
依据：第07节首次绑定入口和第17节真实浏览器门禁所需的旧测试、既有界面文案及工作流支持路径漏列。

## 差异与复验范围

- M3-T10：definition、effectivePaths
- M7-T10：definition、effectivePaths
- M7-T2：上游契约变化或本次审查目标
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -1203,7 +1203,14 @@
         "src/lib/navigation/routes.ts",
         "messages/en.json",
         "messages/ru.json",
-        "e2e/admin-enrollment-ui.spec.ts"
+        "e2e/admin-enrollment-ui.spec.ts",
+        "src/lib/admin/enroll.ts",
+        "tests/admin-enroll-p1.test.ts",
+        "tests/admin-enroll-347-fe.test.ts",
+        "e2e/admin-enroll.spec.ts",
+        ".github/workflows/ci.yml",
+        "tests/stats-route.test.ts",
+        "tests/stats-reliability.test.ts"
       ],
       "outputPaths": [
         "src/app/admin-enroll/",
@@ -3782,7 +3789,9 @@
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

# 继续原任务 M3-T10：接通首次绑定表单与一次展示材料
沿用分支 task/M3-T10、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：1dc7eb5812144d86b845b8e6fc0c17af50e1fcd616526fda00bd0cefc0202cdd
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 入口：/admin-login的First authenticator setup（login-enroll）→/admin-enroll
数据源POST /api/auth-admin/enroll、POST /api/auth-admin/enroll/confirm
真实既有token/email/password表单→URI→下一未用新码确认→恢复码一次显示
未确认前无密码开关仍false，绑定错误/过期/重放不变更（E-05、E-08）。2) token/URI/码仅内存，历史fragment读入立即清URL，pagehide清秘密
已确认码不再提交登录，回login用下一步新码完成真实登录
无有效token仅输入email不得绑定（E-10）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700
后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。
有效范围：
.github/workflows/ci.yml
e2e/admin-enroll.spec.ts
e2e/admin-enrollment-ui.spec.ts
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
src/components/admin/auth/LoginForm.tsx
src/components/admin/enroll/EnrollWizard.tsx
src/components/layout/SiteFooter.tsx
src/components/layout/SiteHeader.tsx
src/i18n/navigation.ts
src/i18n/routing.ts
src/lib/admin/enroll.ts
src/lib/navigation/routes.ts
tests/admin-enroll-347-fe.test.ts
tests/admin-enroll-p1.test.ts
tests/stats-reliability.test.ts
tests/stats-route.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M3-T10:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
