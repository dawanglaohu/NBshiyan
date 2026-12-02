# 文档补丁 m7t1-a3-test-counts

任务：M7-T1
原分支：task/M7-T1
原 PR：596
依据：PR #596 的 required build-and-audit 和 e2e 均执行 stats-route/stats-reliability 对 A3 旧计数的镜像断言；纳入两个必要支持文件并保留精确分区、执行与 PG17 断言。

## 差异与复验范围

- M7-T1：definition、effectivePaths
- M7-T10：上游契约变化或本次审查目标
- M7-T4：上游契约变化或本次审查目标
- M7-T8：上游契约变化或本次审查目标
- M7-T9：上游契约变化或本次审查目标

### _run/task-contracts.json

````diff
--- before/_run/task-contracts.json
+++ after/_run/task-contracts.json
@@ -3424,6 +3424,8 @@
       "wiring": [],
       "supportPaths": [
         ".github/workflows/ci.yml",
+        "tests/stats-route.test.ts",
+        "tests/stats-reliability.test.ts",
         "docs/brand-media/static/verify-static-media.py",
         "docs/brand-media/static/selected_release_checks.py",
         "docs/brand-media/static/test_static_media.py",
````

新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。

## 原任务续做

# 继续原任务 M7-T1：终验公开媒体与3D访客路径
沿用分支 task/M7-T1、现有工作树和原 PR；不要创建新任务或重新初始化分支。
任务契约版本：c7d4b3a6b2d2781f2f3bb1f0f3f858dc9de9eed4546bfe1bf818f14258822f27
读取 _run/patches/ 中本次补丁的差异和复验清单，只处理列出的条目及其直接影响。没有差异说明时先核对现有 PR 的返工记录，不按完整实施流程重做。
修正后的验收：
1) 先核docs/brand-media/static/selected-media-release.json的选定成品
en/ru首页点产品入口，加载真实GLB、拖动/复位并核productSlug和询盘入口
视频用选定v3及对应帧海报，工业PNG/GIF按选定清单复核归档
网页按04节核实际播放的工业MP4及响应式WebP，核src/网络文件SHA与各自发布记录一致，不加载旧参考附件/hero。回归暂停、隐藏/减少动态，1920/1440/390无媒体遮挡操作（E-21、E-24、E-104）。2) 复核M1对选定工业GIF的361帧品牌/透视、每帧时序/顺序、30.08秒/无限循环及同尺寸暂停帧
保留原附件SHA，只把旧原件作历史/时序证据，不强制新场景与参考画面相同
不用候选标（E-26、E-30）。3) 核实际授权渠道的输入/调用或软件操作/输出/SHA与成品证据
用Dot才核对应调用，未用不能否定已有授权成品。缺必需产物/核验逐项保持未完成，不补造渠道
PNG/GIF的已确认不代表公司工程/事实已完成（E-29、E-111）。
有效范围：
.github/workflows/ci.yml
docs/acceptance/visitor-media/
docs/brand-content/source/verify_company_visuals.py
docs/brand-media/animation/verify-media-integrity.py
docs/brand-media/static/selected_release_checks.py
docs/brand-media/static/test_selected_release.py
docs/brand-media/static/test_static_media.py
docs/brand-media/static/verify-static-media.py
e2e/visitor-media-integration.spec.ts
tests/stats-reliability.test.ts
tests/stats-route.test.ts
保留已有代码和回填；修改后运行必要检查、追加提交并 push，继续原 PR 审查。
## 自行裁决：交 Jev，不交用户
实施、审查、查 bug、批次收口过程中出现的每一条「自行裁决」，以及验收冲突、文档缺口、栈外依赖、UI/UX 未定项，都先列出 2–5 个真实可行的选项；不能把你想要的答案当唯一候选。
把原始需求、任务标题与验收、冲突和选项忠实译成英文写入 state.json（文档与回报仍用中文）；UI/UX 取舍使用 design，其余使用 adjudicate。
运行 python "docs/PackJoyU-开发文档/_run/typesafe_ask.py" --log "docs/PackJoyU-开发文档/_run/judgments.jsonl" --label "M7-T1:resume" run adjudicate --state <state.json>；UI/UX 将 adjudicate 换成 design。若 language_warning 提示中文过多，重译后重跑。
仅 status=ok 且 verdicts.adopt.action=take 才按 option 执行；confidence=low 仍用 Jev 的 option，记低置信风险。spec_change=yes 走文档补丁，outside_stack=yes 在回报点名，不自动扩权。
adopt=red_line 仅涉及付费、不可逆删除、改变已定范围或对外承诺时请求用户授权；status=skipped/error 或缺有效 pick 时留下待 Jev 裁决，不得由人代答、判 pass、声称已落地或写 clean/fixed。
回报逐条写：冲突 → 全部候选 → Jev line/model/采纳的 option → 代码或文档动作；没有写「无」。
