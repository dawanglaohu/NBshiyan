# Dispatch and landing

- Documentation root: `<docs>`; project identifier: `<repo>`; task handoff console: `<docs>/index.html`.
- **The prompt of the current task already carries the commands, rules and evidence requirements of this round. Follow it; do not read the operating manual first.**
- The complete operating manual is `<docs>/_run/handoff-manual.md`. Read the section named below when its situation arises; the two placeholders the manual writes in angle brackets, docs and repo, are the documentation root and the project identifier above:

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
