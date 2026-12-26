#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.9.7 回归套件（S7 全链路 5 P0 + 7 P1 + 3 P2）：
1) 版本契约与中英双语文档/历史记录配对（`3.9.7`）；
2) [P0-1] 分支工作树已入库 `_run/` 工具时，`prepare_task` 不覆写已追踪的 `_run/*`、`AGENTS.md`，不留 `tool-backups/`，
   只写被忽略的 `_run/project-config.json`；收口分支改 `<docs>/.gitignore` 判 `WRAPUP_OUT_OF_BOUNDS`；
3) [P0-2 + P1-4] `_fast_forward_main_checkout` 快进 `origin/<base>` 并以 `merge-base --is-ancestor` 硬校验、重建被忽略的
   `docs-data.js` 投影且主检出保持干净；主检出与远端分叉时明确失败；`code-reviews.json` 按 `recordId` 去重归集；
   已落地任务投影回填 `binding.head`；
4) [P0-3] `resume` 的 `baselineHead` 锚定被审提交，上一轮续做已提交并采集新 HEAD 时不再误报 `NO_NEW_COMMITS_SINCE_REVIEW`；
5) [P0-4 + P1-6] `resolve_task_rework_prompt` 只认有绑定依据的历史回复；`extract_rework_prompt` 按标题层级截断、
   不吞非阻断建议、多围栏去重；`doc-issue` 不被采纳为返工草稿；
6) [P1-2 + P1-3 + P1-5 + P2-3] 收口镜像 `runtime-refresh.json`/`task-intents.json`、快照全字段、契约预审与 `bug` 的完成核验分流、
   Windows 用户显式 ACL；
7) [P1-3 + P1-7 + P2-1 + P2-2] 前端：快照全字段同步、F5 不回写旧意图、日志轮询互斥与首拉缓冲、折叠释放、`<select>` 释放焦点、
   SSE 重连对账 `/api/state`；
8) [P0-5 + 启动对账] 真实 Rust 桥接：退出码 0 但当时工作树脏的 `impl` 在启动对账中重判为完成；`autoMerge` 下 `mergeReady`
   任务单轮只自动合并一次，失败即记录原因并停机。
"""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import hc, SCRIPTS
from test_release_3_4 import (
    RealGitConsoleFixture,
    _http_req,
    _start_bridge_server,
    _stop_bridge_server,
    _write_cross_platform_cli,
)
from test_release_3_8 import _eval_console_vm
import test_prompt_routing as routing
import test_release_3_9_5 as r395
import bridge
import build_docs
import install_project
import maintain_docs
import review_reply
import workflow_data
import workflow_state


def _git_in(repo, *args):
    return subprocess.run(
        ['git', '-C', str(repo), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *args],
        check=True,
        capture_output=True,
        text=True,
        encoding='utf-8',
    ).stdout.strip()


def _quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def _docs_data(docs):
    return json.loads(build_docs.js_payload((Path(docs) / 'docs-data.js').read_text(encoding='utf-8'), 'window.DOCS = '))


def _review_record(record_id, verdict, round_no, head, contract_hash, items=None):
    return {
        'recordId': record_id,
        'taskId': 'M1-T1',
        'contractHash': contract_hash,
        'head': head,
        'round': round_no,
        'verdict': verdict,
        'reworkItems': list(items or []),
        'evidence': ['src/m1.py:1 回归证据'],
    }


class Release397FullChainHardeningTests(RealGitConsoleFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def _pr_worktree(self, tdir):
        """M1-T1 bound to PR #101 with a real `gh` shim on PATH (the same fixture the 3.9.5 chain uses)."""
        return r395.Release395CrossContractRevisionAndLogScrollTests._setup_pr_worktree_with_fake_gh(self, tdir)

    def _with_path(self, bin_dir):
        old_path = os.environ.get('PATH', '')
        os.environ['PATH'] = str(bin_dir) + os.pathsep + old_path
        self.addCleanup(os.environ.__setitem__, 'PATH', old_path)
        return old_path

    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_9_7.py', install_project.TESTS)
        self.assertEqual(workflow_data.LOCAL_CONTROL.count('tool-backups/'), 1)
        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        self.assertIn('version: "3.11.3"', (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig'))
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.9.7（2026-12-09）', zh_hist)
        self.assertIn('worktree_only=True', zh_hist)
        cargo_toml = (skill_root / 'native/bridge/Cargo.toml').read_text(encoding='utf-8')
        self.assertIn('version = "3.11.3"', cargo_toml)
        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            self.assertIn('version: "3.11.3"', (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig'))
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.9.7 (2026-12-09)', en_hist)
            self.assertIn('worktree_only=True', en_hist)
        for vault in (repo_root / 'obsidian-vault/SKILL.md', repo_root / '_install/claude/obsidian-vault/SKILL.md'):
            if vault.is_file():
                self.assertIn('version: "3.11.3"', vault.read_text(encoding='utf-8-sig'))
        readme = repo_root / '_install/README.md'
        if readme.is_file():
            txt = readme.read_text(encoding='utf-8')
            self.assertIn('`unattended-run` 3.11.3', txt)

    def test_p0_1_prepare_task_keeps_tracked_tools_and_wrapup_rejects_docs_gitignore_edits(self):
        docs_rel = self.doc.relative_to(self.project).as_posix()
        # The branch tracks tools that differ from the skill source (a project installed by an older release).
        tracked_tool = self.doc / '_run/bridge.py'
        tracked_bytes = tracked_tool.read_bytes() + b'\n# tracked-by-an-older-release\n'
        tracked_tool.write_bytes(tracked_bytes)
        (self.project / 'AGENTS.md').write_text('# tracked project pointer from an older release\n', encoding='utf-8')
        self._git('add', docs_rel + '/_run/bridge.py', 'AGENTS.md')
        self._git('commit', '-m', 'older tracked runtime tools')

        prep = _quiet(workflow_state.prepare_task, self.doc, 'M1-T1', 'prep-397-p01')
        self.assertEqual(prep.get('status'), 'current', prep)
        binding = workflow_state.read_identities(self.doc)['tasks'].get('M1-T1') or {}
        wt = Path(binding.get('worktree') or (self.base_dir / 'proj-m1-t1')).resolve()
        if not wt.is_dir():
            wt = next(p for p in self.base_dir.iterdir() if p != self.project and (p / '.git').exists())
        wt_docs = wt / docs_rel
        self.assertEqual((wt_docs / '_run/bridge.py').read_bytes().replace(b'\r\n', b'\n'), tracked_bytes.replace(b'\r\n', b'\n'))
        self.assertEqual((wt / 'AGENTS.md').read_text(encoding='utf-8'), '# tracked project pointer from an older release\n')
        self.assertFalse((wt_docs / '_run/tool-backups').exists())
        self.assertTrue((wt_docs / '_run/project-config.json').is_file())
        # Only the task's own binding file is new in the worktree; nothing tracked changed and the main checkout is untouched.
        self.assertEqual(workflow_data.uncommitted_paths(wt), [docs_rel + '/_run/task-bindings/M1-T1.json'])
        self.assertEqual(self._git('status', '--porcelain', '--untracked-files=no'), '')

        # A wrap-up branch that edits <docs>/.gitignore is out of bounds (it could un-ignore control files).
        base_head = self._git('rev-parse', 'HEAD')
        wrap = self.base_dir / 'wrapup-gitignore'
        self._git('worktree', 'add', '-b', 'batch/cp-1-gitignore', str(wrap), 'HEAD')
        wrap_docs = wrap / docs_rel
        gi = wrap_docs / '.gitignore'
        gi.write_text(gi.read_text(encoding='utf-8') + '!_run/local/\n', encoding='utf-8')
        _git_in(wrap, 'add', docs_rel + '/.gitignore')
        _git_in(wrap, 'commit', '-m', 'tamper docs gitignore')
        diff_errors, hard_tamper, _ = bridge._inspect_wrapup_tree_changes(
            wrap, wrap_docs, docs_rel, 'CP-1', base_head, _git_in(wrap, 'rev-parse', 'HEAD'))
        self.assertEqual(diff_errors, [])
        self.assertIn('WRAPUP_OUT_OF_BOUNDS(%s/.gitignore)' % docs_rel, hard_tamper)

    def test_p0_2_fast_forward_rebuilds_ignored_projections_and_fails_on_divergence(self):
        with tempfile.TemporaryDirectory(prefix='ur-397-ff-') as tmp:
            tdir = Path(tmp).resolve()
            origin = tdir / 'origin.git'
            subprocess.run(['git', 'init', '--bare', str(origin)], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(origin), 'symbolic-ref', 'HEAD', 'refs/heads/main'], check=True, capture_output=True)
            self._git('remote', 'set-url', 'origin', str(origin))
            self._git('push', '-u', 'origin', 'main')
            docs_rel = self.doc.relative_to(self.project).as_posix()
            self.assertEqual(self._git('ls-files', '--', docs_rel + '/docs-data.js', docs_rel + '/_run/dispatch.json'), '')
            self.assertIsNone(_docs_data(self.doc).get('styleLedger'))

            # Another clone lands a merged task that adds the style ledger.
            peer = tdir / 'peer'
            subprocess.run(['git', 'clone', str(origin), str(peer)], check=True, capture_output=True)
            hc.write_json(peer / docs_rel / '_run/style-ledger.json',
                          {'tokens': [{'name': 'accent', 'value': '#0af'}], 'components': [{'name': 'Card', 'path': 'src/ui/card.tsx'}]})
            _git_in(peer, 'add', docs_rel + '/_run/style-ledger.json')
            _git_in(peer, 'commit', '-m', 'Merge pull request #1 from owner/task/M1-T1')
            _git_in(peer, 'push', 'origin', 'main')
            landed = _git_in(peer, 'rev-parse', 'HEAD')

            ok, err = bridge._fast_forward_main_checkout(self.project, self.doc, 'main', required_commit=landed)
            self.assertTrue(ok, err)
            self.assertEqual(self._git('rev-parse', 'HEAD'), landed)
            self.assertEqual(workflow_data.uncommitted_paths(self.project), [])
            ledger = _docs_data(self.doc).get('styleLedger') or {}
            self.assertEqual(ledger.get('tokensCount'), 1, ledger)
            self.assertEqual([c['name'] for c in ledger.get('components') or []], ['Card'])

            # The main checkout gained a local commit while origin moved on: fast-forward is impossible and must be reported.
            (peer / 'REMOTE.md').write_text('remote\n', encoding='utf-8')
            _git_in(peer, 'add', 'REMOTE.md')
            _git_in(peer, 'commit', '-m', 'remote advance')
            _git_in(peer, 'push', 'origin', 'main')
            (self.project / 'LOCAL.md').write_text('local\n', encoding='utf-8')
            self._git('add', 'LOCAL.md')
            self._git('commit', '-m', 'local divergence')
            ok_div, err_div = bridge._fast_forward_main_checkout(self.project, self.doc, 'main')
            self.assertFalse(ok_div)
            self.assertTrue(err_div)
            self._git('reset', '--hard', landed)
            ok_again, _ = bridge._fast_forward_main_checkout(self.project, self.doc, 'main')
            self.assertTrue(ok_again)
            self.assertEqual(self._git('rev-parse', 'HEAD'), _git_in(peer, 'rev-parse', 'HEAD'))

            # A required commit that is not on HEAD after the pull is a failure, never a silent success.
            ok_missing, _ = bridge._fast_forward_main_checkout(self.project, self.doc, 'main', required_commit='f' * 40)
            self.assertFalse(ok_missing)

    def test_p1_4_review_records_merge_back_by_record_id_and_landed_binding_head(self):
        chash = 'c' * 64
        rec_a = _review_record('M1-T1-review-round-1', 'rework', 1, 'a' * 40, chash, ['修正边界'])
        rec_b = _review_record('M1-T1-review-round-2', 'pass', 2, 'b' * 40, chash)
        with tempfile.TemporaryDirectory(prefix='ur-397-crev-') as tmp:
            wt_docs = Path(tmp).resolve() / 'wt-docs'
            (wt_docs / '_run').mkdir(parents=True)
            hc.write_json(self.doc / '_run/code-reviews.json', {'schemaVersion': workflow_data.SCHEMA_VERSION, 'records': [rec_a]})
            hc.write_json(wt_docs / '_run/code-reviews.json', {'schemaVersion': workflow_data.SCHEMA_VERSION, 'records': [rec_a, rec_b]})
            self.assertEqual(bridge._merge_worktree_code_reviews_into_main(self.doc, wt_docs, task_id='M1-T1'), 1)
            self.assertEqual(bridge._merge_worktree_code_reviews_into_main(self.doc, wt_docs, task_id='M1-T1'), 0)
            stored = workflow_state.read_code_reviews(self.doc, stored=True)['records']
            self.assertEqual([r['recordId'] for r in stored], ['M1-T1-review-round-1', 'M1-T1-review-round-2'])

        merge_commit = 'd' * 40
        projected = workflow_state._project(
            {'tasks': {'M1-T1': {'prState': 'created', 'setupState': 'ready', 'contractHash': chash, 'pr': 7}}},
            {'tasks': {}},
            {'M1-T1': {'githubState': 'MERGED', 'verifiedAt': '2026-12-09T00:00:00Z', 'mergeCommit': merge_commit,
                       'head': 'e' * 40, 'pr': 7}},
            '2026-12-09T00:00:00Z',
            {'records': []},
        )
        entry = projected['tasks']['M1-T1']
        self.assertEqual(entry['status'], 'done')
        # The stored projection stays as earlier releases wrote it, so their runtime-state.json still matches its facts.
        self.assertIsNone(entry['binding'].get('head'))
        workflow_state._fill_landed_binding_heads(projected)
        self.assertEqual(projected['tasks']['M1-T1']['binding'].get('head'), merge_commit)

    def test_p0_3_resume_baseline_is_the_reviewed_head_not_the_latest_capture(self):
        with tempfile.TemporaryDirectory(prefix='ur-397-p03-') as tmp:
            tdir = Path(tmp).resolve()
            wt1, wt_docs, bin_dir, _hash_v1, head_1, cited_lines, set_pr_remote_head = self._pr_worktree(tdir)
            self._with_path(bin_dir)
            workflow_state.capture_heads(wt_docs, ['M1-T1'], 'cap-397-h1')
            hc.write_json(self.doc / '_run/local/manual-intents.json', {'M1-T1': 'review'})
            workflow_state.refresh_runtime(self.doc, 'rt-397-h1')
            _quiet(maintain_docs.record_review, wt_docs, argparse.Namespace(
                input=None, transaction=None, task='M1-T1', verdict='rework',
                evidence=['src/m1.py:1 边界未闭合，测试退出 1'], rework_item=['1. 闭合数值边界并补测试。']))

            # A first resume committed and captured its fix, then ended before re-review (timeout, restart, stray file).
            (wt1 / 'src/m1.py').write_text('VALUE = 2\n', encoding='utf-8')
            r395._fill_task_note_blocks(wt_docs / '图谱/任务/M1-T1.md', head_1, cited_lines)
            _git_in(wt1, 'add', 'src/m1.py', str((wt_docs / '图谱/任务/M1-T1.md').relative_to(wt1)))
            _git_in(wt1, 'commit', '-m', 'fix(M1-T1): close boundary')
            head_2 = _git_in(wt1, 'rev-parse', 'HEAD')
            set_pr_remote_head(head_2)
            workflow_state.capture_heads(wt_docs, ['M1-T1'], 'cap-397-h2')

            prep = bridge._kernel_prepare_and_compile(self.doc, 'M1-T1', 'resume')
            self.assertEqual(prep['status'], 'ready', prep)
            self.assertEqual(prep['baselineHead'], head_1)
            verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'resume', baseline_head=prep['baselineHead'])
            self.assertNotIn('NO_NEW_COMMITS_SINCE_REVIEW', verdict['missing'])
            self.assertTrue(verdict['verified'], verdict)

    def test_p0_4_rework_prompt_backfill_needs_a_binding_to_the_active_round(self):
        chash = 'c' * 64
        active = {'recordId': 'M1-T1-review-round-2', 'verdict': 'rework', 'round': 2, 'contractHash': chash}
        runs = self.doc / '_run/local/runs'

        def seed(run_id, started, baseline_round, reply):
            run_dir = runs / run_id
            run_dir.mkdir(parents=True, exist_ok=True)
            hc.write_json(run_dir / 'meta.json', {'runId': run_id, 'taskId': 'M1-T1', 'role': 'review', 'startedAt': started,
                                                  'reviewBaselineRound': baseline_round, 'dispatchContractHash': chash})
            (run_dir / 'final-reply.txt').write_text(reply, encoding='utf-8')

        # The newest reply on disk belongs to round 1 and names no record: it must not stand in for round 2.
        seed('run-900-round-1', 900, 0, 'VERDICT: rework\n```rework\nROUND_1_STALE_INSTRUCTIONS\n```\n')
        self.assertEqual(bridge.resolve_task_rework_prompt(self.doc, self.doc, 'M1-T1', active), '')
        # A reply dispatched as the review after round 1 under the same contract is bound to round 2.
        seed('run-800-round-2', 800, 1, 'VERDICT: rework\n```rework\nROUND_2_BOUND_INSTRUCTIONS\n```\n')
        resolved = bridge.resolve_task_rework_prompt(self.doc, self.doc, 'M1-T1', active)
        self.assertIn('ROUND_2_BOUND_INSTRUCTIONS', resolved)
        self.assertNotIn('ROUND_1_STALE_INSTRUCTIONS', resolved)

    def test_p1_6_rework_prompt_extraction_and_doc_issue_guard(self):
        reply = (
            '### 审查总结\nVERDICT: rework\n\n'
            '## 返工提示词\n'
            '## 1. 修复重连抖动\n请修改 `src/ws.rs:88` 的退避上限。\n'
            '### 2. 补齐超时断言\n运行 `cargo test -p recorder` 验证。\n\n'
            '## 非阻断建议\n- 常量可以抽到独立模块（不阻塞本轮放行）。\n'
        )
        extracted = review_reply.extract_rework_prompt(reply)
        self.assertIn('## 1. 修复重连抖动', extracted)
        self.assertIn('### 2. 补齐超时断言', extracted)
        self.assertNotIn('非阻断建议', extracted)
        self.assertNotIn('不阻塞本轮放行', extracted)

        same_level = '### 返工提示词\n1. 修 `src/a.py:3`。\n### 非阻断意见\n- 可读性微调。\n'
        extracted_same = review_reply.extract_rework_prompt(same_level)
        self.assertIn('src/a.py:3', extracted_same)
        self.assertNotIn('可读性微调', extracted_same)

        repeated = 'VERDICT: rework\n```rework\n1. 修复 `src/a.py:10` 空指针。\n```\n复述：\n```rework\n1. 修复 `src/a.py:10` 空指针。\n```\n'
        self.assertEqual(review_reply.extract_rework_prompt(repeated).count('空指针'), 1)

        doc_issue = 'VERDICT: doc-issue\n```rework\n1. `04-执行/19-模块任务拆分.md:22` 接口签名冲突。\n```\n'
        parsed = review_reply.parse_reply(doc_issue)
        self.assertEqual(parsed['signal'], 'text_verdict')
        self.assertEqual(parsed['reason'], 'DOC_ISSUE_REQUIRES_CONTRACT_DECISION')
        self.assertFalse(parsed['rework_ok'])
        self.assertEqual(parsed['rework_prompt'], '')

    def test_p1_2_p1_3_p1_5_mirroring_snapshot_fields_and_completion_routing(self):
        with tempfile.TemporaryDirectory(prefix='ur-397-p1-') as tmp:
            tdir = Path(tmp).resolve()
            mirror_docs = tdir / 'wrap-docs'
            hc.write_json(self.doc / '_run/runtime-refresh.json', {'schemaVersion': 2, 'status': 'verified'})
            hc.write_json(self.doc / '_run/task-intents.json', {'schemaVersion': 2, 'tasks': {'M1-T1': 'review'}})
            bridge._mirror_control_state_to_worktree(self.doc, mirror_docs)
            for name in ('runtime-refresh.json', 'task-intents.json'):
                self.assertEqual((mirror_docs / '_run' / name).read_bytes(), (self.doc / '_run' / name).read_bytes())
            os.remove(self.doc / '_run/runtime-refresh.json')
            os.remove(self.doc / '_run/task-intents.json')

            hc.write_json(self.doc / '_run/style-ledger.json', {'tokens': [{'name': 'accent', 'value': '#0af'}]})
            build_docs.rebuild_ignored_projections(self.doc)
            snap = bridge._kernel_snapshot(self.doc)
            self.assertIsInstance(snap.get('batchRecords'), dict)
            self.assertEqual(sorted(t['id'] for t in snap['tasks']), ['M1-T1', 'M1-T2', 'M1-T3'])
            self.assertIn('readiness', snap['handoff'])
            self.assertIn('effectivePaths', snap['handoff'])
            self.assertEqual((snap.get('styleLedger') or {}).get('tokensCount'), 1)

            # Pre-implementation contract review of a task with no worktree checks task-reviews.json, not code-reviews.json.
            missing = bridge._kernel_verify_completion(self.doc, 'M1-T2', 'review')
            self.assertFalse(missing['verified'])
            self.assertEqual(missing['missing'], ['TASK_CONTRACT_REVIEW_MISSING'])
            _, st_info = maintain_docs.state(self.doc)
            hc.write_json(self.doc / '_run/task-reviews.json', {'M1-T2': {
                'contractHash': st_info['contracts']['M1-T2']['hash'], 'verdict': 'pass',
                'evidence': ['04-执行/19-模块任务拆分.md:1 契约核对通过'], 'scope': 'task-contract',
                'reviewed': '2026-12-09T00:00:00Z', 'compiler': hc.compiler_hash()}})
            recorded = bridge._kernel_verify_completion(self.doc, 'M1-T2', 'review')
            self.assertTrue(recorded['verified'], recorded)
            self.assertEqual(recorded['status'], 'contract_review_recorded')

            # A bug session that commits on the task branch must capture the new head before it counts as complete.
            wt1, wt_docs, bin_dir, _hash_v1, head_1, _cited, set_pr_remote_head = self._pr_worktree(tdir)
            self._with_path(bin_dir)
            workflow_state.capture_heads(wt_docs, ['M1-T1'], 'cap-397-bug-h1')
            workflow_state.refresh_runtime(self.doc, 'rt-397-bug')
            self.assertEqual(bridge._task_docs(self.doc, 'M1-T1')[1], wt1.resolve())
            (wt1 / 'src/m1.py').write_text('VALUE = 10\n', encoding='utf-8')
            _git_in(wt1, 'add', 'src/m1.py')
            _git_in(wt1, 'commit', '-m', 'fix(M1-T1): bug')
            uncaptured = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'bug', baseline_head=head_1)
            self.assertEqual(uncaptured['missing'], ['HEAD_NOT_CAPTURED'], uncaptured)
            set_pr_remote_head(_git_in(wt1, 'rev-parse', 'HEAD'))
            workflow_state.capture_heads(wt_docs, ['M1-T1'], 'cap-397-bug-h2')
            captured = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'bug', baseline_head=head_1)
            self.assertTrue(captured['verified'], captured)

    def test_p1_1_windows_worktree_acl_helper_is_idempotent(self):
        target = self.base_dir / 'acl-target'
        target.mkdir()
        first = workflow_state.ensure_windows_worktree_user_acl(target)
        second = workflow_state.ensure_windows_worktree_user_acl(target)
        if os.name != 'nt':
            self.assertFalse(first)
            return
        self.assertTrue(first)
        self.assertTrue(second)
        sid = workflow_state._CACHED_WINDOWS_USER_SID
        self.assertTrue(sid.startswith('S-1-5-'), sid)
        listing = subprocess.run(['icacls', str(target)], capture_output=True, text=True, errors='replace').stdout
        self.assertIn('(OI)(CI)(F)', listing)

    def test_frontend_snapshot_sync_f5_guard_log_lock_select_release_and_sse_resync(self):
        payload = routing.payload_for('M1-T1', 'M1-T2')
        snap_tasks = json.loads(json.dumps(payload['data']['tasks']))
        for task in snap_tasks:
            if task['id'] == 'M1-T2':
                task['title'] = 'M1-T2 revised title'
        snapshot = {
            'runtime': payload['runtime'],
            'manualIntents': {},
            'batchRecords': {'CP-1': {'verdict': 'pass', 'round': 1}},
            'tasks': snap_tasks,
            'handoff': {'readiness': {}, 'effectivePaths': {'M1-T2': ['src/b.rs', 'src/new_contract.rs']}},
            'styleLedger': {'tokensCount': 3, 'components': []},
        }
        boot_common = """
  bridgeFetch = function(path, method, bodyObj, cb){
    PENDING_RESOLVERS.push({path: path, method: method, body: bodyObj, cb: cb || function(){}});
  };
  var DISCOVERY = {agents: [{id: "codex", displayName: "Codex", installed: true, authenticated: true, defaultModel: "gpt-6.2",
    models: [{id: "gpt-6.2", label: "gpt-6.2", supportsEffort: true, effortLevels: ["high"]}], effortLevels: ["high"], defaultEffort: "high"}]};
  var CONFIG = {preset: "semi_merge", maxConcurrency: 2, scheduleMode: "checkpoint_first",
    roleRoutes: {impl: {agent: "codex", model: "gpt-6.2", effort: "high"}}};
  function intentPosts(){ return PENDING_RESOLVERS.filter(function(r){ return r.path === "/api/tasks/intent"; }).length; }
"""
        # Scenario A: F5 with a live server that already has runs and its own snapshot.
        vm_a = _eval_console_vm(payload, """
(function(){
%s
  PG["M1-T1"] = "doing";
  PG["M1-T2"] = "doing";
  bridgeInit();
  var boot = PENDING_RESOLVERS.shift();
  boot.cb(null, {csrfToken: "tok-397", config: CONFIG, discovery: DISCOVERY, autopilot: {active: false},
    runs: [{runId: "r-1", taskId: "M1-T2", role: "impl", phase: "running", startedAt: 10, summaryLine: "running"}],
    snapshot: %s});
  var result = {
    intentPostsOnF5: intentPosts(),
    staleDoing: PG["M1-T2"] === "doing",
    batchRecord: (BR["CP-1"] || {}).verdict,
    taskTitle: DT.tasks.filter(function(t){ return t.id === "M1-T2"; })[0].title,
    effectivePaths: TP["M1-T2"],
    styleTokens: (D.styleLedger || {}).tokensCount
  };

  // Logs: an unopened run does not buffer SSE text; an opened run polls once at a time and keeps the order.
  LAST_ES.onmessage({data: JSON.stringify({type: "run_log", data: {runId: "r-unopened", text: "NOT_BUFFERED", nextOffset: 12}})});
  result.unopenedText = (BRIDGE.openLogs["r-unopened"] || {text: ""}).text;
  PENDING_RESOLVERS.length = 0;
  BRIDGE.openLogs["r-1"] = {open: true, text: "", offset: 0, scrollTop: 0, pinnedBottom: true, inflight: false, pendingChunks: null};
  pollOpenLogs();
  pollOpenLogs();
  var logReqs = PENDING_RESOLVERS.filter(function(r){ return r.path.indexOf("/api/runs/r-1/logs") === 0; });
  result.logRequests = logReqs.length;
  result.firstOffset = logReqs.length ? logReqs[0].path.split("offset=")[1] : null;
  LAST_ES.onmessage({data: JSON.stringify({type: "run_log", data: {runId: "r-1", text: "SECOND_TAIL\\n", nextOffset: 23}})});
  var first = PENDING_RESOLVERS.splice(PENDING_RESOLVERS.indexOf(logReqs[0]), 1)[0];
  first.cb(null, {text: "FIRST_HEAD\\n", nextOffset: 11, totalBytes: 23});
  result.logText = BRIDGE.openLogs["r-1"].text;
  result.logOffset = BRIDGE.openLogs["r-1"].offset;
  var logBtn = {dataset: {act: "b-log", run: "r-1"}};
  bridgeClick({target: {closest: function(sel){ return sel === "[data-act]" ? logBtn : null; }}, preventDefault: function(){}});
  var collapsed = BRIDGE.openLogs["r-1"];
  result.collapsedFreed = collapsed.open === false && collapsed.text === "" && collapsed.offset === 0;

  // A focused <select> defers SSE redraws; changing it releases focus and flushes the deferred redraw.
  var blurred = 0;
  var sel = {tagName: "SELECT", value: "3", dataset: {bfield: "maxConcurrency"}, _insideHandbox: true,
    blur: function(){ blurred += 1; if(FAKE_DOC.activeElement === sel) FAKE_DOC.activeElement = null; }};
  FAKE_DOC.activeElement = sel;
  result.deferredWhileFocused = shouldDeferSseRedraw();
  BRIDGE.pendingRedraw = true;
  FAKE_DOC.emit("change", {target: sel});
  result.blurred = blurred;
  result.pendingRedrawAfterChange = BRIDGE.pendingRedraw;

  // SSE: the first open does not refetch; an error then a reconnect refetches /api/state.
  PENDING_RESOLVERS.length = 0;
  LAST_ES.onopen();
  result.stateFetchesAfterFirstOpen = PENDING_RESOLVERS.filter(function(r){ return r.path === "/api/state"; }).length;
  LAST_ES.onerror();
  result.connectedAfterError = BRIDGE.connected;
  LAST_ES.onopen();
  result.stateFetchesAfterReconnect = PENDING_RESOLVERS.filter(function(r){ return r.path === "/api/state"; }).length;
  result.connectedAfterReconnect = BRIDGE.connected;
  return result;
})()
""" % (boot_common, json.dumps(snapshot, ensure_ascii=False)))
        res = vm_a['result']
        self.assertEqual(res['intentPostsOnF5'], 0, res)
        self.assertFalse(res['staleDoing'], res)
        self.assertEqual(res['batchRecord'], 'pass', res)
        self.assertEqual(res['taskTitle'], 'M1-T2 revised title', res)
        self.assertEqual(res['effectivePaths'], ['src/b.rs', 'src/new_contract.rs'], res)
        self.assertEqual(res['styleTokens'], 3, res)
        self.assertEqual(res['unopenedText'], '', res)
        self.assertEqual(res['logRequests'], 1, res)
        self.assertEqual(res['firstOffset'], '0', res)
        self.assertEqual(res['logText'], 'FIRST_HEAD\nSECOND_TAIL\n', res)
        self.assertEqual(res['logOffset'], 23, res)
        self.assertTrue(res['collapsedFreed'], res)
        self.assertTrue(res['deferredWhileFocused'], res)
        self.assertEqual(res['blurred'], 1, res)
        self.assertFalse(res['pendingRedrawAfterChange'], res)
        self.assertEqual(res['stateFetchesAfterFirstOpen'], 0, res)
        self.assertFalse(res['connectedAfterError'], res)
        self.assertEqual(res['stateFetchesAfterReconnect'], 1, res)
        self.assertTrue(res['connectedAfterReconnect'], res)

        # Scenario B: the first online attach (no server runs, no server intents) still imports offline intents once.
        vm_b = _eval_console_vm(payload, """
(function(){
%s
  PG["M1-T2"] = "doing";
  bridgeInit();
  var boot = PENDING_RESOLVERS.shift();
  boot.cb(null, {csrfToken: "tok-397b", config: CONFIG, discovery: DISCOVERY, autopilot: {active: false}, runs: [], snapshot: null});
  var posts = PENDING_RESOLVERS.filter(function(r){ return r.path === "/api/tasks/intent"; });
  return {posts: posts.length, body: posts.length ? posts[0].body : null};
})()
""" % boot_common)
        res_b = vm_b['result']
        self.assertEqual(res_b['posts'], 1, res_b)
        self.assertEqual(res_b['body']['intents'], {'M1-T2': 'doing'}, res_b)

    def test_p0_5_and_startup_reconciliation_with_the_real_rust_bridge(self):
        with tempfile.TemporaryDirectory(prefix='ur-397-rust-') as tmp:
            tdir = Path(tmp).resolve()
            wt1, wt_docs, bin_dir, hash_v1, head_1, _cited, _set_head = self._pr_worktree(tdir)
            old_path = self._with_path(bin_dir)
            base_head = self._git('rev-parse', 'HEAD')
            workflow_state.capture_heads(wt_docs, ['M1-T1'], 'cap-397-rust-h1')
            hc.write_json(self.doc / '_run/local/manual-intents.json', {'M1-T1': 'review'})
            workflow_state.refresh_runtime(self.doc, 'rt-397-rust')
            self.assertTrue(bridge._kernel_verify_completion(self.doc, 'M1-T1', 'impl', baseline_head=base_head)['verified'])

            # The implementation exited 0 while tool files made the worktree look dirty; the worktree is clean now.
            run_id = 'run-1000-M1-T1-impl'
            run_dir = self.doc / '_run/local/runs' / run_id
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / 'prompt.md').write_text('## 本轮任务\n角色：impl；契约：%s\n' % hash_v1, encoding='utf-8')
            (run_dir / 'output.log').write_text('done\n', encoding='utf-8')
            hc.write_json(run_dir / 'meta.json', {
                'runId': run_id, 'taskId': 'M1-T1', 'role': 'impl', 'adapter': 'native', 'agent': 'codex',
                'model': 'gpt-6.2', 'effort': 'high', 'accessTier': 'workspace-write', 'phase': 'needs_attention',
                'startedAt': 1000, 'finishedAt': 1050, 'lastActivityAt': 1049, 'exitCode': 0,
                'summaryLine': '进程结束但硬证据未齐: WORKTREE_DIRTY(33)',
                'promptFile': str(run_dir / 'prompt.md'), 'logFile': str(run_dir / 'output.log'),
                'commandPreview': ['dsh', 'acp'], 'takeover': {'adapter': 'native', 'worktree': str(wt1)},
                'oracle': {'verified': False, 'status': 'incomplete_handoff', 'missing': ['WORKTREE_DIRTY(33)']},
                'baselineHead': base_head, 'dispatchContractHash': hash_v1, 'autoMode': True,
            })
            fake_codex = _write_cross_platform_cli(bin_dir, 'codex', """
import sys
args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if args[:2] == ['login', 'status']:
    print('Logged in using ChatGPT')
    sys.exit(0)
sys.stdin.read()
sys.exit(1)
""")
            env = self._base_env(tdir, UNATTENDED_AGENT_BIN_CODEX=str(fake_codex), PATH=str(bin_dir) + os.pathsep + old_path)
            proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, self.doc, tdir / 'ready.json', env)
            try:
                _, _, st_boot = _http_req(port, 'GET', '/api/state', get_h)
                rec = next(r for r in st_boot['runs'] if r['runId'] == run_id)
                self.assertEqual(rec['phase'], 'completed', rec)
                self.assertEqual((rec.get('oracle') or {}).get('status'), 'impl_verified', rec)

                # The review passed on the captured head, so the task stands merge-ready. The gh shim cannot merge:
                # the autopilot tries exactly once, records why, and stops instead of spinning.
                _quiet(maintain_docs.record_review, wt_docs, argparse.Namespace(
                    input=None, transaction=None, task='M1-T1', verdict='pass',
                    evidence=['src/m1.py:1 全部检查通过，测试退出 0'], rework_item=[]))
                routes = {role: {'agent': 'codex', 'model': 'gpt-6.2', 'effort': 'high'} for role in ('impl', 'review')}
                _http_req(port, 'POST', '/api/config', post_h, {'autoReview': True, 'autoMerge': True, 'roleRoutes': routes})
                code, _, started = _http_req(port, 'POST', '/api/autopilot/start', post_h,
                                             {'maxConcurrency': 1, 'batchIndex': 0, 'pauseOnBatchComplete': True})
                self.assertEqual(code, 200, started)
                state = None
                deadline = time.time() + 30
                while time.time() < deadline:
                    _, _, state = _http_req(port, 'GET', '/api/state', get_h)
                    if not (state.get('autopilot') or {}).get('active'):
                        break
                    time.sleep(0.2)
                autopilot = state.get('autopilot') or {}
                self.assertFalse(autopilot.get('active'), autopilot)
                self.assertEqual(autopilot.get('autoMergedTasks'), ['M1-T1'], autopilot)
                self.assertIn('自动合并未通过', autopilot.get('pausedReason') or '', autopilot)
                rec_after = next(r for r in state['runs'] if r['runId'] == run_id)
                self.assertIn('自动合并未通过', rec_after.get('followupError') or '', rec_after)
                self.assertFalse([r for r in state['runs'] if r['taskId'] == 'M1-T1' and r['runId'] != run_id], state['runs'])
            finally:
                _stop_bridge_server(proc, port, post_h)


if __name__ == '__main__':
    unittest.main()
