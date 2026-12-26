#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.9.3 回归套件：
1) 版本契约与中英双语文档/历史记录配对核验（`3.9.3`）；
2) `ConsoleConfig` 默认单任务超时提升至 `5400s` (90m) / `2400s` (40m)、`/api/config` 与 `/api/autopilot/start` 护栏超时持久化，以及 Codex 在 `WorkspaceWrite` 下改用 `--dangerously-bypass-approvals-and-sandbox`（解除 Windows 受限令牌沙箱对 `gh` keyring 与 `.git/worktrees/` 的拦截）而在 `ReadOnly` 下继续保持 `--sandbox read-only`；
3) 前端 `reader.css`（`.doc pre.run-log,pre.run-log` 深色高对比度选择器权重、`.htask .htt` `min-width:220px` 防挤压、`.st-halted::before` `animation:none`）与 `console.js`（在线状态胶囊联动 `已超时` / `已中断` / `待接管` 并保留续做/审查按钮、6 项护栏弹窗编辑保存单任务超时）完整 VM 回归断言。
"""
import json
from pathlib import Path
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


class Release393FieldFixesTests(RealGitConsoleFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_9_3.py', install_project.TESTS)

        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        zh_skill = (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig')
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('version: "3.11.3"', zh_skill)
        self.assertIn('### 3.9.3（2026-12-08）', zh_hist)
        self.assertIn('--dangerously-bypass-approvals-and-sandbox', zh_hist)
        self.assertIn('5400s', zh_hist)
        self.assertIn('2400s', zh_hist)

        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            en_skill = (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig')
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('version: "3.11.3"', en_skill)
            self.assertIn('### 3.9.3 (2026-12-08)', en_hist)
            self.assertIn('--dangerously-bypass-approvals-and-sandbox', en_hist)

        vault_zh = repo_root / 'obsidian-vault/SKILL.md'
        if vault_zh.is_file():
            self.assertIn('version: "3.11.3"', vault_zh.read_text(encoding='utf-8-sig'))
        vault_en = repo_root / '_install/claude/obsidian-vault/SKILL.md'
        if vault_en.is_file():
            self.assertIn('version: "3.11.3"', vault_en.read_text(encoding='utf-8-sig'))

    def test_default_timeouts_guardrail_persistence_and_codex_write_bypass_sandbox(self):
        with tempfile.TemporaryDirectory(prefix='ur-v393-srv-') as tmp:
            tdir = Path(tmp).resolve()
            bin_dir = tdir / 'bins'
            bin_dir.mkdir(parents=True, exist_ok=True)
            args_log = tdir / 'codex_invocations.jsonl'

            fake_codex = _write_cross_platform_cli(
                bin_dir,
                'codex',
                """
import json, pathlib, sys
args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if '--help' in args or '-h' in args:
    print('codex exec --dangerously-bypass-approvals-and-sandbox --sandbox')
    sys.exit(0)
_ = sys.stdin.read()
log_p = pathlib.Path(%r)
with log_p.open('a', encoding='utf-8') as fh:
    fh.write(json.dumps(args) + '\\n')
print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'bug analysis done'}}), flush=True)
sys.exit(0)
""" % str(args_log),
            )

            env = self._base_env(
                tdir,
                UNATTENDED_AGENT_BIN_CODEX=str(fake_codex),
            )
            ready = tdir / 'ready.json'
            proc, port, boot, get_h, post_h = _start_bridge_server(self.bridge_bin, self.doc, ready, env)
            try:
                self.assertEqual(boot['version'], '3.11.3')
                st_code, _, state0 = _http_req(port, 'GET', '/api/state', get_h)
                self.assertEqual(st_code, 200, state0)
                cfg0 = state0['config']
                self.assertEqual(cfg0['implTimeoutSec'], 5400)
                self.assertEqual(cfg0['reviewTimeoutSec'], 2400)
                self.assertEqual(cfg0['stallTimeoutSec'], 480)

                # 1) Persist custom per-task timeouts via `/api/config`
                c_st, _, cfg1 = _http_req(
                    port,
                    'POST',
                    '/api/config',
                    post_h,
                    {'implTimeoutSec': 7200, 'reviewTimeoutSec': 3000},
                )
                self.assertEqual(c_st, 200, cfg1)
                self.assertEqual(cfg1['implTimeoutSec'], 7200)
                self.assertEqual(cfg1['reviewTimeoutSec'], 3000)
                disk_cfg = json.loads((self.doc / '_run/local/console-config.json').read_text(encoding='utf-8'))
                self.assertEqual(disk_cfg['implTimeoutSec'], 7200)
                self.assertEqual(disk_cfg['reviewTimeoutSec'], 3000)

                # 2) Also verify `AutopilotStartReq` syncs `implTimeoutSec` and `reviewTimeoutSec`
                _http_req(
                    port,
                    'POST',
                    '/api/config',
                    post_h,
                    {
                        'roleRoutes': {
                            'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                            'review': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                        }
                    },
                )
                ap_st, _, _ = _http_req(
                    port,
                    'POST',
                    '/api/autopilot/start',
                    post_h,
                    {'maxConcurrency': 1, 'implTimeoutSec': 6000, 'reviewTimeoutSec': 2700},
                )
                self.assertEqual(ap_st, 200)
                _http_req(port, 'POST', '/api/autopilot/stop', post_h, {})
                _, _, state_ap = _http_req(port, 'GET', '/api/state', get_h)
                self.assertEqual(state_ap['config']['implTimeoutSec'], 6000)
                self.assertEqual(state_ap['config']['reviewTimeoutSec'], 2700)

                # Wait for any autopilot-triggered run to settle before explicit dispatch
                deadline_ap = time.time() + 10
                while time.time() < deadline_ap:
                    _, _, s_chk = _http_req(port, 'GET', '/api/state', get_h)
                    if not any(r['phase'] in ('preparing', 'running', 'verifying') for r in s_chk.get('runs', [])):
                        break
                    time.sleep(0.1)

                # 3) Dispatch codex under default `WorkspaceWrite` -> must pass `--dangerously-bypass-approvals-and-sandbox`
                d_st, _, run_w = _http_req(
                    port,
                    'POST',
                    '/api/dispatch',
                    post_h,
                    {'taskId': 'M1-T1', 'role': 'bug', 'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                )
                self.assertIn(d_st, (200, 201), run_w)
                self.assertIn('--dangerously-bypass-approvals-and-sandbox', run_w['commandPreview'])
                self.assertNotIn('workspace-write', run_w['commandPreview'])

                deadline = time.time() + 15
                while time.time() < deadline:
                    _, _, s_now = _http_req(port, 'GET', '/api/state', get_h)
                    rec_w = next((r for r in s_now['runs'] if r['runId'] == run_w['runId']), None)
                    if rec_w and rec_w['phase'] not in ('preparing', 'running', 'verifying'):
                        break
                    time.sleep(0.1)

                # 4) Switch `accessTier` to `read-only` -> codex must pass `--sandbox read-only`
                _http_req(port, 'POST', '/api/config', post_h, {'accessTier': 'read-only'})
                d_st2, _, run_r = _http_req(
                    port,
                    'POST',
                    '/api/dispatch',
                    post_h,
                    {'taskId': 'M1-T1', 'role': 'bug', 'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'low'},
                )
                self.assertIn(d_st2, (200, 201), run_r)
                self.assertIn('--sandbox', run_r['commandPreview'])
                self.assertIn('read-only', run_r['commandPreview'])
                self.assertNotIn('--dangerously-bypass-approvals-and-sandbox', run_r['commandPreview'])

                deadline2 = time.time() + 15
                while time.time() < deadline2:
                    _, _, s_now2 = _http_req(port, 'GET', '/api/state', get_h)
                    rec_r = next((r for r in s_now2['runs'] if r['runId'] == run_r['runId']), None)
                    if rec_r and rec_r['phase'] not in ('preparing', 'running', 'verifying'):
                        break
                    time.sleep(0.1)

                invocations = [
                    json.loads(ln)
                    for ln in args_log.read_text(encoding='utf-8').splitlines()
                    if ln.strip()
                ]
                self.assertGreaterEqual(len(invocations), 2)
                write_argv = invocations[-2]
                ro_argv = invocations[-1]
                self.assertIn('--dangerously-bypass-approvals-and-sandbox', write_argv)
                self.assertNotIn('workspace-write', write_argv)
                self.assertIn('read-only', ro_argv)
                self.assertNotIn('--dangerously-bypass-approvals-and-sandbox', ro_argv)
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_console_css_and_vm_online_pill_states_title_width_and_6_guardrail_timeouts(self):
        css = (SCRIPTS / 'reader.css').read_text(encoding='utf-8')
        self.assertIn('.doc pre.run-log,pre.run-log{', css)
        self.assertIn('background:#14181D;color:#E6EDF3;border:1px solid #2A313C', css)
        self.assertIn('.htask .htt{flex:1 1 260px;min-width:220px;', css)
        self.assertIn('.htask-acts{', css)
        self.assertIn('.htask .st.st-halted::before{', css)
        self.assertIn('animation:none', css)

        payload = routing.payload_for('M1-T1', 'M1-T2')
        payload['data']['tasks'][0]['title'] = '建立跨模块行情采集内核与断线重连契约'
        payload['data']['tasks'][1]['title'] = 'StyleKit 主题变量与实时监控面板骨架搭建'
        payload['runtime']['tasks']['M1-T1'] = {
            'status': 'review',
            'githubState': 'PR_OPEN',
            'pr': 1,
            'dispatchable': False,
            'binding': {'worktree': 'D:/wt/m1-t1', 'branch': 'task/M1-T1', 'pr': 1},
        }
        payload['runtime']['tasks']['M1-T2'] = {
            'status': 'doing',
            'githubState': 'BRANCH_ONLY',
            'dispatchable': False,
            'binding': {'worktree': 'D:/wt/m1-t2', 'branch': 'task/M1-T2'},
        }

        vm_out = _eval_console_vm(
            payload,
            """
(function(){
  // 1) Offline mode preserves classic `.st` pills
  BRIDGE.connected = false;
  var offlineHtml = handBody();

  // 2) Online mode links `.st` pill text & class to latest run terminal phase while keeping dispatch buttons enabled
  var postedConfigs = [];
  BRIDGE.connected = true;
  BRIDGE.shutdown = false;
  BRIDGE.csrf = "tok-393";
  BRIDGE.config = {
    preset: "semi_merge",
    maxConcurrency: 2,
    scheduleMode: "checkpoint_first",
    autoReview: true,
    autoMerge: false,
    autoWrapup: "off",
    autoContinue: false,
    pauseOnBatchComplete: false,
    maxAutoCheckpoints: 3,
    maxWrapupRounds: 2,
    maxRepairsPerRound: 6,
    maxWallHours: 6,
    implTimeoutSec: 5400,
    reviewTimeoutSec: 2400,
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
  bridgeFetch = function(path, method, body, cb){
    if(path === "/api/config" && body){
      postedConfigs.push(body);
      if(cb) cb(null, Object.assign({}, BRIDGE.config, body));
      return;
    }
    if(cb) cb(null, {});
  };

  // Case A: M1-T1 review `needs_attention` (`待接管`), M1-T2 impl `timed_out` (`已超时`)
  BRIDGE.runs = [
    {runId: "r-t1-attn", taskId: "M1-T1", role: "review", agent: "codex", model: "gpt-6.2-astra", effort: "high", phase: "needs_attention", summaryLine: "CODE_REVIEW_RECORD_MISSING"},
    {runId: "r-t2-to", taskId: "M1-T2", role: "impl", agent: "codex", model: "gpt-6.2-astra", effort: "high", phase: "timed_out", summaryLine: "timed out"}
  ];
  var htmlHalted = handBody();

  // Case B: M1-T1 `running`, M1-T2 `failed` (`已中断`)
  BRIDGE.runs = [
    {runId: "r-t1-run", taskId: "M1-T1", role: "review", agent: "codex", model: "gpt-6.2-astra", effort: "high", phase: "running", summaryLine: "running"},
    {runId: "r-t2-fail", taskId: "M1-T2", role: "impl", agent: "codex", model: "gpt-6.2-astra", effort: "high", phase: "failed", summaryLine: "failed"}
  ];
  var htmlLiveAndFailed = handBody();

  // 3) Guardrail modal exposes 90m / 40m defaults and persists custom timeouts in seconds
  openGuardrailModal("edit");
  var modalHtml = renderBridgeGuardrailModal();
  bridgeChange({target: {dataset: {gfield: "implTimeoutMin"}, value: "120"}});
  bridgeChange({target: {dataset: {gfield: "reviewTimeoutMin"}, value: "50"}});
  bridgeClick({target: {closest: function(sel){ return sel === "[data-act]" ? {dataset: {act: "b-guardrail-confirm"}} : null; }}});

  return {
    offlineHtml: offlineHtml,
    htmlHalted: htmlHalted,
    htmlLiveAndFailed: htmlLiveAndFailed,
    modalHtml: modalHtml,
    postedConfigs: postedConfigs
  };
})()
""",
        )
        res = vm_out['result']

        # Offline keeps standard pills
        self.assertIn('class="st" data-act="st"', res['offlineHtml'])

        # Halted online states show exact stopped labels & classes while preserving title tooltip, `.htask-acts`, and resume/review buttons
        self.assertIn('st st-halted st-attn', res['htmlHalted'])
        self.assertIn('>待接管</button>', res['htmlHalted'])
        self.assertIn('st st-halted st-timeout', res['htmlHalted'])
        self.assertIn('>已超时</button>', res['htmlHalted'])
        self.assertIn('class="htt" title="建立跨模块行情采集内核与断线重连契约">建立跨模块行情采集内核与断线重连契约</span>', res['htmlHalted'])
        self.assertIn('<div class="htask-acts">', res['htmlHalted'])
        self.assertIn('data-act="b-dispatch" data-role="review" data-task="M1-T1"', res['htmlHalted'])
        self.assertIn('data-act="b-dispatch" data-role="resume" data-task="M1-T2"', res['htmlHalted'])
        self.assertIn('data-kind="resume" data-task="M1-T2"', res['htmlHalted'])

        # Live vs Failed online states
        self.assertIn('st is-live', res['htmlLiveAndFailed'])
        self.assertIn('st st-halted st-failed', res['htmlLiveAndFailed'])
        self.assertIn('>已中断</button>', res['htmlLiveAndFailed'])

        # Guardrail modal defaults (90m / 40m) and saved seconds (120m -> 7200s, 50m -> 3000s)
        self.assertIn('data-gfield="implTimeoutMin" value="90"', res['modalHtml'])
        self.assertIn('data-gfield="reviewTimeoutMin" value="40"', res['modalHtml'])
        self.assertEqual(len(res['postedConfigs']), 1)
        self.assertEqual(res['postedConfigs'][0]['implTimeoutSec'], 7200)
        self.assertEqual(res['postedConfigs'][0]['reviewTimeoutSec'], 3000)


if __name__ == '__main__':
    unittest.main()
