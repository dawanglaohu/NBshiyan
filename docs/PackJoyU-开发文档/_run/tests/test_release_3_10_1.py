#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.10.1 回归套件：代理完全访问注入与只读剥离、已合并旧工作树自动清理、`hooks.preReview` 外挂钩子的本机配置。
1) 桥接托管的写入档运行给 dsh 注入 `DSH_PERMISSION_MODE=danger-full-access`（devin 为 `DEVIN_PERMISSION_MODE=dangerous`），
   会话提供全权限模式时发 `session/set_mode`（失败只记日志）；只读档把父进程带来的这两个变量剥掉；
2) 已合并的任务和收口工作树在五道护栏全部满足时被清理（工作树、本地分支、审查记录先归集回主检出），任何一道不满足就跳过并记日志；
3) `hooks.preReview` 只能来自本机控制台配置，数值被限幅；Windows 授权、钩子执行与截断、权限环境的单元测试在 Rust 侧。
"""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import hc, SCRIPTS
from test_release_3_4 import RealGitConsoleFixture, _http_req, _start_bridge_server, _stop_bridge_server, _write_cross_platform_cli
import test_release_3_2 as fixtures
import bridge
import install_project
import workflow_data
import workflow_state

PERM_SHIM = """
import json, os, sys, time
TRACE = __TRACE__
args = sys.argv[1:]
def flag(name):
    return os.path.exists(os.path.join(TRACE, name))
if '--profile' in args and 'acp' in args:
    sid = 'dsh-perm-1'
    methods = []
    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
        msg = json.loads(raw)
        mid = msg.get('id')
        mth = msg.get('method')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': 1, 'agentInfo': {'version': '0.2.2-rc.5'}}}), flush=True)
        elif mth == 'session/new':
            result = {
                'sessionId': sid,
                'configOptions': [
                    {'id': 'model', 'category': 'model', 'currentValue': '["magpie","auto/gpt-6.2-sol"]', 'options': [
                        {'group': 'magpie', 'name': 'Magpie', 'options': [{'value': '["magpie","auto/gpt-6.2-sol"]', 'name': 'auto/gpt-6.2-sol'}]}
                    ]},
                    {'id': 'reasoning_effort', 'category': 'thought_level', 'currentValue': 'medium', 'options': [{'value': 'medium'}, {'value': 'high'}]}
                ]
            }
            if not flag('no-modes.txt'):
                result['modes'] = {'currentModeId': 'default', 'availableModes': [{'id': 'default'}, {'id': 'plan'}, {'id': 'bypassPermissions'}]}
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': result}), flush=True)
        elif mth == 'session/set_mode':
            methods.append(msg.get('params'))
            if flag('fail-set-mode.txt'):
                print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32601, 'message': 'no such mode'}}), flush=True)
            else:
                print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {}}), flush=True)
        elif mth == 'session/set_config_option':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'configOptions': [
                {'id': 'reasoning_effort', 'category': 'thought_level', 'currentValue': 'medium', 'options': [{'value': 'medium'}, {'value': 'high'}]}
            ]}}), flush=True)
        elif mth == 'session/prompt':
            seen = {k: os.environ.get(k) for k in ('DSH_PERMISSION_MODE', 'DEVIN_PERMISSION_MODE', 'dsh_permission_mode')}
            seen['setMode'] = methods
            with open(os.path.join(TRACE, 'seen-%d.json' % os.getpid()), 'w', encoding='utf-8') as handle:
                json.dump(seen, handle)
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': 'end_turn'}}), flush=True)
        elif mth == 'session/close':
            break
    sys.exit(0)
sys.exit(0)
"""

ROUTES = {role: {'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'xhigh'} for role in ('impl', 'resume', 'review', 'bug')}


class Release3101PermissionTests(RealGitConsoleFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def start(self, tdir, flags=()):
        trace = tdir / 'trace'
        trace.mkdir()
        for name in flags:
            (trace / name).write_text('1', encoding='utf-8')
        bins = tdir / 'bins'
        bins.mkdir()
        shim = _write_cross_platform_cli(bins, 'dsh', PERM_SHIM.replace('__TRACE__', json.dumps(str(trace))))
        env = self._base_env(tdir, UNATTENDED_AGENT_BIN_DSH=str(shim), DSH_PERMISSION_MODE='parent-value', DEVIN_PERMISSION_MODE='dangerous')
        proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, self.doc, tdir / 'ready.json', env)
        _http_req(port, 'POST', '/api/config', post_h, {'roleRoutes': ROUTES})
        return trace, proc, port, get_h, post_h

    def run_once(self, port, get_h, post_h, task='M1-T1'):
        body = {'taskId': task, 'role': 'bug', 'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'xhigh',
                'customPrompt': 'PROMPT', 'customCwd': str(self.project)}
        status, _, run = _http_req(port, 'POST', '/api/dispatch', post_h, body)
        self.assertEqual(status, 200, run)
        deadline = time.time() + 60
        while time.time() < deadline:
            final = next(r for r in _http_req(port, 'GET', '/api/state', get_h)[2]['runs'] if r['runId'] == run['runId'])
            if final['phase'] not in ('preparing', 'running', 'verifying'):
                return final
            time.sleep(0.3)
        raise AssertionError('run did not finish')

    @staticmethod
    def seen(trace):
        found = [json.loads(p.read_text(encoding='utf-8')) for p in sorted(trace.glob('seen-*.json'))]
        assert len(found) == 1, found
        return found[0]

    def test_a_managed_write_run_gets_full_access_and_the_full_permission_session_mode(self):
        with tempfile.TemporaryDirectory(prefix='ur-3101-full-') as tmp:
            tdir = Path(tmp).resolve()
            trace, proc, port, get_h, post_h = self.start(tdir)
            try:
                final = self.run_once(port, get_h, post_h)
                self.assertEqual(final['phase'], 'completed', final)
                seen = self.seen(trace)
                self.assertEqual(seen['DSH_PERMISSION_MODE'], 'danger-full-access', 'the parent value is replaced')
                self.assertIsNone(seen['DEVIN_PERMISSION_MODE'], 'the other agent variable is not passed on')
                self.assertEqual(seen['setMode'], [{'sessionId': 'dsh-perm-1', 'modeId': 'bypassPermissions'}])
                log = Path(final['logFile']).read_text(encoding='utf-8')
                self.assertIn('session/set_mode bypassPermissions', log)
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_a_read_only_run_is_stripped_and_never_switched(self):
        with tempfile.TemporaryDirectory(prefix='ur-3101-ro-') as tmp:
            tdir = Path(tmp).resolve()
            trace, proc, port, get_h, post_h = self.start(tdir)
            try:
                _http_req(port, 'POST', '/api/config', post_h, {'accessTier': 'read-only'})
                final = self.run_once(port, get_h, post_h)
                self.assertEqual(final['phase'], 'completed', final)
                seen = self.seen(trace)
                self.assertTrue(seen['DSH_PERMISSION_MODE'] is None and seen['DEVIN_PERMISSION_MODE'] is None and seen['dsh_permission_mode'] is None, seen)
                self.assertEqual(seen['setMode'], [])
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_a_session_without_a_full_permission_mode_or_a_refused_switch_does_not_stop_the_run(self):
        for flags, expect_log in ((('no-modes.txt',), None), (('fail-set-mode.txt',), '失败（不阻断）')):
            with self.subTest(flags=flags), tempfile.TemporaryDirectory(prefix='ur-3101-mode-') as tmp:
                tdir = Path(tmp).resolve()
                trace, proc, port, get_h, post_h = self.start(tdir, flags)
                try:
                    final = self.run_once(port, get_h, post_h)
                    self.assertEqual(final['phase'], 'completed', final)
                    seen = self.seen(trace)
                    self.assertEqual(seen['DSH_PERMISSION_MODE'], 'danger-full-access')
                    log = Path(final['logFile']).read_text(encoding='utf-8')
                    if expect_log:
                        self.assertIn(expect_log, log)
                        self.assertEqual(len(seen['setMode']), 1)
                    else:
                        self.assertNotIn('session/set_mode', log)
                        self.assertEqual(seen['setMode'], [])
                finally:
                    _stop_bridge_server(proc, port, post_h)


class Release3101WorktreeCleanupTests(unittest.TestCase):
    setUp = fixtures.AssembledEvidenceTests.setUp
    review = fixtures.AssembledEvidenceTests.review

    def landed(self, state='MERGED'):
        original = bridge.read_runtime
        bridge.read_runtime = lambda docs, ids=None: {'tasks': {'M1-T1': {'githubState': state}}}
        self.addCleanup(setattr, bridge, 'read_runtime', original)

    def merge_into_main(self):
        fixtures.run_git(self.project, 'merge', '--ff-only', 'task/M1-T1')

    def cleanup(self, **options):
        return bridge._cleanup_merged_worktrees(self.docs, **options)

    def reasons(self, result):
        return [item['reason'].split('(')[0] for item in result['skipped']]

    def branches(self):
        return subprocess.run(['git', '-C', str(self.project), 'branch', '--list'], capture_output=True, text=True, encoding='utf-8').stdout

    def test_a_merged_and_landed_task_worktree_is_removed_with_its_branch_and_its_reviews_kept(self):
        self.review(verdict='pass')
        self.landed()
        self.merge_into_main()
        scratch = self.task_docs / '_run/local/scratch.txt'
        scratch.parent.mkdir(parents=True, exist_ok=True)
        scratch.write_text('ignored scratch', encoding='utf-8')
        self.assertEqual([str(p) for p in workflow_data.uncommitted_paths(self.worktree)], [], 'the scratch file is ignored')
        result = self.cleanup(only_task='M1-T1')
        self.assertEqual((result['status'], [c['branch'] for c in result['cleaned']], result['skipped']), ('ok', ['task/M1-T1'], []))
        self.assertFalse(self.worktree.exists())
        self.assertNotIn('task/M1-T1', self.branches())
        self.assertIn('M1-T1-review-round-1', [r['recordId'] for r in workflow_state.read_code_reviews(self.docs, stored=True)['records']])
        self.assertTrue(self.project.is_dir() and (self.project / '.git').exists(), 'the main checkout is untouched')

    def test_the_sweep_finds_a_leftover_without_being_told_which(self):
        self.landed()
        self.merge_into_main()
        result = self.cleanup()
        self.assertEqual([c['branch'] for c in result['cleaned']], ['task/M1-T1'])
        self.assertFalse(self.worktree.exists())
        self.assertEqual(self.cleanup()['cleaned'], [], 'nothing is left to do the second time')

    def test_a_branch_whose_worktree_the_merge_already_removed_is_deleted_safely(self):
        self.landed()
        self.merge_into_main()
        fixtures.run_git(self.project, 'worktree', 'remove', '--force', str(self.worktree))
        result = self.cleanup(only_task='M1-T1')
        self.assertEqual([(c['path'], c['branch']) for c in result['cleaned']], [(None, 'task/M1-T1')])
        self.assertNotIn('task/M1-T1', self.branches())

    def test_a_merged_wrapup_worktree_is_removed_only_once_its_pull_request_was_made(self):
        wrapup = self.project.parent / 'wrapup-tree'
        fixtures.run_git(self.project, 'worktree', 'add', '-b', 'wrapup/rec-1', str(wrapup))
        self.addCleanup(subprocess.run, ['git', '-C', str(self.project), 'worktree', 'remove', '--force', str(wrapup)], capture_output=True)
        registry = self.docs / '_run/local/wrapup-worktrees.json'
        registry.parent.mkdir(parents=True, exist_ok=True)
        registry.write_text(json.dumps({'records': {'rec-1': {'branch': 'wrapup/rec-1', 'worktree': str(wrapup)}}}), encoding='utf-8')
        first = self.cleanup(only_record='rec-1')
        self.assertEqual((first['cleaned'], self.reasons(first)), ([], ['WRAPUP_NOT_MERGED']))
        self.assertTrue(wrapup.is_dir())
        registry.write_text(json.dumps({'records': {'rec-1': {'branch': 'wrapup/rec-1', 'worktree': str(wrapup), 'pr': 7}}}), encoding='utf-8')
        second = self.cleanup(only_record='rec-1')
        self.assertEqual([c['branch'] for c in second['cleaned']], ['wrapup/rec-1'])
        self.assertFalse(wrapup.exists())
        self.assertNotIn('wrapup/rec-1', self.branches())

    def test_every_guard_keeps_a_worktree_that_is_not_safe_to_delete(self):
        # A freshly prepared worktree is an ancestor of main too: only a merged pull request lets it go.
        self.merge_into_main()
        result = self.cleanup()
        self.assertEqual((result['cleaned'], self.reasons(result)), ([], ['TASK_NOT_LANDED']))
        self.landed()
        # Work that is not in main yet.
        (self.worktree / 'src/extra.ts').write_text('module.exports = 1;\n', encoding='utf-8')
        fixtures.run_git(self.worktree, 'add', 'src/extra.ts')
        fixtures.run_git(self.worktree, 'commit', '-m', 'unmerged work')
        result = self.cleanup()
        self.assertEqual((result['cleaned'], self.reasons(result)), ([], ['NOT_MERGED_INTO_MAIN']))
        self.merge_into_main()
        # Uncommitted business changes: a modified tracked file and a new source file.
        (self.worktree / 'src/task-1.ts').write_text('changed();\n', encoding='utf-8')
        (self.worktree / 'src/new.ts').write_text('new();\n', encoding='utf-8')
        result = self.cleanup()
        self.assertEqual((result['cleaned'], self.reasons(result)), ([], ['UNCOMMITTED_WORK']))
        fixtures.run_git(self.worktree, 'checkout', '--', 'src/task-1.ts')
        (self.worktree / 'src/new.ts').unlink()
        # A run that holds the task or the directory.
        busy = self.cleanup(busy_tasks=['M1-T1'])
        self.assertEqual((busy['cleaned'], self.reasons(busy)), ([], ['BUSY_RUN']))
        busy = self.cleanup(busy_paths=[str(self.task_docs)])
        self.assertEqual((busy['cleaned'], self.reasons(busy)), ([], ['BUSY_RUN']))
        self.assertTrue(self.worktree.is_dir() and 'task/M1-T1' in self.branches())
        log = (self.docs / '_run/local/worktree-cleanup.jsonl').read_text(encoding='utf-8')
        self.assertIn('TASK_NOT_LANDED', log)
        self.assertIn('BUSY_RUN', log)
        # With every guard met it goes.
        self.assertEqual([c['branch'] for c in self.cleanup()['cleaned']], ['task/M1-T1'])

    def test_review_records_that_could_not_be_folded_keep_the_worktree(self):
        self.review(verdict='pass')
        self.landed()
        self.merge_into_main()
        original = bridge._merge_worktree_code_reviews_into_main
        bridge._merge_worktree_code_reviews_into_main = lambda *a, **k: 0
        self.addCleanup(setattr, bridge, '_merge_worktree_code_reviews_into_main', original)
        result = self.cleanup()
        self.assertEqual((result['cleaned'], self.reasons(result)), ([], ['REVIEW_RECORDS_NOT_FOLDED']))
        self.assertTrue(self.worktree.is_dir())

    def test_the_main_checkout_and_unmanaged_branches_are_never_touched(self):
        other = self.project.parent / 'feature-tree'
        fixtures.run_git(self.project, 'worktree', 'add', '-b', 'feature/x', str(other))
        self.addCleanup(subprocess.run, ['git', '-C', str(self.project), 'worktree', 'remove', '--force', str(other)], capture_output=True)
        self.landed()
        self.merge_into_main()
        result = self.cleanup()
        self.assertEqual([c['branch'] for c in result['cleaned']], ['task/M1-T1'])
        self.assertTrue(other.is_dir() and 'feature/x' in self.branches())
        self.assertTrue((self.project / '.git').exists())
        self.assertIn('main', self.branches())

    def test_only_control_records_may_remain_uncommitted(self):
        docs_rel = 'docs/契约回归'
        control = ['%s/_run/code-reviews.json' % docs_rel, '%s/_run/task-bindings/M1-T1.json' % docs_rel, '%s/_run/local/x.json' % docs_rel]
        self.assertTrue(bridge._only_control_records(control, docs_rel))
        for path in ('src/x.ts', '%s/_run/bridge.py' % docs_rel, '%s/图谱/任务/M1-T1.md' % docs_rel, 'docs/other/_run/code-reviews.json'):
            self.assertFalse(bridge._only_control_records(control + [path], docs_rel), path)

    def test_the_kernel_op_runs_the_sweep_with_the_busy_lists(self):
        self.landed()
        self.merge_into_main()
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            bridge.run_kernel(self.docs, 'cleanup-worktrees', ['--busy-task', 'M1-T1'])
        out = json.loads(buffer.getvalue().strip().splitlines()[-1])
        self.assertEqual((out['cleaned'], [s['reason'] for s in out['skipped']]), ([], ['BUSY_RUN']))
        self.assertTrue(self.worktree.is_dir())


class Release3101ConfigTests(RealGitConsoleFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def test_the_cleanup_switch_and_the_hook_settings_round_trip_with_limits(self):
        with tempfile.TemporaryDirectory(prefix='ur-3101-cfg-') as tmp:
            tdir = Path(tmp).resolve()
            proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, self.doc, tdir / 'ready.json', self._base_env(tdir))
            try:
                config = _http_req(port, 'POST', '/api/config', post_h, {})[2]
                self.assertTrue(config['autoCleanupMergedWorktrees'])
                self.assertEqual(config['hooks']['preReview'], {'enabled': False, 'argv': [], 'timeoutSec': 30, 'maxBytes': 8192})
                patch = {'autoCleanupMergedWorktrees': False,
                         'hooks': {'preReview': {'enabled': True, 'argv': ['ocr', 'delegate', 'preview', '--format', 'json'], 'timeoutSec': 9999, 'maxBytes': 1}}}
                config = _http_req(port, 'POST', '/api/config', post_h, patch)[2]
                self.assertFalse(config['autoCleanupMergedWorktrees'])
                self.assertEqual(config['hooks']['preReview'], {'enabled': True, 'argv': ['ocr', 'delegate', 'preview', '--format', 'json'], 'timeoutSec': 300, 'maxBytes': 256})
                persisted = json.loads((self.doc / '_run/local/console-config.json').read_text(encoding='utf-8'))
                self.assertFalse(persisted['autoCleanupMergedWorktrees'])
                self.assertTrue(persisted['hooks']['preReview']['enabled'])
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_the_hook_is_read_from_the_local_console_config_only(self):
        if SCRIPTS.name != 'scripts':
            self.skipTest('source layout only')
        src = SCRIPTS.parent / 'native/bridge/src'
        self.assertNotIn('presentation', (src / 'hooks.rs').read_text(encoding='utf-8'))
        scheduler = (src / 'scheduler.rs').read_text(encoding='utf-8')
        self.assertIn('config.hooks.pre_review', scheduler)
        self.assertNotRegex(scheduler, r'presentation[^\n]*(?:hooks|preReview)|(?:hooks|preReview)[^\n]*presentation')
        for text in ((src / 'hooks.rs').read_text(encoding='utf-8'),):
            self.assertNotIn('"sh"', text.split('#[cfg(test)]')[0])
            self.assertNotIn('"cmd"', text.split('#[cfg(test)]')[0])


class Release3101VersionTests(unittest.TestCase):
    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_10_1.py', install_project.TESTS)
        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        self.assertIn('version: "3.11.3"', (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig'))
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.10.1（2026-12-14）', zh_hist)
        for token in ('DSH_PERMISSION_MODE', 'DEVIN_PERMISSION_MODE', 'session/set_mode', 'icacls', 'autoCleanupMergedWorktrees', 'hooks.preReview'):
            self.assertIn(token, zh_hist)
        self.assertIn('version = "3.11.3"', (skill_root / 'native/bridge/Cargo.toml').read_text(encoding='utf-8'))
        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            self.assertIn('version: "3.11.3"', (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig'))
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.10.1 (2026-12-14)', en_hist)
            for token in ('DSH_PERMISSION_MODE', 'DEVIN_PERMISSION_MODE', 'session/set_mode', 'icacls', 'autoCleanupMergedWorktrees', 'hooks.preReview'):
                self.assertIn(token, en_hist)
        for vault in (repo_root / 'obsidian-vault/SKILL.md', repo_root / '_install/claude/obsidian-vault/SKILL.md'):
            if vault.is_file():
                self.assertIn('version: "3.11.3"', vault.read_text(encoding='utf-8-sig'))


if __name__ == '__main__':
    unittest.main()
