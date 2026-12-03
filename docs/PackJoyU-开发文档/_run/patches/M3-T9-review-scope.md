# 文档补丁 M3-T9-review-scope

任务：M3-T9
原分支：task/M3-T9
原 PR：600
依据：保留账号绑定防泄漏和真实后台导航断言，登记目标恢复所需的旧回归用例、A3 工作流及其两处镜像计数。

## 差异与复验范围

- M3-T25：上游契约变化或本次审查目标
- M3-T9：definition、effectivePaths
- M7-T10：上游契约变化或本次审查目标
- M7-T5：上游契约变化或本次审查目标
- M7-T6：上游契约变化或本次审查目标
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -1166,7 +1166,14 @@
         "src/lib/navigation/routes.ts",
         "messages/en.json",
         "messages/ru.json",
-        "e2e/admin-target-recovery.spec.ts"
+        "e2e/admin-target-recovery.spec.ts",
+        "tests/admin-reset-2fa-unlock-347.test.ts",
+        "tests/admin-enroll-347-fe.test.ts",
+        "tests/admin-enroll-link-panel-347.test.ts",
+        "e2e/brand-smoke.spec.ts",
+        ".github/workflows/ci.yml",
+        "tests/stats-route.test.ts",
+        "tests/stats-reliability.test.ts"
       ],
       "outputPaths": [
         "src/components/admin/users/UsersAdmin.tsx",
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M3-T9：在账号行复用验证对话框授权恢复
沿用分支 task/M3-T9、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：8f105f43b20c174ab0aa140b50f3efcbdd6906b398dce198f91c5512b98d5d4c
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 入口：后台Account permissions（admin-users-link）→/admin/users→真实他人行Authorize recovery（user-authorize-recovery-{id}）
数据源既有用户列表、POST /api/admin/account/reauth及POST /api/admin/account/recovery-authorizations
复用现成对话框点击后实际依次发送target grant和permit请求，target因素不变、token一次显示且审计actor/source/target齐（E-13）。2) 自己行无授权控制，直请求self/EDITOR/SALES/旧无body reset均拒绝
取消不发请求，未知结果不重复签，关闭结果区清秘密而用户增删角色流程契约不改（E-73）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700
后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。
有效范围：
.github/workflows/ci.yml
e2e/admin-target-recovery.spec.ts
e2e/brand-smoke.spec.ts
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
src/app/admin/users/page.tsx
src/components/admin/AdminShell.tsx
src/components/admin/users/RecoveryPermitResult.tsx
src/components/admin/users/UsersAdmin.tsx
src/components/layout/SiteFooter.tsx
src/components/layout/SiteHeader.tsx
src/i18n/navigation.ts
src/i18n/routing.ts
src/lib/admin/api.ts
src/lib/client/account.ts
src/lib/navigation/routes.ts
tests/admin-enroll-347-fe.test.ts
tests/admin-enroll-link-panel-347.test.ts
tests/admin-reset-2fa-unlock-347.test.ts
tests/stats-reliability.test.ts
tests/stats-route.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M3-T9:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
