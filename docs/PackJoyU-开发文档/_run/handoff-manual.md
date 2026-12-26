# Dispatch and landing manual

This manual is installed with the tools at `<docs>/_run/handoff-manual.md`; the handoff marker blocks of AGENTS.md/CLAUDE.md carry only a pointer to it, with the actual documentation root and project identifier. A task prompt already carries the commands of its round, so read this manual when one of its situations arises. `<docs>` is the installed documentation directory and `<repo>` the project identifier. Use current task/transaction IDs, PRs and heads. `_run/project-config.json` records only where the documentation sits inside the project, so another checkout needs no reinstall.

## Console and state

Open `<docs>/index.html` and select the task handoff console (open directly over `file://` for zero-dependency offline viewing and prompt copying; run `node "<docs>/_run/run.js" bridge.py "<docs>" register-protocol` once to register the user-level `unattended://` URL protocol and trust this docs directory so clicking "⚡ Launch Online Console" in the offline top bar silently starts or reuses the single-instance local service and opens the online console; without protocol registration, double-click the sibling `open-console.cmd` / `open-console.command` / `open-console.sh` launcher to trust and open automatically, or run `node "<docs>/_run/run.js" bridge.py "<docs>" serve --open` manually; the online console natively supports seven first-class agents—`codex`, `claude`, `antigravity (agy)`, `dsh (DeepSeek Harness)`, `opencode`, `grok`, and `pi`—plus declarative ACP dialects including `devin`, isolated international `codebuddy` and domestic `codebuddy-cn` [accepting only dedicated `CODEBUDDY_CN_API_KEY` / `CODEBUDDY_CN_AUTH_TOKEN`, scrubbing international keys in child processes while isolating `CODEBUDDY_INTERNET_ENVIRONMENT=internal` + `.codebuddy-cn`], and `qwen-code` [unverified dialects stay hidden until installed and never enter default automatic route pools]; its top bar provides force-bypass "🔄 Refresh Models" post-login model & per-model effort discovery [disabling effortless models as `无档位` and omitting effort flags on dispatch], explicit Agent + Model + Effort selection across `impl` / `review` / `bug` / `batch`, five automation presets [`manual` / default `semi_merge` (matching 3.8.1) / `semi_wrapup` / `auto_batch` / `auto_pipeline`, prompting a confirmation modal to review and persist `maxAutoCheckpoints`, `maxWrapupRounds`, `maxRepairsPerRound`, and `maxWallHours` before entering or starting full-auto modes and locking preset/fence toggles while active], end-to-end `impl → heterogeneous review → bounded auto-resume → merge → optional automated batch wrap-up (verify-only path-allowlist oracle & verdict routing, scoped by default to the currently active unlanded batch and subsequent newly landed batches without auto-backfilling historical landed batches) → cross-batch continuation` loops, pipeline trail inspection, live logs, Orca/terminal takeover, and clean "⏻ Stop Service" shutdown). Pure local repositories without a GitHub `origin` receive actionable `gh repo create` guidance before task preparation. Prompts have current task, mandatory requirements, required skills, actions and completion evidence. Select applicability, deduplicate, then verify behavior. Missing required skills/material block dependent work.

A prompt does not carry section text. Mandatory requirements list each cited block as `path # block @ version`; the command in step 1 of the actions prints all of them, and the remaining actions start after it. The text comes in pages small enough that no limit on command output truncates them: the last line of a page that is not the last names the option for the next one (`--page N`), and the last page ends with the list. The command first compares the current contract of this documentation root with the contract the prompt was compiled with; when they differ it reports the mismatch and prints no text. Then sync the document revision into this worktree, or copy the prompt again. The list on the last page is the CONTEXT item of the completion evidence: the implementer records it unchanged in the verification block of the task note, and the reviewer compares it line by line with the citations in the review prompt.

A prompt names the documentation root once: `DOCS="<absolute path of the documentation root in this round's worktree>"`. Commands and paths after that say `$DOCS`. In a shell that does not keep variables, write the assignment before each command; a command without it fails at once instead of reaching another checkout. A rule line carries the rule ID and the first eight characters of its version; `source-version --rule <rule ID>` gives the source file, block and whole version.

Batches are the wrap-up checkpoints: those pinned in `handoff.checkpoints`, otherwise the dependency layers; `maintain_docs.py <docs> checkpoints` shows the checkpoints in effect and where each wrap-up record belongs. Offline window prediction, batch task ordering, and online Rust autopilot share one scheduling kernel (`computeSchedule`) and one unified viewport (`handoffView`: focused 3-batch window / all batches / custom range, folding out-of-range batches into summary bars below and inlining repair tasks directly under their source batch): unprepared tasks (`!binding.worktree` on a non-`stale` snapshot) are scheduled prospectively while preserving bound-worktree failure checks, `stale` gates, and manual offline copy gates; intra-checkpoint file-conflict tasks split into conflict-free waves (`Wave 1 / Wave 2 / …`) with lane badges (`Lane 1..6`), conflict-file attribution, and merge-to-unblock hints; the window forecast section surfaces a sticky autopilot control bar, five-state checkpoint action bars (one-click batch wrap-up dispatch, wrap-up PR merge, and single-batch autopilot), lane-header next-ready task dispatch buttons, and a click popover on timeline SVG task blocks. Window count syncs bidirectionally with online `maxConcurrency`, defaulting to `checkpoint_first` continuous progression (with optional `rolling` mode and `pauseOnBatchComplete` fence). Hard-blocked tasks and affected descendants fold into a structured diagnostic drawer without start-time commitments.

Task state projects verified facts for the bound GitHub PR: todo, doing, review, waiting_merge, done. Browser clicks/copies record only doing/review intentions and cannot create done. MERGED alone means landed; QUEUED remains waiting. Missing/stale snapshots block execution.

Implementation needs landed prerequisites, valid current contract, no synchronization lock or active effective-path conflict, and complete current binding/skills/references. pending follows those conditions; revise blocks. There is one exception to landed prerequisites (stack start): a task that was prepared on its prerequisite's open pull request with `prepare-task --parent-pr <PR>` and has only that one unlanded direct prerequisite may start; the tasks below it in the stack are not path conflicts. From the third layer on the prompt reminds of the cost of rebasing layer by layer, without blocking; listing the task in `handoff.stackStart.waive` silences the reminder. Rolling progress follows a task's own prerequisites; once the adjacent previous batch fully lands, apply its latest wrap-up gate: a missing record is a reminder; an open record blocks while an S1 repair task from that batch has not landed; with wrapupGate set to "strict" a missing or open record blocks. wrapupGate=false explicitly disables it; an exception bound to an open record expires when a new round appears.

## Query and prepare a new task

```text
node "<docs>/_run/run.js" maintain_docs.py "<docs>" status --task M1-T1
node "<docs>/_run/run.js" maintain_docs.py "<docs>" export-evidence --task M1-T1 --output M1-T1.evidence.json
```

status is read-only. export-evidence creates a template explicitly and preserves filled versions. Contract pre-review verifies current clauses and registers pending/pass/revise through verify; it does not create an empty code PR.

Each task's binding is one tracked file, `_run/task-bindings/<task ID>.json` (schemaVersion 2): taskId, repository, worktree, branch, baseBranch, prState, setupState, contractHash and baseHead; created adds pr, and a task built on an open PR adds parent.pr. prepare-task creates the file in the task worktree; afterwards only that task's branch changes it, and it reaches the base branch with the task's PR. The main checkout changes no tracked binding file; the tasks it prepared are recorded in the untracked `_run/task-local.json`. Write worktree as a path relative to the root of the main checkout (such as `../<repo>-m1-t1`). A binding holds no stack: which official stack the PR is in, its members and each member's head are read from GitHub by capture-head and kept, with head and remoteHead, in the local gitignored task-heads.json. In the main checkout execute:

```text
node "<docs>/_run/run.js" maintain_docs.py "<docs>" prepare-task --task M1-T1 --transaction M1-T1-prepare
node "<docs>/_run/run.js" maintain_docs.py "<docs>" execution-check --task M1-T1 --action dispatch
```

prepare-task needs no prior registration: the repository is the origin of the main checkout, the branch and base branch come from the handoff settings, and the worktree defaults to `../<repo>-<lowercase task ID>`; `--worktree`, `--branch`, `--base-branch` and `--repository` override them. When the task builds on an open PR, add `--parent-pr <PR number>`: the worktree starts at that PR's head; a task whose parent has landed starts from the base branch, without this argument. Stop on an occupied directory or branch; a task that is already prepared only resumes its original transaction. Record explicit worktree/planning owners. Never switch branches in another task's checkout or run git worktree prune from Windows.

## Implement, backfill, hand off

Copy the current implementation prompt and complete real production entry behavior, acceptance and edges inside the bound worktree. Reproduce defects before causal fixes. Fill code/notes/verification while preserving history, and commit the backfill with code before review.

```text
node "<docs>/_run/run.js" build_vault.py "<docs>"
node "<docs>/_run/run.js" build_vault.py "<docs>" --check --tasks M1-T1
node "<docs>/_run/run.js" maintain_docs.py "<docs>" execution-check --task M1-T1 --action submit
```

Before push/submit, invoke dsh-pre-push-checks for the actual diff. Create/update PRs through the bound gh-stack flow; a single-layer branch outside an official stack runs `bind-pr --task <task> --create` in the task worktree after pushing: an open PR is only bound, one is created only when none exists, several report PR_AMBIGUOUS, and the PR head must equal the local HEAD; it changes only pr and prState in the binding file, which is then committed, pushed and followed by a cap-bound capture-head. Commit the actual PR number/static identity after creation; capture-head records local head and remoteHead after pushing. Check affected layers immediately after stack sync publishes rewritten history. Report actual uncreated/PR_OPEN/waiting_merge/MERGED/CLOSED_UNMERGED.

Real interface work retains StyleKit specifications, state/viewport checks and real-service GIFs. Product judgments retain actual model and threshold behavior. Fixtures cannot replace actual calls. Missing enabled skills or required environment remain blocked.

## Review and rework

Review actual base/head and run tests at the reviewed head. One initial checklist ends with pass/rework/doc-issue. Rework verification covers previous blockers, listed items and direct regressions only. Read rounds from `_run/code-reviews.json`; PR history uses REVIEW-ROUND N, with numbered instructions in a rework fence.

After the final commit of code/backfill/static identity, capture the head. Never commit local head/review control records back into the reviewed head:

```text
node "<docs>/_run/run.js" maintain_docs.py "<docs>" capture-head --task M1-T1 --transaction M1-T1-head-for-review
```

Here `<docs>` is the actual documentation root inside the bound task worktree, installed and bound by prepare-task. After implementation, run `finish --task M1-T1` to print the verification skeleton. Prefer `--task/--verdict/--evidence [--rework-item]` for `record-review` so tools fill recordId, contractHash, head and round (`--input` remains supported); once passed, run `next --task M1-T1 --after review` for merge and archive steps:

```text
node "<docs>/_run/run.js" maintain_docs.py "<docs>" record-review --task M1-T1 --verdict pass --evidence "<file:line, command and exit code>"
node "<docs>/_run/run.js" maintain_docs.py "<docs>" next --task M1-T1 --after review
node "<docs>/_run/run.js" maintain_docs.py "<docs>" refresh-runtime --transaction M1-T1-review-state
```

When orchestrated by the console bridge, if a reviewer only prints a structured numbered `rework` fence at the end of its reply (at least one numbered item plus one locatable evidence line and no conflicting verdict), the bridge writes an `[reply-extract]` record and `<docs>/_run/local/review-digests/<recordId>.md` (readable via `read_context.py "$DOCS" --review-digest <recordId>`) before launching resume; weaker drafts stop in `NeedsAttention` for one-click "Adopt Tail Rework" (`[reply-adopted]`) in the console. `pass` and `doc-issue` are never inferred from reply text. Rework resume must commit a new head (`NO_NEW_COMMITS_SINCE_REVIEW` blocks re-review on an unchanged head).

For landed audit/revalidation, capture-head in verified main records main reviewHead, original PR githubHead and original mergeCommit. Review input sets head=reviewHead and supplies githubHead/mergeCommit; confirm checks all three and the current contract. Use that main mode even after task-worktree removal; unlanded tasks use their task head. Store raw Jev/calibration/review inputs in ignored, archived _run/control-inputs/ so the committed worktree stays clean.

After pushing a rework head update the binding and reference the original rework recordId via reworkSource. Resume the same task/worktree/PR without reinitializing it. Ordinary done selects read-only landed audit. Revalidation checks changed clauses/direct regressions only; new defects get a separate repair binding.

## Authorized source revisions

Fix omissions, stale paths or contradictory source clauses within the original task/branch/PR. --patch is the revision ID:

```text
node "<docs>/_run/run.js" maintain_docs.py "<docs>" begin --task M1-T1 --patch M1-T1-R1 --pr 42 --reason "依据已确认契约修正必要路径"
node "<docs>/_run/run.js" maintain_docs.py "<docs>" sync --patch M1-T1-R1
node "<docs>/_run/run.js" maintain_docs.py "<docs>" export-evidence --task M1-T1 --output M1-T1-R1.evidence.json
node "<docs>/_run/run.js" maintain_docs.py "<docs>" verify --task M1-T1 --evidence "<docs>/_run/M1-T1-R1.evidence.json" --patch M1-T1-R1
```

Edit source after begin, then sync. Fill current contractHash and real evidence after export, then verify. Omit --pr before PR creation. Authorized ordinary maintenance does not rerun requirements/architecture, weaken acceptance or enlarge scope. changedFields/sourceChanges define revalidation scope; retain old evidence/history. After a real pass for current landed code, execute:

```text
node "<docs>/_run/run.js" maintain_docs.py "<docs>" confirm-revalidation --task M1-T1 --record M1-T1-review-round-2 --transaction M1-T1-revalidation-2
```

The entry checks code pass for current contractHash/head, MERGED facts and the corresponding marker, then appends completion history. Contract verify cannot replace it. Retry the same transaction entry after correcting failure.

For an unlanded split, begin preserves the baseline; prepare candidate children, per-clause owners and six same-generator costs:

```text
node "<docs>/_run/run.js" maintain_docs.py "<docs>" assess-split --patch M1-T1-R1 --input "<docs>/_run/control-inputs/M1-T1-split-input.json" --transaction M1-T1-split-1
```

Supply childTaskIds/proposal/originalPrompts/candidatePrompts. sync follows only when semantics say split, coverage/costs pass and original/child versions match. Character count alone does not justify splitting.

## Finite decisions and authorization

Use Jev adjudicate for finite implementation/review/bug/wrap-up forks, and design for UI/UX. First prepare sourced state and 2–5 feasible options:

```text
node "<docs>/_run/run.js" typesafe_ask.py --log "<docs>/_run/judgments.jsonl" --label M1-T1 run adjudicate --state "<docs>/_run/control-inputs/M1-T1-fork.json"
```

Execute valid take, recording low-confidence risk. needs_owner=yes/unsure means red_line. Without a valid answer retain awaiting_judgment. Calibration independently uses --enabled true|false and --config-source; disabled records disabled, enabled missing prerequisites return blocked. Spending, irreversible deletion, agreed-scope changes and external commitments require existing authorization. Do not reconfirm ordinary recovery or authorized source revisions.

## Merge and refresh state

```text
node "<docs>/_run/run.js" maintain_docs.py "<docs>" execution-check --task M1-T1 --action merge
```

Merge an independent PR with current-head matching. Same-repository dependency chains use queried official stack number/members and repository CI. Take the merge target from `stackVerification.mergeTarget` in the output of `execution-check --action merge`. For a partial merge add `--through <PR number>` to the check, which verifies the exact prefix; a stack on GitHub that differs from the one captured returns STACK_MEMBERS_CHANGED: run capture-head again. When GitHub reports a conflict with the base, the merge check returns MERGE_CONFLICT or STACK_MEMBER_CONFLICTING; rebase, resolve and run capture-head again before repeating it. After a partial merge GitHub rewrites the branches of the remaining layers: in each remaining layer's worktree run `gh stack sync`, repeat the checks and capture-head, then run the merge check. With one worktree per task, restack with `git rebase <lower branch>` in each layer's worktree, not with `gh stack rebase`. After every PR actually reports MERGED, run:

```text
node "<docs>/_run/run.js" maintain_docs.py "<docs>" refresh-runtime --transaction M1-T1-merged-state
node "<docs>/_run/run.js" maintain_docs.py "<docs>" build --mode formal --transaction M1-T1-reader
```

Never write done before merge. A failed refresh retains the old snapshot as stale; retry only the state transaction and retain merged PR history. Other checkouts refresh/build locally after syncing, then reload the page.

## Wrap-up and cleanup

When the batch is fully MERGED, execute real CLI/API/Web/desktop/docs checks for its capabilities. Check supply/demand, shared files, state transitions, owner routes and cross-task interfaces. Every seam identifies tasks, owner, action and evidence.

Records have immutable IDs and increasing integer rounds; batch task sets remain stable. verdict is open/clean/fixed; tests is pass/fail/skipped. skipped requires empty required_checks and complete skip_reason/skip_source. Missing mandatory conditions mean blocked, never clean/fixed.

Every unresolved issue gets a complete task fence: stable-key, title, module, source-tasks, depends-on, input, output, acceptance, edges, paths, estimate, severity, jev. Import with `node "<docs>/_run/run.js" build_docs.py "<docs>" --batches` to generate repair tasks. Preserve original tasks, historical batches and earlier records; create a new round after repairs actually land. When dispatched through the bridge, batch wrap-up prepares a dedicated wrap-up worktree mirroring landed control state; wrap-up verification enforces a `--no-renames` path allowlist and byte-for-byte baseline parity on executable gate scripts (forbidding business-code edits or tampering with `_run/` scripts and root `AGENTS.md`/`CLAUDE.md`): only when dispatched automatically (`autoMode == true`) under full-auto presets (`auto_batch` / `auto_pipeline`) with verified read-only parity does `clean/fixed` with `tests: pass` auto-merge the record PR and continue up to `maxAutoCheckpoints`, or `open` with repair tasks auto-merge to import repairs at `sourceBatch - 0.5` priority back into implementation; manually triggered wrap-ups always require explicit human merge confirmation (and never launder tainted branches), while `tests: skipped`, `open` with zero repairs, or guardrail ceilings (`maxWrapupRounds` / `maxRepairsPerRound` / `maxWallHours`) halt cleanly with a structured takeover card.

Before cleanup archive controls from the actual task documentation root to verified main. MAIN_DOCS is its actual documentation path:

```text
node "<docs>/_run/run.js" maintain_docs.py "<docs>" archive-control --task M1-T1 --destination "MAIN_DOCS" --transaction M1-T1-archive
node "MAIN_DOCS/_run/run.js" maintain_docs.py "MAIN_DOCS" refresh-runtime --archive "MAIN_DOCS/_run/control-archive/M1-T1/M1-T1-archive.json" --transaction M1-T1-main-refresh
```

Retain heads, reviews, intentions, judgments and fact/transaction history. When sharing across checkouts, publish the independent archive under existing evidence-publication authority without rewriting the reviewed business head. Then return to verified main, release processes and confirm MERGED with zero open dependents. Task worktrees follow task lifetime; window worktrees follow the entire sequence. Preserve failed normal cleanup rather than force-deleting directories. workspace reads actual bindings/occupancy and stops when Git queries fail.

## Data, tools and delivery

Preserve authoritative sources, reviews, revisions, judgments, backfill, wrap-ups and GitHub facts individually. Merge by task/contract/record ID; contradictory keys return EVIDENCE_CONFLICT. Rebuild reader, dispatch JSON, index and snapshots from sources; never choose one side of the whole _run tree to resolve a conflict. When task binding files conflict in a merge or rebase, run `node "<docs>/_run/run.js" maintain_docs.py "<docs>" resolve-bindings`: each file takes the version of its task's branch, and other conflicts are left as they are; when the tools in the project cannot run because they are in conflict themselves, run the same command through `scripts/run.js` of the skill directory.

Upgrade the full release manifest and migrate explicitly; formal execution accepts only current format. Track workflow and task-contract versions separately. Publish one version after relevant regressions and real behavior acceptance. Chinese source and English installed instructions preserve each proposition; scripts/tests match after LF normalization.
