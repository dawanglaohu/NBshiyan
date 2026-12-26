#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.9.9 回归套件：任务完成后必须有绑定的 GitHub PR，才能进入审查与合并。
1) `bind-pr`：0 个开放 PR 报 `PR_UNCREATED`，`--create` 才创建；1 个且 head 等于本地 HEAD 才绑定；多个报 `PR_AMBIGUOUS`；
   分支没推送、PR head 不等于本地 HEAD、工作树不干净都拒绝；绑定文件只改 `pr` 与 `prState`；
2) 实施/续做退出核验：非自动模式准确报 `PR_UNBOUND(#N)` / `PR_UNCREATED` / `PR_AMBIGUOUS` / `REMOTE_HEAD_UNVERIFIED`，
   自动流水线预设由桥接发布分支、补绑或创建 PR、提交绑定文件、推送并采集 head，审查看到的就是最终绑定的 HEAD；
3) 审查派发前的硬门槛：未落地任务 `prState != created` 或 `remoteHead` 为空时直接 blocked，不派发审查；
4) `execution-check` 只在 PR 已绑定时标注 `bound-pr`；
5) 实施提示词带上非栈单层分支的 `bind-pr` 步骤；
6) 真实 Rust 桥接：非自动预设停在 `PR_UNCREATED`，`auto_pipeline` 预设下同一份工作树自动补建 PR 并通过核验。
`gh` 用 PATH 上的真实可执行替身（读写 `UR_FAKE_GH_STATE`），分支推送到本地裸仓库（`pushInsteadOf`），不碰网络。
"""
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
from test_release_3_7 import _write_real_exe_shim
import test_prompt_routing as routing
import test_release_3_9_5 as r395
from test_release_3_9_8 import DSH_SHIM
import bridge
import install_project
import workflow_data
import workflow_state


def _git_in(repo, *args):
    return subprocess.run(
        ['git', '-C', str(repo), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *args],
        check=True, capture_output=True, text=True, encoding='utf-8',
    ).stdout.strip()


def _quiet(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def _diag(case, fn, *args, **kwargs):
    with case.assertRaises(workflow_data.WorkflowError) as caught:
        fn(*args, **kwargs)
    return caught.exception.diagnostic


FAKE_GH = r'''
import json, os, re, subprocess, sys
STATE = os.environ['UR_FAKE_GH_STATE']
state = json.load(open(STATE, encoding='utf-8'))
args = sys.argv[1:]
state['calls'].append(args)


def save():
    json.dump(state, open(STATE, 'w', encoding='utf-8'))


def bare_head(branch):
    done = subprocess.run(['git', '-C', state['bare'], 'rev-parse', '--verify', '-q', 'refs/heads/' + branch], capture_output=True, text=True)
    return done.stdout.strip() or None


def node(pr):
    return {'number': pr['number'], 'state': pr.get('state', 'OPEN'), 'isDraft': False, 'mergeable': 'MERGEABLE',
            'headRefName': pr['headRefName'], 'baseRefName': pr['baseRefName'],
            'headRefOid': pr.get('headRefOid') or bare_head(pr['headRefName']),
            'url': 'https://github.com/owner/regression/pull/%d' % pr['number'], 'mergeCommit': None, 'mergeQueueEntry': None}


def by_number(number):
    return next((pr for pr in state['prs'] if pr['number'] == number), None)


if args[:2] == ['api', 'graphql']:
    query = next(a for a in args if a.startswith('query='))
    save()
    if 'pullRequests(' in query:
        branch = re.search(r'headRefName:"([^"]+)"', query).group(1)
        base = re.search(r'baseRefName:"([^"]+)"', query)
        nodes = [node(pr) for pr in state['prs'] if pr['headRefName'] == branch and pr.get('state', 'OPEN') == 'OPEN'
                 and (not base or pr['baseRefName'] == base.group(1))]
        print(json.dumps({'data': {'repository': {'pullRequests': {'nodes': nodes}}}}))
    elif re.search(r'p\d+: pullRequest\(number:\d+\)', query):
        out = {}
        for alias, number in re.findall(r'(p\d+): pullRequest\(number:(\d+)\)', query):
            pr = by_number(int(number))
            out[alias] = node(pr) if pr else None
        print(json.dumps({'data': {'repository': out}}))
    else:
        pr = by_number(int(re.search(r'pullRequest\(number:(\d+)\)', query).group(1)))
        print(json.dumps({'data': {'repository': {'pullRequest': node(pr) if pr else None}}}))
    sys.exit(0)
if args[:1] == ['api']:
    save()
    print('HTTP/2.0 200 OK\nContent-Type: application/json\n\n[]')
    sys.exit(0)
if args[:2] == ['pr', 'create']:
    value = lambda flag: args[args.index(flag) + 1]
    pr = {'number': state['next'], 'headRefName': value('--head'), 'baseRefName': value('--base'), 'title': value('--title'), 'body': value('--body')}
    if state.get('create_error'):
        # GitHub keeps one open pull request per head and base, however often gh retries the request.
        if state.get('create_error_keeps_pr') and not any(p['headRefName'] == pr['headRefName'] for p in state['prs']):
            state['next'] += 1
            state['prs'].append(pr)
        save()
        sys.stderr.write(state['create_error'])
        sys.exit(1)
    state['next'] += 1
    state['prs'].append(pr)
    save()
    print('https://github.com/owner/regression/pull/%d' % pr['number'])
    sys.exit(0)
save()
sys.exit(1)
'''

PR_CODES = ('PR_UNCREATED', 'PR_UNBOUND', 'PR_AMBIGUOUS', 'REMOTE_HEAD_UNVERIFIED')


class Release399Fixture(RealGitConsoleFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._gh_tmp = tempfile.TemporaryDirectory(prefix='ur-399-gh-')
        cls.gh_dir = Path(cls._gh_tmp.name).resolve()
        _write_real_exe_shim(cls.gh_dir, 'gh', FAKE_GH)

    @classmethod
    def tearDownClass(cls):
        cls._gh_tmp.cleanup()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.state_file = self.base_dir / 'gh-state.json'
        self.bare = self.base_dir / 'origin.git'
        subprocess.run(['git', 'init', '--bare', '-q', str(self.bare)], check=True)
        self._git('config', 'user.name', 'Fixture')
        self._git('config', 'user.email', 'fixture@example.test')
        # Pushes (and the published-head read) go to the local bare repository; the fetch URL stays the bound repository.
        self._git('config', 'url.%s.pushInsteadOf' % self.bare.as_posix(), 'https://github.com/owner/regression.git')
        self.gh()
        old_path = os.environ.get('PATH', '')
        os.environ['PATH'] = str(self.gh_dir) + os.pathsep + old_path
        os.environ['UR_FAKE_GH_STATE'] = str(self.state_file)
        self.addCleanup(os.environ.__setitem__, 'PATH', old_path)
        self.addCleanup(os.environ.pop, 'UR_FAKE_GH_STATE', None)

    def gh(self, prs=None, **extra):
        state = {'bare': str(self.bare), 'prs': list(prs or []), 'next': 7, 'calls': [], 'create_error': None}
        state.update(extra)
        self.state_file.write_text(json.dumps(state), encoding='utf-8')

    def gh_state(self):
        return json.loads(self.state_file.read_text(encoding='utf-8'))

    def gh_calls(self, *prefix):
        return [call for call in self.gh_state()['calls'] if call[:len(prefix)] == list(prefix)]

    def pr(self, number, **fields):
        return dict({'number': number, 'headRefName': 'task/M1-T1', 'baseRefName': 'main'}, **fields)

    def finished_task(self, tag, capture=True):
        """M1-T1 prepared, implemented and committed with its note backfilled, as the implementation session leaves it."""
        _quiet(workflow_state.prepare_task, self.doc, 'M1-T1', 'prep-399-' + tag)
        identity = workflow_state.read_identities(self.doc)['tasks']['M1-T1']
        wt = Path(identity['worktree']).resolve()
        wt_docs = wt / self.doc.relative_to(self.project)
        (wt / 'src').mkdir(exist_ok=True)
        (wt / 'src/m1.py').write_text('VALUE = 1\n', encoding='utf-8')
        note = wt_docs / '图谱/任务/M1-T1.md'
        r395._fill_task_note_blocks(note, 'a' * 40, '04-执行/19-模块任务拆分.md:1')
        binding = wt_docs / '_run/task-bindings/M1-T1.json'
        _git_in(wt, 'add', 'src/m1.py', str(note.relative_to(wt)), str(binding.relative_to(wt)))
        _git_in(wt, 'commit', '-m', 'feat(M1-T1): work')
        if capture:
            _quiet(workflow_state.capture_heads, wt_docs, ['M1-T1'], 'cap-399-' + tag)
        return wt, wt_docs, binding

    def push(self, wt):
        _git_in(wt, 'push', 'origin', 'HEAD:refs/heads/task/M1-T1')

    def bound(self, wt_docs):
        return workflow_state._inputs(wt_docs)[0]['tasks']['M1-T1']


class Release399VersionAndPromptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)

    run_node = routing.PromptRoutingTests.run_node
    browser = routing.PromptRoutingTests.browser

    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_9_9.py', install_project.TESTS)
        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        self.assertIn('version: "3.11.3"', (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig'))
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.9.9（2026-12-10）', zh_hist)
        for token in ('bind-pr', 'PR_UNBOUND', 'REMOTE_HEAD_UNVERIFIED', 'PR_AMBIGUOUS'):
            self.assertIn(token, zh_hist)
        self.assertIn('version = "3.11.3"', (skill_root / 'native/bridge/Cargo.toml').read_text(encoding='utf-8'))
        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            self.assertIn('version: "3.11.3"', (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig'))
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.9.9 (2026-12-10)', en_hist)
            for token in ('bind-pr', 'PR_UNBOUND', 'REMOTE_HEAD_UNVERIFIED', 'PR_AMBIGUOUS'):
                self.assertIn(token, en_hist)
            self.assertIn('bind-pr', (en_pkg / 'references/handoff-manual.md').read_text(encoding='utf-8'))
        self.assertIn('bind-pr', (skill_root / 'references/handoff-manual.md').read_text(encoding='utf-8'))
        for vault in (repo_root / 'obsidian-vault/SKILL.md', repo_root / '_install/claude/obsidian-vault/SKILL.md'):
            if vault.is_file():
                self.assertIn('version: "3.11.3"', vault.read_text(encoding='utf-8-sig'))

    def test_implementation_prompt_tells_a_single_layer_branch_how_to_bind_its_pull_request(self):
        result = self.browser(routing.payload_for('M1-T1'))
        text = result['tasks']['M1-T1']['implementation']
        self.assertIn('bind-pr --task M1-T1 --create', text)
        self.assertIn('cap-bound-M1-T1-', text)


class Release399BindPrTests(Release399Fixture):
    def test_published_branch_and_the_open_pull_request_decide_the_outcome(self):
        wt, wt_docs, binding = self.finished_task('bind')
        before = binding.read_bytes()
        # The checked HEAD is not on GitHub yet.
        diag = _diag(self, workflow_state.bind_pr, wt_docs, 'M1-T1')
        self.assertEqual((diag['code'], diag['missing']['remote']), ('BRANCH_NOT_PUBLISHED', None))
        self.push(wt)
        head = _git_in(wt, 'rev-parse', 'HEAD')

        # No open pull request: refused unless --create asks for one.
        diag = _diag(self, workflow_state.bind_pr, wt_docs, 'M1-T1')
        self.assertEqual(diag['code'], 'PR_UNCREATED')
        self.assertEqual(diag['retry'], 'bind-pr --task M1-T1 --create')
        self.assertEqual(self.gh_calls('pr', 'create'), [])
        self.assertEqual(binding.read_bytes(), before)

        # Several open pull requests for one branch are never guessed between.
        self.gh([self.pr(11), self.pr(12)])
        diag = _diag(self, workflow_state.bind_pr, wt_docs, 'M1-T1')
        self.assertEqual((diag['code'], diag['missing']), ('PR_AMBIGUOUS', [11, 12]))

        # A pull request whose head is not the local HEAD is not this work.
        self.gh([self.pr(11, headRefOid='f' * 40)])
        diag = _diag(self, workflow_state.bind_pr, wt_docs, 'M1-T1')
        self.assertEqual((diag['code'], diag['missing']['prHead'], diag['missing']['localHead']), ('PR_HEAD_MISMATCH', 'f' * 40, head))

        # A pull request against another base is not found for this task.
        self.gh([self.pr(11, baseRefName='release')])
        self.assertEqual(_diag(self, workflow_state.bind_pr, wt_docs, 'M1-T1')['code'], 'PR_UNCREATED')

        # An uncommitted change stops the binding before GitHub is asked.
        self.gh([self.pr(11)])
        (wt / 'stray.txt').write_text('x\n', encoding='utf-8')
        self.assertEqual(_diag(self, workflow_state.bind_pr, wt_docs, 'M1-T1')['code'], 'WORKTREE_DIRTY')
        (wt / 'stray.txt').unlink()

        # Exactly one open pull request on the pushed head is bound; only pr and prState change in the binding file.
        result = workflow_state.bind_pr(wt_docs, 'M1-T1')
        self.assertEqual((result['status'], result['pr'], result['created'], result['head']), ('bound', 11, False, head))
        self.assertEqual(self.gh_calls('pr', 'create'), [])
        old, new = json.loads(before), json.loads(binding.read_text(encoding='utf-8'))
        self.assertEqual(new.pop('pr'), 11)
        self.assertEqual(new.pop('prState'), 'created')
        old.pop('prState')
        self.assertEqual(new, old)
        self.assertEqual(workflow_data.uncommitted_paths(wt), [binding.relative_to(wt).as_posix()])
        # Asking again changes nothing.
        self.assertEqual(workflow_state.bind_pr(wt_docs, 'M1-T1')['status'], 'already_bound')

    def test_cli_creates_the_pull_request_only_with_create_using_only_a_gh_on_path(self):
        wt, wt_docs, binding = self.finished_task('cli')
        self.push(wt)

        def run(*extra):
            return subprocess.run([sys.executable, '-B', str(SCRIPTS / 'maintain_docs.py'), str(wt_docs), 'bind-pr', '--task', 'M1-T1', *extra],
                                  capture_output=True, text=True, encoding='utf-8', env=dict(os.environ))

        refused = run()
        self.assertEqual(refused.returncode, 2, refused.stderr)
        self.assertIn('PR_UNCREATED', refused.stderr)
        self.assertEqual(self.gh_calls('pr', 'create'), [])
        done = run('--create')
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertEqual((out['status'], out['pr'], out['created']), ('bound', 7, True))
        create = self.gh_calls('pr', 'create')[0]
        self.assertEqual(create[create.index('--repo') + 1], 'owner/regression')
        self.assertEqual((create[create.index('--base') + 1], create[create.index('--head') + 1]), ('main', 'task/M1-T1'))
        self.assertIn('M1-T1', create[create.index('--title') + 1])
        self.assertEqual(json.loads(binding.read_text(encoding='utf-8'))['pr'], 7)

    def test_a_failed_create_is_reported_unless_it_left_a_pull_request_behind(self):
        wt, wt_docs, binding = self.finished_task('fail')
        self.push(wt)
        self.gh(create_error='GraphQL: Resource not accessible by integration')
        diag = _diag(self, workflow_state.bind_pr, wt_docs, 'M1-T1', create=True)
        self.assertEqual(diag['code'], 'PR_CREATE_FAILED')
        self.assertIn('Resource not accessible', diag['missing'])
        self.assertEqual(json.loads(binding.read_text(encoding='utf-8'))['prState'], 'uncreated')
        # gh reported an error but the pull request exists (a retry after a lost response): it is bound, not created twice.
        self.gh(create_error='HTTP 502', create_error_keeps_pr=True)
        result = workflow_state.bind_pr(wt_docs, 'M1-T1', create=True)
        self.assertEqual((result['status'], result['pr'], result['created']), ('bound', 7, False))


class Release399CompletionAndReviewGateTests(Release399Fixture):
    def test_without_auto_bind_the_gap_is_named_from_what_github_has(self):
        wt, wt_docs, binding = self.finished_task('gaps')
        for prs, expected in (([], 'PR_UNCREATED'), ([self.pr(11)], 'PR_UNBOUND(#11)'), ([self.pr(11), self.pr(12)], 'PR_AMBIGUOUS')):
            self.gh(prs)
            verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'impl')
            self.assertFalse(verdict['verified'], verdict)
            self.assertEqual(verdict['missing'], [expected], verdict)
        # Resume verifies the same way, and nothing was published or bound on the way.
        self.gh([])
        self.assertEqual(bridge._kernel_verify_completion(self.doc, 'M1-T1', 'resume')['missing'], ['PR_UNCREATED'])
        self.assertEqual(self.gh_calls('pr', 'create'), [])
        self.assertEqual(json.loads(binding.read_text(encoding='utf-8'))['prState'], 'uncreated')
        self.assertNotEqual(subprocess.run(['git', '-C', str(self.bare), 'rev-parse', '--verify', '-q', 'refs/heads/task/M1-T1'], capture_output=True).returncode, 0)

    def test_auto_bind_creates_publishes_and_captures_the_final_bound_head(self):
        wt, wt_docs, binding = self.finished_task('auto')
        reviewed = _git_in(wt, 'rev-parse', 'HEAD')
        verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'impl', auto_bind_pr=True)
        self.assertTrue(verdict['verified'], verdict)
        self.assertEqual(verdict['status'], 'impl_verified')
        head = _git_in(wt, 'rev-parse', 'HEAD')
        self.assertNotEqual(head, reviewed)
        self.assertEqual(_git_in(wt, 'log', '-1', '--format=%s'), 'chore(M1-T1): bind PR identity')
        self.assertEqual(_git_in(wt, '-c', 'core.quotepath=false', 'diff', '--name-only', reviewed + '..' + head), binding.relative_to(wt).as_posix())
        self.assertEqual(_git_in(self.bare, 'rev-parse', 'refs/heads/task/M1-T1'), head)
        entry = self.bound(wt_docs)
        self.assertEqual((entry['prState'], entry['pr'], entry['head'], entry['remoteHead']), ('created', 7, head, head))
        self.assertEqual(workflow_data.uncommitted_paths(wt), [])
        self.assertEqual(len(self.gh_calls('pr', 'create')), 1)
        # Verifying again finds everything in place and creates nothing more.
        self.assertTrue(bridge._kernel_verify_completion(self.doc, 'M1-T1', 'resume', auto_bind_pr=True)['verified'])
        self.assertEqual(len(self.gh_calls('pr', 'create')), 1)

    def test_auto_bind_only_binds_a_pull_request_that_already_exists(self):
        wt, wt_docs, binding = self.finished_task('exists')
        self.push(wt)
        self.gh([self.pr(15)])
        verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'impl', auto_bind_pr=True)
        self.assertTrue(verdict['verified'], verdict)
        self.assertEqual(self.gh_calls('pr', 'create'), [])
        self.assertEqual(self.bound(wt_docs)['pr'], 15)

    def test_auto_bind_failures_are_reported_by_code_and_do_not_pass(self):
        wt, wt_docs, binding = self.finished_task('autofail')
        self.gh(create_error='HTTP 403: forbidden')
        verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'impl', auto_bind_pr=True)
        self.assertEqual((verdict['verified'], verdict['missing']), (False, ['PR_CREATE_FAILED']))
        self.assertEqual(json.loads(binding.read_text(encoding='utf-8'))['prState'], 'uncreated')
        # The branch was published before the attempt, so a retry only has the pull request left to create.
        self.gh()
        self.assertTrue(bridge._kernel_verify_completion(self.doc, 'M1-T1', 'impl', auto_bind_pr=True)['verified'])

    def test_a_bound_pull_request_whose_new_commit_is_not_published_is_reported_and_repaired_by_auto_bind(self):
        wt, wt_docs, binding = self.finished_task('remote')
        self.assertTrue(bridge._kernel_verify_completion(self.doc, 'M1-T1', 'impl', auto_bind_pr=True)['verified'])
        (wt / 'src/m1.py').write_text('VALUE = 2\n', encoding='utf-8')
        _git_in(wt, 'add', 'src/m1.py')
        _git_in(wt, 'commit', '-m', 'fix(M1-T1): rework')
        _quiet(workflow_state.capture_heads, wt_docs, ['M1-T1'], 'cap-399-rework')
        verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'resume')
        self.assertEqual(verdict['missing'], ['REMOTE_HEAD_UNVERIFIED'], verdict)
        verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'resume', auto_bind_pr=True)
        self.assertTrue(verdict['verified'], verdict)
        head = _git_in(wt, 'rev-parse', 'HEAD')
        self.assertEqual(_git_in(self.bare, 'rev-parse', 'refs/heads/task/M1-T1'), head)
        self.assertEqual(self.bound(wt_docs)['remoteHead'], head)
        self.assertEqual(len(self.gh_calls('pr', 'create')), 1)

    def test_a_review_is_not_dispatched_for_a_task_without_a_bound_pull_request_or_published_head(self):
        wt, wt_docs, binding = self.finished_task('gate')
        self.gh([])
        blocked = bridge._kernel_prepare_and_compile(self.doc, 'M1-T1', 'review')
        self.assertEqual(blocked['status'], 'blocked', blocked)
        self.assertEqual(blocked['prompt'], '')
        self.assertEqual([d['code'] for d in blocked['diagnostics']], ['PR_UNCREATED'])
        self.push(wt)
        self.gh([self.pr(11)])
        blocked = bridge._kernel_prepare_and_compile(self.doc, 'M1-T1', 'review')
        self.assertEqual([d['missing'] for d in blocked['diagnostics']], ['PR_UNBOUND(#11)'])

        self.gh([])
        self.assertTrue(bridge._kernel_verify_completion(self.doc, 'M1-T1', 'impl', auto_bind_pr=True)['verified'])
        ready = bridge._kernel_prepare_and_compile(self.doc, 'M1-T1', 'review')
        self.assertFalse([d for d in (ready.get('diagnostics') or []) if isinstance(d, dict) and d.get('code') in PR_CODES], ready)

        # Bound, but the head the reviewer would see was never read back from GitHub.
        heads = wt_docs / '_run/task-heads.json'
        proofs = json.loads(heads.read_text(encoding='utf-8'))
        proofs['tasks']['M1-T1']['remoteHead'] = None
        heads.write_text(json.dumps(proofs), encoding='utf-8')
        blocked = bridge._kernel_prepare_and_compile(self.doc, 'M1-T1', 'review')
        self.assertEqual((blocked['status'], [d['code'] for d in blocked['diagnostics']]), ('blocked', ['REMOTE_HEAD_UNVERIFIED']))

    def test_execution_check_marks_the_pull_request_as_verified_only_once_it_is_bound(self):
        wt, wt_docs, binding = self.finished_task('scope')
        before = workflow_state.verify_execution_binding(wt_docs, 'M1-T1', 'submit')
        self.assertEqual((before['prState'], before['verifiedScopes']), ('uncreated', ['local-worktree']))
        self.assertTrue(bridge._kernel_verify_completion(self.doc, 'M1-T1', 'impl', auto_bind_pr=True)['verified'])
        after = workflow_state.verify_execution_binding(wt_docs, 'M1-T1', 'submit')
        self.assertEqual((after['prState'], after['verifiedScopes']), ('created', ['local-worktree', 'bound-pr']))


class Release399RustBridgeTests(Release399Fixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def test_the_full_automation_preset_binds_the_pull_request_and_other_presets_stop_at_pr_uncreated(self):
        with tempfile.TemporaryDirectory(prefix='ur-399-rust-') as tmp:
            tdir = Path(tmp).resolve()
            trace = tdir / 'trace'
            trace.mkdir()
            (trace / 'limit_turns.txt').write_text('0', encoding='utf-8')
            shim_bins = tdir / 'bins'
            shim_bins.mkdir()
            shim = _write_cross_platform_cli(shim_bins, 'dsh', DSH_SHIM % json.dumps(str(trace)))
            wt, wt_docs, binding = self.finished_task('rust')
            hc.write_json(self.doc / '_run/local/manual-intents.json', {'M1-T1': 'doing'})
            workflow_state.refresh_runtime(self.doc, 'rt-399-rust')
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
                self.assertIn('PR_UNCREATED', manual['summaryLine'])
                self.assertEqual(self.gh_calls('pr', 'create'), [])
                self.assertEqual(json.loads(binding.read_text(encoding='utf-8'))['prState'], 'uncreated')

                _http_req(port, 'POST', '/api/config', post_h, {'preset': 'auto_pipeline'})
                auto = run_once()
                self.assertEqual(auto['phase'], 'completed', auto)
                self.assertEqual((auto.get('oracle') or {}).get('status'), 'impl_verified', auto)
                self.assertEqual(len(self.gh_calls('pr', 'create')), 1)
                entry = self.bound(wt_docs)
                head = _git_in(wt, 'rev-parse', 'HEAD')
                self.assertEqual((entry['prState'], entry['pr'], entry['head'], entry['remoteHead']), ('created', 7, head, head))
                self.assertEqual(workflow_data.uncommitted_paths(wt), [])
            finally:
                _stop_bridge_server(proc, port, post_h)


if __name__ == '__main__':
    unittest.main()
