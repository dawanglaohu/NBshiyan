# 文档补丁 m3-t6-login-support

任务：M3-T6
原分支：task/M3-T6
原 PR：582
依据：登录控件替换旧测试断言，新增三条浏览器用例须同步现有 A3 收集、执行和断言；补齐四个直接支持文件。

## 差异与复验范围

- M3-T10：上游契约变化或本次审查目标
- M3-T11：上游契约变化或本次审查目标
- M3-T12：上游契约变化或本次审查目标
- M3-T13：上游契约变化或本次审查目标
- M3-T25：上游契约变化或本次审查目标
- M3-T6：definition、effectivePaths
- M3-T8：上游契约变化或本次审查目标
- M3-T9：上游契约变化或本次审查目标
- M7-T10：上游契约变化或本次审查目标
- M7-T2：上游契约变化或本次审查目标
- M7-T5：上游契约变化或本次审查目标
- M7-T6：上游契约变化或本次审查目标
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -995,7 +995,12 @@
         "src/components/layout/SiteFooter.tsx",
         "messages/en.json",
         "messages/ru.json",
-        "e2e/admin-login-ui.spec.ts"
+        "e2e/admin-login-ui.spec.ts",
+        "e2e/admin-login.spec.ts",
+        "tests/admin-login-form.test.ts",
+        "tests/stats-route.test.ts",
+        "tests/stats-reliability.test.ts",
+        ".github/workflows/ci.yml"
       ],
       "outputPaths": [
         "src/app/admin-login/",
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M3-T6：接通唯一登录页和明确方式字段
沿用分支 task/M3-T6、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：17927ed8c327134f5a2561939e0adeea93d7f4bcbe6ef198cc8241e59dce6f5a
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 入口：公开页脚Administrator sign-in（footer-admin-login）→/admin-login
数据源Auth.js GET/POST /api/auth/[...nextauth]
点login-submit实际提交CSRF/Credentials并验证cookie与GET account，totp只email/totp，password方式界面密码控件提交Auth.js的password字段，界面解释账号不是第二因素（E-09）。2) 未勾选/缺rememberDevice与字面false的真实表单请求使设备remembered=false，勾选true才true，非法值不签session（E-95）。3) 对未知mode、未开启totp账号、非空recoveryCode与不存在账号分别直送Credentials，断言同一通用失败、无新增设备和无账号差异
合法password/totp各自真实成功
无日常恢复码字段，非站内/无当前角色权限回跳不采用（E-96）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700
后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。
4) 空/default /admin成功回跳实际到已存在的/admin/stats，断言GET /api/admin/stats及可见核心看板
404或仅redirect URL不算成功。
有效范围：
.github/workflows/ci.yml
e2e/admin-login-ui.spec.ts
e2e/admin-login.spec.ts
messages/en.json
messages/ru.json
next.config.ts
src/app/
src/app/admin-enroll/
src/app/admin-login/
src/app/admin-recovery/
src/app/admin/account/
src/app/admin/chat/
src/app/admin/settings/
src/app/admin/stats/
src/app/admin/users/
src/auth.ts
src/components/admin/AdminShell.tsx
src/components/admin/auth/LoginForm.tsx
src/components/layout/SiteFooter.tsx
src/components/layout/SiteHeader.tsx
src/i18n/navigation.ts
src/i18n/routing.ts
src/lib/admin/safe-callback.ts
src/lib/navigation/routes.ts
tests/admin-login-form.test.ts
tests/stats-reliability.test.ts
tests/stats-route.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M3-T6:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
