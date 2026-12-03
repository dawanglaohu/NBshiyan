# 文档补丁 M3-T25-review-test-scope

任务：M3-T25
原分支：task/M3-T25
原 PR：604
依据：E-110 与第11、17、19节要求保留交互、权限与持久化，同时迁移共享 token。六份直接覆盖旧设置与账号界面的回归测试固定了历史 CSS 或源码形状，须纳入本任务支持路径以保留行为覆盖并迁移过时断言。

## 差异与复验范围

- M3-T25：definition、effectivePaths
- M7-T10：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -4124,8 +4124,17 @@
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

# 继续原任务 M3-T25：统一既有站点设置和账号表完整视觉
沿用分支 task/M3-T25、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：549a440cdc5fc58fd84fba946f65a1f15f4d3b314578edcd054368669fbdca54
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 真实ADMIN从“站点设置”进入/admin/settings，普通分区链接到?section=org
GET /api/admin/site-settings/about、GET/PUT organization、PUT about/[locale]及enabled、GET/POST assets、PUT about/images、DELETE assets/[id]沿既有协议。在隔离合成数据/资产中走保存与409刷新确认、上传/排序/alt错误
不改发布完整度、富文本净化、脏草稿/版本语义。
2) 从“账号权限”进入/admin/users，GET /api/admin/users?all=1、POST users和PATCH /api/admin/users/[id]保持原权限/自修改/最后管理员限制
已有恢复授权按钮复用M3-T9，不恢复旧直接reset旁路，统计分区复用M5-T10不覆盖
settings/users原路由不重复注册、不增语言。
3) 迁移settings.css/about-images.css及AboutSettings/OrgSettings/AboutImages/ImageTextField/ConfirmDialog/SettingsSections/UsersAdmin的旧色/圆角/边界/状态，所有现存字段、图片alt/排序、角色/停用等控件保留
失败/冲突不假成功、不清非秘密草稿。必读07/11/12，消费唯一minimalist-flat和M1视觉组件，不重搜或改slug。实际服务真实登录，在1920×1080、1440×900、390×844记录真实操作GIF、computed style（2px黑边、0圆角、无阴影/渐变、强调色#b45700）、D1–D6/overflow
density7/gutter16/gap16/pad16，work铺满/form左对齐，44px触屏目标，loading/empty/error/success/disabled/focus逐态可判。权限和业务动作、旧API/邮件gate均保持。（E-110）
有效范围：
.github/workflows/ci.yml
e2e/admin-about-images.spec.ts
e2e/admin-legacy-settings-users-visual.spec.ts
src/components/admin/settings/AboutImages.tsx
src/components/admin/settings/AboutSettings.tsx
src/components/admin/settings/ConfirmDialog.tsx
src/components/admin/settings/ImageTextField.tsx
src/components/admin/settings/OrgSettings.tsx
src/components/admin/settings/SettingsSections.tsx
src/components/admin/settings/about-images.css
src/components/admin/settings/settings.css
src/components/admin/users/UsersAdmin.tsx
tests/about-images-350.test.ts
tests/admin-enroll-347-fe.test.ts
tests/admin-enroll-link-panel-347.test.ts
tests/admin-legacy-settings-users-style.test.ts
tests/admin-p3-350.test.ts
tests/admin-settings-qa-373.test.ts
tests/stats-reliability.test.ts
tests/stats-route.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M3-T25:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
