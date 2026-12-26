# PackJoyU 网站改版与运营能力升级

<!-- handoff:begin -->
# Dispatch and landing

- Documentation root: `docs/PackJoyU-开发文档`; project identifier: `NBshiyan`; task handoff console: `docs/PackJoyU-开发文档/index.html`.
- **The prompt of the current task already carries the commands, rules and evidence requirements of this round. Follow it; do not read the operating manual first.**
- The complete operating manual is `docs/PackJoyU-开发文档/_run/handoff-manual.md`. Read the section named below when its situation arises; the two placeholders the manual writes in angle brackets, docs and repo, are the documentation root and the project identifier above:

| Situation | Manual section |
|---|---|
| Reading the console, where task states come from | Console and state |
| Querying state, preparing a new task | Query and prepare a new task |
| Backfilling the task note, submitting for review | Implement, backfill, hand off |
| Review, rework | Review and rework |
| A document contract is wrong and needs a revision, a task needs splitting | Authorized source revisions |
| A finite fork appears, authorization is needed | Finite decisions and authorization |
| Merging, refreshing state after a merge | Merge and refresh state |
| Batch wrap-up, cleaning up worktrees | Wrap-up and cleanup |
| File conflicts, tool upgrades | Data, tools and delivery |

These hold at all times:

- Landed comes only from the MERGED fact on GitHub; local clicks and copies record intent.
- Each task is done in its own bound worktree, and the documentation root in a command is the one in that worktree.
- When the contract, the head or the merge target does not match, a command returns blocked: act on the diagnostic, do not work around it.
- Spending, irreversible deletion, changes to the settled scope and external commitments need the user's authorization first.
<!-- handoff:end -->

<!-- vault:begin -->
## 先读这个：项目知识库

本项目的设计、任务拆分、边界处理、实现记录，全部沉淀在这里：

    docs/PackJoyU-开发文档/

**动手写任何代码之前，先读 `docs/PackJoyU-开发文档/_MOC.md`**。它是总索引，告诉你查什么去哪找。

规模：7 个模块 · 86 个任务 · 111 条边界。

### 查东西去哪

| 你要找 | 路径 |
|---|---|
| 项目目标、明确不做什么 | `docs/PackJoyU-开发文档/00-概览/` |
| 技术栈与被否方案 | `docs/PackJoyU-开发文档/01-约束/05-技术栈.md` |
| 架构、数据模型、接口约定 | `docs/PackJoyU-开发文档/02-设计/` |
| 前后端目录与分层 | `docs/PackJoyU-开发文档/02-设计/07-前端架构.md`、`08-后端架构.md` |
| 界面风格与交互规范 | `docs/PackJoyU-开发文档/02-设计/11-UI.md`、`12-UX.md` |
| **某个模块负责什么、代码在哪** | `docs/PackJoyU-开发文档/图谱/模块/<模块ID>.md` |
| **某个任务的完整要求与实现记录** | `docs/PackJoyU-开发文档/图谱/任务/<任务ID>.md` |
| **某种异常情况该怎么处理** | `docs/PackJoyU-开发文档/图谱/边界/<边界ID>.md` |

任务 ID 形如 `M1-T1`，模块 `M1`，边界 `E-01`。三类笔记互相 `[[链接]]`，
顺着链接走能从任何一个点找到相关的全部上下文。

### 动代码的规矩

- 一个任务一层栈分支 `task/<任务ID>`，做完提交并 `gh stack push`，**不自己合并**。
  PR 已被 bot 审过、required checks 全绿、状态 CLEAN 开不了 auto-merge 时，由全栈（安全审查者）锁定审过的 head SHA 用 merge commit 合并（如 `gh pr merge <号> --merge --match-head-commit <sha>`）。改了 `.github/workflows/` 的 PR 不开 auto-merge。栈里只有一个开放 PR（GitHub 不为单个 PR 建栈对象）就按这一条合并；两个以上才走 `gh stack merge`。任务的前置都已落地时，单 PR 是常态，不用为了凑栈去等下一个任务。
- 并行开工时每个任务用自己的 git worktree（仓库旁边的同级目录，实施提示词第 0 步给命令），不在别人的检出里切分支；planning 类工作文件放仓库外。
- 派下来的任务前置都已合进主干，所以本任务是新栈最底层：`gh stack init`。`gh stack add` 报 All branches in this stack have been merged 就是该 init，不用问。
- 只做当前任务范围内的事，不提前做后面的。
- 验收标准和边界编号是硬指标，不是参考。每条都要能指到具体代码。
- 实施方不擅改任务定义；审查方可依据原始需求和已定契约定点修正文档、任务配置及有效范围。不得降低验收标准迁就错误代码。
- 审查发现局部文档问题，在原任务分支打补丁，运行 `maintain_docs.py begin/sync/verify` 同步并复验，随后继续原 PR 提交、推送和落地；不重跑需求、架构和整套文档生成流程。
- 实施、审查、并行排程共用有效路径（taskPaths + task-contracts.json 的 supportPaths）；漏列的必要支持文件由审查方补齐并核对冲突，不私自无限扩大范围。
- **落地前必须回填** `图谱/任务/<任务ID>.md` 的「代码位置」和「实施沉淀」两段。
  代码位置格式：`` `路径:行号` — 说明 ``，一行一处。
  没回填不得落地——知识库烂掉，都是从没人回填开始的。

_本段由 build_vault.py 生成，重跑会覆盖；这两个标记之外的内容不会动。_
<!-- vault:end -->
