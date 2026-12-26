"""Readonly queries, evidence preservation, explicit migration and verified runtime state."""
import argparse
import contextlib
import importlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
if (SCRIPTS / 'scripts').is_dir():
    SCRIPTS /= 'scripts'
sys.path.insert(0, str(SCRIPTS))
import maintain_docs


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    value = json.loads(json.dumps(value))
    if path.name in ('task-bindings.json', 'task-bindings'):
        # Fixtures describe every task in one value: the identity, the head they observed and, where it matters, the
        # stack. That is serialized to the current layout: one binding file per prepared task, a local plan for a
        # task not prepared yet, and head evidence (with the stack it saw) in the local proof file.
        import workflow_state
        docs = path.parent.parent
        heads_path = docs / '_run/task-heads.json'
        proofs = json.loads(heads_path.read_text()) if heads_path.exists() else {'schemaVersion': 2, 'tasks': {}}
        ready, plans = {}, {}
        for task, identity in value['tasks'].items():
            head = identity.pop('head', None)
            remote_head = identity.pop('remoteHead', None)
            stack = identity.pop('stack', None)
            if identity.get('setupState') == 'planned':
                plans[task] = {key: identity[key] for key in ('repository', 'worktree', 'branch', 'baseBranch', 'parent') if key in identity}
                continue
            ready[task] = identity
            if head is not None:
                proofs['tasks'][task] = {'head': head, 'remoteHead': remote_head or (head if identity['prState'] == 'created' else None),
                    'contractHash': identity['contractHash'], 'bindingHash': workflow_state.identity_hash(identity),
                    'stack': dict(stack, heads=stack.get('heads', {})) if isinstance(stack, dict) else None,
                    'purpose': 'fixture', 'verificationId': 'fixture', 'checkoutRole': 'task', 'checkoutBranch': identity['branch'],
                    'checkoutRoot': os.path.normpath(os.path.join(workflow_state.main_checkout(docs), identity['worktree']))}
        if proofs['tasks']:
            heads_path.write_text(json.dumps(proofs), encoding='utf-8')
        workflow_state.write_bindings(docs, {'schemaVersion': 2, 'tasks': ready})
        local_path = docs / '_run/task-local.json'
        local = json.loads(local_path.read_text()) if local_path.exists() else {'schemaVersion': 2, 'plans': {}, 'prepared': {}}
        local['plans'].update(plans)
        for task in ready:
            local['prepared'].pop(task, None)
        if plans or local_path.exists():
            local_path.write_text(json.dumps(local), encoding='utf-8')
        return
    path.write_text(json.dumps(value), encoding='utf-8')


def bindings_of(docs):
    """The identities a documentation root knows, as one value in stored form: the shape fixtures write."""
    import workflow_state
    return workflow_state.stored_bindings(docs)


def tree(root):
    return {str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob('*') if p.is_file()}


class ReadonlyMaintenanceTests(unittest.TestCase):
    def test_status_never_exports_or_replaces_filled_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            evidence = root / '_run/M1-T1.evidence-template.json'
            write(evidence, {'scope': 'task-contract', 'tasks': {'M1-T1': {
                'contractHash': 'old', 'verdict': 'pass', 'evidence': ['real evidence']}}})
            before = tree(root)
            checked = {'sourceVersion': 'v1', 'contracts': {'M1-T1': {'hash': 'new'}}}
            report = type('Report', (), {'items': []})()
            with patch.object(maintain_docs, 'state', return_value=({}, checked)), \
                 patch.object(maintain_docs.review, 'review', return_value=report), \
                 patch.object(maintain_docs, 'readiness', return_value={'M1-T1': {'ready': True}}), \
                 patch.object(maintain_docs, 'stale_reasons', return_value=[]), \
                 patch.object(maintain_docs, 'runtime_drift', return_value=[]), \
                 contextlib.redirect_stdout(io.StringIO()):
                maintain_docs.status(root, argparse.Namespace(task='M1-T1'))
            self.assertEqual(tree(root), before)

    def test_state_does_not_generate_repair_notes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(maintain_docs.build_docs, 'collect', return_value=(None, [])), \
                 patch.object(maintain_docs.build_docs, 'extract', return_value={'tasks': [], 'edges': [], 'endpoints': []}), \
                 patch.object(maintain_docs.build_docs, 'read_batch_records', return_value=[]), \
                 patch.object(maintain_docs.build_docs, 'inject_repair_tasks', return_value=([], {})), \
                 patch.object(maintain_docs, 'analyze', return_value={}):
                maintain_docs.state(root)
            self.assertEqual(list(root.rglob('*')), [])

    def test_workspace_git_failure_never_produces_delete_command(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'custom-docs'
            root.mkdir()
            write(root / '_run/presentation.json', {'handoff': {'repo': 'demo'}})
            write(root / '_run/project-config.json', {'schemaVersion': 2, 'projectRoot': temp, 'docsRoot': str(root)})
            (Path(temp).parent / ('demo-batch-never-delete-' + root.parent.name)).mkdir(exist_ok=True)
            try:
                with patch.object(maintain_docs.build_docs, 'progress_state', return_value={}), \
                     patch.object(maintain_docs.subprocess, 'run', return_value=type('Run', (), {'returncode': 1, 'stdout': '', 'stderr': 'git unavailable'})()), \
                     contextlib.redirect_stdout(io.StringIO()) as output:
                    with self.assertRaises(ValueError):
                        maintain_docs.workspace(root, None)
                self.assertNotIn('rm -rf', output.getvalue())
            finally:
                (Path(temp).parent / ('demo-batch-never-delete-' + root.parent.name)).rmdir()


class WorkflowDataTests(unittest.TestCase):
    def setUp(self):
        self.data = importlib.import_module('workflow_data')
        self.runtime = importlib.import_module('workflow_state')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        self.root = self.project / 'custom/spec'
        self.root.mkdir(parents=True)
        write(self.root / '_run/project-config.json', {'schemaVersion': 2,
              'projectRoot': str(self.project), 'docsRoot': str(self.root)})

    def test_atomic_publish_restores_all_original_bytes_on_write_error(self):
        first, second = self.root / 'one.txt', self.root / 'two.txt'
        first.write_text('original one')
        second.write_text('original two')
        before = tree(self.root)
        actual_replace = self.data.os.replace
        count = 0
        def fail_second(source, destination):
            nonlocal count
            if Path(destination) in (first, second):
                count += 1
                if count == 2:
                    raise OSError('disk failure')
            return actual_replace(source, destination)
        with patch.object(self.data.os, 'replace', side_effect=fail_second):
            with self.assertRaises(OSError):
                self.data.atomic_publish(self.root, 'atomic-1', {first: b'new one', second: b'new two'})
        after = tree(self.root)
        for name, value in before.items():
            self.assertEqual(after[name], value)
        log = json.loads((self.root / '_run/transactions/atomic-1.json').read_text())
        self.assertEqual(log['status'], 'failed')
        self.data.atomic_publish(self.root, 'atomic-1', {first: b'new one', second: b'new two'})
        self.assertEqual(first.read_bytes(), b'new one')

    def test_finished_journal_keeps_identities_not_bytes_and_relative_keys(self):
        """日志原先在提交后仍保留每个目标的旧内容，并把前一份日志整份嵌进去；目标以绝对路径为键。"""
        target = self.root / 'index.html'
        target.write_text('previous reader ' * 200)
        self.data.atomic_publish(self.root, 'slim', {target: b'new reader'})
        journal = json.loads((self.root / '_run/transactions/slim.json').read_text())
        self.assertEqual(list(journal['targets']), ['index.html'])
        self.assertEqual(journal['before'], [{'path': 'index.html', 'bytes': 3200, 'sha256': journal['before'][0]['sha256']}])
        self.assertLess((self.root / '_run/transactions/slim.json').stat().st_size, 1000)
        self.assertNotIn(str(self.project), json.dumps(journal))
        self.assertEqual(self.data.atomic_publish(self.root, 'slim', {target: b'new reader'})['status'], 'committed')
        outside = self.project / 'AGENTS.md'
        self.data.atomic_publish(self.root, 'outside', {outside: b'guide'}, allowed_roots=[self.root, self.project])
        self.assertEqual(list(json.loads((self.root / '_run/transactions/outside.json').read_text())['targets']), ['../../AGENTS.md'])

    def test_old_journals_are_pruned_and_heavy_ones_compacted(self):
        import base64
        import os
        import time
        folder = self.root / '_run/transactions'
        folder.mkdir(parents=True)
        heavy = {'schemaVersion': 2, 'id': 'heavy', 'status': 'committed', 'targets': {},
                 'before': [{'path': 'index.html', 'content': base64.b64encode(b'x' * 5000).decode('ascii'), 'atimeNs': 1, 'mtimeNs': 1}],
                 'attempts': [{'status': 'failed', 'error': 'disk', 'before': [{'path': 'index.html', 'content': 'eA=='}], 'targets': {}}]}
        (folder / 'heavy.json').write_text(json.dumps(heavy))
        (folder / 'running.json').write_text(json.dumps(dict(heavy, id='running', status='publishing')))
        files, saved = self.data.compact_transactions(self.root)
        self.assertEqual(files, 1)
        self.assertGreater(saved, 5000)
        compacted = json.loads((folder / 'heavy.json').read_text())
        self.assertEqual(compacted['before'], [{'path': 'index.html', 'bytes': 5000, 'sha256': compacted['before'][0]['sha256']}])
        self.assertEqual(compacted['attempts'], [{'status': 'failed', 'error': 'disk'}])
        self.assertIn('content', json.loads((folder / 'running.json').read_text())['before'][0])
        old = time.time() - 40 * 86400
        for name in ('heavy.json', 'running.json'):
            os.utime(str(folder / name), (old, old))
        self.assertEqual(self.data.prune_transactions(self.root, keep=5), 0)
        self.assertEqual(self.data.prune_transactions(self.root, keep=0), 1)
        self.assertEqual(sorted(path.name for path in folder.glob('*.json')), ['running.json'])

    def crlf_checkout(self):
        """core.autocrlf=true 下检出的工作树（Git for Windows 的默认），其中两个文件随后被按 LF 重写、一个真的改了内容。"""
        import subprocess
        def git(where, *arguments):
            return subprocess.run(['git', '-C', str(where), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *arguments],
                                  capture_output=True, text=True, encoding='utf-8', check=True).stdout
        repo = Path(self.temp.name) / 'crlf-repo'
        repo.mkdir()
        git(repo, 'init')
        git(repo, 'config', 'core.autocrlf', 'false')
        for name in ('tool.py', 'docs/notes.md', 'real.txt'):
            (repo / name).parent.mkdir(exist_ok=True)
            (repo / name).write_bytes(b'one\ntwo\nthree\n')
        git(repo, 'add', '--all')
        git(repo, 'commit', '-m', 'base')
        git(repo, 'config', 'core.autocrlf', 'true')
        tree = Path(self.temp.name) / 'crlf-tree'
        git(repo, 'worktree', 'add', '-b', 'task', str(tree))
        self.assertEqual((tree / 'tool.py').read_bytes(), b'one\r\ntwo\r\nthree\r\n')
        for name in ('tool.py', 'docs/notes.md'):
            (tree / name).write_bytes(b'one\ntwo\nthree\n')
        return tree, git

    def test_failed_preparation_removes_its_worktree_unless_someone_wrote_there(self):
        """准备失败时只在「工作树里没有别人写过东西」的前提下删掉它。判断靠文件大小和修改时间，不再把整个工作树读两三遍。"""
        import install_project
        self.planned_git_fixture()
        with contextlib.redirect_stdout(io.StringIO()):
            self.runtime.refresh_runtime(self.root, 'planned')
        def fails(docs, root=None, worktree_only=False):
            raise ValueError('installer failed')
        with patch.object(install_project, 'install', fails), self.assertRaisesRegex(ValueError, 'installer failed'):
            self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-fails')
        self.assertFalse(self.target.exists())
        record = json.loads((self.root / '_run/preparations/prepare-fails.json').read_text(encoding='utf-8'))
        self.assertEqual((record['status'], record.get('restored')), ('failed', True))
        def writes_then_fails(docs, root=None, worktree_only=False):
            (Path(root) / 'someone-elses-work.txt').write_text('keep me', encoding='utf-8')
            raise ValueError('installer failed late')
        with patch.object(install_project, 'install', writes_then_fails), self.assertRaisesRegex(ValueError, 'installer failed late'):
            self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-fails-with-foreign-work')
        self.assertTrue((self.target / 'someone-elses-work.txt').is_file())
        record = json.loads((self.root / '_run/preparations/prepare-fails-with-foreign-work.json').read_text(encoding='utf-8'))
        self.assertEqual((record['status'], record['restoreError']['code']), ('rollback_failed', 'PREPARATION_ROLLBACK_CONFLICT'))

    def test_workspace_recognises_a_worktree_named_by_a_relative_path(self):
        """绑定里的工作树是相对主检出的路径。workspace 原先拿它直接去和 git worktree list 的绝对路径比，在用的工作树被报成未注册。"""
        self.planned_git_fixture()
        with contextlib.redirect_stdout(io.StringIO()):
            self.runtime.refresh_runtime(self.root, 'planned')
            self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-for-workspace')
        write(self.root / '_run/window-bindings.json', {'schemaVersion': 2, 'windows': {
            'w1': {'tasks': ['M1-T1'], 'worktree': 'task-checkout'}, 'w2': {'tasks': ['M1-T1'], 'worktree': 'never-created'}}})
        previous = os.getcwd()
        os.chdir(self.temp.name)        # the answer must not depend on where the command is run from
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                maintain_docs.workspace(self.root, argparse.Namespace())
        finally:
            os.chdir(previous)
        owners = {(item['owner'], item['kind']): item for item in json.loads(out.getvalue())['owners']}
        self.assertEqual((owners[('M1-T1', 'task-worktree')]['path'], owners[('M1-T1', 'task-worktree')]['registered']), ('task-checkout', True))
        self.assertTrue(owners[('w1', 'window-worktree')]['registered'])
        self.assertFalse(owners[('w2', 'window-worktree')]['registered'])

    def test_rewriting_line_endings_does_not_make_a_worktree_dirty(self):
        """Git 记着检出时的文件大小，大小一变就报已修改，不比内容。按 LF 重写 CRLF 检出的文件就是这种情况。"""
        tree, git = self.crlf_checkout()
        listed = git(tree, 'status', '--porcelain').split()
        self.assertIn('tool.py', listed)                      # what git status says
        self.assertEqual(git(tree, 'diff', '--name-only', 'HEAD').strip(), '')
        self.assertEqual(self.data.uncommitted_paths(tree), [])
        (tree / 'real.txt').write_bytes(b'one\ntwo\nchanged\n')
        (tree / 'new 文件.txt').write_text('untracked', encoding='utf-8')
        self.assertEqual(sorted(self.data.uncommitted_paths(tree)), ['new 文件.txt', 'real.txt'])

    def test_refresh_clears_phantom_entries_and_leaves_real_changes(self):
        tree, git = self.crlf_checkout()
        (tree / 'real.txt').write_bytes(b'one\ntwo\nchanged\n')
        refreshed = self.data.refresh_unchanged(tree / 'docs', [tree / 'tool.py', tree / 'docs/notes.md', tree / 'real.txt'])
        self.assertEqual(sorted(refreshed), ['docs/notes.md', 'tool.py'])
        self.assertEqual(git(tree, 'status', '--porcelain').split(), ['M', 'real.txt'])
        self.assertEqual(git(tree, 'diff', '--cached', '--name-only').strip(), '')
        self.assertEqual(self.data.refresh_unchanged(tree), [])
        self.assertEqual(self.data.refresh_unchanged(Path(self.temp.name)), [])

    def test_conflicting_evidence_stops_without_mutation(self):
        a = {'taskId': 'M1-T1', 'contractHash': 'v1', 'recordId': 'r1', 'verdict': 'pass'}
        b = dict(a, verdict='revise')
        with self.assertRaisesRegex(ValueError, 'EVIDENCE_CONFLICT'):
            self.data.merge_evidence([a], [b])
        self.assertEqual(self.data.merge_evidence([a], [a]), [a])

    def test_explicit_template_export_preserves_completed_template(self):
        path = self.root / '_run/M1-T1.evidence-template.json'
        write(path, {'scope': 'task-contract', 'tasks': {'M1-T1': {'contractHash': 'old', 'verdict': 'pass', 'evidence': ['proof']}}})
        original = path.read_bytes()
        result = maintain_docs.evidence_template(self.root, {'contracts': {'M1-T1': {'hash': 'new'}}}, ['M1-T1'], path.name)
        self.assertEqual(path.read_bytes(), original)
        self.assertNotEqual(Path(result), path)
        self.assertEqual(json.loads(Path(result).read_text())['supersedes'], path.name)

    def test_missing_runtime_is_blocked_and_query_is_readonly(self):
        before = tree(self.root)
        result = self.runtime.read_runtime(self.root, ['M1-T1'])
        self.assertEqual(result['status'], 'blocked')
        self.assertFalse(result['tasks']['M1-T1']['dispatchable'])
        self.assertEqual(tree(self.root), before)

    def github(self, answer, stack=None):
        """替换三条读取路径：单个 PR 的查询、refresh-runtime 默认使用的批量查询，以及「这个 PR 在哪个开放的栈里」。
        stack 是 GitHub 返回的栈对象、返回它的函数，或 None（不在任何栈里）。"""
        import github_stack
        both = contextlib.ExitStack()
        both.enter_context(patch.object(self.runtime, 'query_github', side_effect=answer))
        both.enter_context(patch.object(self.runtime, 'query_github_batch',
                                        side_effect=lambda bindings: ({binding['taskId']: answer(binding) for binding in bindings}, {})))
        both.enter_context(patch.object(github_stack, 'discover_stack',
                                        side_effect=lambda binding: json.loads(json.dumps(stack() if callable(stack) else stack))))
        return both

    def bindings(self):
        write(self.root / '_run/task-bindings.json', {'schemaVersion': 2, 'tasks': {
            'M1-T1': {'taskId': 'M1-T1', 'repository': 'owner/repo', 'worktree': '.',
                      'branch': 'task/t1', 'contractHash': 'contract-v1', 'setupState': 'ready', 'prState': 'created', 'pr': 42, 'head': 'a' * 40}}})

    def two_created_bindings(self, **extra):
        write(self.root / '_run/task-bindings.json', {'schemaVersion': 2, 'tasks': {
            task: dict({'taskId': task, 'repository': 'owner/repo', 'worktree': '.', 'branch': 'task/' + task,
                        'contractHash': 'contract-v1', 'setupState': 'ready', 'prState': 'created', 'pr': number, 'head': str(number)[-1] * 40}, **extra)
            for task, number in (('M1-T1', 41), ('M1-T2', 42))}})

    @staticmethod
    def pull_request(number, **updates):
        return dict({'number': number, 'state': 'OPEN', 'headRefOid': str(number)[-1] * 40, 'headRefName': 'task/M1-T' + str(number - 40),
                     'baseRefName': 'main', 'url': 'https://github.com/owner/repo/pull/' + str(number), 'mergeCommit': None,
                     'mergeQueueEntry': None}, **updates)

    def gh_answers(self, *responses):
        """把 gh 换成按顺序应答的替身：每项是 (退出码, stdout, stderr)。返回收到的命令行。"""
        import subprocess
        github_stack = importlib.import_module('github_stack')
        calls, queue = [], list(responses)
        def run(command, **options):
            calls.append(command)
            code, out, err = queue.pop(0)
            return subprocess.CompletedProcess(command, code, out, err)
        self._enter(patch.object(github_stack.subprocess, 'run', side_effect=run))
        sleeps = []
        self._enter(patch.object(github_stack.time, 'sleep', side_effect=sleeps.append))
        return calls, sleeps

    def _enter(self, context):
        value = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        return value

    def test_refresh_reads_all_bound_prs_in_one_request(self):
        self.two_created_bindings()
        body = json.dumps({'data': {'repository': {'p41': self.pull_request(41), 'p42': self.pull_request(42)}}})
        calls, _ = self.gh_answers((0, body, ''))
        result = self.runtime.refresh_runtime(self.root, 'batched')
        self.assertEqual(len(calls), 1)
        query = next(argument for argument in calls[0] if argument.startswith('query='))
        self.assertIn('p41: pullRequest(number:41)', query)
        self.assertIn('p42: pullRequest(number:42)', query)
        self.assertNotIn('mergeStateStatus', query)
        self.assertEqual({task: entry['githubState'] for task, entry in result['tasks'].items()}, {'M1-T1': 'PR_OPEN', 'M1-T2': 'PR_OPEN'})
        self.assertNotIn('unavailable', result)

    def test_one_unresolved_pr_blocks_only_its_own_task(self):
        """真实返回的形状：个别 PR 解析不了时 gh 退出码为 1，stdout 仍是带 data 和 errors 的 JSON。"""
        self.two_created_bindings()
        partial = json.dumps({'data': {'repository': {'p41': self.pull_request(41), 'p42': None}},
                              'errors': [{'type': 'NOT_FOUND', 'path': ['repository', 'p42'],
                                          'message': 'Could not resolve to a PullRequest with the number of 42.'}]})
        self.gh_answers((1, partial, 'gh: Could not resolve to a PullRequest with the number of 42.'),
                        (1, partial, 'gh: Could not resolve to a PullRequest with the number of 42.'),
                        (0, json.dumps({'data': {'repository': {'p41': self.pull_request(41), 'p42': self.pull_request(42)}}}), ''))
        result = self.runtime.refresh_runtime(self.root, 'partial')
        self.assertEqual((result['status'], result['unavailable']), ('current', ['M1-T2']))
        self.assertEqual(result['tasks']['M1-T1']['githubState'], 'PR_OPEN')
        blocked = result['tasks']['M1-T2']
        self.assertEqual((blocked['githubState'], blocked['dispatchable'], blocked['diagnostic']['code']), ('unknown', False, 'GITHUB_FACT_UNAVAILABLE'))
        self.assertIn('Could not resolve', blocked['diagnostic']['missing'])
        self.assertEqual(self.runtime.read_runtime(self.root)['status'], 'current')
        with self.assertRaisesRegex(ValueError, 'RUNTIME_EXECUTION_BLOCKED.*GITHUB_FACT_UNAVAILABLE'):
            self.runtime.verify_execution_binding(self.root, 'M1-T2', 'submit')
        # 同一事务 ID 重试、结果相同：沿用已记录的事实。
        self.assertEqual(self.runtime.refresh_runtime(self.root, 'partial')['unavailable'], ['M1-T2'])
        # PR 之后查到了：这是新事实，要用新的事务 ID。
        with self.assertRaisesRegex(ValueError, 'EVIDENCE_CONFLICT'):
            self.runtime.refresh_runtime(self.root, 'partial')

    def test_request_that_fails_as_a_whole_keeps_the_previous_snapshot(self):
        self.two_created_bindings()
        ok = json.dumps({'data': {'repository': {'p41': self.pull_request(41), 'p42': self.pull_request(42)}}})
        calls, sleeps = self.gh_answers((0, ok, ''), (1, '', 'gh: HTTP 502'), (1, '', 'gh: HTTP 502'), (1, '', 'gh: HTTP 502'), (1, '', 'gh: HTTP 502'))
        self.runtime.refresh_runtime(self.root, 'good')
        with self.assertRaisesRegex(ValueError, 'GITHUB_QUERY_FAILED'):
            self.runtime.refresh_runtime(self.root, 'outage')
        self.assertEqual((len(calls), sleeps), (5, [2, 4, 8]))
        after = self.runtime.read_runtime(self.root)
        self.assertEqual(after['status'], 'stale')
        self.assertEqual(after['tasks']['M1-T1']['githubState'], 'PR_OPEN')

    def test_merge_state_status_is_not_a_queue_signal(self):
        """mergeStateStatus 没有 QUEUED 这个取值；排队只看 mergeQueueEntry。"""
        self.bindings()
        fact = self.pull_request(42, headRefOid='a' * 40, headRefName='task/t1', mergeStateStatus='QUEUED')
        self.runtime.refresh_runtime(self.root, 'not-queued', query=lambda binding: fact)
        self.assertEqual(self.runtime.read_runtime(self.root)['tasks']['M1-T1']['githubState'], 'PR_OPEN')

    def test_enterprise_host_changes_the_expected_urls_and_the_gh_target(self):
        self.two_created_bindings(host='ghe.example.com')
        body = json.dumps({'data': {'repository': {
            'p41': self.pull_request(41, url='https://ghe.example.com/owner/repo/pull/41'),
            'p42': self.pull_request(42, url='https://ghe.example.com/owner/repo/pull/42')}}})
        calls, _ = self.gh_answers((0, body, ''))
        result = self.runtime.refresh_runtime(self.root, 'enterprise')
        self.assertEqual(calls[0][:5], ['gh', 'api', 'graphql', '--hostname', 'ghe.example.com'])
        self.assertEqual(result['tasks']['M1-T1']['githubState'], 'PR_OPEN')
        self.two_created_bindings(host='https://ghe.example.com')
        with self.assertRaisesRegex(ValueError, 'TASK_REPOSITORY_INVALID'):
            self.runtime.refresh_runtime(self.root, 'bad-host')

    def test_queue_does_not_land_and_merged_requires_complete_evidence(self):
        self.bindings()
        fact = {'number': 42, 'state': 'OPEN', 'headRefOid': 'a' * 40, 'headRefName': 'task/t1',
                'mergeQueueEntry': {'id': 'entry-1'}, 'mergeCommit': None, 'url': 'https://github.com/owner/repo/pull/42'}
        self.runtime.refresh_runtime(self.root, 'refresh-1', query=lambda binding: fact)
        result = self.runtime.read_runtime(self.root)
        self.assertEqual(result['tasks']['M1-T1']['status'], 'waiting_merge')
        fact.update(state='MERGED', mergeQueueEntry=None, mergeCommit={'oid': 'b' * 40})
        self.runtime.refresh_runtime(self.root, 'refresh-2', query=lambda binding: fact)
        result = self.runtime.read_runtime(self.root)
        self.assertEqual(result['tasks']['M1-T1']['status'], 'done')
        self.assertEqual(result['tasks']['M1-T1']['mergeCommit'], 'b' * 40)

    def test_failed_refresh_preserves_snapshot_but_blocks_execution(self):
        self.bindings()
        fact = {'number': 42, 'state': 'MERGED', 'headRefOid': 'a' * 40, 'headRefName': 'task/t1',
                'mergeCommit': {'oid': 'b' * 40}, 'url': 'https://github.com/owner/repo/pull/42'}
        self.runtime.refresh_runtime(self.root, 'refresh-1', query=lambda binding: fact)
        def outage(binding):
            raise self.data.WorkflowError('GITHUB_QUERY_FAILED', binding['taskId'], 'HTTP 502', 'owner/repo', 'refresh-runtime with same transaction ID')
        with self.assertRaisesRegex(ValueError, 'GITHUB_QUERY_FAILED'):
            self.runtime.refresh_runtime(self.root, 'refresh-2', query=outage)
        result = self.runtime.read_runtime(self.root)
        self.assertEqual(result['status'], 'stale')
        self.assertEqual(result['tasks']['M1-T1']['status'], 'done')
        self.assertFalse(result['tasks']['M1-T1']['dispatchable'])
        self.assertTrue(list((self.root / '_run/github-facts').glob('*.json')))

    def test_binding_change_invalidates_snapshot_without_write(self):
        self.bindings()
        fact = {'number': 42, 'state': 'OPEN', 'headRefOid': 'a' * 40, 'headRefName': 'task/t1',
                'mergeStateStatus': 'CLEAN', 'mergeCommit': None, 'url': 'https://github.com/owner/repo/pull/42'}
        self.runtime.refresh_runtime(self.root, 'refresh-1', query=lambda binding: fact)
        path = self.root / '_run/task-bindings.json'
        value = bindings_of(self.root)
        value['tasks']['M1-T1']['head'] = 'c' * 40
        write(path, value)
        before = tree(self.root)
        result = self.runtime.read_runtime(self.root)
        self.assertEqual(result['status'], 'stale')
        self.assertEqual(tree(self.root), before)

    def migration_fixture(self):
        from test_maintenance import legacy_fixture
        self.root = legacy_fixture(self.project)
        write(self.root / '_run/task-contracts.json', {'schemaVersion': 1, 'tasks': {}})
        self.migration_input = {'tasks': {f'M1-T{index}': {'capabilities': ['types'], 'ruleIds': []} for index in range(1, 4)}, 'handoff': {'calibration': {'enabled': False}}, 'entryDeclarations': {'routes': [], 'pages': []}}
        note = self.root / '图谱/任务/M1-T1.md'
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text('status: done\n<!-- code:begin -->real code reference<!-- code:end -->\n'
                        '<!-- notes:begin -->authored note<!-- notes:end -->\n'
                        '<!-- verification:begin -->real evidence<!-- verification:end -->', encoding='utf-8')
        (self.root / '_run/judgments.jsonl').write_text('{"record":"historical"}\n', encoding='utf-8')

    def test_migration_missing_semantics_blocks_without_rewriting_inputs(self):
        self.migration_fixture()
        original = (self.root / '_run/task-contracts.json').read_bytes()
        with self.assertRaisesRegex(ValueError, 'MIGRATION_INPUT_INCOMPLETE'):
            self.data.migrate_project(self.root, self.project, 'migration-1')
        self.assertEqual((self.root / '_run/task-contracts.json').read_bytes(), original)

    def test_migration_preserves_records_and_protected_blocks_and_is_idempotent(self):
        self.migration_fixture()
        preserved = {name: (self.root / name).read_bytes() for name in ('图谱/任务/M1-T1.md', '_run/judgments.jsonl')}
        self.data.migrate_project(self.root, self.project, 'migration-2', self.migration_input)
        first = tree(self.root)
        self.data.migrate_project(self.root, self.project, 'migration-2', self.migration_input)
        self.assertEqual(tree(self.root), first)
        for name, value in preserved.items():
            self.assertEqual((self.root / name).read_bytes(), value)
        self.assertEqual(json.loads((self.root / '_run/task-contracts.json').read_text())['schemaVersion'], 2)

    def test_migration_draft_is_derived_from_legacy_data_and_must_be_reviewed(self):
        """旧项目迁移要逐任务补能力、规则、章节引用和技能字段。这些能从旧数据机械推出：先出草稿，人核对后再迁移。"""
        self.migration_fixture()
        path = self.root / '_run/presentation.json'
        presentation = json.loads(path.read_text())
        presentation['handoff']['taskSkills'] = {'M1-T1': ['gh-stack', 'house-style']}
        presentation['handoff']['architecture'] = {'shared': {'errors': '错误统一为 code 与 message'}, 'backend': {'layers': '路由、服务、存储三层'}}
        write(path, presentation)
        before = tree(self.root)
        draft = self.data.migration_draft(self.root, self.project)
        self.assertEqual(tree(self.root), before)
        self.assertTrue(draft['draft'])
        self.assertEqual(sorted(draft['tasks']), ['M1-T1', 'M1-T2', 'M1-T3'])
        self.assertEqual(draft['tasks']['M1-T1']['capabilities'], ['backend'])
        self.assertEqual(draft['tasks']['M1-T1']['ruleIds'], ['arch-shared-errors', 'arch-backend-layers'])
        self.assertEqual([(rule['id'], rule['capabilities'], rule['source']['block']) for rule in draft['handoff']['ruleRegistry']],
                         [('arch-shared-errors', [], 'handoff.architecture.shared.errors'),
                          ('arch-backend-layers', ['backend'], 'handoff.architecture.backend.layers')])
        self.assertEqual(draft['handoff']['calibration'], {'enabled': False})
        self.assertEqual(draft['entryDeclarations'], {'routes': [], 'pages': []})
        known, unknown = draft['taskSkills']['M1-T1']
        self.assertNotIn('<TODO>', json.dumps(known, ensure_ascii=False))
        self.assertEqual(set(unknown.values()), {'<TODO>'})
        self.assertTrue(any('house-style' in line for line in draft['review']))

        with self.assertRaisesRegex(ValueError, 'MIGRATION_DRAFT_UNREVIEWED'):
            self.data.migrate_project(self.root, self.project, 'drafted', draft)
        reviewed = {key: value for key, value in draft.items() if key != 'draft'}
        with self.assertRaisesRegex(ValueError, r'MIGRATION_DRAFT_PLACEHOLDER.*taskSkills\.M1-T1\[1\]\.when'):
            self.data.migrate_project(self.root, self.project, 'drafted', reviewed)
        self.assertEqual(tree(self.root), before)
        # 以 TODO 这个词开头的正文不是占位符。
        reviewed['taskSkills']['M1-T1'][1] = {field: 'TODO list house style: ' + field for field in unknown}
        self.data.migrate_project(self.root, self.project, 'drafted', reviewed)
        migrated = json.loads((self.root / '_run/task-contracts.json').read_text())
        self.assertEqual((migrated['schemaVersion'], migrated['tasks']['M1-T1']['ruleIds']), (2, ['arch-shared-errors', 'arch-backend-layers']))
        self.assertIsNone(self.data.migration_draft(self.root, self.project))

    def test_legacy_skill_requires_explicit_details_and_preserves_name_roles_and_trigger(self):
        self.migration_fixture()
        path = self.root / '_run/presentation.json'
        presentation = json.loads(path.read_text())
        presentation['handoff']['taskSkills'] = {'M1-T1': [{'name': 'custom-skill', 'when': 'before coding', 'why': 'task invariant'}]}
        write(path, presentation)
        with self.assertRaisesRegex(ValueError, 'MIGRATION_INPUT_INCOMPLETE'):
            self.data.migrate_project(self.root, self.project, 'migration-skills', self.migration_input)
        self.migration_input['taskSkills'] = {'M1-T1': [{'input': 'current task', 'actions': ['inspect'], 'forbidden': ['publish'],
            'evidence': ['report'], 'dependencyCheck': 'installed skill file'}]}
        self.data.migrate_project(self.root, self.project, 'migration-skills', self.migration_input)
        skill = json.loads(path.read_text())['handoff']['taskSkills']['M1-T1'][0]
        self.assertEqual(skill['roles'], ['impl', 'review'])
        self.assertEqual(skill['when'], 'before coding')
        self.assertEqual(skill['why'], 'task invariant')

    def test_batch_migration_retains_old_markdown_and_demands_explicit_round(self):
        self.migration_fixture()
        path = self.root / '_run/batches/old.md'
        path.parent.mkdir()
        path.write_text('---\nbatch: 1\ntasks: M1-T1,M1-T2,M1-T3\ndate: 2026-11-10\nverdict: clean\ntests: pass\n---\nRecorded evidence.', encoding='utf-8')
        original = path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'BATCH_MIGRATION_INPUT_INCOMPLETE'):
            self.data.migrate_project(self.root, self.project, 'migration-batch', self.migration_input)
        self.migration_input['batchRecords'] = {'old.md': {'id': 'batch-1-r1', 'round': 1, 'required_checks': ['test strings']}}
        self.data.migrate_project(self.root, self.project, 'migration-batch', self.migration_input)
        record = json.loads((self.root / '_run/batch-records/batch-1-r1.json').read_text())
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(record['round'], 1)
        self.assertEqual(record['sourceHash'], self.data.digest(original))

    def test_generated_snapshot_cannot_forge_done(self):
        self.bindings()
        fact = {'number': 42, 'state': 'OPEN', 'headRefOid': 'a' * 40, 'headRefName': 'task/t1',
                'mergeCommit': None, 'url': 'https://github.com/owner/repo/pull/42'}
        self.runtime.refresh_runtime(self.root, 'refresh-1', query=lambda binding: fact)
        path = self.root / '_run/runtime-state.json'
        value = json.loads(path.read_text())
        value['tasks']['M1-T1']['status'] = 'done'
        write(path, value)
        runtime = self.runtime.read_runtime(self.root)
        self.assertEqual(runtime['status'], 'stale')
        self.assertFalse(runtime['tasks']['M1-T1']['dispatchable'])

    def test_successful_retry_after_refresh_failure_reuses_transaction(self):
        self.bindings()
        fact = {'number': 42, 'state': 'OPEN', 'headRefOid': 'a' * 40, 'headRefName': 'task/t1',
                'mergeCommit': None, 'url': 'https://github.com/owner/repo/pull/42'}
        def outage(binding):
            raise self.data.WorkflowError('GITHUB_QUERY_FAILED', binding['taskId'], 'HTTP 502', 'owner/repo', 'refresh-runtime with same transaction ID')
        with self.assertRaisesRegex(ValueError, 'GITHUB_QUERY_FAILED'):
            self.runtime.refresh_runtime(self.root, 'same-refresh', query=outage)
        self.assertEqual(self.runtime.read_runtime(self.root)['status'], 'blocked')
        self.runtime.refresh_runtime(self.root, 'same-refresh', query=lambda binding: fact)
        self.assertEqual(self.runtime.read_runtime(self.root)['status'], 'current')

    def test_binding_mismatch_blocks_only_its_own_task(self):
        """一个任务的 PR 被人推了新提交，或绑定写错了号：只有它不可执行，别的任务不受牵连。"""
        self.two_created_bindings()
        def moved(binding):
            return self.pull_request(binding['pr'], headRefOid='f' * 40) if binding['pr'] == 42 else self.pull_request(binding['pr'])
        result = self.runtime.refresh_runtime(self.root, 'moved', query=moved)
        self.assertEqual((result['status'], result['unavailable']), ('current', ['M1-T2']))
        self.assertEqual(result['tasks']['M1-T1']['githubState'], 'PR_OPEN')
        blocked = result['tasks']['M1-T2']
        self.assertEqual((blocked['githubState'], blocked['dispatchable'], blocked['diagnostic']['code']), ('unknown', False, 'GITHUB_BINDING_MISMATCH'))
        self.assertIn('bound head OID', blocked['diagnostic']['missing'])
        with self.assertRaisesRegex(ValueError, 'RUNTIME_EXECUTION_BLOCKED.*GITHUB_BINDING_MISMATCH'):
            self.runtime.verify_execution_binding(self.root, 'M1-T2', 'submit')
        with self.assertRaisesRegex(ValueError, 'EVIDENCE_CONFLICT'):
            self.runtime.refresh_runtime(self.root, 'moved', query=lambda binding: self.pull_request(binding['pr']))
        repaired = self.runtime.refresh_runtime(self.root, 'repaired', query=lambda binding: self.pull_request(binding['pr']))
        self.assertNotIn('unavailable', repaired)
        self.assertEqual(repaired['tasks']['M1-T2']['githubState'], 'PR_OPEN')

    def test_execution_binding_checks_real_git_root_branch_and_head(self):
        import subprocess
        commands = [['git', 'init', str(self.project)], ['git', '-C', str(self.project), 'remote', 'add', 'origin', 'https://github.com/owner/repo.git'],
                    ['git', '-C', str(self.project), 'symbolic-ref', 'HEAD', 'refs/heads/task/t1']]
        for command in commands:
            subprocess.run(command, capture_output=True, check=True)
        subprocess.run(['git', '-C', str(self.project), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', 'commit', '--allow-empty', '-m', 'initial'], capture_output=True, check=True)
        head = subprocess.run(['git', '-C', str(self.project), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
        write(self.root / '_run/task-bindings.json', {'schemaVersion': 2, 'tasks': {'M1-T1': {
            'taskId': 'M1-T1', 'repository': 'owner/repo', 'worktree': '.', 'branch': 'task/t1', 'head': head, 'contractHash': 'contract-v1', 'setupState': 'ready', 'prState': 'uncreated'}}})
        self.runtime.refresh_runtime(self.root, 'git-real')
        self.assertEqual(self.runtime.verify_execution_binding(self.root, 'M1-T1', 'dispatch')['status'], 'pass')
        subprocess.run(['git', '-C', str(self.project), 'symbolic-ref', 'HEAD', 'refs/heads/task/wrong'], check=True, capture_output=True)
        with self.assertRaisesRegex(ValueError, 'WORKTREE_BINDING_MISMATCH'):
            self.runtime.verify_execution_binding(self.root, 'M1-T1', 'dispatch')

    def planned_git_fixture(self):
        import subprocess
        from test_maintenance import fixture
        self.root = fixture(self.project)
        contract_hash = maintain_docs.state(self.root)[1]['contracts']['M1-T1']['hash']
        for command in (["git", "init", str(self.project)],
                        ["git", "-C", str(self.project), "symbolic-ref", "HEAD", "refs/heads/main"],
                        ["git", "-C", str(self.project), "remote", "add", "origin", "https://github.com/owner/repo.git"],
                        ["git", "-C", str(self.project), "add", "--all"],
                        ["git", "-C", str(self.project), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "--allow-empty", "-m", "baseline"]):
            subprocess.run(command, capture_output=True, check=True)
        self.target = self.project / 'task-checkout'
        binding = {'taskId': 'M1-T1', 'repository': 'owner/repo', 'worktree': 'task-checkout',
                   'branch': 'task/t1', 'contractHash': contract_hash, 'setupState': 'planned', 'prState': 'uncreated',
                   'baseBranch': 'main'}
        write(self.root / '_run/task-bindings.json', {'schemaVersion': 2, 'tasks': {'M1-T1': binding}})

    def test_prepare_task_creates_once_and_checks_bound_worktree(self):
        self.planned_git_fixture()
        self.runtime.refresh_runtime(self.root, 'planned')
        with self.assertRaisesRegex(ValueError, 'TASK_PREPARATION_REQUIRED'):
            self.runtime.verify_execution_binding(self.root, 'M1-T1', 'dispatch')
        runtime = self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-one')
        self.assertEqual(runtime['tasks']['M1-T1']['binding']['setupState'], 'ready')
        self.assertTrue(self.target.is_dir())
        self.assertEqual(self.runtime.verify_execution_binding(self.root, 'M1-T1', 'dispatch')['status'], 'pass')
        self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-one')
        self.assertEqual(self.runtime.read_runtime(self.root)['status'], 'current')

    def test_long_transaction_ids_finish_prepare_and_capture(self):
        """内部事务名取调用方 ID 的摘要，长度与它无关：36 字符的 UUID 和 101 字符的上限值都要走完整条链。"""
        import subprocess
        import uuid
        self.planned_git_fixture()
        self.runtime.refresh_runtime(self.root, 'planned')
        runtime = self.runtime.prepare_task(self.root, 'M1-T1', str(uuid.uuid4()))
        self.assertEqual(runtime['tasks']['M1-T1']['binding']['setupState'], 'ready')
        self.assertEqual(self.runtime.read_runtime(self.root)['status'], 'current')
        task_docs = self.target / self.root.relative_to(self.project)
        def git(*arguments):
            return subprocess.run(['git', '-C', str(self.target), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *arguments],
                                  capture_output=True, text=True, encoding='utf-8', check=True).stdout.strip()
        (self.target / 'feature.txt').write_text('implementation', encoding='utf-8')
        git('add', '--all')
        git('commit', '-m', 'implement')
        captured = self.runtime.capture_head(task_docs, 'M1-T1', 'x' * 101)
        self.assertEqual(captured['status'], 'current')
        self.assertEqual(self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'submit')['status'], 'pass')

    def test_overlong_transaction_id_is_rejected_before_any_write(self):
        self.planned_git_fixture()
        self.runtime.refresh_runtime(self.root, 'planned')
        before = tree(self.root)
        with self.assertRaisesRegex(ValueError, '102 characters; the limit is 101'):
            self.runtime.prepare_task(self.root, 'M1-T1', 'x' * 102)
        self.assertFalse(self.target.exists())
        self.assertEqual(tree(self.root), before)

    def test_tracked_bindings_hold_no_machine_path(self):
        """任务的绑定文件只记相对主检出的工作树路径；绝对路径只在内存里。主检出的本机记录同样写相对路径。"""
        self.planned_git_fixture()
        self.runtime.refresh_runtime(self.root, 'planned')
        runtime = self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-relative')
        self.assertEqual(runtime['tasks']['M1-T1']['binding']['worktree'], str(self.target))
        task_docs = self.target / self.root.relative_to(self.project)
        for path, entry in ((self.root / '_run/task-local.json', lambda value: value['prepared']['M1-T1']),
                            (task_docs / '_run/task-bindings/M1-T1.json', lambda value: value)):
            stored = entry(json.loads(path.read_text(encoding='utf-8')))
            self.assertEqual(stored['worktree'], 'task-checkout')
            self.assertNotIn('mainWorktree', stored)
            self.assertNotIn('worktreeRelative', stored)
            self.assertNotIn(self.project.name, path.read_text(encoding='utf-8'))
        resolved = self.runtime.read_identities(task_docs)['tasks']['M1-T1']
        self.assertEqual((resolved['worktree'], resolved['mainWorktree']), (str(self.target), str(self.project.resolve())))

    def test_absolute_paths_in_tracked_bindings_require_migration(self):
        self.bindings()
        path = self.root / '_run/task-bindings/M1-T1.json'
        value = json.loads(path.read_text())
        for field, wrong in (('worktree', str(self.project)), ('worktree', '/srv/checkout'), ('mainWorktree', '.'), ('planning', str(self.project / 'plans'))):
            changed = json.loads(json.dumps(value))
            changed[field] = wrong
            path.write_text(json.dumps(changed), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'PATH_MIGRATION_REQUIRED'):
                self.runtime.read_identities(self.root)

    def test_identity_hash_does_not_depend_on_where_the_checkout_is(self):
        stored = {'taskId': 'M1-T1', 'repository': 'owner/repo', 'worktree': '../repo-m1-t1', 'branch': 'task/t1',
                  'prState': 'uncreated', 'setupState': 'planned', 'baseBranch': 'main', 'contractHash': 'c1'}
        windows = dict(stored, worktree='D:' + chr(92) + 'work' + chr(92) + 'repo-m1-t1', worktreeRelative='../repo-m1-t1',
                       mainWorktree='D:' + chr(92) + 'work' + chr(92) + 'repo')
        linux = dict(stored, worktree='/mnt/d/work/repo-m1-t1', worktreeRelative='../repo-m1-t1', mainWorktree='/mnt/d/work/repo')
        self.assertEqual(self.runtime.identity_hash(windows), self.runtime.identity_hash(stored))
        self.assertEqual(self.runtime.identity_hash(linux), self.runtime.identity_hash(stored))
        self.assertEqual(self.runtime.stored_identity(windows), stored)
        # 2.1.0 之前的控制归档里是绝对身份：按其中两条路径的相对关系换算。
        archived = dict(stored, worktree='/home/dev/repo-m1-t1', mainWorktree='/home/dev/repo')
        self.assertEqual(self.runtime.stored_identity(archived), stored)
        legacy_windows = dict(stored, worktree='C:' + chr(92) + 'w' + chr(92) + 'repo-m1-t1', mainWorktree='C:' + chr(92) + 'w' + chr(92) + 'repo')
        self.assertEqual(self.runtime.stored_identity(legacy_windows), stored)

    def test_prepare_next_worktree_retains_prior_task_control_context(self):
        import subprocess
        self.planned_git_fixture()
        def git(*arguments):
            return subprocess.run(['git','-C',str(self.project),'-c','user.name=Fixture','-c','user.email=fixture@example.test',*arguments],capture_output=True,text=True,encoding='utf-8',check=True).stdout.strip()
        self.runtime.prepare_task(self.root,'M1-T1','first-preparation')
        identities=bindings_of(self.root)
        proof=json.loads((self.root/self.runtime.HEADS).read_text())['tasks']['M1-T1']
        record={'recordId':'prior-rework','taskId':'M1-T1','contractHash':identities['tasks']['M1-T1']['contractHash'],
                'head':proof['head'],'base':proof['head'],'round':1,'verdict':'rework',
                'reworkItems':['retain prior task evidence'],'evidence':['recorded fixture review']}
        write(self.root/self.runtime.CODE_REVIEWS,{'schemaVersion':2,'records':[record]})
        identities['tasks']['M1-T1']['reworkSource']='prior-rework'
        write(self.root/self.runtime.INTENTS,{'schemaVersion':2,'tasks':{'M1-T1':'review'}})
        contract=maintain_docs.state(self.root)[1]['contracts']['M1-T2']
        second=self.project/'second-task-checkout'
        identities['tasks']['M1-T2']={'taskId':'M1-T2','repository':'owner/repo','worktree':second.name,
            'branch':'task/t2','contractHash':contract['hash'],'setupState':'planned','prState':'uncreated',
            'baseBranch':'main'}
        write(self.root/self.runtime.BINDINGS,identities)
        relative=self.root.relative_to(self.project).as_posix()
        git('add','--',relative);git('commit','-m','Register ready and next task identities')
        before=(self.root/self.runtime.HEADS).read_bytes()
        runtime=self.runtime.prepare_task(self.root,'M1-T2','second-preparation')
        task_docs=second/self.root.relative_to(self.project)
        task_runtime=self.runtime.read_runtime(task_docs)
        self.assertEqual(runtime['status'],'current');self.assertEqual(task_runtime['status'],'current')
        self.assertEqual(task_runtime['tasks']['M1-T1']['reworkItems'],['retain prior task evidence'])
        self.assertEqual(task_runtime['tasks']['M1-T1']['status'],'review')
        inherited=json.loads((task_docs/self.runtime.HEADS).read_text())['tasks']
        self.assertEqual(inherited['M1-T1'],proof);self.assertIn('M1-T2',inherited)
        self.assertEqual(self.runtime.verify_execution_binding(task_docs,'M1-T2','dispatch')['status'],'pass')
        self.assertNotIn('head',self.runtime.read_identities(task_docs)['tasks']['M1-T1'])
        self.assertEqual(json.loads(before)['tasks']['M1-T1'],json.loads((self.root/self.runtime.HEADS).read_text())['tasks']['M1-T1'])

    def test_preparation_does_not_inherit_controls_for_different_task_identity(self):
        self.planned_git_fixture()
        self.runtime.prepare_task(self.root,'M1-T1','first-preparation')
        absent=self.project/'not-created-docs'
        same=bindings_of(self.root)['tasks']
        carried=self.runtime.preparation_control_changes(self.root,absent,'M1-T2',same)
        self.assertEqual(sorted(json.loads(carried[absent/self.runtime.HEADS])['tasks']),['M1-T1'])
        # 新检出里同名任务的身份不同（别的分支）：这里核验过的证据不跟过去，也不因此让准备失败。
        other={'M1-T1':dict(same['M1-T1'],branch='task/unrelated')}
        carried=self.runtime.preparation_control_changes(self.root,absent,'M1-T2',other)
        self.assertEqual(json.loads(carried[absent/self.runtime.HEADS])['tasks'],{})
        self.assertFalse(absent.exists())

    def test_prepare_resumes_same_owner_after_new_committed_head(self):
        import subprocess
        self.planned_git_fixture()
        self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-original')
        subprocess.run(['git', '-C', str(self.target), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test',
                        'commit', '--allow-empty', '-m', 'implementation progress'], capture_output=True, check=True)
        head = subprocess.run(['git', '-C', str(self.target), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
        path = self.root / '_run/task-bindings.json'
        value = bindings_of(self.root); value['tasks']['M1-T1']['head'] = head; write(path, value)
        resumed = self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-original')
        self.assertEqual(resumed['tasks']['M1-T1']['head'], head)
        self.assertEqual(resumed['tasks']['M1-T1']['binding']['worktree'], str(self.target))

    def test_landed_revalidation_uses_main_after_task_worktree_is_removed(self):
        import subprocess
        self.planned_git_fixture()
        def git(where, *args):
            return subprocess.run(['git', '-C', str(where), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *args],
                                  capture_output=True, text=True, check=True).stdout.strip()
        with contextlib.redirect_stdout(io.StringIO()):
            self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-landed')
        task_docs = self.target / self.root.relative_to(self.project)
        self.assertFalse((self.root / '_run/task-bindings').exists())     # nothing tracked changes in the main checkout
        identity_path = task_docs / '_run/task-bindings/M1-T1.json'
        identity = json.loads(identity_path.read_text())
        identity.update(prState='created', pr=42)
        identity_path.write_text(json.dumps(identity), encoding='utf-8')
        (self.target / 'src').mkdir(exist_ok=True)
        (self.target / 'src/task-1.ts').write_text('module.exports.echo = value => value;\n', encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.build(task_docs)
        git(self.target, 'add', '--all'); git(self.target, 'commit', '-m', 'task code and identity')
        task_head = git(self.target, 'rev-parse', 'HEAD')
        contract = identity['contractHash']
        remote = {'number': 42, 'state': 'OPEN', 'headRefOid': task_head, 'headRefName': 'task/t1', 'mergeCommit': None,
                  'url': 'https://github.com/owner/repo/pull/42'}
        with self.github(lambda binding: dict(remote)):
            self.runtime.capture_head(task_docs, 'M1-T1', 'task-tested')
            self.runtime.record_code_review(task_docs, {'recordId': 'task-pass', 'taskId': 'M1-T1', 'contractHash': contract,
                'head': task_head, 'round': 1, 'verdict': 'pass', 'reworkItems': [], 'evidence': ['fixture exact-head code review, tests/test_fixture.py:1 exit 0']}, 'task-pass')
        archive = self.runtime.archive_control(task_docs, 'M1-T1', self.root, 'before-cleanup')
        archived = json.loads(Path(archive['archive']).read_text(encoding='utf-8'))
        # 归档是入库的证据：不带本机路径，也不收事务日志。
        self.assertTrue(any(name.startswith('_run/transactions/') for name in
                            (path.relative_to(task_docs).as_posix() for path in (task_docs / '_run/transactions').glob('*.json'))))
        self.assertFalse([name for name in archived['files'] if name.startswith('_run/transactions/')])
        self.assertEqual((archived['identity']['worktree'], archived['sourceWorktree']), ('task-checkout', 'task-checkout'))
        self.assertNotIn('mainWorktree', archived['identity'])
        self.assertNotIn(str(self.project.resolve()).replace(chr(92), chr(92) * 2), Path(archive['archive']).read_text(encoding='utf-8'))
        # The binding file reaches the main checkout only now, with the task's branch.
        git(self.project, 'merge', '--no-ff', 'task/t1', '-m', 'merge task')
        self.assertEqual(json.loads((self.root / '_run/task-bindings/M1-T1.json').read_text())['pr'], 42)
        merge_commit = git(self.project, 'rev-parse', 'HEAD')
        self.assertIn(self.project.resolve(), self.target.resolve().parents)
        git(self.project, 'worktree', 'remove', '--force', str(self.target))
        self.assertFalse(self.target.exists())
        remote.update(state='MERGED', mergeCommit={'oid': merge_commit})
        pending = {'M1-T1': {'contractHash': contract, 'previousStatus': 'done',
                   'patches': [{'patch': 'audit-1', 'sourceVersion': maintain_docs.source_version(self.root), 'changedFields': ['verification']}]}}
        write(self.root / '_run/revalidation.json', pending)
        git(self.project, 'add', '--all'); git(self.project, 'commit', '-m', 'record durable archive and revalidation request')
        review_head = git(self.project, 'rev-parse', 'HEAD')
        self.assertNotEqual(review_head, task_head)
        self.runtime.restore_control(self.root, archive['archive'], 'restore-landed')
        with self.github(lambda binding: dict(remote)):
            captured = self.runtime.capture_head(self.root, 'M1-T1', 'main-audit-head')
            self.assertEqual(captured['tasks']['M1-T1']['reviewHead'], review_head)
            self.assertEqual(captured['tasks']['M1-T1']['githubHead'], task_head)
            self.assertEqual(captured['tasks']['M1-T1']['mergeCommit'], merge_commit)
            probe = subprocess.run(['node', '-e', "require('node:assert/strict').equal(require(process.argv[1]).echo('abc'),'abc')", str(self.project / 'src/task-1.ts')], capture_output=True, text=True)
            self.assertEqual(probe.returncode, 0, probe.stderr)
            self.runtime.record_code_review(self.root, {'recordId': 'main-pass', 'taskId': 'M1-T1', 'contractHash': contract,
                'head': review_head, 'githubHead': task_head, 'mergeCommit': merge_commit, 'round': 2, 'verdict': 'pass',
                'reworkItems': [], 'evidence': ['actual main Node assertion passed after task checkout removal, exit 0']}, 'main-pass')
            self.runtime.refresh_runtime(self.root, 'main-pass-refreshed')
        self.assertEqual(git(self.project, 'rev-parse', 'HEAD'), review_head)
        self.assertEqual(git(self.project, 'status', '--porcelain'), '')
        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.confirm_revalidation(self.root, argparse.Namespace(task='M1-T1', record='main-pass', transaction='confirm-main'))
        self.assertNotIn('M1-T1', json.loads((self.root / '_run/revalidation.json').read_text()))
        history = json.loads((self.root / '_run/revalidation-history.json').read_text())['records'][0]
        self.assertEqual(history['reviewHead'], review_head)
        self.assertEqual(history['githubHead'], task_head)
        self.assertTrue(Path(archive['archive']).is_file())

    def test_submit_accepts_tested_local_descendant_and_review_requires_published_head(self):
        import subprocess
        self.planned_git_fixture()
        def git(*args):
            return subprocess.run(['git', '-C', str(self.target), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *args],
                                  capture_output=True, text=True, check=True).stdout.strip()
        with contextlib.redirect_stdout(io.StringIO()):
            self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-publish')
        task_docs = self.target / self.root.relative_to(self.project)
        git('add', '--all'); git('commit', '-m', 'prepared static identity')
        remote_head = git('rev-parse', 'HEAD')
        path = task_docs / '_run/task-bindings/M1-T1.json'
        identity = json.loads(path.read_text())
        identity.update(prState='created', pr=42)
        path.write_text(json.dumps(identity), encoding='utf-8')
        git('add', '--all'); git('commit', '-m', 'record created PR identity')
        tested_head = git('rev-parse', 'HEAD')
        remote = {'number': 42, 'state': 'OPEN', 'headRefOid': remote_head, 'headRefName': 'task/t1', 'mergeCommit': None,
                  'url': 'https://github.com/owner/repo/pull/42'}
        evidence = {'recordId': 'published-pass', 'taskId': 'M1-T1', 'contractHash': identity['contractHash'], 'head': tested_head,
                    'round': 1, 'verdict': 'pass', 'reworkItems': [], 'evidence': ['actual Git ancestry and committed static PR binding checked, exit 0']}
        with self.github(lambda binding: dict(remote)):
            self.runtime.capture_head(task_docs, 'M1-T1', 'before-submit')
            self.assertEqual(self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'submit')['status'], 'pass')
            with self.assertRaisesRegex(ValueError, 'REMOTE_HEAD_NOT_PUBLISHED'):
                self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge')
            with self.assertRaisesRegex(ValueError, 'CODE_REVIEW_REMOTE_HEAD_MISMATCH'):
                self.runtime.record_code_review(task_docs, evidence, 'not-published')
            remote['headRefOid'] = tested_head  # Explicit provider fixture for a completed push; no network write.
            self.runtime.capture_head(task_docs, 'M1-T1', 'after-submit')
            self.runtime.record_code_review(task_docs, evidence, 'published-pass')
            self.runtime.refresh_runtime(task_docs, 'published-review-refreshed')
            self.assertEqual(self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge')['status'], 'pass')
            # GitHub 已判定与基线冲突时，合并检查不能放行；还在计算（UNKNOWN）时不拦，但把这个值交给调用方。
            remote['mergeable'] = 'CONFLICTING'
            with self.assertRaisesRegex(ValueError, 'MERGE_CONFLICT'):
                self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge')
            self.assertEqual(self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'submit')['status'], 'pass')
            remote['mergeable'] = 'UNKNOWN'
            self.assertEqual(self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge')['mergeable'], 'UNKNOWN')
            remote['mergeable'] = 'MERGEABLE'
            self.assertEqual(self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge')['mergeable'], 'MERGEABLE')
            # 草稿 PR：GitHub 会拒绝合并（Pull Request is still a draft），合并检查原先却放行。
            remote['isDraft'] = True
            with self.assertRaisesRegex(ValueError, 'PR_DRAFT'):
                self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge')
            self.assertEqual(self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'submit')['status'], 'pass')
            remote['isDraft'] = False
        self.assertEqual(git('rev-parse', 'HEAD'), tested_head)
        self.assertEqual(git('status', '--porcelain'), '')

    FAKE_GH = """#!/usr/bin/env python3
# Stands in for the GitHub CLI: answers the two read requests the workflow makes, from a JSON file.
import json, os, sys
data = json.load(open(os.environ['FAKE_GH_DATA'], encoding='utf-8'))
arguments = sys.argv[1:]
with open(os.environ['FAKE_GH_DATA'] + '.calls', 'a', encoding='utf-8') as log:
    log.write(json.dumps({'cwd': os.getcwd(), 'arguments': arguments[:4]}) + chr(10))
if arguments[:2] == ['api', 'graphql']:
    query = next(item[len('query='):] for item in arguments if item.startswith('query='))
    result = {}
    for piece in query.split('pullRequest(number:')[1:]:
        number = piece.split(')')[0]
        result[number] = data['prs'].get(number)
    if ': pullRequest(' in query:
        print(json.dumps({'data': {'repository': {'p' + number: value for number, value in result.items()}}}))
    else:
        print(json.dumps({'data': {'repository': {'pullRequest': list(result.values())[0]}}}))
elif arguments[:1] == ['api']:
    number = arguments[-1].rsplit('/', 1)[1]
    stack = data['stacks'].get(number)
    print('HTTP/2.0 200 OK' if stack else 'HTTP/2.0 404 Not Found')
    print('Content-Type: application/json')
    print()
    print(json.dumps(stack or {'message': 'Not Found'}))
    sys.exit(0 if stack else 1)
else:
    sys.exit(2)
"""

    def parent_branches(self):
        """Two commits on branches that stand for open pull requests #41 and #42, the second on top of the first."""
        import subprocess
        def git(where, *args):
            return subprocess.run(['git', '-C', str(where), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *args],
                                  capture_output=True, text=True, check=True).stdout.strip()
        heads = {}
        for branch, name in (('parent/one', 'parent-one.txt'), ('parent/two', 'parent-two.txt')):
            git(self.project, 'switch', '-c', branch)
            (self.project / name).write_text(branch)
            git(self.project, 'add', name); git(self.project, 'commit', '-m', branch)
            heads[branch] = git(self.project, 'rev-parse', 'HEAD')
        git(self.project, 'switch', 'main')
        local = self.root / '_run/task-local.json'
        value = json.loads(local.read_text())
        value['plans']['M1-T1']['parent'] = {'pr': 42}
        local.write_text(json.dumps(value), encoding='utf-8')
        return git, heads

    @unittest.skipUnless(os.name == 'posix', 'a script can stand in for gh only where shebang executables work')
    def test_preparation_on_a_parent_pull_request_runs_gh_before_the_worktree_exists(self):
        """接在开放 PR 之上准备任务时要先向 GitHub 查这个 PR，而这时任务工作树还没创建。2.1.0 把这个不存在的目录当作 gh 的
        工作目录，真实机器上必然失败；测试里查询一直被替身挡着。这里不换函数，只换 PATH 上的 gh。"""
        import stat
        self.planned_git_fixture()
        git, heads = self.parent_branches()
        self.assertFalse(self.target.exists())
        tools = Path(self.temp.name) / 'fake-bin'
        tools.mkdir()
        (tools / 'gh').write_text(self.FAKE_GH, encoding='utf-8')
        (tools / 'gh').chmod((tools / 'gh').stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        data = tools / 'data.json'
        pull = lambda number, branch, base: {'number': number, 'state': 'OPEN', 'headRefOid': heads[branch], 'headRefName': branch, 'baseRefName': base,
                                             'url': 'https://github.com/owner/repo/pull/%d' % number, 'mergeCommit': None, 'mergeQueueEntry': None}
        data.write_text(json.dumps({'stacks': {}, 'prs': {'41': pull(41, 'parent/one', 'main'), '42': pull(42, 'parent/two', 'parent/one')}}), encoding='utf-8')
        environment = {'PATH': str(tools) + os.pathsep + os.environ['PATH'], 'FAKE_GH_DATA': str(data)}
        with patch.dict(os.environ, environment), contextlib.redirect_stdout(io.StringIO()):
            prepared = self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-chain-real-gh')
        self.assertEqual(git(self.target, 'rev-parse', 'HEAD'), heads['parent/two'])
        self.assertEqual(prepared['tasks']['M1-T1']['binding']['baseHead'], heads['parent/two'])
        calls = [json.loads(line) for line in Path(str(data) + '.calls').read_text(encoding='utf-8').splitlines()]
        self.assertTrue(any(call['arguments'][:2] == ['api', 'graphql'] for call in calls))
        self.assertTrue(all(Path(call['cwd']).is_dir() for call in calls))

    def test_preparation_on_a_parent_pull_request_follows_that_pull_request(self):
        """第二层任务接在一个开放 PR 上：只有一个 PR 时 GitHub 还没有栈对象，所以依据是父 PR 本身，不是栈号。"""
        self.planned_git_fixture()
        git, heads = self.parent_branches()
        top = heads['parent/two']
        parent = {'number': 42, 'state': 'OPEN', 'headRefOid': top, 'headRefName': 'parent/two', 'baseRefName': 'parent/one',
                  'mergeQueueEntry': None, 'mergeCommit': None, 'url': 'https://github.com/owner/repo/pull/42'}
        with self.github(lambda binding: dict(parent)), contextlib.redirect_stdout(io.StringIO()):
            prepared = self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-chain')
            self.assertEqual(git(self.target, 'rev-parse', 'HEAD'), top)
            self.assertEqual(prepared['tasks']['M1-T1']['binding']['baseHead'], top)
            self.assertEqual(prepared['tasks']['M1-T1']['binding']['parent'], {'pr': 42})
            self.assertTrue((self.target / 'parent-two.txt').is_file())
            record = json.loads((self.root / '_run/preparations/prepare-chain.json').read_text())
            self.assertEqual((record['setupMode'], record['parentVerification']['pr'], record['parentVerification']['head']), ('open-chain', 42, top))
            task_docs = self.target / self.root.relative_to(self.project)
            git(self.target, 'add', '--all'); git(self.target, 'commit', '-m', 'open-chain task identity')
            self.runtime.capture_head(task_docs, 'M1-T1', 'open-chain-tested')
            checked = self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'submit')
            self.assertEqual((checked['status'], checked['parentVerification']['pr']), ('pass', 42))
            parent['headRefOid'] = 'd' * 40
            with self.assertRaisesRegex(ValueError, 'STACK_PARENT_CHANGED'):
                self.runtime.capture_head(task_docs, 'M1-T1', 'changed-parent')
            with self.assertRaisesRegex(ValueError, 'STACK_PARENT_CHANGED'):
                self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'submit')
            parent.update(state='CLOSED')
            with self.assertRaisesRegex(ValueError, 'STACK_PARENT_CLOSED'):
                self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'submit')
            # 父 PR 落地之后本任务就是最底层，不再有可比对的父 head。
            parent.update(state='MERGED', mergeCommit={'oid': 'e' * 40})
            self.assertEqual(self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'submit')['status'], 'pass')
        identity = json.loads((task_docs / '_run/task-bindings/M1-T1.json').read_text())
        identity.update(prState='created', pr=99)
        invalid = dict(identity, head='a' * 40, worktree=str(self.target))
        invalid['stack'] = {'number': 7, 'baseBranch': 'main', 'members': [41, 42], 'heads': {'41': heads['parent/one'], '42': top}}
        with self.assertRaisesRegex(ValueError, 'TASK_BINDING_INCOMPLETE'):
            self.runtime.validate_binding(invalid, 'M1-T1', task_docs)

    def test_a_parent_that_is_not_open_cannot_be_built_on(self):
        self.planned_git_fixture()
        git, heads = self.parent_branches()
        merged = {'number': 42, 'state': 'MERGED', 'headRefOid': heads['parent/two'], 'headRefName': 'parent/two', 'baseRefName': 'main',
                  'mergeQueueEntry': None, 'mergeCommit': {'oid': 'e' * 40}, 'url': 'https://github.com/owner/repo/pull/42'}
        with self.github(lambda binding: dict(merged)), self.assertRaisesRegex(ValueError, 'PARENT_PR_NOT_OPEN'):
            self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-on-merged')
        self.assertFalse(self.target.exists())

    def test_prepare_task_preserves_occupied_directory(self):
        self.planned_git_fixture()
        self.target.mkdir()
        (self.target / 'user.txt').write_text('preserve')
        before = tree(self.target)
        with self.assertRaisesRegex(ValueError, 'WORKTREE_TARGET_OCCUPIED'):
            self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-occupied')
        self.assertEqual(tree(self.target), before)

    def review_record(self, **updates):
        return {'recordId': 'review-1', 'taskId': 'M1-T1', 'contractHash': 'contract-v1', 'head': 'a' * 40,
                'round': 1, 'verdict': 'rework', 'reworkItems': ['handle invalid state'], 'evidence': ['actual tests, tests/test_fixture.py:1 exit 0'], **updates}

    def test_code_review_appends_and_same_key_conflict_does_not_overwrite(self):
        self.bindings()
        fact = {'number': 42, 'state': 'OPEN', 'headRefOid': 'a' * 40, 'headRefName': 'task/t1', 'mergeCommit': None, 'url': 'https://github.com/owner/repo/pull/42'}
        self.runtime.refresh_runtime(self.root, 'review-fixture', query=lambda binding: fact)
        checked = {'contracts': {'M1-T1': {'hash': 'contract-v1'}}}
        with patch.object(maintain_docs, 'state', return_value=({}, checked)), patch.object(self.runtime, 'verify_local_head', return_value=None), patch.object(self.runtime, 'assert_control_untracked', return_value=None):
            self.runtime.record_code_review(self.root, self.review_record(), 'review-one')
            before = (self.root / '_run/code-reviews.json').read_bytes()
            with self.assertRaisesRegex(ValueError, 'EVIDENCE_CONFLICT'):
                self.runtime.record_code_review(self.root, self.review_record(verdict='pass', reworkItems=[]), 'review-one')
            self.runtime.record_code_review(self.root, self.review_record(), 'review-one')
        self.assertEqual((self.root / '_run/code-reviews.json').read_bytes(), before)

    def test_code_review_evidence_must_be_located(self):
        self.bindings()
        fact = {'number': 42, 'state': 'OPEN', 'headRefOid': 'a' * 40, 'headRefName': 'task/t1', 'mergeCommit': None, 'url': 'https://github.com/owner/repo/pull/42'}
        self.runtime.refresh_runtime(self.root, 'review-fixture', query=lambda binding: fact)
        with self.assertRaisesRegex(ValueError, 'CODE_REVIEW_EVIDENCE_UNLOCATED'):
            self.runtime.record_code_review(self.root, self.review_record(evidence=['reviewed carefully']), 'review-vague')
        self.assertFalse((self.root / '_run/code-reviews.json').exists())

    def old_archive(self, mutate=None, main=True):
        """2.0.x 写下的控制归档：绝对路径的身份，head 证据按当时的算法绑定这个身份。"""
        import base64
        import hashlib
        stored = bindings_of(self.root)['tasks']['M1-T1']
        identity = dict(stored, worktree=str(self.project))
        if main:
            identity['mainWorktree'] = str(self.project)
        earlier = hashlib.sha256(json.dumps({key: value for key, value in identity.items() if key not in ('contractHash', 'reworkSource')},
                                            sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
        proof = dict(json.loads((self.root / '_run/task-heads.json').read_text())['tasks']['M1-T1'], bindingHash=earlier, contractHash='legacy-contract-hash')
        if mutate:
            mutate(identity, proof)
        heads = json.dumps({'schemaVersion': 2, 'tasks': {'M1-T1': proof}}).encode('utf-8')
        path = self.root / '_run/control-archive/M1-T1/old.json'
        write(path, {'schemaVersion': 2, 'recordId': 'old', 'taskId': 'M1-T1', 'identity': identity,
                     'sourceProjectRoot': str(self.project), 'sourceDocsRoot': str(self.root),
                     'files': {'_run/task-heads.json': {'sha256': self.data.digest(heads), 'base64': base64.b64encode(heads).decode('ascii')}}})
        return path, stored

    def test_archive_written_before_2_1_is_still_restorable(self):
        self.bindings()
        write(self.root / '_run/contract-hash-migrations.json', {'schemaVersion': 2, 'tasks': {
            'M1-T1': [{'from': 'legacy-contract-hash', 'to': 'contract-v1'}]}})
        for main in (True, False):
            path, stored = self.old_archive(main=main)
            archived = path.read_bytes()
            (self.root / '_run/task-heads.json').unlink()
            self.runtime.restore_control(self.root, path, 'restore-old-' + str(main))
            proof = json.loads((self.root / '_run/task-heads.json').read_text())['tasks']['M1-T1']
            self.assertEqual((proof['bindingHash'], proof['contractHash']), (self.runtime.identity_hash(stored), 'contract-v1'))
            self.assertEqual(path.read_bytes(), archived)
            self.runtime._inputs(self.root)
        path, _ = self.old_archive(lambda identity, proof: proof.update(bindingHash='bound-to-something-else'))
        with self.assertRaisesRegex(ValueError, 'ARCHIVE_HEAD_IDENTITY_MISMATCH'):
            self.runtime.restore_control(self.root, path, 'restore-forged')
        path, _ = self.old_archive(lambda identity, proof: identity.update(branch='task/other'))
        with self.assertRaisesRegex(ValueError, 'ARCHIVE_IDENTITY_MISMATCH'):
            self.runtime.restore_control(self.root, path, 'restore-other')

    def test_code_reviews_recorded_before_migration_are_read_through_the_map(self):
        """迁移不改写已有的代码审查记录；读取时按映射认等价，轮次接着算，写回的仍是原样。"""
        self.bindings()
        old = self.review_record(recordId='old-1', contractHash='legacy-contract-hash')
        write(self.root / '_run/code-reviews.json', {'schemaVersion': 2, 'records': [old]})
        write(self.root / '_run/contract-hash-migrations.json', {'schemaVersion': 2, 'tasks': {
            'M1-T1': [{'from': 'legacy-contract-hash', 'to': 'contract-v1'}]}})
        self.assertEqual(self.runtime.read_code_reviews(self.root)['records'][0]['contractHash'], 'contract-v1')
        self.assertEqual(self.runtime.read_code_reviews(self.root, stored=True)['records'], [old])
        fact = {'number': 42, 'state': 'OPEN', 'headRefOid': 'a' * 40, 'headRefName': 'task/t1', 'mergeCommit': None, 'url': 'https://github.com/owner/repo/pull/42'}
        runtime = self.runtime.refresh_runtime(self.root, 'mapped', query=lambda binding: fact)
        self.assertEqual((runtime['tasks']['M1-T1']['reviewRound'], runtime['tasks']['M1-T1']['reviewRecordId']), (1, 'old-1'))

    def test_rework_round_follows_explicit_source_across_new_head(self):
        self.bindings()
        write(self.root / '_run/code-reviews.json', {'schemaVersion': 2, 'records': [self.review_record()]})
        fact = {'number': 42, 'state': 'OPEN', 'headRefOid': 'a' * 40, 'headRefName': 'task/t1',
                'mergeCommit': None, 'url': 'https://github.com/owner/repo/pull/42'}
        first = self.runtime.refresh_runtime(self.root, 'review-current', query=lambda binding: fact)
        self.assertEqual(first['tasks']['M1-T1']['reviewRound'], 1)
        path = self.root / '_run/task-bindings.json'
        bindings = bindings_of(self.root)
        bindings['tasks']['M1-T1'].update(head='b' * 40, reworkSource='review-1')
        write(path, bindings)
        second = self.runtime.refresh_runtime(self.root, 'rework-head', query=lambda binding: dict(fact, headRefOid='b' * 40))
        self.assertEqual(second['tasks']['M1-T1']['reviewRound'], 1)
        self.assertEqual(second['tasks']['M1-T1']['reworkItems'], ['handle invalid state'])

    def test_generator_rollback_preserves_concurrent_source_edit(self):
        """失败只撤销本事务经登记写入器写出的文件；别的会话在此期间改的文件、新建的文件都保留。"""
        source = self.root / '19-tasks.md'
        output = self.root / 'index.html'
        created = self.root / '_run/review.json'
        note = self.root / '图谱/任务/M1-T1.md'
        other = self.root / '图谱/任务/M1-T2.md'
        note.parent.mkdir(parents=True)
        source.write_text('original source')
        output.write_text('previous output')
        note.write_text('before')
        def operation():
            self.data._replace(output, b'partial output')
            self.data._replace(created, b'{}')
            source.write_text('concurrent authored edit')
            note.write_text('edit made by another session')
            other.write_text('new note from another session')
            raise ValueError('generator failed')
        with self.assertRaisesRegex(ValueError, 'generator failed'):
            self.data.mutate_transaction(self.root, 'rollback-owned', operation, owned=['index.html', '_run/review.json', '图谱/'])
        self.assertEqual(output.read_text(), 'previous output')
        self.assertFalse(created.exists())
        self.assertEqual(source.read_text(), 'concurrent authored edit')
        self.assertEqual(note.read_text(), 'edit made by another session')
        self.assertEqual(other.read_text(), 'new note from another session')
        journal = json.loads((self.root / '_run/transactions/rollback-owned.json').read_text())
        self.assertEqual(journal['status'], 'failed')
        self.assertFalse((self.root / '_run/transactions/rollback-owned.undo.jsonl').exists())
        self.assertFalse((self.root / '_run/transactions/.lock').exists())

    def test_rollback_keeps_file_changed_again_by_someone_else(self):
        import os
        output = self.root / 'index.html'
        output.write_text('previous output')
        def operation():
            self.data._replace(output, b'generated')
            output.write_text('edited after generation')
            raise ValueError('late failure')
        with self.assertRaises(ValueError):
            self.data.mutate_transaction(self.root, 'rollback-conflict', operation, owned=['index.html'])
        self.assertEqual(output.read_text(), 'edited after generation')
        journal = json.loads((self.root / '_run/transactions/rollback-conflict.json').read_text())
        self.assertEqual(journal['conflicts'], [os.path.realpath(str(output))])

    def test_writes_outside_the_owned_set_are_not_undone(self):
        owned, unowned = self.root / 'index.html', self.root / '_run/patches/p1.json'
        def operation():
            self.data._replace(owned, b'generated')
            self.data._replace(unowned, b'{}')
            raise ValueError('failed')
        with self.assertRaises(ValueError):
            self.data.mutate_transaction(self.root, 'rollback-scope', operation, owned=['index.html'])
        self.assertFalse(owned.exists())
        self.assertEqual(unowned.read_bytes(), b'{}')

    def test_interrupt_is_undone_like_any_failure(self):
        output = self.root / 'index.html'
        output.write_text('previous output')
        def operation():
            self.data._replace(output, b'half written')
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.data.mutate_transaction(self.root, 'interrupted', operation, owned=['index.html'])
        self.assertEqual(output.read_text(), 'previous output')
        self.assertEqual(json.loads((self.root / '_run/transactions/interrupted.json').read_text())['status'], 'failed')
        self.assertFalse((self.root / '_run/transactions/.lock').exists())

    def writer_process(self, body, **environment):
        """在另一个进程里对同一文档根执行写入代码；锁与恢复只有跨进程才测得到。"""
        import os
        import subprocess
        code = ('import os, sys\nfrom pathlib import Path\nsys.path.insert(0, %r)\nimport workflow_data as data\nroot = Path(%r)\n'
                % (str(SCRIPTS), str(self.root))) + body
        return subprocess.Popen([sys.executable, '-c', code], env=dict(os.environ, **environment), stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def test_next_writer_undoes_transaction_of_killed_process(self):
        output = self.root / 'index.html'
        output.write_text('previous output')
        writer = self.writer_process(
            "def operation():\n    data._replace(root / 'index.html', b'half written')\n    os._exit(9)\n"
            "data.mutate_transaction(root, 'killed', operation, owned=['index.html'])\n")
        writer.communicate(timeout=60)
        self.assertEqual(writer.returncode, 9)
        self.assertEqual(output.read_text(), 'half written')
        self.assertTrue((self.root / '_run/transactions/.lock').exists())
        self.data.atomic_publish(self.root, 'after-crash', {self.root / '_run/evidence.json': b'{}'})
        self.assertEqual(output.read_text(), 'previous output')
        journal = json.loads((self.root / '_run/transactions/killed.json').read_text())
        self.assertEqual(journal['status'], 'failed')
        self.assertIn('interrupted', journal['error'])
        self.assertFalse((self.root / '_run/transactions/.lock').exists())

    def test_second_writer_is_refused_while_the_first_holds_the_lock(self):
        import os
        holder = self.writer_process(
            "def operation():\n    print('holding', flush=True)\n    sys.stdin.readline()\n"
            "data.mutate_transaction(root, 'holder', operation, owned=[])\n")
        try:
            self.assertEqual(holder.stdout.readline().strip(), 'holding')
            target = self.root / '_run/evidence.json'
            with patch.dict(os.environ, {'UNATTENDED_RUN_LOCK_WAIT': '0.5'}):
                with self.assertRaisesRegex(ValueError, 'WORKFLOW_LOCKED'):
                    self.data.atomic_publish(self.root, 'second-writer', {target: b'{}'})
            self.assertFalse(target.exists())
        finally:
            holder.stdin.write('\n')
            holder.stdin.flush()
            holder.communicate(timeout=60)
        self.assertEqual(holder.returncode, 0)
        self.data.atomic_publish(self.root, 'second-writer', {target: b'{}'})
        self.assertEqual(target.read_bytes(), b'{}')

    def test_child_process_writes_join_the_parent_transaction(self):
        import subprocess
        output = self.root / 'index.html'
        output.write_text('previous output')
        code = ('import sys\nfrom pathlib import Path\nsys.path.insert(0, %r)\nimport workflow_data as data\nroot = Path(%r)\n'
                "data.atomic_publish(root, 'child-publish', {root / 'index.html': b'child output'})\n" % (str(SCRIPTS), str(self.root)))
        def operation():
            child = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=60)
            self.assertEqual(child.returncode, 0, child.stderr)
            self.assertEqual(output.read_text(), 'child output')
            raise ValueError('parent failed after child')
        with self.assertRaisesRegex(ValueError, 'parent failed after child'):
            self.data.mutate_transaction(self.root, 'parent', operation, owned=['index.html'])
        self.assertEqual(output.read_text(), 'previous output')

    def test_projection_rebuild_replays_same_payload_without_relaxing_authority(self):
        path = self.root / 'index.html'
        self.data.atomic_publish(self.root, 'projection-a', {path: b'A'}, projection=True)
        self.data.atomic_publish(self.root, 'projection-b', {path: b'B'}, projection=True)
        self.data.atomic_publish(self.root, 'projection-a', {path: b'A'}, projection=True)
        self.assertEqual(path.read_bytes(), b'A')
        authority = self.root / '_run/evidence.json'
        self.data.atomic_publish(self.root, 'record-a', {authority: b'A'})
        self.data.atomic_publish(self.root, 'record-b', {authority: b'B'})
        with self.assertRaisesRegex(ValueError, 'EVIDENCE_CONFLICT'):
            self.data.atomic_publish(self.root, 'record-a', {authority: b'A'})

    def test_stage_migration_preserves_completed_history_and_original_bytes(self):
        import base64
        self.migration_fixture()
        path = self.root / '_run/stage.json'
        old = {'schemaVersion': 1, 'next': 'S6', 'stages': {'S5': {'done': True, 'sourceVersion': 'historical-version'}}, 'custom': ['preserved']}
        write(path, old)
        original = path.read_bytes()
        result = self.data.migrate_project(self.root, self.project, 'stage-migration', self.migration_input)
        converted = json.loads(path.read_text())
        self.assertEqual(converted, dict(old, schemaVersion=2))
        self.assertEqual(base64.b64decode(result['backups']['_run/stage.json']), original)

    def test_prepare_publication_failure_restores_new_worktree_and_branch(self):
        import subprocess
        self.planned_git_fixture()
        before = (self.root / '_run/task-local.json').read_bytes()
        with patch.object(self.runtime, 'atomic_publish', side_effect=OSError('publication failure')):
            with self.assertRaisesRegex(OSError, 'publication failure'):
                self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-fail')
        self.assertFalse(self.target.exists())
        self.assertEqual((self.root / '_run/task-local.json').read_bytes(), before)
        self.assertFalse((self.root / '_run/task-bindings').exists())
        result = subprocess.run(['git', '-C', str(self.project), 'show-ref', '--verify', '--quiet', 'refs/heads/task/t1'], capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-fail')
        self.assertTrue(self.target.is_dir())

    def test_uncreated_pr_does_not_call_github(self):
        write(self.root / '_run/task-bindings.json', {'schemaVersion': 2, 'tasks': {'M1-T1': {
            'taskId': 'M1-T1', 'repository': 'owner/repo', 'worktree': '.',
            'branch': 'task/t1', 'head': 'a' * 40, 'contractHash': 'contract-v1', 'setupState': 'ready', 'prState': 'uncreated'}}})
        with patch.object(self.runtime, 'query_github') as query, patch.object(self.runtime, 'query_github_batch') as batch:
            self.runtime.refresh_runtime(self.root, 'refresh-new')
            query.assert_not_called()
            batch.assert_not_called()
        self.assertEqual(self.runtime.read_runtime(self.root)['tasks']['M1-T1']['githubState'], 'uncreated')


if __name__ == '__main__':
    unittest.main()
