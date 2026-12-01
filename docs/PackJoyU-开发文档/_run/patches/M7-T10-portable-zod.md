# 文档补丁 M7-T10-portable-zod

任务：M7-T10
原分支：task/M7-T10
原 PR：None
依据：独立消费者必须在 ES2022、types=[]、无 DOM 或 Node 类型条件下通过；Zod 4.6.6 与 4.6.7 的四处 URL 声明依赖全局，需将只修类型的版本化 pnpm 补丁加入支持路径。

## 差异与复验范围

- M7-T10：definition、effectivePaths

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -3782,7 +3782,9 @@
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

# 继续原任务 M7-T10：zod 3→4 迁移并删除扫描豁免
沿用分支 task/M7-T10、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：e95161c5c6b35abea74f7fe3e2aa96538303737aa900b9f318c0d30a798081c5
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) package.json 与 pnpm-lock.yaml 中的 zod 不低于 4.6.6，删除豁免文件中的 GHSA-mrhx-c7xc-m3w5 之后 pnpm audit --audit-level high --prod 退出码为 0。2) tests/contracts-foundation.test.ts 仍拒绝未知字段，超限集合仍被拒绝，伪造产品、超长字段和任意事件类型仍按 E-47 拒绝。3) pnpm exec tsc --noEmit 与 pnpm test 退出码为 0，并且不晚于 2026-11-30 完成本任务。
有效范围：
.github/workflows/ci.yml
eslint.config.mjs
next.config.ts
package.json
patches/zod@4.6.7.patch
pnpm-lock.yaml
prod-env-check.ts
scripts/audit-exceptions.json
scripts/audit-high-prod.ts
src/app/api/
src/auth.ts
src/instrumentation.ts
src/lib/client/api.ts
src/lib/contracts/
src/lib/contracts/index.ts
src/lib/server/
src/styles/motion-tokens.css
src/styles/tokens.css
src/types/next-auth.d.ts
tests/
tsconfig.json
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M7-T10:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
