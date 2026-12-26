#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.9.4 回归套件：
1) 版本契约与中英双语文档/历史记录配对核验（`3.9.4`）；
2) 点击「▶ 自动推进」智能接手续做异常/中断任务与单轮 1 次防死循环硬护栏：
   - 上次在 `review` 中断 -> 自动派发 `review`；
   - 上次在 `impl` 中断且工作树已存在 -> 自动派发 `resume`；
   - 若本次续跑再次失败 -> 严格停在异常态，单轮最多派发 1 次绝不死循环；
   - 若属于不可自动修复硬阻塞（如 `CONTRACT_BLOCKED` / `WRAPUP_OUT_OF_BOUNDS`） -> 直接跳过保留高亮异常；
3) 服务重启、`maintain_docs.build`、`refresh_runtime` 后前后端状态零丢失，以及在途残留运行自动转为可恢复 `interrupted` 态并在新一轮自动推进中无缝接手；
4) 前端 `console.js` + `reader.js` 对 `interrupted` 相位展示及跨端口 Origin 视图偏好（`swimView` / `handoffView` / `batchOpenMap`）双向同步回归断言。
"""
import contextlib
import io
import json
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
import bridge
import install_project
import maintain_docs
import workflow_state


class Release394AutopilotRecoveryAndPersistenceTests(RealGitConsoleFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_9_4.py', install_project.TESTS)

        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        zh_skill = (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig')
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('version: "3.11.3"', zh_skill)
        self.assertIn('### 3.9.4（2026-12-08）', zh_hist)
        self.assertIn('recoverableBaselineRuns', zh_hist)
        self.assertIn('interrupted', zh_hist)

        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            en_skill = (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig')
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('version: "3.11.3"', en_skill)
            self.assertIn('### 3.9.4 (2026-12-08)', en_hist)
            self.assertIn('recoverableBaselineRuns', en_hist)

        vault_zh = repo_root / 'obsidian-vault/SKILL.md'
        if vault_zh.is_file():
            self.assertIn('version: "3.11.3"', vault_zh.read_text(encoding='utf-8-sig'))
        vault_en = repo_root / '_install/claude/obsidian-vault/SKILL.md'
        if vault_en.is_file():
            self.assertIn('version: "3.11.3"', vault_en.read_text(encoding='utf-8-sig'))

    def _prepare_bound_tasks(self):
        """Prepare M1-T1 (open PR #101, status=review) and M1-T2 (worktree ready, status=doing), leaving M1-T3 uncreated."""
        (self.doc / '_run/context.md').write_text('# 需求\nv3.9.4 恢复与持久化测试。\n', encoding='utf-8')
        (self.doc / '_run/decisions.md').write_text('# 决策\n| ID | 结论 |\n|---|---|\n| D1 | 确认 |\n', encoding='utf-8')
        _, st_info = maintain_docs.state(self.doc)
        hc.write_json(
            self.doc / '_run/task-reviews.json',
            {
                tid: {
                    'contractHash': st_info['contracts'][tid]['hash'],
                    'verdict': 'pass',
                    'evidence': ['契约核对通过'],
                    'scope': 'task-contract',
                    'reviewed': '2026-12-08T00:00:00Z',
                    'compiler': hc.compiler_hash(),
                }
                for tid in sorted(st_info['contracts'])
            },
        )
        self._rebuild_and_commit_main('seed task reviews')

        head_oid = self._git('rev-parse', 'HEAD')
        wt1 = self.base_dir / 'wt-m1-t1'
        wt2 = self.base_dir / 'wt-m1-t2'
        self._git('worktree', 'add', '-b', 'task/M1-T1', str(wt1), 'main')
        self._git('worktree', 'add', '-b', 'task/M1-T2', str(wt2), 'main')

        (self.doc / '_run/task-bindings').mkdir(parents=True, exist_ok=True)
        hc.write_json(
            self.doc / '_run/task-bindings/M1-T1.json',
            {
                'schemaVersion': 2,
                'taskId': 'M1-T1',
                'repository': 'owner/regression',
                'worktree': '../wt-m1-t1',
                'branch': 'task/M1-T1',
                'baseBranch': 'main',
                'baseHead': head_oid,
                'contractHash': st_info['contracts']['M1-T1']['hash'],
                'setupState': 'ready',
                'prState': 'created',
                'pr': 101,
            },
        )
        hc.write_json(
            self.doc / '_run/task-bindings/M1-T2.json',
            {
                'schemaVersion': 2,
                'taskId': 'M1-T2',
                'repository': 'owner/regression',
                'worktree': '../wt-m1-t2',
                'branch': 'task/M1-T2',
                'baseBranch': 'main',
                'baseHead': head_oid,
                'contractHash': st_info['contracts']['M1-T2']['hash'],
                'setupState': 'ready',
                'prState': 'uncreated',
            },
        )
        self._git('add', '--all')
        self._git('commit', '-m', 'record M1-T1 and M1-T2 bindings')
        head_t1 = subprocess.run(['git', '-C', str(wt1), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
        head_t2 = subprocess.run(['git', '-C', str(wt2), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()

        identities = workflow_state.read_identities(self.doc)['tasks']
        heads_payload = {
            'schemaVersion': 2,
            'tasks': {
                'M1-T1': {
                    'bindingHash': workflow_state.identity_hash(identities['M1-T1']),
                    'head': head_t1,
                    'remoteHead': head_t1,
                    'purpose': 'committed',
                    'checkoutRole': 'task',
                    'checkoutRoot': str(wt1),
                    'checkoutBranch': 'task/M1-T1',
                },
                'M1-T2': {
                    'bindingHash': workflow_state.identity_hash(identities['M1-T2']),
                    'head': head_t2,
                    'remoteHead': None,
                    'purpose': 'bootstrap',
                    'checkoutRole': 'task',
                    'checkoutRoot': str(wt2),
                    'checkoutBranch': 'task/M1-T2',
                },
            },
        }
        hc.write_json(self.doc / '_run/task-heads.json', heads_payload)
        docs_rel = self.doc.relative_to(self.project)
        hc.write_json(wt1 / docs_rel / '_run/task-heads.json', heads_payload)
        hc.write_json(wt2 / docs_rel / '_run/task-heads.json', heads_payload)
        hc.write_json(self.doc / workflow_state.INTENTS, {'schemaVersion': 2, 'tasks': {'M1-T1': 'review', 'M1-T2': 'doing'}})
        hc.write_json(self.doc / '_run/local/manual-intents.json', {'M1-T1': 'review', 'M1-T2': 'doing'})

        def _mock_pr(b):
            if b.get('pr') == 101:
                return {
                    'number': 101,
                    'state': 'OPEN',
                    'headRefOid': head_t1,
                    'headRefName': 'task/M1-T1',
                    'baseRefName': 'main',
                    'mergeCommit': None,
                    'mergeQueueEntry': None,
                    'url': 'https://github.com/owner/regression/pull/101',
                }
            return None

        workflow_state.refresh_runtime(self.doc, 'v394-init-rt', query=_mock_pr)
        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.build(self.doc, delivery_mode='draft')
        return wt1, wt2, st_info

    def _seed_run_record(self, run_id, task_id, role, phase, summary_line, started_at, worktree):
        runs_dir = self.doc / '_run/local/runs' / run_id
        runs_dir.mkdir(parents=True, exist_ok=True)
        p_file = runs_dir / 'prompt.md'
        l_file = runs_dir / 'output.log'
        p_file.write_text('# prompt ' + run_id + '\n', encoding='utf-8')
        l_file.write_text('[log] ' + run_id + ' -> ' + summary_line + '\n', encoding='utf-8')
        meta = {
            'runId': run_id,
            'taskId': task_id,
            'role': role,
            'adapter': 'native',
            'agent': 'codex',
            'model': 'gpt-6.2-astra',
            'effort': 'high',
            'accessTier': 'workspace-write',
            'phase': phase,
            'startedAt': started_at,
            'lastActivityAt': started_at + 5,
            'summaryLine': summary_line,
            'promptFile': str(p_file),
            'logFile': str(l_file),
            'commandPreview': ['codex', 'exec', '-'],
            'takeover': {'adapter': 'native', 'worktree': str(worktree)},
        }
        if phase not in ('preparing', 'running', 'verifying'):
            meta['finishedAt'] = started_at + 5
        hc.write_json(runs_dir / 'meta.json', meta)
        return meta

    def test_autopilot_recovers_abnormal_tasks_by_role_and_enforces_single_pass_anti_loop_guard(self):
        wt1, wt2, _ = self._prepare_bound_tasks()
        with tempfile.TemporaryDirectory(prefix='ur-v394-rec-') as tmp:
            tdir = Path(tmp).resolve()
            bin_dir = tdir / 'bins'
            bin_dir.mkdir(parents=True, exist_ok=True)
            dispatch_log = tdir / 'dispatched.jsonl'

            # Seed 3 prior abnormal runs before starting Auto-Pilot:
            # 1) M1-T1 failed in `review` (`needs_attention: CODE_REVIEW_RECORD_MISSING`) -> must recover as `review` once!
            # 2) M1-T2 timed out in `impl` (`timed_out`) with existing worktree `wt2` -> must recover as `resume` once,
            #    and when our mock CLI exits 1 again, it MUST NOT loop a second time!
            # 3) M1-T3 failed with hard block `CONTRACT_BLOCKED` -> must be skipped (0 dispatches)!
            self._seed_run_record('run-100-M1-T1-review', 'M1-T1', 'review', 'needs_attention', 'CODE_REVIEW_RECORD_MISSING', 100, wt1)
            self._seed_run_record('run-110-M1-T2-impl', 'M1-T2', 'impl', 'timed_out', 'impl timed out', 110, wt2)
            self._seed_run_record('run-120-M1-T3-impl', 'M1-T3', 'impl', 'failed', 'CONTRACT_BLOCKED: broken readiness', 120, self.project)

            fake_codex = _write_cross_platform_cli(
                bin_dir,
                'codex',
                """
import json, pathlib, sys
args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if args[:2] == ['login', 'status']:
    print('Logged in using ChatGPT')
    sys.exit(0)
prompt = sys.stdin.read()
cwd = ''
if '-C' in args:
    cwd = args[args.index('-C') + 1]
with pathlib.Path(%r).open('a', encoding='utf-8') as fh:
    fh.write(json.dumps({'cwd': cwd, 'promptHead': prompt[:240]}) + '\\n')
# Exit 1 intentionally so both recovered runs fail again -> verifies strict single-pass anti-loop ceiling!
print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'simulated failure'}}), flush=True)
sys.exit(1)
""" % str(dispatch_log),
            )

            env = self._base_env(tdir, UNATTENDED_AGENT_BIN_CODEX=str(fake_codex))
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, self.doc, ready, env)
            try:
                _http_req(
                    port,
                    'POST',
                    '/api/config',
                    post_h,
                    {
                        'maxConcurrency': 3,
                        'autoReview': True,
                        'autoMerge': False,
                        'roleRoutes': {
                            'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                            'review': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                        },
                    },
                )
                st_ap, _, ap_resp = _http_req(port, 'POST', '/api/autopilot/start', post_h, {'maxConcurrency': 3})
                self.assertEqual(st_ap, 200, ap_resp)

                # Wait until autopilot finishes its single recovery pass and pauses cleanly (no infinite loop!)
                deadline = time.time() + 20
                final_state = None
                while time.time() < deadline:
                    _, _, s_now = _http_req(port, 'GET', '/api/state', get_h)
                    any_live = any(r['phase'] in ('preparing', 'running', 'verifying') for r in s_now['runs'])
                    if not any_live and not s_now['autopilot']['active']:
                        final_state = s_now
                        break
                    time.sleep(0.2)

                self.assertIsNotNone(final_state, 'Autopilot must pause after single-pass recovery fails again (never loop)')
                seeded_ids = {'run-100-M1-T1-review', 'run-110-M1-T2-impl', 'run-120-M1-T3-impl'}
                new_runs = [r for r in final_state['runs'] if r['runId'] not in seeded_ids]
                t1_new = [r for r in new_runs if r['taskId'] == 'M1-T1']
                t2_new = [r for r in new_runs if r['taskId'] == 'M1-T2']
                t3_new = [r for r in new_runs if r['taskId'] == 'M1-T3']

                # M1-T1 recovered as `review` EXACTLY ONCE
                self.assertEqual(len(t1_new), 1, t1_new)
                self.assertEqual(t1_new[0]['role'], 'review')

                # M1-T2 recovered as `resume` (NOT `impl`, because worktree exists!) EXACTLY ONCE
                self.assertEqual(len(t2_new), 1, t2_new)
                self.assertEqual(t2_new[0]['role'], 'resume')

                # M1-T3 had `CONTRACT_BLOCKED` hard error -> skipped (0 retries)
                self.assertEqual(len(t3_new), 0, t3_new)
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_state_zero_loss_across_daemon_restart_build_refresh_runtime_and_interrupted_recovery(self):
        wt1, _, _ = self._prepare_bound_tasks()
        with tempfile.TemporaryDirectory(prefix='ur-v394-persist-') as tmp:
            tdir = Path(tmp).resolve()
            bin_dir = tdir / 'bins'
            bin_dir.mkdir(parents=True, exist_ok=True)
            fake_codex = _write_cross_platform_cli(
                bin_dir,
                'codex',
                """
import json, sys
args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if args[:2] == ['login', 'status']:
    print('Logged in using ChatGPT')
    sys.exit(0)
_ = sys.stdin.read()
print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'done'}}), flush=True)
sys.exit(1)
""",
            )
            env = self._base_env(tdir, UNATTENDED_AGENT_BIN_CODEX=str(fake_codex))

            # 1) Start daemon #1, save rich routes, overrides, guardrails, and UI viewport preferences
            ready1 = tdir / 'ready1.json'
            proc1, port1, _, _, post_h1 = _start_bridge_server(self.bridge_bin, self.doc, ready1, env)
            try:
                c_cfg, _, _ = _http_req(
                    port1,
                    'POST',
                    '/api/config',
                    post_h1,
                    {
                        'preset': 'semi_wrapup',
                        'maxConcurrency': 4,
                        'scheduleMode': 'rolling',
                        'maxAutoCheckpoints': 5,
                        'maxWrapupRounds': 3,
                        'maxRepairsPerRound': 8,
                        'maxWallHours': 12,
                        'implTimeoutSec': 6000,
                        'reviewTimeoutSec': 3000,
                        'swimView': 'cards',
                        'handoffView': {'scope': 'all', 'from': None, 'to': None},
                        'batchOpenMap': {'0': True, '1': False},
                        'roleRoutes': {
                            'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                            'review': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'medium'},
                            'bug': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'low'},
                            'batch': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                        },
                        'taskOverrides': {
                            'M1-T1': {'review': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'}},
                        },
                    },
                )
                self.assertEqual(c_cfg, 200)
            finally:
                _stop_bridge_server(proc1, port1, post_h1)

            # 2) Simulate an in-flight `running` review run + active `console-autopilot.json` + `review-digests/`
            #    left behind by an abrupt crash, AND run `refresh_runtime` + `maintain_docs.build` on main checkout!
            self._seed_run_record('run-200-M1-T1-review-live', 'M1-T1', 'review', 'running', 'in-flight review', 200, wt1)
            digest_dir = self.doc / '_run/local/review-digests'
            digest_dir.mkdir(parents=True, exist_ok=True)
            (digest_dir / 'M1-T1-review-round-1.md').write_text('# Digest preserved\n', encoding='utf-8')
            hc.write_json(
                self.doc / '_run/local/console-autopilot.json',
                {
                    'schemaVersion': 2,
                    'wasActive': True,
                    'batchIndex': 0,
                    'pauseOnBatchComplete': True,
                    'completedCheckpoints': 1,
                    'reworkCounts': {'M1-T1': 1},
                    'wrapupRounds': {'CP-1': 1},
                },
            )

            # Run `refresh_runtime` (without mock PR on uncreated M1-T2 -> previously caused `LOCAL_HEAD_MISSING`!) + `build`
            head_t1 = subprocess.run(['git', '-C', str(wt1), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
            workflow_state.refresh_runtime(
                self.doc,
                'mid-restart-refresh',
                query=lambda b: {
                    'number': 101, 'state': 'OPEN', 'headRefOid': head_t1, 'headRefName': 'task/M1-T1',
                    'baseRefName': 'main', 'mergeCommit': None, 'mergeQueueEntry': None,
                    'url': 'https://github.com/owner/regression/pull/101',
                } if b.get('pr') == 101 else None,
            )
            with contextlib.redirect_stdout(io.StringIO()):
                maintain_docs.build(self.doc, delivery_mode='draft')

            self.assertTrue((digest_dir / 'M1-T1-review-round-1.md').is_file())

            # 3) Start daemon #2 on a brand-new port -> verify 100% zero state loss & `interrupted` transition!
            ready2 = tdir / 'ready2.json'
            proc2, port2, boot2, get_h2, post_h2 = _start_bridge_server(self.bridge_bin, self.doc, ready2, env)
            try:
                cfg2 = boot2['config']
                self.assertEqual(cfg2['preset'], 'semi_wrapup')
                self.assertEqual(cfg2['maxConcurrency'], 4)
                self.assertEqual(cfg2['scheduleMode'], 'rolling')
                self.assertEqual(cfg2['maxAutoCheckpoints'], 5)
                self.assertEqual(cfg2['maxWrapupRounds'], 3)
                self.assertEqual(cfg2['maxRepairsPerRound'], 8)
                self.assertEqual(cfg2['maxWallHours'], 12)
                self.assertEqual(cfg2['implTimeoutSec'], 6000)
                self.assertEqual(cfg2['reviewTimeoutSec'], 3000)
                self.assertEqual(cfg2['swimView'], 'cards')
                self.assertEqual(cfg2['handoffView']['scope'], 'all')
                self.assertEqual(cfg2['batchOpenMap'], {'0': True, '1': False})
                self.assertEqual(cfg2['roleRoutes']['review']['effort'], 'medium')
                self.assertEqual(cfg2['taskOverrides']['M1-T1']['review']['effort'], 'high')

                ap2 = boot2['autopilot']
                self.assertFalse(ap2['active'])
                self.assertEqual(ap2['completedCheckpoints'], 1)
                self.assertEqual(ap2['reworkCounts'].get('M1-T1'), 1)
                self.assertIn('桥接服务已重启', ap2.get('pausedReason') or '')

                # Leftover `running` run is now `interrupted` with preserved log
                int_run = next(r for r in boot2['runs'] if r['runId'] == 'run-200-M1-T1-review-live')
                self.assertEqual(int_run['phase'], 'interrupted')
                l_code, _, l_body = _http_req(port2, 'GET', '/api/runs/run-200-M1-T1-review-live/logs?offset=0', get_h2)
                self.assertEqual(l_code, 200)
                self.assertIn('in-flight review', l_body.get('text') or '')

                # `M1-T2` is NOT falsely blocked by `LOCAL_HEAD_MISSING` after main-checkout `refresh-runtime`
                snap_rt = boot2['snapshot']['runtime']['tasks']
                self.assertNotEqual(snap_rt['M1-T2'].get('githubState'), 'unknown', snap_rt['M1-T2'])
                self.assertEqual(boot2['snapshot']['manualIntents']['M1-T1'], 'review')
                self.assertEqual(boot2['snapshot']['manualIntents']['M1-T2'], 'doing')

                # Clicking "Start Auto-Pilot" seamlessly resumes the `interrupted` review run!
                st_ap2, _, _ = _http_req(port2, 'POST', '/api/autopilot/start', post_h2, {})
                self.assertEqual(st_ap2, 200)
                deadline = time.time() + 15
                resumed_review = None
                while time.time() < deadline:
                    _, _, s_now = _http_req(port2, 'GET', '/api/state', get_h2)
                    cand = next(
                        (r for r in s_now['runs'] if r['taskId'] == 'M1-T1' and r['runId'] != 'run-200-M1-T1-review-live'),
                        None,
                    )
                    if cand and cand['phase'] not in ('preparing', 'running', 'verifying'):
                        resumed_review = cand
                        break
                    time.sleep(0.15)
                self.assertIsNotNone(resumed_review)
                self.assertEqual(resumed_review['role'], 'review')
            finally:
                _stop_bridge_server(proc2, port2, post_h2)

    def test_console_vm_interrupted_rendering_and_ui_prefs_bridge_sync(self):
        payload = routing.payload_for('M1-T1', 'M1-T2')
        payload['runtime']['tasks']['M1-T1'] = {
            'status': 'review',
            'githubState': 'PR_OPEN',
            'pr': 1,
            'dispatchable': False,
            'binding': {'worktree': 'D:/wt/m1-t1', 'branch': 'task/M1-T1', 'pr': 1},
        }
        vm_out = _eval_console_vm(
            payload,
            """
(function(){
  var posted = [];
  BRIDGE.connected = true;
  BRIDGE.shutdown = false;
  BRIDGE.csrf = "tok-394";
  BRIDGE.config = {
    preset: "semi_merge",
    maxConcurrency: 4,
    scheduleMode: "rolling",
    swimView: "cards",
    handoffView: {scope: "all", from: null, to: null},
    batchOpenMap: {"0": true, "1": false},
    roleRoutes: {
      impl: {agent: "codex", model: "gpt-6.2-astra", effort: "high"},
      review: {agent: "codex", model: "gpt-6.2-astra", effort: "high"}
    },
    taskOverrides: {}
  };
  BRIDGE.discovery = {
    agents: [
      {
        id: "codex", displayName: "Codex", installed: true, authenticated: true,
        defaultModel: "gpt-6.2-astra",
        models: [{id: "gpt-6.2-astra", label: "gpt-6.2-astra", supportsEffort: true, effortLevels: ["high"]}],
        effortLevels: ["high"], defaultEffort: "high"
      }
    ]
  };
  BRIDGE.runs = [
    {runId: "r-int-1", taskId: "M1-T1", role: "review", adapter: "native", agent: "codex", model: "gpt-6.2-astra", effort: "high", phase: "interrupted", startedAt: 200, summaryLine: "桥接服务重启前运行中断"},
    {runId: "r-impl-0", taskId: "M1-T1", role: "impl", adapter: "native", agent: "codex", model: "gpt-6.2-astra", effort: "high", phase: "succeeded", startedAt: 100, summaryLine: "实施硬证据核验通过"}
  ];
  bridgeFetch = function(path, method, body, cb){
    if(path === "/api/config" && body){
      posted.push(body);
      if(cb) cb(null, Object.assign({}, BRIDGE.config, body));
      return;
    }
    if(cb) cb(null, {});
  };

  // Restore UI prefs onto empty localStorage (simulating new port Origin after daemon restart)
  syncLocalSchedulePrefsFromConfig(BRIDGE.config);
  var restoredLane = laneCount();
  var restoredMode = schedMode();
  var restoredSwimView = swimView();
  var restoredHandoffScope = handoffView().scope;
  var restoredBatchOpen = batchOpenMap();

  var html = handBody();

  // Clicking view controls persists UI prefs back to `/api/config`
  swimClick({target: {closest: function(s){ return s === '[data-act="swimview"]' ? {dataset: {view: "timeline"}} : null; }}});
  setBatchOpen("2", true);
  notifyBatchOpenChanged();

  return {
    restoredLane: restoredLane,
    restoredMode: restoredMode,
    restoredSwimView: restoredSwimView,
    restoredHandoffScope: restoredHandoffScope,
    restoredBatchOpen: restoredBatchOpen,
    html: html,
    posted: posted
  };
})()
""",
        )
        res = vm_out['result']
        self.assertEqual(res['restoredLane'], 4)
        self.assertEqual(res['restoredMode'], 'rolling')
        self.assertEqual(res['restoredSwimView'], 'cards')
        self.assertEqual(res['restoredHandoffScope'], 'all')
        self.assertEqual(res['restoredBatchOpen'], {'0': True, '1': False})
        self.assertIn('st st-halted st-failed', res['html'])
        self.assertIn('>已中断</button>', res['html'])
        self.assertIn('⚡ 重启中断', res['html'])
        self.assertIn('trail-step err', res['html'])
        self.assertGreaterEqual(len(res['posted']), 2)
        self.assertEqual(res['posted'][0]['swimView'], 'timeline')
        self.assertTrue(res['posted'][-1]['batchOpenMap']['2'])


if __name__ == '__main__':
    unittest.main()
