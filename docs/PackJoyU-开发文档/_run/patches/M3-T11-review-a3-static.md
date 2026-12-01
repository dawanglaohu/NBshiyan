# 文档补丁 M3-T11-review-a3-static

任务：M3-T11
原分支：task/M3-T11
原 PR：590
依据：A3 计数同步后，补列两个对工作流精确计数做静态断言的测试文件，并保留隔离库、具名执行、去重和完整性验证。

## 差异与复验范围

- M3-T11：definition、effectivePaths
- M3-T12：上游契约变化或本次审查目标
- M3-T13：上游契约变化或本次审查目标
- M3-T25：上游契约变化或本次审查目标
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
@@ -1268,7 +1268,9 @@
         "e2e/admin-recovery-ui.spec.ts",
         "tests/admin-login-form.test.ts",
         "e2e/admin-login-ui.spec.ts",
-        ".github/workflows/ci.yml"
+        ".github/workflows/ci.yml",
+        "tests/stats-route.test.ts",
+        "tests/stats-reliability.test.ts"
       ],
       "outputPaths": [
         "src/app/admin-recovery/",
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M3-T11：接通独立恢复及受限重绑向导
沿用分支 task/M3-T11、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：3337e0aac046b0694bd9abb6f84b997c2869fde9351bfd64acecf5c63ec898f6
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 入口：/admin-login的Cannot use your authenticator（login-recovery）→/admin-recovery
数据源POST /api/auth-admin/recovery/start/enroll/confirm
用隔离恢复码或OS permit实发start，持restricted cookie继续原pending，不能GET admin
中断重入URI/期限不变，过期提示新授权且旧有效因素未提前删（E-10、E-11、E-14）。2) 点recovery-confirm真实新TOTP仅一次提交并展示新恢复码，下一时间步回login真实登录
旧设备/旧因素拒绝，响应未知不自动confirm/取回旧码
无材料说明OS-owner而网页不签权限
body无密码/hash字段、秘密仅内存清理（E-12、E-15）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700
后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。
3) 逐步页面/网络断言复用前置恢复API测试：点击login-recovery后URL.pathname=/admin-recovery
日常登录表单无recoveryCode必填项。点击recovery-start时仅POST /api/auth-admin/recovery/start，body含email/credentialKind/credential，响应200且restricted=true/expiresAt存在，页面显示受限到期值
随后POST /api/auth-admin/recovery/enroll body={}为200，页面显示返回URI。保存restricted cookie后仅带它GET /api/admin/account=401且正文无后台数据。刷新/返回后由Continue setup再次enroll，URI和expiresAt与上次相等
期限等号401/error=recovery_expired时，页面隐藏待绑定URI和确认输入，显示重新取得恢复授权入口。点击recovery-confirm仅POST /api/auth-admin/recovery/confirm body={totp}一次，200/completed=true时只在当次结果面板列recoveryCodes
返回login或pagehide后码不再出现在DOM、localStorage、sessionStorage。服务已提交但confirm响应被切断时，显示结果待确认文案，观察15秒无第二次confirm且无重新取码请求，Return to sign in按钮去/admin-login。选择无恢复材料仅显示联系服务器所有者说明，网络无permit签发请求
页面与confirm请求均无password/newPassword/passwordHash字段。
有效范围：
.github/workflows/ci.yml
e2e/admin-login-ui.spec.ts
e2e/admin-recovery-ui.spec.ts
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
src/components/admin/AdminShell.tsx
src/components/admin/auth/LoginForm.tsx
src/components/admin/auth/RecoveryWizard.tsx
src/components/layout/SiteFooter.tsx
src/components/layout/SiteHeader.tsx
src/i18n/navigation.ts
src/i18n/routing.ts
src/lib/client/recovery.ts
src/lib/navigation/routes.ts
tests/admin-login-form.test.ts
tests/stats-reliability.test.ts
tests/stats-route.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M3-T11:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
