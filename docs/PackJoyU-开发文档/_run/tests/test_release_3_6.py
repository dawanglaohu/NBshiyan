#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.6.0 综合回归套件：
1) 离线 index.html 一键唤醒 URL 生成（含中文与空格路径单次编码）与在线页「关闭服务」零请求收口；
2) 独立无黑框启动器 `unattended-open` 的严格参数防注入校验、四标记校验与跨语言信任白名单匹配；
3) `bridge.py open` 单实例端口复用、并发排他锁、僵尸锁/残旧 bridge.json 恢复、`/api/health` 同源守卫与退出清理；
4) `register-protocol` / `unregister-protocol` 用户级协议注册注销与 `trust` / `untrust` 白名单往返；
5) `build_docs.py` 同级纯 ASCII 双击启动脚本 (`open-console.cmd` / `.command` / `.sh`) 生成与实跑。
"""
import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import fixture, hc, SCRIPTS
import bridge
import install_project
import maintain_docs


def _run_bridge_cli(env, *args, cwd=None, timeout=60):
    cmd = [sys.executable, '-B', str(SCRIPTS / 'bridge.py')] + [str(a) for a in args]
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=timeout,
    )


def _http_req(port, method, path, headers=None, body=None, timeout=15):
    conn = http.client.HTTPConnection('127.0.0.1', int(port), timeout=timeout)
    try:
        hdrs = {'Host': '127.0.0.1:%d' % int(port), 'Connection': 'close'}
        if headers:
            hdrs.update(headers)
        payload = json.dumps(body).encode('utf-8') if isinstance(body, (dict, list)) else body
        conn.request(method, path, body=payload, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read().decode('utf-8', errors='replace')
        res_hdrs = {k.lower(): v for k, v in resp.getheaders()}
        try:
            parsed = json.loads(raw) if raw else {}
        except Exception:
            parsed = raw
        return resp.status, res_hdrs, parsed
    finally:
        conn.close()


def _shutdown_bridge_http(port):
    try:
        st, hdrs, boot = _http_req(port, 'GET', '/api/bootstrap', headers={'Sec-Fetch-Site': 'same-origin'})
        if st != 200 or not isinstance(boot, dict) or not boot.get('csrfToken'):
            return False
        cookie = hdrs.get('set-cookie', '').split(';', 1)[0]
        st2, _, data2 = _http_req(
            port,
            'POST',
            '/api/shutdown',
            headers={
                'Origin': 'http://127.0.0.1:%d' % int(port),
                'Sec-Fetch-Site': 'same-origin',
                'Cookie': cookie,
                'X-Console-Token': boot['csrfToken'],
                'Content-Type': 'application/json',
            },
            body={},
        )
        return st2 == 200 and isinstance(data2, dict) and data2.get('stopped') is True
    except Exception:
        return False


def _kill_pid_best_effort(pid):
    if not pid:
        return
    try:
        if os.name == 'nt':
            subprocess.run(
                ['taskkill', '/T', '/F', '/PID', str(pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=0x08000000,
                timeout=5,
            )
        else:
            os.kill(int(pid), 9)
    except Exception:
        pass


def _make_installed_docs(base_dir, root_name):
    """Create a minimal installed & built docs directory directly under a Chinese + space project root."""
    project_root = Path(base_dir) / root_name
    project_root.mkdir(parents=True, exist_ok=True)
    docs_dir = fixture(project_root)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        install_project.install(docs_dir, project_root)
        maintain_docs.build(docs_dir, delivery_mode='draft')
    return project_root, docs_dir, buf.getvalue()


class ConsoleOfflineAndShutdownTests(unittest.TestCase):
    def _eval_console(self, js_snippet):
        console_path = str((SCRIPTS / 'console.js').resolve())
        driver = (
            'const fs = require("fs");\n'
            'const vm = require("vm");\n'
            'const code = fs.readFileSync(' + json.dumps(console_path) + ', "utf8");\n'
            + js_snippet + '\n'
        )
        proc = subprocess.run(
            ['node'],
            input=driver,
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, 'node eval failed: stdout=%s stderr=%s' % (proc.stdout, proc.stderr))
        return json.loads(proc.stdout.strip())

    def test_offline_protocol_url_handles_windows_chinese_space_and_unix_paths(self):
        res = self._eval_console(r'''
function runCase(locObj) {
  const ctx = {
    C: {},
    location: locObj,
    HDOCS: "docs",
    esc: (s) => String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"),
    console,
  };
  vm.createContext(ctx);
  vm.runInContext(code, ctx);
  return {
    dir: ctx.offlineDocsDir(),
    url: ctx.protocolOpenUrl(),
    bar: ctx.renderBridgeBar(),
  };
}
const winCn = runCase({
  protocol: "file:",
  host: "",
  pathname: "/D:/xiangmu/BTC/docs/AI%E8%87%AA%E5%8A%A8%E4%BA%A4%E6%98%93%E7%B3%BB%E7%BB%9F-%E5%BC%80%E5%8F%91%E6%96%87%E6%A1%A3%20v2/index.html"
});
const unixCn = runCase({
  protocol: "file:",
  host: "",
  pathname: "/home/dev/AI%20%E6%96%87%E6%A1%A3/index.html"
});
const unc = runCase({
  protocol: "file:",
  host: "fileserver",
  pathname: "/share/docs/index.html"
});
const httpMode = runCase({
  protocol: "http:",
  host: "127.0.0.1:18888",
  pathname: "/"
});
const doublePct = runCase({
  protocol: "file:",
  host: "",
  pathname: "/D:/docs/bad%2520dir/index.html"
});
console.log(JSON.stringify({winCn, unixCn, unc, httpMode, doublePct}));
''')
        self.assertEqual(res['winCn']['dir'], 'D:/xiangmu/BTC/docs/AI自动交易系统-开发文档 v2')
        self.assertEqual(
            res['winCn']['url'],
            'unattended://open?docs=' + quote('D:/xiangmu/BTC/docs/AI自动交易系统-开发文档 v2', safe=''),
        )
        self.assertNotIn('%25', res['winCn']['url'])
        self.assertIn('data-act="b-protocol"', res['winCn']['bar'])
        self.assertIn('href="' + res['winCn']['url'] + '"', res['winCn']['bar'])
        self.assertIn('data-act="b-copycmd"', res['winCn']['bar'])

        self.assertEqual(res['unixCn']['dir'], '/home/dev/AI 文档')
        self.assertEqual(res['unixCn']['url'], 'unattended://open?docs=' + quote('/home/dev/AI 文档', safe=''))

        self.assertIsNone(res['unc']['dir'])
        self.assertIsNone(res['unc']['url'])
        self.assertNotIn('data-act="b-protocol"', res['unc']['bar'])

        self.assertIsNone(res['httpMode']['dir'])
        self.assertIsNone(res['httpMode']['url'])

        self.assertIsNone(res['doublePct']['dir'])
        self.assertIsNone(res['doublePct']['url'])

    def test_online_shutdown_closes_sse_and_blocks_subsequent_fetches(self):
        res = self._eval_console(r'''
const fetchCalls = [];
let esClosed = false;
let timerCleared = false;
let confirmMsg = null;
let refreshCount = 0;

const ctx = {
  C: {},
  document: { getElementById: () => null },
  location: { protocol: "http:", host: "127.0.0.1:19999", pathname: "/" },
  HDOCS: "docs",
  esc: (s) => String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"),
  confirm: (m) => { confirmMsg = m; return true; },
  clearInterval: (id) => { if (id === 42) timerCleared = true; },
  fetch: (path, opts) => {
    fetchCalls.push({ path, method: opts && opts.method, esClosedBeforeFetch: esClosed, timerClearedBeforeFetch: timerCleared });
    return {
      then: (fn) => {
        fn({ ok: true, status: 200, json: () => ({ then: (jfn) => { jfn({ stopped: true }); return { catch: () => {} }; } }) });
        return { catch: () => {} };
      }
    };
  },
  console,
};
vm.createContext(ctx);
vm.runInContext(code, ctx);
ctx.refreshHand = () => { refreshCount += 1; };
ctx.BRIDGE.connected = true;
ctx.BRIDGE.csrf = "tok123";
ctx.BRIDGE.config = { roleRoutes: { impl: { agent: "claude", model: "sonnet", effort: "high" } }, maxConcurrency: 2, maxReworkRounds: 1 };
ctx.BRIDGE.discovery = { orca: { installed: false, running: false }, agents: [{ id: "claude", displayName: "Claude", installed: true, authenticated: true, models: [{ id: "sonnet" }], effortLevels: ["high"], defaultModel: "sonnet", defaultEffort: "high" }] };
ctx.BRIDGE.autopilot = { active: false };
ctx.BRIDGE.runs = [{ runId: "r1", taskId: "M1-T1", phase: "running" }];
ctx.BRIDGE.openLogs = { r1: { open: true, offset: 0, text: "" } };
ctx.BRIDGE.es = { close: () => { esClosed = true; } };
ctx.BRIDGE.logTimer = 42;

const onlineBar = ctx.renderBridgeBar();
const fakeBtn = { dataset: { act: "b-shutdown" }, disabled: false };
const fakeEv = { target: { closest: (sel) => (sel === "[data-act]" ? fakeBtn : null) } };
const handled = ctx.bridgeClick(fakeEv);

// After shutdown, any further fetch or pollOpenLogs must be suppressed (zero network calls)
ctx.pollOpenLogs();
ctx.bridgeFetch("/api/state", "GET", null, () => {});
const afterBar = ctx.renderBridgeBar();

console.log(JSON.stringify({
  hasShutdownBtn: onlineBar.includes('data-act="b-shutdown"'),
  handled,
  confirmMsg,
  esClosed,
  timerCleared,
  fetchCalls,
  isOnlineAfter: ctx.isBridgeOnline(),
  isShutdownAfter: ctx.BRIDGE.shutdown,
  refreshCount,
  afterBar,
}));
''')
        self.assertTrue(res['hasShutdownBtn'])
        self.assertTrue(res['handled'])
        self.assertIn('1 个任务正在运行中', res['confirmMsg'])
        self.assertTrue(res['esClosed'])
        self.assertTrue(res['timerCleared'])
        self.assertEqual(len(res['fetchCalls']), 1)
        self.assertEqual(res['fetchCalls'][0]['path'], '/api/shutdown')
        self.assertEqual(res['fetchCalls'][0]['method'], 'POST')
        self.assertTrue(res['fetchCalls'][0]['esClosedBeforeFetch'])
        self.assertTrue(res['fetchCalls'][0]['timerClearedBeforeFetch'])
        self.assertFalse(res['isOnlineAfter'])
        self.assertTrue(res['isShutdownAfter'])
        self.assertIn('服务已关闭', res['afterBar'])


class NativeProtocolAndLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge_bin = bridge.ensure_bridge_binary()
        cls.open_bin = bridge.ensure_open_launcher()

    def _base_env(self, cache_dir):
        env = dict(os.environ)
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        env['UNATTENDED_NO_BROWSER'] = '1'
        env['UNATTENDED_BRIDGE_CACHE_DIR'] = str(cache_dir)
        env['UNATTENDED_BRIDGE_BIN'] = str(self.bridge_bin)
        env['UNATTENDED_OPEN_BIN'] = str(self.open_bin)
        env['UNATTENDED_AGENT_BIN_DEFAULT'] = '__MISSING__'
        env['ORCA_CLI_COMMAND'] = '__MISSING__'
        for k in ('CODEX', 'CLAUDE', 'ANTIGRAVITY', 'DSH', 'OPENCODE', 'GROK', 'PI'):
            env['UNATTENDED_AGENT_BIN_' + k] = '__MISSING__'
        return env

    def _invoke_open_bin(self, env, url_args, dry_run=True):
        with tempfile.NamedTemporaryFile(prefix='ur-open-res-', suffix='.json', delete=False) as tf:
            res_file = Path(tf.name)
        try:
            run_env = dict(env)
            run_env['UNATTENDED_OPEN_RESULT_FILE'] = str(res_file)
            run_env['UNATTENDED_OPEN_NO_DIALOG'] = '1'
            if dry_run:
                run_env['UNATTENDED_OPEN_DRY_RUN'] = '1'
            else:
                run_env.pop('UNATTENDED_OPEN_DRY_RUN', None)
            proc = subprocess.run(
                [str(self.open_bin)] + list(url_args),
                env=run_env,
                capture_output=True,
                timeout=30,
            )
            data = json.loads(res_file.read_text(encoding='utf-8')) if res_file.is_file() and res_file.stat().st_size > 0 else {}
            return proc.returncode, data
        finally:
            try:
                res_file.unlink()
            except OSError:
                pass

    def test_unattended_open_rejects_injections_and_matches_python_trust_allowlist_on_chinese_space_dir(self):
        with tempfile.TemporaryDirectory(prefix='ur-36-open-') as tmp:
            cache_dir = Path(tmp) / 'cache'
            env = self._base_env(cache_dir)
            _, docs_dir, install_out = _make_installed_docs(tmp, '项目 空格A')

            # Verify version & install guidance
            self.assertEqual(hc.VERSION, '3.11.3')
            self.assertIn('test_release_3_6.py', install_project.TESTS)
            self.assertIn('register-protocol', install_out)

            # 1. Invalid inputs rejected with exit code 2
            bad_cases = [
                ([], 'BAD_ARGC'),
                (['unattended://open?docs=/a', 'extra'], 'BAD_ARGC'),
                (['Unattended://open?docs=' + quote(str(docs_dir), safe='')], 'INVALID_PREFIX'),
                (['unattended://exec?docs=' + quote(str(docs_dir), safe='')], 'INVALID_PREFIX'),
                (['unattended://open?docs=' + quote(str(docs_dir), safe='') + '&evil=1'], 'UNEXPECTED_QUERY_KEY'),
                (['unattended://open?docs=' + quote(str(docs_dir), safe='') + '#frag'], 'FRAGMENT_FORBIDDEN'),
                (['unattended://open?docs=' + 'a' * 2100], 'URL_TOO_LONG'),
                (['unattended://open?docs=' + quote(str(docs_dir), safe='').replace('%20', '%2520')], 'DOUBLE_ENCODING_FORBIDDEN'),
                (['unattended://open?docs=' + quote(str(docs_dir), safe='') + '%0A'], 'CONTROL_CHAR_FORBIDDEN'),
                (['unattended://open?docs=' + quote(r'\\server\share\docs', safe='')], 'UNC_PATH_FORBIDDEN'),
                (['unattended://open?docs=' + quote(r'\\?\C:\docs', safe='')], 'DEVICE_PATH_FORBIDDEN'),
                (['unattended://open?docs=' + quote(str(docs_dir) + '/../other', safe='')], 'PARENT_TRAVERSAL_FORBIDDEN'),
            ]
            for argv, expected_code in bad_cases:
                rc, payload = self._invoke_open_bin(env, argv, dry_run=True)
                self.assertEqual(rc, 2, 'case %s returned %s (%s)' % (expected_code, rc, payload))
                self.assertEqual(payload.get('code'), expected_code, 'payload=%s' % payload)

            # Missing markers directory rejected with exit code 2
            empty_dir = Path(tmp) / '空目录 缺标记'
            empty_dir.mkdir(parents=True)
            rc_empty, p_empty = self._invoke_open_bin(
                env, ['unattended://open?docs=' + quote(str(empty_dir), safe='')], dry_run=True
            )
            self.assertEqual(rc_empty, 2)
            self.assertEqual(p_empty.get('code'), 'MISSING_DOCS_MARKERS')

            # 2. Valid Chinese + space dir NOT in trust allowlist -> exit code 3 with full path + trust command
            valid_url = 'unattended://open?docs=' + quote(str(docs_dir), safe='')
            rc_untrusted, p_untrusted = self._invoke_open_bin(env, [valid_url], dry_run=True)
            self.assertEqual(rc_untrusted, 3)
            self.assertEqual(p_untrusted.get('code'), 'UNTRUSTED_DOCS_DIR')
            self.assertIn(str(docs_dir.resolve()), p_untrusted.get('dialogBody', ''))
            self.assertIn('trust', p_untrusted.get('trustCommand', ''))

            # 3. Trust via Python `bridge.py trust` -> Rust `unattended-open` matches exact canonical key!
            r_trust = _run_bridge_cli(env, str(docs_dir), 'trust')
            self.assertEqual(r_trust.returncode, 0, r_trust.stderr)
            trust_res = json.loads(r_trust.stdout)
            self.assertTrue(trust_res['trusted'])

            rc_ok, p_ok = self._invoke_open_bin(env, [valid_url], dry_run=True)
            self.assertEqual(rc_ok, 0, 'expected 0 after trust, got %s' % p_ok)
            self.assertEqual(p_ok.get('code'), 'DRY_RUN_OK')
            self.assertEqual(p_ok.get('canonicalKey'), trust_res['path'])
            self.assertEqual(p_ok['command'][0], 'node')
            self.assertEqual(p_ok['command'][2], 'bridge.py')
            self.assertEqual(p_ok['command'][4], 'open')

            # Also verify URL built from forward-slash Windows style (exactly what console.js emits!)
            fwd_docs = str(docs_dir).replace('\\', '/')
            fwd_url = 'unattended://open?docs=' + quote(fwd_docs, safe='')
            rc_fwd, p_fwd = self._invoke_open_bin(env, [fwd_url], dry_run=True)
            self.assertEqual(rc_fwd, 0, 'forward-slash URL failed: %s' % p_fwd)
            self.assertEqual(p_fwd.get('canonicalKey'), trust_res['path'])

            # 4. Untrust via Python `bridge.py untrust` -> Rust rejects again with exit 3
            r_untrust = _run_bridge_cli(env, str(docs_dir), 'untrust')
            self.assertEqual(r_untrust.returncode, 0, r_untrust.stderr)
            self.assertTrue(json.loads(r_untrust.stdout)['removed'])
            rc_after, p_after = self._invoke_open_bin(env, [valid_url], dry_run=True)
            self.assertEqual(rc_after, 3)
            self.assertEqual(p_after.get('code'), 'UNTRUSTED_DOCS_DIR')

    def test_single_instance_open_health_concurrency_stale_recovery_and_shutdown(self):
        with tempfile.TemporaryDirectory(prefix='ur-36-life-') as tmp:
            cache_dir = Path(tmp) / 'cache'
            env = self._base_env(cache_dir)
            _, docs_dir, _ = _make_installed_docs(tmp, '项目 空格B')
            ready_file = docs_dir / '_run/local/bridge.json'
            lock_file = docs_dir / '_run/local/bridge.lock'
            expected_id = bridge.docs_id(docs_dir)
            launched_pids = set()
            launched_ports = set()

            try:
                # 0. Missing-marker dir fails with exit 2
                empty_dir = Path(tmp) / 'no-markers'
                empty_dir.mkdir()
                r_bad = _run_bridge_cli(env, str(empty_dir), 'open', '--no-browser')
                self.assertEqual(r_bad.returncode, 2)

                # 1. Cold start via `bridge.py open --no-browser`
                r1 = _run_bridge_cli(env, str(docs_dir), 'open', '--no-browser')
                self.assertEqual(r1.returncode, 0, r1.stderr)
                d1 = json.loads(r1.stdout)
                self.assertEqual(d1['status'], 'started')
                self.assertFalse(d1['reused'])
                self.assertEqual(d1['docsId'], expected_id)
                launched_pids.add(d1['pid'])
                launched_ports.add(d1['port'])

                # 2. `/api/health` without cookie succeeds, returns exact Python docsId, blocks Origin: null & cross-site
                st_h, hdrs_h, body_h = _http_req(d1['port'], 'GET', '/api/health')
                self.assertEqual(st_h, 200)
                self.assertNotIn('set-cookie', hdrs_h)
                self.assertEqual(body_h['app'], 'unattended-bridge')
                self.assertEqual(body_h['version'], '3.11.3')
                self.assertEqual(body_h['docsId'], expected_id)
                self.assertNotIn('csrfToken', body_h)

                st_null, _, body_null = _http_req(d1['port'], 'GET', '/api/health', headers={'Origin': 'null'})
                self.assertEqual(st_null, 403)
                self.assertEqual(body_null.get('error'), 'ORIGIN_MISMATCH')

                st_xs, _, body_xs = _http_req(d1['port'], 'GET', '/api/health', headers={'Sec-Fetch-Site': 'cross-site'})
                self.assertEqual(st_xs, 403)
                self.assertEqual(body_xs.get('error'), 'CROSS_SITE_FETCH_BLOCKED')

                # 3. Second `open` reuses exact same port & pid
                r2 = _run_bridge_cli(env, str(docs_dir), 'open', '--no-browser')
                self.assertEqual(r2.returncode, 0, r2.stderr)
                d2 = json.loads(r2.stdout)
                self.assertEqual(d2['status'], 'reused')
                self.assertTrue(d2['reused'])
                self.assertEqual(d2['port'], d1['port'])
                self.assertEqual(d2['pid'], d1['pid'])

                # 4. Graceful shutdown removes ready_file
                self.assertTrue(_shutdown_bridge_http(d1['port']))
                deadline = time.monotonic() + 8.0
                while ready_file.exists() and time.monotonic() < deadline:
                    time.sleep(0.1)
                self.assertFalse(ready_file.exists(), 'bridge.json should be cleaned after shutdown')

                # 5. Stale dead-PID lock + dead-port bridge.json recovery
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.bind(('127.0.0.1', 0))
                dead_port = sock.getsockname()[1]
                sock.close()
                ready_file.parent.mkdir(parents=True, exist_ok=True)
                ready_file.write_text(json.dumps({'host': '127.0.0.1', 'port': dead_port, 'pid': 999999}), encoding='utf-8')
                lock_file.write_text(json.dumps({'pid': 999999, 'startedAt': time.time()}), encoding='utf-8')

                r3 = _run_bridge_cli(env, str(docs_dir), 'open', '--no-browser')
                self.assertEqual(r3.returncode, 0, r3.stderr)
                d3 = json.loads(r3.stdout)
                self.assertEqual(d3['status'], 'started')
                self.assertNotEqual(d3['port'], dead_port)
                launched_pids.add(d3['pid'])
                launched_ports.add(d3['port'])
                self.assertTrue(_shutdown_bridge_http(d3['port']))
                deadline = time.monotonic() + 8.0
                while ready_file.exists() and time.monotonic() < deadline:
                    time.sleep(0.1)

                # 6. Concurrent `open` calls converge to ONE instance (one started, one reused)
                cmd = [sys.executable, '-B', str(SCRIPTS / 'bridge.py'), str(docs_dir), 'open', '--no-browser']
                p_a = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8')
                p_b = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8')
                out_a, err_a = p_a.communicate(timeout=45)
                out_b, err_b = p_b.communicate(timeout=45)
                self.assertEqual(p_a.returncode, 0, err_a)
                self.assertEqual(p_b.returncode, 0, err_b)
                da = json.loads(out_a)
                db = json.loads(out_b)
                self.assertEqual(da['port'], db['port'])
                self.assertEqual(da['pid'], db['pid'])
                self.assertEqual(sorted([da['status'], db['status']]), ['reused', 'started'])
                launched_pids.add(da['pid'])
                launched_ports.add(da['port'])
                self.assertTrue(_shutdown_bridge_http(da['port']))
                deadline = time.monotonic() + 8.0
                while ready_file.exists() and time.monotonic() < deadline:
                    time.sleep(0.1)
            finally:
                for p in launched_ports:
                    _shutdown_bridge_http(p)
                for pid in launched_pids:
                    _kill_pid_best_effort(pid)

    def test_sibling_launchers_and_protocol_registration_roundtrip(self):
        with tempfile.TemporaryDirectory(prefix='ur-36-reg-') as tmp:
            cache_dir = Path(tmp) / 'cache'
            xdg_data = Path(tmp) / 'xdg-data'
            env = self._base_env(cache_dir)
            env['XDG_DATA_HOME'] = str(xdg_data)
            _, docs_dir, _ = _make_installed_docs(tmp, '项目 空格C')
            launched_ports = set()
            launched_pids = set()

            # 1. Verify sibling launcher files produced by build_docs.py
            for name in ('open-console.cmd', 'open-console.command', 'open-console.sh'):
                self.assertIn(name, maintain_docs.BUILD_OUTPUTS)
                p = docs_dir / name
                self.assertTrue(p.is_file(), 'missing sibling launcher: %s' % name)
                raw = p.read_bytes()
                # Strictly pure ASCII and zero host absolute paths
                text = raw.decode('ascii')
                self.assertIn('open --trust-here', text)
                self.assertNotIn(str(docs_dir), text)
                if name.endswith('.cmd'):
                    self.assertIn(b'\r\n', raw)
                    self.assertNotIn(b'\n', raw.replace(b'\r\n', b''))
                else:
                    self.assertNotIn(b'\r', raw)
                    if os.name != 'nt':
                        self.assertTrue(bool(p.stat().st_mode & 0o111))

            # 2. Execute the real sibling launcher script for the current OS
            try:
                if os.name == 'nt':
                    proc = subprocess.run(
                        ['cmd.exe', '/c', str(docs_dir / 'open-console.cmd')],
                        env=env,
                        capture_output=True,
                        text=True,
                        encoding='utf-8',
                        errors='replace',
                        timeout=45,
                    )
                else:
                    proc = subprocess.run(
                        ['sh', str(docs_dir / 'open-console.sh')],
                        env=env,
                        capture_output=True,
                        text=True,
                        encoding='utf-8',
                        errors='replace',
                        timeout=45,
                    )
                self.assertEqual(proc.returncode, 0, 'stdout=%s stderr=%s' % (proc.stdout, proc.stderr))
                opened = json.loads(proc.stdout.strip().splitlines()[-1])
                self.assertEqual(opened['status'], 'started')
                launched_ports.add(opened['port'])
                launched_pids.add(opened['pid'])
                # `--trust-here` must have added docs_dir to trusted-docs.json
                trust_json = json.loads((cache_dir / 'trusted-docs.json').read_text(encoding='utf-8'))
                self.assertEqual(trust_json['schemaVersion'], 1)
                self.assertEqual(len(trust_json['docs']), 1)
            finally:
                for p in launched_ports:
                    _shutdown_bridge_http(p)
                for pid in launched_pids:
                    _kill_pid_best_effort(pid)

            # 3. Protocol registration & unregistration using an isolated test scheme
            test_scheme = 'unattended-ut-%d' % os.getpid()
            r_bad_scheme = _run_bridge_cli(env, str(docs_dir), 'register-protocol', '--scheme', '../BAD')
            self.assertEqual(r_bad_scheme.returncode, 2)

            # Verify macOS asset generator on all platforms
            mac_assets = bridge._macos_protocol_assets('unattended', Path('/Users/demo/Library/Caches/unattended-run/bin/unattended-open'))
            self.assertEqual(mac_assets['appName'], 'UnattendedRun.app')
            self.assertIn('on open location this_URL', mac_assets['applescript'])

            try:
                r_reg = _run_bridge_cli(env, str(docs_dir), 'register-protocol', '--scheme', test_scheme)
                self.assertEqual(r_reg.returncode, 0, r_reg.stderr)
                reg = json.loads(r_reg.stdout)
                self.assertEqual(reg['status'], 'registered')
                stable_launcher = Path(reg['launcher'])
                self.assertTrue(stable_launcher.is_file())

                if sys.platform == 'win32':
                    import winreg
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Software\\Classes\\' + test_scheme) as k:
                        up_val, _ = winreg.QueryValueEx(k, 'URL Protocol')
                        self.assertEqual(up_val, '')
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Software\\Classes\\' + test_scheme + '\\shell\\open\\command') as k:
                        cmd_val, _ = winreg.QueryValueEx(k, '')
                        self.assertEqual(cmd_val, '"%s" "%%1"' % str(stable_launcher))
                elif sys.platform != 'darwin':
                    desktop = xdg_data / 'applications' / (test_scheme + '.desktop')
                    self.assertTrue(desktop.is_file())
                    dtxt = desktop.read_text(encoding='utf-8')
                    self.assertIn('Terminal=false', dtxt)
                    self.assertIn('MimeType=x-scheme-handler/' + test_scheme + ';', dtxt)
                    self.assertIn(str(stable_launcher), dtxt)
            finally:
                r_unreg = _run_bridge_cli(env, str(docs_dir), 'unregister-protocol', '--scheme', test_scheme)
                self.assertEqual(r_unreg.returncode, 0, r_unreg.stderr)
                unreg = json.loads(r_unreg.stdout)
                self.assertTrue(unreg['removed'])

            # After unregister, stable launcher binary remains untouched, registration is gone
            self.assertTrue(stable_launcher.is_file())
            if sys.platform == 'win32':
                import winreg
                with self.assertRaises(FileNotFoundError):
                    winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Software\\Classes\\' + test_scheme)
            elif sys.platform != 'darwin':
                self.assertFalse((xdg_data / 'applications' / (test_scheme + '.desktop')).exists())


if __name__ == '__main__':
    unittest.main()
