#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.8.1 综合回归套件（全覆盖硬断言）：
1) 版本契约与双语手册同步：`hc.VERSION == '3.8.1'` 且双语 `handoff-manual.md` / `stages.md` 同步 7 款 Agent、ACP 与刷新模型说明；
2) 七款一等 Agent 多级模型与每模型思考档位发现、10min 缓存命中、`--refresh` 强制穿透、`inputStamp` 配置变更失效、单 CLI 偶发超时防缓存投毒、零临时目录残留；
3) 通用 ACP 通道（`agy acp` & `dsh --profile acp`）端到端派发、`AccessTier::ReadOnly` 拒绝写/执行权限、`interaction_*` 提问挂起子进程立即回收秒转 `needs_attention`（不干等 8 分钟）、以及 `/stop` 发送 `session/cancel` 清理孙进程树；
4) 前端真实 `reader.js` `esc()` 对 `dsh` 含双引号模型 ID `["magpie","auto/gpt-6.2-sol"]` 全链路 HTML 属性转义（`HTMLParser` 真 DOM 解析无截断）、单任务未保存草稿 `BRIDGE.editDraft` 防 SSE `discovery_updated` 冲刷、聚焦 `<select>` 延迟重绘與连点刷新防重入锁；
5) S1–S6 `stage_collab.py` 路由冒号/元组无损解析、双 ACP（`antigravity` + `dsh`）异构并发协同及 `stage_runner.rs` 拦截 `interaction_*` 防假绿；
6) 真实 Git 工作树下 ACP `review` 流式输出末尾编号 `rework` 围栏 → `extract_assistant_output` 提取 → `[reply-extract]` + `review-digests` → 自动衔接 `resume` → 第 2 轮 `pass` 闭环，以及残留非法旧档位优雅降级。
"""
import contextlib
from html.parser import HTMLParser
import http.client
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
from test_maintenance import fixture, hc, SCRIPTS, release_sources
from test_release_3_4 import RealGitConsoleFixture, _write_real_exe_shim
import bridge
import build_docs
import install_project
import maintain_docs
import stage_collab
import test_prompt_routing as routing


def _write_cross_platform_cli(dir_path, name, py_body):
    py_script = dir_path / (name + '_impl.py')
    py_script.write_bytes(py_body.encode('utf-8'))
    if os.name == 'nt':
        shim = dir_path / (name + '.cmd')
        shim.write_bytes(('@echo off\r\n"%s" -B "%s" %%*\r\n' % (sys.executable, str(py_script))).encode('utf-8'))
    else:
        shim = dir_path / name
        shim.write_bytes(('#!%s -B\n%s\n' % (sys.executable, py_body)).encode('utf-8'))
        os.chmod(shim, 0o755)
    return shim


def _http_req(port, method, path, headers=None, body=None, timeout=60):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        hdrs = {'Host': '127.0.0.1:%d' % port}
        if headers:
            hdrs.update(headers)
        payload = json.dumps(body).encode('utf-8') if isinstance(body, (dict, list)) else body
        conn.request(method, path, body=payload, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read().decode('utf-8', errors='replace')
        res_headers = {k.lower(): v for k, v in resp.getheaders()}
        try:
            parsed = json.loads(raw) if raw else {}
        except Exception:
            parsed = raw
        return resp.status, res_headers, parsed
    finally:
        conn.close()


def _pid_alive(pid):
    if pid <= 0:
        return False
    if os.name == 'nt':
        out = subprocess.run(
            ['tasklist', '/FI', 'PID eq %d' % pid, '/NH'],
            capture_output=True, text=True, errors='replace',
        ).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class _DomOptionAndAttrCollector(HTMLParser):
    """Real HTML5 attribute parser verifying uncorrupted `value` and `title` attributes."""

    def __init__(self):
        super().__init__()
        self.selects = []
        self._cur_select = None
        self._cur_option = None
        self.buttons = []
        self.divs = []

    def handle_starttag(self, tag, attrs):
        ad = dict(attrs)
        if tag == 'select':
            self._cur_select = {'attrs': ad, 'options': []}
            self.selects.append(self._cur_select)
        elif tag == 'option' and self._cur_select is not None:
            self._cur_option = {'attrs': ad, 'selected': 'selected' in ad, 'text': ''}
            self._cur_select['options'].append(self._cur_option)
        elif tag == 'button':
            self.buttons.append(ad)
        elif tag == 'div' or tag == 'span':
            self.divs.append(ad)

    def handle_data(self, data):
        if self._cur_option is not None:
            self._cur_option['text'] += data

    def handle_endtag(self, tag):
        if tag == 'option':
            self._cur_option = None
        elif tag == 'select':
            self._cur_select = None


def _parse_html_dom(html_str):
    p = _DomOptionAndAttrCollector()
    p.feed(html_str)
    return p


def _eval_console_vm(payload, js_body):
    html = build_docs.HTML
    # Execute the REAL production `esc` definition from `reader.js` embedded inside `build_docs.HTML`!
    esc_start = html.index('var esc = function(s){')
    esc_line = html[esc_start:html.index('\n', esc_start)]
    core = html[html.index('var HO = PR.handoff || {};'):html.index('C.metrics = function(){')]
    cons = html[html.index('function handBody(){'):html.index('C.html = function')]
    runner = """
const vm = require('vm');
const inp = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const fetchCalls = [];
const pendingResolvers = [];
const store = {};
const docListeners = {};
const fakeBox = {
  innerHTML: '',
  contains: el => !!(el && el._insideHandbox)
};
const fakeDoc = {
  activeElement: null,
  getElementById: id => id === 'handbox' ? fakeBox : null,
  addEventListener: (ev, fn) => { (docListeners[ev] = docListeners[ev] || []).push(fn); },
  emit: (ev, arg) => { (docListeners[ev] || []).forEach(fn => fn(arg || {})); }
};
const ctx = {
  C: {},
  D: inp.payload,
  DT: inp.payload.data,
  PR: inp.payload.pres,
  FETCH_CALLS: fetchCalls,
  PENDING_RESOLVERS: pendingResolvers,
  FAKE_DOC: fakeDoc,
  FAKE_BOX: fakeBox,
  STORE: store,
  document: fakeDoc,
  chipify: () => {},
  navBadge: () => {},
  textW: (s, px) => String(s || '').length * (px || 10) * 0.6,
  window: {MAINTENANCE: {pendingTasks: [], needsReview: []}},
  localStorage: {
    getItem: k => Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null,
    setItem: (k, v) => { store[k] = String(v); },
    removeItem: k => { delete store[k]; }
  },
  location: {protocol: 'http:', host: '127.0.0.1:19999', pathname: '/index.html'},
  DEFER_REFRESH_RESPONSE: false,
  LAST_ES: null,
  EventSource: function(url) {
    this.url = url;
    this.close = () => {};
    ctx.LAST_ES = this;
  },
  fetch: (url, opts) => {
    const parsedBody = opts && opts.body ? JSON.parse(opts.body) : null;
    fetchCalls.push({url, method: (opts && opts.method) || 'GET', body: parsedBody});
    if (url === '/api/bootstrap') {
      return Promise.resolve({
        ok: true, status: 200,
        json: () => Promise.resolve({
          csrfToken: 'tok',
          config: ctx.BRIDGE.config,
          discovery: ctx.BRIDGE.discovery,
          autopilot: {},
          runs: ctx.BRIDGE.runs || []
        })
      });
    }
    if (url === '/api/models/refresh') {
      if (ctx.DEFER_REFRESH_RESPONSE) {
        return new Promise(resolve => {
          pendingResolvers.push(() => resolve({ok: true, status: 200, json: () => Promise.resolve(ctx.BRIDGE.discovery)}));
        });
      }
      return Promise.resolve({ok: true, status: 200, json: () => Promise.resolve(ctx.BRIDGE.discovery)});
    }
    if (url === '/api/config') {
      return Promise.resolve({ok: true, status: 200, json: () => Promise.resolve(ctx.BRIDGE.config)});
    }
    return Promise.resolve({ok: true, status: 200, json: () => Promise.resolve({})});
  }
};
vm.createContext(ctx);
vm.runInContext(inp.escLine, ctx);
vm.runInContext(inp.core, ctx);
vm.runInContext(inp.cons, ctx);
const res = vm.runInContext(inp.expr, ctx);
Promise.resolve(res).then(val => {
  process.stdout.write(JSON.stringify({result: val, fetchCalls}));
});
"""
    proc = subprocess.run(
        ['node', '-e', runner],
        input=json.dumps({'payload': payload, 'escLine': esc_line, 'core': core, 'cons': cons, 'expr': js_body}),
        capture_output=True, text=True, encoding='utf-8', check=True,
    )
    return json.loads(proc.stdout)


class Release38ModelCatalogAndAcpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bin_path = bridge.ensure_bridge_binary()

    def test_version_is_3_8_1_and_registered_and_bilingual_manual_synced(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_8.py', install_project.TESTS)
        skill_root = release_sources()
        zh_manual = (skill_root / 'references/handoff-manual.md').read_text(encoding='utf-8')
        zh_stages = (skill_root / 'references/stages.md').read_text(encoding='utf-8')
        refresh_label = 'Refresh Models' if zh_manual.startswith('# Dispatch and landing') else '🔄 刷新模型'
        for kw in ('antigravity', 'dsh', 'ACP', refresh_label):
            self.assertIn(kw, zh_manual)
        for kw in ('antigravity', 'dsh', 'ACP'):
            self.assertIn(kw, zh_stages)

        en_pkg_manual = skill_root.parent / '_install/claude/unattended-run/references/handoff-manual.md'
        en_pkg_stages = skill_root.parent / '_install/claude/unattended-run/references/stages.md'
        if en_pkg_manual.is_file():
            en_m_txt = en_pkg_manual.read_text(encoding='utf-8')
            for kw in ('antigravity', 'dsh', 'ACP', 'Refresh Models'):
                self.assertIn(kw, en_m_txt)
        if en_pkg_stages.is_file():
            en_s_txt = en_pkg_stages.read_text(encoding='utf-8')
            for kw in ('antigravity', 'dsh', 'ACP'):
                self.assertIn(kw, en_s_txt)

        with tempfile.TemporaryDirectory(prefix='ur-38-ver-') as tmp:
            proj = Path(tmp) / 'proj'
            proj.mkdir()
            doc = fixture(proj)
            with contextlib.redirect_stdout(io.StringIO()):
                install_project.install(doc, root=proj)
            tv = hc.read_json(doc / '_run/tool-version.json')
            self.assertEqual(tv['version'], '3.11.3')
            self.assertTrue((doc / '_run/tests/test_release_3_8.py').is_file())
            installed_manual = (doc / '_run/handoff-manual.md').read_text(encoding='utf-8')
            self.assertIn('antigravity', installed_manual)
            self.assertIn('dsh', installed_manual)

    def test_all_seven_agents_catalog_discovery_cache_ttl_anti_poisoning_and_force_refresh(self):
        with tempfile.TemporaryDirectory(prefix='ur-38-cat-') as tmp:
            tdir = Path(tmp).resolve()
            fake_home = tdir / 'home'
            cache_dir = tdir / 'cache'
            bins_dir = tdir / 'bins'
            hits_dir = tdir / 'probe_hits'
            dsh_fail_flag = tdir / 'dsh_transient_fail.flag'
            fake_home.mkdir()
            cache_dir.mkdir()
            bins_dir.mkdir()
            hits_dir.mkdir()

            claude_dir = fake_home / '.claude'
            claude_dir.mkdir(parents=True)
            settings_file = claude_dir / 'settings.json'
            settings_file.write_text(
                json.dumps({'env': {'ANTHROPIC_AUTH_TOKEN': 'tok-1', 'ANTHROPIC_DEFAULT_SONNET_MODEL': 'gw-sonnet-custom'}}),
                encoding='utf-8',
            )

            common_hit = (
                'import json, os, sys, time\n'
                'HITS_DIR = %s\n'
                'def rec(agent, argv):\n'
                '    fn = os.path.join(HITS_DIR, "%%s-%%d-%%d.json" %% (agent, os.getpid(), int(time.time() * 1000000)))\n'
                '    with open(fn, "w", encoding="utf-8") as f:\n'
                '        json.dump({"agent": agent, "argv": argv, "agyNoUp": os.environ.get("AGY_CLI_DISABLE_AUTO_UPDATE")}, f)\n'
            ) % json.dumps(str(hits_dir))

            codex_bin = _write_cross_platform_cli(
                bins_dir, 'codex',
                common_hit + """
args = sys.argv[1:]
if args == ['--version']:
    print('codex-cli 0.173.0')
    sys.exit(0)
if 'app-server' in args:
    rec('codex', args)
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        msg = json.loads(line)
        mid = msg.get('id')
        mth = msg.get('method')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'userAgent': 'codex'}}), flush=True)
        elif mth == 'account/read':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'account': {'type': 'chatgpt'}, 'requiresOpenaiAuth': True}}), flush=True)
        elif mth == 'model/list':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'data': [
                {'id': 'gpt-5.4', 'displayName': 'GPT-5.4', 'isDefault': True, 'defaultReasoningEffort': 'high',
                 'supportedReasoningEfforts': [{'reasoningEffort': x} for x in ('none', 'minimal', 'low', 'medium', 'high', 'xhigh')]},
                {'id': 'gpt-5.3-codex-spark', 'displayName': 'Spark', 'isDefault': False, 'defaultReasoningEffort': 'medium',
                 'supportedReasoningEfforts': [{'reasoningEffort': x} for x in ('low', 'medium', 'high')]}
            ]}}), flush=True)
    sys.exit(0)
sys.exit(1)
""",
            )

            claude_bin = _write_cross_platform_cli(
                bins_dir, 'claude',
                common_hit + """
args = sys.argv[1:]
if args == ['--version']:
    print('2.1.335 (Claude Code)')
    sys.exit(0)
if '--input-format' in args and 'stream-json' in args:
    rec('claude', args)
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        msg = json.loads(line)
        if msg.get('type') == 'control_request':
            rid = msg['request_id']
            sub = msg['request']['subtype']
            if sub == 'list_models':
                body = {'models': [
                    {'value': 'claude-opus-4-6', 'displayName': 'Opus 4.6', 'supportsEffort': True, 'supportedEffortLevels': ['low', 'medium', 'high', 'max']},
                    {'value': 'claude-haiku-plain', 'displayName': 'Haiku Plain', 'supportsEffort': False, 'supportedEffortLevels': []},
                    {'value': 'disabled-m', 'disabled': True}
                ]}
            elif sub == 'get_settings':
                body = {'effective': {'model': 'claude-opus-4-6', 'effortLevel': 'high'}}
            else:
                body = {'account': {'email': 'u@example.com'}}
            print(json.dumps({'type': 'control_response', 'response': {'subtype': 'success', 'request_id': rid, 'response': body}}), flush=True)
    sys.exit(0)
sys.exit(0)
""",
            )

            agy_bin = _write_cross_platform_cli(
                bins_dir, 'agy',
                common_hit + """
args = sys.argv[1:]
if args == ['--version']:
    print('Antigravity 1.5.22')
    sys.exit(0)
if args == ['models']:
    rec('antigravity', args)
    print('Fetching available models...')
    print('gemini-4-neon-high\\tGemini 4 Neon (High)')
    print('gemini-4-neon-xhigh\\tGemini 4 Neon (XHigh)')
    print('gemini-4-neon-medium\\tGemini 4 Neon (Medium)')
    print('gemini-4-neon-low\\tGemini 4 Neon (Low)')
    print('gemini-4-carbon-medium\\tGemini 4 Carbon (Medium)')
    print('gemini-4-carbon-high\\tGemini 4 Carbon (High)')
    print('gemini-4-carbon-low\\tGemini 4 Carbon (Low)')
    print('gemini-pro-orchestrator\\tOrchestrator (Carbon)')
    sys.exit(0)
sys.exit(1)
""",
            )

            dsh_bin = _write_cross_platform_cli(
                bins_dir, 'dsh',
                common_hit + ("""
FAIL_FLAG = %s
args = sys.argv[1:]
if os.path.exists(FAIL_FLAG):
    rec('dsh', args)
    sys.exit(1)
if args == ['--version']:
    print('0.2.2-rc.5')
    sys.exit(0)
if '--profile' in args and 'acp' in args:
    rec('dsh', args)
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        msg = json.loads(line)
        mid = msg.get('id')
        mth = msg.get('method')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': 1, 'agentInfo': {'name': 'dsh', 'version': '0.2.2-rc.5'}}}), flush=True)
        elif mth == 'session/new':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {
                'sessionId': 'probe-s1',
                'configOptions': [
                    {'id': 'model', 'category': 'model', 'currentValue': '["magpie","auto/gpt-6.2-sol"]', 'options': [
                        {'group': 'magpie', 'name': 'Magpie', 'options': [
                            {'value': '["magpie","auto/gpt-6.2-sol"]', 'name': 'auto/gpt-6.2-sol'},
                            {'value': '["deepseek","deepseek-reasoner"]', 'name': 'deepseek-reasoner'}
                        ]}
                    ]},
                    {'id': 'reasoning_effort', 'category': 'thought_level', 'currentValue': 'medium', 'options': [
                        {'value': 'low', 'name': 'Low'}, {'value': 'medium', 'name': 'Medium'}, {'value': 'high', 'name': 'High'}, {'value': 'xhigh', 'name': 'XHigh'}
                    ]}
                ]
            }}), flush=True)
    sys.exit(0)
sys.exit(1)
""" % json.dumps(str(dsh_fail_flag))),
            )

            opencode_bin = _write_cross_platform_cli(
                bins_dir, 'opencode',
                common_hit + """
args = sys.argv[1:]
if args == ['--version']:
    print('1.19.6')
    sys.exit(0)
if args == ['models', '--verbose']:
    rec('opencode', args)
    print('opencode/big-pickle')
    print(json.dumps({'id': 'big-pickle', 'name': 'Big Pickle', 'variants': {}}, indent=2))
    print('magpie/claude-sonnet-4-6')
    print(json.dumps({'id': 'claude-sonnet-4-6', 'name': 'Sonnet 4.6', 'variants': {'low': {}, 'medium': {}, 'high': {}, 'max': {}}}, indent=2))
    sys.exit(0)
sys.exit(0)
""",
            )

            grok_bin = _write_cross_platform_cli(
                bins_dir, 'grok',
                common_hit + """
args = sys.argv[1:]
if args == ['--version']:
    print('1.0.100')
    sys.exit(0)
if args == ['agent', 'stdio']:
    rec('grok', args)
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        msg = json.loads(line)
        if msg.get('method') == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': {
                'protocolVersion': 1,
                '_meta': {'modelState': {
                    'currentModelId': 'qwen3.8-27b',
                    'availableModels': [
                        {'modelId': 'qwen3.8-27b', 'name': 'Qwen 3.8 27B', '_meta': {
                            'supportsReasoningEffort': True, 'reasoningEfforts': ['none', 'low', 'medium', 'xhigh'], 'reasoningEffort': 'medium'
                        }},
                        {'modelId': 'grok-fast-plain', 'name': 'Grok Plain', '_meta': {'supportsReasoningEffort': False}}
                    ]
                }}
            }}), flush=True)
    sys.exit(0)
sys.exit(1)
""",
            )

            pi_bin = _write_cross_platform_cli(
                bins_dir, 'pi',
                common_hit + """
args = sys.argv[1:]
if args == ['--version']:
    print('1.7.0')
    sys.exit(0)
if '--mode' in args and 'rpc' in args:
    rec('pi', args)
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        msg = json.loads(line)
        if msg.get('type') == 'get_available_models':
            print(json.dumps({'type': 'response', 'id': msg['id'], 'command': 'get_available_models', 'success': True, 'data': {'models': [
                {'provider': 'magpie', 'id': 'qwen-think', 'name': 'Qwen Think', 'reasoning': True,
                 'thinkingLevelMap': {'minimal': 'low', 'low': 'low', 'medium': 'medium', 'high': None, 'xhigh': 'xhigh'}},
                {'provider': 'magpie', 'id': 'chat-basic', 'name': 'Chat Basic', 'reasoning': False}
            ]}}), flush=True)
        elif msg.get('type') == 'get_state':
            print(json.dumps({'type': 'response', 'id': msg['id'], 'command': 'get_state', 'success': True,
                              'data': {'model': {'provider': 'magpie', 'id': 'qwen-think'}, 'thinkingLevel': 'medium'}}), flush=True)
    sys.exit(0)
sys.exit(1)
""",
            )

            env = dict(
                os.environ,
                HOME=str(fake_home),
                USERPROFILE=str(fake_home),
                UNATTENDED_BRIDGE_CACHE_DIR=str(cache_dir),
                UNATTENDED_AGENT_BIN_DEFAULT='__MISSING__',
                ORCA_CLI_COMMAND='__MISSING__',
                UNATTENDED_AGENT_BIN_CODEX=str(codex_bin),
                UNATTENDED_AGENT_BIN_CLAUDE=str(claude_bin),
                UNATTENDED_AGENT_BIN_ANTIGRAVITY=str(agy_bin),
                UNATTENDED_AGENT_BIN_DSH=str(dsh_bin),
                UNATTENDED_AGENT_BIN_OPENCODE=str(opencode_bin),
                UNATTENDED_AGENT_BIN_GROK=str(grok_bin),
                UNATTENDED_AGENT_BIN_PI=str(pi_bin),
            )

            # 1. Cold discovery hits all 7 probes
            p1 = subprocess.run([str(self.bin_path), 'models'], capture_output=True, text=True, encoding='utf-8', env=env, check=True)
            rep1 = json.loads(p1.stdout)
            ids = [a['id'] for a in rep1['agents']]
            self.assertEqual(ids, ['codex', 'claude', 'antigravity', 'dsh', 'opencode', 'grok', 'pi'])
            for ag in rep1['agents']:
                self.assertTrue(ag['installed'], ag)
                self.assertTrue(ag['authenticated'], ag)

            by_id = {a['id']: a for a in rep1['agents']}
            codex_m = {m['id']: m for m in by_id['codex']['models']}
            self.assertEqual(codex_m['gpt-5.4']['effortLevels'], ['none', 'minimal', 'low', 'medium', 'high', 'xhigh'])
            self.assertEqual(codex_m['gpt-5.3-codex-spark']['effortLevels'], ['low', 'medium', 'high'])

            claude_m = {m['id']: m for m in by_id['claude']['models']}
            self.assertIn('gw-sonnet-custom', claude_m)
            self.assertNotIn('disabled-m', claude_m)
            self.assertFalse(claude_m['claude-haiku-plain']['supportsEffort'])
            self.assertEqual(claude_m['claude-haiku-plain']['effortLevels'], [])

            agy_m = {m['id']: m for m in by_id['antigravity']['models']}
            self.assertEqual(agy_m['gemini-4-neon']['effortLevels'], ['low', 'medium', 'high', 'xhigh'])
            self.assertEqual(agy_m['gemini-4-carbon']['effortLevels'], ['low', 'medium', 'high'])
            self.assertEqual(agy_m['gemini-pro-orchestrator']['effortLevels'], [])
            self.assertFalse(agy_m['gemini-pro-orchestrator']['supportsEffort'])

            dsh_m = {m['id']: m for m in by_id['dsh']['models']}
            self.assertIn('["magpie","auto/gpt-6.2-sol"]', dsh_m)
            tmp_probe_root = cache_dir / 'tmp'
            if tmp_probe_root.is_dir():
                leftovers = list(tmp_probe_root.glob('dsh-probe-*'))
                self.assertEqual(leftovers, [], 'DSH temporary probe dir leaked: %s' % leftovers)

            oc_m = {m['id']: m for m in by_id['opencode']['models']}
            self.assertEqual(oc_m['opencode/big-pickle']['effortLevels'], [])
            self.assertEqual(oc_m['magpie/claude-sonnet-4-6']['effortLevels'], ['low', 'medium', 'high', 'max'])

            grok_m = {m['id']: m for m in by_id['grok']['models']}
            self.assertEqual(grok_m['qwen3.8-27b']['effortLevels'], ['none', 'low', 'medium', 'xhigh'])
            self.assertNotIn('high', grok_m['qwen3.8-27b']['effortLevels'])
            self.assertEqual(grok_m['grok-fast-plain']['effortLevels'], [])

            pi_m = {m['id']: m for m in by_id['pi']['models']}
            self.assertEqual(pi_m['magpie/qwen-think']['effortLevels'], ['off', 'minimal', 'low', 'medium', 'xhigh'])
            self.assertEqual(pi_m['magpie/chat-basic']['effortLevels'], [])

            def read_hits():
                return [json.loads(p.read_text(encoding='utf-8')) for p in sorted(hits_dir.glob('*.json'))]

            hits_1 = read_hits()
            self.assertEqual(len(hits_1), 7)
            agy_hit = [h for h in hits_1 if h['agent'] == 'antigravity'][0]
            self.assertEqual(agy_hit['agyNoUp'], 'true')
            dsh_hit = [h for h in hits_1 if h['agent'] == 'dsh'][0]
            patch_idx = dsh_hit['argv'].index('--patch')
            self.assertTrue(Path(dsh_hit['argv'][patch_idx + 1]).as_posix().startswith(cache_dir.as_posix()))

            # 2. Second call within 10m fresh window hits `model-catalog-v1.json` with 0 new subprocess probes
            self.assertTrue((cache_dir / 'model-catalog-v1.json').is_file())
            subprocess.run([str(self.bin_path), 'models'], capture_output=True, text=True, encoding='utf-8', env=env, check=True)
            self.assertEqual(len(read_hits()), 7, 'Fresh cache should prevent redundant CLI probes!')

            # 3. Anti-poisoning guard (Audit 1.e): simulate transient `dsh` failure during `--refresh` -> preserves cached models!
            dsh_fail_flag.write_text('1', encoding='utf-8')
            p_poison = subprocess.run([str(self.bin_path), 'models', '--refresh'], capture_output=True, text=True, encoding='utf-8', env=env, check=True)
            rep_poison = json.loads(p_poison.stdout)
            dsh_after_fail = [a for a in rep_poison['agents'] if a['id'] == 'dsh'][0]
            self.assertTrue(dsh_after_fail['installed'])
            self.assertTrue(dsh_after_fail['authenticated'])
            self.assertEqual(dsh_after_fail['catalogSource'], 'acp_session_new+cached_fallback')
            self.assertIn('["magpie","auto/gpt-6.2-sol"]', [m['id'] for m in dsh_after_fail['models']])
            persisted_cache = json.loads((cache_dir / 'model-catalog-v1.json').read_text(encoding='utf-8'))
            persisted_dsh = [a for a in persisted_cache['report']['agents'] if a['id'] == 'dsh'][0]
            self.assertIn('["magpie","auto/gpt-6.2-sol"]', [m['id'] for m in persisted_dsh['models']])
            dsh_fail_flag.unlink()

            # 4. Mutating `~/.claude/settings.json` changes content SHA-256 `inputStamp` and invalidates cache automatically
            settings_file.write_text(
                json.dumps({'env': {'ANTHROPIC_AUTH_TOKEN': 'tok-1', 'ANTHROPIC_DEFAULT_SONNET_MODEL': 'gw-sonnet-v2'}}),
                encoding='utf-8',
            )
            p4 = subprocess.run([str(self.bin_path), 'models'], capture_output=True, text=True, encoding='utf-8', env=env, check=True)
            rep4 = json.loads(p4.stdout)
            claude_ids_4 = [m['id'] for m in [a for a in rep4['agents'] if a['id'] == 'claude'][0]['models']]
            self.assertIn('gw-sonnet-v2', claude_ids_4)

    def test_acp_end_to_end_dispatch_readonly_guard_immediate_question_reap_and_graceful_stop(self):
        with tempfile.TemporaryDirectory(prefix='ur-38-acp-') as tmp:
            tdir = Path(tmp).resolve()
            proj = tdir / 'proj'
            proj.mkdir()
            doc = fixture(proj)
            with contextlib.redirect_stdout(io.StringIO()):
                install_project.install(doc, root=proj)
                maintain_docs.build(doc)
            subprocess.run(['git', '-C', str(proj), 'init'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), 'config', 'user.email', 'test@example.com'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), 'config', 'user.name', 'Test'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), 'add', '.'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), 'commit', '-m', 'init'], check=True, capture_output=True)
            bridge._load_docs_payload(doc)
            subprocess.run(['git', '-C', str(proj), 'add', '.'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), 'commit', '--allow-empty', '-m', 'sync-runtime'], check=True, capture_output=True)

            fake_home = tdir / 'home'
            cache_dir = tdir / 'cache'
            bins_dir = tdir / 'bins'
            trace_dir = tdir / 'traces'
            for d in (fake_home, cache_dir, bins_dir, trace_dir):
                d.mkdir(parents=True, exist_ok=True)

            agy_acp_shim = _write_cross_platform_cli(
                bins_dir, 'agy',
                """
import json, os, subprocess, sys, time
TRACE = %s
args = sys.argv[1:]
if args == ['--version']:
    print('Antigravity 1.5.22')
    sys.exit(0)
if args == ['models']:
    print('Fetching available models...')
    print('gemini-4-neon-high\\tGemini 4 Neon (High)')
    print('gemini-4-neon-low\\tGemini 4 Neon (Low)')
    print('gemini-pro-orchestrator\\tOrchestrator (Carbon)')
    sys.exit(0)
if args and args[0] == 'acp':
    events = [{'argv': args}]
    sid = 'acp-agy-sess-' + str(os.getpid())
    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
        msg = json.loads(raw)
        events.append(msg)
        mid = msg.get('id')
        mth = msg.get('method')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': 1}}), flush=True)
        elif mth == 'session/new':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {
                'sessionId': sid,
                'configOptions': [
                    {'id': 'mode', 'category': 'mode', 'currentValue': 'ask', 'options': [{'value': 'plan'}, {'value': 'accept-edits'}]},
                    {'id': 'model', 'category': 'model', 'currentValue': 'gemini-4-neon', 'options': [
                        {'value': 'gemini-4-neon'}, {'value': 'gemini-pro-orchestrator'}
                    ]},
                    {'id': 'thought_level', 'category': 'thought_level', 'currentValue': 'high', 'options': [{'value': 'low'}, {'value': 'high'}]}
                ]
            }}), flush=True)
        elif mth == 'session/set_config_option':
            cid = msg['params']['configId']
            val = msg['params']['value']
            opts = [{'id': 'mode', 'category': 'mode', 'currentValue': val if cid == 'mode' else 'accept-edits', 'options': [{'value': 'plan'}, {'value': 'accept-edits'}]}]
            if cid == 'model' and val == 'gemini-pro-orchestrator':
                opts.append({'id': 'model', 'category': 'model', 'currentValue': val, 'options': [{'value': val}]})
            else:
                opts.append({'id': 'model', 'category': 'model', 'currentValue': val, 'options': [{'value': val}]})
                opts.append({'id': 'thought_level', 'category': 'thought_level', 'currentValue': 'high', 'options': [{'value': 'low'}, {'value': 'high'}]})
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'configOptions': opts}}), flush=True)
        elif mth == 'session/prompt':
            ptext = msg['params']['prompt'][0]['text']
            if 'TRIGGER_INTERACTION_QUESTION' in ptext:
                q_gproc = subprocess.Popen([sys.executable, '-B', '-c', 'import time; time.sleep(60)'])
                with open(os.path.join(TRACE, 'question_grandchild.pid'), 'w', encoding='utf-8') as qpf:
                    qpf.write(str(q_gproc.pid))
                print(json.dumps({'jsonrpc': '2.0', 'id': 901, 'method': 'session/request_permission', 'params': {
                    'sessionId': sid,
                    'toolCall': {'toolCallId': 'interaction_ask_1', 'title': 'Clarify deployment region'},
                    'options': [{'optionId': 'opt_yes', 'kind': 'allow_once'}]
                }}), flush=True)
                perm_reply = json.loads(sys.stdin.readline())
                events.append({'permReply': perm_reply})
                cancel_followup = sys.stdin.readline()
                if cancel_followup:
                    events.append({'cancelFollowup': json.loads(cancel_followup)})
                with open(os.path.join(TRACE, 'agy-interaction.json'), 'w', encoding='utf-8') as f:
                    json.dump(events, f)
                # Intentionally hang WITHOUT exiting to prove watchdog reaps immediately (<8s instead of 480s stallTimeout)!
                time.sleep(60)
            elif 'READONLY_WRITE_ATTEMPT' in ptext:
                print(json.dumps({'jsonrpc': '2.0', 'id': 905, 'method': 'session/request_permission', 'params': {
                    'sessionId': sid,
                    'toolCall': {'toolCallId': 'call_write_1', 'title': 'Write unauthorized file'},
                    'options': [{'optionId': 'allow_w', 'kind': 'allow_once'}, {'optionId': 'reject_w', 'kind': 'reject_once'}]
                }}), flush=True)
                perm_reply = json.loads(sys.stdin.readline())
                events.append({'permReply': perm_reply})
                with open(os.path.join(TRACE, 'agy-readonly.json'), 'w', encoding='utf-8') as f:
                    json.dump(events, f)
                print(json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {
                    'sessionId': sid, 'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'READONLY_AUDIT_DONE'}}
                }}), flush=True)
                print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': 'end_turn'}}), flush=True)
            elif 'HANG_FOR_CANCEL' in ptext:
                gproc = subprocess.Popen([sys.executable, '-B', '-c', 'import time; time.sleep(60)'])
                with open(os.path.join(TRACE, 'grandchild.pid'), 'w', encoding='utf-8') as pf:
                    pf.write(str(gproc.pid))
                print(json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {
                    'sessionId': sid, 'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'Working...\\n'}}
                }}), flush=True)
                while True:
                    cancel_raw = sys.stdin.readline()
                    if not cancel_raw:
                        break
                    cmsg = json.loads(cancel_raw)
                    if cmsg.get('method') == 'session/cancel':
                        with open(os.path.join(TRACE, 'cancelled.json'), 'w', encoding='utf-8') as cf:
                            json.dump(cmsg, cf)
                        break
                time.sleep(10)
            else:
                print(json.dumps({'jsonrpc': '2.0', 'id': 902, 'method': 'session/request_permission', 'params': {
                    'sessionId': sid,
                    'toolCall': {'toolCallId': 'call_bash_1', 'title': 'Run unit check'},
                    'options': [{'optionId': 'reject_1', 'kind': 'reject_once'}, {'optionId': 'allow_1', 'kind': 'allow_once'}]
                }}), flush=True)
                perm_reply = json.loads(sys.stdin.readline())
                events.append({'permReply': perm_reply})
                for chunk in ('⚠ Model produced invalid output.', 'BUG_REPORT_', 'CLEAN_OK\\nSecond line'):
                    print(json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {
                        'sessionId': sid, 'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': chunk}}
                    }}), flush=True)
                with open(os.path.join(TRACE, 'agy-ok.json'), 'w', encoding='utf-8') as f:
                    json.dump(events, f)
                print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': 'end_turn'}}), flush=True)
        elif mth == 'session/close':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {}}), flush=True)
            break
    sys.exit(0)
sys.exit(1)
""" % json.dumps(str(trace_dir)),
            )

            dsh_acp_shim = _write_cross_platform_cli(
                bins_dir, 'dsh',
                """
import json, os, sys
TRACE = %s
args = sys.argv[1:]
if '--profile' in args and 'acp' in args:
    events = []
    sid = 'dsh-sess-777'
    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
        msg = json.loads(raw)
        events.append(msg)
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
            with open(os.path.join(TRACE, 'dsh-ok.json'), 'w', encoding='utf-8') as f:
                json.dump(events, f)
            print(json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {
                'sessionId': sid, 'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'DSH_ACP_DONE'}}
            }}), flush=True)
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': 'end_turn'}}), flush=True)
        elif mth == 'session/close':
            break
    sys.exit(0)
sys.exit(0)
""" % json.dumps(str(trace_dir)),
            )

            env = dict(
                os.environ,
                HOME=str(fake_home),
                USERPROFILE=str(fake_home),
                UNATTENDED_BRIDGE_CACHE_DIR=str(cache_dir),
                UNATTENDED_AGENT_BIN_DEFAULT='__MISSING__',
                ORCA_CLI_COMMAND='__MISSING__',
                UNATTENDED_AGENT_BIN_CODEX='__MISSING__',
                UNATTENDED_AGENT_BIN_CLAUDE='__MISSING__',
                UNATTENDED_AGENT_BIN_ANTIGRAVITY=str(agy_acp_shim),
                UNATTENDED_AGENT_BIN_DSH=str(dsh_acp_shim),
                UNATTENDED_AGENT_BIN_OPENCODE='__MISSING__',
                UNATTENDED_AGENT_BIN_GROK='__MISSING__',
                UNATTENDED_AGENT_BIN_PI='__MISSING__',
            )

            ready_file = tdir / 'ready.json'
            proc = subprocess.Popen(
                [
                    str(self.bin_path), 'serve', '--docs', str(doc),
                    '--bridge-py', str(SCRIPTS / 'bridge.py'), '--run-js', str(SCRIPTS / 'run.js'),
                    '--port', '0', '--ready-file', str(ready_file),
                ],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', env=env,
            )
            try:
                deadline = time.time() + 30
                while not ready_file.is_file() and time.time() < deadline:
                    time.sleep(0.05)
                self.assertTrue(ready_file.is_file(), 'bridge ready timeout')
                port = json.loads(ready_file.read_text(encoding='utf-8'))['port']
                _, hdrs, boot = _http_req(port, 'GET', '/api/bootstrap', {'Sec-Fetch-Site': 'same-origin'})
                cookie = hdrs['set-cookie'].split(';')[0]
                csrf = boot['csrfToken']
                post_h = {'Origin': 'http://127.0.0.1:%d' % port, 'Cookie': cookie, 'X-Console-Token': csrf, 'Sec-Fetch-Site': 'same-origin'}
                get_h = {'Cookie': cookie, 'Sec-Fetch-Site': 'same-origin'}

                self.assertEqual(boot['config']['roleRoutes']['impl']['agent'], 'antigravity')
                self.assertEqual(boot['config']['roleRoutes']['review']['agent'], 'dsh')

                # Case A: Antigravity effortless `gemini-pro-orchestrator` omits `thought_level`, approves `allow_once`, concatenates chunks
                st_a, _, run_a = _http_req(
                    port, 'POST', '/api/dispatch', post_h,
                    {
                        'taskId': 'M1-T1', 'role': 'bug', 'agent': 'antigravity',
                        'model': 'gemini-pro-orchestrator', 'effort': 'xhigh',
                        'customPrompt': 'Inspect seam A', 'customCwd': str(proj),
                    },
                )
                self.assertEqual(st_a, 200, run_a)
                self.assertEqual(run_a['effort'], '', 'Effortless model must sanitize effort to empty string!')

                fin_a = None
                t0 = time.time() + 20
                while time.time() < t0:
                    _, _, st_all = _http_req(port, 'GET', '/api/state', get_h)
                    cand = [r for r in st_all['runs'] if r['runId'] == run_a['runId']][0]
                    if cand['phase'] not in ('preparing', 'running', 'verifying'):
                        fin_a = cand
                        break
                    time.sleep(0.2)
                self.assertIsNotNone(fin_a)
                self.assertEqual(fin_a['phase'], 'completed', fin_a)
                self.assertTrue(fin_a['takeover']['resumeCommand'].startswith('agy --conversation acp-agy-sess-'))
                reply_txt = Path(fin_a['replyFile']).read_text(encoding='utf-8')
                self.assertEqual(reply_txt, 'BUG_REPORT_CLEAN_OK\nSecond line')

                agy_trace = json.loads((trace_dir / 'agy-ok.json').read_text(encoding='utf-8'))
                cfg_calls = [e['params'] for e in agy_trace if e.get('method') == 'session/set_config_option']
                self.assertTrue(any(c['configId'] == 'model' and c['value'] == 'gemini-pro-orchestrator' for c in cfg_calls))
                self.assertFalse(any(c['configId'] == 'thought_level' for c in cfg_calls))
                perm_rep = [e['permReply'] for e in agy_trace if 'permReply' in e][0]
                self.assertEqual(perm_rep['result']['outcome'], {'outcome': 'selected', 'optionId': 'allow_1'})

                # Case B: DSH dispatch normalizes `magpie/auto/gpt-6.2-sol` -> compact `["magpie","auto/gpt-6.2-sol"]`
                st_b, _, run_b = _http_req(
                    port, 'POST', '/api/dispatch', post_h,
                    {
                        'taskId': 'M1-T2', 'role': 'bug', 'agent': 'dsh',
                        'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'xhigh',
                        'customPrompt': 'Inspect seam B', 'customCwd': str(proj),
                    },
                )
                self.assertEqual(st_b, 200, run_b)
                fin_b = None
                t0 = time.time() + 20
                while time.time() < t0:
                    _, _, st_all = _http_req(port, 'GET', '/api/state', get_h)
                    cand = [r for r in st_all['runs'] if r['runId'] == run_b['runId']][0]
                    if cand['phase'] not in ('preparing', 'running', 'verifying'):
                        fin_b = cand
                        break
                    time.sleep(0.2)
                self.assertIsNotNone(fin_b)
                self.assertEqual(fin_b['phase'], 'completed', fin_b)
                self.assertEqual(fin_b['takeover']['resumeCommand'], 'dsh tui --resume dsh-sess-777')
                dsh_trace = json.loads((trace_dir / 'dsh-ok.json').read_text(encoding='utf-8'))
                dsh_cfg = [e['params'] for e in dsh_trace if e.get('method') == 'session/set_config_option']
                self.assertTrue(any(c['configId'] == 'model' and c['value'] == '["magpie","auto/gpt-6.2-sol"]' for c in dsh_cfg))

                # Case C (Audit 1.d): `interaction_*` question on a HANGING child (`sleep(60)`, stallTimeout=480s)
                # must send `session/cancel` AND immediately reap the process tree into `needs_attention` in <10s!
                _http_req(port, 'POST', '/api/config', post_h, {'stallTimeoutSec': 480})
                t_start_c = time.monotonic()
                st_c, _, run_c = _http_req(
                    port, 'POST', '/api/dispatch', post_h,
                    {
                        'taskId': 'M1-T3', 'role': 'bug', 'agent': 'antigravity',
                        'model': 'gemini-4-neon', 'effort': 'high',
                        'customPrompt': 'TRIGGER_INTERACTION_QUESTION', 'customCwd': str(proj),
                    },
                )
                self.assertEqual(st_c, 200, run_c)
                fin_c = None
                t0 = time.time() + 12
                while time.time() < t0:
                    _, _, st_all = _http_req(port, 'GET', '/api/state', get_h)
                    cand = [r for r in st_all['runs'] if r['runId'] == run_c['runId']][0]
                    if cand['phase'] not in ('preparing', 'running', 'verifying'):
                        fin_c = cand
                        break
                    time.sleep(0.2)
                elapsed_c = time.monotonic() - t_start_c
                self.assertIsNotNone(fin_c, 'Hanging interaction_* child was NOT immediately reaped!')
                self.assertLess(elapsed_c, 10.0, 'Expected immediate NeedsAttention transition, took %.2fs' % elapsed_c)
                self.assertEqual(fin_c['phase'], 'needs_attention')
                inter_trace = json.loads((trace_dir / 'agy-interaction.json').read_text(encoding='utf-8'))
                inter_rep = [e['permReply'] for e in inter_trace if 'permReply' in e][0]
                self.assertEqual(inter_rep['result']['outcome'], {'outcome': 'cancelled'})
                self.assertTrue(any(e.get('cancelFollowup', {}).get('method') == 'session/cancel' for e in inter_trace))
                q_gpid = int((trace_dir / 'question_grandchild.pid').read_text(encoding='utf-8').strip())
                time.sleep(0.3)
                self.assertFalse(_pid_alive(q_gpid), 'Grandchild PID %d survived after interaction_* reap!' % q_gpid)

                # Case D: Stop running ACP session -> sends `session/cancel` AND kills grandchild process tree!
                st_d, _, run_d = _http_req(
                    port, 'POST', '/api/dispatch', post_h,
                    {
                        'taskId': 'M1-T1', 'role': 'bug', 'agent': 'antigravity',
                        'model': 'gemini-4-neon', 'effort': 'high',
                        'customPrompt': 'HANG_FOR_CANCEL', 'customCwd': str(proj),
                    },
                )
                self.assertEqual(st_d, 200, run_d)
                gpid_file = trace_dir / 'grandchild.pid'
                t0 = time.time() + 15
                while not gpid_file.is_file() and time.time() < t0:
                    time.sleep(0.1)
                self.assertTrue(gpid_file.is_file())
                gpid = int(gpid_file.read_text(encoding='utf-8').strip())

                st_stop, _, stopped_rec = _http_req(port, 'POST', '/api/runs/%s/stop' % run_d['runId'], post_h, {})
                self.assertEqual(st_stop, 200)
                self.assertEqual(stopped_rec['phase'], 'stopped')
                self.assertTrue((trace_dir / 'cancelled.json').is_file())
                time.sleep(0.3)
                self.assertFalse(_pid_alive(gpid))

                # Case E (Audit 1.d): `AccessTier::ReadOnly` omits `--dangerously-skip-permissions`, sets `mode="plan"`,
                # rejects `call_write_1` with `cancelled`, and completes read-only report cleanly!
                _http_req(port, 'POST', '/api/config', post_h, {'accessTier': 'read-only'})
                st_e, _, run_e = _http_req(
                    port, 'POST', '/api/dispatch', post_h,
                    {
                        'taskId': 'M1-T2', 'role': 'bug', 'agent': 'antigravity',
                        'model': 'gemini-4-neon', 'effort': 'low',
                        'customPrompt': 'READONLY_WRITE_ATTEMPT', 'customCwd': str(proj),
                    },
                )
                self.assertEqual(st_e, 200, run_e)
                fin_e = None
                t0 = time.time() + 20
                while time.time() < t0:
                    _, _, st_all = _http_req(port, 'GET', '/api/state', get_h)
                    cand = [r for r in st_all['runs'] if r['runId'] == run_e['runId']][0]
                    if cand['phase'] not in ('preparing', 'running', 'verifying'):
                        fin_e = cand
                        break
                    time.sleep(0.2)
                self.assertIsNotNone(fin_e)
                self.assertEqual(fin_e['phase'], 'completed', fin_e)
                self.assertEqual(Path(fin_e['replyFile']).read_text(encoding='utf-8'), 'READONLY_AUDIT_DONE')
                ro_trace = json.loads((trace_dir / 'agy-readonly.json').read_text(encoding='utf-8'))
                ro_argv = ro_trace[0]['argv']
                self.assertNotIn('--dangerously-skip-permissions', ro_argv)
                ro_cfg = [e['params'] for e in ro_trace if e.get('method') == 'session/set_config_option']
                self.assertTrue(any(c['configId'] == 'mode' and c['value'] == 'plan' for c in ro_cfg))
                ro_perm = [e['permReply'] for e in ro_trace if 'permReply' in e][0]
                self.assertEqual(ro_perm['result']['outcome'], {'outcome': 'cancelled'})
            finally:
                try:
                    if proc.poll() is None:
                        _http_req(port, 'POST', '/api/shutdown', post_h, {}, timeout=5)
                        proc.wait(timeout=5)
                except Exception:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()

    def test_console_js_quoted_dsh_ids_unsaved_draft_guard_focus_defer_and_reentrancy(self):
        payload = routing.payload_for('M1-T1', 'M1-T2')
        vm_out = _eval_console_vm(
            payload,
            """(async function(){
              BRIDGE.discovery = {
                orca: {installed: false, running: false},
                agents: [
                  {
                    id: 'antigravity', displayName: 'Google Antigravity', installed: true, authenticated: true,
                    loginHint: 'agy login', defaultModel: 'gemini-4-neon', defaultEffort: 'high',
                    effortLevels: ['low', 'medium', 'high', 'xhigh'],
                    models: [
                      {id: 'gemini-4-neon', label: 'Gemini 4 Neon', supportsEffort: true, effortLevels: ['low', 'medium', 'high', 'xhigh'], defaultEffort: 'high'},
                      {id: 'gemini-4-carbon', label: 'Gemini 4 Carbon', supportsEffort: true, effortLevels: ['low', 'medium', 'high'], defaultEffort: 'medium'},
                      {id: 'gemini-pro-orchestrator', label: 'Orchestrator', supportsEffort: false, effortLevels: []}
                    ]
                  },
                  {
                    id: 'dsh', displayName: 'DeepSeek Harness', installed: true, authenticated: true,
                    loginHint: 'dsh', defaultModel: '["magpie","auto/gpt-6.2-sol"]', defaultEffort: 'high',
                    effortLevels: ['off', 'low', 'medium', 'high', 'max'],
                    models: [
                      {id: '["magpie","auto/gpt-6.2-sol"]', label: 'Magpie / auto/gpt-6.2-sol', supportsEffort: true, effortLevels: ['off', 'low', 'medium', 'high', 'max'], defaultEffort: 'high'},
                      {id: '["deepseek-official","deepseek-v4-flash"]', label: 'DeepSeek / deepseek-v4-flash', supportsEffort: true, effortLevels: ['off', 'low', 'high'], defaultEffort: 'high'}
                    ]
                  }
                ]
              };
              BRIDGE.config = {
                maxConcurrency: 2, scheduleMode: 'checkpoint_first',
                roleRoutes: {
                  impl: {agent: 'antigravity', model: 'gemini-4-neon', effort: 'xhigh'},
                  review: {agent: 'dsh', model: '["deepseek-official","deepseek-v4-flash"]', effort: 'high'},
                  bug: {agent: 'antigravity', model: 'gemini-pro-orchestrator', effort: 'high'}
                },
                taskOverrides: {}
              };
              BRIDGE.runs = [{
                runId: 'run-1-dsh', taskId: 'M1-T2', role: 'review', adapter: 'native',
                agent: 'dsh', model: '["magpie","auto/gpt-6.2-sol"]', effort: 'high',
                phase: 'completed', summaryLine: 'Review completed ("quoted")', takeover: {resumeCommand: 'dsh tui --resume s1'}
              }];
              bridgeInit();
              for (var k = 0; k < 6; k++) await Promise.resolve();
              var bar1 = renderBridgeBar(computeSchedule({windowCount: 2}));
              var runExtrasHtml = renderTaskExtras('M1-T2', 'review');

              // Open per-task `.route-editor` on M1-T1 and switch unsaved draft to `dsh` + `["magpie","auto/gpt-6.2-sol"]` + `low`
              var openBtn = {dataset: {act: 'b-taskroute', task: 'M1-T1'}, closest: s => s === '[data-act]' ? openBtn : null};
              bridgeClick({target: openBtn});
              bridgeChange({target: {dataset: {tov: 'agent'}, value: 'dsh', closest: () => null}});
              bridgeChange({target: {dataset: {tov: 'model'}, value: '["magpie","auto/gpt-6.2-sol"]', closest: () => null}});
              bridgeChange({target: {dataset: {tov: 'effort'}, value: 'low', closest: () => null}});

              // Trigger background SSE `discovery_updated` redraw while `.route-editor` is still UNSAVED!
              BRIDGE.es.onmessage({data: JSON.stringify({type: 'discovery_updated', data: BRIDGE.discovery})});
              var editorHtmlAfterSse = renderTaskExtras('M1-T1', 'todo');

              // Verify focused `<select>` inside `#handbox` defers `discovery_updated` redraw until `focusout`
              FAKE_BOX.innerHTML = 'BEFORE_DEFER';
              FAKE_DOC.activeElement = {tagName: 'SELECT', _insideHandbox: true};
              var wasFocused = isHandSelectFocused();
              BRIDGE.es.onmessage({data: JSON.stringify({type: 'discovery_updated', data: BRIDGE.discovery})});
              var whileFocused = FAKE_BOX.innerHTML;
              var pendingDuringFocus = !!BRIDGE.pendingRedraw;
              FAKE_DOC.activeElement = null;
              FAKE_DOC.emit('focusout');
              var afterBlurRedrawn = pendingDuringFocus && FAKE_BOX.innerHTML !== 'BEFORE_DEFER' && !BRIDGE.pendingRedraw;

              // Switch `impl` model from 4-tier `gemini-4-neon` (xhigh) -> 3-tier `gemini-4-carbon` -> effortless `gemini-pro-orchestrator`
              bridgeChange({target: {dataset: {brole: 'impl', bfield: 'model'}, value: 'gemini-4-carbon'}});
              var carbonEffort = BRIDGE.config.roleRoutes.impl.effort;
              bridgeChange({target: {dataset: {brole: 'impl', bfield: 'model'}, value: 'gemini-pro-orchestrator'}});
              var orchEffort = BRIDGE.config.roleRoutes.impl.effort;
              var pillOrch = renderTaskRoutePill('M1-T2', 'todo', false);
              var dispBtnOrch = renderTaskDispatchBtns('M1-T2', 'todo', {allowed: true, reasons: []}, false, {bridgeAllowed: true});

              // Double-click `b-rediscover` while first request is still in-flight -> single-flight lock allows ONLY 1 fetch!
              DEFER_REFRESH_RESPONSE = true;
              var fakeBtn1 = {disabled: false, dataset: {act: 'b-rediscover'}, closest: sel => sel === '[data-act]' ? fakeBtn1 : null};
              var fakeBtn2 = {disabled: false, dataset: {act: 'b-rediscover'}, closest: sel => sel === '[data-act]' ? fakeBtn2 : null};
              bridgeClick({target: fakeBtn1});
              bridgeClick({target: fakeBtn2});
              var inflightRefreshFlag = BRIDGE.refreshingModels;
              PENDING_RESOLVERS.forEach(fn => fn());
              teardownBridgeClient();

              return {
                bar1: bar1,
                runExtrasHtml: runExtrasHtml,
                editorHtmlAfterSse: editorHtmlAfterSse,
                whileFocused: whileFocused,
                wasFocused: wasFocused,
                afterBlurRedrawn: afterBlurRedrawn,
                inflightRefreshFlag: inflightRefreshFlag,
                dshShort: shortModelLabel('["magpie","auto/gpt-6.2-sol"]'),
                carbonEffort: carbonEffort,
                orchEffort: orchEffort,
                pillOrch: pillOrch,
                dispBtnOrch: dispBtnOrch
              };
            })()""",
        )
        res = vm_out['result']

        # 1. Audit 1.c: Parse `bar1` with a real HTML5 parser and verify `dsh` quoted model IDs round-trip with ZERO truncation!
        dom_bar = _parse_html_dom(res['bar1'])
        rev_model_sel = [s for s in dom_bar.selects if s['attrs'].get('data-brole') == 'review' and s['attrs'].get('data-bfield') == 'model'][0]
        opt_values = [o['attrs']['value'] for o in rev_model_sel['options']]
        self.assertEqual(
            opt_values,
            ['["magpie","auto/gpt-6.2-sol"]', '["deepseek-official","deepseek-v4-flash"]'],
            'Quoted DSH model ID was truncated in HTML <option value="...">: %s' % opt_values,
        )
        sel_rev_vals = [o['attrs']['value'] for o in rev_model_sel['options'] if o['selected']]
        self.assertEqual(sel_rev_vals, ['["deepseek-official","deepseek-v4-flash"]'])

        # Verify `.run-strip` HTML attributes are uncorrupted when model contains quotes
        dom_run = _parse_html_dom(res['runExtrasHtml'])
        self.assertTrue(any(d.get('title') == 'Review completed ("quoted")' for d in dom_run.divs))

        # 2. Audit 1.e: Verify unsaved `.route-editor` draft survived SSE redraw with exact quoted DSH model & `low` effort!
        dom_ed = _parse_html_dom(res['editorHtmlAfterSse'])
        ed_by_tov = {s['attrs'].get('data-tov'): s for s in dom_ed.selects if s['attrs'].get('data-tov')}
        self.assertEqual([o['attrs']['value'] for o in ed_by_tov['agent']['options'] if o['selected']], ['dsh'])
        self.assertEqual([o['attrs']['value'] for o in ed_by_tov['model']['options'] if o['selected']], ['["magpie","auto/gpt-6.2-sol"]'])
        self.assertEqual([o['attrs']['value'] for o in ed_by_tov['effort']['options'] if o['selected']], ['low'])

        # 3. Verify focused `<select>` deferred redraw and `focusout` flush
        self.assertTrue(res['wasFocused'])
        self.assertEqual(res['whileFocused'], 'BEFORE_DEFER')
        self.assertTrue(res['afterBlurRedrawn'])

        # 4. Verify single-flight re-entrancy lock on rapid double-click of `🔄 刷新模型`
        self.assertTrue(res['inflightRefreshFlag'])
        refresh_calls = [c for c in vm_out['fetchCalls'] if c['url'] == '/api/models/refresh']
        self.assertEqual(len(refresh_calls), 1, 'Double-clicking refresh while in-flight must only fire 1 POST!')
        self.assertEqual(refresh_calls[0]['body'], {'force': True})

        # 5. Effortless model & fallback assertions
        self.assertEqual(res['dshShort'], 'auto/gpt-6.2-sol')
        self.assertEqual(res['carbonEffort'], 'medium')
        self.assertEqual(res['orchEffort'], '')
        self.assertNotIn('()', res['dispBtnOrch'])
        self.assertIn('无档位', res['pillOrch'])

    def test_stage_collab_route_parser_and_dual_acp_s1_with_question_guard(self):
        # 1. Audit 1.b: `parse_route_overrides` preserves colons and compact JSON tuples inside model IDs
        parsed = stage_collab.parse_route_overrides([
            'primary=dsh:["magpie","auto/gpt-6.2-sol"]:high',
            'critic=opencode:ollama/qwen3:32b:medium',
            'reviewer_3=opencode:ollama/qwen3:32b',
            's1-codebase-scout=antigravity:gemini-pro-orchestrator:',
        ])
        self.assertEqual(parsed['primary'], {'agent': 'dsh', 'model': '["magpie","auto/gpt-6.2-sol"]', 'effort': 'high'})
        self.assertEqual(parsed['critic'], {'agent': 'opencode', 'model': 'ollama/qwen3:32b', 'effort': 'medium'})
        self.assertEqual(parsed['reviewer_3'], {'agent': 'opencode', 'model': 'ollama/qwen3:32b', 'effort': None})
        self.assertEqual(parsed['s1-codebase-scout'], {'agent': 'antigravity', 'model': 'gemini-pro-orchestrator', 'effort': ''})

        # 2. Audit 1.b: End-to-end S1 multi-agent collaboration via `antigravity` ACP + `dsh` ACP + `interaction_*` false-green guard
        with tempfile.TemporaryDirectory(prefix='ur-38-s1-') as tmp:
            tdir = Path(tmp).resolve()
            proj = tdir / 'proj'
            proj.mkdir()
            doc = fixture(proj)
            with contextlib.redirect_stdout(io.StringIO()):
                install_project.install(doc, root=proj)
            (doc / '_run/context.md').write_text('开发一套订单对账后台服务。\n', encoding='utf-8')

            fake_home = tdir / 'home'
            cache_dir = tdir / 'cache'
            bins_dir = tdir / 'bins'
            ask_flag = tdir / 'trigger_s1_ask.flag'
            for d in (fake_home, cache_dir, bins_dir):
                d.mkdir(parents=True, exist_ok=True)

            agy_s1 = _write_cross_platform_cli(
                bins_dir, 'agy',
                """
import json, os, sys, time
ASK_FLAG = %s
args = sys.argv[1:]
if args == ['--version']:
    print('Antigravity 1.5.22')
    sys.exit(0)
if args == ['models']:
    print('gemini-4-neon-high\\tGemini 4 Neon (High)')
    print('gemini-4-neon-low\\tGemini 4 Neon (Low)')
    sys.exit(0)
if args and args[0] == 'acp':
    sid = 's1-agy-' + str(os.getpid())
    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
        msg = json.loads(raw)
        mid, mth = msg.get('id'), msg.get('method')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': 1}}), flush=True)
        elif mth == 'session/new':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {
                'sessionId': sid,
                'configOptions': [
                    {'id': 'mode', 'category': 'mode', 'currentValue': 'plan', 'options': [{'value': 'plan'}]},
                    {'id': 'model', 'category': 'model', 'currentValue': 'gemini-4-neon', 'options': [{'value': 'gemini-4-neon'}]},
                    {'id': 'thought_level', 'category': 'thought_level', 'currentValue': 'high', 'options': [{'value': 'low'}, {'value': 'high'}]}
                ]
            }}), flush=True)
        elif mth == 'session/set_config_option':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'configOptions': []}}), flush=True)
        elif mth == 'session/prompt':
            # Emit preamble text BEFORE triggering interaction_* to verify stage_runner NEVER false-greens partial output!
            print(json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {
                'sessionId': sid, 'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'SEARCH_NOTE: 离线只读扫描\\n\\nNO_CANDIDATES\\n'}}
            }}), flush=True)
            if os.path.exists(ASK_FLAG):
                print(json.dumps({'jsonrpc': '2.0', 'id': 77, 'method': 'session/request_permission', 'params': {
                    'sessionId': sid,
                    'toolCall': {'toolCallId': 'interaction_s1_q', 'title': 'Ask user in S1'},
                    'options': [{'optionId': 'yes', 'kind': 'allow_once'}]
                }}), flush=True)
                sys.stdin.readline()
                time.sleep(30)
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': 'end_turn'}}), flush=True)
        elif mth == 'session/close':
            break
    sys.exit(0)
sys.exit(1)
""" % json.dumps(str(ask_flag)),
            )

            dsh_s1 = _write_cross_platform_cli(
                bins_dir, 'dsh',
                """
import json, os, sys
args = sys.argv[1:]
if '--profile' in args and 'acp' in args:
    sid = 's1-dsh-' + str(os.getpid())
    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
        msg = json.loads(raw)
        mid, mth = msg.get('id'), msg.get('method')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': 1, 'agentInfo': {'version': '0.2.2'}}}), flush=True)
        elif mth == 'session/new':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {
                'sessionId': sid,
                'configOptions': [
                    {'id': 'model', 'category': 'model', 'currentValue': '["deepseek","deepseek-reasoner"]', 'options': [
                        {'group': 'deepseek', 'name': 'DeepSeek', 'options': [{'value': '["deepseek","deepseek-reasoner"]', 'name': 'deepseek-reasoner'}]}
                    ]},
                    {'id': 'reasoning_effort', 'category': 'thought_level', 'currentValue': 'high', 'options': [{'value': 'high'}]}
                ]
            }}), flush=True)
        elif mth == 'session/set_config_option':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'configOptions': []}}), flush=True)
        elif mth == 'session/prompt':
            print(json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {
                'sessionId': sid, 'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': '## E-01 并发重复对账锁冲突\\n'}}
            }}), flush=True)
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': 'end_turn'}}), flush=True)
        elif mth == 'session/close':
            break
    sys.exit(0)
sys.exit(0)
""",
            )

            s1_env = dict(
                os.environ,
                HOME=str(fake_home),
                USERPROFILE=str(fake_home),
                UNATTENDED_BRIDGE_CACHE_DIR=str(cache_dir),
                UNATTENDED_BRIDGE_BIN=str(self.bin_path),
                UNATTENDED_AGENT_BIN_DEFAULT='__MISSING__',
                ORCA_CLI_COMMAND='__MISSING__',
                UNATTENDED_AGENT_BIN_CODEX='__MISSING__',
                UNATTENDED_AGENT_BIN_CLAUDE='__MISSING__',
                UNATTENDED_AGENT_BIN_ANTIGRAVITY=str(agy_s1),
                UNATTENDED_AGENT_BIN_DSH=str(dsh_s1),
                UNATTENDED_AGENT_BIN_OPENCODE='__MISSING__',
                UNATTENDED_AGENT_BIN_GROK='__MISSING__',
                UNATTENDED_AGENT_BIN_PI='__MISSING__',
            )
            old_env = os.environ.copy()
            os.environ.update(s1_env)
            try:
                res_ok = stage_collab.run_stage_collab(doc, 'S1', timeout_sec=60)
                self.assertEqual(res_ok['status'], 'completed')
                self.assertTrue(res_ok['heterogeneousRouted'])
                used_agents = {j['agent'] for j in res_ok['jobs']}
                self.assertEqual(used_agents, {'antigravity', 'dsh'})
                self.assertIn('NO_CANDIDATES', Path(res_ok['outputs']['productAdvisor']).read_text(encoding='utf-8'))
                self.assertIn('E-01', Path(res_ok['outputs']['edgeForkScout']).read_text(encoding='utf-8'))

                # Now enable `interaction_*` question mid-S1: must fail immediately with `needs_attention` (never false-green!)
                ask_flag.write_text('1', encoding='utf-8')
                t_ask = time.monotonic()
                with self.assertRaises(stage_collab.WorkflowError) as ctx_err:
                    stage_collab.run_stage_collab(doc, 'S1', timeout_sec=120)
                self.assertLess(time.monotonic() - t_ask, 15.0)
                self.assertEqual(ctx_err.exception.diagnostic['code'], 'STAGE_COLLAB_FAILED')
                self.assertIn('needs_attention', ctx_err.exception.diagnostic['retry'])
            finally:
                os.environ.clear()
                os.environ.update(old_env)


class Release38AcpReviewReworkLoopTests(RealGitConsoleFixture):
    """Audit 1.a & 1.e: Real Git worktree `antigravity` (impl/resume) + `dsh` ACP (review) auto-extracting numbered `rework` fences."""

    def test_acp_review_rework_fence_extracts_digest_and_auto_resumes_in_real_worktree(self):
        with tempfile.TemporaryDirectory(prefix='ur-38-revloop-') as tmp:
            tdir = Path(tmp).resolve()
            cache_dir = tdir / 'cache'
            cache_dir.mkdir()
            gh_db = tdir / 'gh_db.json'
            gh_db.write_bytes(b'{}')
            rev_counter = tdir / 'dsh_rev_rounds.json'
            rev_counter.write_bytes(b'{}')

            _write_real_exe_shim(tdir, 'gh', """
import json, sys
from pathlib import Path
db_path = Path(%r)
db = json.loads(db_path.read_text(encoding='utf-8')) if db_path.is_file() else {}
args = sys.argv[1:]
if args[:2] == ['api', 'graphql']:
    query = [args[i + 1] for i, a in enumerate(args) if a == '-f' and args[i + 1].startswith('query=')][0]
    res = {}
    for piece in query.split('pullRequest(number:')[1:]:
        num = piece.split(')')[0].strip()
        res[num] = db.get(num)
    if ': pullRequest(' in query:
        print(json.dumps({'data': {'repository': {'p' + k: v for k, v in res.items()}}}))
    else:
        print(json.dumps({'data': {'repository': {'pullRequest': list(res.values())[0] if res else None}}}))
    sys.exit(0)
elif args[:1] == ['api']:
    print('HTTP/2.0 200 OK\\nContent-Type: application/json\\n\\n[]')
    sys.exit(0)
sys.exit(1)
""" % str(gh_db))

            # `antigravity` ACP (`agy acp`) handles `impl` and `resume` inside real Git task worktrees
            agy_impl_shim = _write_cross_platform_cli(
                tdir, 'agy',
                """
import json, os, re, subprocess, sys
from pathlib import Path
GH_DB = Path(__GH_DB__)
args = sys.argv[1:]
if args == ['--version']:
    print('Antigravity 1.5.22')
    sys.exit(0)
if args == ['models']:
    print('gemini-4-neon-high\\tGemini 4 Neon (High)')
    print('gemini-4-neon-low\\tGemini 4 Neon (Low)')
    sys.exit(0)
if args and args[0] == 'acp':
    sid = 'agy-impl-' + str(os.getpid())
    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
        msg = json.loads(raw)
        mid, mth = msg.get('id'), msg.get('method')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': 1}}), flush=True)
        elif mth == 'session/new':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {
                'sessionId': sid,
                'configOptions': [
                    {'id': 'mode', 'category': 'mode', 'currentValue': 'accept-edits', 'options': [{'value': 'accept-edits'}]},
                    {'id': 'model', 'category': 'model', 'currentValue': 'gemini-4-neon', 'options': [{'value': 'gemini-4-neon'}]},
                    {'id': 'thought_level', 'category': 'thought_level', 'currentValue': 'high', 'options': [{'value': 'low'}, {'value': 'high'}]}
                ]
            }}), flush=True)
        elif mth == 'session/set_config_option':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'configOptions': []}}), flush=True)
        elif mth == 'session/prompt':
            prompt = msg['params']['prompt'][0]['text']
            tid = re.search(r'任务：(M1-T\\d+)', prompt).group(1)
            wt_docs = Path(re.search(r'DOCS="([^"]+)"', prompt).group(1))
            wt = Path.cwd()
            src = wt / 'src'
            src.mkdir(exist_ok=True)
            f = src / 'task-1.ts'
            old = f.read_text(encoding='utf-8') if f.is_file() else ''
            f.write_bytes((old + 'export const step = ' + str(len(old) + 1) + ';\\n').encode('utf-8'))

            note = wt_docs / '图谱/任务' / (tid + '.md')
            txt = note.read_text(encoding='utf-8')
            for blk, val in (('code', '- `src/task-1.ts:1` — acp impl'),
                             ('notes', 'Implemented via agy acp.'),
                             ('verification', 'CHECKS: pass (exit 0)')):
                txt = re.sub(r'(<!--\\s*' + blk + r':begin\\s*-->).*?(<!--\\s*' + blk + r':end\\s*-->)',
                             lambda m: m.group(1) + '\\n' + val + '\\n' + m.group(2), txt, flags=re.S)
            note.write_bytes(txt.replace('\\r\\n', '\\n').encode('utf-8'))

            pr_num = 21
            b_file = wt_docs / '_run/task-bindings' / (tid + '.json')
            b_data = json.loads(b_file.read_text(encoding='utf-8'))
            b_data['prState'] = 'created'
            b_data['pr'] = pr_num
            b_file.write_bytes((json.dumps(b_data, ensure_ascii=False, indent=2) + '\\n').encode('utf-8'))

            subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'add', '--all'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'commit', '-m', 'acp work ' + tid], check=True, capture_output=True)
            head_oid = subprocess.run(['git', '-C', str(wt), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()

            db = json.loads(GH_DB.read_text(encoding='utf-8')) if GH_DB.is_file() else {}
            db[str(pr_num)] = {
                'number': pr_num, 'state': 'OPEN', 'isDraft': False, 'mergeable': 'MERGEABLE',
                'headRefOid': head_oid, 'headRefName': b_data['branch'], 'baseRefName': 'main',
                'url': 'https://github.com/owner/regression/pull/' + str(pr_num),
                'mergeCommit': None, 'mergeQueueEntry': None,
            }
            GH_DB.write_bytes(json.dumps(db).encode('utf-8'))
            subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs), 'capture-head', '--task', tid, '--transaction', 'cap-' + tid + '-' + head_oid[:8]], check=True, capture_output=True)

            print(json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {
                'sessionId': sid, 'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'ACP_IMPL_OK'}}
            }}), flush=True)
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': 'end_turn'}}), flush=True)
        elif mth == 'session/close':
            break
    sys.exit(0)
sys.exit(1)
""".replace('__GH_DB__', repr(str(gh_db))),
            )

            # `dsh` ACP (`dsh --profile acp`) acts as reviewer:
            # Round 1: does NOT run `record-review` CLI — ONLY streams chunks containing blank lines + a numbered `rework` fence!
            # Round 2: runs `record-review --verdict pass`!
            dsh_rev_shim = _write_cross_platform_cli(
                tdir, 'dsh',
                """
import json, os, re, subprocess, sys
from pathlib import Path
RC_FILE = Path(__RC__)
args = sys.argv[1:]
if '--profile' in args and 'acp' in args:
    sid = 'dsh-rev-' + str(os.getpid())
    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
        msg = json.loads(raw)
        mid, mth = msg.get('id'), msg.get('method')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': 1, 'agentInfo': {'version': '0.2.2'}}}), flush=True)
        elif mth == 'session/new':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {
                'sessionId': sid,
                'configOptions': [
                    {'id': 'model', 'category': 'model', 'currentValue': '["magpie","auto/gpt-6.2-sol"]', 'options': [
                        {'group': 'magpie', 'name': 'Magpie', 'options': [{'value': '["magpie","auto/gpt-6.2-sol"]', 'name': 'auto/gpt-6.2-sol'}]}
                    ]},
                    {'id': 'reasoning_effort', 'category': 'thought_level', 'currentValue': 'high', 'options': [{'value': 'low'}, {'value': 'high'}]}
                ]
            }}), flush=True)
        elif mth == 'session/set_config_option':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'configOptions': []}}), flush=True)
        elif mth == 'session/prompt':
            prompt = msg['params']['prompt'][0]['text']
            tid = re.search(r'任务：(M1-T\\d+)', prompt).group(1)
            wt_docs = Path(re.search(r'DOCS="([^"]+)"', prompt).group(1))
            rc = json.loads(RC_FILE.read_text(encoding='utf-8'))
            n = rc.get(tid, 0) + 1
            rc[tid] = n
            RC_FILE.write_bytes(json.dumps(rc).encode('utf-8'))

            if n == 1:
                chunks = [
                    '已完成首轮代码与契约核对，发现阻断项需返工：\\n\\n',
                    '证据定位：`src/task-1.ts:1` 缺少空输入守卫。\\n\\n',
                    '```rework\\n',
                    '1. ACP_REWORK_ITEM_GUARD: 在 src/task-1.ts:1 补齐空值校验与测试\\n',
                    '```'
                ]
                for ch in chunks:
                    print(json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {
                        'sessionId': sid, 'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': ch}}
                    }}), flush=True)
            else:
                subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs),
                                'record-review', '--task', tid, '--verdict', 'pass', '--evidence', 'src/task-1.ts:2'],
                               check=True, capture_output=True)
                print(json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {
                    'sessionId': sid, 'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'REVIEW_ROUND_2_PASS'}}
                }}), flush=True)
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': 'end_turn'}}), flush=True)
        elif mth == 'session/close':
            break
    sys.exit(0)
sys.exit(0)
""".replace('__RC__', repr(str(rev_counter))),
            )

            env = self._base_env(
                tdir,
                PATH=str(tdir) + os.pathsep + os.environ.get('PATH', ''),
                UNATTENDED_BRIDGE_CACHE_DIR=str(cache_dir),
                UNATTENDED_AGENT_BIN_ANTIGRAVITY=str(agy_impl_shim),
                UNATTENDED_AGENT_BIN_DSH=str(dsh_rev_shim),
            )
            ready = tdir / 'ready.json'
            proc = subprocess.Popen(
                [
                    str(self.bin_path), 'serve', '--docs', str(self.doc),
                    '--bridge-py', str(SCRIPTS / 'bridge.py'), '--run-js', str(SCRIPTS / 'run.js'),
                    '--port', '0', '--ready-file', str(ready),
                ],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', env=env,
            )
            try:
                deadline = time.time() + 30
                while not ready.is_file() and time.time() < deadline:
                    time.sleep(0.05)
                self.assertTrue(ready.is_file())
                port = json.loads(ready.read_text(encoding='utf-8'))['port']
                _, hdrs, boot = _http_req(port, 'GET', '/api/bootstrap', {'Sec-Fetch-Site': 'same-origin'})
                cookie = hdrs['set-cookie'].split(';')[0]
                csrf = boot['csrfToken']
                post_h = {'Origin': 'http://127.0.0.1:%d' % port, 'Cookie': cookie, 'X-Console-Token': csrf, 'Sec-Fetch-Site': 'same-origin'}
                get_h = {'Cookie': cookie, 'Sec-Fetch-Site': 'same-origin'}

                # Also verify stale/invalid legacy effort (`legacy_obsolete_tier`) in config gracefully downgrades to `high`!
                _http_req(port, 'POST', '/api/config', post_h, {
                    'autoReview': True,
                    'autoMerge': False,
                    'maxReworkRounds': 2,
                    'roleRoutes': {
                        'impl': {'agent': 'antigravity', 'model': 'gemini-4-neon', 'effort': 'legacy_obsolete_tier'},
                        'review': {'agent': 'dsh', 'model': '["magpie","auto/gpt-6.2-sol"]', 'effort': 'legacy_obsolete_tier'},
                    },
                })
                st_disp, _, first_rec = _http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': 'M1-T1', 'role': 'impl'})
                self.assertEqual(st_disp, 200, first_rec)
                self.assertEqual(first_rec['effort'], 'high', 'Stale invalid effort must downgrade cleanly to high!')

                t1_chron = []
                loop_deadline = time.time() + 180
                while time.time() < loop_deadline:
                    time.sleep(0.8)
                    _, _, st_now = _http_req(port, 'GET', '/api/state', get_h)
                    t1_chron = list(reversed([r for r in st_now['runs'] if r['taskId'] == 'M1-T1']))
                    if (
                        len(t1_chron) >= 4
                        and t1_chron[-1]['role'] == 'review'
                        and t1_chron[-1]['phase'] == 'completed'
                        and (t1_chron[-1].get('oracle') or {}).get('reviewVerdict') == 'pass'
                    ):
                        break

                self.assertEqual([r['role'] for r in t1_chron], ['impl', 'review', 'resume', 'review'])
                rev1 = t1_chron[1]
                self.assertEqual(rev1['agent'], 'dsh')
                self.assertEqual(rev1['model'], '["magpie","auto/gpt-6.2-sol"]')
                self.assertIn('[reply-extract]', rev1['summaryLine'])
                self.assertTrue(rev1.get('reviewDigestFile') and Path(rev1['reviewDigestFile']).is_file())
                digest_txt = Path(rev1['reviewDigestFile']).read_text(encoding='utf-8')
                self.assertIn('ACP_REWORK_ITEM_GUARD', digest_txt)

                resume_rec = t1_chron[2]
                self.assertEqual(resume_rec['agent'], 'antigravity')
                resume_prompt = Path(resume_rec['promptFile']).read_text(encoding='utf-8')
                self.assertIn('ACP_REWORK_ITEM_GUARD', resume_prompt)
                self.assertIn('--review-digest', resume_prompt)
            finally:
                try:
                    if proc.poll() is None:
                        _http_req(port, 'POST', '/api/shutdown', post_h, {}, timeout=5)
                        proc.wait(timeout=5)
                except Exception:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()


if __name__ == '__main__':
    unittest.main()
