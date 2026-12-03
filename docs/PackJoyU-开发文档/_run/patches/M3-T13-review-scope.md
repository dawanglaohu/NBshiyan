# 文档补丁 M3-T13-review-scope

任务：M3-T13
原分支：task/M3-T13
原 PR：601
依据：为七个已要求的 E2E 用例同步 A3 的精确收集、执行及镜像断言，并核对共享本人验证错误判定的复用路径。

## 差异与复验范围

- M3-T13：definition、effectivePaths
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
@@ -1401,7 +1401,11 @@
         "src/lib/client/account.ts",
         "messages/en.json",
         "messages/ru.json",
-        "e2e/admin-signout-all.spec.ts"
+        "e2e/admin-signout-all.spec.ts",
+        "src/components/admin/account/ReauthDialog.tsx",
+        ".github/workflows/ci.yml",
+        "tests/stats-route.test.ts",
+        "tests/stats-reliability.test.ts"
       ],
       "outputPaths": [
         "src/components/admin/account/SignOutAllDevices.tsx"
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M3-T13：接通退出全部设备确认与结果核实
沿用分支 task/M3-T13、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：2421c99c90bc781c8773cd672f38e1a29e719eba2c21c38eee6e95d77d4c7b7d
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 入口：/admin/account/devices的Sign out all devices（devices-signout-all）→共享确认→POST /api/admin/account/reauth(purpose=LOGOUT_ALL)→POST /api/admin/account/logout-all
数据源GET devices
真实两个浏览器旧cookie均GET account401且回login（E-03）。2) grant过期/用途不符时无退出，超时不重放grant或触发接口
安全GET核状态，已退出则普通login核实，普通单设备signOut仍不要求现密码（E-73、E-74）。 按11节唯一minimalist-flat，在实际服务1920×1080、1440×900、390×844记录GIF与computed style：2px黑边、0圆角、无阴影、强调色#b45700
后台逐页以work/form/card、density7/gutter16/gap16/pad16运行D1–D6和overflow探针。label与键盘焦点可达，触屏控件点击框至少44px。
3) 可直接断言的控件/协议序列：点devices-signout-all打开影响全部设备的确认区，点Cancel时POST reauth/logout-all请求数均为0且两个浏览器GET /api/admin/account仍200
点确认并完成共享本人验证时仅发一次POST /api/admin/account/reauth body={purpose:LOGOUT_ALL,password,totp}，200返回token后仅发一次POST /api/admin/account/logout-all body={actionGrant:token}。退出响应为2xx且通过M1-T2的SignedOutDTO schema，Set-Cookie将初登同名Auth.js认证cookie设为过期
两个浏览器随后GET /api/admin/account均401，当前页pathname=/admin-login且设备表不再显示。预置5min等号过期或purpose不符grant调用logout-all为401/error=action_grant_invalid，两个浏览器GET account仍200，dialog显示需重新验证。结果未知分两案：服务提交后丢响应，安全GET account=401后转login
发送前中断，安全GET account=200后保留设备页并显示结果待确认
两案各观察15秒均无第二次reauth/logout-all。另点普通当前设备signOut时无reauth请求，按Auth.js原协议退出且旧cookie GET account=401。
有效范围：
.github/workflows/ci.yml
e2e/admin-signout-all.spec.ts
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
src/components/admin/account/DevicesContainer.tsx
src/components/admin/account/ReauthDialog.tsx
src/components/admin/account/SignOutAllDevices.tsx
src/components/layout/SiteFooter.tsx
src/components/layout/SiteHeader.tsx
src/i18n/navigation.ts
src/i18n/routing.ts
src/lib/client/account.ts
src/lib/navigation/routes.ts
tests/stats-reliability.test.ts
tests/stats-route.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M3-T13:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
