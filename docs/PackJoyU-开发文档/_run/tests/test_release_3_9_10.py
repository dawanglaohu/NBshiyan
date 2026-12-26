#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.9.10 回归套件：实施完成后最后一个提交（例如 verification 回填）没有再 capture-head。
1) `auto_pipeline` 下，`HEAD_NOT_CAPTURED` 是唯一缺失项时，桥接先核对分支与 PR，必要时普通推送，等 PR 报出该 head 后补采，
   实施核验直接通过；还有别的缺失项、远端已分叉时不补采、不推送，准确报码；
2) 非自动模式保持 `HEAD_NOT_CAPTURED`，并在 `detail`（运行摘要）里写出已采集的 head 与当前 HEAD；
3) 实施提示词要求：回填 verification 的提交也要推送，并以 `cap-final-<任务>-<12位HEAD>` 对最终 HEAD 再 capture-head；
4) 任务编号列宽度自适应，长编号（R2-T44704804）不再压到标题上；
5) 真实 Rust 桥接：非自动预设的运行摘要带两个 head，`auto_pipeline` 预设下同一份工作树自动补采并通过核验。
"""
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
from test_release_3_4 import _http_req, _start_bridge_server, _stop_bridge_server, _write_cross_platform_cli
from test_release_3_8 import _eval_console_vm  # noqa: F401  (keeps the console harness importable for this suite)
from test_release_3_9_8 import DSH_SHIM
from test_release_3_9_9 import Release399Fixture, _git_in
import test_prompt_routing as routing
import test_release_3_9_5 as r395
import bridge
import install_project
import workflow_data
import workflow_state


class Release3910VersionPromptAndCssTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)

    run_node = routing.PromptRoutingTests.run_node
    browser = routing.PromptRoutingTests.browser

    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_9_10.py', install_project.TESTS)
        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        self.assertIn('version: "3.11.3"', (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig'))
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.9.10（2026-12-11）', zh_hist)
        for token in ('cap-final', 'HEAD_NOT_CAPTURED', 'reader.css'):
            self.assertIn(token, zh_hist)
        self.assertIn('version = "3.11.3"', (skill_root / 'native/bridge/Cargo.toml').read_text(encoding='utf-8'))
        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            self.assertIn('version: "3.11.3"', (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig'))
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.9.10 (2026-12-11)', en_hist)
            for token in ('cap-final', 'HEAD_NOT_CAPTURED', 'reader.css'):
                self.assertIn(token, en_hist)
        for vault in (repo_root / 'obsidian-vault/SKILL.md', repo_root / '_install/claude/obsidian-vault/SKILL.md'):
            if vault.is_file():
                self.assertIn('version: "3.11.3"', vault.read_text(encoding='utf-8-sig'))

    def test_the_implementation_prompt_asks_for_a_final_capture_after_the_verification_commit(self):
        text = self.browser(routing.payload_for('M1-T1'))['tasks']['M1-T1']['implementation']
        self.assertIn('cap-final-M1-T1-', text)
        self.assertIn('HEAD_NOT_CAPTURED', text)

    def test_the_task_id_column_grows_with_the_id_instead_of_overlapping_the_title(self):
        css = (SCRIPTS / 'reader.css').read_text(encoding='utf-8')
        self.assertIn('.htask .hid{flex:none;min-width:84px;width:auto}', css)
        self.assertIn('.htask .hid .chip{white-space:nowrap}', css)
        self.assertNotIn('.htask .hid{flex:none;width:84px}', css)
        # The title column keeps shrinking with an ellipsis, so a long id takes space from it and not the other way round.
        self.assertIn('.htask .htt{flex:1 1 260px;min-width:220px;', css)


class Release3910FinalHeadCaptureTests(Release399Fixture):
    def bound_task(self, tag):
        """M1-T1 finished, pull request bound and its head captured, as the implementation session leaves it after the PR step."""
        wt, wt_docs, binding = self.finished_task(tag)
        verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'impl', auto_bind_pr=True)
        self.assertTrue(verdict['verified'], verdict)
        return wt, wt_docs, binding

    def verification_commit(self, wt, wt_docs, push=False):
        """The commit that writes the verification record into the task note, made after the last capture-head."""
        note = wt_docs / '图谱/任务/M1-T1.md'
        r395._fill_task_note_blocks(note, 'b' * 40, '04-执行/19-模块任务拆分.md:1 final')
        _git_in(wt, 'add', str(note.relative_to(wt)))
        _git_in(wt, 'commit', '-m', 'docs(M1-T1): record verification, checks and PR facts')
        if push:
            self.push(wt)
        return _git_in(wt, 'rev-parse', 'HEAD')

    def bare_head(self):
        return _git_in(self.bare, 'rev-parse', 'refs/heads/task/M1-T1')

    def test_manual_mode_reports_both_heads_and_changes_nothing(self):
        wt, wt_docs, binding = self.bound_task('manual')
        captured = self.bound(wt_docs)['head']
        head = self.verification_commit(wt, wt_docs)
        before = (self.bare_head(), len(self.gh_calls('pr', 'create')))
        verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'resume')
        self.assertFalse(verdict['verified'], verdict)
        self.assertEqual(verdict['missing'], ['HEAD_NOT_CAPTURED'], verdict)
        self.assertIn(captured[:12], verdict['detail'])
        self.assertIn(head[:12], verdict['detail'])
        self.assertEqual((self.bare_head(), len(self.gh_calls('pr', 'create'))), before)
        self.assertEqual(self.bound(wt_docs)['head'], captured)

    def test_auto_mode_publishes_and_captures_the_final_head_without_a_new_commit(self):
        wt, wt_docs, binding = self.bound_task('auto')
        head = self.verification_commit(wt, wt_docs)
        self.assertNotEqual(self.bare_head(), head)
        verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'resume', auto_bind_pr=True)
        self.assertTrue(verdict['verified'], verdict)
        self.assertEqual(verdict['status'], 'impl_verified')
        self.assertEqual(_git_in(wt, 'rev-parse', 'HEAD'), head)
        self.assertEqual(_git_in(wt, 'log', '-1', '--format=%s'), 'docs(M1-T1): record verification, checks and PR facts')
        self.assertEqual(self.bare_head(), head)
        entry = self.bound(wt_docs)
        self.assertEqual((entry['head'], entry['remoteHead']), (head, head))
        proofs = json.loads((wt_docs / '_run/task-heads.json').read_text(encoding='utf-8'))['tasks']['M1-T1']
        self.assertEqual(proofs['verificationId'], 'cap-bound-M1-T1-' + head[:12])
        self.assertEqual(workflow_data.uncommitted_paths(wt), [])
        self.assertEqual(len(self.gh_calls('pr', 'create')), 1)

    def test_a_head_that_is_already_published_is_only_captured(self):
        wt, wt_docs, binding = self.bound_task('published')
        head = self.verification_commit(wt, wt_docs, push=True)
        verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'resume', auto_bind_pr=True)
        self.assertTrue(verdict['verified'], verdict)
        entry = self.bound(wt_docs)
        self.assertEqual((entry['head'], entry['remoteHead'], self.bare_head()), (head, head, head))

    def test_other_gaps_or_a_diverged_remote_are_never_papered_over(self):
        wt, wt_docs, binding = self.bound_task('gaps')
        captured = self.bound(wt_docs)['head']
        old_remote = self.bare_head()
        head = self.verification_commit(wt, wt_docs)
        # A stray uncommitted file: the tree is not clean, so nothing is pushed or captured.
        (wt / 'stray.txt').write_text('x\n', encoding='utf-8')
        verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'resume', auto_bind_pr=True)
        self.assertFalse(verdict['verified'], verdict)
        self.assertEqual(verdict['missing'], ['WORKTREE_DIRTY(1)', 'HEAD_NOT_CAPTURED'], verdict)
        self.assertEqual((self.bare_head(), self.bound(wt_docs)['head']), (old_remote, captured))
        (wt / 'stray.txt').unlink()

        # Someone else pushed to the branch: a plain push is refused, the remote is left as it is, the code names the gap.
        other = self.base_dir / 'other-clone'
        subprocess.run(['git', 'clone', '-q', str(self.bare), str(other)], check=True, capture_output=True)
        _git_in(other, 'checkout', '-q', 'task/M1-T1')
        (other / 'elsewhere.txt').write_text('y\n', encoding='utf-8')
        _git_in(other, 'add', 'elsewhere.txt')
        _git_in(other, 'commit', '-m', 'someone else')
        _git_in(other, 'push', '-q', 'origin', 'task/M1-T1')
        foreign = self.bare_head()
        self.assertNotEqual(foreign, old_remote)
        verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'resume', auto_bind_pr=True)
        self.assertEqual((verdict['verified'], verdict['missing']), (False, ['REMOTE_HEAD_UNVERIFIED']), verdict)
        self.assertEqual((self.bare_head(), _git_in(wt, 'rev-parse', 'HEAD'), self.bound(wt_docs)['head']), (foreign, head, captured))


class Release3910RustBridgeTests(Release399Fixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def test_the_summary_names_both_heads_and_the_full_automation_preset_captures_the_final_one(self):
        with tempfile.TemporaryDirectory(prefix='ur-3910-rust-') as tmp:
            tdir = Path(tmp).resolve()
            trace = tdir / 'trace'
            trace.mkdir()
            (trace / 'limit_turns.txt').write_text('0', encoding='utf-8')
            shim_bins = tdir / 'bins'
            shim_bins.mkdir()
            shim = _write_cross_platform_cli(shim_bins, 'dsh', DSH_SHIM % json.dumps(str(trace)))
            wt, wt_docs, binding = self.finished_task('rust')
            self.assertTrue(bridge._kernel_verify_completion(self.doc, 'M1-T1', 'impl', auto_bind_pr=True)['verified'])
            captured = self.bound(wt_docs)['head']
            note = wt_docs / '图谱/任务/M1-T1.md'
            r395._fill_task_note_blocks(note, 'c' * 40, '04-执行/19-模块任务拆分.md:1 final')
            _git_in(wt, 'add', str(note.relative_to(wt)))
            _git_in(wt, 'commit', '-m', 'docs(M1-T1): record verification')
            head = _git_in(wt, 'rev-parse', 'HEAD')
            hc.write_json(self.doc / '_run/local/manual-intents.json', {'M1-T1': 'doing'})
            workflow_state.refresh_runtime(self.doc, 'rt-3910-rust')
            env = self._base_env(tdir, UNATTENDED_AGENT_BIN_DSH=str(shim), UR_FAKE_GH_STATE=str(self.state_file),
                                 PATH=str(self.gh_dir) + os.pathsep + str(shim_bins) + os.pathsep + os.environ.get('PATH', ''))
            proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, self.doc, tdir / 'ready.json', env)
            try:
                routes = {role: {'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'xhigh'} for role in ('impl', 'resume', 'review')}
                _http_req(port, 'POST', '/api/config', post_h, {'roleRoutes': routes, 'preset': 'semi_merge'})
                dispatch = {'taskId': 'M1-T1', 'role': 'resume', 'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'xhigh'}

                def run_once():
                    status, _, run = _http_req(port, 'POST', '/api/dispatch', post_h, dispatch)
                    self.assertEqual(status, 200, run)
                    deadline = time.time() + 90
                    while time.time() < deadline:
                        _, _, state = _http_req(port, 'GET', '/api/state', get_h)
                        found = next(r for r in state['runs'] if r['runId'] == run['runId'])
                        if found['phase'] not in ('preparing', 'running', 'verifying'):
                            return found
                        time.sleep(0.3)
                    raise AssertionError('run did not finish')

                manual = run_once()
                self.assertEqual(manual['phase'], 'needs_attention', manual)
                self.assertIn('HEAD_NOT_CAPTURED', manual['summaryLine'])
                self.assertIn(captured[:12], manual['summaryLine'])
                self.assertIn(head[:12], manual['summaryLine'])
                self.assertEqual(self.bound(wt_docs)['head'], captured)

                _http_req(port, 'POST', '/api/config', post_h, {'preset': 'auto_pipeline'})
                auto = run_once()
                self.assertEqual(auto['phase'], 'completed', auto)
                self.assertEqual((auto.get('oracle') or {}).get('status'), 'impl_verified', auto)
                entry = self.bound(wt_docs)
                self.assertEqual((entry['head'], entry['remoteHead'], _git_in(self.bare, 'rev-parse', 'refs/heads/task/M1-T1')), (head, head, head))
                self.assertEqual(workflow_data.uncommitted_paths(wt), [])
            finally:
                _stop_bridge_server(proc, port, post_h)


if __name__ == '__main__':
    unittest.main()
