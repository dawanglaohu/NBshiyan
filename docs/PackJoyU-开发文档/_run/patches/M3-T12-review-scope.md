# 文档补丁 M3-T12-review-scope

任务：M3-T12
原分支：task/M3-T12
原 PR：595
依据：07节所有后台角色须能访问本人账号，17节必须执行七项个人安全用例，既有500/503逐页清单须覆盖新增入口。第1轮复核补齐服务端角色表、CI收集及对应回归路径。

## 差异与复验范围

- M3-T12：definition、effectivePaths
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
@@ -1330,7 +1330,14 @@
         "src/lib/navigation/routes.ts",
         "messages/en.json",
         "messages/ru.json",
-        "e2e/admin-personal-security.spec.ts"
+        "e2e/admin-personal-security.spec.ts",
+        "src/lib/server/admin/layout-gate.ts",
+        "tests/admin-login-form.test.ts",
+        "e2e/admin-login-ui.spec.ts",
+        "tests/admin-page-outage.test.ts",
+        ".github/workflows/ci.yml",
+        "tests/stats-route.test.ts",
+        "tests/stats-reliability.test.ts"
       ],
       "outputPaths": [
         "src/app/admin/account/page.tsx",
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M3-T12：接通个人安全页与共享新鲜验证对话框
沿用分支 task/M3-T12、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：a6b7e5ca2c55cccdd54e05be0c32b24d45fc9e93d4610c88174ee5cfac569b99
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 入口：后台Personal information（admin-account-link）→/admin/account
数据源GET /api/admin/account
login-mode-toggle先POST reauth(LOGIN_MODE)再PATCH login-mode，随后下一码真实totp登录不填密码
拒绝移除所有方式且409后显示旧值（E-06、E-07、E-09）。2) change-password以PASSWORD grant POST password
change-authenticator以TOTP_RESET grant POST 2fa/reset→Continue setup可见控件进入/admin-recovery
每次点击断言真实purpose/target/body与持久结果
同一步码已用提示等待下一码，grant5min/用途不符不提交（E-72、E-73、E-74）。3) 忘现密码但仍totp登录可工作，敏感按钮不给session-only/TOTP-only替代
恢复只走独立受限页，普通验证密码/TOTP结束清空，grant仅内存且未知响应不重放（E-75）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700
后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。
4) 本卡只新增页面请求与显示断言，复用T3/T16/T20已经通过的事务用例：进入/admin/account时GET /api/admin/account为200，开关checked与passwordlessEnabled相等。点login-mode-toggle后ReauthDialog有现密码/6位totp字段，提交POST /api/admin/account/reauth body的purpose=LOGIN_MODE
200返回token/purpose/expiresAt后才PATCH /api/admin/account/login-mode body={passwordlessEnabled,actionGrant:token}，200返回的新Boolean与提交值相同、changedAt为时间，旧会话下一GET account=401并显示/admin-login
409时开关恢复GET到的旧值并显示错误，不能显示保存成功。change-password发purpose=PASSWORD，POST /api/admin/account/password body含newPassword/actionGrant，200响应ok=true且reauthRequired=true后回登录
change-authenticator发purpose=TOTP_RESET，POST /api/admin/account/2fa/reset带actionGrant，200响应reenrollRequired=true及enrollLink后显示Continue setup，点击其pathname=/admin-recovery。reauth失败401不返回token，当前dialog显示错误且无后续敏感写
重复时间步提示等待下一验证码。grant过期或错用途时目标写为401/error=action_grant_invalid，设置GET前后相同、弹窗要求重新本人验证。忘现密码时只提交session或totp的reauth为401且无token，仍可用原totp模式登录
页面不会代发缺password的reauth或把恢复码加回日常表单。关闭dialog/pagehide后密码、totp、grant不在输入值或浏览器持久存储
未知写响应后15秒无自动重复POST/PATCH，只允许GET当前设置核实。
有效范围：
.github/workflows/ci.yml
e2e/admin-login-ui.spec.ts
e2e/admin-personal-security.spec.ts
messages/en.json
messages/ru.json
src/app/
src/app/admin-enroll/
src/app/admin-login/
src/app/admin-recovery/
src/app/admin/account/
src/app/admin/account/page.tsx
src/app/admin/chat/
src/app/admin/settings/
src/app/admin/stats/
src/app/admin/users/
src/components/admin/AdminShell.tsx
src/components/admin/account/AccountContainer.tsx
src/components/admin/account/ReauthDialog.tsx
src/components/layout/SiteFooter.tsx
src/components/layout/SiteHeader.tsx
src/i18n/navigation.ts
src/i18n/routing.ts
src/lib/client/account.ts
src/lib/navigation/routes.ts
src/lib/server/admin/layout-gate.ts
tests/admin-login-form.test.ts
tests/admin-page-outage.test.ts
tests/stats-reliability.test.ts
tests/stats-route.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M3-T12:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
