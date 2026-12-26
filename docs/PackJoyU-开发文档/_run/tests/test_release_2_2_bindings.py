#!/usr/bin/env python3
"""2.2.0：每个任务一个绑定文件、栈从 GitHub 实时读取、父 PR、已落地任务不要求本机 head 证据。"""
import argparse
import base64
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
if (SCRIPTS / 'scripts').is_dir():
    SCRIPTS /= 'scripts'
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import maintain_docs
import test_workflow_data_runtime as fixtures     # the module, so its test classes are not collected a second time here
from test_workflow_data_runtime import bindings_of, write


def git_in(where):
    def git(*arguments, check=True):
        return subprocess.run(['git', '-C', str(where), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *arguments],
                              capture_output=True, text=True, encoding='utf-8', check=check)
    return git


class PerTaskBindingTests(unittest.TestCase):
    setUp = fixtures.WorkflowDataTests.setUp
    github = fixtures.WorkflowDataTests.github
    planned_git_fixture = fixtures.WorkflowDataTests.planned_git_fixture
    parent_branches = fixtures.WorkflowDataTests.parent_branches

    def identity(self, task, **extra):
        return dict({'taskId': task, 'repository': 'owner/repo', 'worktree': '.', 'branch': 'task/' + task,
                     'contractHash': 'contract-v1', 'setupState': 'ready', 'prState': 'uncreated'}, **extra)

    def pull(self, binding, state='OPEN', head=None):
        number = binding['pr']
        return {'number': number, 'state': state, 'headRefOid': head or str(number)[-1] * 40, 'headRefName': binding['branch'],
                'mergeCommit': {'oid': 'f' * 40} if state == 'MERGED' else None, 'mergeQueueEntry': None,
                'url': 'https://github.com/owner/repo/pull/%d' % number}

    # ---- 布局 ----

    def test_both_layouts_at_once_is_an_error_not_a_guess(self):
        """旧的共享文件与每任务文件并存，是迁移中断或合并把旧文件带了回来。读哪一个都是猜，所以直接报错。"""
        write(self.root / '_run/task-bindings.json', {'schemaVersion': 2, 'tasks': {'M1-T1': self.identity('M1-T1')}})
        self.assertEqual(self.runtime.bindings_layout(self.root), 'current')
        legacy = self.root / '_run/task-bindings.json'
        legacy.write_text(json.dumps({'schemaVersion': 2, 'tasks': {'M1-T1': self.identity('M1-T1')}}), encoding='utf-8')
        for read in (self.runtime.read_identities, self.runtime.bindings_layout):
            with self.assertRaisesRegex(ValueError, 'BINDINGS_HALF_MIGRATED.*resolve-bindings'):
                read(self.root)
        with self.assertRaisesRegex(ValueError, 'BINDINGS_HALF_MIGRATED'):
            self.data.migrate_project(self.root, self.project, 'not-from-this-state')
        self.assertTrue(legacy.is_file())
        self.assertTrue((self.root / '_run/task-bindings/M1-T1.json').is_file())
        # 只有旧文件：还没迁移。
        (self.root / '_run/task-bindings/M1-T1.json').unlink()
        with self.assertRaisesRegex(ValueError, 'BINDINGS_MIGRATION_REQUIRED.*migrate --root'):
            self.runtime.read_identities(self.root)

    def test_binding_file_is_one_ready_task_without_a_stack(self):
        write(self.root / '_run/task-bindings.json', {'schemaVersion': 2, 'tasks': {'M1-T1': self.identity('M1-T1')}})
        path = self.root / '_run/task-bindings/M1-T1.json'
        good = json.loads(path.read_text())
        self.assertEqual((good['schemaVersion'], good['taskId']), (2, 'M1-T1'))
        for change, code in (({'taskId': 'M1-T9'}, 'TASK_BINDING_INVALID'), ({'stack': {'number': 7, 'baseBranch': 'main', 'members': [41]}}, 'BINDINGS_MIGRATION_REQUIRED'),
                             ({'setupState': 'planned'}, 'TASK_BINDING_INVALID.*prepare-task'), ({'head': 'a' * 40}, 'HEAD_MIGRATION_REQUIRED')):
            path.write_text(json.dumps(dict(good, **change)), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, code):
                self.runtime.read_identities(self.root)

    def test_contract_hashes_are_updated_in_the_files_this_checkout_holds(self):
        write(self.root / '_run/task-bindings.json', {'schemaVersion': 2, 'tasks': {'M1-T1': self.identity('M1-T1')}})
        write(self.root / '_run/task-local.json', {'schemaVersion': 2, 'plans': {}, 'prepared': {'M1-T2': self.identity('M1-T2')}})
        changed = self.runtime.update_contract_hashes(self.root, {'M1-T1': 'new-1', 'M1-T2': 'new-2', 'M1-T3': 'not-here'})
        self.assertEqual(changed, ['M1-T1', 'M1-T2'])
        stored = bindings_of(self.root)['tasks']
        self.assertEqual((stored['M1-T1']['contractHash'], stored['M1-T2']['contractHash']), ('new-1', 'new-2'))
        self.assertFalse((self.root / '_run/task-bindings/M1-T3.json').exists())
        self.assertEqual(self.runtime.update_contract_hashes(self.root, {'M1-T1': 'new-1'}), [])

    # ---- head 证据只对本检出要操作的任务是必需的 ----

    def test_a_landed_task_needs_no_head_evidence_and_an_open_one_blocks_only_itself(self):
        """主检出合进了别的任务的绑定文件，或者任务检出带着下层任务的文件：这些任务的 head 证据不在本检出。
        已落地的按 GitHub 的事实算完成；在途的只有它自己不可执行，别的任务照常。"""
        path = self.root / '_run/task-bindings.json'
        write(path, {'schemaVersion': 2, 'tasks': {
            'M1-T1': self.identity('M1-T1', prState='created', pr=41),                    # landed elsewhere; no evidence here
            'M1-T2': self.identity('M1-T2', prState='created', pr=42),                    # open; no evidence here
            'M1-T3': self.identity('M1-T3', prState='created', pr=43, head='3' * 40),     # open; evidence here
            'M1-T4': self.identity('M1-T4')}})                                            # prepared elsewhere; no evidence here
        answer = lambda binding: self.pull(binding, 'MERGED' if binding['pr'] == 41 else 'OPEN')
        result = self.runtime.refresh_runtime(self.root, 'mixed', query=answer)
        tasks = result['tasks']
        self.assertEqual(result['status'], 'current')
        self.assertEqual((tasks['M1-T1']['status'], tasks['M1-T1']['githubState'], tasks['M1-T1']['diagnostic'], tasks['M1-T1']['githubHead']),
                         ('done', 'MERGED', None, '1' * 40))
        self.assertEqual((tasks['M1-T2']['githubState'], tasks['M1-T2']['diagnostic']['code']), ('unknown', 'LOCAL_HEAD_MISSING'))
        self.assertIn('capture-head --task M1-T2', tasks['M1-T2']['diagnostic']['retry'])
        self.assertEqual((tasks['M1-T3']['githubState'], tasks['M1-T3']['diagnostic']), ('PR_OPEN', None))
        self.assertEqual((tasks['M1-T4']['githubState'], tasks['M1-T4']['diagnostic']['code'], tasks['M1-T4']['dispatchable']), ('uncreated', 'LOCAL_HEAD_MISSING', False))
        self.assertEqual(result['unavailable'], ['M1-T2', 'M1-T4'])
        self.assertEqual(self.runtime.read_runtime(self.root)['status'], 'current')
        for task in ('M1-T2', 'M1-T4'):
            with self.assertRaisesRegex(ValueError, 'RUNTIME_EXECUTION_BLOCKED.*LOCAL_HEAD_MISSING'):
                self.runtime.verify_execution_binding(self.root, task, 'dispatch')
        # 为早先的身份采集的证据同样只影响这一个任务。
        value = bindings_of(self.root)
        value['tasks']['M1-T3']['branch'] = 'task/renamed'
        write(path, value)
        result = self.runtime.refresh_runtime(self.root, 'stale-evidence', query=answer)
        self.assertEqual(result['tasks']['M1-T3']['diagnostic']['code'], 'LOCAL_HEAD_STALE')
        self.assertEqual(result['tasks']['M1-T1']['status'], 'done')

    # ---- 栈不在绑定里 ----

    def created_task(self, number=42):
        self.planned_git_fixture()
        git = git_in(self.target)
        with contextlib.redirect_stdout(io.StringIO()):
            self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-created')
        task_docs = self.target / self.root.relative_to(self.project)
        path = task_docs / '_run/task-bindings/M1-T1.json'
        identity = json.loads(path.read_text())
        identity.update(prState='created', pr=number)
        path.write_text(json.dumps(identity), encoding='utf-8')
        git('add', '--all'); git('commit', '-m', 'task identity with its pull request')
        return task_docs, git('rev-parse', 'HEAD').stdout.strip(), git

    def test_the_stack_is_read_from_github_and_a_new_layer_needs_no_commit(self):
        """栈号、成员表不写进绑定文件。采集 head 时记下当时看到的栈；之后 GitHub 上的栈变了（加了一层、解散了），
        合并检查发现不同并要求重新采集——不需要任何新提交，下层分支的 head 不变。"""
        task_docs, head, git = self.created_task()
        member = lambda number, branch, sha: {'number': number, 'state': 'open', 'draft': False, 'merged_at': None, 'head': {'ref': branch, 'sha': sha}}
        lower, upper = member(41, 'task/lower', 'b' * 40), member(43, 'task/upper', 'c' * 40)
        two = {'number': 7, 'base': {'ref': 'main'}, 'open': True, 'pull_requests': [lower, member(42, 'task/t1', head)]}
        three = dict(two, pull_requests=two['pull_requests'] + [upper])
        current = {'stack': two}
        facts = {41: ('task/lower', 'main', 'b' * 40), 42: ('task/t1', 'task/lower', head), 43: ('task/upper', 'task/t1', 'c' * 40)}
        def answer(binding):
            branch, base, sha = facts[binding['pr']]
            return {'number': binding['pr'], 'state': 'OPEN', 'headRefOid': sha, 'headRefName': branch, 'baseRefName': base,
                    'mergeCommit': None, 'mergeQueueEntry': None, 'url': 'https://github.com/owner/repo/pull/%d' % binding['pr']}
        proof = lambda: json.loads((task_docs / '_run/task-heads.json').read_text())['tasks']['M1-T1']
        binding_file = task_docs / '_run/task-bindings/M1-T1.json'
        with self.github(answer, stack=lambda: current['stack']), contextlib.redirect_stdout(io.StringIO()):
            self.runtime.capture_head(task_docs, 'M1-T1', 'two-layers')
            self.assertEqual(proof()['stack'], {'number': 7, 'baseBranch': 'main', 'members': [41, 42], 'heads': {'41': 'b' * 40, '42': head}})
            self.assertNotIn('stack', json.loads(binding_file.read_text()))
            whole = self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge')
            self.assertEqual((whole['stackVerification']['mergeTarget'], whole['verifiedScopes'][-1]), ({'kind': 'stack', 'number': 7}, 'official-stack'))
            # 部分合并的目标是检查的参数，不入库。
            partial = self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge', through=41)
            self.assertEqual(partial['stackVerification']['mergeTarget'], {'kind': 'pr', 'number': 41})
            with self.assertRaisesRegex(ValueError, 'MERGE_PREFIX_INVALID.*41, 42'):
                self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge', through=99)
            with self.assertRaisesRegex(ValueError, '--through belongs to --action merge'):
                self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'submit', through=41)
            # GitHub 上加了第三层。
            before = binding_file.read_bytes()
            current['stack'] = three
            with self.assertRaisesRegex(ValueError, 'STACK_MEMBERS_CHANGED.*capture-head --task M1-T1'):
                self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge')
            self.runtime.capture_head(task_docs, 'M1-T1', 'three-layers')
            self.assertEqual(self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge')['stackVerification']['members'], [41, 42, 43])
            self.assertEqual((binding_file.read_bytes(), git('rev-parse', 'HEAD').stdout.strip(), git('status', '--porcelain').stdout.strip()), (before, head, ''))
            # 栈没有了（只剩这一个 PR）。
            current['stack'] = None
            with self.assertRaisesRegex(ValueError, 'STACK_MEMBERS_CHANGED'):
                self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge')
            self.runtime.capture_head(task_docs, 'M1-T1', 'single-again')
            alone = self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge')
            self.assertEqual((alone['stackVerification'], alone['verifiedScopes']), (None, ['local-worktree', 'bound-pr']))
            with self.assertRaisesRegex(ValueError, 'MERGE_PREFIX_INVALID.*not in a stack'):
                self.runtime.verify_execution_binding(task_docs, 'M1-T1', 'merge', through=41)

    def test_capture_takes_several_tasks_and_refreshes_once(self):
        self.planned_git_fixture()
        plans = json.loads((self.root / '_run/task-local.json').read_text())
        plans['plans']['M1-T2'] = dict(plans['plans']['M1-T1'], worktree='second-checkout', branch='task/t2')
        (self.root / '_run/task-local.json').write_text(json.dumps(plans), encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):
            for task in ('M1-T1', 'M1-T2'):
                self.runtime.prepare_task(self.root, task, 'prepare-' + task)
        for directory in (self.target, self.project / 'second-checkout'):
            git = git_in(directory)
            git('add', '--all'); git('commit', '-m', 'binding of the prepared task')
        with patch.object(self.runtime, 'refresh_runtime', wraps=self.runtime.refresh_runtime) as refresh:
            result = self.runtime.capture_heads(self.root, ['M1-T1', 'M1-T2'], 'both-tasks')
        self.assertEqual(refresh.call_count, 1)
        proofs = json.loads((self.root / '_run/task-heads.json').read_text())['tasks']
        self.assertEqual([proofs[task]['purpose'] for task in ('M1-T1', 'M1-T2')], ['committed', 'committed'])
        self.assertEqual(result['status'], 'current')
        with self.assertRaisesRegex(ValueError, 'distinct task IDs'):
            self.runtime.capture_heads(self.root, ['M1-T1', 'M1-T1'], 'twice')

    # ---- 准备任务 ----

    def test_a_task_is_prepared_from_the_project_conventions(self):
        """没有预先登记也能准备：仓库取主检出的 origin，分支和主干取交接配置，工作树是仓库旁的同级目录。"""
        self.planned_git_fixture()
        handoff = json.loads((self.root / '_run/presentation.json').read_text(encoding='utf-8'))['handoff']
        planned = self.runtime.planned_identity(self.root, 'M1-T2')
        self.assertEqual({key: planned[key] for key in ('repository', 'branch', 'baseBranch', 'worktree', 'setupState', 'prState')},
                         {'repository': 'owner/repo', 'branch': handoff['branchPrefix'] + 'M1-T2', 'baseBranch': handoff['mainBranch'],
                          'worktree': '../' + handoff['repo'] + '-m1-t2', 'setupState': 'planned', 'prState': 'uncreated'})
        self.assertEqual(planned['contractHash'], maintain_docs.state(self.root)[1]['contracts']['M1-T2']['hash'])
        chosen = self.runtime.planned_identity(self.root, 'M1-T2', {'parent': {'pr': 7}, 'worktree': str(self.project / 'inside'), 'branch': None})
        self.assertEqual((chosen['parent'], chosen['worktree'], chosen['branch']), ({'pr': 7}, 'inside', handoff['branchPrefix'] + 'M1-T2'))
        with self.assertRaisesRegex(ValueError, 'TASK_UNKNOWN'):
            self.runtime.planned_identity(self.root, 'M9-T9')
        # 准备之后：主检出没有入库文件被改动，任务自己的文件只在任务工作树里。
        main = git_in(self.project)
        with contextlib.redirect_stdout(io.StringIO()):
            self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-conventions')
        self.assertEqual(main('status', '--porcelain', '--untracked-files=no').stdout.strip(), '')
        self.assertFalse((self.root / '_run/task-bindings').exists())
        local = json.loads((self.root / '_run/task-local.json').read_text())
        self.assertEqual((sorted(local['prepared']), local['plans']), (['M1-T1'], {}))
        task_docs = self.target / self.root.relative_to(self.project)
        self.assertEqual(json.loads((task_docs / '_run/task-bindings/M1-T1.json').read_text())['setupState'], 'ready')
        with self.assertRaisesRegex(ValueError, 'PREPARATION_IDENTITY_MISMATCH.*already prepared'):
            self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-again-under-another-id')

    def test_failed_preparation_on_a_parent_leaves_no_branch_behind(self):
        """分支起点是父 PR 的 head，没有合进主干。回滚若用 git branch -d 会被拒绝，残留的分支让重试报 TASK_BRANCH_OCCUPIED。"""
        import install_project
        self.planned_git_fixture()
        git, heads = self.parent_branches()
        parent = {'number': 42, 'state': 'OPEN', 'headRefOid': heads['parent/two'], 'headRefName': 'parent/two', 'baseRefName': 'parent/one',
                  'mergeQueueEntry': None, 'mergeCommit': None, 'url': 'https://github.com/owner/repo/pull/42'}
        def fails(docs, root=None, worktree_only=False):
            raise ValueError('installer failed')
        with self.github(lambda binding: dict(parent)), contextlib.redirect_stdout(io.StringIO()):
            with patch.object(install_project, 'install', fails), self.assertRaisesRegex(ValueError, 'installer failed'):
                self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-on-parent')
            self.assertFalse(self.target.exists())
            self.assertEqual(subprocess.run(['git', '-C', str(self.project), 'show-ref', '--verify', '--quiet', 'refs/heads/task/t1']).returncode, 1)
            self.runtime.prepare_task(self.root, 'M1-T1', 'prepare-on-parent')
        self.assertEqual(git(self.target, 'rev-parse', 'HEAD'), heads['parent/two'])

    def test_window_paths_are_relative_to_the_main_checkout(self):
        self.planned_git_fixture()
        write(self.root / '_run/window-bindings.json', {'schemaVersion': 2, 'windows': {'w1': {'tasks': ['M1-T1'], 'worktree': str(self.project / 'window-one')}}})
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, 'PATH_MIGRATION_REQUIRED.*migrate --root'):
            maintain_docs.workspace(self.root, argparse.Namespace())

    # ---- 迁移 ----

    def test_migration_gives_each_entry_to_whoever_owns_it(self):
        """旧文件里的条目按归属分流：带 PR 的来自任务分支，成为入库文件；当前分支自己的任务成为入库文件；
        主检出里其余没有 PR 的条目是它准备时留下的副本，记到本机；planned 成为本机计划。"""
        self.planned_git_fixture()
        entry = lambda task, **extra: dict({'taskId': task, 'repository': 'owner/repo', 'worktree': '../wt-' + task.lower(), 'branch': 'task/' + task,
                                           'baseBranch': 'main', 'contractHash': 'c-' + task, 'setupState': 'ready', 'prState': 'uncreated'}, **extra)
        old = {'schemaVersion': 2, 'tasks': {
            'M1-T1': entry('M1-T1', prState='created', pr=1, stack={'number': 3, 'baseBranch': 'main', 'members': [1, 2], 'mergeThrough': 1}),
            'M1-T2': entry('M1-T2'),
            'M1-T3': entry('M1-T3', setupState='planned', stack={'number': 3, 'baseBranch': 'main', 'members': [1, 2]}),
            'M1-T4': entry('M1-T4', setupState='planned')}}
        evidence = lambda: {'schemaVersion': 2, 'tasks': {'M1-T1': {
            'head': 'a' * 40, 'remoteHead': 'a' * 40, 'contractHash': 'c-M1-T1', 'bindingHash': self.runtime.identity_hash(old['tasks']['M1-T1']),
            'stackHeads': {'1': 'a' * 40, '2': 'b' * 40}, 'purpose': 'committed', 'verificationId': 'v', 'checkoutRole': 'task',
            'checkoutRoot': 'x', 'checkoutBranch': 'task/M1-T1'}}}
        heads = evidence()
        changes, report = self.runtime.split_bindings(self.root, self.project, json.loads(json.dumps(old)), heads)
        files = {path.relative_to(self.root).as_posix(): json.loads(content) for path, content in changes.items()}
        self.assertEqual(sorted(files), ['_run/task-bindings/M1-T1.json', '_run/task-local.json'])
        tracked = files['_run/task-bindings/M1-T1.json']
        self.assertEqual((tracked['pr'], 'stack' in tracked, tracked['schemaVersion']), (1, False, 2))
        local = files['_run/task-local.json']
        self.assertEqual(sorted(local['prepared']), ['M1-T2'])
        self.assertEqual((local['plans']['M1-T3']['parent'], 'parent' in local['plans']['M1-T4'], 'contractHash' in local['plans']['M1-T3']), ({'pr': 2}, False, False))
        self.assertEqual(report, {'tracked': ['M1-T1'], 'localPrepared': ['M1-T2'], 'localPlans': ['M1-T3', 'M1-T4'],
                                  'stacks': {'M1-T1': {'number': 3, 'members': [1, 2], 'mergeThrough': 1}, 'M1-T3': {'number': 3, 'members': [1, 2]}}})
        proof = heads['tasks']['M1-T1']
        self.assertNotIn('stackHeads', proof)
        self.assertEqual(proof['stack'], {'number': 3, 'baseBranch': 'main', 'members': [1, 2], 'heads': {'1': 'a' * 40, '2': 'b' * 40}})
        self.assertEqual(proof['bindingHash'], self.runtime.identity_hash({key: value for key, value in tracked.items() if key != 'schemaVersion'}))
        # 任务检出：自己的任务成为入库文件；别的任务没有 PR 的条目是副本，不带过去。
        worktree = self.project / 'wt-m1-t2'
        git_in(self.project)('worktree', 'add', '-b', 'task/M1-T2', str(worktree))
        task_docs = worktree / self.root.relative_to(self.project)
        old['tasks']['M1-T5'] = entry('M1-T5')
        changes, report = self.runtime.split_bindings(task_docs, worktree, json.loads(json.dumps(old)), evidence())
        self.assertEqual(sorted(path.relative_to(task_docs).as_posix() for path in changes),
                         ['_run/task-bindings/M1-T1.json', '_run/task-bindings/M1-T2.json', '_run/task-local.json'])
        self.assertEqual((report['tracked'], report['notCarried'], report['localPlans']), (['M1-T1', 'M1-T2'], ['M1-T5'], ['M1-T3', 'M1-T4']))

    def test_migration_manifests_and_local_task_records_are_not_tracked(self):
        """迁移清单是每个检出自己的记录，带着本机文件的备份。入库的话，在途分支与主干各自迁移后会在它上面冲突。"""
        ignored = {Path(path): value for path, value in self.data.control_ignore_changes(self.root).items()}
        target = self.root / '_run/.gitignore'
        content = (ignored[target].decode('utf-8') if target in ignored else target.read_text(encoding='utf-8')).split()
        for name in ('migrations/', 'task-local.json', 'task-heads.json', '__pycache__/'):
            self.assertIn(name, content)
        self.assertNotIn('task-bindings/', content)

    def test_evidence_archived_by_2_1_is_imported_in_its_current_shape(self):
        """2.1.x 的控制归档：身份里带着栈，head 证据按那个身份绑定，成员 head 放在 stackHeads。归档不改写，导入时换成当前形式。"""
        write(self.root / '_run/task-bindings.json', {'schemaVersion': 2, 'tasks': {'M1-T1': self.identity('M1-T1', prState='created', pr=42, branch='task/t1')}})
        current = bindings_of(self.root)['tasks']['M1-T1']
        archived = dict(current, stack={'number': 7, 'baseBranch': 'main', 'members': [41, 42]})
        self.assertTrue(self.runtime.same_identity(self.runtime.read_identities(self.root)['tasks']['M1-T1'], archived))
        proof = {'head': 'a' * 40, 'remoteHead': 'a' * 40, 'contractHash': 'contract-v1', 'bindingHash': self.runtime.identity_hash(archived),
                 'stackHeads': {'41': 'b' * 40, '42': 'a' * 40}, 'purpose': 'committed', 'verificationId': 'old', 'checkoutRole': 'task',
                 'checkoutRoot': str(self.project), 'checkoutBranch': 'task/t1'}
        raw = json.dumps({'schemaVersion': 2, 'tasks': {'M1-T1': proof}}).encode('utf-8')
        archive = self.root / '_run/control-archive/M1-T1/from-2-1.json'
        write(archive, {'schemaVersion': 2, 'recordId': 'from-2-1', 'taskId': 'M1-T1', 'identity': archived, 'sourceWorktree': '.', 'docsRelative': 'custom/spec',
                        'files': {'_run/task-heads.json': {'sha256': self.data.digest(raw), 'base64': base64.b64encode(raw).decode('ascii')}}})
        before = archive.read_bytes()
        self.runtime.restore_control(self.root, archive, 'import-from-2-1')
        imported = json.loads((self.root / '_run/task-heads.json').read_text())['tasks']['M1-T1']
        self.assertEqual(imported['stack'], {'number': 7, 'baseBranch': 'main', 'members': [41, 42], 'heads': {'41': 'b' * 40, '42': 'a' * 40}})
        self.assertEqual((imported['bindingHash'], 'stackHeads' in imported), (self.runtime.identity_hash(current), False))
        self.assertEqual(archive.read_bytes(), before)
        result = self.runtime.refresh_runtime(self.root, 'after-import', query=lambda binding: self.pull(binding, head='a' * 40))
        self.assertEqual(result['tasks']['M1-T1']['githubState'], 'PR_OPEN')

    # ---- 冲突 ----

    def conflict_repository(self):
        """主干和任务分支 task/t1 都改了：本任务的绑定文件、另一个任务的绑定文件、一个源码文件。"""
        repo = Path(self.temp.name) / 'conflicts'
        docs = repo / 'docs'
        (docs / '_run/task-bindings').mkdir(parents=True)
        git = git_in(repo)
        git('init'); git('symbolic-ref', 'HEAD', 'refs/heads/main')
        write(docs / '_run/project-config.json', {'schemaVersion': 2, 'projectRoot': str(repo), 'docsRoot': str(docs)})
        def put(task, branch, **extra):
            value = dict({'schemaVersion': 2, 'taskId': task, 'repository': 'owner/repo', 'worktree': '../wt-' + task.lower(), 'branch': branch,
                          'baseBranch': 'main', 'contractHash': 'c1', 'setupState': 'ready', 'prState': 'uncreated'}, **extra)
            (docs / '_run/task-bindings' / (task + '.json')).write_text(json.dumps(value, sort_keys=True), encoding='utf-8')
        put('M1-T1', 'task/t1'); put('M1-T2', 'task/t2'); (repo / 'notes.txt').write_text('base', encoding='utf-8')
        git('add', '--all'); git('commit', '-m', 'base')
        git('switch', '-c', 'task/t1')
        put('M1-T1', 'task/t1', prState='created', pr=42); put('M1-T2', 'task/t2', contractHash='edited-on-the-task-branch')
        (repo / 'notes.txt').write_text('task', encoding='utf-8')
        git('commit', '-am', 'task side')
        git('switch', 'main')
        put('M1-T1', 'task/t1', contractHash='c2'); put('M1-T2', 'task/t2', prState='created', pr=43)
        (repo / 'notes.txt').write_text('main', encoding='utf-8')
        git('commit', '-am', 'main side')
        read = lambda task: json.loads((docs / '_run/task-bindings' / (task + '.json')).read_text(encoding='utf-8'))
        return repo, docs, git, read

    def test_resolve_bindings_keeps_each_file_from_its_task_branch_and_touches_nothing_else(self):
        repo, docs, git, read = self.conflict_repository()
        t1, t2 = 'docs/_run/task-bindings/M1-T1.json', 'docs/_run/task-bindings/M1-T2.json'
        unmerged = lambda: sorted(git('-c', 'core.quotepath=false', 'diff', '--name-only', '--diff-filter=U').stdout.split())
        self.assertEqual(self.runtime.resolve_bindings(docs)['operation'], 'none')
        # rebase 任务分支：重放的提交是任务分支一侧。
        git('switch', 'task/t1')
        self.assertNotEqual(git('rebase', 'main', check=False).returncode, 0)
        self.assertEqual(unmerged(), [t1, t2, 'notes.txt'])
        result = self.runtime.resolve_bindings(docs)
        self.assertEqual((result['operation'], result['branch'], result['otherConflicts']), ('rebase', 'task/t1', ['notes.txt']))
        self.assertEqual({entry['path']: entry['action'] for entry in result['resolved']}, {t1: 'kept the replayed commit', t2: 'kept the upstream side'})
        self.assertEqual((read('M1-T1')['pr'], read('M1-T1')['contractHash'], read('M1-T2')['pr']), (42, 'c1', 43))
        self.assertEqual(unmerged(), ['notes.txt'])
        self.assertIn('<<<<<<<', (repo / 'notes.txt').read_text(encoding='utf-8'))
        again = self.runtime.resolve_bindings(docs)          # 幂等：再执行一次什么都不改
        self.assertEqual((again['resolved'], again['skipped'], again['otherConflicts']), ([], [], ['notes.txt']))
        self.assertEqual(unmerged(), ['notes.txt'])
        git('rebase', '--abort')
        # 把主干合进任务分支：检出的一侧是任务分支。
        self.assertNotEqual(git('merge', 'main', check=False).returncode, 0)
        result = self.runtime.resolve_bindings(docs)
        self.assertEqual(result['operation'], 'merge')
        self.assertEqual({entry['path']: entry['action'] for entry in result['resolved']}, {t1: 'kept this branch', t2: 'kept the incoming side'})
        self.assertEqual((read('M1-T1')['pr'], read('M1-T2')['pr'], unmerged()), (42, 43, ['notes.txt']))
        git('merge', '--abort')
        # 在主干上合入任务分支：进来的一侧是任务分支；另一个任务的文件两边都不是属主，主干保留自己的。
        git('switch', 'main')
        self.assertNotEqual(git('merge', 'task/t1', check=False).returncode, 0)
        result = self.runtime.resolve_bindings(docs)
        self.assertEqual({entry['path']: entry['action'] for entry in result['resolved']}, {t1: 'kept the incoming side', t2: 'kept this branch'})
        self.assertEqual((read('M1-T1')['pr'], read('M1-T2')['pr'], unmerged()), (42, 43, ['notes.txt']))

    def test_resolve_bindings_drops_the_old_shared_file_where_per_task_files_exist(self):
        """主干已迁移（删了旧文件、加了每任务文件），在途分支还在改旧文件：rebase 时是修改对删除的冲突。"""
        repo = Path(self.temp.name) / 'migrated'
        docs = repo / 'docs'
        (docs / '_run').mkdir(parents=True)
        git = git_in(repo)
        git('init'); git('symbolic-ref', 'HEAD', 'refs/heads/main')
        write(docs / '_run/project-config.json', {'schemaVersion': 2, 'projectRoot': str(repo), 'docsRoot': str(docs)})
        entry = {'taskId': 'M1-T1', 'repository': 'owner/repo', 'worktree': '../wt', 'branch': 'task/t1', 'baseBranch': 'main',
                 'contractHash': 'c1', 'setupState': 'ready', 'prState': 'uncreated'}
        legacy = docs / '_run/task-bindings.json'
        legacy.write_text(json.dumps({'schemaVersion': 2, 'tasks': {'M1-T1': entry}}), encoding='utf-8')
        git('add', '--all'); git('commit', '-m', 'base, before 2.2.0')
        git('switch', '-c', 'task/t1')
        legacy.write_text(json.dumps({'schemaVersion': 2, 'tasks': {'M1-T1': dict(entry, prState='created', pr=42)}}), encoding='utf-8')
        git('commit', '-am', 'record the pull request in the shared file')
        git('switch', 'main')
        git('rm', '-q', 'docs/_run/task-bindings.json')
        (docs / '_run/task-bindings').mkdir()
        (docs / '_run/task-bindings/M1-T1.json').write_text(json.dumps(dict(entry, schemaVersion=2)), encoding='utf-8')
        git('add', '--all'); git('commit', '-m', 'migrate to per-task files')
        git('switch', 'task/t1')
        self.assertNotEqual(git('rebase', 'main', check=False).returncode, 0)
        with self.assertRaisesRegex(ValueError, 'BINDINGS_HALF_MIGRATED'):
            self.runtime.read_identities(docs)
        result = self.runtime.resolve_bindings(docs)
        self.assertEqual([(entry['path'], entry['action']) for entry in result['resolved']], [('docs/_run/task-bindings.json', 'removed')])
        self.assertFalse(legacy.exists())
        self.assertEqual(git('diff', '--name-only', '--diff-filter=U').stdout.strip(), '')
        self.assertEqual(sorted(self.runtime.read_identities(docs)['tasks']), ['M1-T1'])


if __name__ == '__main__':
    unittest.main()
