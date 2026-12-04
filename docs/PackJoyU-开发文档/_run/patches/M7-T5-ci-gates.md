# 文档补丁 M7-T5-ci-gates

任务：M7-T5
原分支：task/M7-T5
原 PR：609
依据：17 节要求 CI 运行真实 standalone 与 PostgreSQL。M7-T5 四项 HTTP/TTY 和三项 Chromium 目前仅可手动运行，为两组独立门补列 .github/workflows/ci.yml，保留 A3 默认 322 条与既定验收。

## 差异与复验范围

- M7-T10：上游契约变化或本次审查目标
- M7-T5：definition、effectivePaths
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -3642,7 +3642,9 @@
       ],
       "stage": "integration",
       "wiring": [],
-      "supportPaths": [],
+      "supportPaths": [
+        ".github/workflows/ci.yml"
+      ],
       "outputPaths": [
         "e2e/admin-recovery-integration.spec.ts",
         "tests/admin-recovery-concurrency.db.test.ts",
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M7-T5：终验受限恢复与单管理员兜底
沿用分支 task/M7-T5、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：56e3c190d606398affed7de4761632ecc0ec5b427ea2a7e8a532b36ebc98b954
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 从独立恢复入口POST /api/auth-admin/recovery/start→enroll→confirm
同码、不同码并发核销不复活已用码，restricted cookie不能访问后台
中断/过期保留旧有效因素，重入返回同URI/期限，新确认才替换因素且必须普通登录（E-10、E-11、E-14）。2) 无第二管理员且恢复码丢失时，隔离服务器OS-owner实际TTY CLI明确target/reason生成permit，隐藏密码预授权只在新TOTP最终确认提交且审计
旧首次绑定reset脚本guard不放宽，匿名浏览器不能签permit/改密码
最终confirm撤销旧会话/旧绑定/旧恢复材料、新恢复码仅展示一次，旧设备下一请求被拒（E-15）。
有效范围：
.github/workflows/ci.yml
docs/acceptance/admin-recovery/
e2e/admin-recovery-integration.spec.ts
tests/admin-recovery-concurrency.db.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M7-T5:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
