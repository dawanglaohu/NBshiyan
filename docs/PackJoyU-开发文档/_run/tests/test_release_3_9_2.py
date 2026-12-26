#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.9.2 回归套件：
1) 版本契约与「当前宿主内置子代理选模铁律」双语文档对齐（禁止未经用户确认默认传 `model: "inherit"` 继承主会话模型）；
2) CLI 可执行文件存在即 `installed=true`（`--version` 失败不误判未装、不跳过 `agy models`）及耗时 `> 4s` 的 `qwen --version` (`0.0.10 < 0.16.0`) 准确产出 `version_too_old` 与升级命令；
3) 瞬时超时退化缓存标记 `degradedTimeout` 超过 30 秒自动失效重探，绝不固化 6 小时温热缓存；
4) 调度层 `AGENT_VERSION_TOO_OLD` 诊断与讨论房 `plan_discussion_room` `availableAgents` 保留版本过低/未登录状态并仅推荐已就绪 Agent；
5) 前端 `console.js` 顶栏角色选择器、单任务路由覆写器、讨论房角色选模面板三处下拉框与诊断条统一渲染 `(版本过低)` 及升级命令。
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
import stage_collab


class Release392DiscoveryAndModelRuleTests(RealGitConsoleFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def test_version_contract_and_host_builtin_subagent_model_selection_rule(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_9_2.py', install_project.TESTS)

        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        zh_skill = (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig')
        zh_stages = (skill_root / 'references/stages.md').read_text(encoding='utf-8')
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')

        self.assertIn('version: "3.11.3"', zh_skill)
        for token in ('invoke_subagent', 'Agent', 'inherit', '继承主会话模型', '列出当前宿主可选模型'):
            self.assertIn(token, zh_skill)
            self.assertIn(token, zh_stages)
        self.assertIn('### 3.9.2（2026-12-08）', zh_hist)

        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            en_skill = (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig')
            en_stages = (en_pkg / 'references/stages.md').read_text(encoding='utf-8')
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('version: "3.11.3"', en_skill)
            for token in ('invoke_subagent', 'Agent', 'inherit', 'without user confirmation'):
                self.assertIn(token, en_skill)
                self.assertIn(token, en_stages)
            self.assertIn('### 3.9.2 (2026-12-08)', en_hist)

        vault_zh = repo_root / 'obsidian-vault/SKILL.md'
        if vault_zh.is_file():
            self.assertIn('version: "3.11.3"', vault_zh.read_text(encoding='utf-8-sig'))
        vault_en = repo_root / '_install/claude/obsidian-vault/SKILL.md'
        if vault_en.is_file():
            self.assertIn('version: "3.11.3"', vault_en.read_text(encoding='utf-8-sig'))

    def test_doctor_keeps_installed_true_on_version_failure_and_handles_slow_qwen_version_too_old(self):
        with tempfile.TemporaryDirectory(prefix='ur-v392-doc-') as tmp:
            tdir = Path(tmp).resolve()
            bin_dir = tdir / 'bins'
            bin_dir.mkdir(parents=True, exist_ok=True)

            # 1) Fake `agy`: `--version` exits 1 (simulating transient version failure), `models` returns real models
            fake_agy = _write_cross_platform_cli(
                bin_dir,
                'agy',
                """
import sys
args = sys.argv[1:]
if '--version' in args:
    sys.exit(1)
if args and args[0] == 'models':
    sys.stdout.write('gemini-4-neon-low\\ngemini-4-neon-high\\nclaude-sonnet-5-5-medium\\nclaude-sonnet-5-5-high\\n')
    sys.exit(0)
sys.exit(1)
""",
            )

            # 2) Fake `qwen`: `--version` takes 4.4s (> legacy 4s timeout, <= new 8s timeout) and prints 0.0.10 (< 0.16.0)
            fake_qwen = _write_cross_platform_cli(
                bin_dir,
                'qwen',
                """
import sys, time
args = sys.argv[1:]
if '--version' in args:
    time.sleep(4.4)
    sys.stdout.write('0.0.10\\n')
    sys.exit(0)
sys.exit(1)
""",
            )

            env = self._base_env(
                tdir,
                PYTHONDONTWRITEBYTECODE='1',
                UNATTENDED_OPEN_BIN=str(self.open_bin),
                UNATTENDED_AGENT_BIN_ANTIGRAVITY=str(fake_agy),
                UNATTENDED_AGENT_BIN_QWEN_CODE=str(fake_qwen),
            )
            proc = subprocess.run(
                [sys.executable, '-B', str(SCRIPTS / 'bridge.py'), str(self.doc), 'doctor', '--refresh'],
                capture_output=True,
                text=True,
                encoding='utf-8',
                env=env,
                timeout=60,
                check=True,
            )
            report = json.loads(proc.stdout)
            by_id = {a['id']: a for a in report['agents']}

            agy = by_id['antigravity']
            self.assertTrue(agy['installed'], agy)
            self.assertTrue(agy['authenticated'], agy)
            self.assertEqual(agy['catalogSource'], 'agy_models')
            self.assertEqual([m['id'] for m in agy['models']], ['gemini-4-neon', 'claude-sonnet-5-5'])

            qwen = by_id['qwen-code']
            self.assertTrue(qwen['installed'], qwen)
            self.assertFalse(qwen['authenticated'], qwen)
            self.assertEqual(qwen['version'], '0.0.10')
            self.assertEqual(qwen['catalogSource'], 'version_too_old')
            self.assertEqual(qwen['loginHint'], 'npm i -g @qwen-code/qwen-code@latest')
            self.assertIn('0.0.10', qwen.get('note') or '')
            self.assertIn('0.16.0', qwen.get('note') or '')
            self.assertIn('npm i -g @qwen-code/qwen-code@latest', qwen.get('note') or '')

    def test_degraded_timeout_cache_expires_after_30s_and_never_freezes_six_hours(self):
        with tempfile.TemporaryDirectory(prefix='ur-v392-deg-') as tmp:
            tdir = Path(tmp).resolve()
            bin_dir = tdir / 'bins'
            bin_dir.mkdir(parents=True, exist_ok=True)

            fake_agy = _write_cross_platform_cli(
                bin_dir,
                'agy',
                """
import sys
args = sys.argv[1:]
if '--version' in args:
    sys.stdout.write('1.5.22\\n')
    sys.exit(0)
if args and args[0] == 'models':
    sys.stdout.write('gemini-4-neon-low\\ngemini-4-neon-high\\n')
    sys.exit(0)
sys.exit(1)
""",
            )

            env = self._base_env(
                tdir,
                PYTHONDONTWRITEBYTECODE='1',
                UNATTENDED_OPEN_BIN=str(self.open_bin),
                UNATTENDED_AGENT_BIN_ANTIGRAVITY=str(fake_agy),
            )
            cache_dir = Path(env['UNATTENDED_BRIDGE_CACHE_DIR'])

            # Seed a clean catalog first to capture the exact `inputStamp`
            subprocess.run(
                [sys.executable, '-B', str(SCRIPTS / 'bridge.py'), str(self.doc), 'doctor', '--refresh'],
                capture_output=True, text=True, encoding='utf-8', env=env, timeout=60, check=True,
            )
            cat_file = cache_dir / 'model-catalog-v1.json'
            persisted = json.loads(cat_file.read_text(encoding='utf-8'))
            self.assertFalse(persisted.get('degradedTimeout'), persisted)

            # Simulate a degraded timeout snapshot saved 45 seconds ago (well inside 10m fresh / 6h warm window)
            for ag in persisted['report']['agents']:
                if ag['id'] == 'antigravity':
                    ag['authenticated'] = False
                    ag['models'] = []
                    ag['catalogSource'] = 'static_seed'
            persisted['degradedTimeout'] = True
            persisted['savedAt'] = int(time.time()) - 45
            cat_file.write_text(json.dumps(persisted), encoding='utf-8')

            # Non-forced `doctor` must NOT return the 45s-old degraded empty cache; it must re-probe live and clear `degradedTimeout`!
            proc2 = subprocess.run(
                [sys.executable, '-B', str(SCRIPTS / 'bridge.py'), str(self.doc), 'doctor'],
                capture_output=True, text=True, encoding='utf-8', env=env, timeout=60, check=True,
            )
            rep2 = json.loads(proc2.stdout)
            agy2 = next(a for a in rep2['agents'] if a['id'] == 'antigravity')
            self.assertTrue(agy2['authenticated'], agy2)
            self.assertEqual([m['id'] for m in agy2['models']], ['gemini-4-neon'])
            persisted2 = json.loads(cat_file.read_text(encoding='utf-8'))
            self.assertFalse(persisted2.get('degradedTimeout'), persisted2)

    def test_scheduler_and_room_reject_version_too_old_with_explicit_diagnostic(self):
        with tempfile.TemporaryDirectory(prefix='ur-v392-srv-') as tmp:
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
    print('codex-cli 0.118.0')
    sys.exit(0)
if args[:3] == ['debug', 'models', '--bundled']:
    print(json.dumps([{'id': 'gpt-5.4-codex', 'displayName': 'GPT-5.4 Codex', 'visibility': 'list'}]))
    sys.exit(0)
if args[:2] == ['login', 'status']:
    sys.exit(0)
sys.exit(0)
""",
            )
            fake_qwen = _write_cross_platform_cli(
                bin_dir,
                'qwen',
                """
import sys
if '--version' in sys.argv[1:]:
    print('0.0.10')
    sys.exit(0)
sys.exit(1)
""",
            )

            env = self._base_env(
                tdir,
                OPENAI_API_KEY='sk-test',
                UNATTENDED_OPEN_BIN=str(self.open_bin),
                UNATTENDED_AGENT_BIN_CODEX=str(fake_codex),
                UNATTENDED_AGENT_BIN_QWEN_CODE=str(fake_qwen),
            )
            fake_home = Path(env['HOME'])
            (fake_home / '.codex').mkdir(parents=True, exist_ok=True)
            (fake_home / '.codex/auth.json').write_text('{"OPENAI_API_KEY":"sk-test"}', encoding='utf-8')

            # Verify `plan_discussion_room` retains `qwen-code` (`version_too_old`) in `availableAgents` while recommending `codex`
            old_environ = os.environ.copy()
            try:
                os.environ.clear()
                os.environ.update(env)
                draft = stage_collab.plan_discussion_room(self.doc, 'S2', questions=['Q1: 选模状态透传测试'])
            finally:
                os.environ.clear()
                os.environ.update(old_environ)

            avail_by_id = {a['id']: a for a in draft['availableAgents']}
            self.assertIn('codex', avail_by_id)
            self.assertIn('qwen-code', avail_by_id)
            self.assertEqual(avail_by_id['qwen-code']['catalogSource'], 'version_too_old')
            self.assertIn('npm i -g @qwen-code/qwen-code@latest', avail_by_id['qwen-code']['loginHint'])
            for role_id, rec_rt in draft['recommendedRoles'].items():
                self.assertEqual(rec_rt['agent'], 'codex', role_id)

            # Verify online `POST /api/dispatch` returns `AGENT_VERSION_TOO_OLD` instead of `AGENT_UNAUTHENTICATED`
            ready_file = tdir / 'ready.json'
            proc, port, _, _, post_h = _start_bridge_server(self.bin_path, self.doc, ready_file, env)
            try:
                hdrs = dict(post_h, **{'Content-Type': 'application/json'})
                code, _, err_body = _http_req(
                    port,
                    'POST',
                    '/api/dispatch',
                    headers=hdrs,
                    body={'taskId': 'M1-T1', 'role': 'impl', 'agent': 'qwen-code', 'model': 'default'},
                )
                self.assertEqual(code, 400, err_body)
                detail = json.dumps(err_body, ensure_ascii=False)
                self.assertIn('AGENT_VERSION_TOO_OLD', detail)
                self.assertNotIn('AGENT_UNAUTHENTICATED', detail)
                self.assertIn('npm i -g @qwen-code/qwen-code@latest', detail)
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_console_js_renders_version_too_old_across_all_three_surfaces(self):
        payload = routing.payload_for('M1-T1', 'M1-T2')

        out = _eval_console_vm(
            payload,
            """
(() => {
  const discovery = {
    platform: 'windows',
    checkedAt: 1700000000,
    orca: {installed: false, running: false, installedAgents: []},
    agents: [
      {
        id: 'antigravity',
        displayName: 'Google Antigravity',
        installed: true,
        authenticated: true,
        version: '1.5.22',
        loginHint: 'agy auth login',
        note: null,
        defaultModel: 'gemini-4-neon',
        defaultEffort: 'high',
        effortLevels: ['low', 'medium', 'high', 'xhigh'],
        catalogSource: 'agy_models',
        models: [
          {id: 'gemini-4-neon', label: 'Gemini 4 Neon', supportsEffort: true, effortLevels: ['low', 'high'], defaultEffort: 'high', custom: false}
        ]
      },
      {
        id: 'devin',
        displayName: 'Devin CLI',
        installed: true,
        authenticated: false,
        version: '3000.14.30821',
        loginHint: 'devin auth login',
        note: 'Devin CLI 尚未登录（请执行 devin auth login）',
        defaultModel: null,
        defaultEffort: 'high',
        effortLevels: ['low', 'medium', 'high'],
        catalogSource: 'none',
        models: []
      },
      {
        id: 'qwen-code',
        displayName: 'Qwen Code',
        installed: true,
        authenticated: false,
        version: '0.0.10',
        loginHint: 'npm i -g @qwen-code/qwen-code@latest',
        note: '检测到版本 0.0.10 低于最低 ACP 版本要求 0.16.0；请执行 npm i -g @qwen-code/qwen-code@latest 升级后点刷新模型',
        defaultModel: null,
        defaultEffort: 'high',
        effortLevels: ['low', 'medium', 'high'],
        catalogSource: 'version_too_old',
        models: []
      }
    ]
  };

  BRIDGE.connected = true;
  BRIDGE.shutdown = false;
  BRIDGE.csrf = 'tok';
  BRIDGE.discovery = discovery;
  BRIDGE.config = {
    preset: 'semi_merge',
    maxConcurrency: 2,
    maxReworkRounds: 1,
    roleRoutes: {
      impl: {agent: 'qwen-code', model: '', effort: 'high'},
      review: {agent: 'antigravity', model: 'gemini-4-neon', effort: 'high'},
      bug: {agent: 'antigravity', model: 'gemini-4-neon', effort: 'high'},
      batch: {agent: 'antigravity', model: 'gemini-4-neon', effort: 'high'}
    },
    taskOverrides: {}
  };

  // Surface 1: Top-bar role selector & task dispatch button tooltip
  const roleImplHtml = renderRoleSelector('impl', '实施');
  const taskBtnsHtml = renderTaskDispatchBtns('M1-T1', 'todo', {allowed: true, reasons: []}, false, null);

  // Surface 2: Per-task `.route-editor` override box (initial render + dynamic `bridgeChange` switch to `qwen-code`)
  BRIDGE.editTask = 'M1-T1';
  BRIDGE.editRole = 'review';
  BRIDGE.editDraft = {taskId: 'M1-T1', role: 'review', agent: 'qwen-code', model: '', effort: ''};
  const taskExtraQwenHtml = renderTaskExtras('M1-T1', 'todo');

  // Also test dynamic DOM update inside `bridgeChange` when user switches `[data-tov="agent"]` from `antigravity` -> `qwen-code`
  const fakeModelSel = {innerHTML: '', value: ''};
  const fakeEffortSel = {innerHTML: '', value: '', disabled: false, title: ''};
  const fakeDiagBox = {innerHTML: ''};
  const fakeEditor = {
    querySelector: sel => {
      if (sel === '[data-tov="model"]') return fakeModelSel;
      if (sel === '[data-tov="effort"]') return fakeEffortSel;
      if (sel === '.tov-diag') return fakeDiagBox;
      if (sel === '[data-tov="role"]') return {value: 'review'};
      return null;
    }
  };
  bridgeChange({
    target: {
      value: 'qwen-code',
      dataset: {tov: 'agent'},
      closest: () => fakeEditor
    }
  });

  // Surface 3: Discussion room role selector panel (`renderBridgeRoomPanel`)
  BRIDGE.roomOpen = true;
  BRIDGE.roomStage = 'S2';
  BRIDGE.roomDraft = {
    roomId: 'S2-room-test',
    stage: 'S2',
    roles: [
      {id: 'arch', title: '架构基线'},
      {id: 'critic', title: '红队挑刺'}
    ],
    questions: [{id: 'Q1', title: '测试争点'}],
    recommendedRoles: {
      arch: {agent: 'antigravity', model: 'gemini-4-neon', effort: 'high'},
      critic: {agent: 'antigravity', model: 'gemini-4-neon', effort: 'high'}
    },
    availableAgents: [discovery.agents[0]],
    limits: {rounds: 3},
    budgetEstimate: {maxTotalTurns: 6, maxOutputCharsPerTurn: 1200}
  };
  BRIDGE.roomSelections = {
    arch: {agent: 'antigravity', model: 'gemini-4-neon', effort: 'high'},
    critic: {agent: 'qwen-code', model: '', effort: ''}
  };
  const roomPanelHtml = renderBridgeRoomPanel();

  return {
    roleImplHtml,
    taskBtnsHtml,
    taskExtraQwenHtml,
    dynamicTovDiagHtml: fakeDiagBox.innerHTML,
    roomPanelHtml
  };
})()
""",
        )['result']

        for surface_name, html in (
            ('top_role_selector', out['roleImplHtml']),
            ('task_route_override', out['taskExtraQwenHtml']),
            ('discussion_room_panel', out['roomPanelHtml']),
        ):
            self.assertIn('Google Antigravity ✓', html, surface_name)
            self.assertIn('Devin CLI (未登录)', html, surface_name)
            self.assertIn('Qwen Code (版本过低)', html, surface_name)
            self.assertNotIn('Qwen Code (未登录)', html, surface_name)
            self.assertIn('⚠️ 版本过低：', html, surface_name)
            self.assertIn('0.0.10', html, surface_name)
            self.assertIn('0.16.0', html, surface_name)
            self.assertIn('npm i -g @qwen-code/qwen-code@latest', html, surface_name)

        self.assertIn('⚠️ 版本过低：', out['dynamicTovDiagHtml'])
        self.assertIn('npm i -g @qwen-code/qwen-code@latest', out['dynamicTovDiagHtml'])
        self.assertIn('版本过低', out['taskBtnsHtml'])
        self.assertRegex(out['roomPanelHtml'], r'data-act="b-roomconfirmstart"[^>]*\bdisabled\b')


if __name__ == '__main__':
    unittest.main()
