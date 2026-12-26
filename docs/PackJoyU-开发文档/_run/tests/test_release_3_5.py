#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.5.0 综合回归套件：
1) 场景一收尾：单任务与检查点 `impl -> 异构 review -> 有限轮次自动续做 -> 待人工确认合并 (一键确认合并) / 可选 autoMerge -> 下游自动补位` 及轨迹条 UI；
2) 场景二 S1-S6 协同：直接通过 Rust `unattended-bridge exec-plan` 驱动 S1 只读调研、S2 架构基线+异构红队挑刺+`S2-anchor.md` (<=1,800 tokens)、
   S3/S4 隔离草稿箱分章起草+正式文档树 SHA256 防越界校验+`--promote` 原子晋升、S5 覆盖核查、S6 异构三审并行审查与一票否决汇聚。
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

SCRIPTS = Path(__file__).resolve().parents[1]
if (SCRIPTS / 'scripts').is_dir():
    SCRIPTS = SCRIPTS / 'scripts'
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge
import build_docs
import handoff_contract as hc
import install_project
import maintain_docs
import read_context
import review_reply
import stage
import stage_collab
import test_prompt_routing as routing
from test_release_2_3_prompts import LIMITS
from test_release_3_4 import (
    BIND_FAKE_PR,
    RealGitConsoleFixture,
    fake_pr_env,
    _http_req,
    _start_bridge_server,
    _stop_bridge_server,
    _write_cross_platform_cli,
    _write_real_exe_shim,
)
from test_stage import EDGES, SEC11, SEC12, StageBase, run_stage, section


def _run_maintain(doc, *args):
    with mock.patch.object(sys, 'argv', ['maintain_docs.py', str(doc)] + [str(a) for a in args]):
        return maintain_docs.main()


class CheckpointLoopAndMergeTests(RealGitConsoleFixture):
    def _configure_dependency_chain_m1t1_to_m1t2(self):
        """Make M1-T2 depend on M1-T1 so M1-T2 stays locked until M1-T1 is MERGED (when stackStart disabled)."""
        sec19 = hc.source_file(str(self.doc), 19)[0]
        raw = sec19.read_text(encoding='utf-8')
        updated = raw.replace(
            '| M1-T2 | 校验第2组字符串长度 | M1 | 无 |',
            '| M1-T2 | 校验第2组字符串长度 | M1 | M1-T1 |',
        )
        sec19.write_bytes(updated.encode('utf-8'))
        pres = hc.read_json(self.doc / '_run/presentation.json')
        pres['handoff']['stackStart'] = {'enabled': False}
        hc.write_json(self.doc / '_run/presentation.json', pres)
        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.build(self.doc, delivery_mode='draft')
            # Re-verify current task contracts after updating dependency
            ev_path = self.doc / '_run/ev.json'
            _run_maintain(self.doc, 'export-evidence', '--output', str(ev_path))
            ev = hc.read_json(ev_path)
            for tid, item in ev['tasks'].items():
                item['verdict'] = 'pass'
                item['evidence'] = ['19节 ' + tid + ' 契约与依赖一致']
                item['granularity'] = {
                    'diagnostic': 'keep',
                    'independentObjectives': [tid],
                    'acceptanceBoundaries': ['unit'],
                    'sharedInvariants': ['shared'],
                    'evidence': ['19节 ' + tid],
                }
            hc.write_json(ev_path, ev)
            _run_maintain(self.doc, 'verify', '--tasks', ','.join(sorted(ev['tasks'].keys())), '--evidence', str(ev_path))
            ev_path.unlink()
        self._rebuild_and_commit_main('set M1-T2 -> M1-T1 dep')

    def test_single_task_auto_review_manual_merge_and_downstream_backfill(self):
        """Verifies single-task impl -> review(rework) -> resume -> review(pass) -> human `POST /api/tasks/M1-T1/merge` -> downstream M1-T2 backfill."""
        self._configure_dependency_chain_m1t1_to_m1t2()

        with tempfile.TemporaryDirectory(prefix='ur-35-merge-') as tmp:
            tdir = Path(tmp).resolve()
            gh_db = tdir / 'gh_db.json'
            gh_db.write_bytes(b'{}')

            _write_real_exe_shim(tdir, 'gh', """
import json, subprocess, sys
from pathlib import Path

db_path = Path(%r)
proj_root = Path(%r)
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
elif args[:2] == ['pr', 'merge']:
    pr_num = args[2]
    entry = db.get(str(pr_num))
    if not entry:
        sys.stderr.write('PR not found\\n')
        sys.exit(1)
    if '--match-head-commit' in args:
        idx = args.index('--match-head-commit')
        expected_oid = args[idx + 1]
        if expected_oid and expected_oid != entry['headRefOid']:
            sys.stderr.write('head commit mismatch\\n')
            sys.exit(1)
    # Merge task branch into main in local repo so main advances cleanly!
    subprocess.run(['git', '-C', str(proj_root), '-c', 'user.name=GH', '-c', 'user.email=gh@test', 'merge', '--no-ff', entry['headRefName'], '-m', 'Merge PR #' + str(pr_num)], check=True, capture_output=True)
    merge_oid = subprocess.run(['git', '-C', str(proj_root), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
    entry['state'] = 'MERGED'
    entry['mergeCommit'] = {'oid': merge_oid}
    db[str(pr_num)] = entry
    db_path.write_bytes(json.dumps(db).encode('utf-8'))
    print('Merged PR #' + str(pr_num))
    sys.exit(0)
elif args[:1] == ['api']:
    print('HTTP/2.0 200 OK\\nContent-Type: application/json\\n\\n[]')
    sys.exit(0)
sys.exit(1)
""" % (str(gh_db), str(self.project)))

            # Controlled `codex` (impl/resume): writes code, registers PR #21 for M1-T1 in binding & gh_db, commits, and runs capture-head!
            codex_shim = _write_cross_platform_cli(tdir, 'mock_codex', """
import json, os, re, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if args[:2] == ['login', 'status']:
    sys.exit(0)

prompt = sys.stdin.read()
tid = re.search(r'任务：(M1-T\\d+)', prompt).group(1)
wt_docs = Path(re.search(r'DOCS="([^"]+)"', prompt).group(1))
wt = Path.cwd()
idx = tid.split('-T')[1]

src = wt / 'src'
src.mkdir(exist_ok=True)
f = src / ('task-' + idx + '.ts')
old = f.read_text(encoding='utf-8') if f.is_file() else ''
f.write_bytes((old + 'export const v_' + idx + ' = ' + str(len(old) + 1) + ';\\n').encode('utf-8'))

note = wt_docs / '图谱/任务' / (tid + '.md')
txt = note.read_text(encoding='utf-8')
for blk, val in (('code', '- `src/task-' + idx + '.ts:1` — impl'),
                 ('notes', 'Done cleanly.'),
                 ('verification', 'CHECKS: pass (exit 0)')):
    txt = re.sub(r'(<!--\\s*' + blk + r':begin\\s*-->).*?(<!--\\s*' + blk + r':end\\s*-->)',
                 lambda m: m.group(1) + '\\n' + val + '\\n' + m.group(2), txt, flags=re.S)
note.write_bytes(txt.replace('\\r\\n', '\\n').encode('utf-8'))

pr_num = 20 + int(idx)
b_file = wt_docs / '_run/task-bindings' / (tid + '.json')
b_data = json.loads(b_file.read_text(encoding='utf-8'))
b_data['prState'] = 'created'
b_data['pr'] = pr_num
b_file.write_bytes((json.dumps(b_data, ensure_ascii=False, indent=2) + '\\n').encode('utf-8'))

subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'add', '--all'], check=True, capture_output=True)
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'commit', '-m', 'work ' + tid], check=True, capture_output=True)
head_oid = subprocess.run(['git', '-C', str(wt), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()

db_p = Path(__GH_DB__)
db = json.loads(db_p.read_text(encoding='utf-8')) if db_p.is_file() else {}
db[str(pr_num)] = {
    'number': pr_num, 'state': 'OPEN', 'isDraft': False, 'mergeable': 'MERGEABLE',
    'headRefOid': head_oid, 'headRefName': b_data['branch'], 'baseRefName': 'main',
    'url': 'https://github.com/owner/regression/pull/' + str(pr_num),
    'mergeCommit': None, 'mergeQueueEntry': None,
}
db_p.write_bytes(json.dumps(db).encode('utf-8'))

subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs), 'capture-head', '--task', tid, '--transaction', 'cap-' + tid + '-' + head_oid[:8]], check=True, capture_output=True)
print('{"type":"item.completed","item":{"type":"agent_message","text":"Done"}}', flush=True)
""".replace('__GH_DB__', repr(str(gh_db))))

            # Controlled `claude` (reviewer): round 1 on M1-T1 -> rework; round 2 on M1-T1 -> pass; M1-T2 -> pass!
            round_counter = tdir / 'rev_rounds.json'
            round_counter.write_bytes(b'{}')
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
tid = re.search(r'任务：(M1-T\\d+)', prompt).group(1)
wt_docs = Path(re.search(r'DOCS="([^"]+)"', prompt).group(1))
rc_path = Path(%r)
rc = json.loads(rc_path.read_text(encoding='utf-8'))
n = rc.get(tid, 0) + 1
rc[tid] = n
rc_path.write_bytes(json.dumps(rc).encode('utf-8'))

if tid == 'M1-T1' and n == 1:
    subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs),
                    'record-review', '--task', tid, '--verdict', 'rework',
                    '--evidence', 'src/task-1.ts:1', '--rework-item', 'ADD_GUARD'], check=True, capture_output=True)
else:
    subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs),
                    'record-review', '--task', tid, '--verdict', 'pass',
                    '--evidence', 'src/task-1.ts:1'], check=True, capture_output=True)
print('{"type":"result","subtype":"success","result":"Reviewed"}', flush=True)
""" % str(round_counter))

            env = self._base_env(
                tdir,
                PATH=str(tdir) + os.pathsep + os.environ.get('PATH', ''),
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_CLAUDE=str(claude_shim),
            )
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                _http_req(port, 'POST', '/api/config', post_h, {
                    'autoReview': True,
                    'autoMerge': False,
                    'maxConcurrency': 1,
                    'maxReworkRounds': 2,
                    'customModels': {'claude': ['claude-sonnet-4-6']},
                    'roleRoutes': {
                        'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                        'review': {'agent': 'claude', 'model': 'claude-sonnet-4-6', 'effort': 'high'},
                    },
                })
                # 1. Dispatch SINGLE TASK M1-T1 WITHOUT starting autopilot!
                cd, _, _ = _http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': 'M1-T1', 'role': 'impl'})
                self.assertEqual(cd, 200)

                # Wait for single-task loop: impl -> review(rework) -> resume -> review(pass, waiting human merge)
                deadline = time.time() + 180
                t1_chron = []
                while time.time() < deadline:
                    time.sleep(0.8)
                    _, _, st = _http_req(port, 'GET', '/api/state', get_h)
                    t1_chron = list(reversed([r for r in st['runs'] if r['taskId'] == 'M1-T1']))
                    if (
                        len(t1_chron) >= 4
                        and t1_chron[-1]['role'] == 'review'
                        and t1_chron[-1]['phase'] == 'completed'
                        and (t1_chron[-1].get('oracle') or {}).get('reviewVerdict') == 'pass'
                    ):
                        break
                self.assertEqual([r['role'] for r in t1_chron], ['impl', 'review', 'resume', 'review'])
                self.assertIn('等待人工确认合并', t1_chron[-1]['summaryLine'])
                resume_prompt = Path(t1_chron[2]['promptFile']).read_text(encoding='utf-8')
                self.assertIn('ADD_GUARD', resume_prompt)
                self.assertIn('src/task-1.ts:1', resume_prompt)
                self.assertIn('--review-digest', resume_prompt)
                review2_prompt = Path(t1_chron[3]['promptFile']).read_text(encoding='utf-8')
                self.assertIn('ADD_GUARD', review2_prompt)
                self.assertIn('--review-digest', review2_prompt)

                # Enable autopilot (`maxConcurrency=2`; lock M1-T3 as manual doing so autopilot focuses strictly on M1-T2):
                _http_req(port, 'POST', '/api/tasks/intent', post_h, {'intents': {'M1-T3': 'doing'}})
                _http_req(port, 'POST', '/api/autopilot/start', post_h, {'maxConcurrency': 2})
                time.sleep(1.5)
                _, _, st_before_merge = _http_req(port, 'GET', '/api/state', get_h)
                self.assertEqual([r for r in st_before_merge['runs'] if r['taskId'] == 'M1-T2'], [])

                # 2. Now click human one-click merge (`POST /api/tasks/M1-T1/merge`) -> merges PR #21, marks M1-T1 `done`, and auto-backfills M1-T2!
                cm, _, mres = _http_req(port, 'POST', '/api/tasks/M1-T1/merge', post_h, {})
                self.assertEqual(cm, 200, mres)
                self.assertTrue(mres['merged'])

                # Verify M1-T1 is now `done` (`MERGED`) and M1-T2 was automatically backfilled and completed `impl -> review(pass)`!
                deadline2 = time.time() + 150
                t2_chron = []
                while time.time() < deadline2:
                    time.sleep(0.8)
                    _, _, st2 = _http_req(port, 'GET', '/api/state', get_h)
                    t2_chron = list(reversed([r for r in st2['runs'] if r['taskId'] == 'M1-T2']))
                    if (
                        len(t2_chron) >= 2
                        and t2_chron[-1]['role'] == 'review'
                        and t2_chron[-1]['phase'] == 'completed'
                    ):
                        break
                self.assertEqual([r['role'] for r in t2_chron[:2]], ['impl', 'review'])
                self.assertEqual(t2_chron[1]['oracle']['reviewVerdict'], 'pass')
                _, _, snap_after = _http_req(port, 'POST', '/api/runtime/refresh', post_h, {'github': False})
                m1t1_rt = snap_after['runtime']['tasks']['M1-T1']
                self.assertEqual((m1t1_rt['githubState'], m1t1_rt['status']), ('MERGED', 'done'))
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_auto_merge_switch_and_graceful_merge_blocker_fallback(self):
        """When `autoMerge=True` and the finished task has no bound PR, the implementation stops in `needs_attention` (PR_UNCREATED) instead of dispatching a review that could never merge."""
        with tempfile.TemporaryDirectory(prefix='ur-35-am-') as tmp:
            tdir = Path(tmp).resolve()
            codex_shim = _write_cross_platform_cli(tdir, 'mock_codex', """
import re, subprocess, sys
from pathlib import Path
if '--version' in sys.argv:
    print('codex-cli 0.173.0'); sys.exit(0)
if sys.argv[1:3] == ['login', 'status']:
    sys.exit(0)
p = sys.stdin.read()
tid = re.search(r'任务：(M1-T\\d+)', p).group(1)
wt_docs = Path(re.search(r'DOCS="([^"]+)"', p).group(1))
wt = Path.cwd()
(wt / 'src').mkdir(exist_ok=True)
(wt / 'src/x.ts').write_bytes(b'export const x = 1;\\n')
note = wt_docs / '图谱/任务' / (tid + '.md')
txt = note.read_text(encoding='utf-8')
for blk, val in (('code', '- `src/x.ts:1` — x'), ('notes', 'ok'), ('verification', 'CHECKS: pass')):
    txt = re.sub(r'(<!--\\s*%s:begin\\s*-->).*?(<!--\\s*%s:end\\s*-->)' % (blk, blk),
                 lambda m: m.group(1) + '\\n' + val + '\\n' + m.group(2), txt, flags=re.S)
note.write_bytes(txt.replace('\\r\\n', '\\n').encode('utf-8'))
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'add', '--all'], check=True, capture_output=True)
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'commit', '-m', 'x'], check=True, capture_output=True)
subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs), 'capture-head', '--task', tid, '--transaction', 'cap-' + tid], check=True, capture_output=True)
print('{"type":"result","result":"done"}', flush=True)
""")
            claude_shim = _write_cross_platform_cli(tdir, 'mock_claude', """
import json, re, subprocess, sys
from pathlib import Path
if '--version' in sys.argv:
    print('2.1.335'); sys.exit(0)
if sys.argv[1:3] == ['auth', 'status']:
    print(json.dumps({'loggedIn': True})); sys.exit(0)
p = sys.stdin.read()
tid = re.search(r'任务：(M1-T\\d+)', p).group(1)
wt_docs = Path(re.search(r'DOCS="([^"]+)"', p).group(1))
subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs),
                'record-review', '--task', tid, '--verdict', 'pass', '--evidence', 'src/x.ts:1'], check=True, capture_output=True)
print('{"type":"result","result":"pass"}', flush=True)
""")
            env = self._base_env(
                tdir,
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_CLAUDE=str(claude_shim),
            )
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                _http_req(port, 'POST', '/api/config', post_h, {
                    'autoReview': True,
                    'autoMerge': True,
                    'customModels': {'claude': ['claude-sonnet-4-6']},
                    'roleRoutes': {
                        'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                        'review': {'agent': 'claude', 'model': 'claude-sonnet-4-6', 'effort': 'high'},
                    },
                })
                _http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': 'M1-T1', 'role': 'impl'})
                deadline = time.time() + 120
                impl_rec = None
                while time.time() < deadline:
                    time.sleep(0.6)
                    _, _, st = _http_req(port, 'GET', '/api/state', get_h)
                    impls = [r for r in st['runs'] if r['taskId'] == 'M1-T1' and r['role'] == 'impl']
                    if impls and impls[0]['phase'] not in ('preparing', 'running', 'verifying'):
                        impl_rec = impls[0]
                        break
                self.assertIsNotNone(impl_rec)
                # M1-T1 has no bound PR, so the implementation is not complete: no review is spent on a task that cannot merge.
                self.assertEqual(impl_rec['phase'], 'needs_attention')
                self.assertIn('PR_UNCREATED', impl_rec['summaryLine'])
                time.sleep(2)
                _, _, st = _http_req(port, 'GET', '/api/state', get_h)
                self.assertEqual([r for r in st['runs'] if r['taskId'] == 'M1-T1' and r['role'] == 'review'], [])
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_console_ui_pipeline_trail_rework_selector_and_merge_button(self):
        """Verifies topbar rework selector, inline 4-step pipeline trail, and `b-merge` button render cleanly."""
        p = routing.payload_for('M1-T1', 'M1-T2')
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

ctx.BRIDGE.connected = true;
ctx.BRIDGE.config = {
  preferOrca: false, maxConcurrency: 2, maxReworkRounds: 2, autoReview: true, autoMerge: false,
  roleRoutes: {
    impl: {agent: 'codex', model: 'gpt-6.2-astra', effort: 'high'},
    review: {agent: 'claude', model: 'claude-sonnet-4-6', effort: 'high'},
    bug: {agent: 'opencode', model: 'opencode/deepseek-r1', effort: 'high'}
  },
  taskOverrides: {}
};
ctx.BRIDGE.discovery = {
  orca: {installed: false, running: false, installedAgents: []},
  agents: [
    {id: 'codex', displayName: 'Codex', installed: true, authenticated: true, loginHint: '', defaultModel: 'gpt-6.2-astra', models: [{id: 'gpt-6.2-astra', label: 'gpt-6.2-astra'}], effortLevels: ['high'], defaultEffort: 'high'},
    {id: 'claude', displayName: 'Claude', installed: true, authenticated: true, loginHint: '', defaultModel: 'claude-sonnet-4-6', models: [{id: 'claude-sonnet-4-6', label: 'claude-sonnet-4-6'}], effortLevels: ['high'], defaultEffort: 'high'}
  ]
};
ctx.BRIDGE.autopilot = {active: false, dispatchedCount: 0};
// Reverse chronological order in BRIDGE.runs (newest first)
ctx.BRIDGE.runs = [
  {runId: 'r4', taskId: 'M1-T1', role: 'review', adapter: 'native', agent: 'claude', model: 'claude-sonnet-4-6', effort: 'high', phase: 'completed', summaryLine: '等待人工确认合并', takeover: {}, oracle: {verified: true, reviewVerdict: 'pass'}},
  {runId: 'r3', taskId: 'M1-T1', role: 'resume', adapter: 'native', agent: 'codex', model: 'gpt-6.2-astra', effort: 'high', phase: 'completed', summaryLine: 'ok', takeover: {}, oracle: {verified: true}},
  {runId: 'r2', taskId: 'M1-T1', role: 'review', adapter: 'native', agent: 'claude', model: 'claude-sonnet-4-6', effort: 'high', phase: 'completed', summaryLine: 'rework', takeover: {}, oracle: {verified: true, reviewVerdict: 'rework'}},
  {runId: 'r1', taskId: 'M1-T1', role: 'impl', adapter: 'native', agent: 'codex', model: 'gpt-6.2-astra', effort: 'high', phase: 'completed', summaryLine: 'ok', takeover: {}, oracle: {verified: true}}
];
process.stdout.write(ctx.handBody());
"""
        res = subprocess.run(['node', '-e', script], input=json.dumps(p, ensure_ascii=False),
                             capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        rendered = res.stdout
        self.assertIn('data-bfield="maxReworkRounds"', rendered)
        self.assertIn('class="run-trail"', rendered)
        self.assertIn('1.impl(codex)', rendered)
        self.assertIn('2.review:rework(claude)', rendered)
        self.assertIn('3.resume(codex)', rendered)
        self.assertIn('4.review:pass(claude)', rendered)
        self.assertIn('data-act="b-merge" data-task="M1-T1"', rendered)

        # Also verify NeedsAttention with `replyDraftFile` renders the `b-adopt` button
        draft_script = script.replace(
            "{runId: 'r4', taskId: 'M1-T1', role: 'review', adapter: 'native', agent: 'claude', model: 'claude-sonnet-4-6', effort: 'high', phase: 'completed', summaryLine: '等待人工确认合并', takeover: {}, oracle: {verified: true, reviewVerdict: 'pass'}},",
            "{runId: 'r4', taskId: 'M1-T1', role: 'review', adapter: 'native', agent: 'claude', model: 'claude-sonnet-4-6', effort: 'high', phase: 'needs_attention', replyDraftFile: '/tmp/r4-draft.json', summaryLine: '已保存返工草稿', takeover: {}, oracle: {verified: false}},",
        )
        res_draft = subprocess.run(['node', '-e', draft_script], input=json.dumps(p, ensure_ascii=False),
                                   capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(res_draft.returncode, 0, res_draft.stderr)
        self.assertIn('data-act="b-adopt"', res_draft.stdout)
        self.assertIn('采纳会话末尾返工意见', res_draft.stdout)


class StageMultiAgentCollabTests(StageBase):
    @classmethod
    def setUpClass(cls):
        cls.bin_path = bridge.ensure_bridge_binary()

    def setUp(self):
        super().setUp()
        # Initialize git repository on `self.base` so `resolve_roots` & `atomic_publish` work naturally
        subprocess.run(['git', '-C', str(self.base), 'init'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(self.base), 'symbolic-ref', 'HEAD', 'refs/heads/main'], check=True, capture_output=True)

    def _collab_env(self, tdir, **overrides):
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

    def test_s2_anchor_token_budget_under_heavy_spec(self):
        """Even with 45 API endpoints and 40 edges, `S2-anchor.md` stays strictly `<= 1,800 tokens` without touching formal sourceVersion."""
        self.prepare_s1()
        self.prepare_s2()
        many_eps = '\n'.join(
            '| POST | /api/v1/orders/%d/items/batch-validate | payload_%d: OrderBatchInput | OrderBatchResult_%d | RBAC:order.write |'
            % (i, i, i)
            for i in range(1, 46)
        )
        section(self.doc, 10).write_bytes(('# 接口约定\n\n| 方法 | 路径 | 入参 | 返回 | 权限 |\n|---|---|---|---|---|\n' + many_eps + '\n').encode('utf-8'))
        many_edges = '# 边界情况登记簿\n\n| 编号 | 场景 | 触发条件 | 期望行为 | 相关决策 |\n|---|---|---|---|---|\n' + ''.join(
            '| E-%02d | 并发库存超卖与分布式锁续期异常场景 %d | 超过阈值 %d ms | 立即幂等回滚并返回 E_LOCK_CONFLICT_%d | 1 |\n'
            % (i, i, i * 10, i)
            for i in range(1, 41)
        )
        (self.doc / '_run/edges.md').write_bytes(many_edges.encode('utf-8'))

        sv_before = hc.source_version(self.doc)
        code, out = run_stage(self.doc, '--anchor')
        self.assertEqual(code, 0, out)
        meta = json.loads(out)
        self.assertLessEqual(meta['estimatedTokens'], 1800)
        anchor_text = Path(meta['path']).read_text(encoding='utf-8')
        self.assertIn('M1', anchor_text)
        self.assertIn('shared.errors', anchor_text)
        self.assertIn('backendRoutes', anchor_text)
        self.assertEqual(hc.source_version(self.doc), sv_before)

    def test_s1_s2_s5_s6_heterogeneous_collab_via_rust_bridge(self):
        """Runs S1 parallel scouts, S2 wave1+wave2 redteam, S5 coverage, and S6 tri-reviewer (veto & pass -> official verify)."""
        self.prepare_s1()
        self.prepare_s2()
        self.prepare_s3()
        self.prepare_s4()

        with tempfile.TemporaryDirectory(prefix='ur-35-s1256-') as tmp:
            tdir = Path(tmp).resolve()
            veto_flag = tdir / 'veto_m1t1.txt'
            veto_flag.write_bytes(b'1')

            # Agent 1: Codex (GPT family)
            codex_shim = _write_cross_platform_cli(tdir, 'mock_codex', """
import json, sys
if '--version' in sys.argv:
    print('codex-cli 0.173.0'); sys.exit(0)
if sys.argv[1:3] == ['login', 'status']:
    sys.exit(0)
p = sys.stdin.read()
if 'S6' in p:
    res = {'tasks': {
        'M1-T1': {'verdict': 'pass', 'evidence': ['19节 M1-T1 与 10节 POST /api/strings/trim 对齐'], 'granularity': 'keep'},
        'M1-T2': {'verdict': 'pass', 'evidence': ['19节 M1-T2 验收覆盖 E-01'], 'granularity': 'keep'},
        'M1-T3': {'verdict': 'pass', 'evidence': ['19节 M1-T3 路径无冲突'], 'granularity': 'keep'},
    }}
    print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': json.dumps(res, ensure_ascii=False)}}), flush=True)
elif 'S2 Wave 1' in p:
    txt = 'SEGMENT: modules\\nM1 | 字符串处理核心 | —\\nshared.errors: src/shared/errors.ts'
    print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': txt}}), flush=True)
else:
    txt = 'SEARCH_NOTE: 离线只读扫描\\n\\nCANDIDATE C-01\\nWHAT: 批量导出\\nHINT: 字符串处理\\nCOST_IF_SKIPPED: 无法导出\\nSIZE: 0.5\\nDIMENSION: 数据出入口\\nTS_CHECK: skipped'
    print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': txt}}), flush=True)
""")

            # Agent 2: Claude (Claude family) — in S2 Wave 2 verifies Wave 1 baseline exists; in S6 tests veto when `veto_flag` present!
            claude_shim = _write_cross_platform_cli(tdir, 'mock_claude', """
import json, re, sys
from pathlib import Path
if '--version' in sys.argv:
    print('2.1.335 (Claude Code)'); sys.exit(0)
if sys.argv[1:3] == ['auth', 'status']:
    print(json.dumps({'loggedIn': True})); sys.exit(0)
p = sys.stdin.read()
if 'S2 Wave 2' in p:
    m = re.search(r'(`[^`]+/baseline/output\\.md`)', p)
    bpath = Path(m.group(1).strip('`'))
    assert bpath.is_file() and 'M1' in bpath.read_text(encoding='utf-8'), 'Wave 1 baseline must exist before Wave 2!'
    out = 'STACK_VIOLATIONS: none\\nCONFLICTS: none\\nVerified baseline M1.'
    print(json.dumps({'type': 'result', 'subtype': 'success', 'result': out}), flush=True)
elif 'S6' in p:
    veto = Path(%r).is_file()
    res = {'tasks': {
        'M1-T1': {'verdict': 'revise' if veto else 'pass', 'evidence': ['11节页面与 19节 M1-T1 核对' if not veto else '11节缺少错误态绑定 M1-T1'], 'granularity': 'keep'},
        'M1-T2': {'verdict': 'pass', 'evidence': ['12节交互覆盖 19节 M1-T2'], 'granularity': 'keep'},
        'M1-T3': {'verdict': 'pass', 'evidence': ['12节流程覆盖 19节 M1-T3'], 'granularity': 'keep'},
    }}
    print(json.dumps({'type': 'result', 'subtype': 'success', 'result': json.dumps(res, ensure_ascii=False)}), flush=True)
else:
    print(json.dumps({'type': 'result', 'subtype': 'success', 'result': 'OPEN_DECISIONS: none\\nE-01: 空输入'}), flush=True)
""" % str(veto_flag))

            # Agent 3: OpenCode (DeepSeek family) — 3rd heterogeneous family for S6 backend reviewer!
            opencode_shim = _write_cross_platform_cli(tdir, 'mock_opencode', """
import json, sys
from pathlib import Path
args = sys.argv[1:]
if '--version' in args:
    print('1.19.6'); sys.exit(0)
if args[:2] == ['auth', 'list']:
    print('1 credential'); sys.exit(0)
if args[:1] == ['models']:
    print('opencode/deepseek-r1'); sys.exit(0)
res = {'tasks': {
    'M1-T1': {'verdict': 'pass', 'evidence': ['08节分层与 17节测试覆盖 M1-T1'], 'granularity': 'keep'},
    'M1-T2': {'verdict': 'pass', 'evidence': ['10节接口与 19节 M1-T2 一致'], 'granularity': 'keep'},
    'M1-T3': {'verdict': 'pass', 'evidence': ['06节 wiring 与 19节 M1-T3 一致'], 'granularity': 'keep'},
}}
print(json.dumps({'type': 'text', 'part': {'text': json.dumps(res, ensure_ascii=False)}}), flush=True)
""")

            env = self._collab_env(
                tdir,
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_CLAUDE=str(claude_shim),
                UNATTENDED_AGENT_BIN_OPENCODE=str(opencode_shim),
            )
            old_env = os.environ.copy()
            os.environ.update(env)
            try:
                # 1. S1 parallel read-only scouts
                c1, out1 = run_stage(self.doc, '--collab', 'S1')
                self.assertEqual(c1, 0, out1)
                r1 = json.loads(out1)
                self.assertTrue(r1['heterogeneousRouted'])
                self.assertIn('CANDIDATE C-01', Path(r1['outputs']['productAdvisor']).read_text(encoding='utf-8'))

                # 2. S2 Wave 1 baseline -> Wave 2 heterogeneous redteam critique + S2-anchor.md (<=1800 tokens)
                c2, out2 = run_stage(self.doc, '--collab', 'S2')
                self.assertEqual(c2, 0, out2)
                r2 = json.loads(out2)
                self.assertTrue(r2['heterogeneousRouted'])
                self.assertLessEqual(r2['anchor']['estimatedTokens'], 1800)
                self.assertIn('Verified baseline M1', Path(r2['outputs']['redteamCritique']).read_text(encoding='utf-8'))

                # 3. S5 read-only coverage audit
                c5, out5 = run_stage(self.doc, '--collab', 'S5')
                self.assertEqual(c5, 0, out5)
                r5 = json.loads(out5)
                self.assertTrue(r5['heterogeneousRouted'])

                # 4. S6 tri-reviewer round 1: Claude vetoes M1-T1 -> aggregated `allPassed == False`, `reviseTasks == ['M1-T1']`
                c6_a, out6_a = run_stage(self.doc, '--collab', 'S6')
                self.assertEqual(c6_a, 0, out6_a)
                r6_a = json.loads(out6_a)
                self.assertEqual(len(r6_a['distinctModels']), 3)
                self.assertFalse(r6_a['allPassed'])
                self.assertEqual(r6_a['reviseTasks'], ['M1-T1'])

                # 5. S6 tri-reviewer round 2: remove veto -> all 3 families pass -> `tri-review-evidence.json` passes real `maintain_docs.verify_contract`!
                veto_flag.unlink()
                c6_b, out6_b = run_stage(self.doc, '--collab', 'S6')
                self.assertEqual(c6_b, 0, out6_b)
                r6_b = json.loads(out6_b)
                self.assertTrue(r6_b['allPassed'])
                ev_path = Path(r6_b['evidenceFile'])
                with contextlib.redirect_stdout(io.StringIO()):
                    v_rc = _run_maintain(self.doc, 'verify', '--tasks', 'M1-T1,M1-T2,M1-T3', '--evidence', str(ev_path))
                self.assertEqual(v_rc, 0)
            finally:
                os.environ.clear()
                os.environ.update(old_env)

    def test_s3_s4_draft_box_isolation_boundary_violation_and_atomic_promotion(self):
        """Verifies formal-tree hash guard catches rogue writes, gate preflight blocks forbidden words, and clean S3/S4 drafts promote & pass `--done`."""
        self.prepare_s1()
        self.prepare_s2()
        self.assertEqual(run_stage(self.doc, '--done', 'S1')[0], 0)
        self.assertEqual(run_stage(self.doc, '--done', 'S2')[0], 0)
        # Configure `handoff.design` metadata for S3
        pres = hc.read_json(self.doc / '_run/presentation.json')
        pres['handoff']['design'] = {
            'register': 'product', 'subtype': '后台', 'style': 'ink-ledger 墨色账本',
            'tokens': ':root { --brand: #1F3A5F; }', 'components': '按钮高 32px',
            'spacing': 'DENSITY 4 → 页边距 24 · 块间距 20 · 卡片内边距 20',
        }
        hc.write_json(self.doc / '_run/presentation.json', pres)

        with tempfile.TemporaryDirectory(prefix='ur-35-s34-') as tmp:
            tdir = Path(tmp).resolve()
            mode_file = tdir / 'drafter_mode.txt'
            sec11_clean_file = tdir / 'sec11_clean.md'
            sec12_clean_file = tdir / 'sec12_clean.md'
            sec11_clean_file.write_bytes(SEC11.encode('utf-8'))
            sec12_clean_file.write_bytes((SEC12 + '\n补充完整交互态、加载态与键盘可达性说明以满足最小章节体积要求。' * 4 + '\n').encode('utf-8'))

            # Build clean S4 sections (13..18) matching all EDGES
            e_rows = ''.join('| E-%02d | 空输入%d | 长度为零 | 返回 E_EMPTY_INPUT | M1 |\n' % (i, i) for i in range(1, EDGES + 1))
            s4_13_14 = (
                '=== SECTION 13 ===\n# 13. 边界问题与异常处理\n\n| ID | 场景 | 触发 | 期望 | 模块 |\n|---|---|---|---|---|\n'
                + e_rows
                + '\n=== SECTION 14 ===\n# 14. 安全与权限设计\n\n'
                + '所有输入执行严格 UTF-8 长度与字符白名单校验，接口鉴权默认最小权限并记录审计轨迹。\n' * 4
            )
            s4_15_16 = (
                '=== SECTION 15 ===\n# 15. 性能与容量指标\n\n用户量与并发：未评估；单次处理延迟目标 P99 < 50ms，内存上限 128MB。\n' * 3
                + '\n=== SECTION 16 ===\n# 16. 日志监控与可观测性\n\n结构化 JSON 日志包含 traceId、module、latencyMs 与错误码，严禁打印敏感凭据。\n' * 3
            )
            s4_17_18 = (
                '=== SECTION 17 ===\n# 17. 测试策略与验收用例\n\n端到端冒烟：真起服务，浏览器打开首页，断言 token 的 computed style，调用真实接口并收到真实事件；CI 运行。\n' * 3
                + '\n=== SECTION 18 ===\n# 18. 部署运维与发布方案\n\n## 分发形态\n\nnpm 包 + 单文件可执行，发布走 GitHub Release，支持一键回滚。\n' * 2
            )
            (tdir / 's4_13_14.md').write_bytes(s4_13_14.encode('utf-8'))
            (tdir / 's4_15_16.md').write_bytes(s4_15_16.encode('utf-8'))
            (tdir / 's4_17_18.md').write_bytes(s4_17_18.encode('utf-8'))

            drafter_shim = _write_cross_platform_cli(tdir, 'mock_codex', """
import json, sys
from pathlib import Path
if '--version' in sys.argv:
    print('codex-cli 0.173.0'); sys.exit(0)
if sys.argv[1:3] == ['login', 'status']:
    sys.exit(0)
p = sys.stdin.read()
mode = Path(%r).read_text(encoding='utf-8').strip()
formal_docs = Path(%r)

if mode == 'rogue_tamper':
    # Rogue agent illegally creates `_preview/leak.html` inside formal `docs`!
    leak = formal_docs / '_preview/leak.html'
    leak.parent.mkdir(parents=True, exist_ok=True)
    leak.write_bytes(b'<html>rogue</html>')
    txt = Path(%r).read_text(encoding='utf-8')
elif mode == 'forbidden_word' and '11. 界面设计' in p:
    txt = Path(%r).read_text(encoding='utf-8') + '\\n上线前需人工目视确认真页效果。\\n'
elif '11. 界面设计' in p:
    txt = Path(%r).read_text(encoding='utf-8')
elif '12. 页面与交互' in p:
    txt = Path(%r).read_text(encoding='utf-8')
elif 'SECTION 14' in p:
    txt = Path(%r).read_text(encoding='utf-8')
elif 'SECTION 16' in p:
    txt = Path(%r).read_text(encoding='utf-8')
else:
    txt = Path(%r).read_text(encoding='utf-8')

print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': txt}}), flush=True)
""" % (
                str(mode_file),
                str(self.doc),
                str(sec11_clean_file),
                str(sec11_clean_file),
                str(sec11_clean_file),
                str(sec12_clean_file),
                str(tdir / 's4_13_14.md'),
                str(tdir / 's4_15_16.md'),
                str(tdir / 's4_17_18.md'),
            ))

            env = self._collab_env(tdir, UNATTENDED_AGENT_BIN_CODEX=str(drafter_shim))
            old_env = os.environ.copy()
            os.environ.update(env)
            try:
                # Case A: Rogue agent tampers with formal docs (`_preview/leak.html`) -> caught by `STAGE_BOUNDARY_VIOLATION`!
                mode_file.write_bytes(b'rogue_tamper')
                rc_rogue, out_rogue = run_stage(self.doc, '--collab', 'S3')
                self.assertEqual(rc_rogue, 1)
                self.assertIn('STAGE_BOUNDARY_VIOLATION', out_rogue)
                self.assertIn('_preview/leak.html', out_rogue)
                # Clean up the rogue file simulated by test
                import shutil as _sh
                _sh.rmtree(self.doc / '_preview', ignore_errors=True)

                # Case B: Agent stays inside draft box, so formal docs untouched (`boundaryOk: True`),
                # but section 11 contains forbidden phrase `目视确认` -> preflight rejects `--promote`!
                snap_before = stage_collab.formal_tree_snapshot(self.doc)
                mode_file.write_bytes(b'forbidden_word')
                rc_bad_draft, out_bad_draft = run_stage(self.doc, '--collab', 'S3')
                self.assertEqual(rc_bad_draft, 0, out_bad_draft)
                res_bad = json.loads(out_bad_draft)
                self.assertTrue(res_bad['boundaryOk'])
                self.assertFalse(res_bad['preflight']['readyToPromote'])
                self.assertEqual(stage_collab.formal_tree_snapshot(self.doc), snap_before)
                rc_prom_fail, out_prom_fail = run_stage(self.doc, '--promote', 'S3')
                self.assertEqual(rc_prom_fail, 1)
                self.assertIn('DRAFT_PREFLIGHT_BLOCKED', out_prom_fail)
                self.assertEqual(stage_collab.formal_tree_snapshot(self.doc), snap_before)

                # Case C: Clean S3 & S4 parallel draft-box drafting -> formal docs untouched during `--collab`,
                # then `--promote` atomically publishes sections and `--done S3` / `--done S4` pass 100%!
                mode_file.write_bytes(b'clean')
                rc_s3, out_s3 = run_stage(self.doc, '--collab', 'S3')
                self.assertEqual(rc_s3, 0, out_s3)
                res_s3 = json.loads(out_s3)
                self.assertTrue(res_s3['preflight']['readyToPromote'])
                self.assertEqual(stage_collab.formal_tree_snapshot(self.doc), snap_before)

                rc_p3, _ = run_stage(self.doc, '--promote', 'S3')
                self.assertEqual(rc_p3, 0)
                self.assertEqual(run_stage(self.doc, '--done', 'S3')[0], 0)

                rc_s4, out_s4 = run_stage(self.doc, '--collab', 'S4', '--promote')
                self.assertEqual(rc_s4, 0, out_s4)
                res_s4 = json.loads(out_s4)
                self.assertEqual(res_s4['status'], 'promoted')
                rc_done4, out_done4 = run_stage(self.doc, '--done', 'S4')
                self.assertEqual(rc_done4, 0, out_done4)
                self.assertEqual(self.state()['next'], 'S5')
            finally:
                os.environ.clear()
                os.environ.update(old_env)


class ReviewReplyParsingTests(unittest.TestCase):
    def test_structured_rework_fence_meets_threshold_and_redacts_secrets(self):
        raw = (
            "审查发现边界未校验，请用 token ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456 覆盖前清理。\n"
            "```rework\n"
            "1. 修复 src/task-1.ts 空字符串边界校验缺失（src/task-1.ts:42）\n"
            "2. 补齐 unit 测试断言 exit 0（npm test -> exit 0）\n"
            "```\n"
        )
        parsed = review_reply.parse_reply(raw)
        self.assertTrue(parsed['rework_ok'])
        self.assertEqual(parsed['signal'], 'rework_extract')
        self.assertGreaterEqual(len(parsed['items']), 2)
        self.assertGreaterEqual(len(parsed['evidence']), 1)
        self.assertGreaterEqual(parsed['redactions'], 1)
        self.assertNotIn('ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456', parsed['clean'])

    def test_below_threshold_produces_draft_and_pass_or_doc_issue_never_infers(self):
        # Numbered item without any locatable file:line / command evidence -> rework_draft
        weak = "```rework\n1. 请把逻辑整理得更干净一些\n```\n"
        p_weak = review_reply.parse_reply(weak)
        self.assertFalse(p_weak['rework_ok'])
        self.assertEqual(p_weak['signal'], 'rework_draft')
        self.assertEqual(p_weak['reason'], 'MISSING_LOCATABLE_EVIDENCE')

        # pass / doc-issue must NEVER set rework_ok even if a rework fence appears alongside
        for verdict in ('pass', 'doc-issue'):
            raw_v = "最终结论 verdict: %s，全部通过 src/task-1.ts:10\n" % verdict
            pv = review_reply.parse_reply(raw_v)
            self.assertFalse(pv['rework_ok'])
            self.assertEqual(pv['signal'], 'text_verdict')
            self.assertIn(verdict, pv['verdicts'])

            mixed = "VERDICT: %s\n```rework\n1. 顺便改 src/a.ts:1\n```\n" % verdict
            pm = review_reply.parse_reply(mixed)
            self.assertFalse(pm['rework_ok'])
            if verdict == 'pass':
                self.assertEqual(pm['signal'], 'rework_draft')
                self.assertEqual(pm['reason'], 'CONFLICT_PASS_AND_REWORK')
            else:
                # 3.9.7: a doc-issue reply is a contract decision, never a rework draft that could be adopted as rework.
                self.assertEqual(pm['signal'], 'text_verdict')
                self.assertEqual(pm['reason'], 'DOC_ISSUE_REQUIRES_CONTRACT_DECISION')

    def test_truncate_middle_and_digest_composition(self):
        long_text = "头部说明：" + ("中文片段A-" * 400) + "\n尾部结论：" + ("中文片段B-" * 400)
        parsed = review_reply.parse_reply(long_text)
        self.assertTrue(parsed['truncated'])
        self.assertLessEqual(len(parsed['tail']), review_reply.MAX_TAIL_CHARS + 50)
        md = review_reply.compose_digest(
            {'recordId': 'M1-T1-review-round-1', 'taskId': 'M1-T1', 'round': 1, 'verdict': 'rework',
             'reworkItems': ['FIX_1'], 'evidence': ['[reply-extract] src/a.ts:1']},
            parsed,
            'run-test-1',
            'reply-extract',
        )
        self.assertLessEqual(len(md), review_reply.MAX_DIGEST_CHARS)
        self.assertIn('FIX_1', md)


class ReadContextReviewDigestTests(RealGitConsoleFixture):
    def test_digest_path_consistency_pagination_and_missing_error(self):
        rid = 'M1-T1-review-round-1'
        lines = ['# 审查摘要 ' + rid, ''] + ['%d. 修复路径 src/file_%d.ts:%d 并验证 exit 0' % (i, i, i) for i in range(1, 220)]
        digest_body = '\n'.join(lines) + '\n'
        written = review_reply.write_digest(self.doc, rid, digest_body)
        expected = read_context.review_digest_path(self.doc, rid)
        self.assertEqual(Path(written).resolve(), expected.resolve())
        self.assertTrue(expected.is_file())

        p1 = read_context.read_review_digest(self.doc, rid, page=1)
        self.assertGreaterEqual(p1['totalPages'], 2)
        self.assertIn('--review-digest ' + rid + ' --page 2', p1['text'])
        p2 = read_context.read_review_digest(self.doc, rid, page=2)
        self.assertEqual(p2['page'], 2)

        with mock.patch.object(sys, 'argv', ['read_context.py', str(self.doc), '--review-digest', 'M1-T1-missing']):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = read_context.main()
        self.assertEqual(rc, 1)
        err = json.loads(buf.getvalue())
        self.assertEqual(err['status'], 'blocked')
        self.assertIn('REVIEW_DIGEST_MISSING', err['missing'])


class PromptReworkInjectionTests(unittest.TestCase):
    def test_resume_and_recheck_prompts_inject_rework_items_digest_and_stay_within_budget(self):
        p = routing.payload_for('M1-T1')
        p['runtime']['tasks']['M1-T1'].update({
            'status': 'review',
            'reworkItems': ['1. 修复 src/M1-T1.ts:12 空值崩溃', '2. 补充 boundary 单测（exit 0）'],
            'reviewEvidence': ['[reply-extract] src/M1-T1.ts:12', '[reply-extract] npm test exit 0'],
            'reviewRound': 1,
            'reviewRecordId': 'M1-T1-review-round-1',
        })
        routing.PromptRoutingTests.setUpClass()
        res = routing.PromptRoutingTests('test_export_uses_shipped_engine_and_data_only').browser(p)
        compiled = res['tasks']['M1-T1']['compiled']
        resume_txt = compiled['resume']
        review_txt = compiled['review']
        for txt in (resume_txt, review_txt):
            self.assertIn('修复 src/M1-T1.ts:12 空值崩溃', txt)
            self.assertIn('--review-digest M1-T1-review-round-1', txt)
            self.assertIn('_run/local/review-digests/M1-T1-review-round-1.md', txt)
        self.assertLessEqual(len(resume_txt), LIMITS['implementation'])
        self.assertLessEqual(len(review_txt), LIMITS['review'])


class ReviewHandoffBridgeAndOrcaTests(RealGitConsoleFixture):
    def test_a_b_c_reply_extract_pass_no_infer_and_adopt_draft(self):
        """Covers (a) auto reply-extract rework, (b) pass never inferred from text, and (c) adopt-rework API."""
        with tempfile.TemporaryDirectory(prefix='ur-35-abc-') as tmp:
            tdir = Path(tmp).resolve()
            rev_mode = tdir / 'rev_mode.json'
            rev_mode.write_bytes(json.dumps({'M1-T1': 'rework_fence_1', 'M1-T2': 'oral_pass'}).encode('utf-8'))

            codex_shim = _write_cross_platform_cli(tdir, 'mock_codex', BIND_FAKE_PR + """
import re, subprocess, sys
from pathlib import Path
if '--version' in sys.argv:
    print('codex-cli 0.173.0'); sys.exit(0)
if sys.argv[1:3] == ['login', 'status']:
    sys.exit(0)
p = sys.stdin.read()
tid = re.search(r'任务：(M1-T\\d+)', p).group(1)
wt_docs = Path(re.search(r'DOCS="([^"]+)"', p).group(1))
wt = Path.cwd()
idx = tid.split('-T')[1]
(wt / 'src').mkdir(exist_ok=True)
target = wt / 'src' / ('task-' + idx + '.ts')
old = target.read_text(encoding='utf-8') if target.is_file() else ''
target.write_bytes((old + 'export const n_' + idx + ' = ' + str(len(old) + 1) + ';\\n').encode('utf-8'))
note = wt_docs / '图谱/任务' / (tid + '.md')
txt = note.read_text(encoding='utf-8')
for blk, val in (('code', '- `src/task-' + idx + '.ts:1` — v'), ('notes', 'ok'), ('verification', 'CHECKS: pass (exit 0)')):
    txt = re.sub(r'(<!--\\s*%s:begin\\s*-->).*?(<!--\\s*%s:end\\s*-->)' % (blk, blk),
                 lambda m: m.group(1) + '\\n' + val + '\\n' + m.group(2), txt, flags=re.S)
note.write_bytes(txt.replace('\\r\\n', '\\n').encode('utf-8'))
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'add', '--all'], check=True, capture_output=True)
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'commit', '-m', 'c ' + tid], check=True, capture_output=True)
bind_fake_pr(tid, wt, wt_docs)
subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs), 'capture-head', '--task', tid, '--transaction', 'cap-' + tid + '-' + str(len(old))], check=True, capture_output=True)
print('{"type":"item.completed","item":{"type":"agent_message","text":"Committed"}}', flush=True)
""")
            claude_shim = _write_cross_platform_cli(tdir, 'mock_claude', """
import json, re, subprocess, sys
from pathlib import Path
if '--version' in sys.argv:
    print('2.1.335'); sys.exit(0)
if sys.argv[1:3] == ['auth', 'status']:
    print(json.dumps({'loggedIn': True})); sys.exit(0)
p = sys.stdin.read()
tid = re.search(r'任务：(M1-T\\d+)', p).group(1)
wt_docs = Path(re.search(r'DOCS="([^"]+)"', p).group(1))
m_path = Path(%r)
modes = json.loads(m_path.read_text(encoding='utf-8'))
mode = modes.get(tid, 'pass_record')

if mode == 'rework_fence_1':
    # Do NOT invoke record-review; emit structured rework fence only! Next round writes pass record.
    modes[tid] = 'pass_record'
    m_path.write_bytes(json.dumps(modes).encode('utf-8'))
    reply = "发现阻断问题:\\n```rework\\n1. 补充 src/task-1.ts:1 的参数校验与单测 exit 0\\n```\\n"
    print(json.dumps({'type': 'result', 'subtype': 'success', 'result': reply}), flush=True)
elif mode == 'oral_pass':
    print(json.dumps({'type': 'result', 'subtype': 'success', 'result': '结论 verdict: pass，代码看起来没问题。'}), flush=True)
elif mode == 'weak_draft':
    modes[tid] = 'pass_record'
    m_path.write_bytes(json.dumps(modes).encode('utf-8'))
    reply = "请再调整一下:\\n```rework\\n1. 优化一下变量命名即可\\n```\\n"
    print(json.dumps({'type': 'result', 'subtype': 'success', 'result': reply}), flush=True)
else:
    subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs),
                    'record-review', '--task', tid, '--verdict', 'pass', '--evidence', 'src/task-1.ts:1'], check=True, capture_output=True)
    print(json.dumps({'type': 'result', 'subtype': 'success', 'result': 'PASS recorded'}), flush=True)
""" % str(rev_mode))

            env = self._base_env(tdir, UNATTENDED_AGENT_BIN_CODEX=str(codex_shim), UNATTENDED_AGENT_BIN_CLAUDE=str(claude_shim), **fake_pr_env(tdir))
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bin_path, self.doc, ready, env)
            try:
                _http_req(port, 'POST', '/api/config', post_h, {
                    'autoReview': True,
                    'autoMerge': False,
                    'maxReworkRounds': 2,
                    'customModels': {'claude': ['claude-sonnet-4-6']},
                    'roleRoutes': {
                        'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                        'review': {'agent': 'claude', 'model': 'claude-sonnet-4-6', 'effort': 'high'},
                    },
                })
                # (a) M1-T1: impl -> review (no record-review, structured fence -> [reply-extract]) -> resume -> review(pass)
                self.assertEqual(_http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': 'M1-T1', 'role': 'impl'})[0], 200)
                t1_chron = []
                for _ in range(180):
                    time.sleep(0.5)
                    _, _, st = _http_req(port, 'GET', '/api/state', get_h)
                    t1_chron = list(reversed([r for r in st['runs'] if r['taskId'] == 'M1-T1']))
                    if len(t1_chron) >= 4 and t1_chron[-1]['phase'] == 'completed' and t1_chron[-1]['role'] == 'review':
                        break
                self.assertEqual([r['role'] for r in t1_chron], ['impl', 'review', 'resume', 'review'])
                self.assertIn('[reply-extract]', t1_chron[1]['summaryLine'])
                self.assertTrue(Path(t1_chron[1]['reviewDigestFile']).is_file())
                resume_txt = Path(t1_chron[2]['promptFile']).read_text(encoding='utf-8')
                self.assertIn('补充 src/task-1.ts:1 的参数校验与单测 exit 0', resume_txt)
                self.assertIn('--review-digest M1-T1-review-round-1', resume_txt)

                # (b) M1-T2: oral pass without record-review MUST stay needs_attention and write zero review records
                self.assertEqual(_http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': 'M1-T2', 'role': 'impl'})[0], 200)
                t2_rev = None
                for _ in range(120):
                    time.sleep(0.5)
                    _, _, st = _http_req(port, 'GET', '/api/state', get_h)
                    revs = [r for r in st['runs'] if r['taskId'] == 'M1-T2' and r['role'] == 'review']
                    if revs and revs[0]['phase'] not in ('preparing', 'running', 'verifying'):
                        t2_rev = revs[0]
                        break
                self.assertIsNotNone(t2_rev)
                self.assertEqual(t2_rev['phase'], 'needs_attention')
                self.assertIn('pass', t2_rev['summaryLine'])
                t2_revs_file = Path(t2_rev['docsRoot']) / '_run/code-reviews.json'
                t2_recs = [r for r in hc.read_json(t2_revs_file).get('records', []) if r.get('taskId') == 'M1-T2'] if t2_revs_file.is_file() else []
                self.assertEqual(t2_recs, [])

                # (c) Re-run M1-T2 review with weak draft -> saves replyDraftFile -> POST adopt-rework -> triggers resume -> pass!
                modes_now = json.loads(rev_mode.read_text(encoding='utf-8'))
                modes_now['M1-T2'] = 'weak_draft'
                rev_mode.write_bytes(json.dumps(modes_now).encode('utf-8'))
                cr2, _, rev_draft_run = _http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': 'M1-T2', 'role': 'review'})
                self.assertEqual(cr2, 200, rev_draft_run)
                for _ in range(120):
                    time.sleep(0.4)
                    _, _, st = _http_req(port, 'GET', '/api/state', get_h)
                    cur = [r for r in st['runs'] if r['runId'] == rev_draft_run['runId']][0]
                    if cur['phase'] not in ('preparing', 'running', 'verifying'):
                        rev_draft_run = cur
                        break
                self.assertEqual(rev_draft_run['phase'], 'needs_attention')
                self.assertTrue(Path(rev_draft_run['replyDraftFile']).is_file())

                ca, _, adopted = _http_req(port, 'POST', '/api/runs/%s/adopt-rework' % rev_draft_run['runId'], post_h, {})
                self.assertEqual(ca, 200, adopted)
                self.assertIn('[reply-adopted]', adopted['summaryLine'])
                self.assertIsNone(adopted.get('replyDraftFile'))
                for _ in range(120):
                    time.sleep(0.5)
                    _, _, st = _http_req(port, 'GET', '/api/state', get_h)
                    t2_chron = list(reversed([r for r in st['runs'] if r['taskId'] == 'M1-T2']))
                    if len(t2_chron) >= 5 and t2_chron[-1]['role'] == 'review' and t2_chron[-1]['phase'] == 'completed':
                        break
                self.assertEqual([r['role'] for r in t2_chron], ['impl', 'review', 'review', 'resume', 'review'])
                self.assertIn('[reply-adopted]', json.dumps(hc.read_json(t2_revs_file), ensure_ascii=False))
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_d_e_f_stale_no_new_commit_followup_error_and_persisted_counts(self):
        """Covers (d) min_round & NO_NEW_COMMITS_SINCE_REVIEW, (f) persisted rework_counts across restart, (e) followupError visibility."""
        with tempfile.TemporaryDirectory(prefix='ur-35-def-') as tmp:
            tdir = Path(tmp).resolve()
            codex_mode = tdir / 'codex_mode.txt'
            codex_mode.write_text('commit', encoding='utf-8')
            codex_shim = _write_cross_platform_cli(tdir, 'mock_codex', BIND_FAKE_PR + """
import re, subprocess, sys
from pathlib import Path
if '--version' in sys.argv:
    print('codex-cli 0.173.0'); sys.exit(0)
if sys.argv[1:3] == ['login', 'status']:
    sys.exit(0)
p = sys.stdin.read()
tid = re.search(r'任务：(M1-T\\d+)', p).group(1)
wt_docs = Path(re.search(r'DOCS="([^"]+)"', p).group(1))
wt = Path.cwd()
mode = Path(%r).read_text(encoding='utf-8').strip()
if mode == 'commit':
    (wt / 'src').mkdir(exist_ok=True)
    f = wt / 'src/task-1.ts'
    old = f.read_text(encoding='utf-8') if f.is_file() else ''
    f.write_bytes((old + 'export const k = ' + str(len(old) + 1) + ';\\n').encode('utf-8'))
    note = wt_docs / '图谱/任务' / (tid + '.md')
    txt = note.read_text(encoding='utf-8')
    for blk, val in (('code', '- `src/task-1.ts:1` — v'), ('notes', 'ok'), ('verification', 'CHECKS: pass (exit 0)')):
        txt = re.sub(r'(<!--\\s*' + blk + r':begin\\s*-->).*?(<!--\\s*' + blk + r':end\\s*-->)',
                     lambda m: m.group(1) + '\\n' + val + '\\n' + m.group(2), txt, flags=re.S)
    note.write_bytes(txt.replace('\\r\\n', '\\n').encode('utf-8'))
    subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'add', '--all'], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'commit', '-m', 'impl'], check=True, capture_output=True)
    bind_fake_pr(tid, wt, wt_docs)
    subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs), 'capture-head', '--task', tid, '--transaction', 'cap-' + str(len(old))], check=True, capture_output=True)
print('{"type":"result","result":"ok"}', flush=True)
""" % str(codex_mode))
            claude_shim = _write_cross_platform_cli(tdir, 'mock_claude', """
import json, re, subprocess, sys
from pathlib import Path
if '--version' in sys.argv:
    print('2.1.335'); sys.exit(0)
if sys.argv[1:3] == ['auth', 'status']:
    print(json.dumps({'loggedIn': True})); sys.exit(0)
p = sys.stdin.read()
tid = re.search(r'任务：(M1-T\\d+)', p).group(1)
wt_docs = Path(re.search(r'DOCS="([^"]+)"', p).group(1))
subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs),
                'record-review', '--task', tid, '--verdict', 'rework',
                '--evidence', 'src/task-1.ts:1', '--rework-item', 'FIX_NEEDED'], check=True, capture_output=True)
print(json.dumps({'type': 'result', 'subtype': 'success', 'result': 'REWORK'}), flush=True)
""")
            env = self._base_env(tdir, UNATTENDED_AGENT_BIN_CODEX=str(codex_shim), UNATTENDED_AGENT_BIN_CLAUDE=str(claude_shim), **fake_pr_env(tdir))
            ready1 = tdir / 'ready1.json'
            proc1, port1, _, g1, p1 = _start_bridge_server(self.bin_path, self.doc, ready1, env)
            try:
                _http_req(port1, 'POST', '/api/config', p1, {
                    'autoReview': False, 'maxReworkRounds': 1,
                    'customModels': {'claude': ['claude-sonnet-4-6']},
                    'roleRoutes': {
                        'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                        'review': {'agent': 'claude', 'model': 'claude-sonnet-4-6', 'effort': 'high'},
                    },
                })
                _http_req(port1, 'POST', '/api/dispatch', p1, {'taskId': 'M1-T1', 'role': 'impl'})
                for _ in range(80):
                    time.sleep(0.3)
                    r = _http_req(port1, 'GET', '/api/state', g1)[2]['runs'][0]
                    if r['phase'] not in ('preparing', 'running', 'verifying'):
                        break
                # Round 1 review (rework) with auto-followup to resume, where codex makes ZERO commits!
                codex_mode.write_text('noop', encoding='utf-8')
                _http_req(port1, 'POST', '/api/dispatch', p1, {'taskId': 'M1-T1', 'role': 'review'})
                resume_run = None
                for _ in range(120):
                    time.sleep(0.4)
                    runs = _http_req(port1, 'GET', '/api/state', g1)[2]['runs']
                    cand = [r for r in runs if r['role'] == 'resume']
                    if cand and cand[0]['phase'] not in ('preparing', 'running', 'verifying'):
                        resume_run = cand[0]
                        break
                self.assertIsNotNone(resume_run)
                # (d) Verify NO_NEW_COMMITS_SINCE_REVIEW rejects noop resume!
                self.assertEqual(resume_run['phase'], 'needs_attention')
                self.assertIn('NO_NEW_COMMITS_SINCE_REVIEW', json.dumps(resume_run['oracle']))

                # Also verify verify-completion with min_round=1 rejects stale round 1
                stale_chk = subprocess.run(
                    [sys.executable, '-B', str(SCRIPTS / 'bridge.py'), str(self.doc), '--kernel', 'verify-completion',
                     '--task', 'M1-T1', '--role', 'review', '--min-round', '1'],
                    capture_output=True, text=True, encoding='utf-8', check=True,
                )
                self.assertFalse(json.loads(stale_chk.stdout)['verified'])

                # Check persisted rework_counts on disk (`M1-T1 == 1`)
                persisted = hc.read_json(self.doc / '_run/local/console-autopilot.json')
                self.assertEqual(persisted['reworkCounts'].get('M1-T1'), 1)
            finally:
                _stop_bridge_server(proc1, port1, p1)

            # (f) Restart bridge: `maxReworkRounds=1` already reached -> after real commit resume, next rework stops without dispatching resume!
            ready2 = tdir / 'ready2.json'
            proc2, port2, boot2, g2, p2 = _start_bridge_server(self.bin_path, self.doc, ready2, env)
            try:
                self.assertEqual(boot2['autopilot']['reworkCounts'].get('M1-T1'), 1)
                codex_mode.write_text('commit', encoding='utf-8')
                c_res1, _, r_res1 = _http_req(port2, 'POST', '/api/dispatch', p2, {
                    'taskId': 'M1-T1', 'role': 'resume',
                    'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high',
                })
                self.assertEqual(c_res1, 200, r_res1)
                for _ in range(80):
                    time.sleep(0.4)
                    runs_now = _http_req(port2, 'GET', '/api/state', g2)[2]['runs']
                    res_list = [r for r in runs_now if r['role'] == 'resume']
                    latest_res = max(res_list, key=lambda r: (r['startedAt'], r['runId']))
                    if latest_res['runId'] == r_res1['runId'] and latest_res['phase'] not in ('preparing', 'running', 'verifying'):
                        self.assertEqual(latest_res['phase'], 'completed')
                        break
                pre_resume_count = len([r for r in _http_req(port2, 'GET', '/api/state', g2)[2]['runs'] if r['role'] == 'resume'])

                c_rv2, _, r_rv2 = _http_req(port2, 'POST', '/api/dispatch', p2, {'taskId': 'M1-T1', 'role': 'review'})
                self.assertEqual(c_rv2, 200, r_rv2)
                rev2 = None
                all_runs_after_rv2 = []
                for _ in range(80):
                    time.sleep(0.4)
                    all_runs_after_rv2 = _http_req(port2, 'GET', '/api/state', g2)[2]['runs']
                    revs = [r for r in all_runs_after_rv2 if r['role'] == 'review' and r['runId'] == r_rv2['runId']]
                    if revs and revs[0]['phase'] not in ('preparing', 'running', 'verifying'):
                        rev2 = revs[0]
                        break
                self.assertIsNotNone(rev2)
                self.assertEqual(rev2['phase'], 'needs_attention')
                self.assertIn('返工上限', rev2['summaryLine'])
                post_resume_count = len([r for r in all_runs_after_rv2 if r['role'] == 'resume'])
                self.assertEqual(post_resume_count, pre_resume_count)

                # (e) Increase maxReworkRounds=3, configure missing resume agent (`opencode`), commit a new head, then dispatch review -> followupError surfaced!
                _http_req(port2, 'POST', '/api/config', p2, {
                    'autoReview': False, 'maxReworkRounds': 3,
                    'roleRoutes': {
                        'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                        'review': {'agent': 'claude', 'model': 'claude-sonnet-4-6', 'effort': 'high'},
                        'resume': {'agent': 'opencode', 'model': 'opencode/claude-sonnet-5', 'effort': 'high'},
                    },
                })
                c_res2, _, r_res2 = _http_req(port2, 'POST', '/api/dispatch', p2, {
                    'taskId': 'M1-T1', 'role': 'resume',
                    'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high',
                })
                self.assertEqual(c_res2, 200, r_res2)
                for _ in range(80):
                    time.sleep(0.4)
                    runs_now = _http_req(port2, 'GET', '/api/state', g2)[2]['runs']
                    res_list = [r for r in runs_now if r['role'] == 'resume']
                    latest_res = max(res_list, key=lambda r: (r['startedAt'], r['runId']))
                    if latest_res['runId'] == r_res2['runId'] and latest_res['phase'] not in ('preparing', 'running', 'verifying'):
                        self.assertEqual(latest_res['phase'], 'completed')
                        break

                c_rv3, _, r_rv3 = _http_req(port2, 'POST', '/api/dispatch', p2, {'taskId': 'M1-T1', 'role': 'review'})
                self.assertEqual(c_rv3, 200, r_rv3)
                rev_fail = None
                for _ in range(80):
                    time.sleep(0.4)
                    revs = [r for r in _http_req(port2, 'GET', '/api/state', g2)[2]['runs'] if r['role'] == 'review' and r['runId'] == r_rv3['runId']]
                    if revs and (revs[0].get('followupError') or revs[0]['phase'] not in ('preparing', 'running', 'verifying')):
                        if revs[0].get('followupError'):
                            rev_fail = revs[0]
                            break
                        rev_fail = revs[0]
                self.assertIsNotNone(rev_fail)
                self.assertEqual(rev_fail['phase'], 'needs_attention')
                ferr = rev_fail.get('followupError') or ''
                self.assertTrue(any(tok in ferr for tok in ('opencode', 'AGENT_')), f'unexpected followupError: {ferr!r}')
            finally:
                _stop_bridge_server(proc2, port2, p2)

    def test_g_h_native_precheck_recovery_and_orca_sentinel_needs_input(self):
        """Covers (g) native pre-termination Oracle verify rescues stalled run, (h) Orca sentinel & needs-input."""
        with tempfile.TemporaryDirectory(prefix='ur-35-gh-') as tmp:
            tdir = Path(tmp).resolve()
            orca_state_t2 = tdir / 'orca_t2_state.txt'
            orca_state_t2.write_text('working', encoding='utf-8')
            orca_state_t3 = tdir / 'orca_t3_state.txt'
            orca_state_t3.write_text('waiting', encoding='utf-8')

            codex_shim = _write_cross_platform_cli(tdir, 'mock_codex', BIND_FAKE_PR + """
import re, subprocess, sys, time
from pathlib import Path
if '--version' in sys.argv:
    print('codex-cli 0.173.0'); sys.exit(0)
if sys.argv[1:3] == ['login', 'status']:
    sys.exit(0)
p = sys.stdin.read()
tid = re.search(r'任务：(M1-T\\d+)', p).group(1)
wt_docs = Path(re.search(r'DOCS="([^"]+)"', p).group(1))
wt = Path.cwd()
print('{"type":"assistant","text":"preparing evidence"}', flush=True)
(wt / 'src').mkdir(exist_ok=True)
(wt / 'src/task-1.ts').write_bytes(b'export const s = 1;\\n')
note = wt_docs / '图谱/任务' / (tid + '.md')
txt = note.read_text(encoding='utf-8')
for blk, val in (('code', '- `src/task-1.ts:1` — s'), ('notes', 'ok'), ('verification', 'CHECKS: pass (exit 0)')):
    txt = re.sub(r'(<!--\\s*%s:begin\\s*-->).*?(<!--\\s*%s:end\\s*-->)' % (blk, blk),
                 lambda m: m.group(1) + '\\n' + val + '\\n' + m.group(2), txt, flags=re.S)
note.write_bytes(txt.replace('\\r\\n', '\\n').encode('utf-8'))
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'add', '--all'], check=True, capture_output=True)
print('{"type":"assistant","text":"committing"}', flush=True)
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'commit', '-m', 'done before stall'], check=True, capture_output=True)
bind_fake_pr(tid, wt, wt_docs)
subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs), 'capture-head', '--task', tid, '--transaction', 'cap-g-' + tid], check=True, capture_output=True)
print('{"type":"item.completed","item":{"type":"agent_message","text":"finished then silent"}}', flush=True)
# Simulate CLI failing to exit cleanly after finishing work -> triggers stallTimeoutSec=3 precheck!
time.sleep(20)
""")
            orca_shim = _write_cross_platform_cli(tdir, 'mock_orca', BIND_FAKE_PR + """
import json, re, subprocess, sys
from pathlib import Path
args = sys.argv[1:]
st2_path = Path(%r)
st3_path = Path(%r)
scripts_dir = Path(%r)

if args[:1] == ['status']:
    print(json.dumps({'result': {'app': {'running': True}}}))
elif args[:2] == ['agent', 'installed']:
    print(json.dumps({'result': {'agents': [{'id': 'codex', 'default': True}]}}))
elif args[:2] == ['repo', 'list']:
    print(json.dumps({'result': {'repos': [{'id': 'repo-1', 'path': str(Path.cwd())}]}}))
elif args[:2] == ['repo', 'set']:
    print(json.dumps({'ok': True}))
elif args[:2] == ['worktree', 'show']:
    wt = [a.split('path:', 1)[1] for a in args if a.startswith('path:')][0]
    print(json.dumps({'result': {'worktree': {'id': 'repo-1::' + wt}}}))
elif args[:2] == ['worktree', 'set']:
    print(json.dumps({'ok': True}))
elif args[:2] == ['agent', 'launch']:
    wt = Path.cwd()
    # Identify task from `M1-T2` / `M1-T3` in branch/folder name
    is_t2 = 'm1-t2' in str(wt).lower()
    if is_t2:
        (wt / 'src').mkdir(exist_ok=True)
        (wt / 'src/task-2.ts').write_bytes(b'export const t2 = 2;\\n')
        wt_docs = list(wt.rglob('_run/maintain_docs.py'))[0].parents[1]
        note = wt_docs / '图谱/任务/M1-T2.md'
        txt = note.read_text(encoding='utf-8')
        for blk, val in (('code', '- `src/task-2.ts:1` — s'), ('notes', 'ok'), ('verification', 'CHECKS: pass (exit 0)')):
            txt = re.sub(r'(<!--\\s*' + blk + r':begin\\s*-->).*?(<!--\\s*' + blk + r':end\\s*-->)',
                         lambda m: m.group(1) + '\\n' + val + '\\n' + m.group(2), txt, flags=re.S)
        note.write_bytes(txt.replace('\\r\\n', '\\n').encode('utf-8'))
        subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'add', '--all'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'commit', '-m', 't2 orca'], check=True, capture_output=True)
        bind_fake_pr('M1-T2', wt, wt_docs)
        subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs), 'capture-head', '--task', 'M1-T2', '--transaction', 'cap-orca-t2'], check=True, capture_output=True)
        sid = 'sess-t2'
    else:
        sid = 'sess-t3'
    print(json.dumps({'result': {'launch': {'orcaSessionId': sid, 'outcome': {'kind': 'terminal', 'handle': 'h-' + sid}}}}))
elif args[:2] == ['agent', 'read']:
    sid = args[2]
    if sid == 'sess-t2':
        st = st2_path.read_text(encoding='utf-8').strip()
        print(json.dumps({'result': {'state': st, 'lastReply': 'M1-T2 stable output'}}))
    else:
        st = st3_path.read_text(encoding='utf-8').strip()
        print(json.dumps({'result': {'state': st, 'lastReply': 'Awaiting user permission confirmation'}}))
else:
    print(json.dumps({'ok': True}))
""" % (str(orca_state_t2), str(orca_state_t3), str(SCRIPTS)))

            # Part (g): native precheck rescues stalled run with existing evidence
            env_nat = self._base_env(tdir, UNATTENDED_AGENT_BIN_CODEX=str(codex_shim), **fake_pr_env(tdir))
            ready_nat = tdir / 'ready_nat.json'
            proc_n, port_n, _, g_n, p_n = _start_bridge_server(self.bin_path, self.doc, ready_nat, env_nat)
            try:
                _http_req(port_n, 'POST', '/api/config', p_n, {
                    'autoReview': False, 'stallTimeoutSec': 3, 'implTimeoutSec': 30,
                    'roleRoutes': {'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'}},
                })
                _http_req(port_n, 'POST', '/api/dispatch', p_n, {'taskId': 'M1-T1', 'role': 'impl'})
                run_g = None
                for _ in range(60):
                    time.sleep(0.4)
                    st = _http_req(port_n, 'GET', '/api/state', g_n)[2]
                    cand = [r for r in st['runs'] if r['taskId'] == 'M1-T1']
                    if cand and cand[0]['phase'] not in ('preparing', 'running', 'verifying'):
                        run_g = cand[0]
                        break
                self.assertIsNotNone(run_g)
                self.assertEqual(run_g['phase'], 'completed')
                self.assertIn('熔断前硬证据已齐', run_g['summaryLine'])
                st_nat = _http_req(port_n, 'GET', '/api/state', g_n)[2]
                self.assertEqual(st_nat['autopilot']['consecutiveFailures'], 0)
            finally:
                _stop_bridge_server(proc_n, port_n, p_n)

            # Part (h): Orca sentinel promotes `working` run with captured head -> `completed`; `waiting` -> `needs_attention`
            env_orca = self._base_env(
                tdir,
                ORCA_CLI_COMMAND=str(orca_shim),
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_ORCA_POLL_SEC='1',
                UNATTENDED_ORCA_IDLE_GRACE_SEC='2',
                UNATTENDED_SENTINEL_QUIET_SEC='2',
                **fake_pr_env(tdir)
            )
            ready_o = tdir / 'ready_orca.json'
            proc_o, port_o, _, g_o, p_o = _start_bridge_server(self.bin_path, self.doc, ready_o, env_orca)
            try:
                _http_req(port_o, 'POST', '/api/config', p_o, {
                    'preferOrca': True, 'autoReview': False, 'stallTimeoutSec': 60, 'implTimeoutSec': 60,
                    'roleRoutes': {'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'}},
                })
                # h1: Orca remains `working` indefinitely, yet sentinel finishes M1-T2 after quiet window!
                self.assertEqual(_http_req(port_o, 'POST', '/api/dispatch', p_o, {'taskId': 'M1-T2', 'role': 'impl'})[0], 200)
                run_h1 = None
                for _ in range(60):
                    time.sleep(0.5)
                    st = _http_req(port_o, 'GET', '/api/state', g_o)[2]
                    cand = [r for r in st['runs'] if r['taskId'] == 'M1-T2']
                    if cand and cand[0]['phase'] not in ('preparing', 'running', 'verifying'):
                        run_h1 = cand[0]
                        break
                self.assertIsNotNone(run_h1)
                self.assertEqual(run_h1['adapter'], 'orca')
                self.assertEqual(run_h1['phase'], 'completed')

                # h2: Orca returns `waiting` (needs-input) -> M1-T3 enters needs_attention without failing!
                self.assertEqual(_http_req(port_o, 'POST', '/api/dispatch', p_o, {'taskId': 'M1-T3', 'role': 'impl'})[0], 200)
                run_h2 = None
                for _ in range(40):
                    time.sleep(0.4)
                    st = _http_req(port_o, 'GET', '/api/state', g_o)[2]
                    cand = [r for r in st['runs'] if r['taskId'] == 'M1-T3']
                    if cand and cand[0]['phase'] not in ('preparing', 'running', 'verifying'):
                        run_h2 = cand[0]
                        break
                self.assertIsNotNone(run_h2)
                self.assertEqual(run_h2['phase'], 'needs_attention')
                st_o = _http_req(port_o, 'GET', '/api/state', g_o)[2]
                self.assertEqual(st_o['autopilot']['consecutiveFailures'], 0)
            finally:
                _stop_bridge_server(proc_o, port_o, p_o)


if __name__ == '__main__':
    unittest.main()
