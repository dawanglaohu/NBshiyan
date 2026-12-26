#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.9.8 回归套件：
1) 版本契约与中英双语文档/历史记录配对（`3.9.8`）；
2) 批次收口导入的 primitive 返工任务：
   - 覆盖层返工任务的 H10 只要求集成任务存在，不再要求集成任务依赖它（它不在 19 节图里），契约不再因此 CONTRACT_BLOCKED；
   - 导入时 `integration-task` 指向不存在的任务返回 `REPAIR_INTEGRATION_OWNER_UNKNOWN`，不写任何记录；
   - 调度上集成任务等待未落地的返工任务（`waitingOn`、拓扑、波次一致），且不成环：返工任务的前置已含集成任务、
     或两个返工任务互指时，只接受不闭环的边；
3) 完成核验：新建工作树里只有任务自己的绑定文件、没有任何新提交时，只报 `NO_NEW_COMMITS`；
4) ACP 会话遇到 `max_tokens` / `max_turn_requests`：同一会话最多自动续写 2 次，日志有可观察提示；
   预算不足时不再续写并写出 `AGENT_OUTPUT_LIMIT`；续写后仍未交付证据的 `resume` 运行摘要为 `AGENT_OUTPUT_LIMIT`
   且保持可由自动推进单次续做。
"""
import contextlib
import copy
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
import test_prompt_routing as routing
import test_release_1_3 as release13
import test_release_1_6_adjudication as adjudication
import test_release_3_9_5 as r395
import bridge
import build_docs
import install_project
import maintain_docs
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


PRIMITIVE_TASK = adjudication.TASK.replace('stage: integration', 'stage: primitive\nintegration-task: M1-T3')


class Release398VersionTests(unittest.TestCase):
    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_9_8.py', install_project.TESTS)
        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        self.assertIn('version: "3.11.3"', (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig'))
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.9.8（2026-12-10）', zh_hist)
        for token in ('REPAIR_INTEGRATION_OWNER_UNKNOWN', 'AGENT_OUTPUT_LIMIT', 'NO_NEW_COMMITS'):
            self.assertIn(token, zh_hist)
        self.assertIn('version = "3.11.3"', (skill_root / 'native/bridge/Cargo.toml').read_text(encoding='utf-8'))
        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            self.assertIn('version: "3.11.3"', (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig'))
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.9.8 (2026-12-10)', en_hist)
            for token in ('REPAIR_INTEGRATION_OWNER_UNKNOWN', 'AGENT_OUTPUT_LIMIT', 'NO_NEW_COMMITS'):
                self.assertIn(token, en_hist)
        for vault in (repo_root / 'obsidian-vault/SKILL.md', repo_root / '_install/claude/obsidian-vault/SKILL.md'):
            if vault.is_file():
                self.assertIn('version: "3.11.3"', vault.read_text(encoding='utf-8-sig'))
        readme = repo_root / '_install/README.md'
        if readme.is_file():
            self.assertIn('`unattended-run` 3.11.3', readme.read_text(encoding='utf-8'))


class Release398RepairOwnerBuildTests(unittest.TestCase):
    """A batch wrap-up imports primitive repair tasks whose integration owner is an existing, unrelated task."""

    setUpClass = classmethod(adjudication.RepairTaskTests.setUpClass.__func__)
    setUp = adjudication.RepairTaskTests.setUp
    record = adjudication.RepairTaskTests.record
    refresh = adjudication.RepairTaskTests.refresh
    build = adjudication.RepairTaskTests.build
    payload = adjudication.RepairTaskTests.payload

    def test_primitive_repair_with_an_unrelated_owner_is_not_contract_blocked(self):
        self.record('batch-1-first', body=PRIMITIVE_TASK)
        self.build()
        payload = self.payload()
        rid = payload['repairTasks'][0]['id']
        contract = payload['handoff']['contracts'][rid]['context']
        self.assertEqual(contract['integrationTask'], 'M1-T3')
        self.assertEqual(contract['definition']['stage'], 'primitive')
        blockers = payload['handoff']['readiness'][rid].get('blockers') or []
        self.assertFalse([b for b in blockers if '集成任务' in b], blockers)
        # The 19 节 graph is untouched: the owner does not list the repair as a prerequisite there.
        owner = next(t for t in payload['data']['tasks'] if t['id'] == 'M1-T3')
        self.assertNotIn(rid, owner['deps'])

    def test_an_unknown_integration_owner_is_rejected_before_anything_is_written(self):
        self.record('batch-1-first', body=PRIMITIVE_TASK.replace('integration-task: M1-T3', 'integration-task: M9-T9'))
        with self.assertRaisesRegex(ValueError, 'REPAIR_INTEGRATION_OWNER_UNKNOWN'):
            _quiet(build_docs.import_batch_records, self.doc)
        records = self.doc / '_run/batch-records'
        self.assertFalse(records.exists() and list(records.glob('*.json')))

    def test_owner_check_accepts_other_repair_tasks_and_refuses_self_and_unknown(self):
        repairs = [
            {'id': 'R1-T00000001', 'stableKey': 'a', 'integrationTask': 'R1-T00000002'},
            {'id': 'R1-T00000002', 'stableKey': 'b', 'integrationTask': 'M1-T3'},
            {'id': 'R1-T00000003', 'stableKey': 'c'},
        ]
        build_docs.check_repair_integration_owners({'M1-T1', 'M1-T3'}, repairs)
        for bad in ('R1-T00000001', 'M9-T9'):
            with self.assertRaisesRegex(ValueError, 'REPAIR_INTEGRATION_OWNER_UNKNOWN'):
                build_docs.check_repair_integration_owners({'M1-T1'}, [{'id': 'R1-T00000001', 'stableKey': 'a', 'integrationTask': bad}])


class Release398RepairOwnerSchedulingTests(unittest.TestCase):
    """prompt_engine.js: the integration owner waits for its unlanded repair tasks, without ever closing a cycle."""

    MAINT = {'pendingTasks': [], 'needsReview': []}

    @staticmethod
    def payload(repairs):
        ids = ['M1-T1', 'M1-T2', 'M1-T3'] + [r['id'] for r in repairs]
        deps = {'M1-T2': ['M1-T1'], 'M1-T3': ['M1-T2']}
        deps.update({r['id']: list(r['deps']) for r in repairs})
        payload = routing.payload_for(*ids, deps=deps)
        payload['pres']['handoff']['wrapupGate'] = False
        for r in repairs:
            task = next(t for t in payload['data']['tasks'] if t['id'] == r['id'])
            task.update(repair=True, sourceBatch=1, severity='S2', title='repair ' + r['id'])
            context = payload['handoff']['contracts'][r['id']]['context']
            context['integrationTask'] = r['owner']
            context['definition'].update(integrationTask=r['owner'], stage='primitive')
        return payload

    @staticmethod
    def land(payload, *ids):
        for tid in ids:
            row = payload['runtime']['tasks'][tid]
            row.update(status='done', githubState='MERGED', dispatchable=False, reviewHead='b' * 40, githubHead='a' * 40, mergeCommit='c' * 40)

    def evaluate(self, payload):
        snippet = r"""(function(){
          var tasks = {};
          (DT.tasks||[]).forEach(function(t){ tasks[t.id] = {eff: effDeps(t), wait: waitingOn(t)}; });
          var S = computeSchedule({windowCount: 2, mode: 'checkpoint_first', latestRuns: {}});
          var G = schedStaticGraph();
          return {
            tasks: tasks,
            cycles: Object.keys(G.cycleIds),
            topo: G.topo,
            candidates: S.candidates.map(function(c){ return c.id; }),
            reasons: admission('M1-T3').reasons.map(function(r){ return {code: r.code, missing: r.missing}; })
          };
        })()"""
        return bridge._eval_prompt_engine(payload, self.MAINT, snippet, {}, extra={})

    def test_owner_waits_for_an_unlanded_repair_task_and_is_released_when_it_lands(self):
        repair = {'id': 'R1-T00000001', 'deps': ['M1-T1'], 'owner': 'M1-T3'}
        payload = self.payload([repair])
        self.land(payload, 'M1-T1', 'M1-T2')
        out = self.evaluate(payload)
        self.assertEqual(out['tasks']['M1-T3']['eff'], ['M1-T2', repair['id']])
        self.assertEqual(out['tasks']['M1-T3']['wait'], [repair['id']])
        self.assertIn(repair['id'], out['candidates'])
        self.assertNotIn('M1-T3', out['candidates'])
        unlanded = [r for r in out['reasons'] if r['code'] == 'DEPENDENCY_UNLANDED']
        self.assertEqual(unlanded[0]['missing'], [repair['id']])
        self.assertEqual(out['cycles'], [])
        self.assertLess(out['topo'].index(repair['id']), out['topo'].index('M1-T3'))

        self.land(payload, repair['id'])
        out = self.evaluate(payload)
        self.assertEqual(out['tasks']['M1-T3']['wait'], [])
        self.assertIn('M1-T3', out['candidates'])

    def test_no_edge_when_the_repair_already_depends_on_its_owner(self):
        repair = {'id': 'R1-T00000009', 'deps': ['M1-T1', 'M1-T3'], 'owner': 'M1-T3'}
        payload = self.payload([repair])
        self.land(payload, 'M1-T1', 'M1-T2')
        out = self.evaluate(payload)
        self.assertEqual(out['tasks']['M1-T3']['eff'], ['M1-T2'])
        self.assertEqual(out['cycles'], [])
        self.assertLess(out['topo'].index('M1-T3'), out['topo'].index(repair['id']))

    def test_mutual_repair_owners_accept_only_the_edge_that_closes_no_cycle(self):
        first = {'id': 'R1-T00000001', 'deps': ['M1-T1'], 'owner': 'R1-T00000002'}
        second = {'id': 'R1-T00000002', 'deps': ['M1-T1'], 'owner': 'R1-T00000001'}
        payload = self.payload([second, first])
        self.land(payload, 'M1-T1')
        out = self.evaluate(payload)
        self.assertEqual(out['tasks'][second['id']]['eff'], ['M1-T1', first['id']])
        self.assertEqual(out['tasks'][first['id']]['eff'], ['M1-T1'])
        self.assertEqual(out['cycles'], [])
        self.assertEqual(out['candidates'].count(first['id']), 1)
        self.assertNotIn(second['id'], out['candidates'])

    def test_unknown_or_self_owner_adds_no_edge(self):
        repairs = [{'id': 'R1-T00000001', 'deps': ['M1-T1'], 'owner': 'R1-T00000001'},
                   {'id': 'R1-T00000002', 'deps': ['M1-T1'], 'owner': 'M9-T9'}]
        payload = self.payload(repairs)
        out = self.evaluate(payload)
        for tid in ('M1-T1', 'M1-T2', 'M1-T3'):
            self.assertEqual(out['tasks'][tid]['eff'], copy.deepcopy(payload['data']['tasks'][['M1-T1', 'M1-T2', 'M1-T3'].index(tid)]['deps']))
        self.assertEqual(out['cycles'], [])


class Release398CompletionOracleTests(RealGitConsoleFixture):
    def _prepared(self, transaction):
        _quiet(workflow_state.prepare_task, self.doc, 'M1-T1', transaction)
        binding = workflow_state.read_identities(self.doc)['tasks']['M1-T1']
        wt = Path(binding['worktree']).resolve()
        return wt, wt / self.doc.relative_to(self.project)

    @staticmethod
    def evidence(missing):
        return [m for m in missing if not m.startswith('NOTE_')]

    def test_a_session_that_made_no_commit_reports_only_no_new_commits(self):
        wt, _ = self._prepared('prep-398-nnc')
        bindings = self.doc.relative_to(self.project).as_posix() + '/_run/task-bindings/M1-T1.json'
        self.assertEqual(workflow_data.uncommitted_paths(wt), [bindings])
        for role in ('impl', 'resume'):
            verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', role)
            self.assertFalse(verdict['verified'], verdict)
            self.assertEqual(self.evidence(verdict['missing']), ['NO_NEW_COMMITS'], verdict)

    def test_any_other_uncommitted_file_is_still_reported_as_dirty(self):
        wt, _ = self._prepared('prep-398-dirty')
        (wt / 'stray.txt').write_text('left behind\n', encoding='utf-8')
        verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'impl')
        self.assertEqual(self.evidence(verdict['missing']), ['WORKTREE_DIRTY(2)', 'NO_NEW_COMMITS', 'HEAD_NOT_CAPTURED'], verdict)

    def test_a_commit_without_capture_head_is_reported_as_not_captured_only(self):
        wt, _ = self._prepared('prep-398-commit')
        (wt / 'src').mkdir(exist_ok=True)
        (wt / 'src/m1.py').write_text('READY = True\n', encoding='utf-8')
        _git_in(wt, 'add', '--all')
        _git_in(wt, 'commit', '-m', 'feat(M1-T1): work')
        verdict = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'impl')
        self.assertEqual(self.evidence(verdict['missing']), ['HEAD_NOT_CAPTURED'], verdict)


DSH_SHIM = """
import json, os, sys
TRACE = %s
args = sys.argv[1:]
if '--profile' in args and 'acp' in args:
    def limit_turns():
        try:
            return int(open(os.path.join(TRACE, 'limit_turns.txt'), encoding='utf-8').read().strip() or '0')
        except (OSError, ValueError):
            return 0
    sid = 'dsh-limit-1'
    turn = 0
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
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {
                'sessionId': sid,
                'configOptions': [
                    {'id': 'model', 'category': 'model', 'currentValue': '["magpie","auto/gpt-6.2-sol"]', 'options': [
                        {'group': 'magpie', 'name': 'Magpie', 'options': [{'value': '["magpie","auto/gpt-6.2-sol"]', 'name': 'auto/gpt-6.2-sol'}]}
                    ]},
                    {'id': 'reasoning_effort', 'category': 'thought_level', 'currentValue': 'medium', 'options': [{'value': 'medium'}, {'value': 'high'}]}
                ]
            }}), flush=True)
        elif mth == 'session/set_config_option':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'configOptions': [
                {'id': 'reasoning_effort', 'category': 'thought_level', 'currentValue': 'medium', 'options': [{'value': 'medium'}, {'value': 'high'}]}
            ]}}), flush=True)
        elif mth == 'session/prompt':
            turn += 1
            with open(os.path.join(TRACE, 'prompts.jsonl'), 'a', encoding='utf-8') as f:
                f.write(json.dumps(msg['params']['prompt'][0]['text'], ensure_ascii=False) + '\\n')
            print(json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {
                'sessionId': sid, 'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'turn-%%d;' %% turn}}
            }}), flush=True)
            stop = 'max_tokens' if turn <= limit_turns() else 'end_turn'
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': stop}}), flush=True)
        elif mth == 'session/close':
            break
    sys.exit(0)
sys.exit(0)
"""


class Release398OutputLimitContinuationTests(RealGitConsoleFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def _shim_env(self, tdir, trace):
        bins = tdir / 'bins'
        bins.mkdir(exist_ok=True)
        shim = _write_cross_platform_cli(bins, 'dsh', DSH_SHIM % json.dumps(str(trace)))
        return bins, self._base_env(tdir, UNATTENDED_AGENT_BIN_DSH=str(shim))

    @staticmethod
    def _wait(port, get_h, run_id, seconds=30):
        deadline = time.time() + seconds
        while time.time() < deadline:
            _, _, state = _http_req(port, 'GET', '/api/state', get_h)
            run = next(r for r in state['runs'] if r['runId'] == run_id)
            if run['phase'] not in ('preparing', 'running', 'verifying'):
                return run
            time.sleep(0.2)
        raise AssertionError('run did not finish: ' + run_id)

    def _dispatch(self, port, post_h, get_h, trace, limit_turns, **extra):
        (trace / 'limit_turns.txt').write_text(str(limit_turns), encoding='utf-8')
        (trace / 'prompts.jsonl').unlink() if (trace / 'prompts.jsonl').exists() else None
        body = {'taskId': 'M1-T1', 'role': 'bug', 'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'xhigh',
                'customPrompt': 'ORIGINAL_TASK_PROMPT', 'customCwd': str(self.project)}
        body.update(extra)
        status, _, run = _http_req(port, 'POST', '/api/dispatch', post_h, body)
        self.assertEqual(status, 200, run)
        final = self._wait(port, get_h, run['runId'])
        log = Path(final['logFile']).read_text(encoding='utf-8')
        trace_file = trace / 'prompts.jsonl'
        prompts = [json.loads(line) for line in trace_file.read_text(encoding='utf-8').splitlines()] if trace_file.exists() else []
        return final, log, prompts

    def test_output_limit_turns_are_continued_in_the_same_session_within_budget(self):
        with tempfile.TemporaryDirectory(prefix='ur-398-acp-') as tmp:
            tdir = Path(tmp).resolve()
            trace = tdir / 'trace'
            trace.mkdir()
            _, env = self._shim_env(tdir, trace)
            proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, self.doc, tdir / 'ready.json', env)
            try:
                # Two limited turns, then the model finishes: three prompts in one session, both continuations announced.
                final, log, prompts = self._dispatch(port, post_h, get_h, trace, 2)
                self.assertEqual(final['phase'], 'completed', final)
                self.assertEqual(len(prompts), 3, prompts)
                self.assertEqual(prompts[0], 'ORIGINAL_TASK_PROMPT')
                for later in prompts[1:]:
                    self.assertIn('stopReason=max_tokens', later)
                    self.assertIn('capture-head', later)
                self.assertIn('[acp] stopReason=max_tokens，自动续写 (1/2)...', log)
                self.assertIn('[acp] stopReason=max_tokens，自动续写 (2/2)...', log)
                self.assertNotIn('AGENT_OUTPUT_LIMIT', log)
                self.assertIn('turn-3;', Path(final['replyFile']).read_text(encoding='utf-8'))

                # A model that never finishes is asked at most twice more, then the limit is written to the log.
                final, log, prompts = self._dispatch(port, post_h, get_h, trace, 99)
                self.assertEqual(len(prompts), 3, prompts)
                self.assertIn('AGENT_OUTPUT_LIMIT: stopReason=max_tokens，已自动续写 2/2 次仍未结束', log)

                # Not enough run budget left for another turn (limit 100s < the 120s minimum): no continuation is started.
                _http_req(port, 'POST', '/api/config', post_h, {'reviewTimeoutSec': 100})
                final, log, prompts = self._dispatch(port, post_h, get_h, trace, 99)
                self.assertEqual(len(prompts), 1, prompts)
                self.assertIn('AGENT_OUTPUT_LIMIT: stopReason=max_tokens，剩余运行预算', log)
                self.assertNotIn('自动续写 (1/2)', log)
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_a_resume_that_ends_on_the_output_limit_without_evidence_is_flagged_and_stays_recoverable(self):
        with tempfile.TemporaryDirectory(prefix='ur-398-limit-') as tmp:
            tdir = Path(tmp).resolve()
            trace = tdir / 'trace'
            trace.mkdir()
            wt1, wt_docs, bin_dir, hash_v1, head_1, _cited, set_pr_remote_head = r395.Release395CrossContractRevisionAndLogScrollTests._setup_pr_worktree_with_fake_gh(self, tdir)
            old_path = os.environ.get('PATH', '')
            os.environ['PATH'] = str(bin_dir) + os.pathsep + old_path
            self.addCleanup(os.environ.__setitem__, 'PATH', old_path)
            workflow_state.capture_heads(wt_docs, ['M1-T1'], 'cap-398-h1')
            hc.write_json(self.doc / '_run/local/manual-intents.json', {'M1-T1': 'doing'})
            workflow_state.refresh_runtime(self.doc, 'rt-398-limit')
            # The session leaves a file behind, so the delivery evidence is incomplete however it ends.
            (wt1 / 'half-written.txt').write_text('unfinished\n', encoding='utf-8')
            shim_bins, env = self._shim_env(tdir, trace)
            env['PATH'] = str(bin_dir) + os.pathsep + str(shim_bins) + os.pathsep + old_path
            proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, self.doc, tdir / 'ready.json', env)
            try:
                routes = {role: {'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'xhigh'} for role in ('impl', 'resume', 'review')}
                _http_req(port, 'POST', '/api/config', post_h, {'roleRoutes': routes})
                (trace / 'limit_turns.txt').write_text('99', encoding='utf-8')
                status, _, run = _http_req(port, 'POST', '/api/dispatch', post_h,
                                           {'taskId': 'M1-T1', 'role': 'resume', 'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'xhigh'})
                self.assertEqual(status, 200, run)
                final = self._wait(port, get_h, run['runId'], 60)
                self.assertEqual(final['phase'], 'needs_attention', final)
                self.assertTrue(final['summaryLine'].startswith('AGENT_OUTPUT_LIMIT: '), final['summaryLine'])
                self.assertIn('stopReason=max_tokens', final['summaryLine'])
                self.assertIn('WORKTREE_DIRTY', final['summaryLine'])
                prompts = (trace / 'prompts.jsonl').read_text(encoding='utf-8').splitlines()
                self.assertEqual(len(prompts), 3)
            finally:
                _stop_bridge_server(proc, port, post_h)


if __name__ == '__main__':
    unittest.main()
