#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.4.0 综合回归套件：覆盖 (a)~(g) 全部安全、选模、栈起步、并发避让/补位、自然完成硬证据、四道熔断与双通道契约。"""
import contextlib
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import fixture, hc, runtime_fixture, SCRIPTS
import bridge
import build_docs
import install_project
import maintain_docs
import test_prompt_routing as routing
import workflow_state


def _write_cross_platform_cli(dir_path, name, py_body):
    """Create an executable CLI shim (.cmd on Windows, +x script on Unix) backed by current Python."""
    py_script = dir_path / (name + '_impl.py')
    py_script.write_text(py_body, encoding='utf-8')
    if os.name == 'nt':
        shim = dir_path / (name + '.cmd')
        shim.write_text('@echo off\r\n"%s" -B "%s" %%*\r\n' % (sys.executable, str(py_script)), encoding='utf-8')
    else:
        shim = dir_path / name
        shim.write_text('#!%s -B\n%s\n' % (sys.executable, py_body), encoding='utf-8')
        os.chmod(shim, 0o755)
    return shim


def _write_real_exe_shim(dir_path, name, py_body):
    """Create a real binary executable on PATH (including `gh.exe` on Windows where subprocess(['gh']) skips .cmd)."""
    py_script = dir_path / (name + '_impl.py')
    py_script.write_text(py_body, encoding='utf-8')
    if os.name != 'nt':
        shim = dir_path / name
        shim.write_text('#!%s -B\n%s\n' % (sys.executable, py_body), encoding='utf-8')
        os.chmod(shim, 0o755)
        return shim
    rustc = shutil.which('rustc') or str(Path.home() / '.cargo/bin/rustc.exe')
    rs_file = dir_path / (name + '_shim.rs')
    exe_file = dir_path / (name + '.exe')
    rs_file.write_text(
        'fn main() {\n'
        '    let st = std::process::Command::new(%s)\n'
        '        .arg("-B").arg(%s)\n'
        '        .args(std::env::args_os().skip(1))\n'
        '        .status().expect("spawn python shim");\n'
        '    std::process::exit(st.code().unwrap_or(1));\n'
        '}\n' % (json.dumps(sys.executable), json.dumps(str(py_script))),
        encoding='utf-8',
    )
    subprocess.run([rustc, '-O', str(rs_file), '-o', str(exe_file)], check=True, capture_output=True)
    return exe_file


FAKE_PR_GH = r"""
import json, os, re, sys
db_path = os.environ['UR_FAKE_PR_DB']
args = sys.argv[1:]
db = json.loads(open(db_path, encoding='utf-8').read()) if os.path.isfile(db_path) else {}
if args[:2] == ['api', 'graphql']:
    query = next(a for a in args if a.startswith('query='))
    aliased = re.findall(r'(p\d+): pullRequest\(number:(\d+)\)', query)
    if aliased:
        print(json.dumps({'data': {'repository': {alias: db.get(number) for alias, number in aliased}}}))
    else:
        number = re.search(r'pullRequest\(number:(\d+)\)', query)
        print(json.dumps({'data': {'repository': {'pullRequest': db.get(number.group(1)) if number else None}}}))
    sys.exit(0)
if args[:1] == ['api']:
    print('HTTP/2.0 200 OK\nContent-Type: application/json\n\n[]')
    sys.exit(0)
sys.exit(1)
"""

# Source of `bind_fake_pr(tid, wt, wt_docs)` for mock agent shims: what an implementation session does to leave a task with a
# bound pull request (binding file committed with the work, head registered in the fake GitHub database).
BIND_FAKE_PR = r"""
def bind_fake_pr(tid, wt, wt_docs):
    import json as _json, os as _os, subprocess as _sp
    from pathlib import Path as _Path
    b_file = _Path(wt_docs) / '_run/task-bindings' / (tid + '.json')
    data = _json.loads(b_file.read_text(encoding='utf-8'))
    git = lambda *a: _sp.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', *a], check=True, capture_output=True, text=True).stdout.strip()
    if data.get('prState') != 'created':
        data.update(prState='created', pr=100 + int(tid.split('-T')[1]))
        b_file.write_bytes((_json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8'))
        git('add', '--', str(b_file))
        git('commit', '--amend', '--no-edit')
    db_path = _Path(_os.environ['UR_FAKE_PR_DB'])
    db = _json.loads(db_path.read_text(encoding='utf-8')) if db_path.is_file() else {}
    db[str(data['pr'])] = {'number': data['pr'], 'state': 'OPEN', 'isDraft': False, 'mergeable': 'MERGEABLE', 'headRefOid': git('rev-parse', 'HEAD'),
                           'headRefName': data['branch'], 'baseRefName': 'main', 'url': 'https://github.com/owner/regression/pull/%d' % data['pr'],
                           'mergeCommit': None, 'mergeQueueEntry': None}
    db_path.write_bytes(_json.dumps(db).encode('utf-8'))
"""

_FAKE_PR_GH_DIR = []


def fake_pr_env(tdir):
    """Environment additions for a bridge whose agents leave bound pull requests: a real `gh` executable on PATH that answers
    from `UR_FAKE_PR_DB`."""
    if not _FAKE_PR_GH_DIR:
        import atexit
        folder = tempfile.mkdtemp(prefix='ur-fakepr-gh-')
        atexit.register(shutil.rmtree, folder, True)
        _write_real_exe_shim(Path(folder), 'gh', FAKE_PR_GH)
        _FAKE_PR_GH_DIR.append(folder)
    return {'PATH': _FAKE_PR_GH_DIR[0] + os.pathsep + os.environ.get('PATH', ''), 'UR_FAKE_PR_DB': str(Path(tdir) / 'pr-db.json')}


def _http_req(port, method, path, headers=None, body=None, timeout=120):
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


def _start_bridge_server(bin_path, docs_dir, ready_file, env):
    spawn_env = dict(env)
    if not str(spawn_env.get('UNATTENDED_BRIDGE_CACHE_DIR', '')).strip():
        cache_dir = Path(ready_file).resolve().parent / '.bridge-cache'
        cache_dir.mkdir(parents=True, exist_ok=True)
        spawn_env['UNATTENDED_BRIDGE_CACHE_DIR'] = str(cache_dir)
    spawn_env.setdefault('UNATTENDED_BRIDGE_BIN', str(bin_path))
    proc = subprocess.Popen(
        [
            str(bin_path), 'serve',
            '--docs', str(docs_dir),
            '--bridge-py', str(SCRIPTS / 'bridge.py'),
            '--run-js', str(SCRIPTS / 'run.js'),
            '--port', '0',
            '--ready-file', str(ready_file),
        ],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8', env=spawn_env,
    )
    deadline = time.time() + 30
    while not ready_file.is_file() and time.time() < deadline:
        if proc.poll() is not None:
            out = proc.stdout.read() if proc.stdout else ''
            err = proc.stderr.read() if proc.stderr else ''
            raise AssertionError('bridge exited early: %s %s' % (out, err))
        time.sleep(0.05)
    if not ready_file.is_file():
        raise AssertionError('bridge ready_file timeout')
    port = json.loads(ready_file.read_text(encoding='utf-8'))['port']
    _, hdrs, boot = _http_req(port, 'GET', '/api/bootstrap', {'Sec-Fetch-Site': 'same-origin'})
    cookie = hdrs['set-cookie'].split(';')[0]
    csrf = boot['csrfToken']
    post_h = {'Origin': 'http://127.0.0.1:%d' % port, 'Cookie': cookie, 'X-Console-Token': csrf, 'Sec-Fetch-Site': 'same-origin'}
    get_h = {'Cookie': cookie, 'Sec-Fetch-Site': 'same-origin'}
    return proc, port, boot, get_h, post_h


def _stop_bridge_server(proc, port=None, post_h=None):
    try:
        if port and post_h and proc.poll() is None:
            _http_req(port, 'POST', '/api/shutdown', post_h, {}, timeout=5)
            proc.wait(timeout=8)
    except Exception:
        pass
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()


def _pid_alive(pid):
    if os.name == 'nt':
        tl = subprocess.run(['tasklist', '/FI', 'PID eq %d' % pid, '/NH'], capture_output=True, text=True)
        return str(pid) in tl.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


class BridgeBinaryAndSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bin_path = bridge.ensure_bridge_binary()

    def test_rust_bridge_binary_cached_outside_repo_and_skill_roots(self):
        self.assertTrue(self.bin_path.is_file(), str(self.bin_path))
        self.assertIn('bridge.py', install_project.RUNTIME)
        self.assertIn('bridge.py', hc.COMPILERS)
        src_dir = bridge._locate_rust_source()
        self.assertTrue((src_dir / 'Cargo.toml').is_file())
        self.assertTrue((src_dir / 'Cargo.lock').is_file())
        self.assertFalse((src_dir / 'target').exists(), 'native/bridge must not contain target/')
        with tempfile.TemporaryDirectory(prefix='ur-34-inst-') as tmp:
            root = Path(tmp).resolve() / 'proj'
            root.mkdir()
            doc = fixture(root)
            with contextlib.redirect_stdout(io.StringIO()):
                install_project.install(doc, root=root)
            gitignore = (doc / '_run/.gitignore').read_text(encoding='utf-8')
            self.assertIn('local/', gitignore)
            for p in (doc / '_run').rglob('*'):
                self.assertNotIn(p.suffix.lower(), ('.exe', '.dll', '.so', '.dylib'))

    def test_http_security_guards_and_sse_disconnect_cleanup(self):
        with tempfile.TemporaryDirectory(prefix='ur-34-sec-') as tmp:
            tdir = Path(tmp).resolve()
            proj = tdir / 'proj'
            proj.mkdir()
            doc = fixture(proj)
            with contextlib.redirect_stdout(io.StringIO()):
                maintain_docs.build(doc)
            ready_file = tdir / 'ready.json'
            env = dict(
                os.environ,
                UNATTENDED_BRIDGE_CACHE_DIR=str(tdir / 'bridge-cache'),
                UNATTENDED_AGENT_BIN_DEFAULT='__MISSING__',
                ORCA_CLI_COMMAND='__MISSING__',
                UNATTENDED_AGENT_BIN_CODEX='__MISSING__',
                UNATTENDED_AGENT_BIN_CLAUDE='__MISSING__',
                UNATTENDED_AGENT_BIN_OPENCODE='__MISSING__',
                UNATTENDED_AGENT_BIN_GROK='__MISSING__',
                UNATTENDED_AGENT_BIN_PI='__MISSING__',
            )
            proc, port, boot, get_h, post_h = _start_bridge_server(self.bin_path, doc, ready_file, env)
            try:
                cookie_pair = get_h['Cookie']
                csrf = boot['csrfToken']

                # 1. DNS rebinding & wrong port blocked
                code, _, data = _http_req(port, 'GET', '/api/bootstrap', {'Host': 'attacker.invalid:%d' % port})
                self.assertEqual((code, data.get('error')), (403, 'HOST_REBINDING_BLOCKED'))

                # 2. Cross-site / same-site / none fetch blocked on /api/*
                for bad_site in ('cross-site', 'same-site', 'none'):
                    code, _, data = _http_req(port, 'GET', '/api/bootstrap', {'Sec-Fetch-Site': bad_site})
                    self.assertEqual((code, data.get('error')), (403, 'CROSS_SITE_FETCH_BLOCKED'))

                # 3. Missing session cookie on GET /api/state returns 401; zero CORS headers on bootstrap
                _, boot_hdrs, _ = _http_req(port, 'GET', '/api/bootstrap', {'Sec-Fetch-Site': 'same-origin'})
                self.assertNotIn('access-control-allow-origin', boot_hdrs)
                self.assertIn('HttpOnly', boot_hdrs.get('set-cookie', ''))
                self.assertIn('SameSite=Strict', boot_hdrs.get('set-cookie', ''))

                code, _, data = _http_req(port, 'GET', '/api/state', {'Sec-Fetch-Site': 'same-origin'})
                self.assertEqual((code, data.get('error')), (401, 'SESSION_COOKIE_REQUIRED'))

                # 4. Null origin (file://), foreign port origin, and wrong CSRF token blocked on POST
                for bad_origin in ('null', 'http://127.0.0.1:%d' % (port + 1)):
                    code, _, data = _http_req(port, 'POST', '/api/config', {
                        'Origin': bad_origin, 'Cookie': cookie_pair, 'X-Console-Token': csrf
                    }, {'maxConcurrency': 3})
                    self.assertEqual((code, data.get('error')), (403, 'ORIGIN_MISMATCH'))

                code, _, data = _http_req(port, 'POST', '/api/config', {
                    'Origin': 'http://127.0.0.1:%d' % port, 'Cookie': cookie_pair, 'X-Console-Token': 'wrong'
                }, {'maxConcurrency': 3})
                self.assertEqual((code, data.get('error')), (403, 'CSRF_TOKEN_MISMATCH'))

                # 5. Method not allowed returns 405; static script allowlist serves exact reader assets & blocks arbitrary files
                code, _, _ = _http_req(port, 'DELETE', '/api/config', get_h)
                self.assertEqual(code, 405)
                for js_asset in ('/docs-data.js', '/_run/progress.js', '/_run/maintenance.js'):
                    c_js, h_js, _ = _http_req(port, 'GET', js_asset, {})
                    self.assertEqual(c_js, 200)
                    self.assertIn('application/javascript', h_js.get('content-type', ''))
                c_fav, _, _ = _http_req(port, 'GET', '/favicon.ico', {})
                self.assertEqual(c_fav, 204)
                c_arb, _, _ = _http_req(port, 'GET', '/_run/project-config.json', get_h)
                self.assertEqual(c_arb, 404)

                # 6. Open 6 SSE connections and abruptly close them; broadcasts must prune them without blocking
                socks = []
                for _ in range(6):
                    s = socket.create_connection(('127.0.0.1', port), timeout=5)
                    req = (
                        'GET /api/events HTTP/1.1\r\n'
                        'Host: 127.0.0.1:%d\r\n'
                        'Cookie: %s\r\n'
                        'Sec-Fetch-Site: same-origin\r\n\r\n'
                    ) % (port, cookie_pair)
                    s.sendall(req.encode('utf-8'))
                    chunk = s.recv(256).decode('utf-8', errors='replace')
                    self.assertIn('text/event-stream', chunk)
                    socks.append(s)
                for s in socks:
                    s.close()

                for n in (2, 4):
                    c2, _, cfg = _http_req(port, 'POST', '/api/config', post_h, {'maxConcurrency': n})
                    self.assertEqual((c2, cfg['maxConcurrency']), (200, n))
                c3, _, st = _http_req(port, 'GET', '/api/state', get_h)
                self.assertEqual((c3, st['config']['maxConcurrency']), (200, 4))
            finally:
                _stop_bridge_server(proc, port, post_h)


class RealGitConsoleFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bin_path = bridge.ensure_bridge_binary()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='ur-34-git-')
        self.addCleanup(self._tmp.cleanup)
        self.base_dir = Path(self._tmp.name).resolve()
        self.project = self.base_dir / 'proj'
        self.project.mkdir()
        self.doc = fixture(self.project)
        self._init_repo()
        self.addCleanup(self._cleanup_worktrees)

    def _init_repo(self):
        with contextlib.redirect_stdout(io.StringIO()):
            install_project.install(self.doc, root=self.project)
            maintain_docs.build(self.doc)
        self._git('init')
        self._git('symbolic-ref', 'HEAD', 'refs/heads/main')
        self._git('remote', 'add', 'origin', 'https://github.com/owner/regression.git')
        self._git('add', '--all')
        self._git('commit', '-m', 'baseline')

    def _rebuild_and_commit_main(self, msg='update fixture'):
        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.build(self.doc)
        self._git('add', '--all')
        st = subprocess.run(['git', '-C', str(self.project), 'status', '--porcelain'], capture_output=True, text=True).stdout
        if st.strip():
            self._git('commit', '-m', msg)

    def _git(self, *args):
        return subprocess.run(
            ['git', '-C', str(self.project), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *args],
            capture_output=True, text=True, encoding='utf-8', check=True,
        ).stdout.strip()

    def _cleanup_worktrees(self):
        for child in self.base_dir.iterdir():
            if child != self.project and child.is_dir() and (child / '.git').exists():
                subprocess.run(['git', '-C', str(self.project), 'worktree', 'remove', '--force', str(child)], capture_output=True)

    def _base_env(self, tdir, **overrides):
        fake_home = tdir / 'home'
        fake_home.mkdir(exist_ok=True)
        cache_dir = tdir / 'bridge-cache'
        cache_dir.mkdir(exist_ok=True)
        env = dict(
            os.environ,
            HOME=str(fake_home),
            USERPROFILE=str(fake_home),
            UNATTENDED_BRIDGE_CACHE_DIR=str(cache_dir),
            UNATTENDED_BRIDGE_BIN=str(self.bin_path),
            UNATTENDED_AGENT_BIN_DEFAULT='__MISSING__',
            OPENAI_API_KEY='',
            ANTHROPIC_API_KEY='',
            ANTHROPIC_AUTH_TOKEN='',
            ORCA_CLI_COMMAND='__MISSING__',
            UNATTENDED_AGENT_BIN_CODEX='__MISSING__',
            UNATTENDED_AGENT_BIN_CLAUDE='__MISSING__',
            UNATTENDED_AGENT_BIN_ANTIGRAVITY='__MISSING__',
            UNATTENDED_AGENT_BIN_DSH='__MISSING__',
            UNATTENDED_AGENT_BIN_OPENCODE='__MISSING__',
            UNATTENDED_AGENT_BIN_GROK='__MISSING__',
            UNATTENDED_AGENT_BIN_PI='__MISSING__',
        )
        env.update(overrides)
        return env


class DispatchContractsAndLifecycleTests(RealGitConsoleFixture):
    def test_unauthenticated_guard_config_reload_and_task_override_precedence(self):
        with tempfile.TemporaryDirectory(prefix='ur-34-cfg-') as tmp:
            tdir = Path(tmp).resolve()
            codex_args_log = tdir / 'codex_args.jsonl'
            codex_shim = _write_cross_platform_cli(tdir, 'mock_codex', """
import json, sys
from pathlib import Path
args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if args[:2] == ['login', 'status']:
    sys.exit(0)
with Path(%r).open('a', encoding='utf-8') as f:
    f.write(json.dumps(args) + '\\n')
""" % str(codex_args_log))
            grok_shim = _write_cross_platform_cli(tdir, 'mock_grok', """
import sys
if '--version' in sys.argv:
    print('grok 1.0.100')
elif 'models' in sys.argv:
    print('Not logged in.')
    sys.exit(1)
""")
            env = self._base_env(
                tdir,
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_GROK=str(grok_shim),
            )
            ready1 = tdir / 'ready1.json'
            proc1, port1, _, get1, post1 = _start_bridge_server(self.bin_path, self.doc, ready1, env)
            try:
                # 1. Unauthenticated agent rejected on single dispatch AND on autopilot start
                c_unauth, _, err_u = _http_req(port1, 'POST', '/api/dispatch', post1, {
                    'taskId': 'M1-T1', 'role': 'impl', 'agent': 'grok', 'model': 'grok-4.7', 'effort': 'high'
                })
                self.assertEqual(c_unauth, 400)
                self.assertIn('AGENT_UNAUTHENTICATED', err_u.get('detail', ''))

                _http_req(port1, 'POST', '/api/config', post1, {
                    'roleRoutes': {'impl': {'agent': 'grok', 'model': 'grok-4.7', 'effort': 'high'}},
                })
                c_ap_u, _, err_ap = _http_req(port1, 'POST', '/api/autopilot/start', post1, {})
                self.assertEqual(c_ap_u, 400)
                self.assertIn('AGENT_UNAUTHENTICATED', err_ap.get('detail', ''))

                # 2. Save customModels + roleRoutes + per-task override, then restart server to test persistence reload
                c_save, _, _ = _http_req(port1, 'POST', '/api/config', post1, {
                    'customModels': {'codex': ['gpt-6.2-role-default', 'gpt-6.2-task-override']},
                    'roleRoutes': {'impl': {'agent': 'codex', 'model': 'gpt-6.2-role-default', 'effort': 'medium'}},
                    'taskOverrides': {'M1-T1': {'impl': {'agent': 'codex', 'model': 'gpt-6.2-task-override', 'effort': 'xhigh'}}},
                })
                self.assertEqual(c_save, 200)
            finally:
                _stop_bridge_server(proc1, port1, post1)

            # Restart bridge process and verify persisted customModels + taskOverrides precedence
            ready2 = tdir / 'ready2.json'
            proc2, port2, boot2, _, post2 = _start_bridge_server(self.bin_path, self.doc, ready2, env)
            try:
                codex_models = [
                    m['id']
                    for a in boot2['discovery']['agents'] if a['id'] == 'codex'
                    for m in a['models']
                ]
                self.assertIn('gpt-6.2-role-default', codex_models)
                self.assertIn('gpt-6.2-task-override', codex_models)

                # M1-T1 uses per-task override (`gpt-6.2-task-override`, `xhigh`)
                c_d1, _, r_d1 = _http_req(port2, 'POST', '/api/dispatch', post2, {'taskId': 'M1-T1', 'role': 'impl'})
                self.assertEqual(c_d1, 200, r_d1)
                self.assertEqual((r_d1['model'], r_d1['effort']), ('gpt-6.2-task-override', 'xhigh'))

                # Clear M1-T1 override -> M1-T2 (and cleared tasks) inherit roleRoutes (`gpt-6.2-role-default`, `medium`)
                c_clr, _, cfg_clr = _http_req(port2, 'POST', '/api/config', post2, {
                    'taskOverrides': {'M1-T1': {'impl': None}},
                })
                self.assertEqual(c_clr, 200)
                self.assertNotIn('M1-T1', cfg_clr.get('taskOverrides') or {})

                c_d2, _, r_d2 = _http_req(port2, 'POST', '/api/dispatch', post2, {'taskId': 'M1-T2', 'role': 'impl'})
                self.assertEqual(c_d2, 200, r_d2)
                self.assertEqual((r_d2['model'], r_d2['effort']), ('gpt-6.2-role-default', 'medium'))
            finally:
                _stop_bridge_server(proc2, port2, post2)

    def test_orca_four_step_adoption_polling_and_attention_comment_contract(self):
        with tempfile.TemporaryDirectory(prefix='ur-34-orca-') as tmp:
            tdir = Path(tmp).resolve()
            orca_log = tdir / 'orca_calls.jsonl'
            orca_state_file = tdir / 'orca_state.txt'
            orca_state_file.write_text('working', encoding='utf-8')
            orca_shim = _write_cross_platform_cli(tdir, 'mock_orca', """
import json, sys
from pathlib import Path
log = Path(%r)
st_file = Path(%r)
args = sys.argv[1:]
with log.open('a', encoding='utf-8') as f:
    f.write(json.dumps(args, ensure_ascii=False) + '\\n')
if args[:1] == ['status']:
    print(json.dumps({'result': {'app': {'running': True}}}))
elif args[:2] == ['agent', 'installed']:
    print(json.dumps({'result': {'agents': [{'id': 'codex', 'default': True}]}}))
elif args[:2] == ['repo', 'list']:
    print(json.dumps({'result': {'repos': []}}))
elif args[:2] == ['repo', 'add']:
    print(json.dumps({'result': {'repo': {'id': 'repo-99'}}}))
elif args[:2] == ['repo', 'set']:
    print(json.dumps({'ok': True}))
elif args[:2] == ['worktree', 'show']:
    wt = [a.split('path:', 1)[1] for a in args if a.startswith('path:')][0]
    print(json.dumps({'result': {'worktree': {'id': 'repo-99::' + wt}}}))
elif args[:2] == ['worktree', 'set']:
    print(json.dumps({'ok': True}))
elif args[:2] == ['agent', 'launch']:
    print(json.dumps({'result': {'launch': {'orcaSessionId': 'orca_session_id:sess-42', 'outcome': {'kind': 'terminal', 'handle': 'term_42'}}}}))
elif args[:2] == ['agent', 'read']:
    cur = st_file.read_text(encoding='utf-8').strip()
    print(json.dumps({'result': {'state': cur, 'lastReply': 'Orca agent step: ' + cur}}))
elif args[:2] == ['terminal', 'switch']:
    print(json.dumps({'navigated': True}))
else:
    print(json.dumps({'ok': True}))
""" % (str(orca_log), str(orca_state_file)))

            codex_shim = _write_cross_platform_cli(tdir, 'mock_codex', """
import sys
if '--version' in sys.argv:
    print('codex-cli 0.173.0')
elif sys.argv[1:3] == ['login', 'status']:
    sys.exit(0)
""")
            env = self._base_env(
                tdir,
                ORCA_CLI_COMMAND=str(orca_shim),
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_ORCA_POLL_SEC='1',
                UNATTENDED_ORCA_IDLE_GRACE_SEC='1',
            )
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                _http_req(port, 'POST', '/api/config', post_h, {
                    'roleRoutes': {'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'xhigh'}},
                })
                c_disp, _, run_rec = _http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': 'M1-T1', 'role': 'impl'})
                self.assertEqual(c_disp, 200, run_rec)
                self.assertEqual(run_rec['adapter'], 'orca')
                self.assertEqual(run_rec['takeover']['orcaTerminalHandle'], 'term_42')

                # Transition Orca session to `done` without commits -> watchdog verifies Oracle -> marks `--unread` attention on Orca worktree
                time.sleep(1.5)
                orca_state_file.write_text('done', encoding='utf-8')
                final_rec = None
                for _ in range(25):
                    time.sleep(0.4)
                    _, _, st = _http_req(port, 'GET', '/api/state', get_h)
                    cand = [r for r in st['runs'] if r['runId'] == run_rec['runId']][0]
                    if cand['phase'] not in ('running', 'verifying'):
                        final_rec = cand
                        break
                self.assertIsNotNone(final_rec)
                self.assertEqual(final_rec['phase'], 'needs_attention')

                c_tk, _, tk_res = _http_req(port, 'POST', '/api/runs/%s/takeover' % run_rec['runId'], post_h, {})
                self.assertEqual((c_tk, tk_res['mode']), (200, 'orca_terminal_switch'))

                calls = [json.loads(line) for line in orca_log.read_text(encoding='utf-8').splitlines() if line.strip()]
                verbs = [c[:2] for c in calls]
                for expected_verb in (['repo', 'add'], ['repo', 'set'], ['worktree', 'show'], ['worktree', 'set'], ['agent', 'launch'], ['agent', 'read'], ['terminal', 'switch']):
                    self.assertIn(expected_verb, verbs)
                launch_call = [c for c in calls if c[:2] == ['agent', 'launch']][0]
                self.assertIn('gpt-6.2-astra', launch_call)
                self.assertIn('xhigh', launch_call)
                unread_calls = [c for c in calls if c[:2] == ['worktree', 'set'] and '--unread' in c]
                self.assertGreaterEqual(len(unread_calls), 1)
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_native_incomplete_oracle_takeover_recorder_and_process_tree_stop(self):
        with tempfile.TemporaryDirectory(prefix='ur-34-nat-') as tmp:
            tdir = Path(tmp).resolve()
            gpid_file = tdir / 'grandchild.pid'
            args_file = tdir / 'agent_args.json'
            takeover_rec_file = tdir / 'takeover_recorded.json'
            opencode_shim = _write_cross_platform_cli(tdir, 'mock_opencode', """
import json, subprocess, sys, time
from pathlib import Path
args = sys.argv[1:]
if '--version' in args:
    print('1.19.6')
    sys.exit(0)
if args[:1] == ['models']:
    print('opencode/claude-sonnet-5\\nopencode/deepseek-r1')
    sys.exit(0)
if args[:2] == ['auth', 'list']:
    print('2 credentials')
    sys.exit(0)
Path(%r).write_text(json.dumps(args), encoding='utf-8')
if 'opencode/deepseek-r1' in args:
    print('{"type":"assistant","text":"Exited without committing"}', flush=True)
    sys.exit(0)
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
Path(%r).write_text(str(child.pid), encoding='utf-8')
print('{"type":"assistant","text":"Working with grandchild"}', flush=True)
time.sleep(60)
""" % (str(args_file), str(gpid_file)))

            env = self._base_env(
                tdir,
                UNATTENDED_AGENT_BIN_OPENCODE=str(opencode_shim),
                UNATTENDED_TAKEOVER_RECORDER=str(takeover_rec_file),
            )
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                c1, _, r1 = _http_req(port, 'POST', '/api/dispatch', post_h, {
                    'taskId': 'M1-T1', 'role': 'impl',
                    'agent': 'opencode', 'model': 'opencode/deepseek-r1', 'effort': 'medium'
                })
                self.assertEqual(c1, 200, r1)
                for _ in range(50):
                    if args_file.is_file():
                        break
                    time.sleep(0.1)
                self.assertTrue(args_file.is_file())
                recorded_args = json.loads(args_file.read_text(encoding='utf-8'))
                self.assertIn('opencode/deepseek-r1', recorded_args)
                self.assertIn('medium', recorded_args)

                final_r1 = None
                for _ in range(30):
                    time.sleep(0.3)
                    _, _, st = _http_req(port, 'GET', '/api/state', get_h)
                    cand = [x for x in st['runs'] if x['runId'] == r1['runId']][0]
                    if cand['phase'] not in ('running', 'verifying'):
                        final_r1 = cand
                        break
                self.assertIsNotNone(final_r1)
                self.assertEqual(final_r1['phase'], 'needs_attention')
                self.assertIn('NO_NEW_COMMITS', final_r1['oracle']['missing'])

                # Verify native terminal takeover records exact worktree & resumeCommand
                c_tk, _, tk_res = _http_req(port, 'POST', '/api/runs/%s/takeover' % r1['runId'], post_h, {})
                self.assertEqual((c_tk, tk_res['mode']), (200, 'recorded_terminal'))
                rec_payload = json.loads(takeover_rec_file.read_text(encoding='utf-8'))
                self.assertEqual(rec_payload['commandLine'], 'opencode --continue')
                self.assertTrue(Path(rec_payload['cwd']).is_dir())

                # Verify grandchild process tree termination on `/stop`
                c2, _, r2 = _http_req(port, 'POST', '/api/dispatch', post_h, {
                    'taskId': 'M1-T3', 'role': 'impl',
                    'agent': 'opencode', 'model': 'opencode/claude-sonnet-5', 'effort': 'high'
                })
                self.assertEqual(c2, 200, r2)
                for _ in range(50):
                    if gpid_file.is_file():
                        break
                    time.sleep(0.1)
                self.assertTrue(gpid_file.is_file())
                gpid = int(gpid_file.read_text(encoding='utf-8').strip())

                cs, _, stopped = _http_req(port, 'POST', '/api/runs/%s/stop' % r2['runId'], post_h, {})
                self.assertEqual((cs, stopped['phase']), (200, 'stopped'))
                time.sleep(0.3)
                self.assertFalse(_pid_alive(gpid))
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_natural_completion_auto_review_rework_cap_and_docs_data_untouched(self):
        """Non-kill natural lifecycle: impl complete -> auto review (rework) -> auto resume -> review rework cap -> pass waiting human merge."""
        docs_data_path = self.doc / 'docs-data.js'
        initial_docs_data_sha = hashlib.sha256(docs_data_path.read_bytes()).hexdigest()

        with tempfile.TemporaryDirectory(prefix='ur-34-life-') as tmp:
            tdir = Path(tmp).resolve()
            # Controlled `codex` (impl/resume): writes code, backfills protected task note blocks, commits, and runs real `capture-head`!
            codex_shim = _write_cross_platform_cli(tdir, 'mock_codex', BIND_FAKE_PR + """
import os, re, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if args[:2] == ['login', 'status']:
    sys.exit(0)

prompt = sys.stdin.read()
m_task = re.search(r'任务：(M1-T\\d+)', prompt)
m_docs = re.search(r'DOCS="([^"]+)"', prompt)
tid = m_task.group(1)
wt_docs = Path(m_docs.group(1))
wt = Path.cwd()
idx = tid.split('-T')[1]

# 1. Write task implementation file
src = wt / 'src'
src.mkdir(exist_ok=True)
target_ts = src / ('task-%s.ts' % idx)
prev = target_ts.read_text(encoding='utf-8') if target_ts.is_file() else ''
target_ts.write_text(prev + 'export const done_%s = %d;\\n' % (idx, len(prev) + 1), encoding='utf-8')

# 2. Backfill protected blocks in task note
note = wt_docs / '图谱/任务' / (tid + '.md')
txt = note.read_text(encoding='utf-8')
for blk, val in (('code', '- `src/task-%s.ts:1` — implemented' % idx),
                 ('notes', 'Implemented cleanly in automated test.'),
                 ('verification', 'CHECKS: unit pass (exit 0)')):
    txt = re.sub(
        r'(<!--\\s*%s:begin\\s*-->).*?(<!--\\s*%s:end\\s*-->)' % (blk, blk),
        lambda m: m.group(1) + '\\n' + val + '\\n' + m.group(2),
        txt, flags=re.S
    )
note.write_bytes(txt.replace('\\r\\n', '\\n').encode('utf-8'))

# 3. Commit & capture-head via real maintain_docs.py!
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=Agent', '-c', 'user.email=a@test', 'add', '--all'], check=True)
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=Agent', '-c', 'user.email=a@test', 'commit', '-m', 'impl ' + tid], check=True)
bind_fake_pr(tid, wt, wt_docs)
head12 = subprocess.run(['git', '-C', str(wt), 'rev-parse', '--short=12', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs), 'capture-head', '--task', tid, '--transaction', 'cap-%s-%s' % (tid, head12)], check=True, stdout=subprocess.DEVNULL)
print('{"type":"result","subtype":"success"}', flush=True)
""")

            # Controlled `claude` (reviewer): M1-T1 always returns `rework` (to test auto-resume & maxReworkRounds=1 cap);
            # M1-T2 returns `pass` (to test stopping cleanly for human merge confirmation when autoMerge=False).
            claude_shim = _write_cross_platform_cli(tdir, 'mock_claude', """
import json, re, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
if '--version' in args:
    print('2.1.335 (Claude Code)')
    sys.exit(0)
if args[:2] == ['auth', 'status']:
    print(json.dumps({'loggedIn': True}))
    sys.exit(0)

prompt = sys.stdin.read()
m_task = re.search(r'任务：(M1-T\\d+)', prompt)
m_docs = re.search(r'DOCS="([^"]+)"', prompt)
tid = m_task.group(1)
wt_docs = Path(m_docs.group(1))

if tid == 'M1-T1':
    subprocess.run([
        sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs),
        'record-review', '--task', tid, '--verdict', 'rework',
        '--evidence', 'src/task-1.ts:1', '--rework-item', 'REWORK_MARKER_EMPTY_CHECK'
    ], check=True, stdout=subprocess.DEVNULL)
else:
    subprocess.run([
        sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs),
        'record-review', '--task', tid, '--verdict', 'pass',
        '--evidence', 'src/task-2.ts:1'
    ], check=True, stdout=subprocess.DEVNULL)
print('{"type":"result","subtype":"success"}', flush=True)
""")

            env = self._base_env(
                tdir,
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_CLAUDE=str(claude_shim),
                **fake_pr_env(tdir)
            )
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                _http_req(port, 'POST', '/api/config', post_h, {
                    'autoReview': True,
                    'autoMerge': False,
                    'maxConcurrency': 1,
                    'maxReworkRounds': 1,
                    'customModels': {'claude': ['claude-sonnet-4-6']},
                    'roleRoutes': {
                        'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                        'review': {'agent': 'claude', 'model': 'claude-sonnet-4-6', 'effort': 'high'},
                    },
                })
                # Start autopilot: M1-T1 should run impl -> review(rework) -> resume -> review(rework -> capped at needs_attention!),
                # then slot frees up and autopilot automatically backfills M1-T2 -> impl -> review(pass -> completed, waiting merge)!
                c_ap, _, _ = _http_req(port, 'POST', '/api/autopilot/start', post_h, {})
                self.assertEqual(c_ap, 200)

                deadline = time.time() + 360
                runs_t1, runs_t2 = [], []
                while time.time() < deadline:
                    time.sleep(1.0)
                    _, _, st = _http_req(port, 'GET', '/api/state', get_h)
                    all_runs = st['runs']
                    runs_t1 = [r for r in all_runs if r['taskId'] == 'M1-T1']
                    runs_t2 = [r for r in all_runs if r['taskId'] == 'M1-T2']
                    t2_rev_done = any(r['role'] == 'review' and r['phase'] == 'completed' for r in runs_t2)
                    if t2_rev_done and len(runs_t1) >= 4 and all(r['phase'] not in ('preparing', 'running', 'verifying') for r in runs_t1):
                        break
                    if not st['autopilot']['active'] and len(runs_t1) >= 4 and len(runs_t2) >= 2 and all(r['phase'] not in ('preparing', 'running', 'verifying') for r in all_runs):
                        break

                # Verify M1-T1 executed: impl(completed) -> review(completed, rework) -> resume(completed) -> review(needs_attention, capped!)
                t1_by_role_chron = list(reversed(runs_t1))
                self.assertEqual([r['role'] for r in t1_by_role_chron], ['impl', 'review', 'resume', 'review'])
                self.assertEqual(t1_by_role_chron[0]['phase'], 'completed')
                self.assertEqual(t1_by_role_chron[1]['oracle']['reviewVerdict'], 'rework')
                self.assertEqual(t1_by_role_chron[2]['phase'], 'completed')
                resume_prompt = Path(t1_by_role_chron[2]['promptFile']).read_text(encoding='utf-8')
                self.assertIn('原任务续做', resume_prompt)
                self.assertIn('REWORK_MARKER_EMPTY_CHECK', resume_prompt)
                self.assertIn('--review-digest', resume_prompt)
                review4_prompt = Path(t1_by_role_chron[3]['promptFile']).read_text(encoding='utf-8')
                self.assertIn('REWORK_MARKER_EMPTY_CHECK', review4_prompt)
                self.assertIn('--review-digest', review4_prompt)
                wt1_rev_file = Path(t1_by_role_chron[2]['takeover']['worktree']) / self.doc.relative_to(self.project) / '_run/code-reviews.json'
                self.assertIn('REWORK_MARKER_EMPTY_CHECK', wt1_rev_file.read_text(encoding='utf-8'))
                # Second rework hits maxReworkRounds=1 cap -> stops in needs_attention without spawning a 2nd resume!
                self.assertEqual(t1_by_role_chron[3]['phase'], 'needs_attention')

                # Verify M1-T2 was automatically backfilled despite M1-T1 pausing in needs_attention, and completed review=pass!
                t2_by_role_chron = list(reversed(runs_t2))
                self.assertGreaterEqual(len(t2_by_role_chron), 2)
                self.assertEqual([r['role'] for r in t2_by_role_chron[:2]], ['impl', 'review'])
                self.assertEqual(t2_by_role_chron[0]['phase'], 'completed')
                self.assertEqual(t2_by_role_chron[1]['phase'], 'completed')
                self.assertEqual(t2_by_role_chron[1]['oracle']['reviewVerdict'], 'pass')

                # Verify `docs-data.js` in main checkout was never rewritten during online operations!
                after_docs_data_sha = hashlib.sha256(docs_data_path.read_bytes()).hexdigest()
                self.assertEqual(initial_docs_data_sha, after_docs_data_sha)
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_autopilot_manual_clash_avoidance_and_four_circuit_breakers(self):
        """Verifies manual `doing` file-clash avoidance, stall timeout, wall timeout, and 3-consecutive-failure circuit breaker."""
        # Configure M1-T1 and M1-T2 to share a clashing path `src/shared.ts`, while M1-T3 owns `src/task-3.ts`
        pres = hc.read_json(self.doc / '_run/presentation.json')
        pres['handoff']['taskPaths'] = {
            'M1-T1': ['src/shared.ts', 'src/task-1.ts'],
            'M1-T2': ['src/shared.ts', 'src/task-2.ts'],
            'M1-T3': ['src/task-3.ts'],
        }
        hc.write_json(self.doc / '_run/presentation.json', pres)
        self._rebuild_and_commit_main('set shared path clash between M1-T1 and M1-T2')

        with tempfile.TemporaryDirectory(prefix='ur-34-cb-') as tmp:
            tdir = Path(tmp).resolve()
            mode_file = tdir / 'agent_mode.txt'
            mode_file.write_text('quick_incomplete', encoding='utf-8')
            gpid_file = tdir / 'cb_grandchild.pid'

            codex_shim = _write_cross_platform_cli(tdir, 'mock_codex', """
import subprocess, sys, time
from pathlib import Path

args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if args[:2] == ['login', 'status']:
    sys.exit(0)

mode = Path(%r).read_text(encoding='utf-8').strip()
if mode == 'quick_incomplete':
    print('{"type":"assistant","text":"done no commit"}', flush=True)
    sys.exit(0)
elif mode == 'silent_stall':
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
    Path(%r).write_text(str(child.pid), encoding='utf-8')
    time.sleep(60)
elif mode == 'chatty_hang':
    for i in range(200):
        print('{"type":"assistant","text":"still chatting ' + str(i) + '"}', flush=True)
        time.sleep(0.3)
elif mode == 'crash_nonzero':
    sys.stderr.write('simulated fatal error\\n')
    sys.exit(2)
""" % (str(mode_file), str(gpid_file)))

            env = self._base_env(tdir, UNATTENDED_AGENT_BIN_CODEX=str(codex_shim))
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                _http_req(port, 'POST', '/api/config', post_h, {
                    'autoReview': False,
                    'maxConcurrency': 2,
                    'roleRoutes': {'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'low'}},
                })

                # 1. Mark M1-T1 as manually `doing` -> Autopilot must skip BOTH M1-T1 and clashing M1-T2, dispatching ONLY M1-T3!
                c_int, _, _ = _http_req(port, 'POST', '/api/tasks/intent', post_h, {'intents': {'M1-T1': 'doing'}})
                self.assertEqual(c_int, 200)
                c_ap, _, _ = _http_req(port, 'POST', '/api/autopilot/start', post_h, {})
                self.assertEqual(c_ap, 200)

                for _ in range(100):
                    time.sleep(0.3)
                    _, _, st = _http_req(port, 'GET', '/api/state', get_h)
                    if st['runs'] and all(r['phase'] not in ('preparing', 'running', 'verifying') for r in st['runs']):
                        break
                _, _, st1 = _http_req(port, 'GET', '/api/state', get_h)
                dispatched_ids = [r['taskId'] for r in st1['runs']]
                self.assertEqual(dispatched_ids, ['M1-T3'])
                _http_req(port, 'POST', '/api/autopilot/pause', post_h, {})
                _http_req(port, 'POST', '/api/tasks/intent', post_h, {'reset': True})

                # 2. Circuit breaker: Stall timeout (2s silent hang -> `stalled` + grandchild reaped)
                mode_file.write_text('silent_stall', encoding='utf-8')
                _http_req(port, 'POST', '/api/config', post_h, {'stallTimeoutSec': 2, 'implTimeoutSec': 30})
                c_st, _, r_st = _http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': 'M1-T1', 'role': 'impl'})
                self.assertEqual(c_st, 200)
                final_st = None
                for _ in range(30):
                    time.sleep(0.4)
                    _, _, s = _http_req(port, 'GET', '/api/state', get_h)
                    cur = [r for r in s['runs'] if r['runId'] == r_st['runId']][0]
                    if cur['phase'] not in ('running', 'verifying'):
                        final_st = cur
                        break
                self.assertIsNotNone(final_st)
                self.assertEqual(final_st['phase'], 'stalled')
                if gpid_file.is_file():
                    time.sleep(0.3)
                    self.assertFalse(_pid_alive(int(gpid_file.read_text(encoding='utf-8').strip())))

                # 3. Circuit breaker: Wall-clock timeout (2s chatty hang -> `timed_out`)
                # Clear M1-T1's active `doing` intent on `src/shared.ts` first so M1-T2 is not blocked by PATH_BUSY
                _http_req(port, 'POST', '/api/tasks/intent', post_h, {'reset': True})
                mode_file.write_text('chatty_hang', encoding='utf-8')
                _http_req(port, 'POST', '/api/config', post_h, {'implTimeoutSec': 2, 'stallTimeoutSec': 30})
                c_wt, _, r_wt = _http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': 'M1-T2', 'role': 'impl'})
                self.assertEqual(c_wt, 200, r_wt)
                final_wt = None
                for _ in range(30):
                    time.sleep(0.4)
                    _, _, s = _http_req(port, 'GET', '/api/state', get_h)
                    cur = [r for r in s['runs'] if r['runId'] == r_wt['runId']][0]
                    if cur['phase'] not in ('running', 'verifying'):
                        final_wt = cur
                        break
                self.assertIsNotNone(final_wt)
                self.assertEqual(final_wt['phase'], 'timed_out')

                # 4. Circuit breaker: 3 consecutive hard failures automatically trips autopilot off!
                mode_file.write_text('crash_nonzero', encoding='utf-8')
                _http_req(port, 'POST', '/api/config', post_h, {'implTimeoutSec': 60, 'stallTimeoutSec': 60})
                _http_req(port, 'POST', '/api/autopilot/start', post_h, {'maxConcurrency': 1})
                # Manually trigger 3 crashing bug runs while autopilot is active to hit consecutiveFailures == 3
                for tid in ('M1-T1', 'M1-T2', 'M1-T1'):
                    cd, _, rd = _http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': tid, 'role': 'bug'})
                    self.assertEqual(cd, 200, rd)
                    for _ in range(150):
                        time.sleep(0.4)
                        _, _, s = _http_req(port, 'GET', '/api/state', get_h)
                        cur = [r for r in s['runs'] if r['runId'] == rd['runId']][0]
                        if cur['phase'] not in ('preparing', 'running', 'verifying'):
                            break
                s_final = {}
                for _ in range(30):
                    _, _, s_final = _http_req(port, 'GET', '/api/state', get_h)
                    if not s_final['autopilot']['active']:
                        break
                    time.sleep(0.4)
                self.assertFalse(s_final['autopilot']['active'])
                self.assertGreaterEqual(s_final['autopilot']['consecutiveFailures'], 3)
                self.assertTrue(bool(s_final['autopilot'].get('pausedReason')))
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_single_open_parent_pr_auto_stack_start_and_depth_reminder(self):
        """Verifies automatic stack-start on single open parent PR (`--parent-pr`) and stack depth >=3 reminder gating."""
        # Chain dependencies: M1-T1 -> M1-T2 -> M1-T3
        sec19 = hc.source_file(self.doc, 19)[0]
        txt19 = sec19.read_text(encoding='utf-8')
        txt19 = txt19.replace('| M1-T2 | 校验第2组字符串长度 | M1 | 无 |', '| M1-T2 | 校验第2组字符串长度 | M1 | M1-T1 |')
        txt19 = txt19.replace('| M1-T3 | 校验第3组字符串长度 | M1 | 无 |', '| M1-T3 | 校验第3组字符串长度 | M1 | M1-T2 |')
        sec19.write_text(txt19, encoding='utf-8')
        self._rebuild_and_commit_main('chain M1-T1 -> M1-T2 -> M1-T3')

        # Prepare M1-T1, commit a change on its branch, and record open PR #11 in main runtime
        with contextlib.redirect_stdout(io.StringIO()):
            rt1 = workflow_state.prepare_task(self.doc, 'M1-T1', 'prep-stack-t1', {})
        wt1 = Path(rt1['tasks']['M1-T1']['binding']['worktree']).resolve()
        wt1_docs = wt1 / self.doc.relative_to(self.project)
        (wt1 / 'src').mkdir(exist_ok=True)
        (wt1 / 'src/task-1.ts').write_text('export const layer1 = true;\n', encoding='utf-8')
        subprocess.run(['git', '-C', str(wt1), '-c', 'user.name=F', '-c', 'user.email=f@t', 'add', '--all'], check=True)
        subprocess.run(['git', '-C', str(wt1), '-c', 'user.name=F', '-c', 'user.email=f@t', 'commit', '-m', 'layer 1'], check=True)
        head1 = subprocess.run(['git', '-C', str(wt1), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()

        # Record M1-T1 as having open PR #11
        b1_file = wt1_docs / '_run/task-bindings/M1-T1.json'
        b1_data = hc.read_json(b1_file)
        b1_data.update(prState='created', pr=11)
        hc.write_json(b1_file, b1_data)
        local_data = hc.read_json(self.doc / '_run/task-local.json')
        local_data['prepared']['M1-T1'].update(prState='created', pr=11)
        hc.write_json(self.doc / '_run/task-local.json', local_data)

        with tempfile.TemporaryDirectory(prefix='ur-34-stk-') as tmp:
            tdir = Path(tmp).resolve()
            gh_db = tdir / 'gh_db.json'
            gh_db.write_text(json.dumps({
                '11': {
                    'number': 11, 'state': 'OPEN', 'headRefOid': head1, 'headRefName': 'task/M1-T1',
                    'baseRefName': 'main', 'url': 'https://github.com/owner/regression/pull/11',
                    'mergeCommit': None, 'mergeQueueEntry': None,
                }
            }), encoding='utf-8')

            _write_real_exe_shim(tdir, 'gh', """
import json, sys
from pathlib import Path
db = json.loads(Path(%r).read_text(encoding='utf-8'))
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
        print(json.dumps({'data': {'repository': {'pullRequest': list(res.values())[0]}}}))
    sys.exit(0)
elif args[:1] == ['api']:
    print('HTTP/2.0 200 OK\\nContent-Type: application/json\\n\\n[]')
    sys.exit(0)
sys.exit(1)
""" % str(gh_db))

            codex_shim = _write_cross_platform_cli(tdir, 'mock_codex', """
import sys
if '--version' in sys.argv:
    print('codex-cli 0.173.0')
elif sys.argv[1:3] == ['login', 'status']:
    sys.exit(0)
else:
    print('{"type":"result","subtype":"success"}', flush=True)
""")
            env = self._base_env(
                tdir,
                PATH=str(tdir) + os.pathsep + os.environ.get('PATH', ''),
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
            )
            # Capture M1-T1 head on main using the real executable `gh` shim on PATH
            old_path = os.environ.get('PATH', '')
            os.environ['PATH'] = env['PATH']
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    workflow_state.capture_head(self.doc, 'M1-T1', 'cap-main-pr11', bootstrap=True)
            finally:
                os.environ['PATH'] = old_path

            ready = tdir / 'ready.json'
            proc, port, boot, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                tasks_map = {t['id']: t for t in boot['snapshot']['scheduling']['tasks']}
                # M1-T2 has single unlanded dep M1-T1 with OPEN PR #11 -> auto stack-start unlocked (depth 2, no reminder)!
                t2_sched = tasks_map['M1-T2']
                self.assertTrue(t2_sched['bridgeAllowed'], t2_sched)
                self.assertEqual((t2_sched['stackParentTask'], t2_sched['stackParentPr'], t2_sched['stackDepth'], t2_sched['stackRemind']),
                                 ('M1-T1', 11, 2, False))
                # M1-T3 still waits on uncreated M1-T2 -> blocked!
                self.assertFalse(tasks_map['M1-T3']['bridgeAllowed'])

                # Dispatch M1-T2 WITHOUT passing `parentPr` from client -> backend auto-detects #11 and builds worktree on `head1`!
                _http_req(port, 'POST', '/api/config', post_h, {
                    'roleRoutes': {'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'}},
                })
                cd2, _, rd2 = _http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': 'M1-T2', 'role': 'impl'})
                self.assertEqual(cd2, 200, rd2)
                wt2 = Path(rd2['takeover']['worktree']).resolve()
                wt2_head = subprocess.run(['git', '-C', str(wt2), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
                self.assertEqual(wt2_head, head1)
                prompt2 = Path(rd2['promptFile']).read_text(encoding='utf-8')
                self.assertIn('#11', prompt2)

                # Now simulate M1-T2 also opening PR #12 -> M1-T3 reaches depth 3 (`stackRemind == True`) and is excluded from autopilot `candidates`!
                (wt2 / 'src/task-2.ts').write_text('export const layer2 = true;\n', encoding='utf-8')
                subprocess.run(['git', '-C', str(wt2), '-c', 'user.name=F', '-c', 'user.email=f@t', 'add', '--all'], check=True, capture_output=True)
                subprocess.run(['git', '-C', str(wt2), '-c', 'user.name=F', '-c', 'user.email=f@t', 'commit', '-m', 'layer 2'], check=True, capture_output=True)
                head2 = subprocess.run(['git', '-C', str(wt2), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
                db_now = json.loads(gh_db.read_text(encoding='utf-8'))
                db_now['12'] = {
                    'number': 12, 'state': 'OPEN', 'headRefOid': head2, 'headRefName': 'task/M1-T2',
                    'baseRefName': 'task/M1-T1', 'url': 'https://github.com/owner/regression/pull/12',
                    'mergeCommit': None, 'mergeQueueEntry': None,
                }
                gh_db.write_text(json.dumps(db_now), encoding='utf-8')
                loc2 = hc.read_json(self.doc / '_run/task-local.json')
                loc2['prepared']['M1-T2'].update(prState='created', pr=12)
                hc.write_json(self.doc / '_run/task-local.json', loc2)
                os.environ['PATH'] = env['PATH']
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        workflow_state.capture_head(self.doc, 'M1-T2', 'cap-main-pr12', bootstrap=True)
                finally:
                    os.environ['PATH'] = old_path

                cr, _, snap3 = _http_req(port, 'POST', '/api/runtime/refresh', post_h, {'github': False})
                self.assertEqual(cr, 200)
                t3_sched = {t['id']: t for t in snap3['scheduling']['tasks']}['M1-T3']
                self.assertTrue(t3_sched['bridgeAllowed'])
                self.assertEqual((t3_sched['stackParentTask'], t3_sched['stackParentPr'], t3_sched['stackDepth'], t3_sched['stackRemind']),
                                 ('M1-T2', 12, 3, True))
                cand_ids = [c['id'] for c in snap3['scheduling']['candidates']]
                self.assertNotIn('M1-T3', cand_ids, 'Depth >= 3 task must require human confirmation, not silent autopilot')
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_console_ui_unprepared_tasks_enabled_and_offline_clean(self):
        """Verifies unprepared tasks light up in online console, unauthenticated impl disables autostart, and offline HTML has zero dispatch clutter."""
        p = routing.payload_for('M1-T1', 'M1-T2', deps={'M1-T2': ['M1-T1']})
        # Simulate a freshly built project where neither task has run `prepare-task` yet!
        p['runtime']['tasks'] = {}
        html = build_docs.HTML
        p['_core'] = html[html.index('var HO = PR.handoff || {};'):html.index('C.metrics = function(){')]
        p['_cons'] = html[html.index('function handBody(){'):html.index('C.html = function')]
        script = r"""
const vm = require('vm');
const data = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const ctx = {C: {}, D: data, DT: data.data, PR: data.pres, window: {MAINTENANCE: {pendingTasks: [], needsReview: []}},
  localStorage: {getItem: () => null, setItem: () => {}}, esc: s => String(s == null ? '' : s),
  document: {querySelector: () => null, getElementById: () => null}};
vm.createContext(ctx);
vm.runInContext(data._core + '\n' + data._cons, ctx);
const offlineHtml = ctx.handBody();

ctx.BRIDGE.connected = true;
ctx.BRIDGE.config = {
  preferOrca: false, maxConcurrency: 3, autoReview: true, autoMerge: false,
  roleRoutes: {
    impl: {agent: 'claude', model: 'claude-sonnet-4-6', effort: 'high'},
    review: {agent: 'opencode', model: 'opencode/deepseek-r1', effort: 'max'},
    bug: {agent: 'grok', model: 'grok-4.7', effort: 'high'}
  },
  taskOverrides: {'M1-T1': {impl: {agent: 'claude', model: 'claude-opus-4-6', effort: 'xhigh'}}}
};
ctx.BRIDGE.discovery = {
  orca: {installed: false, running: false, installedAgents: []},
  agents: [
    {id: 'claude', displayName: 'Claude Code', installed: true, authenticated: true, loginHint: 'claude auth login', defaultModel: 'claude-sonnet-4-6', models: [{id: 'claude-sonnet-4-6', label: 'claude-sonnet-4-6'}, {id: 'claude-opus-4-6', label: 'claude-opus-4-6'}], effortLevels: ['low','medium','high','xhigh'], defaultEffort: 'high'},
    {id: 'opencode', displayName: 'OpenCode', installed: true, authenticated: true, loginHint: 'opencode auth login', defaultModel: 'opencode/deepseek-r1', models: [{id: 'opencode/deepseek-r1', label: 'opencode/deepseek-r1'}], effortLevels: ['low','high','max'], defaultEffort: 'high'},
    {id: 'grok', displayName: 'Grok CLI', installed: true, authenticated: false, loginHint: 'grok login', defaultModel: 'grok-4.7', models: [{id: 'grok-4.7', label: 'grok-4.7'}], effortLevels: ['off','low','medium','high'], defaultEffort: 'high'}
  ]
};
ctx.BRIDGE.autopilot = {active: false, dispatchedCount: 0};
ctx.BRIDGE.runs = [];
const onlineHtml = ctx.handBody();

// Switch default impl route to unauthenticated grok -> b-autostart must become disabled!
ctx.BRIDGE.config.roleRoutes.impl = {agent: 'grok', model: 'grok-4.7', effort: 'high'};
const unauthOnlineHtml = ctx.handBody();
process.stdout.write(JSON.stringify({offlineHtml, onlineHtml, unauthOnlineHtml}));
"""
        res = subprocess.run(['node', '-e', script], input=json.dumps(p, ensure_ascii=False),
                             capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertIn('data-act="b-copycmd"', out['offlineHtml'])
        self.assertNotIn('data-act="b-dispatch"', out['offlineHtml'])

        # Unprepared M1-T1 auto-expands batch 0 (`hbatch open`) and enables `b-dispatch`, while M1-T2 (waiting on M1-T1) is disabled!
        self.assertIn('<div class="hbatch open" data-batch="0">', out['onlineHtml'])
        self.assertIn('data-act="b-dispatch" data-role="impl" data-task="M1-T1" title="', out['onlineHtml'])
        self.assertIn('data-act="b-dispatch" data-role="impl" data-task="M1-T2" disabled', out['onlineHtml'])
        self.assertIn('data-act="b-dispatch" data-role="bug"', out['onlineHtml'])
        self.assertIn('claude · claude-opus-4-6 · xhigh ★', out['onlineHtml'])

        # Unauthenticated default impl disables `b-autostart`
        self.assertIn('data-act="b-autostart" disabled', out['unauthOnlineHtml'])


if __name__ == '__main__':
    unittest.main()
