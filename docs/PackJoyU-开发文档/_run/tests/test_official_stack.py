"""Official gh-stack v0.1.0 REST schema fixtures; never perform a live remote write."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
if (SCRIPTS / 'scripts').is_dir():
    SCRIPTS /= 'scripts'
sys.path.insert(0, str(SCRIPTS))
import github_stack


class OfficialStackTests(unittest.TestCase):
    def setUp(self):
        self.binding = {'taskId': 'M1-T2', 'repository': 'owner/repo', 'worktree': 'D:/fixture', 'branch': 'task/second',
                        'pr': 42, 'head': 'b' * 40, 'stack': {'number': 7, 'baseBranch': 'main', 'members': [41, 42],
                        'heads': {'41': 'a' * 40, '42': 'b' * 40}}}
        self.raw = {'id': 900, 'number': 7, 'node_id': 'S_fixture', 'url': 'https://api.github.com/repos/owner/repo/stacks/7',
                    'open': True, 'base': {'ref': 'main', 'sha': 'c' * 40}, 'pull_requests': [
                    {'number': 41, 'state': 'open', 'draft': False, 'merged_at': None, 'head': {'ref': 'task/first', 'sha': 'a' * 40}},
                    {'number': 42, 'state': 'open', 'draft': False, 'merged_at': None, 'head': {'ref': 'task/second', 'sha': 'b' * 40}}]}

    def query_pr(self, binding):
        return {'number': binding['pr'], 'headRefOid': binding['head'], 'headRefName': binding['branch'],
                'baseRefName': 'main' if binding['pr'] == 41 else 'task/first',
                'url': 'https://github.com/owner/repo/pull/' + str(binding['pr']), 'state': 'OPEN', 'mergeQueueEntry': None}

    def check(self, raw=None, query=None):
        return github_stack.verify_stack(self.binding, 'merge', query or self.query_pr,
                                        lambda binding, number, missing_ok: self.raw if raw is None else raw)

    def test_complete_official_stack_identity_order_and_heads_pass(self):
        result = self.check()
        self.assertEqual(result['status'], 'pass')
        self.assertEqual(result['members'], [41, 42])
        self.assertEqual(result['checked'][1]['base'], 'task/first')
        self.assertEqual(result['schemaBlob'], '2bd577ca0e06a8fd34d9118e7caab0235c2e2a0b')

    def test_changed_number_order_or_head_stops(self):
        variants = []
        value = copy.deepcopy(self.raw); value['number'] = 8; variants.append((value, 'STACK_IDENTITY_MISMATCH'))
        value = copy.deepcopy(self.raw); value['pull_requests'].reverse(); variants.append((value, 'STACK_MEMBERS_CHANGED'))
        value = copy.deepcopy(self.raw); value['pull_requests'][0]['head']['sha'] = 'd' * 40; variants.append((value, 'STACK_HEAD_CHANGED'))
        for value, code in variants:
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, code):
                self.check(value)

    def test_member_base_chain_and_queue_are_checked(self):
        def wrong_base(binding):
            value = self.query_pr(binding)
            value['baseRefName'] = 'unrelated'
            return value
        with self.assertRaisesRegex(ValueError, 'STACK_ORDER_MISMATCH'):
            self.check(query=wrong_base)
        def queued(binding):
            value = self.query_pr(binding)
            value['mergeQueueEntry'] = {'id': 'queued'}
            return value
        with self.assertRaisesRegex(ValueError, 'STACK_MEMBER_QUEUED'):
            self.check(query=queued)

    def test_a_conflicting_member_blocks_the_stack_merge(self):
        def conflicting(binding):
            value = self.query_pr(binding)
            value['mergeable'] = 'CONFLICTING' if binding['pr'] == 41 else 'MERGEABLE'
            return value
        with self.assertRaisesRegex(ValueError, 'STACK_MEMBER_CONFLICTING'):
            self.check(query=conflicting)
        self.assertEqual(github_stack.verify_stack(self.binding, 'submit', conflicting, lambda binding, number, missing_ok: self.raw)['status'], 'pass')

    def test_merge_target_is_the_stack_number_or_the_prefix_pr(self):
        """合并到最顶层就是整栈，目标是栈号；严格前缀的目标是它最上面那个 PR 的号。
        栈、PR、issue 共用一个编号序列（真实仓库上是 PR #1、#2，栈 #3），两种号不会相同，不需要再探测。"""
        queried = []
        def stack_query(binding, number, missing_ok):
            queried.append(number)
            return self.raw
        self.binding['stack']['mergeThrough'] = 42
        self.assertEqual(github_stack.verify_stack(self.binding, 'merge', self.query_pr, stack_query)['mergeTarget'], {'kind': 'stack', 'number': 7})
        self.binding['stack']['mergeThrough'] = 41
        result = github_stack.verify_stack(self.binding, 'merge', self.query_pr, stack_query)
        self.assertEqual((result['mergeTarget'], result['mergeThrough']), ({'kind': 'pr', 'number': 41}, 41))
        del self.binding['stack']['mergeThrough']
        self.assertEqual(github_stack.verify_stack(self.binding, 'merge', self.query_pr, stack_query)['mergeTarget'], {'kind': 'stack', 'number': 7})
        self.assertEqual(queried, [7, 7, 7])
        self.binding['stack']['mergeThrough'] = 99
        with self.assertRaisesRegex(ValueError, 'MERGE_PREFIX_INVALID'):
            self.check()

    def test_remote_urls_are_parsed_not_string_replaced(self):
        same = ('github.com', 'owner/repo')
        for remote in ('git@github.com:owner/repo.git', 'ssh://git@github.com/owner/repo.git', 'ssh://git@github.com:22/owner/repo',
                       'https://github.com/owner/repo.git', 'https://github.com/owner/repo', 'git://github.com/owner/repo',
                       'https://user:secret-token@github.com/owner/repo.git'):
            self.assertEqual(github_stack.parse_remote(remote), same, remote)
        self.assertEqual(github_stack.parse_remote('https://ghe.example.com/team/app.git'), ('ghe.example.com', 'team/app'))
        for remote in ('C:/work/repo', '/srv/git/repo.git', 'file:///srv/git/repo.git', 'https://github.com/owner', 'git@github.com:owner/repo/extra', ''):
            self.assertIsNone(github_stack.parse_remote(remote), remote)
        self.assertTrue(github_stack.remote_matches('https://github.com/Owner/Repo.git', {'repository': 'owner/repo'}))
        self.assertFalse(github_stack.remote_matches('https://github.com/owner/repo', {'repository': 'owner/repo', 'host': 'ghe.example.com'}))
        self.assertEqual(github_stack.redact_remote('https://user:secret-token@github.com/owner/repo.git'), 'https://github.com/owner/repo.git')
        self.assertEqual(github_stack.pull_url({'repository': 'team/app', 'host': 'ghe.example.com', 'pr': 7}), 'https://ghe.example.com/team/app/pull/7')

    def completed(self, code, out='', err=''):
        import subprocess
        return subprocess.CompletedProcess(['gh'], code, out, err)

    def test_transient_failures_are_retried_and_client_errors_are_not(self):
        with patch.object(github_stack.time, 'sleep') as sleep:
            with patch.object(github_stack.subprocess, 'run', side_effect=[self.completed(1, err='gh: HTTP 502'), self.completed(0, out='ok')]) as run:
                self.assertEqual(github_stack.gh_run(['api', 'x']).stdout, 'ok')
            self.assertEqual((run.call_count, [call.args[0] for call in sleep.call_args_list]), (2, [2]))
            sleep.reset_mock()
            with patch.object(github_stack.subprocess, 'run', side_effect=[self.completed(1, err='gh: Not Found (HTTP 404)')]) as run:
                self.assertEqual(github_stack.gh_run(['api', 'x']).returncode, 1)
            self.assertEqual((run.call_count, sleep.call_count), (1, 0))
            with patch.object(github_stack.subprocess, 'run', side_effect=FileNotFoundError('gh')):
                missing = github_stack.gh_run(['api', 'x'])
            self.assertEqual((missing.returncode, sleep.call_count), (127, 0))
            self.assertIn('not found', missing.stderr)

    def test_errors_gh_really_prints_are_retried(self):
        """真实仓库上遇到的原话：Get "https://api.github.com/repos/…/stacks/3": EOF。原先的匹配只认 unexpected EOF。"""
        observed = 'Get "https://api.github.com/repos/dawanglaohu/unattended-run-e2e/stacks/3": EOF'
        for message in (observed, 'read tcp 10.0.0.2:5000->140.82.112.6:443: wsarecv: An existing connection was forcibly closed by the remote host.',
                        'Post "https://api.github.com/graphql": context deadline exceeded', 'dial tcp: lookup api.github.com: server misbehaving'):
            with patch.object(github_stack.time, 'sleep') as sleep, \
                    patch.object(github_stack.subprocess, 'run', side_effect=[self.completed(1, err=message), self.completed(0, out='ok')]) as run:
                self.assertEqual(github_stack.gh_run(['api', 'x']).stdout, 'ok', message)
            self.assertEqual((run.call_count, sleep.call_count), (2, 1), message)
        for message in ('gh: Not Found (HTTP 404)', 'gh: Validation Failed (HTTP 422)', 'unknown flag: --geoffrey'):
            with patch.object(github_stack.time, 'sleep') as sleep, \
                    patch.object(github_stack.subprocess, 'run', side_effect=[self.completed(1, err=message)]) as run:
                github_stack.gh_run(['api', 'x'])
            self.assertEqual((run.call_count, sleep.call_count), (1, 0), message)

    def test_a_missing_working_directory_is_a_diagnostic_not_a_crash(self):
        import tempfile
        gone = str(Path(tempfile.gettempdir()) / 'no-such-directory-for-gh-run')
        result = github_stack.gh_run(['--version'], cwd=gone)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue('working directory does not exist' in result.stderr or 'could not start gh' in result.stderr, result.stderr)
        with patch.object(github_stack.subprocess, 'run', side_effect=NotADirectoryError(20, 'The directory name is invalid')):
            self.assertIn('could not start gh', github_stack.gh_run(['--version']).stderr)

    def test_the_stack_of_a_pull_request_is_found_by_listing_the_repository(self):
        """GitHub 没有「这个 PR 的栈」的端点。仓库的栈按页列出：新的在前，开放和已关闭的都在。"""
        import json
        def page(stacks, code=200):
            return self.completed(0 if code == 200 else 1, 'HTTP/2.0 %d X\r\nContent-Type: application/json\r\n\r\n' % code + json.dumps(stacks), '' if code == 200 else 'HTTP %d' % code)
        stack = lambda number, members, open_=True: {'number': number, 'open': open_, 'base': {'ref': 'main'},
                                                     'pull_requests': [{'number': member, 'head': {'ref': 'b%d' % member, 'sha': '%040d' % member}} for member in members]}
        binding = dict(self.binding, pr=42)
        # 第一页 100 个都不相关，第二页先遇到一个已关闭的同名成员栈，再遇到开放的那个。
        first = [stack(1000 + index, [2000 + index]) for index in range(100)]
        second = [stack(9, [41, 42], open_=False), stack(7, [41, 42, 43])]
        with patch.object(github_stack.subprocess, 'run', side_effect=[page(first), page(second)]) as run:
            found = github_stack.discover_stack(binding)
        self.assertEqual(found['number'], 7)
        self.assertEqual([call.args[0][-1] for call in run.call_args_list],
                         ['repos/owner/repo/stacks?per_page=100&page=1', 'repos/owner/repo/stacks?per_page=100&page=2'])
        self.assertEqual(github_stack.stack_identity(found, 'M1-T1'),
                         {'number': 7, 'baseBranch': 'main', 'members': [41, 42, 43], 'heads': {'41': '%040d' % 41, '42': '%040d' % 42, '43': '%040d' % 43}})
        # 不在任何开放的栈里；一页不满就不再翻页。
        with patch.object(github_stack.subprocess, 'run', side_effect=[page([stack(9, [41, 42], open_=False), stack(5, [1, 2])])]) as run:
            self.assertIsNone(github_stack.discover_stack(binding))
        self.assertEqual(run.call_count, 1)
        # 仓库没有栈这个接口（404）等同于没有栈；别的失败要报出来。
        with patch.object(github_stack.subprocess, 'run', side_effect=[page({'message': 'Not Found'}, 404)]):
            self.assertIsNone(github_stack.discover_stack(binding))
        with patch.object(github_stack.subprocess, 'run', side_effect=[page({'message': 'Forbidden'}, 403)]):
            with self.assertRaisesRegex(ValueError, 'OFFICIAL_STACK_QUERY_FAILED'):
                github_stack.discover_stack(binding)
        with self.assertRaisesRegex(ValueError, 'STACK_RESPONSE_INVALID'):
            github_stack.stack_identity({'number': 7, 'base': {'ref': 'main'}, 'pull_requests': [{'number': 41}]}, 'M1-T1')

    def test_gh_failure_without_a_response_is_reported_as_such(self):
        with patch.object(github_stack.subprocess, 'run', return_value=self.completed(4, err='gh: To get started with GitHub CLI, please run:  gh auth login')):
            with self.assertRaisesRegex(ValueError, 'GH_COMMAND_FAILED.*gh auth login'):
                github_stack.query_stack_number(self.binding, 7)

    def test_cli_adapter_is_explicit_get_and_status_aware(self):
        import json
        completed = type('Run', (), {'returncode': 0, 'stdout': 'HTTP/2.0 200 OK\r\nContent-Type: application/json\r\n\r\n' + json.dumps(self.raw), 'stderr': ''})()
        with patch.object(github_stack.subprocess, 'run', return_value=completed) as run:
            result = github_stack.query_stack_number(self.binding, 7)
        self.assertEqual(result['number'], 7)
        self.assertEqual(run.call_args.args[0], ['gh', 'api', '--method', 'GET', '--include', 'repos/owner/repo/stacks/7'])
        # 绑定里的工作树（这里是不存在的 D:/fixture）不能作为子进程的工作目录：planned 绑定的工作树还没创建。
        self.assertIsNone(run.call_args.kwargs.get('cwd'))
        missing = type('Run', (), {'returncode': 1, 'stdout': 'HTTP/2.0 404 Not Found\r\nContent-Type: application/json\r\n\r\n{}', 'stderr': 'HTTP 404'})()
        with patch.object(github_stack.subprocess, 'run', return_value=missing):
            self.assertIsNone(github_stack.query_stack_number(self.binding, 41, missing_ok=True))
            with self.assertRaisesRegex(ValueError, 'OFFICIAL_STACK_QUERY_FAILED'):
                github_stack.query_stack_number(self.binding, 7)


if __name__ == '__main__':
    unittest.main()
