#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.9.11 回归套件：返工任务的契约阻断前移到导入与收口核验；失败原因透传；派发前网关探测。
1) 返工任务 `input` 里提到的任务 ID 只当上下文（WARN），前置只看 `depends-on`；
2) `build_docs.py --batches` 对本轮新返工任务跑完整契约校验，有 BLOCK 就以 `REPAIR_CONTRACT_BLOCKED` 拒绝，不写任何记录；
3) 桥接收口核验对已落库记录再校验一次，绕过导入的阻断记录不能合并；收口提示词写明字段自检；
4) 进程异常退出时，摘要带分类码与脱敏后的真实报错；网关/欠费/认证类全局故障第一次出现就暂停自动推进、不计入连续失败，
   普通故障连续 3 次熔断时横幅带最近一次的原因；
5) 派发前探测本地网关：不通就不启动、不计失败、自动推进暂停并说明原因，网关启动后下一次派发立刻通过。
"""
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import hc, SCRIPTS
from test_release_3_4 import RealGitConsoleFixture, _http_req, _start_bridge_server, _stop_bridge_server, _write_cross_platform_cli
from test_release_3_9_8 import _git_in, _quiet
import test_prompt_routing as routing
import test_release_1_6_adjudication as adjudication
import test_release_3_9_1 as t391
import bridge
import build_docs
import install_project

CONTEXT_MENTION = adjudication.TASK.replace('input: 收口复现日志与原任务接口', 'input: 收口复现日志、M1-T3 的产出与 M9-T9 的说明')
BLOCKED_OUTPUT = adjudication.TASK.replace('output: src/task-1.ts, test/task-1.test.ts', 'output: `packages/web/src/x.ts`')
BLOCKED_WIRING = adjudication.TASK.replace('rule-ids: none', 'rule-ids: none\nwiring: nosuchcategory')


class Release3911VersionAndPromptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)

    run_node = routing.PromptRoutingTests.run_node
    browser = routing.PromptRoutingTests.browser

    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_9_11.py', install_project.TESTS)
        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        self.assertIn('version: "3.11.3"', (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig'))
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.9.11（2026-12-11）', zh_hist)
        tokens = ('REPAIR_CONTRACT_BLOCKED', 'AGENT_GATEWAY_UNREACHABLE', 'AGENT_TRANSPORT')
        for token in tokens:
            self.assertIn(token, zh_hist)
        self.assertIn('version = "3.11.3"', (skill_root / 'native/bridge/Cargo.toml').read_text(encoding='utf-8'))
        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            self.assertIn('version: "3.11.3"', (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig'))
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.9.11 (2026-12-11)', en_hist)
            for token in tokens:
                self.assertIn(token, en_hist)
        for vault in (repo_root / 'obsidian-vault/SKILL.md', repo_root / '_install/claude/obsidian-vault/SKILL.md'):
            if vault.is_file():
                self.assertIn('version: "3.11.3"', vault.read_text(encoding='utf-8-sig'))

    def test_the_wrapup_prompt_lists_the_field_self_check(self):
        out = self.browser(routing.payload_for('M1-T1'))
        text = out['pure0']
        for token in ('字段自检', 'depends-on', 'REPAIR_CONTRACT_BLOCKED', 'paths'):
            self.assertIn(token, text)


class Release3911RepairContractTests(unittest.TestCase):
    """The import and the console readiness use one contract check, so a blocked repair task never lands."""

    setUpClass = classmethod(adjudication.RepairTaskTests.setUpClass.__func__)
    setUp = adjudication.RepairTaskTests.setUp
    record = adjudication.RepairTaskTests.record
    refresh = adjudication.RepairTaskTests.refresh
    build = adjudication.RepairTaskTests.build
    payload = adjudication.RepairTaskTests.payload

    def written_records(self):
        records = self.doc / '_run/batch-records'
        return sorted(p.name for p in records.glob('*.json')) if records.exists() else []

    def test_a_task_id_in_the_input_is_context_not_a_prerequisite(self):
        self.record('batch-1-first', body=CONTEXT_MENTION)
        self.build()
        payload = self.payload()
        rid = payload['repairTasks'][0]['id']
        readiness = payload['handoff']['readiness'][rid]
        self.assertEqual(readiness.get('blockers') or [], [])
        self.assertTrue(any('input 提到 M1-T3' in r for r in readiness.get('reasons') or []), readiness)
        self.assertTrue(any('input 提到 M9-T9' in r for r in readiness.get('reasons') or []), readiness)
        contract = payload['handoff']['contracts'][rid]
        self.assertEqual(sorted(contract['suppliers']), ['M1-T1', 'M1-T2'])

    def test_a_blocked_contract_is_refused_at_import_and_nothing_is_written(self):
        for body, rule in ((BLOCKED_OUTPUT, 'H08'), (BLOCKED_WIRING, 'H14')):
            with self.subTest(rule=rule):
                self.record('batch-1-first', body=body)
                with self.assertRaisesRegex(ValueError, 'REPAIR_CONTRACT_BLOCKED .*' + rule) as caught:
                    _quiet(build_docs.import_batch_records, self.doc)
                self.assertIn('修改本轮新记录', str(caught.exception))
                self.assertEqual(self.written_records(), [])

    def test_the_same_record_is_accepted_once_it_is_fixed(self):
        path = self.record('batch-1-first', body=BLOCKED_OUTPUT)
        with self.assertRaisesRegex(ValueError, 'REPAIR_CONTRACT_BLOCKED'):
            _quiet(build_docs.import_batch_records, self.doc)
        path = Path(path) if path else self.doc / '_run/batches/batch-1-first.md'
        path.write_text(path.read_text(encoding='utf-8').replace('output: `packages/web/src/x.ts`', 'output: src/task-1.ts, test/task-1.test.ts'), encoding='utf-8')
        records = _quiet(build_docs.import_batch_records, self.doc)
        self.assertEqual(len(records), 1)
        self.assertEqual(len(self.written_records()), 1)


def _free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


class Release3911WrapupGateTests(RealGitConsoleFixture):
    _land_all_single_batch_tasks = t391.V391WrapupSecurityAndManualMergeTests._land_all_single_batch_tasks

    def prepared_wrapup(self, tdir):
        bin_dir = tdir / 'bin'
        bin_dir.mkdir()
        members = self._land_all_single_batch_tasks(tdir / 'gh.json', bin_dir)
        old_path = os.environ.get('PATH', '')
        os.environ['PATH'] = str(bin_dir) + os.pathsep + old_path
        try:
            prep = bridge._prepare_batch_wrapup(self.doc, 0, create_worktree=True, auto_mode=True)
        finally:
            os.environ['PATH'] = old_path
        self.assertEqual(prep['status'], 'ready', prep)
        return members, prep

    @staticmethod
    def commit_wrapup(prep, members, tamper=None):
        import subprocess
        wt_path, wt_docs, rid = Path(prep['executionRoot']), Path(prep['docsRoot']), prep['recordId']
        module = members[0].split('-T')[0]
        fence = ('```task\nstable-key: gate-check-repair\ntitle: 修复门禁用例\nmodule: %s\nsource-tasks: %s\ndepends-on: %s\n'
                 'input: 收口复现日志\noutput: src/gate_fix.rs\nacceptance: 1) 回归测试通过\nedges: none\npaths: src/gate_fix.rs\n'
                 'estimate: 1d\nseverity: S2\ncapabilities: backend\nstage: integration\nrule-ids: none\njev: none\n```') % (module, members[0], members[0])
        md = ('---\nid: %s\nround: 1\nbatch: 1\ncheckpoint: CP-1\ntasks: %s\nverdict: open\ntests: pass\nrequired_checks: ["unit"]\n---\n\n'
              '## 跨任务接缝核查\n\n- 接缝核验一致。\n\n## 返工任务\n\n%s\n') % (rid, ', '.join(members), fence)
        (wt_docs / '_run/batches').mkdir(parents=True, exist_ok=True)
        (wt_docs / '_run/batches' / (rid + '.md')).write_bytes(md.encode('utf-8'))
        subprocess.run(['node', str(wt_docs / '_run/run.js'), 'build_docs.py', str(wt_docs), '--batches'],
                       cwd=str(wt_path), check=True, capture_output=True)
        # The build also rewrites the generated blocks of AGENTS.md and CLAUDE.md; a wrap-up commits only its own record.
        _git_in(wt_path, 'checkout', '--', 'AGENTS.md', 'CLAUDE.md')
        json_path = wt_docs / '_run/batch-records' / (rid + '.json')
        if tamper:
            record = json.loads(json_path.read_text(encoding='utf-8'))
            tamper(record['repairTasks'][0])
            json_path.write_text(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        docs_rel = wt_docs.relative_to(wt_path).as_posix() if wt_docs != wt_path else '.'
        _git_in(wt_path, 'add', docs_rel)
        _git_in(wt_path, 'commit', '-m', 'chore: wrapup with a repair task')

    def test_a_wrapup_record_with_a_blocked_repair_contract_is_not_accepted(self):
        with tempfile.TemporaryDirectory(prefix='ur-3911-wrap-') as tmp:
            tdir = Path(tmp).resolve()
            members, prep = self.prepared_wrapup(tdir)
            # An older tool, or an edited record, got a repair task into the record whose contract has a BLOCK.
            self.commit_wrapup(prep, members, tamper=lambda task: task.update(output='`packages/web/src/x.ts`'))
            verdict = bridge._verify_batch_wrapup_completion(self.doc, 0, baseline_head=prep['baselineHead'])
            self.assertFalse(verdict['verified'], verdict)
            self.assertEqual(verdict['status'], 'wrapup_incomplete')
            self.assertTrue(verdict['missing'][0].startswith('REPAIR_CONTRACT_BLOCKED('), verdict)
            self.assertIn('H08', verdict['missing'][0])
            self.assertIn('产出文件未包含在有效范围', verdict['detail'])

    def test_the_same_wrapup_with_a_sound_repair_task_is_accepted(self):
        with tempfile.TemporaryDirectory(prefix='ur-3911-wrap-ok-') as tmp:
            tdir = Path(tmp).resolve()
            members, prep = self.prepared_wrapup(tdir)
            self.commit_wrapup(prep, members)
            verdict = bridge._verify_batch_wrapup_completion(self.doc, 0, baseline_head=prep['baselineHead'])
            self.assertTrue(verdict['verified'], (verdict, _git_in(Path(prep['executionRoot']), 'status', '--porcelain')))
            self.assertEqual(verdict['repairCount'], 1)


ERROR_SHIM = """
import json, os, sys
TRACE = %s
args = sys.argv[1:]
if '--profile' in args and 'acp' in args:
    sid = 'dsh-error-1'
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
            try:
                error = open(os.path.join(TRACE, 'error.txt'), encoding='utf-8').read().strip()
            except OSError:
                error = ''
            if error:
                sys.stderr.write('[2026-12-11T10:00:00.000Z] [INFO] shutting down\\n')
                print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'error': {'code': -32603, 'message': error}}), flush=True)
            else:
                print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': 'end_turn'}}), flush=True)
        elif mth == 'session/close':
            break
    sys.exit(0)
sys.exit(0)
"""

ROUTES = {role: {'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'xhigh'} for role in ('impl', 'resume', 'review')}


class Release3911FailureReportingTests(RealGitConsoleFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def start(self, tdir, error):
        trace = tdir / 'trace'
        trace.mkdir()
        (trace / 'error.txt').write_text(error, encoding='utf-8')
        bins = tdir / 'bins'
        bins.mkdir()
        shim = _write_cross_platform_cli(bins, 'dsh', ERROR_SHIM % json.dumps(str(trace)))
        env = self._base_env(tdir, UNATTENDED_AGENT_BIN_DSH=str(shim))
        proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, self.doc, tdir / 'ready.json', env)
        _http_req(port, 'POST', '/api/config', post_h, {'roleRoutes': ROUTES})
        return trace, proc, port, get_h, post_h

    @staticmethod
    def state(port, get_h):
        return _http_req(port, 'GET', '/api/state', get_h)[2]

    def wait_paused(self, port, get_h, seconds=120):
        deadline = time.time() + seconds
        while time.time() < deadline:
            state = self.state(port, get_h)
            if not state['autopilot']['active'] and state['autopilot'].get('pausedReason'):
                return state
            time.sleep(0.4)
        raise AssertionError('autopilot did not pause: ' + json.dumps(self.state(port, get_h)['autopilot'], ensure_ascii=False))

    def test_a_gateway_failure_pauses_the_pipeline_at_once_with_the_real_error_and_is_not_counted(self):
        with tempfile.TemporaryDirectory(prefix='ur-3911-fault-') as tmp:
            tdir = Path(tmp).resolve()
            _, proc, port, get_h, post_h = self.start(tdir, 'Internal error: turn failed: Connection error.')
            try:
                _http_req(port, 'POST', '/api/autopilot/start', post_h, {'maxConcurrency': 1})
                state = self.wait_paused(port, get_h)
                runs = list(state['runs'])
                self.assertEqual(len(runs), 1, [(r['runId'], r['phase']) for r in state['runs']])
                self.assertEqual(runs[0]['phase'], 'failed', runs[0])
                self.assertTrue(runs[0]['summaryLine'].startswith('AGENT_TRANSPORT: '), runs[0]['summaryLine'])
                self.assertIn('Connection error.', runs[0]['summaryLine'])
                self.assertIn('dsh · 进程退出码 1', runs[0]['summaryLine'])
                self.assertNotIn('shutting down', runs[0]['summaryLine'])
                ap = state['autopilot']
                self.assertEqual(ap['consecutiveFailures'], 0, ap)
                self.assertTrue(ap['pausedReason'].startswith('AGENT_TRANSPORT: '), ap['pausedReason'])
                self.assertIn('Connection error.', ap['pausedReason'])
                self.assertIn('不计入连续失败', ap['pausedReason'])
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_an_ordinary_failure_is_counted_and_the_fuse_names_the_last_cause(self):
        with tempfile.TemporaryDirectory(prefix='ur-3911-fuse-') as tmp:
            tdir = Path(tmp).resolve()
            _, proc, port, get_h, post_h = self.start(tdir, 'boom: segfault at 0xdead token=sk-abcdef1234567890abcdef')
            try:
                _http_req(port, 'POST', '/api/autopilot/start', post_h, {'maxConcurrency': 1})
                state = self.wait_paused(port, get_h, 180)
                ap = state['autopilot']
                self.assertGreaterEqual(ap['consecutiveFailures'], 3, ap)
                self.assertTrue(ap['pausedReason'].startswith('连续 3 个任务异常失败/超时，已触发防失控自动熔断；最近一次：AGENT_PROCESS_EXIT: boom: segfault'), ap['pausedReason'])
                self.assertNotIn('abcdef1234567890', ap['pausedReason'])
                failed = [r for r in state['runs'] if r['phase'] == 'failed']
                self.assertGreaterEqual(len(failed), 3)
                self.assertTrue(all(r['summaryLine'].startswith('AGENT_PROCESS_EXIT: boom: segfault') for r in failed), [r['summaryLine'] for r in failed])
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_a_gateway_that_does_not_answer_blocks_the_dispatch_without_a_failure_and_passes_once_it_answers(self):
        with tempfile.TemporaryDirectory(prefix='ur-3911-gate-') as tmp:
            tdir = Path(tmp).resolve()
            _, proc, port, get_h, post_h = self.start(tdir, '')
            try:
                gateway = _free_port()
                _http_req(port, 'POST', '/api/config', post_h, {'agentHealthChecks': {'dsh': 'http://127.0.0.1:%d/v1' % gateway}})
                body = {'taskId': 'M1-T1', 'role': 'bug', 'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'xhigh',
                        'customPrompt': 'PROMPT', 'customCwd': str(self.project)}
                before = len(self.state(port, get_h)['runs'])
                status, _, refused = _http_req(port, 'POST', '/api/dispatch', post_h, body)
                self.assertNotEqual(status, 200, refused)
                self.assertIn('AGENT_GATEWAY_UNREACHABLE: dsh 的模型网关', json.dumps(refused, ensure_ascii=False))
                self.assertIn('请先启动网关', json.dumps(refused, ensure_ascii=False))
                state = self.state(port, get_h)
                self.assertEqual(len(state['runs']), before)
                self.assertEqual(state['autopilot']['consecutiveFailures'], 0)

                # Autopilot: the same refusal pauses it with that reason, no run is started, nothing is counted.
                _http_req(port, 'POST', '/api/autopilot/start', post_h, {'maxConcurrency': 1})
                state = self.wait_paused(port, get_h, 60)
                self.assertTrue(state['autopilot']['pausedReason'].startswith('AGENT_GATEWAY_UNREACHABLE: '), state['autopilot'])
                self.assertEqual((len(state['runs']), state['autopilot']['consecutiveFailures']), (before, 0))

                # The gateway comes up: the next dispatch goes through at once (a failure is never cached).
                with socket.socket() as listener:
                    listener.bind(('127.0.0.1', gateway))
                    listener.listen(4)
                    # Another task id: the probe depends on the agent only, and no autopilot tick can hold this one.
                    status, _, run = _http_req(port, 'POST', '/api/dispatch', post_h, dict(body, taskId='M1-T3'))
                    self.assertEqual(status, 200, run)
                    deadline = time.time() + 40
                    while time.time() < deadline:
                        final = next(r for r in self.state(port, get_h)['runs'] if r['runId'] == run['runId'])
                        if final['phase'] not in ('preparing', 'running', 'verifying'):
                            break
                        time.sleep(0.3)
                    self.assertEqual(final['phase'], 'completed', final)
            finally:
                _stop_bridge_server(proc, port, post_h)


if __name__ == '__main__':
    unittest.main()
