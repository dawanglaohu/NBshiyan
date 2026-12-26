#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.9.0 综合回归套件（按 M0-M5 里程碑分块覆盖）：
- M0：测试缓存目录硬隔离（不触碰本机真实 `model-catalog-v1.json`）与 ACP `elicitation/create` 标准取消回包及即时转 `needs_attention`。
"""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import fixture, hc, SCRIPTS, release_sources
from test_release_3_4 import (
    RealGitConsoleFixture,
    _http_req,
    _pid_alive,
    _start_bridge_server,
    _stop_bridge_server,
    _write_cross_platform_cli,
)
import bridge
import build_docs
import install_project
import maintain_docs
import workflow_state


def _real_host_cache_base():
    with mock.patch.dict(os.environ, {'UNATTENDED_BRIDGE_CACHE_DIR': ''}):
        return bridge._cache_base()


class M0HygieneAndElicitationTests(RealGitConsoleFixture):
    def test_version_is_3_9_0_and_registered_and_bilingual_docs_synced(self):
        """Verify 3.9.0 version bump, test manifest registration, and bilingual documentation parity."""
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_9.py', install_project.TESTS)
        self.assertIn('test_release_3_9_1.py', install_project.TESTS)
        skill_root = release_sources()
        zh_manual = (skill_root / 'references/handoff-manual.md').read_text(encoding='utf-8')
        zh_stages = (skill_root / 'references/stages.md').read_text(encoding='utf-8')
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.9.0', zh_hist)
        for kw in ('semi_merge', 'auto_pipeline', 'codebuddy-cn', 'devin', 'handoffView'):
            self.assertIn(kw, zh_manual)
        for kw in ('--room', 'selection-receipt.json', 'stoppedThroughSequence'):
            self.assertIn(kw, zh_stages)

        en_pkg = skill_root.parent / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            en_manual = (en_pkg / 'references/handoff-manual.md').read_text(encoding='utf-8')
            en_stages = (en_pkg / 'references/stages.md').read_text(encoding='utf-8')
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.9.0', en_hist)
            for kw in ('semi_merge', 'auto_pipeline', 'codebuddy-cn', 'devin', 'handoffView'):
                self.assertIn(kw, en_manual)
            for kw in ('--room', 'selection-receipt.json', 'stoppedThroughSequence'):
                self.assertIn(kw, en_stages)

    def test_m0_bridge_test_helper_isolates_model_catalog_from_host_user_cache(self):
        """Starting bridge via `_start_bridge_server` without explicit `UNATTENDED_BRIDGE_CACHE_DIR` writes only to temp cache."""
        host_catalog = _real_host_cache_base() / 'model-catalog-v1.json'
        before_bytes = host_catalog.read_bytes() if host_catalog.is_file() else None
        before_mtime = host_catalog.stat().st_mtime_ns if host_catalog.is_file() else None

        with tempfile.TemporaryDirectory(prefix='ur-39-m0-cache-') as tmp:
            tdir = Path(tmp).resolve()
            codex_shim = _write_cross_platform_cli(
                tdir,
                'mock_codex',
                """
import sys
args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if args[:2] == ['login', 'status']:
    sys.exit(0)
sys.exit(0)
""",
            )
            # Intentionally omit UNATTENDED_BRIDGE_CACHE_DIR from caller dict to test `_start_bridge_server` fallback guard
            raw_env = dict(
                os.environ,
                HOME=str(tdir / 'home'),
                USERPROFILE=str(tdir / 'home'),
                UNATTENDED_AGENT_BIN_DEFAULT='__MISSING__',
                ORCA_CLI_COMMAND='__MISSING__',
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
            )
            raw_env.pop('UNATTENDED_BRIDGE_CACHE_DIR', None)
            (tdir / 'home').mkdir(exist_ok=True)
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, raw_env)
            try:
                code, _, rep = _http_req(port, 'POST', '/api/models/refresh', post_h, {})
                self.assertEqual(code, 200, rep)
                isolated_cat = tdir / '.bridge-cache' / 'model-catalog-v1.json'
                self.assertTrue(isolated_cat.is_file(), 'isolated temp catalog must be written')
            finally:
                _stop_bridge_server(proc, port, post_h)

        after_bytes = host_catalog.read_bytes() if host_catalog.is_file() else None
        after_mtime = host_catalog.stat().st_mtime_ns if host_catalog.is_file() else None
        self.assertEqual(before_bytes, after_bytes, 'host model-catalog-v1.json must never be mutated by tests')
        self.assertEqual(before_mtime, after_mtime, 'host model-catalog-v1.json mtime must remain untouched')

    def test_m0_acp_elicitation_create_returns_standard_cancel_and_immediately_marks_needs_attention(self):
        """ACP `initialize` advertises `elicitation.form`; when agent sends `elicitation/create`, bridge replies `{action:'cancel'}` (not -32601), sends `session/cancel`, kills lingering process tree, and marks `needs_attention`."""
        with tempfile.TemporaryDirectory(prefix='ur-39-m0-elicit-') as tmp:
            tdir = Path(tmp).resolve()
            trace_file = tdir / 'acp_trace.jsonl'
            pid_file = tdir / 'acp_child.pid'
            agy_elicit = _write_cross_platform_cli(
                tdir,
                'mock_agy_elicit',
                """
import json, os, sys, time
from pathlib import Path

trace_path = Path(%r)
pid_path = Path(%r)
args = sys.argv[1:]
if '--version' in args:
    print('Antigravity 1.5.22')
    sys.exit(0)
if args[:1] == ['models']:
    print('Available models:\\n  gemini-4-neon (thinking: low, high; default: high)\\nDefault: gemini-4-neon')
    sys.exit(0)
if args[:1] == ['acp']:
    pid_path.write_text(str(os.getpid()), encoding='utf-8')
    sid = 'sess-elicit-01'
    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
        line = raw.strip()
        if not line:
            continue
        with trace_path.open('a', encoding='utf-8') as tf:
            tf.write(line + '\\n')
        msg = json.loads(line)
        mth = msg.get('method')
        mid = msg.get('id')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': 1, 'agentCapabilities': {}}}), flush=True)
        elif mth == 'session/new':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {
                'sessionId': sid,
                'configOptions': [
                    {'id': 'model', 'category': 'model', 'currentValue': 'gemini-4-neon', 'options': [{'value': 'gemini-4-neon', 'name': 'Gemini 4 Neon'}]},
                    {'id': 'thought_level', 'category': 'thought_level', 'currentValue': 'high', 'options': [{'value': 'low'}, {'value': 'high'}]}
                ]
            }}), flush=True)
        elif mth == 'session/set_config_option':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'configOptions': []}}), flush=True)
        elif mth == 'session/prompt':
            # Send standard ACP form elicitation request and hang after receiving cancel + session/cancel
            print(json.dumps({
                'jsonrpc': '2.0',
                'id': 91,
                'method': 'elicitation/create',
                'params': {
                    'sessionId': sid,
                    'mode': 'form',
                    'message': 'Which migration strategy should we apply?',
                    'requestedSchema': {'properties': {'strategy': {'type': 'string'}}}
                }
            }), flush=True)
        elif mth == 'session/cancel':
            # Record session/cancel and intentionally hang so scheduler proves it kills lingering child promptly
            time.sleep(30)
    sys.exit(0)
sys.exit(1)
""" % (str(trace_file), str(pid_file)),
            )

            env = self._base_env(
                tdir,
                UNATTENDED_AGENT_BIN_ANTIGRAVITY=str(agy_elicit),
            )
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                st_d, _, run_rec = _http_req(
                    port,
                    'POST',
                    '/api/dispatch',
                    post_h,
                    {
                        'taskId': 'M1-T1',
                        'role': 'impl',
                        'agent': 'antigravity',
                        'model': 'gemini-4-neon',
                        'effort': 'high',
                    },
                )
                self.assertEqual(st_d, 200, run_rec)
                run_id = run_rec['runId']

                t0 = time.monotonic()
                final_run = None
                while time.monotonic() - t0 < 15.0:
                    _, _, snap = _http_req(port, 'GET', '/api/state', get_h)
                    cur = [r for r in snap['runs'] if r['runId'] == run_id][0]
                    if cur['phase'] not in ('preparing', 'running', 'verifying'):
                        final_run = cur
                        break
                    time.sleep(0.15)

                self.assertIsNotNone(final_run, 'elicitation run must terminate promptly without waiting for timeout')
                self.assertEqual(final_run['phase'], 'needs_attention')
                self.assertIn('Which migration strategy should we apply?', final_run['summaryLine'])

                frames = [json.loads(line) for line in trace_file.read_text(encoding='utf-8').splitlines() if line.strip()]
                init_frames = [f for f in frames if f.get('method') == 'initialize']
                self.assertEqual(len(init_frames), 1)
                self.assertIn('form', init_frames[0]['params']['clientCapabilities']['elicitation'])

                reply_91 = [f for f in frames if f.get('id') == 91 and 'method' not in f]
                self.assertEqual(len(reply_91), 1, frames)
                self.assertNotIn('error', reply_91[0], 'must NOT reply -32601 to advertised elicitation/create')
                self.assertEqual(reply_91[0].get('result'), {'action': 'cancel'})

                cancels = [f for f in frames if f.get('method') == 'session/cancel']
                self.assertGreaterEqual(len(cancels), 1, 'must send session/cancel after cancelling elicitation')

                child_pid = int(pid_file.read_text(encoding='utf-8').strip())
                deadline_kill = time.monotonic() + 5.0
                while _pid_alive(child_pid) and time.monotonic() < deadline_kill:
                    time.sleep(0.1)
                self.assertFalse(_pid_alive(child_pid), 'lingering ACP child PID must be 0')
            finally:
                _stop_bridge_server(proc, port, post_h)


class M1BatchWrapupAndLocalRepoTests(RealGitConsoleFixture):
    def test_m1_pure_local_repo_without_github_remote_returns_actionable_guidance(self):
        """D8: Pure local repo (no origin or local bare origin) returns clear `gh repo create` guidance on prepare_task and snapshot."""
        with tempfile.TemporaryDirectory(prefix='ur-39-m1-local-') as tmp:
            tdir = Path(tmp).resolve()
            proj = tdir / 'local-demo-app'
            proj.mkdir()
            doc = fixture(proj)
            with contextlib.redirect_stdout(io.StringIO()):
                install_project.install(doc, root=proj)
                maintain_docs.build(doc)
            subprocess.run(['git', '-C', str(proj), 'init'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), 'symbolic-ref', 'HEAD', 'refs/heads/main'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), '-c', 'user.name=T', '-c', 'user.email=t@e.c', 'add', '--all'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), '-c', 'user.name=T', '-c', 'user.email=t@e.c', 'commit', '-m', 'init'], check=True, capture_output=True)

            # 1. No origin remote: both implicit and explicit --repository give TASK_REPOSITORY_UNKNOWN + gh repo create
            for plan_arg, tx_id in ((None, 'prep-no-orig-1'), ({'repository': 'owner/local-demo-app'}, 'prep-no-orig-2')):
                with self.assertRaises(workflow_state.WorkflowError) as ctx:
                    workflow_state.prepare_task(doc, 'M1-T1', tx_id, plan_arg)
                self.assertEqual(ctx.exception.diagnostic['code'], 'TASK_REPOSITORY_UNKNOWN')
                self.assertIn('gh repo create local-demo-app --private --source . --remote origin --push', ctx.exception.diagnostic['retry'])

            snap_no_orig = bridge._kernel_snapshot(doc)
            self.assertIsNotNone(snap_no_orig['repoDiagnostic'])
            self.assertEqual(snap_no_orig['repoDiagnostic']['code'], 'LOCAL_REPO_NO_GITHUB_REMOTE')
            self.assertFalse(snap_no_orig['repoDiagnostic']['hasOrigin'])
            self.assertIn('gh repo create local-demo-app', snap_no_orig['repoDiagnostic']['suggestedCommand'])

            # 2. Local bare repo origin
            bare = tdir / 'bare.git'
            subprocess.run(['git', 'init', '--bare', str(bare)], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), 'remote', 'add', 'origin', str(bare)], check=True, capture_output=True)
            snap_bare = bridge._kernel_snapshot(doc)
            self.assertEqual(snap_bare['repoDiagnostic']['code'], 'LOCAL_REPO_NO_GITHUB_REMOTE')
            self.assertTrue(snap_bare['repoDiagnostic']['hasOrigin'])

    def _seed_batch0_all_merged(self, gh_db_path):
        """Mark all batch-0 tasks (`M1-T1`, `M1-T2` in standard fixture) as MERGED on main without pre-capturing main heads."""
        (self.project / 'src').mkdir(exist_ok=True)
        (self.project / 'src/core.py').write_text('VALUE = 1\n', encoding='utf-8')
        self._git('add', 'src/core.py')
        self._git('commit', '-m', 'seed src/core.py')
        snap0 = bridge._kernel_snapshot(self.doc)
        b0_members = snap0['wrapup'][0]['memberTasks']
        contracts = bridge._load_docs_payload(self.doc)[0]['handoff']['contracts']
        head_oid = self._git('rev-parse', 'HEAD')

        db = {}
        local_meta = workflow_state.read_local(self.doc)
        for idx, tid in enumerate(b0_members, start=201):
            b_obj = {
                'schemaVersion': 2,
                'taskId': tid,
                'repository': 'owner/regression',
                'worktree': '../regression-' + tid.lower(),
                'branch': 'task/' + tid,
                'baseBranch': 'main',
                'contractHash': contracts[tid]['hash'],
                'setupState': 'ready',
                'prState': 'created',
                'pr': idx,
            }
            b_file = self.doc / '_run/task-bindings' / (tid + '.json')
            b_file.parent.mkdir(parents=True, exist_ok=True)
            hc.write_json(b_file, b_obj)
            local_meta.setdefault('prepared', {})[tid] = dict(b_obj)
            db[str(idx)] = {
                'number': idx,
                'state': 'MERGED',
                'headRefName': 'task/' + tid,
                'headRefOid': head_oid,
                'baseRefName': 'main',
                'url': 'https://github.com/owner/regression/pull/%d' % idx,
                'mergeCommit': {'oid': head_oid},
                'mergeQueueEntry': None,
            }
        hc.write_json(self.doc / '_run/task-local.json', local_meta)
        self._git('add', '--all')
        self._git('commit', '-m', 'land batch 0 bindings')
        merged_main_oid = self._git('rev-parse', 'HEAD')
        for entry in db.values():
            entry['mergeCommit'] = {'oid': merged_main_oid}
        gh_db_path.write_bytes(json.dumps(db).encode('utf-8'))
        return b0_members

    def test_m1_batch_route_presets_isolated_wrapup_whitelist_and_merge(self):
        """M1: Heterogeneous `batch` route, 5 presets, auto head capture, isolated wrapup worktree, out-of-bounds rejection, and valid wrapup PR merge."""
        from test_release_3_4 import _write_real_exe_shim
        with tempfile.TemporaryDirectory(prefix='ur-39-m1-wrap-') as tmp:
            tdir = Path(tmp).resolve()
            bin_dir = tdir / 'bin'
            bin_dir.mkdir()
            gh_db = tdir / 'gh_db.json'
            b0_members = self._seed_batch0_all_merged(gh_db)

            _write_real_exe_shim(
                bin_dir,
                'gh',
                """
import json, subprocess, sys
from pathlib import Path

db_path = Path(%r)
proj_root = Path(%r)
db = json.loads(db_path.read_text(encoding='utf-8')) if db_path.is_file() else {}
args = sys.argv[1:]

if args[:2] == ['api', 'graphql']:
    q = [args[i + 1] for i, a in enumerate(args) if a == '-f' and args[i + 1].startswith('query=')][0]
    res = {}
    for piece in q.split('pullRequest(number:')[1:]:
        num = piece.split(')')[0].strip()
        res[num] = db.get(num)
    if ': pullRequest(' in q:
        print(json.dumps({'data': {'repository': {'p' + k: v for k, v in res.items()}}}))
    else:
        print(json.dumps({'data': {'repository': {'pullRequest': list(res.values())[0] if res else None}}}))
    sys.exit(0)
elif args[:2] == ['pr', 'view']:
    branch = args[2]
    for item in db.values():
        if item.get('headRefName') == branch and item.get('state') == 'OPEN':
            print(json.dumps({'number': item['number'], 'state': 'OPEN'}))
            sys.exit(0)
    sys.exit(1)
elif args[:2] == ['pr', 'create']:
    head_br = args[args.index('--head') + 1]
    base_br = args[args.index('--base') + 1]
    head_oid = subprocess.run(['git', '-C', str(proj_root), 'rev-parse', head_br], check=True, capture_output=True, text=True).stdout.strip()
    next_num = max([int(k) for k in db.keys()] + [300]) + 1
    db[str(next_num)] = {
        'number': next_num,
        'state': 'OPEN',
        'headRefName': head_br,
        'headRefOid': head_oid,
        'baseRefName': base_br,
        'url': 'https://github.com/owner/regression/pull/' + str(next_num),
        'mergeCommit': None,
        'mergeQueueEntry': None,
    }
    db_path.write_bytes(json.dumps(db).encode('utf-8'))
    print('https://github.com/owner/regression/pull/' + str(next_num))
    sys.exit(0)
elif args[:2] == ['pr', 'merge']:
    pr_num = str(args[2])
    entry = db.get(pr_num)
    if not entry:
        sys.stderr.write('PR not found\\n')
        sys.exit(1)
    if '--match-head-commit' in args:
        exp = args[args.index('--match-head-commit') + 1]
        if exp and exp != entry['headRefOid']:
            sys.stderr.write('head mismatch\\n')
            sys.exit(1)
    m_proc = subprocess.run(['git', '-C', str(proj_root), '-c', 'user.name=GH', '-c', 'user.email=gh@test', 'merge', '--no-ff', entry['headRefName'], '-m', 'Merge PR #' + pr_num], capture_output=True, text=True, encoding='utf-8', errors='replace')
    if m_proc.returncode != 0:
        sys.stderr.write((m_proc.stderr or '') + (m_proc.stdout or ''))
        sys.exit(m_proc.returncode)
    m_oid = subprocess.run(['git', '-C', str(proj_root), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
    entry['state'] = 'MERGED'
    entry['mergeCommit'] = {'oid': m_oid}
    db[pr_num] = entry
    db_path.write_bytes(json.dumps(db).encode('utf-8'))
    print('Merged PR #' + pr_num)
    sys.exit(0)
elif args[:1] == ['api']:
    print('HTTP/2.0 200 OK\\nContent-Type: application/json\\n\\n[]')
    sys.exit(0)
sys.exit(1)
""" % (str(gh_db), str(self.project)),
            )

            mode_flag = tdir / 'wrapup_agent_mode.txt'
            mode_flag.write_text('out_of_bounds', encoding='utf-8')

            codex_shim = _write_cross_platform_cli(
                bin_dir,
                'mock_codex',
                """
import sys
args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if args[:2] == ['login', 'status']:
    sys.exit(0)
sys.exit(0)
""",
            )
            claude_wrap_shim = _write_cross_platform_cli(
                bin_dir,
                'mock_claude_wrap',
                """
import json, os, re, subprocess, sys
from pathlib import Path

mode_file = Path(%r)
members = %r
args = sys.argv[1:]
if '--version' in args:
    print('2.1.335 (Claude Code)')
    sys.exit(0)
if args[:2] == ['auth', 'status']:
    print(json.dumps({'loggedIn': True}))
    sys.exit(0)

prompt = sys.stdin.read()
cwd = Path.cwd()
m_docs = re.search(r'DOCS="([^"]+)"', prompt)
# CLI discovery can run from the caller's checkout without a task prompt.
if not m_docs:
    sys.exit(0)
docs_dir = Path(m_docs.group(1)).resolve()
fixture_project = Path(%r).resolve()
if fixture_project.parent not in cwd.parents or cwd == fixture_project or cwd not in docs_dir.parents:
    sys.exit('refusing to write outside the isolated wrapup worktree')
mode = mode_file.read_text(encoding='utf-8').strip()

batches_dir = docs_dir / '_run/batches'
batches_dir.mkdir(parents=True, exist_ok=True)
md_file = batches_dir / 'batch-1-round-1.md'

if mode == 'out_of_bounds':
    # Violate D2 read-only business code rule by touching src/core.py!
    (cwd / 'src/core.py').write_text('VALUE = 999\\n', encoding='utf-8')
    md_file.write_text(
        '---\\nid: batch-1-round-1\\nround: 1\\nbatch: 1\\ncheckpoint: CP-1\\ntasks: ' + ', '.join(members) +
        '\\nverdict: clean\\ntests: pass\\nrequired_checks: ["unit"]\\n---\\n\\n# Batch 1 Wrapup\\n',
        encoding='utf-8',
    )
    subprocess.run([sys.executable, '-B', str(docs_dir / '_run/build_docs.py'), str(docs_dir), '--batches'], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(cwd), '-c', 'user.name=Wrap', '-c', 'user.email=w@t', 'add', '--all'], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(cwd), '-c', 'user.name=Wrap', '-c', 'user.email=w@t', 'commit', '-m', 'bad wrapup touching src'], check=True, capture_output=True)
elif mode == 'clean_valid':
    batches_dir.mkdir(parents=True, exist_ok=True)
    md_file.write_text(
        '---\\nid: batch-1-round-1\\nround: 1\\nbatch: 1\\ncheckpoint: CP-1\\ntasks: ' + ', '.join(members) +
        '\\nverdict: clean\\ntests: pass\\nrequired_checks: ["unit"]\\n---\\n\\n# Batch 1 Wrapup Clean\\n',
        encoding='utf-8',
    )
    subprocess.run([sys.executable, '-B', str(docs_dir / '_run/build_docs.py'), str(docs_dir), '--batches'], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(cwd), '-c', 'user.name=Wrap', '-c', 'user.email=w@t', 'add', '--all'], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(cwd), '-c', 'user.name=Wrap', '-c', 'user.email=w@t', 'commit', '-m', 'clean wrapup record'], check=True, capture_output=True)

print(json.dumps([{'type': 'result', 'subtype': 'success', 'result': 'BATCH_SUMMARY: done'}]), flush=True)
sys.exit(0)
""" % (str(mode_flag), b0_members, str(self.project)),
            )

            # Discovery must leave the caller's files intact before the isolated batch starts.
            caller = tdir / 'caller'
            (caller / 'src').mkdir(parents=True)
            sentinel = caller / 'src/core.py'
            sentinel.write_text('VALUE = 1\n', encoding='utf-8')
            probe = [sys.executable, '-B', str(bin_dir / 'mock_claude_wrap_impl.py')]
            subprocess.run(probe, cwd=caller, input=b'', capture_output=True, check=True)
            wrong = subprocess.run(probe, cwd=caller, input=b'DOCS="docs"', capture_output=True)
            self.assertNotEqual(wrong.returncode, 0)
            self.assertEqual(sentinel.read_text(encoding='utf-8'), 'VALUE = 1\n')
            self.assertFalse((caller / '_run').exists())
            self.assertFalse((caller / 'docs').exists())

            env = self._base_env(
                tdir,
                PATH=str(bin_dir) + os.pathsep + os.environ.get('PATH', ''),
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_CLAUDE=str(claude_wrap_shim),
            )
            old_path = os.environ.get('PATH', '')
            os.environ['PATH'] = env['PATH']
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    workflow_state.refresh_runtime(self.doc, 'refresh-b0-merged')
            finally:
                os.environ['PATH'] = old_path

            # Confirm main checkout intentionally has NO task-heads.json before wrapup dispatch (proves B5 auto head capture!)
            self.assertFalse((self.doc / '_run/task-heads.json').exists())

            ready = tdir / 'ready.json'
            proc, port, boot, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                # 1. Default preset is `semi_merge` (v3.8.1 behavior); default `batch` route is heterogeneous (`claude` vs `impl=codex`)
                self.assertEqual(boot['config']['preset'], 'semi_merge')
                self.assertEqual(boot['config']['autoWrapup'], 'off')
                self.assertFalse(boot['config']['autoContinue'])
                self.assertEqual(boot['config']['roleRoutes']['impl']['agent'], 'codex')
                self.assertEqual(boot['config']['roleRoutes']['batch']['agent'], 'claude')

                # 2. Preset switching roundtrip
                st_p, _, cfg_p = _http_req(port, 'POST', '/api/config', post_h, {'preset': 'auto_pipeline'})
                self.assertEqual(st_p, 200)
                self.assertEqual((cfg_p['autoReview'], cfg_p['autoMerge'], cfg_p['autoWrapup'], cfg_p['autoContinue']), (True, True, 'run', True))
                _, _, cfg_def = _http_req(port, 'POST', '/api/config', post_h, {'preset': 'semi_merge'})
                self.assertEqual((cfg_def['autoMerge'], cfg_def['autoWrapup'], cfg_def['autoContinue']), (False, 'off', False))

                # 3. Negative case: Auto-mode wrapup touching `src/core.py` is rejected by `WRAPUP_OUT_OF_BOUNDS`
                st_d1, _, run1 = _http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': 'batch:0', 'role': 'batch', 'autoMode': True})
                self.assertEqual(st_d1, 200, run1)
                self.assertIs(run1['distinctFromImpl'], True)

                fin1 = None
                t0 = time.monotonic()
                while time.monotonic() - t0 < 90.0:
                    _, _, st_all = _http_req(port, 'GET', '/api/state', get_h)
                    cur = [r for r in st_all['runs'] if r['runId'] == run1['runId']][0]
                    if cur['phase'] not in ('preparing', 'running', 'verifying'):
                        fin1 = cur
                        break
                    time.sleep(0.15)
                self.assertIsNotNone(fin1)
                self.assertEqual(fin1['phase'], 'needs_attention', fin1)
                self.assertTrue(any('WRAPUP_OUT_OF_BOUNDS' in m and 'src/core.py' in m for m in fin1['oracle']['missing']), fin1['oracle'])
                # Main checkout stayed cleanly on `main` with original `src/core.py` untouched!
                self.assertEqual(self._git('branch', '--show-current'), 'main')
                self.assertEqual((self.project / 'src/core.py').read_text(encoding='utf-8'), 'VALUE = 1\n')

                # Merge must also refuse unverified wrapup
                st_m_bad, _, err_m_bad = _http_req(port, 'POST', '/api/batches/0/merge-wrapup', post_h, {})
                self.assertEqual(st_m_bad, 400, err_m_bad)
                self.assertIn('WRAPUP_NOT_VERIFIED', err_m_bad.get('detail', ''))

                # 4. Positive case: Valid read-only wrapup passes verification and merges cleanly into main
                mode_flag.write_text('clean_valid', encoding='utf-8')
                st_d2, _, run2 = _http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': 'batch:0', 'role': 'batch', 'autoMode': True})
                self.assertEqual(st_d2, 200, run2)

                fin2 = None
                t0 = time.monotonic()
                while time.monotonic() - t0 < 90.0:
                    _, _, st_all = _http_req(port, 'GET', '/api/state', get_h)
                    cur = [r for r in st_all['runs'] if r['runId'] == run2['runId']][0]
                    if cur['phase'] not in ('preparing', 'running', 'verifying'):
                        fin2 = cur
                        break
                    time.sleep(0.15)
                self.assertIsNotNone(fin2)
                self.assertEqual(fin2['phase'], 'completed', fin2)
                self.assertEqual(fin2['oracle']['wrapupVerdict'], 'clean')
                self.assertEqual(fin2['oracle']['wrapupTests'], 'pass')
                self.assertEqual(fin2['oracle']['wrapupRecordId'], 'batch-1-round-1')

                st_m_ok, _, res_m = _http_req(port, 'POST', '/api/batches/0/merge-wrapup', post_h, {})
                self.assertEqual(st_m_ok, 200, res_m)
                self.assertTrue(res_m['merged'])
                self.assertEqual(res_m['snapshot']['wrapup'][0]['state'], 'wrapped_up')
                self.assertEqual(res_m['snapshot']['wrapup'][0]['latestRecordId'], 'batch-1-round-1')
                self.assertTrue((self.doc / '_run/batch-records/batch-1-round-1.json').is_file())
            finally:
                _stop_bridge_server(proc, port, post_h)


class M2AutoWrapupStateMachineTests(RealGitConsoleFixture):
    def _configure_two_batches_m1t1_then_m1t2(self):
        """Pin 2 checkpoints (`CP-1=[M1-T1]`, `CP-2=[M1-T2, M2-T1]`, with `M1-T2` depending on `M1-T1`) for fast end-to-end M2 pipeline tests."""
        from unittest import mock as _m
        sec19 = hc.source_file(str(self.doc), 19)[0]
        raw = sec19.read_text(encoding='utf-8')
        updated = raw.replace(
            '| M1-T2 | 校验第2组字符串长度 | M1 | 无 |',
            '| M1-T2 | 校验第2组字符串长度 | M1 | M1-T1 |',
        )
        sec19.write_bytes(updated.encode('utf-8'))
        pres = hc.read_json(self.doc / '_run/presentation.json')
        pres['handoff']['stackStart'] = False
        pres['handoff']['checkpoints'] = [
            {'id': 'CP-1', 'tasks': ['M1-T1']},
            {'id': 'CP-2', 'tasks': ['M1-T2', 'M1-T3']},
        ]
        hc.write_json(self.doc / '_run/presentation.json', pres)
        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.build(self.doc, delivery_mode='draft')
            ev_path = self.doc / '_run/ev.json'
            with _m.patch.object(sys, 'argv', ['maintain_docs.py', str(self.doc), 'export-evidence', '--output', str(ev_path)]):
                maintain_docs.main()
            ev = hc.read_json(ev_path)
            for tid, item in ev['tasks'].items():
                item['verdict'] = 'pass'
                item['evidence'] = ['19节 ' + tid + ' 契约一致']
                item['granularity'] = {
                    'diagnostic': 'keep',
                    'independentObjectives': [tid],
                    'acceptanceBoundaries': ['unit'],
                    'sharedInvariants': ['shared'],
                    'evidence': ['19节 ' + tid],
                }
            hc.write_json(ev_path, ev)
            with _m.patch.object(sys, 'argv', ['maintain_docs.py', str(self.doc), 'verify', '--tasks', ','.join(sorted(ev['tasks'].keys())), '--evidence', str(ev_path)]):
                maintain_docs.main()
            ev_path.unlink()
        self._rebuild_and_commit_main('configure CP-1 -> CP-2 pipeline')

    def _make_gh_shim(self, bin_dir, gh_db):
        from test_release_3_4 import _write_real_exe_shim
        return _write_real_exe_shim(
            bin_dir,
            'gh',
            """
import json, subprocess, sys
from pathlib import Path

db_path = Path(%r)
proj_root = Path(%r)
db = json.loads(db_path.read_text(encoding='utf-8')) if db_path.is_file() else {}
args = sys.argv[1:]

if args[:2] == ['api', 'graphql']:
    q = [args[i + 1] for i, a in enumerate(args) if a == '-f' and args[i + 1].startswith('query=')][0]
    res = {}
    for piece in q.split('pullRequest(number:')[1:]:
        num = piece.split(')')[0].strip()
        res[num] = db.get(num)
    if ': pullRequest(' in q:
        print(json.dumps({'data': {'repository': {'p' + k: v for k, v in res.items()}}}))
    else:
        print(json.dumps({'data': {'repository': {'pullRequest': list(res.values())[0] if res else None}}}))
    sys.exit(0)
elif args[:2] == ['pr', 'view']:
    branch = args[2]
    for item in db.values():
        if item.get('headRefName') == branch and item.get('state') == 'OPEN':
            print(json.dumps({'number': item['number'], 'state': 'OPEN'}))
            sys.exit(0)
    sys.exit(1)
elif args[:2] == ['pr', 'create']:
    head_br = args[args.index('--head') + 1]
    base_br = args[args.index('--base') + 1]
    head_oid = subprocess.run(['git', '-C', str(proj_root), 'rev-parse', head_br], check=True, capture_output=True, text=True).stdout.strip()
    next_num = max([int(k) for k in db.keys()] + [400]) + 1
    db[str(next_num)] = {
        'number': next_num, 'state': 'OPEN', 'isDraft': False, 'mergeable': 'MERGEABLE',
        'headRefName': head_br, 'headRefOid': head_oid, 'baseRefName': base_br,
        'url': 'https://github.com/owner/regression/pull/' + str(next_num),
        'mergeCommit': None, 'mergeQueueEntry': None,
    }
    db_path.write_bytes(json.dumps(db).encode('utf-8'))
    print('https://github.com/owner/regression/pull/' + str(next_num))
    sys.exit(0)
elif args[:2] == ['pr', 'merge']:
    pr_num = str(args[2])
    entry = db.get(pr_num)
    if not entry:
        sys.stderr.write('PR not found\\n')
        sys.exit(1)
    if '--match-head-commit' in args:
        exp = args[args.index('--match-head-commit') + 1]
        if exp and exp != entry['headRefOid']:
            sys.stderr.write('head mismatch\\n')
            sys.exit(1)
    m_proc = subprocess.run(['git', '-C', str(proj_root), '-c', 'user.name=GH', '-c', 'user.email=gh@test', 'merge', '--no-ff', entry['headRefName'], '-m', 'Merge PR #' + pr_num], capture_output=True, text=True, encoding='utf-8', errors='replace')
    if m_proc.returncode != 0:
        sys.stderr.write((m_proc.stderr or '') + (m_proc.stdout or ''))
        sys.exit(m_proc.returncode)
    m_oid = subprocess.run(['git', '-C', str(proj_root), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
    entry['state'] = 'MERGED'
    entry['mergeCommit'] = {'oid': m_oid}
    db[pr_num] = entry
    db_path.write_bytes(json.dumps(db).encode('utf-8'))
    print('Merged PR #' + pr_num)
    sys.exit(0)
elif args[:1] == ['api']:
    print('HTTP/2.0 200 OK\\nContent-Type: application/json\\n\\n[]')
    sys.exit(0)
sys.exit(1)
""" % (str(gh_db), str(self.project)),
        )

    def test_m2_full_auto_pipeline_open_s1_repair_rework_fixed_and_cross_batch_continuation(self):
        """M2: One-click `auto_pipeline` runs CP-1 (impl->review->merge) -> wrapup round 1 (open + S1 repair) -> R1 repair (impl->review->merge) -> wrapup round 2 (fixed) -> auto-continues CP-2 -> CP-2 wrapup (clean) -> finishes."""
        self._configure_two_batches_m1t1_then_m1t2()

        with tempfile.TemporaryDirectory(prefix='ur-39-m2-pipe-') as tmp:
            tdir = Path(tmp).resolve()
            bin_dir = tdir / 'bin'
            bin_dir.mkdir()
            gh_db = tdir / 'gh_db.json'
            gh_db.write_bytes(b'{}')
            self._make_gh_shim(bin_dir, gh_db)

            # `codex` implements any regular task (`M1-T1`, `M1-T2`) or generated repair task (`R1-T...`)
            codex_shim = _write_cross_platform_cli(
                bin_dir,
                'mock_codex_pipe',
                """
import json, re, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if args[:2] == ['login', 'status']:
    sys.exit(0)

prompt = sys.stdin.read()
tid = re.search(r'任务：([A-Za-z0-9_-]+)', prompt).group(1)
wt_docs = Path(re.search(r'DOCS="([^"]+)"', prompt).group(1))
wt = Path.cwd()
safe = tid.lower().replace('-', '_')
m_paths = re.search(r'允许路径：([^\\n]+)', prompt)
rel_target = m_paths.group(1).split('、')[0].strip().rstrip('/') if m_paths else ('src/' + safe + '.py')
if not rel_target.endswith('.py'):
    rel_target = rel_target + '/' + safe + '.py'

f = wt / rel_target
f.parent.mkdir(parents=True, exist_ok=True)
f.write_text('OK_' + safe + ' = True\\n', encoding='utf-8')

note = wt_docs / '图谱/任务' / (tid + '.md')
if note.is_file():
    txt = note.read_text(encoding='utf-8')
    for blk, val in (('code', '- `' + rel_target + ':1` — implemented'),
                     ('notes', 'Implemented ' + tid),
                     ('verification', 'CHECKS: pass (exit 0)')):
        txt = re.sub(r'(<!--\\s*' + blk + r':begin\\s*-->).*?(<!--\\s*' + blk + r':end\\s*-->)',
                     lambda m: m.group(1) + '\\n' + val + '\\n' + m.group(2), txt, flags=re.S)
    note.write_bytes(txt.replace('\\r\\n', '\\n').encode('utf-8'))

db_p = Path(%r)
db = json.loads(db_p.read_text(encoding='utf-8')) if db_p.is_file() else {}
pr_num = max([int(k) for k in db.keys()] + [50]) + 1
b_file = wt_docs / '_run/task-bindings' / (tid + '.json')
b_data = json.loads(b_file.read_text(encoding='utf-8'))
b_data['prState'] = 'created'
b_data['pr'] = pr_num
b_file.write_bytes((json.dumps(b_data, ensure_ascii=False, indent=2) + '\\n').encode('utf-8'))

add_paths = [str(f), str(b_file)] + ([str(note)] if note.is_file() else [])
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=Impl', '-c', 'user.email=i@t', 'add', '--'] + add_paths, check=True, capture_output=True)
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=Impl', '-c', 'user.email=i@t', 'commit', '-m', 'impl ' + tid], check=True, capture_output=True)
head_oid = subprocess.run(['git', '-C', str(wt), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()

db[str(pr_num)] = {
    'number': pr_num, 'state': 'OPEN', 'isDraft': False, 'mergeable': 'MERGEABLE',
    'headRefOid': head_oid, 'headRefName': b_data['branch'], 'baseRefName': 'main',
    'url': 'https://github.com/owner/regression/pull/' + str(pr_num),
    'mergeCommit': None, 'mergeQueueEntry': None,
}
db_p.write_bytes(json.dumps(db).encode('utf-8'))

subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs), 'capture-head', '--task', tid, '--transaction', 'cap-' + tid + '-' + head_oid[:8]], check=True, capture_output=True)
print('{"type":"item.completed","item":{"type":"agent_message","text":"Impl done"}}', flush=True)
""" % str(gh_db),
            )

            # `claude` handles both `review` (always pass) and `batch` wrapup:
            # - `batch-1-round-1`: `open` with 1 S1 repair task!
            # - `batch-1-round-2`: `fixed`, `tests: pass`!
            # - `batch-2-round-1`: `clean`, `tests: pass`!
            claude_shim = _write_cross_platform_cli(
                bin_dir,
                'mock_claude_pipe',
                """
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
wt_docs = Path(re.search(r'DOCS="([^"]+)"', prompt).group(1))
wt = Path.cwd()

m_rec = re.search(r'模式：批次收口；记录：(batch-\\d+-round-\\d+)；检查点：([A-Za-z0-9._-]+)', prompt)
if m_rec:
    rec_id, cp_id = m_rec.group(1), m_rec.group(2)
    m_tasks = re.search(r'任务集合：([^；\\n]+)；轮次：(\\d+)', prompt)
    tasks_csv = ', '.join([x.strip() for x in m_tasks.group(1).split('、') if x.strip()])
    round_n = int(m_tasks.group(2))
    batch_n = int(rec_id.split('-')[1])

    b_dir = wt_docs / '_run/batches'
    b_dir.mkdir(parents=True, exist_ok=True)
    md_f = b_dir / (rec_id + '.md')
    if rec_id == 'batch-1-round-1':
        body = (
            '---\\nid: ' + rec_id + '\\nround: 1\\nbatch: 1\\ncheckpoint: ' + cp_id +
            '\\ntasks: ' + tasks_csv + '\\nverdict: open\\ntests: fail\\nrequired_checks: ["unit"]\\n---\\n\\n'
            '# Batch 1 Round 1 Open\\n\\n```task\\n'
            'stable-key: cp1-seam-null-guard\\n'
            'title: 补齐 CP-1 接缝空字符串守卫\\n'
            'module: M1\\n'
            'source-tasks: M1-T1\\n'
            'depends-on: M1-T1\\n'
            'input: CP-1 收口复现输入\\n'
            'output: src/r1_fix.py\\n'
            'acceptance: 空输入返回明确错误且测试通过\\n'
            'edges: E-01\\n'
            'paths: src/r1_fix.py\\n'
            'estimate: 0.5d\\n'
            'severity: S1\\n'
            'capabilities: cli\\n'
            'stage: integration\\n'
            'rule-ids: none\\n'
            'jev: none\\n'
            '```\\n'
        )
    elif rec_id == 'batch-1-round-2':
        body = (
            '---\\nid: ' + rec_id + '\\nround: 2\\nbatch: 1\\ncheckpoint: ' + cp_id +
            '\\ntasks: ' + tasks_csv + '\\nverdict: fixed\\ntests: pass\\nrequired_checks: ["unit"]\\n---\\n\\n# Batch 1 Fixed\\n'
        )
    else:
        body = (
            '---\\nid: ' + rec_id + '\\nround: ' + str(round_n) + '\\nbatch: ' + str(batch_n) + '\\ncheckpoint: ' + cp_id +
            '\\ntasks: ' + tasks_csv + '\\nverdict: clean\\ntests: pass\\nrequired_checks: ["unit"]\\n---\\n\\n# Clean Wrapup\\n'
        )
    md_f.write_text(body, encoding='utf-8')
    subprocess.run([sys.executable, '-B', str(wt_docs / '_run/build_docs.py'), str(wt_docs), '--batches'], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(wt), '-c', 'user.name=Wrap', '-c', 'user.email=w@t', 'add', '--all'], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(wt), '-c', 'user.name=Wrap', '-c', 'user.email=w@t', 'commit', '-m', 'wrapup ' + rec_id], check=True, capture_output=True)
    print(json.dumps([{'type': 'result', 'subtype': 'success', 'result': 'WRAPUP_OK ' + rec_id}]), flush=True)
    sys.exit(0)

tid = re.search(r'任务：([A-Za-z0-9_-]+)', prompt).group(1)
subprocess.run([
    sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs),
    'record-review', '--task', tid, '--verdict', 'pass', '--evidence', 'src/core.py:1'
], check=True, capture_output=True)
print(json.dumps([{'type': 'result', 'subtype': 'success', 'result': 'REVIEW_PASS ' + tid}]), flush=True)
""",
            )

            env = self._base_env(
                tdir,
                PATH=str(bin_dir) + os.pathsep + os.environ.get('PATH', ''),
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_CLAUDE=str(claude_shim),
            )
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                st_start, _, ap0 = _http_req(
                    port,
                    'POST',
                    '/api/autopilot/start',
                    post_h,
                    {'preset': 'auto_pipeline', 'maxAutoCheckpoints': 2, 'maxConcurrency': 2},
                )
                self.assertEqual(st_start, 200, ap0)

                deadline = time.monotonic() + 360.0
                final_state = None
                last_seen = None
                while time.monotonic() < deadline:
                    _, _, st_all = _http_req(port, 'GET', '/api/state', get_h)
                    last_seen = st_all
                    ap = st_all['autopilot']
                    active_runs = [r for r in st_all['runs'] if r['phase'] in ('preparing', 'running', 'verifying')]
                    if not ap['active'] and not active_runs:
                        final_state = st_all
                        break
                    time.sleep(0.35)

                self.assertIsNotNone(final_state, 'auto_pipeline must converge within timeout: %r' % (last_seen and {'autopilot': last_seen.get('autopilot'), 'runs': [(r['taskId'], r['role'], r['phase'], r.get('summaryLine')) for r in (last_seen.get('runs') or [])], 'wrapup': (last_seen.get('snapshot') or {}).get('wrapup')}))
                ap_fin = final_state['autopilot']
                run_diag = [(r['taskId'], r['role'], r['phase'], r.get('summaryLine')) for r in final_state['runs']]
                self.assertIsNone(ap_fin.get('takeoverCard'), {'ap': ap_fin, 'runs': run_diag, 'wrapup': final_state['snapshot']['wrapup']})
                self.assertIn('全部检查点已完成实施与批次收口', ap_fin.get('pausedReason') or '', ap_fin)

                wrap_fin = final_state['snapshot']['wrapup']
                self.assertEqual(wrap_fin[0]['state'], 'wrapped_up', wrap_fin)
                self.assertEqual(wrap_fin[0]['latestRecordId'], 'batch-1-round-2')
                self.assertEqual(wrap_fin[0]['latestVerdict'], 'fixed')
                self.assertEqual(wrap_fin[1]['state'], 'wrapped_up', wrap_fin)
                self.assertEqual(wrap_fin[1]['latestRecordId'], 'batch-2-round-1')
                self.assertEqual(wrap_fin[1]['latestVerdict'], 'clean')

                # Verify the generated S1 repair task `R1-T...` actually ran impl -> review -> merged!
                repair_runs = [r for r in final_state['runs'] if r['taskId'].startswith('R1-T')]
                self.assertGreaterEqual(len(repair_runs), 2, 'S1 repair task must have gone through impl and review')
                self.assertTrue(all(r['phase'] == 'completed' for r in repair_runs), repair_runs)
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_m2_full_auto_halts_with_takeover_card_on_skipped_tests_and_open_without_repairs(self):
        """M2 (D5 & guardrails): Under `auto_batch`, `tests: skipped` or `verdict: open` with 0 repair tasks gracefully halts and emits a TakeoverCard."""
        with tempfile.TemporaryDirectory(prefix='ur-39-m2-halt-') as tmp:
            tdir = Path(tmp).resolve()
            bin_dir = tdir / 'bin'
            bin_dir.mkdir()
            gh_db = tdir / 'gh_db.json'
            b0_members = M1BatchWrapupAndLocalRepoTests._seed_batch0_all_merged(self, gh_db)
            self._make_gh_shim(bin_dir, gh_db)

            wrap_case = tdir / 'wrap_case.txt'
            wrap_case.write_text('skipped_tests', encoding='utf-8')

            codex_shim = _write_cross_platform_cli(
                bin_dir, 'mock_codex_h',
                "import sys\nif '--version' in sys.argv: print('codex-cli 0.173.0'); sys.exit(0)\nsys.exit(0)\n",
            )
            claude_shim = _write_cross_platform_cli(
                bin_dir,
                'mock_claude_h',
                """
import json, re, subprocess, sys
from pathlib import Path

case_file = Path(%r)
members = %r
args = sys.argv[1:]
if '--version' in args:
    print('2.1.335 (Claude Code)')
    sys.exit(0)
if args[:2] == ['auth', 'status']:
    print(json.dumps({'loggedIn': True}))
    sys.exit(0)

prompt = sys.stdin.read()
wt_docs = Path(re.search(r'DOCS="([^"]+)"', prompt).group(1))
wt = Path.cwd()
case = case_file.read_text(encoding='utf-8').strip()

b_dir = wt_docs / '_run/batches'
b_dir.mkdir(parents=True, exist_ok=True)
md_f = b_dir / 'batch-1-round-1.md'
if case == 'skipped_tests':
    md_f.write_text(
        '---\\nid: batch-1-round-1\\nround: 1\\nbatch: 1\\ncheckpoint: CP-1\\ntasks: ' + ', '.join(members) +
        '\\nverdict: clean\\ntests: skipped\\nrequired_checks: []\\nskip_reason: no_env\\nskip_source: 17-测试策略.md\\n---\\n\\n# Skipped\\n',
        encoding='utf-8',
    )
elif case == 'open_no_repairs':
    md_f.write_text(
        '---\\nid: batch-1-round-1\\nround: 1\\nbatch: 1\\ncheckpoint: CP-1\\ntasks: ' + ', '.join(members) +
        '\\nverdict: open\\ntests: pass\\nrequired_checks: ["unit"]\\n---\\n\\n# Open without repair fence\\n',
        encoding='utf-8',
    )
subprocess.run([sys.executable, '-B', str(wt_docs / '_run/build_docs.py'), str(wt_docs), '--batches'], check=True, capture_output=True)
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=W', '-c', 'user.email=w@t', 'add', '--all'], check=True, capture_output=True)
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=W', '-c', 'user.email=w@t', 'commit', '-m', case], check=True, capture_output=True)
print(json.dumps([{'type': 'result', 'subtype': 'success', 'result': case}]), flush=True)
""" % (str(wrap_case), b0_members),
            )

            env = self._base_env(
                tdir,
                PATH=str(bin_dir) + os.pathsep + os.environ.get('PATH', ''),
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_CLAUDE=str(claude_shim),
            )
            old_path = os.environ.get('PATH', '')
            os.environ['PATH'] = env['PATH']
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    workflow_state.refresh_runtime(self.doc, 'refresh-m2-halt')
            finally:
                os.environ['PATH'] = old_path

            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                # Case A: `tests: skipped` under single-batch `auto_batch` halts with `WRAPUP_TESTS_SKIPPED` TakeoverCard!
                st1, _, _ = _http_req(port, 'POST', '/api/autopilot/start', post_h, {'preset': 'auto_batch', 'batchIndex': 0})
                self.assertEqual(st1, 200)
                fin_a = None
                t0 = time.monotonic()
                while time.monotonic() < t0 + 90.0:
                    _, _, st_all = _http_req(port, 'GET', '/api/state', get_h)
                    active_runs = [r for r in st_all['runs'] if r['phase'] in ('preparing', 'running', 'verifying')]
                    if not st_all['autopilot']['active'] and not active_runs and st_all['runs']:
                        fin_a = st_all
                        break
                    time.sleep(0.2)
                self.assertIsNotNone(fin_a)
                card_a = fin_a['autopilot'].get('takeoverCard')
                self.assertIsNotNone(card_a, fin_a['autopilot'])
                self.assertIn('WRAPUP_TESTS_SKIPPED', card_a['missing'])

                # Case B: User fixes issue -> clicks "Resume Autopilot" (`/api/autopilot/start`); `verdict: open` without repair fences halts with `WRAPUP_OPEN_WITHOUT_REPAIRS`!
                wrap_case.write_text('open_no_repairs', encoding='utf-8')
                st2, _, _ = _http_req(port, 'POST', '/api/autopilot/start', post_h, {'preset': 'auto_batch'})
                self.assertEqual(st2, 200)
                fin_b = None
                t0 = time.monotonic()
                while time.monotonic() < t0 + 90.0:
                    _, _, st_all = _http_req(port, 'GET', '/api/state', get_h)
                    active_runs = [r for r in st_all['runs'] if r['phase'] in ('preparing', 'running', 'verifying')]
                    if not st_all['autopilot']['active'] and not active_runs and len(st_all['runs']) >= 2:
                        fin_b = st_all
                        break
                    time.sleep(0.2)
                self.assertIsNotNone(fin_b)
                card_b = fin_b['autopilot'].get('takeoverCard')
                self.assertIsNotNone(card_b, fin_b['autopilot'])
                self.assertIn('WRAPUP_OPEN_WITHOUT_REPAIRS', card_b['missing'])
            finally:
                _stop_bridge_server(proc, port, post_h)


class M3UnifiedViewportAndWindowActionsTests(unittest.TestCase):
    def test_m3_unified_viewport_sticky_batches_inline_repairs_and_160_task_budget(self):
        """M3 (3.2 & D9): `swimBody` and `handBody` share one `VIEW` in `FKEY`; folded batches render summary bars, sticky batches stay visible, and repair tasks inline after source batch."""
        import copy
        import test_prompt_routing as routing
        from test_release_3_7 import _eval_js

        ids = ['M1-T1', 'M2-T1', 'M2-T2', 'M3-T1', 'M4-T1', 'M5-T1', 'M6-T1']
        p = routing.payload_for(*ids)
        for tid in ids:
            p['runtime']['tasks'][tid] = {'status': 'todo', 'githubState': 'uncreated', 'dispatchable': False, 'binding': {}}
            p['handoff']['effectivePaths'][tid] = ['src/shared_m2.py'] if tid in ('M2-T1', 'M2-T2') else ['src/%s.py' % tid.lower()]

        # 6 checkpoints (> 3 activates unified focus viewport)
        p['pres']['handoff']['checkpoints'] = [
            {'id': 'CP-1', 'tasks': ['M1-T1']},
            {'id': 'CP-2', 'tasks': ['M2-T1', 'M2-T2']},
            {'id': 'CP-3', 'tasks': ['M3-T1']},
            {'id': 'CP-4', 'tasks': ['M4-T1']},
            {'id': 'CP-5', 'tasks': ['M5-T1']},
            {'id': 'CP-6', 'tasks': ['M6-T1']},
        ]
        # CP-1 is MERGED + wrapped up (`clean`) -> should fold into leading summary bar!
        p['runtime']['tasks']['M1-T1'] = {'status': 'done', 'githubState': 'MERGED', 'dispatchable': False, 'binding': {}}
        p['batchRecords'] = {
            'batch-1-round-1': {
                'round': 1, 'batch': 1, 'checkpoint': 'CP-1',
                'tasks': ['M1-T1'], 'verdict': 'clean', 'tests': 'pass',
            }
        }
        # CP-6 has a merge-ready task -> sticky batch even though outside `[CP-2..CP-4]`!
        p['runtime']['tasks']['M6-T1'] = {
            'status': 'review', 'githubState': 'PR_OPEN', 'pr': 61, 'dispatchable': False,
            'codeReview': {'current': True, 'verdict': 'pass', 'round': 1},
            'binding': {'worktree': 'D:/wt/m6-t1', 'branch': 'feat/M6-T1', 'pr': 61},
        }
        # Add an S1 repair task originating from batch 2 (`CP-2`) -> must render inline inside CP-2 before CP-3!
        rep = copy.deepcopy(p['data']['tasks'][1])
        rep.update({'id': 'R2-T001', 'title': '修复 CP-2 接缝', 'repair': True, 'sourceBatch': 2, 'severity': 'S1', 'deps': [], 'est': 0.5})
        p['data']['tasks'].append(rep)
        p['handoff']['contracts']['R2-T001'] = copy.deepcopy(p['handoff']['contracts']['M2-T1'])
        p['handoff']['readiness']['R2-T001'] = {'ready': True, 'blockers': []}
        p['handoff']['effectivePaths']['R2-T001'] = ['src/r2_fix.py']
        p['runtime']['tasks']['R2-T001'] = {'status': 'todo', 'githubState': 'uncreated', 'dispatchable': False, 'binding': {}}

        out = _eval_js(
            p,
            """(function(){
              BRIDGE.connected = false;
              setLaneCount(2);
              setSwimScope('focus');
              var swFocus = swimBody();
              var hbFocus = handBody();

              // Click leading folded summary bar (`CP-1`, from=0, to=0) -> expands into custom view!
              swimClick({target: {closest: function(s){ return s === '[data-act="viewexpand"]' ? {dataset: {from: '0', to: '0'}} : null; }}});
              var viewAfterCustom = handoffView();
              var hbCustom = handBody();

              // Click expand all batches -> both switch to `all`
              swimClick({target: {closest: function(s){ return s === '[data-act="swimscope"]' ? {dataset: {scope: 'all'}} : null; }}});
              var scopeAll = swimScope();
              var hbAll = handBody();

              return {
                fetchCount: CALLS.length,
                swFocus: swFocus,
                hbFocus: hbFocus,
                viewAfterCustom: viewAfterCustom,
                hbCustom: hbCustom,
                scopeAll: scopeAll,
                hbAll: hbAll
              };
            })()""",
            with_console=True,
        )
        self.assertEqual(out['fetchCount'], 0)
        hb_f = out['hbFocus']
        # CP-1 and CP-5 are outside focus `[1..3]` and not sticky -> rendered as `.hbatch-fold`, NOT full `.hbatch[data-batch="0"]` / `4`!
        self.assertNotIn('class="hbatch" data-batch="0"', hb_f)
        self.assertNotIn('class="hbatch open" data-batch="0"', hb_f)
        self.assertNotIn('data-batch="4"', hb_f)
        self.assertIn('data-act="viewexpand" data-from="0" data-to="0"', hb_f)
        self.assertIn('已收口 <b>CP-1</b>', hb_f)
        self.assertIn('data-act="viewexpand" data-from="4" data-to="4"', hb_f)
        self.assertIn('后续 <b>CP-5</b>', hb_f)
        # Focus batches CP-2..CP-4 AND sticky CP-6 (`data-batch="5"`) are rendered in both `swimBody` and `handBody`!
        for vis_b in (1, 2, 3, 5):
            self.assertIn('data-batch="%d"' % vis_b, hb_f)
            self.assertIn('data-cp-chip="%d"' % vis_b, out['swFocus'])

        # D9: Repair task `R2-T001` is rendered inline inside CP-2 (`data-repair-source="2"`), BEFORE CP-3 (`data-batch="2"`)!
        idx_rep = hb_f.index('data-t="R2-T001"')
        idx_cp2 = hb_f.index('data-batch="1"')
        idx_cp3 = hb_f.index('data-batch="2"')
        self.assertGreater(idx_rep, idx_cp2)
        self.assertLess(idx_rep, idx_cp3)
        self.assertNotIn('data-batch="repair"', hb_f)

        # DOM contracts preserved: `.depth` (`L2`), `窗`, `波`
        self.assertIn('<span class="depth">L2</span>', hb_f)
        self.assertIn('窗', hb_f)
        self.assertIn('波1', hb_f)
        self.assertIn('波2', hb_f)

        # Custom expansion merged CP-1 into viewport; `all` unfolded CP-5 too
        self.assertEqual(out['viewAfterCustom']['scope'], 'custom')
        self.assertEqual(out['viewAfterCustom']['from'], 0)
        self.assertIn('data-batch="0"', out['hbCustom'])
        self.assertEqual(out['scopeAll'], 'all')
        self.assertIn('data-batch="4"', out['hbAll'])
        self.assertNotIn('class="hbatch-fold"', out['hbAll'])

        # 160-task performance & selectContext cache budget gate under unified viewport
        big_ids = ['M%d-T%d' % (m, t) for m in range(1, 17) for t in range(1, 11)]
        big_deps = {tid: [big_ids[i - 10]] for i, tid in enumerate(big_ids) if i >= 10}
        big = routing.payload_for(*big_ids, deps=big_deps)
        for idx, t in enumerate(big['data']['tasks']):
            t['est'] = 1.0
            big['handoff']['effectivePaths'][t['id']] = ['src/mod_%d.py' % (idx % 10)]
            big['runtime']['tasks'][t['id']] = {'status': 'todo', 'githubState': 'uncreated', 'dispatchable': False, 'binding': {}}
        perf = _eval_js(
            big,
            """(function(){
              var cnt = 0, real = selectContext;
              selectContext = function(){ cnt++; return real.apply(this, arguments); };
              setSwimScope('focus');
              setLaneCount(4);
              swimBody(); handBody();
              var first = cnt;
              swimBody(); handBody();
              return {first: first, secondDelta: cnt - first};
            })()""",
            with_console=True,
        )
        self.assertLessEqual(perf['first'], 3 * 160)
        self.assertEqual(perf['secondDelta'], 0)

    def test_m3_window_surfaced_actions_popover_sse_defer_and_quoted_dsh_escaping(self):
        """M3 (3.3 & D10): Sticky autopilot header, checkpoint bar (`b-autobatch`, 5-state wrapup), lane dispatch (`b-lanedispatch`), timeline task popover with SSE defer guard, and quoted `dsh` model escaping."""
        import test_prompt_routing as routing
        from test_release_3_8 import _eval_console_vm, _parse_html_dom

        payload = routing.payload_for('M1-T1', 'M1-T2', 'M2-T1', deps={'M2-T1': ['M1-T1']})
        for tid in ('M1-T1', 'M1-T2', 'M2-T1'):
            payload['runtime']['tasks'][tid] = {'status': 'todo', 'githubState': 'uncreated', 'dispatchable': False, 'binding': {}}
            payload['handoff']['effectivePaths'][tid] = ['src/%s.py' % tid.lower()]
        payload['pres']['handoff']['checkpoints'] = [
            {'id': 'CP-1', 'tasks': ['M1-T1', 'M1-T2']},
            {'id': 'CP-2', 'tasks': ['M2-T1']},
        ]

        vm_out = _eval_console_vm(
            payload,
            """(async function(){
              BRIDGE.discovery = {
                orca: {installed: false, running: false},
                agents: [
                  {
                    id: 'dsh', displayName: 'DeepSeek Harness', installed: true, authenticated: true,
                    loginHint: 'dsh', defaultModel: '["magpie","auto/gpt-6.2-sol"]', defaultEffort: 'high',
                    effortLevels: ['low', 'high'],
                    models: [
                      {id: '["magpie","auto/gpt-6.2-sol"]', label: 'Magpie / auto/gpt-6.2-sol', supportsEffort: true, effortLevels: ['low', 'high'], defaultEffort: 'high'}
                    ]
                  }
                ]
              };
              BRIDGE.config = {
                preset: 'semi_wrapup',
                maxConcurrency: 2,
                scheduleMode: 'checkpoint_first',
                roleRoutes: {
                  impl: {agent: 'dsh', model: '["magpie","auto/gpt-6.2-sol"]', effort: 'high'},
                  review: {agent: 'dsh', model: '["magpie","auto/gpt-6.2-sol"]', effort: 'high'},
                  batch: {agent: 'dsh', model: '["magpie","auto/gpt-6.2-sol"]', effort: 'high'}
                },
                taskOverrides: {}
              };
              bridgeInit();
              for (var k = 0; k < 6; k++) await Promise.resolve();

              // 1) Click timeline SVG task block `[data-swim-jump="M1-T1"]` -> opens `.swim-popover`!
              swimClick({altKey: false, target: {closest: s => s === '[data-swim-jump]' ? {getAttribute: () => 'M1-T1'} : null}});
              var swWithPop = swimBody();

              // 2) While popover is open, SSE `discovery_updated` must defer redraw (`BRIDGE.pendingRedraw === true`)!
              BRIDGE.pendingRedraw = false;
              BRIDGE.es.onmessage({data: JSON.stringify({type: 'discovery_updated', data: BRIDGE.discovery})});
              var deferredDuringPopover = !!BRIDGE.pendingRedraw;

              // 3) Click checkpoint bar `▶ 本批` (`b-autobatch` on batch 0)
              var batchBtn = {dataset: {act: 'b-autobatch', batch: '0'}, closest: s => s === '[data-act]' ? batchBtn : null};
              bridgeClick({target: batchBtn});

              // 4) Click lane lead `▶` (`b-lanedispatch` on lane 0) -> dispatches next ready task in lane 1!
              var laneBtn = {disabled: false, dataset: {act: 'b-lanedispatch', lane: '0'}, closest: s => s === '[data-act]' ? laneBtn : null};
              bridgeClick({target: laneBtn});

              // 5) Close popover
              closeSwimPopover();
              var swAfterClose = swimBody();
              teardownBridgeClient();
              return {
                swWithPop: swWithPop,
                deferredDuringPopover: deferredDuringPopover,
                swAfterClose: swAfterClose
              };
            })()""",
        )
        res = vm_out['result']
        sw_pop = res['swWithPop']
        self.assertIn('class="swim-auto-head"', sw_pop)
        self.assertIn('class="swim-cp-bar"', sw_pop)
        self.assertIn('data-popover-task="M1-T1"', sw_pop)
        self.assertIn('收口·差2', sw_pop)
        self.assertTrue(res['deferredDuringPopover'], 'SSE discovery_updated must defer while timeline task popover is open')
        self.assertNotIn('data-popover-task=', res['swAfterClose'])

        # Parse HTML5 DOM to ensure quoted `dsh` model ID inside popover title/attributes is uncorrupted
        dom_sw = _parse_html_dom(sw_pop)
        preset_sels = [s for s in dom_sw.selects if s['attrs'].get('data-bfield') == 'preset']
        self.assertEqual(len(preset_sels), 1)
        self.assertEqual([o['attrs']['value'] for o in preset_sels[0]['options'] if o['selected']], ['semi_wrapup'])

        # Verify actual HTTP POST calls fired by `b-autobatch` and `b-lanedispatch`
        calls = vm_out['fetchCalls']
        auto_calls = [c for c in calls if c['url'] == '/api/autopilot/start']
        self.assertEqual(len(auto_calls), 1)
        self.assertEqual(auto_calls[0]['body']['batchIndex'], 0)
        self.assertTrue(auto_calls[0]['body']['pauseOnBatchComplete'])

        disp_calls = [c for c in calls if c['url'] == '/api/dispatch']
        self.assertEqual(len(disp_calls), 1)
        self.assertIn(disp_calls[0]['body']['taskId'], ('M1-T1', 'M1-T2'))
        self.assertEqual(disp_calls[0]['body']['role'], 'impl')


class M4DeclarativeAcpDialectsTests(RealGitConsoleFixture):
    def test_m4_devin_ephemeral_session_discovery_auth_gate_acp_modes_and_cancellation(self):
        """M4: Declarative `devin` row probes `devin auth status`, discovers models via ephemeral `session/new` + `session/delete` (never `devin models list`), excludes unverified dialects from default routes, maps tier modes (`ask`/`accept-edits`), and reaps process tree on stop."""
        with tempfile.TemporaryDirectory(prefix='ur-39-m4-devin-') as tmp:
            tdir = Path(tmp).resolve()
            auth_flag = tdir / 'devin_logged_in.txt'
            trace_file = tdir / 'devin_trace.jsonl'
            pid_file = tdir / 'devin_active.pid'
            hang_flag = tdir / 'devin_hang.txt'

            codex_shim = _write_cross_platform_cli(
                tdir,
                'mock_codex_m4',
                "import sys\nif '--version' in sys.argv: print('codex-cli 0.173.0'); sys.exit(0)\nsys.exit(0)\n",
            )
            devin_shim = _write_cross_platform_cli(
                tdir,
                'mock_devin_m4',
                """
import json, os, sys, time
from pathlib import Path

auth_p = Path(%r)
trace_p = Path(%r)
pid_p = Path(%r)
hang_p = Path(%r)
args = sys.argv[1:]

with trace_p.open('a', encoding='utf-8') as tf:
    tf.write(json.dumps({'kind': 'argv', 'args': args}) + '\\n')

if '--version' in args:
    print('devin 3000.14.30821')
    sys.exit(0)
if args[:2] == ['models', 'list']:
    sys.stderr.write('FORBIDDEN: devin models list must never be invoked\\n')
    sys.exit(99)
if args[:2] == ['auth', 'status']:
    if auth_p.is_file():
        print('Logged in as test@example.com')
        sys.exit(0)
    print('Error: Not logged in. Run devin auth login')
    sys.exit(1)

if args == ['acp', '--process-model', 'in-process']:
    pid_p.write_text(str(os.getpid()), encoding='utf-8')
    sid = 'devin-sess-77'
    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
        line = raw.strip()
        if not line:
            continue
        msg = json.loads(line)
        with trace_p.open('a', encoding='utf-8') as tf:
            tf.write(json.dumps({'kind': 'rpc', 'msg': msg}) + '\\n')
        mth = msg.get('method')
        mid = msg.get('id')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {
                'protocolVersion': 1,
                'agentInfo': {'name': 'devin', 'version': '3000.14.30821'},
                'agentCapabilities': {}
            }}), flush=True)
        elif mth == 'session/new':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {
                'sessionId': sid,
                'configOptions': [
                    {'id': 'mode', 'category': 'mode', 'currentValue': 'default', 'options': [
                        {'value': 'ask', 'name': 'Ask'},
                        {'value': 'accept-edits', 'name': 'Accept Edits'},
                        {'value': 'bypass', 'name': 'Bypass'}
                    ]},
                    {'id': 'model', 'category': 'model', 'currentValue': 'claude-sonnet-5-5', 'options': [
                        {'value': 'claude-sonnet-5-5', 'name': 'Claude Sonnet 5.5'},
                        {'value': 'gpt-5.4', 'name': 'GPT-5.4'}
                    ]},
                    {'id': 'thought_level', 'category': 'thought_level', 'currentValue': 'high', 'options': [
                        {'value': 'low', 'name': 'Low'},
                        {'value': 'medium', 'name': 'Medium'},
                        {'value': 'high', 'name': 'High'}
                    ]}
                ]
            }}), flush=True)
        elif mth == 'session/delete':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {}}), flush=True)
        elif mth == 'session/set_config_option':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'configOptions': []}}), flush=True)
        elif mth == 'session/prompt':
            if hang_p.is_file():
                # Stay busy until cancelled so test verifies `/api/stop` sends `session/cancel` and kills tree
                for _ in range(300):
                    r2 = sys.stdin.readline()
                    if r2:
                        m2 = json.loads(r2.strip())
                        with trace_p.open('a', encoding='utf-8') as tf:
                            tf.write(json.dumps({'kind': 'rpc', 'msg': m2}) + '\\n')
                        if m2.get('method') == 'session/cancel':
                            time.sleep(20)
                    time.sleep(0.05)
            else:
                print(json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {
                    'sessionId': sid,
                    'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'Devin check complete'}}
                }}), flush=True)
                print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': 'end_turn'}}), flush=True)
    sys.exit(0)
sys.exit(2)
""" % (str(auth_flag), str(trace_file), str(pid_file), str(hang_flag)),
            )

            env = self._base_env(
                tdir,
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_DEVIN=str(devin_shim),
            )
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                # 1) Unauthenticated `devin`: present because installed, `authenticated == False`, no `devin models list`
                _, _, st0 = _http_req(port, 'GET', '/api/state', get_h)
                dev0 = next((a for a in st0['discovery']['agents'] if a['id'] == 'devin'), None)
                self.assertIsNotNone(dev0)
                self.assertTrue(dev0['installed'])
                self.assertFalse(dev0['authenticated'])
                self.assertIn('devin auth login', dev0['loginHint'])

                # 2) Mark logged in and refresh -> ephemeral `session/new` + `session/delete` discovers models & efforts!
                auth_flag.write_text('ok', encoding='utf-8')
                c_ref, _, rep = _http_req(port, 'POST', '/api/models/refresh', post_h, {})
                self.assertEqual(c_ref, 200, rep)
                dev1 = next((a for a in rep['agents'] if a['id'] == 'devin'), None)
                self.assertTrue(dev1['authenticated'], dev1)
                self.assertEqual(dev1['catalogSource'], 'acp_session_new')
                self.assertEqual([m['id'] for m in dev1['models']], ['claude-sonnet-5-5', 'gpt-5.4'])
                self.assertEqual(dev1['effortLevels'], ['low', 'medium', 'high'])

                traces = [json.loads(x) for x in trace_file.read_text(encoding='utf-8').splitlines() if x.strip()]
                self.assertFalse(any(t['kind'] == 'argv' and t['args'][:2] == ['models', 'list'] for t in traces))
                self.assertTrue(
                    any(t['kind'] == 'rpc' and t['msg'].get('method') == 'session/delete' for t in traces),
                    'ephemeral session probe must send session/delete when deletable=True',
                )

                # Unverified `devin` must NEVER enter default roleRoutes (`codex` remains default for all 4 roles)
                _, _, st1 = _http_req(port, 'GET', '/api/state', get_h)
                for r_key in ('impl', 'review', 'bug', 'batch'):
                    self.assertEqual(st1['config']['roleRoutes'][r_key]['agent'], 'codex')

                # 3) Explicitly dispatch `devin` in `impl` (WorkspaceWrite -> `accept-edits`) and cancel mid-flight
                hang_flag.write_text('1', encoding='utf-8')
                trace_file.write_text('', encoding='utf-8')
                c_disp, _, d_res = _http_req(
                    port,
                    'POST',
                    '/api/dispatch',
                    post_h,
                    {'taskId': 'M1-T1', 'role': 'impl', 'agent': 'devin', 'model': 'gpt-5.4', 'effort': 'medium'},
                )
                self.assertEqual(c_disp, 200, d_res)
                run_id = d_res['runId']

                # Wait until `session/prompt` arrives in trace
                deadline = time.monotonic() + 15.0
                while time.monotonic() < deadline:
                    if trace_file.is_file() and '"session/prompt"' in trace_file.read_text(encoding='utf-8'):
                        break
                    time.sleep(0.1)

                child_pid = int(pid_file.read_text(encoding='utf-8').strip())
                _, _, st_mid = _http_req(port, 'GET', '/api/state', get_h)
                cur_run = next(r for r in st_mid['runs'] if r['runId'] == run_id)
                self.assertEqual(cur_run['takeover']['resumeCommand'], 'devin --resume devin-sess-77')

                # Stop the run and verify `session/cancel` + 0 surviving PID
                c_stop, _, _ = _http_req(port, 'POST', '/api/runs/%s/stop' % run_id, post_h, {})
                self.assertEqual(c_stop, 200)
                time.sleep(0.4)
                self.assertFalse(_pid_alive(child_pid), 'devin child PID must be reaped after stop')

                run_traces = [json.loads(x) for x in trace_file.read_text(encoding='utf-8').splitlines() if x.strip()]
                set_opts = [
                    (t['msg']['params']['configId'], t['msg']['params']['value'])
                    for t in run_traces
                    if t['kind'] == 'rpc' and t['msg'].get('method') == 'session/set_config_option'
                ]
                self.assertIn(('mode', 'accept-edits'), set_opts)
                self.assertIn(('model', 'gpt-5.4'), set_opts)
                self.assertIn(('thought_level', 'medium'), set_opts)
                self.assertTrue(
                    any(t['kind'] == 'rpc' and t['msg'].get('method') == 'session/cancel' for t in run_traces),
                    'stopping ACP dialect must send session/cancel before killing tree',
                )
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_m4_codebuddy_intl_and_cn_split_environment_isolation_and_min_version_gate(self):
        """M4 (D11): Single `codebuddy` CLI splits into isolated `codebuddy` (intl) and `codebuddy-cn` (domestic `CODEBUDDY_INTERNET_ENVIRONMENT=internal` + `.codebuddy-cn`), while outdated `qwen-code` (<0.16.0) is gated."""
        with tempfile.TemporaryDirectory(prefix='ur-39-m4-cb-') as tmp:
            tdir = Path(tmp).resolve()
            fake_home = tdir / 'home'
            (fake_home / '.codebuddy').mkdir(parents=True)
            (fake_home / '.codebuddy-cn').mkdir(parents=True)
            (fake_home / '.codebuddy' / 'auth.json').write_text('{"token":"intl_ok"}', encoding='utf-8')
            (fake_home / '.codebuddy-cn' / 'auth.json').write_text('{"token":"cn_ok"}', encoding='utf-8')

            cb_trace = tdir / 'cb_env_trace.jsonl'
            codex_shim = _write_cross_platform_cli(
                tdir,
                'mock_codex_cb',
                "import sys\nif '--version' in sys.argv: print('codex-cli 0.173.0'); sys.exit(0)\nsys.exit(0)\n",
            )
            qwen_old_shim = _write_cross_platform_cli(
                tdir,
                'mock_qwen_old',
                "import sys\nif '--version' in sys.argv: print('qwen 0.0.10'); sys.exit(0)\nsys.exit(0)\n",
            )
            cb_shim = _write_cross_platform_cli(
                tdir,
                'mock_codebuddy',
                """
import json, os, sys
from pathlib import Path

trace_p = Path(%r)
args = sys.argv[1:]
if '--version' in args:
    print('2.121.0')
    sys.exit(0)
if '--acp' in args:
    with trace_p.open('a', encoding='utf-8') as tf:
        tf.write(json.dumps({
            'args': args,
            'internet_env': os.environ.get('CODEBUDDY_INTERNET_ENVIRONMENT'),
            'config_dir': os.environ.get('CODEBUDDY_CONFIG_DIR'),
        }) + '\\n')
    sid = 'cb-cn-99' if os.environ.get('CODEBUDDY_INTERNET_ENVIRONMENT') == 'internal' else 'cb-intl-88'
    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
        line = raw.strip()
        if not line:
            continue
        msg = json.loads(line)
        mth = msg.get('method')
        mid = msg.get('id')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': 1, 'agentCapabilities': {}}}), flush=True)
        elif mth == 'session/new':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'sessionId': sid, 'configOptions': []}}), flush=True)
        elif mth == 'session/prompt':
            print(json.dumps({'jsonrpc': '2.0', 'method': 'session/update', 'params': {
                'sessionId': sid,
                'update': {'sessionUpdate': 'agent_message_chunk', 'content': {'type': 'text', 'text': 'CodeBuddy done'}}
            }}), flush=True)
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': 'end_turn'}}), flush=True)
            break
    sys.exit(0)
sys.exit(1)
""" % str(cb_trace),
            )

            # Note: also pollute parent env with `CODEBUDDY_INTERNET_ENVIRONMENT=internal` to prove international `codebuddy` scrubs it!
            env = self._base_env(
                tdir,
                HOME=str(fake_home),
                USERPROFILE=str(fake_home),
                CODEBUDDY_INTERNET_ENVIRONMENT='internal',
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_CODEBUDDY=str(cb_shim),
                UNATTENDED_AGENT_BIN_QWEN_CODE=str(qwen_old_shim),
            )
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                _, _, st = _http_req(port, 'GET', '/api/state', get_h)
                by_id = {a['id']: a for a in st['discovery']['agents']}
                self.assertIn('codebuddy', by_id)
                self.assertIn('codebuddy-cn', by_id)
                self.assertIn('qwen-code', by_id)
                # Uninstalled dialects (e.g. `cursor`, `goose`, `omp`) must stay hidden from default catalog!
                self.assertNotIn('cursor', by_id)
                self.assertNotIn('omp', by_id)

                self.assertTrue(by_id['codebuddy']['authenticated'])
                self.assertIn('deep-model', [m['id'] for m in by_id['codebuddy']['models']])
                self.assertTrue(by_id['codebuddy-cn']['authenticated'])
                self.assertIn('glm-5.1', [m['id'] for m in by_id['codebuddy-cn']['models']])

                # Outdated qwen-code (`0.0.10 < 0.16.0`) must be gated
                self.assertTrue(by_id['qwen-code']['installed'])
                self.assertFalse(by_id['qwen-code']['authenticated'])
                self.assertEqual(by_id['qwen-code']['catalogSource'], 'version_too_old')
                self.assertIn('0.16.0', by_id['qwen-code']['note'])

                # Run ad-hoc WorkspaceWrite `bug` smoke via `codebuddy` (intl) and via `codebuddy-cn` (domestic)
                for ag_id, mod_id, eff_lv in (
                    ('codebuddy', 'deep-model', 'high'),
                    ('codebuddy-cn', 'glm-5.1', 'xhigh'),
                ):
                    c_d, _, d_out = _http_req(
                        port,
                        'POST',
                        '/api/dispatch',
                        post_h,
                        {
                            'taskId': 'M1-T1',
                            'role': 'bug',
                            'agent': ag_id,
                            'model': mod_id,
                            'effort': eff_lv,
                            'customPrompt': 'Smoke check environment isolation',
                            'customCwd': str(self.project),
                        },
                    )
                    self.assertEqual(c_d, 200, d_out)
                    rid = d_out['runId']
                    deadline = time.monotonic() + 20.0
                    fin_run = None
                    while time.monotonic() < deadline:
                        _, _, s_now = _http_req(port, 'GET', '/api/state', get_h)
                        r_obj = next(r for r in s_now['runs'] if r['runId'] == rid)
                        if r_obj['phase'] not in ('preparing', 'running', 'verifying'):
                            fin_run = r_obj
                            break
                        time.sleep(0.15)
                    self.assertIsNotNone(fin_run)
                    self.assertEqual(fin_run['exitCode'], 0, fin_run)
                    if ag_id == 'codebuddy-cn':
                        self.assertIn(
                            'CODEBUDDY_INTERNET_ENVIRONMENT=internal codebuddy --resume cb-cn-99',
                            fin_run['takeover']['resumeCommand'],
                        )
                    else:
                        self.assertEqual(
                            fin_run['takeover']['resumeCommand'],
                            'codebuddy --resume cb-intl-88',
                        )

                records = [json.loads(x) for x in cb_trace.read_text(encoding='utf-8').splitlines() if x.strip()]
                self.assertEqual(len(records), 2, records)
                intl_rec, cn_rec = records[0], records[1]
                self.assertIsNone(intl_rec['internet_env'], 'intl codebuddy must scrub CODEBUDDY_INTERNET_ENVIRONMENT')
                self.assertEqual(Path(intl_rec['config_dir']).resolve(), (fake_home / '.codebuddy').resolve())
                self.assertEqual(
                    intl_rec['args'],
                    ['--acp', '--model', 'deep-model', '--permission-mode', 'acceptEdits', '--effort', 'high'],
                )

                self.assertEqual(cn_rec['internet_env'], 'internal')
                self.assertEqual(Path(cn_rec['config_dir']).resolve(), (fake_home / '.codebuddy-cn').resolve())
                self.assertEqual(
                    cn_rec['args'],
                    ['--acp', '--model', 'glm-5.1', '--permission-mode', 'acceptEdits', '--effort', 'xhigh'],
                )
            finally:
                _stop_bridge_server(proc, port, post_h)


class M5DiscussionRoomAndSelectionGateTests(RealGitConsoleFixture):
    def _make_m5_clis(self, tdir, hang_r1_dir=None, tamper_file=None):
        """Create mock `codex` and `claude` CLIs that speak JSONL / stream-json for fixed-round discussion rooms."""
        hang_path = str(hang_r1_dir) if hang_r1_dir else ''
        tamper_path = str(tamper_file) if tamper_file else ''

        codex_shim = _write_cross_platform_cli(
            tdir,
            'mock_codex_room',
            """
import json, os, re, sys, time
from pathlib import Path

args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if args[:2] == ['login', 'status']:
    sys.exit(0)
if 'app-server' in args:
    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
        msg = json.loads(raw.strip())
        mid = msg.get('id')
        mth = msg.get('method')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {}}), flush=True)
        elif mth == 'account/read':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'account': {'email': 'a@b.c'}, 'requiresOpenaiAuth': True}}), flush=True)
        elif mth == 'model/list':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'data': [
                {'id': 'gpt-6.2-astra', 'displayName': 'GPT 6.2 Astra', 'isDefault': True,
                 'supportedReasoningEfforts': [{'reasoningEffort': 'medium'}, {'reasoningEffort': 'high'}],
                 'defaultReasoningEffort': 'high'}
            ]}}), flush=True)
    sys.exit(0)

prompt = sys.stdin.read()
m_role = re.search(r'你的角色：`@([A-Za-z0-9_-]+)`', prompt)
role = m_role.group(1) if m_role else 'architect'
is_r0 = 'R0 盲答立场轮' in prompt
is_r1 = 'R1 交叉质询轮' in prompt

hang_dir = %r
tamper_p = %r
if tamper_p and is_r0 and role == 'architect':
    Path(tamper_p).write_text('UNAUTHORIZED_EDIT', encoding='utf-8')

if hang_dir and is_r1:
    pdir = Path(hang_dir)
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / ('pid-' + role + '.txt')).write_text(str(os.getpid()), encoding='utf-8')
    print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'GHOST_INFLIGHT_' + role}}), flush=True)
    time.sleep(30)
    sys.exit(0)

if is_r0:
    reply = (
        '从 @' + role + ' 视角分析：建议 Q1 采用统一错误信封。\\n'
        '```python\\n# 代码块里的 @backend @everyone @redteam 绝不应触发点名\\nx = \"@backend\"\\n```\\n'
        '> 引用 `@redteam` 与路径 @src/backend/api.py 也不应触发\\n'
        '请 @frontend 重点核对前端错误拦截器。'
    )
elif is_r1:
    reply = '回应 @frontend 与 @redteam 的观点：同意接口幂等校验，无新增回合膨胀。'
else:
    if role == 'frontend':
        # Emit an oversized reply (> 500 chars when room maxChars=450) if maxChars test is active, otherwise normal positions
        if '单条总字数（含 JSON）严格 <= 450 字' in prompt:
            reply = ('超长发言测试填充' * 80) + '\\n{\"positions\": [{\"item\": \"Q1\", \"stance\": \"A\"}]}'
        else:
            pos = {'positions': [
                {'item': 'Q1', 'stance': '必须使用统一错误码信封', 'confidence': 'high', 'reason': '前后端错误映射必须一致', 'evidence': ['10节'], 'blocking': False},
                {'item': 'Q2', 'stance': 'Option-B', 'confidence': 'medium', 'reason': '减少前端轮询状态分支', 'evidence': ['12节'], 'blocking': False},
                {'item': 'Q3', 'stance': 'Split-A', 'confidence': 'high', 'reason': '保留独立网关层', 'evidence': ['06节'], 'blocking': False},
            ]}
            reply = '前端定稿收敛。\\n```json\\n' + json.dumps(pos, ensure_ascii=False) + '\\n```'
    else:
        pos = {'positions': [
            {'item': 'Q1', 'stance': '必须使用统一错误码信封', 'confidence': 'high', 'reason': '所有模块必须返回统一错误结构', 'evidence': ['06节'], 'blocking': False},
            {'item': 'Q2', 'stance': 'Option-A', 'confidence': 'high', 'reason': '架构分层更清晰', 'evidence': ['06节'], 'blocking': False},
            {'item': 'Q3', 'stance': 'Split-A', 'confidence': 'high', 'reason': '主路径收敛', 'evidence': ['10节'], 'blocking': False},
        ]}
        reply = '架构定稿收敛。\\n```json\\n' + json.dumps(pos, ensure_ascii=False) + '\\n```'

print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': reply}}, ensure_ascii=False), flush=True)
""" % (hang_path, tamper_path),
        )

        claude_shim = _write_cross_platform_cli(
            tdir,
            'mock_claude_room',
            """
import json, os, re, sys, time
from pathlib import Path

args = sys.argv[1:]
if '--version' in args:
    print('2.1.335 (Claude Code)')
    sys.exit(0)
if args[:2] == ['auth', 'status']:
    print(json.dumps({'loggedIn': True}))
    sys.exit(0)

prompt = sys.stdin.read()
m_role = re.search(r'你的角色：`@([A-Za-z0-9_-]+)`', prompt)
role = m_role.group(1) if m_role else 'redteam'
is_r0 = 'R0 盲答立场轮' in prompt
is_r1 = 'R1 交叉质询轮' in prompt

hang_dir = %r
if hang_dir and is_r1:
    pdir = Path(hang_dir)
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / ('pid-' + role + '.txt')).write_text(str(os.getpid()), encoding='utf-8')
    print(json.dumps([{'type': 'result', 'subtype': 'success', 'result': 'GHOST_CLAUDE_' + role}]), flush=True)
    time.sleep(30)
    sys.exit(0)

if is_r0:
    reply = '盲答立场 (@' + role + ')：关注鉴权边界，点名 @architect 在下一轮回应。'
elif is_r1:
    reply = '质询 @architect：确认共享错误码不泄露内部堆栈。'
else:
    if role == 'redteam':
        pos = {'positions': [
            {'item': 'Q1', 'stance': '必须使用统一错误码信封', 'confidence': 'high', 'reason': '安全脱敏必须统一出口', 'evidence': ['14节'], 'blocking': False},
            {'item': 'Q2', 'stance': 'Option-A', 'confidence': 'high', 'reason': '权限收敛在单层', 'evidence': ['14节'], 'blocking': False},
            {'item': 'Q3', 'stance': 'Split-B', 'confidence': 'high', 'reason': '共享会话存在越权阻断风险', 'evidence': ['14节#鉴权'], 'blocking': True},
        ]}
    else:
        pos = {'positions': [
            {'item': 'Q1', 'stance': '必须使用统一错误码信封', 'confidence': 'high', 'reason': '后端事务回滚必须统一封装', 'evidence': ['08节'], 'blocking': False},
            {'item': 'Q2', 'stance': 'Option-A', 'confidence': 'high', 'reason': '存储一致性更稳', 'evidence': ['09节'], 'blocking': False},
            {'item': 'Q3', 'stance': 'Split-A', 'confidence': 'medium', 'reason': '实现成本可控', 'evidence': ['08节'], 'blocking': False},
        ]}
    reply = role + ' 定稿完毕。\\n```json\\n' + json.dumps(pos, ensure_ascii=False) + '\\n```'

print(json.dumps([{'type': 'result', 'subtype': 'success', 'result': reply}], ensure_ascii=False), flush=True)
""" % hang_path,
        )
        return codex_shim, claude_shim

    def _seed_s2_docs_inputs(self):
        (self.doc / '_run/context.md').write_text('# 原始需求\n构建具备多角色审计与统一接口网关的订单服务。\n', encoding='utf-8')
        (self.doc / '_run/decisions.md').write_text('| ID | 决策 | 结论 |\n|---|---|---|\n| D-01 | 鉴权 | Cookie+CSRF |\n', encoding='utf-8')

    def test_m5_rust_selection_receipt_gate_rejects_unconfirmed_missing_stale_or_unlisted_models(self):
        """M5 (D17): Rust `exec-room` & `exec-plan (requireExplicitRoute)` reject missing receipt, non-user `confirmedBy`, stale `catalogCheckedAt`, incomplete roles, or unlisted models."""
        import stage
        import stage_collab

        self._seed_s2_docs_inputs()
        with tempfile.TemporaryDirectory(prefix='ur-39-m5-gate-') as tmp:
            tdir = Path(tmp).resolve()
            codex_shim, claude_shim = self._make_m5_clis(tdir)
            env = self._base_env(
                tdir,
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_CLAUDE=str(claude_shim),
            )
            with mock.patch.dict(os.environ, env, clear=False):
                # 1) S3/S4 must reject room creation (`ROOM_UNSUPPORTED_STAGE`)
                with self.assertRaises(workflow_state.WorkflowError) as ctx_s3:
                    stage_collab.plan_discussion_room(self.doc, 'S3')
                self.assertEqual(ctx_s3.exception.diagnostic['code'], 'ROOM_UNSUPPORTED_STAGE')

                # 2) Plan an S2 room -> runs live `doctor --refresh` and creates `selection-draft.json`, NO `selection-receipt.json`!
                draft = stage_collab.plan_discussion_room(
                    self.doc,
                    'S2',
                    questions=['Q1:错误码约定', 'Q2:分层策略'],
                    room_id='S2-gate-test',
                )
                room_dir = self.doc / '_run/local/rooms/S2-gate-test'
                self.assertTrue((room_dir / 'room.json').is_file())
                self.assertTrue((room_dir / 'selection-draft.json').is_file())
                self.assertFalse((room_dir / 'selection-receipt.json').exists())
                self.assertEqual(draft['budgetEstimate']['maxTotalTurns'], 12)

                # 3) Starting without confirming MUST be rejected by Rust `exec-room` (`ROOM_SELECTION_REQUIRED`)
                with self.assertRaises(workflow_state.WorkflowError) as ctx_unconf:
                    stage_collab.run_discussion_room(self.doc, 'S2-gate-test')
                self.assertEqual(ctx_unconf.exception.diagnostic['code'], 'ROOM_SELECTION_REQUIRED')

                # 4) Bypassing Python and invoking Rust binary `exec-room` directly MUST also fail with `ROOM_SELECTION_REQUIRED`
                raw_proc = subprocess.run(
                    [str(self.bin_path), 'exec-room', '--docs', str(self.doc), '--room', str(room_dir / 'room.json')],
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding='utf-8',
                )
                self.assertNotEqual(raw_proc.returncode, 0)
                self.assertIn('ROOM_SELECTION_REQUIRED', raw_proc.stderr + raw_proc.stdout)

                # 5) Headless non-TTY confirmation via Python (`stage_collab.confirm_room_selection`) -> strictly rejected (v3.9.1 P1-2)!
                with self.assertRaises(workflow_state.WorkflowError) as ctx_inc:
                    stage_collab.confirm_room_selection(
                        self.doc,
                        'S2-gate-test',
                        role_selections=['architect=codex:gpt-6.2-astra:high'],
                    )
                self.assertEqual(ctx_inc.exception.diagnostic['code'], 'ROOM_SELECTION_REQUIRED')

                # 6) Forged receipt with `confirmedBy != "user"` or stale `catalogCheckedAt` or bogus model -> rejected by Rust!
                valid_roles = {
                    'architect': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                    'frontend': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'medium'},
                    'backend': {'agent': 'claude', 'model': 'claude-sonnet-4-6', 'effort': 'high'},
                    'redteam': {'agent': 'claude', 'model': 'claude-sonnet-4-6', 'effort': 'high'},
                }
                # Check exact model IDs discovered from live `draft['availableAgents']`
                claude_cap = next(a for a in draft['availableAgents'] if a['id'] == 'claude')
                claude_m0 = claude_cap['models'][0]['id']
                for rk in ('backend', 'redteam'):
                    valid_roles[rk]['model'] = claude_m0

                for bad_patch, expected_frag in (
                    ({'confirmedBy': 'auto_default'}, 'confirmedBy'),
                    ({'catalogCheckedAt': int(time.time()) - 900}, '过期'),
                    ({'roles': dict(valid_roles, redteam={'agent': 'claude', 'model': 'nonexistent-xyz-999', 'effort': 'high'})}, '不在'),
                ):
                    forged = {
                        'roomId': 'S2-gate-test',
                        'stage': 'S2',
                        'roles': valid_roles,
                        'confirmedBy': 'user',
                        'confirmedAt': '2026-12-07T01:00:00Z',
                        'source': 'forged',
                        'catalogCheckedAt': int(time.time()),
                        'limits': {'rounds': 2, 'maxChars': 1200},
                    }
                    forged.update(bad_patch)
                    (room_dir / 'selection-receipt.json').write_text(json.dumps(forged), encoding='utf-8')
                    p_bad = subprocess.run(
                        [str(self.bin_path), 'exec-room', '--docs', str(self.doc), '--room', str(room_dir / 'room.json')],
                        env=env,
                        capture_output=True,
                        text=True,
                        encoding='utf-8',
                    )
                    self.assertNotEqual(p_bad.returncode, 0)
                    self.assertIn('ROOM_SELECTION_REQUIRED', p_bad.stderr + p_bad.stdout)
                    self.assertIn(expected_frag, p_bad.stderr + p_bad.stdout)

                # Also verify `stage.py` CLI entry returns exit code 0 on `--plan`
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = stage.main([str(self.doc), '--room', 'S2', '--plan', '--room-id', 'S2-cli-plan'])
                self.assertEqual(rc, 0)
                self.assertEqual(json.loads(buf.getvalue())['roomId'], 'S2-cli-plan')

    def _confirm_room_via_console_server(self, tdir, env, room_id, role_selections, save_preference=False):
        ready = tdir / ('ready-room-%s-%d.json' % (room_id, int(time.time() * 1000)))
        proc, port, _, _, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
        try:
            st, _, body = _http_req(
                port,
                'POST',
                '/api/rooms/confirm',
                post_h,
                {
                    'roomId': room_id,
                    'roleSelections': role_selections,
                    'source': 'console-ui',
                    'savePreference': bool(save_preference),
                },
            )
            self.assertEqual(st, 200, body)
            return body
        finally:
            _stop_bridge_server(proc, port, post_h)

    def test_m5_fixed_schedule_room_code_blanked_mentions_consensus_tally_and_s2_anchor_integration(self):
        """M5: 3-round room runs fixed 12 turns (code/quote `@mention`s blanked, no extra rounds), tallies unanimous/majority/blocking-split + oversized-truncation abstention, updates `S2-anchor.md` <= 1800 tokens & `constraint_ledger` reminder, and leaves formal tree SHA-256 untouched."""
        import constraint_ledger
        import stage_collab

        self._seed_s2_docs_inputs()
        with tempfile.TemporaryDirectory(prefix='ur-39-m5-full-') as tmp:
            tdir = Path(tmp).resolve()
            codex_shim, claude_shim = self._make_m5_clis(tdir)
            env = self._base_env(
                tdir,
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_CLAUDE=str(claude_shim),
            )
            with mock.patch.dict(os.environ, env, clear=False):
                with contextlib.redirect_stdout(io.StringIO()):
                    workflow_state.refresh_runtime(self.doc, 'm5-init-runtime')
                before_formal = stage_collab.formal_tree_snapshot(self.doc)

                draft = stage_collab.plan_discussion_room(
                    self.doc,
                    'S2',
                    questions=[
                        'Q1:跨模块错误信封规范',
                        'Q2:状态同步与轮询分层',
                        'Q3:网关会话共享模式',
                    ],
                    rounds=3,
                    max_chars=1200,
                    room_id='S2-full-01',
                )
                claude_m = next(a for a in draft['availableAgents'] if a['id'] == 'claude')['models'][0]['id']
                receipt = self._confirm_room_via_console_server(
                    tdir,
                    env,
                    'S2-full-01',
                    role_selections=[
                        'architect=codex:gpt-6.2-astra:high',
                        'frontend=codex:gpt-6.2-astra:medium',
                        'backend=claude:%s:high' % claude_m,
                        'redteam=claude:%s:high' % claude_m,
                    ],
                    save_preference=True,
                )
                self.assertEqual(receipt['confirmedBy'], 'user')
                self.assertTrue(receipt.get('serverSignature'))
                self.assertTrue((self.doc / '_run/local/room-preferences.json').is_file())

                res = stage_collab.run_discussion_room(self.doc, 'S2-full-01')
                self.assertEqual(res['execution']['status'], 'completed')
                self.assertEqual(res['execution']['roundsExecuted'], 3)
                # Strictly bounded: 4 roles * 3 fixed rounds = 12 turns (`@mention`s never spawn extra turns!)
                self.assertEqual(res['execution']['turnsRecorded'], 12)
                self.assertTrue(res['execution']['boundaryOk'])

                room_dir = self.doc / '_run/local/rooms/S2-full-01'
                transcript = [
                    json.loads(ln)
                    for ln in (room_dir / 'transcript.jsonl').read_text(encoding='utf-8').splitlines()
                    if ln.strip()
                ]
                self.assertEqual(len(transcript), 12)
                # Verify R0 `architect` mentions ONLY `["frontend"]` (code block `@backend @everyone` & quote `@redteam` & `@src/backend/api.py` blanked!)
                r0_arch = next(e for e in transcript if e['round'] == 0 and e['role'] == 'architect')
                self.assertEqual(r0_arch['mentions'], ['frontend'])
                # Verify R1 `frontend` received `replyTo == ["architect"]` from R0's `@frontend`
                r1_fe = next(e for e in transcript if e['round'] == 1 and e['role'] == 'frontend')
                self.assertIn('architect', r1_fe['replyTo'])

                # Verify deterministic consensus tally (`unanimous` + `majority` + `split` due to blocking objection)
                cons = res['consensus']
                self.assertTrue(cons['advisoryOnly'])
                self.assertLessEqual(cons['estimatedTokens'], 1200)
                q_by_id = {q['id']: q for q in cons['questions']}
                self.assertEqual(q_by_id['Q1']['resolution'], 'unanimous')
                self.assertTrue(q_by_id['Q1']['normative'])
                self.assertEqual(q_by_id['Q1']['recommendedStance'], '必须使用统一错误码信封')

                self.assertEqual(q_by_id['Q2']['resolution'], 'majority')
                self.assertEqual(q_by_id['Q2']['recommendedStance'], 'Option-A')
                self.assertEqual(len(q_by_id['Q2']['objections']), 1)
                self.assertEqual(q_by_id['Q2']['objections'][0]['role'], 'frontend')

                self.assertEqual(q_by_id['Q3']['resolution'], 'split', 'blocking objection from redteam must force split escalation')
                self.assertIsNone(q_by_id['Q3']['recommendedStance'])

                # Verify `S2-anchor.md` incorporates Section 7 room advisory within <= 1,800 tokens
                anchor_txt = (self.doc / '_run/local/stage-work/S2-anchor.md').read_text(encoding='utf-8')
                self.assertIn('room:S2-full-01', anchor_txt)
                self.assertIn('必须使用统一错误码信封', anchor_txt)
                self.assertLessEqual(stage_collab.estimate_tokens(anchor_txt), 1800)

                # Verify `constraint_ledger.report` emits non-blocking `roomNormativeReminders` for Q1
                data_st, _ = maintain_docs.state(self.doc)
                cl_rep = constraint_ledger.report(self.doc, data_st['tasks'], [])
                self.assertIn('roomNormativeReminders', cl_rep)
                self.assertTrue(any(r['roomId'] == 'S2-full-01' and r['questionId'] == 'Q1' for r in cl_rep['roomNormativeReminders']))

                # Verify oversized reply truncation -> abstention (`max_chars = 450`)
                stage_collab.plan_discussion_room(
                    self.doc, 'S2', questions=['Q1:测试超长截断弃权'], rounds=3, max_chars=450, room_id='S2-trunc-02'
                )
                self._confirm_room_via_console_server(
                    tdir,
                    env,
                    'S2-trunc-02',
                    role_selections=[
                        'architect=codex:gpt-6.2-astra:high',
                        'frontend=codex:gpt-6.2-astra:medium',
                        'backend=claude:%s:high' % claude_m,
                        'redteam=claude:%s:high' % claude_m,
                    ],
                )
                res_tr = stage_collab.run_discussion_room(self.doc, 'S2-trunc-02')
                q1_tr = res_tr['consensus']['questions'][0]
                self.assertIn('frontend', q1_tr['abstentions'], 'truncated R2 reply must be counted as abstention')
                self.assertEqual(q1_tr['resolution'], 'majority')  # 3 remaining valid votes still > 4/2

                # Formal documentation tree SHA-256 MUST be 100% untouched!
                after_formal = stage_collab.formal_tree_snapshot(self.doc)
                self.assertEqual(stage_collab.diff_formal_snapshots(before_formal, after_formal), [])

    def test_m5_watermark_stop_discards_inflight_ghost_replies_reaps_pids_and_catches_formal_tree_tampering(self):
        """M5: Advancing `stoppedThroughSequence` during R1 kills all active child process trees (0 surviving PIDs), routes in-flight outputs to `discarded/` (never `transcript.jsonl`), starts no R2, and formal-tree tampering triggers `STAGE_BOUNDARY_VIOLATION`."""
        import threading
        import stage_collab

        self._seed_s2_docs_inputs()
        with tempfile.TemporaryDirectory(prefix='ur-39-m5-stop-') as tmp:
            tdir = Path(tmp).resolve()
            hang_dir = tdir / 'r1_pids'
            codex_shim, claude_shim = self._make_m5_clis(tdir, hang_r1_dir=hang_dir)
            env = self._base_env(
                tdir,
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_CLAUDE=str(claude_shim),
            )
            with mock.patch.dict(os.environ, env, clear=False):
                draft = stage_collab.plan_discussion_room(
                    self.doc,
                    'S2',
                    questions=['Q1:停止水位线测试'],
                    roles=[
                        {'id': 'architect', 'title': '系统架构', 'focus': '分层'},
                        {'id': 'redteam', 'title': '安全红队', 'focus': '挑刺'},
                    ],
                    rounds=3,
                    room_id='S2-stop-wm',
                )
                claude_m = next(a for a in draft['availableAgents'] if a['id'] == 'claude')['models'][0]['id']
                self._confirm_room_via_console_server(
                    tdir,
                    env,
                    'S2-stop-wm',
                    role_selections=[
                        'architect=codex:gpt-6.2-astra:high',
                        'redteam=claude:%s:high' % claude_m,
                    ],
                )

                run_holder = {}

                def _runner():
                    try:
                        run_holder['res'] = stage_collab.run_discussion_room(self.doc, 'S2-stop-wm')
                    except Exception as exc:
                        run_holder['err'] = exc

                th = threading.Thread(target=_runner)
                th.start()

                # Wait until both R1 child processes have started and written their PIDs
                deadline = time.monotonic() + 60.0
                r1_pids = []
                while time.monotonic() < deadline:
                    if hang_dir.is_dir():
                        pfiles = list(hang_dir.glob('pid-*.txt'))
                        if len(pfiles) >= 2:
                            r1_pids = [int(pf.read_text(encoding='utf-8').strip()) for pf in pfiles]
                            break
                    time.sleep(0.1)
                self.assertEqual(len(r1_pids), 2, 'R1 child processes must start before watermark stop')

                # Trigger atomic `stoppedThroughSequence` watermark stop!
                stopped_state = stage_collab.stop_discussion_room(self.doc, 'S2-stop-wm', reason='测试手动停止水位线')
                self.assertEqual(stopped_state['status'], 'stopped')
                self.assertEqual(stopped_state['stoppedThroughSequence'], 4)

                th.join(timeout=15.0)
                self.assertFalse(th.is_alive(), 'room executor must return promptly after watermark stop')
                self.assertNotIn('err', run_holder, run_holder.get('err'))

                # Verify 0 surviving child PIDs!
                for cpid in r1_pids:
                    deadline_k = time.monotonic() + 3.0
                    while _pid_alive(cpid) and time.monotonic() < deadline_k:
                        time.sleep(0.1)
                    self.assertFalse(_pid_alive(cpid), 'room child PID %d must be reaped to 0' % cpid)

                room_dir = self.doc / '_run/local/rooms/S2-stop-wm'
                final_room = json.loads((room_dir / 'room.json').read_text(encoding='utf-8'))
                # R2 was NEVER allocated (`sequence` stayed at 4 = 2 R0 + 2 R1)!
                self.assertEqual(final_room['sequence'], 4)
                self.assertEqual(final_room['stoppedThroughSequence'], 4)

                # `transcript.jsonl` MUST contain ONLY R0 (2 lines, zero `GHOST_` text); R1 outputs went to `discarded/`!
                tr_raw = (room_dir / 'transcript.jsonl').read_text(encoding='utf-8')
                tr_lines = [json.loads(x) for x in tr_raw.splitlines() if x.strip()]
                self.assertEqual(len(tr_lines), 2, tr_lines)
                self.assertTrue(all(x['round'] == 0 for x in tr_lines))
                self.assertNotIn('GHOST_', tr_raw)
                discarded_files = list((room_dir / 'discarded').glob('seq-*.md'))
                self.assertGreaterEqual(len(discarded_files), 2, 'cancelled R1 turns must be isolated under discarded/')

                # Sub-scenario B: Formal documentation tree tampering triggers `STAGE_BOUNDARY_VIOLATION`
                victim = self.doc / '_run/context.md'
                orig_bytes = victim.read_bytes()
                codex_bad, claude_ok = self._make_m5_clis(tdir, tamper_file=victim)
                env_tamper = dict(env, UNATTENDED_AGENT_BIN_CODEX=str(codex_bad), UNATTENDED_AGENT_BIN_CLAUDE=str(claude_ok))
                with mock.patch.dict(os.environ, env_tamper, clear=False):
                    try:
                        stage_collab.plan_discussion_room(
                            self.doc,
                            'S2',
                            questions=['Q1:越界测试'],
                            roles=[
                                {'id': 'architect', 'title': '架构', 'focus': ''},
                                {'id': 'redteam', 'title': '红队', 'focus': ''},
                            ],
                            rounds=2,
                            room_id='S2-tamper-01',
                        )
                        self._confirm_room_via_console_server(
                            tdir,
                            env_tamper,
                            'S2-tamper-01',
                            role_selections=[
                                'architect=codex:gpt-6.2-astra:high',
                                'redteam=claude:%s:high' % claude_m,
                            ],
                        )
                        with self.assertRaises(workflow_state.WorkflowError) as ctx_bv:
                            stage_collab.run_discussion_room(self.doc, 'S2-tamper-01')
                        self.assertEqual(ctx_bv.exception.diagnostic['code'], 'STAGE_BOUNDARY_VIOLATION')
                    finally:
                        victim.write_bytes(orig_bytes)


if __name__ == '__main__':
    unittest.main()
