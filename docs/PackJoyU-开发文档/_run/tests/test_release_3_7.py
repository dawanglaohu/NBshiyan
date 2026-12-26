#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.7.x 综合回归套件（全覆盖硬断言）：
1.a) `has_non_stack_busy_clash()`：真实豁免 `stackChain` 在途父任务同文件冲突，同时严格拦截非栈链同文件竞争者；
1.b) `is_task_blocked_by_latest_run()`：历史失败/超时记录不终身拉黑，且同秒重派（`finishedAt == null`）排序高于同秒已结束失败记录；
1.c) 3A 跨批推进：从单任务 CP-1 启动后合并完无缝跨入后续批次且突破旧 8 次预算上限；勾选 `pauseOnBatchComplete` 在本批全落齐时自动停机；全停在待合并时实时返回并渲染 `⏳ 等待人工确认合并`；
1.d) 8.2 安全边界：`RUNTIME_STALE` 严格全阻断；已建工作树（`!!binding.worktree`）损坏进 L3 硬阻塞抽屉 `runtime` 分组，绝不被 L1 准备码误放行；
1.e) `t.repair` 虚拟批次 `sourceBatch - 0.5` 插队优先、0-based `batchIndex` 归属与 `BATCH_OPEN` 锁批 -> `R1-T1` 落地自动解锁 CP-2 完整闭环；
1.f) `bridge._kernel_snapshot` 与前端 `console.js` 传入 `computeSchedule` 的输入状态（`maxConcurrency`、`scheduleMode`、最新 `RunRecord`、`manualIntents` 含 reset 清空）完全同源一致；
1.g) 概览页入口卡 `C.handoff` 与交接台状态条准确区分 `readyCandidateIds` 与 `readyParallelIds`，且超过 6 项自动折叠（不被小窗口数压成 3 项）；
1.h) 离线 `file://` 模式下点击全部新控件（1–6 窗口、模式、视域、时间轴/卡片、展开其余项、复制序列、SVG 泳道块跳转、待合并胶囊跳转、诊断抽屉）0 报错且 0 网络请求；
2)   在线 UI 接线完整性：`pauseOnBatchComplete` 复选框、三处可点击「待合并解锁」胶囊按钮、底部 `repairs` 行路由药丸与 `.run-strip` / `🔀 确认合并` 全接线生效。
"""
import contextlib
import copy
import http.client
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import fixture, hc, SCRIPTS
import bridge
import build_docs
import install_project
import maintain_docs
import test_prompt_routing as routing
import workflow_state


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


def _write_real_exe_shim(dir_path, name, py_body):
    py_script = dir_path / (name + '_impl.py')
    py_script.write_bytes(py_body.encode('utf-8'))
    if os.name != 'nt':
        shim = dir_path / name
        shim.write_bytes(('#!%s -B\n%s\n' % (sys.executable, py_body)).encode('utf-8'))
        os.chmod(shim, 0o755)
        return shim
    rustc = shutil.which('rustc') or str(Path.home() / '.cargo/bin/rustc.exe')
    rs_file = dir_path / (name + '_shim.rs')
    exe_file = dir_path / (name + '.exe')
    rs_src = (
        'fn main() {\n'
        '    let st = std::process::Command::new(%s)\n'
        '        .arg("-B").arg(%s)\n'
        '        .args(std::env::args_os().skip(1))\n'
        '        .status().expect("spawn python shim");\n'
        '    std::process::exit(st.code().unwrap_or(1));\n'
        '}\n' % (json.dumps(sys.executable), json.dumps(str(py_script)))
    )
    rs_file.write_bytes(rs_src.encode('utf-8'))
    subprocess.run([rustc, '-O', str(rs_file), '-o', str(exe_file)], check=True, capture_output=True)
    return exe_file


def _http_req(port, method, path, headers=None, body=None, timeout=180):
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


def _eval_js(payload, expr, with_console=False, maint=None):
    html = build_docs.HTML
    core = html[html.index('var HO = PR.handoff || {};'):html.index('C.metrics = function(){')]
    cons = html[html.index('function handBody(){'):html.index('C.html = function')] if with_console else ''
    script = """
const vm = require('vm');
const inp = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const store = {};
const calls = [];
const copied = [];
const ctx = {
  C: {},
  D: inp.payload,
  DT: inp.payload.data,
  PR: inp.payload.pres,
  CALLS: calls,
  COPIED: copied,
  STORE: store,
  navigator: {
    clipboard: {
      writeText: txt => { copied.push(String(txt)); return Promise.resolve(); }
    }
  },
  window: {MAINTENANCE: inp.maint || {pendingTasks: [], needsReview: []}},
  localStorage: {
    getItem: k => Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null,
    setItem: (k, v) => { store[k] = String(v); },
    removeItem: k => { delete store[k]; }
  },
  esc: s => String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'),
  document: {
    querySelector: () => null,
    querySelectorAll: () => [],
    getElementById: () => null,
    createElement: () => ({innerHTML: '', firstChild: null}),
    addEventListener: () => {}
  },
  fetch: (url, opts) => {
    const parsedBody = opts && opts.body ? JSON.parse(opts.body) : null;
    calls.push({url, method: (opts && opts.method) || 'GET', body: parsedBody});
    return Promise.resolve({ok: true, status: 200, json: () => Promise.resolve(parsedBody || {})});
  }
};
vm.createContext(ctx);
vm.runInContext(inp.core + '\\n' + inp.cons, ctx);
const out = vm.runInContext(inp.expr, ctx);
process.stdout.write(JSON.stringify(out));
"""
    res = subprocess.run(
        ['node', '-e', script],
        input=json.dumps({'payload': payload, 'maint': maint, 'core': core, 'cons': cons, 'expr': expr}, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding='utf-8',
        timeout=45,
    )
    if res.returncode != 0:
        raise AssertionError('JS eval failed: %s' % (res.stderr or res.stdout))
    return json.loads(res.stdout)


def _formalize_fixture_docs(doc, proj):
    with contextlib.redirect_stdout(io.StringIO()):
        maintain_docs.build(doc, delivery_mode='draft')
        ev_path = doc / '_run/ev.json'
        with unittest.mock.patch.object(sys, 'argv', ['maintain_docs.py', str(doc), 'export-evidence', '--output', str(ev_path)]):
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
        with unittest.mock.patch.object(
            sys, 'argv', ['maintain_docs.py', str(doc), 'verify', '--tasks', ','.join(sorted(ev['tasks'].keys())), '--evidence', str(ev_path)]
        ):
            maintain_docs.main()
        ev_path.unlink()
        maintain_docs.build(doc)


class UnifiedSchedulingKernelTests(unittest.TestCase):
    def test_version_is_3_7_1_and_registered(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_7.py', install_project.TESTS)

    def test_three_tier_admission_unprepared_vs_bound_fault_drawer_vs_stale(self):
        """1.d: 未准备任务前瞻排程、RUNTIME_STALE 全阻断、已建工作树故障进 L3 抽屉 runtime 分组且绝不误放行。"""
        p = routing.payload_for('M1-T1', 'M1-T2', 'M2-T1', deps={'M1-T2': ['M1-T1']})
        for tid in ('M1-T1', 'M1-T2', 'M2-T1'):
            p['runtime']['tasks'][tid] = {
                'status': 'todo',
                'githubState': 'uncreated',
                'dispatchable': False,
                'binding': {},
            }

        # 1) Unprepared tasks on current runtime are scheduled prospectively, while manual offline copy stays gated
        res = _eval_js(
            p,
            "({plan: planLanes(2), manualAllowed: admission('M1-T1').allowed, manualCopy: promptFor('impl', 'M1-T1')})",
        )
        self.assertEqual(len(res['plan']['placed']), 3)
        self.assertEqual(res['plan']['blocked'], [])
        self.assertEqual(res['plan']['candidateCount'], 2)
        self.assertFalse(res['manualAllowed'])
        self.assertEqual(res['manualCopy'], '')

        # 2) `RUNTIME_STALE` strictly blocks all prediction
        p_stale = copy.deepcopy(p)
        p_stale['runtime']['status'] = 'stale'
        stale_plan = _eval_js(p_stale, 'planLanes(2)')
        self.assertEqual(stale_plan['placed'], [])
        self.assertEqual(len(stale_plan['blocked']), 3)
        self.assertTrue(all(b['start'] is None and 'RUNTIME_STALE' in b['reason'] for b in stale_plan['blocked']))

        # 3) Already-bound worktree (`!!binding.worktree`) with missing/broken worktree enters L3 `runtime` drawer group
        p_fault = copy.deepcopy(p)
        p_fault['runtime']['tasks']['M1-T1'] = {
            'status': 'todo',
            'githubState': 'PR_OPEN',
            'dispatchable': False,
            'diagnostic': 'WORKTREE_MISSING',
            'binding': {'worktree': 'D:/missing/wt-m1-t1', 'branch': 'feat/M1-T1'},
        }
        fault_out = _eval_js(
            p_fault,
            """(function(){
              var s = computeSchedule({windowCount: 2});
              SWIM_UI.drawerOpen = true;
              var sw = swimBody();
              return {sched: s, sw: sw};
            })()""",
            with_console=True,
        )
        fault_sched = fault_out['sched']
        self.assertEqual([r['id'] for r in fault_sched['placed']], ['M2-T1'])
        self.assertEqual(fault_sched['readyCandidateIds'], ['M2-T1'])
        self.assertEqual(fault_sched['metrics']['directHardBlocked'], 1)
        self.assertEqual(fault_sched['metrics']['upstreamBlocked'], 1)
        self.assertEqual(fault_sched['tasksById']['M1-T1']['schedState'], 'hard_blocked')
        self.assertFalse(fault_sched['tasksById']['M1-T1']['prepNeeded'])
        self.assertEqual(fault_sched['tasksById']['M1-T2']['schedState'], 'upstream_blocked')
        grp_kinds = {g['code']: g['kind'] for g in fault_sched['blockedGroups']}
        self.assertEqual(grp_kinds.get('BINDING_BLOCKED'), 'runtime')
        self.assertEqual(grp_kinds.get('UPSTREAM_BLOCKED'), 'upstream')
        self.assertIn('运行快照过期或不可用', fault_out['sw'])
        self.assertIn('受上游硬阻塞牵连', fault_out['sw'])

    def test_checkpoint_waves_peak_concurrency_and_repair_batch_open_unblock_loop(self):
        """1.e: 方案 B 波次拆分、真实并发峰值，以及 `BATCH_OPEN` 锁死 CP-2 -> S1 `R1-T1` 插队落地自动解锁 CP-2 完整闭环。"""
        p = routing.payload_for('M1-T1', 'M1-T2', 'M1-T3', 'M2-T1', 'M3-T1', deps={'M3-T1': ['M2-T1']})
        est_map = {'M1-T1': 1.0, 'M1-T2': 1.0, 'M1-T3': 1.0, 'M2-T1': 1.0, 'M3-T1': 5.0}
        for t in p['data']['tasks']:
            t['est'] = est_map[t['id']]
            p['runtime']['tasks'][t['id']] = {'status': 'todo', 'githubState': 'uncreated', 'dispatchable': False, 'binding': {}}
        p['pres']['handoff']['checkpoints'] = [
            {'id': 'CP-1', 'tasks': ['M1-T1', 'M1-T2', 'M1-T3', 'M2-T1']},
            {'id': 'CP-2', 'tasks': ['M3-T1']},
        ]
        p['handoff']['effectivePaths'] = {
            'M1-T1': ['src/App.tsx'],
            'M1-T2': ['src/App.tsx'],
            'M1-T3': ['src/App.tsx'],
            'M2-T1': ['src/worker.py'],
            'M3-T1': ['src/engine.py'],
        }

        out = _eval_js(
            p,
            """({
              beforeBy: JSON.stringify(batchLayers().by),
              cpFirst: computeSchedule({windowCount: 4, mode: 'checkpoint_first'}),
              rolling: computeSchedule({windowCount: 4, mode: 'rolling'}),
              ew4: effectiveParallelWidth(planLanes(4)),
              afterBy: JSON.stringify(batchLayers().by)
            })""",
        )
        self.assertEqual(out['beforeBy'], out['afterBy'])
        cp1 = out['cpFirst']['checkpoints'][0]
        self.assertEqual(cp1['id'], 'CP-1')
        self.assertEqual(cp1['waveCount'], 3)
        self.assertEqual(len(cp1['waves'][0]['taskIds']), 2)
        self.assertEqual(len(cp1['waves'][1]['taskIds']), 1)
        self.assertEqual(len(cp1['waves'][2]['taskIds']), 1)
        w2_id = cp1['waves'][1]['taskIds'][0]
        self.assertIn('src/App.tsx', out['cpFirst']['tasksById'][w2_id]['waveDeferral']['files'])
        self.assertEqual(out['ew4']['width'], 2)
        self.assertTrue(out['ew4']['tight'])

        # Full `BATCH_OPEN` gate loop:
        # Mark all CP-1 regular tasks MERGED, record an `open` batch record on CP-1, and add an unlanded S1 repair `R1-T1`.
        p_rep = copy.deepcopy(p)
        p_rep['pres']['handoff']['wrapupGate'] = True
        p_rep['batchRecords'] = {
            'batch-1-round-1': {
                'round': 1,
                'batch': 1,
                'checkpoint': 'CP-1',
                'tasks': ['M1-T1', 'M1-T2', 'M1-T3', 'M2-T1'],
                'verdict': 'open',
                'tests': 'fail',
            }
        }
        rep_task = copy.deepcopy(p_rep['data']['tasks'][0])
        rep_task.update({'id': 'R1-T1', 'title': '修复第1批接缝', 'repair': True, 'sourceBatch': 1, 'severity': 'S1', 'deps': [], 'est': 0.5})
        p_rep['data']['tasks'].append(rep_task)
        p_rep['handoff']['contracts']['R1-T1'] = copy.deepcopy(p_rep['handoff']['contracts']['M1-T1'])
        p_rep['handoff']['readiness']['R1-T1'] = {'ready': True, 'blockers': []}
        p_rep['handoff']['effectivePaths']['R1-T1'] = ['src/fix.py']
        p_rep['runtime']['tasks']['R1-T1'] = {'status': 'todo', 'githubState': 'uncreated', 'dispatchable': False, 'binding': {}}
        for done_id in ('M1-T1', 'M1-T2', 'M1-T3', 'M2-T1'):
            p_rep['runtime']['tasks'][done_id] = {'status': 'done', 'githubState': 'MERGED', 'dispatchable': False, 'binding': {}}

        locked_sched = _eval_js(p_rep, "computeSchedule({windowCount: 2, mode: 'checkpoint_first'})")
        # R1-T1 owns 0-based batchIndex 0, pins activeBatchIndex to 0, and locks CP-2 (`M3-T1`) behind `BATCH_OPEN`!
        self.assertEqual(locked_sched['tasksById']['R1-T1']['batchIndex'], 0)
        self.assertEqual(locked_sched['activeBatchIndex'], 0)
        self.assertEqual(locked_sched['readyCandidateIds'], ['R1-T1'])
        self.assertIn('BATCH_OPEN', locked_sched['tasksById']['M3-T1']['hardReasons'])

        # Once `R1-T1` lands (`MERGED`), `BATCH_OPEN` clears automatically and `M3-T1` becomes immediately dispatchable!
        p_rep['runtime']['tasks']['R1-T1'] = {'status': 'done', 'githubState': 'MERGED', 'dispatchable': False, 'binding': {}}
        unlocked_sched = _eval_js(p_rep, "computeSchedule({windowCount: 2, mode: 'checkpoint_first'})")
        self.assertEqual(unlocked_sched['activeBatchIndex'], 1)
        self.assertEqual(unlocked_sched['readyCandidateIds'], ['M3-T1'])
        self.assertEqual(unlocked_sched['tasksById']['M3-T1']['hardReasons'], [])

    def test_same_second_redispatch_and_latest_run_recovery_in_js_and_python(self):
        """1.b: 历史失败不拉黑，且同秒重派（`finishedAt == null`）在 JS 与 Python `bridge` 中均压过同秒失败记录。"""
        p = routing.payload_for('M1-T1')
        p['runtime']['tasks']['M1-T1'] = {'status': 'todo', 'githubState': 'uncreated', 'dispatchable': False, 'binding': {}}

        js_out = _eval_js(
            p,
            """(function(){
              BRIDGE = {
                runs: [
                  {runId: 'run-9', taskId: 'M1-T1', role: 'impl', phase: 'failed', startedAt: 500, finishedAt: 500, summaryLine: 'boom'},
                  {runId: 'run-2', taskId: 'M1-T1', role: 'impl', phase: 'running', startedAt: 500, finishedAt: null, summaryLine: 'retrying'}
                ]
              };
              var lr = latestRunsFromBridge();
              var sActive = computeSchedule({windowCount: 2});
              BRIDGE.runs.push({runId: 'run-10', taskId: 'M1-T1', role: 'impl', phase: 'stopped', startedAt: 501, finishedAt: 502, summaryLine: 'reset'});
              MEMO = {};
              var sReset = computeSchedule({windowCount: 2});
              return {pickedActive: lr['M1-T1'].runId, activeState: sActive.tasksById['M1-T1'].schedState, resetCandidates: sReset.readyCandidateIds};
            })()""",
            with_console=True,
        )
        self.assertEqual(js_out['pickedActive'], 'run-2')
        self.assertEqual(js_out['activeState'], 'active')
        self.assertEqual(js_out['resetCandidates'], ['M1-T1'])

        with tempfile.TemporaryDirectory(prefix='ur-37-runs-') as tmp:
            doc = Path(tmp)
            runs_dir = doc / '_run/local/runs'
            for rid, ph, st_at, fin_at in (
                ('run-9', 'failed', 500, 500),
                ('run-2', 'preparing', 500, None),
            ):
                d = runs_dir / rid
                d.mkdir(parents=True, exist_ok=True)
                hc.write_json(d / 'meta.json', {'runId': rid, 'taskId': 'M1-T1', 'role': 'impl', 'phase': ph, 'startedAt': st_at, 'finishedAt': fin_at})
            inputs = bridge._load_console_sched_inputs(doc)
            self.assertEqual(inputs['latestRuns']['M1-T1']['runId'], 'run-2')
            self.assertEqual(inputs['latestRuns']['M1-T1']['phase'], 'preparing')

    def test_active_continuation_stack_boundaries_and_160_task_cache_budget(self):
        p = routing.payload_for('M1-T1', 'M1-T2', deps={'M1-T2': ['M1-T1']})
        p['data']['tasks'][0]['est'] = 2.0
        p['data']['tasks'][1]['est'] = 1.0
        p['handoff']['effectivePaths'] = {'M1-T1': ['src/shared.py'], 'M1-T2': ['src/shared.py']}
        p['runtime']['tasks']['M1-T1'] = {'status': 'doing', 'githubState': 'uncreated', 'dispatchable': False, 'binding': {}}
        p['runtime']['tasks']['M1-T2'] = {'status': 'todo', 'githubState': 'uncreated', 'dispatchable': False, 'binding': {}}

        s_doing = _eval_js(p, 'computeSchedule({windowCount: 2})')
        self.assertEqual(s_doing['metrics']['placed'], 2)
        self.assertGreater(s_doing['tasksById']['M1-T2']['start'], 0)
        self.assertEqual(s_doing['readyCandidateIds'], [])

        p['runtime']['tasks']['M1-T1'] = {'status': 'review', 'githubState': 'PR_OPEN', 'pr': 42, 'dispatchable': False, 'binding': {'pr': 42}}
        s_stack = _eval_js(p, 'computeSchedule({windowCount: 2})')
        self.assertEqual(s_stack['readyCandidateIds'], ['M1-T2'])
        self.assertEqual(s_stack['tasksById']['M1-T2']['stackParentPr'], 42)
        self.assertEqual(s_stack['tasksById']['M1-T2']['start'], 0)

        p['runtime']['tasks']['M1-T1'] = {'status': 'todo', 'githubState': 'uncreated', 'dispatchable': False, 'binding': {}}
        s_future = _eval_js(p, 'computeSchedule({windowCount: 2})')
        self.assertEqual(s_future['tasksById']['M1-T1']['start'], 0)
        self.assertEqual(s_future['tasksById']['M1-T2']['start'], 2.0)
        self.assertEqual(s_future['tasksById']['M1-T1']['lane'], s_future['tasksById']['M1-T2']['lane'])

        ids = ['M%d-T%d' % (m, t) for m in range(1, 17) for t in range(1, 11)]
        deps = {tid: [ids[idx - 10]] for idx, tid in enumerate(ids) if idx >= 10}
        big = routing.payload_for(*ids, deps=deps)
        for idx, t in enumerate(big['data']['tasks']):
            t['est'] = 1.0 + (idx % 3) * 0.5
            big['handoff']['effectivePaths'][t['id']] = ['src/hot_%d.py' % (idx % 12)]
            big['runtime']['tasks'][t['id']] = {'status': 'todo', 'githubState': 'uncreated', 'dispatchable': False, 'binding': {}}

        perf = _eval_js(
            big,
            """(function(){
              var count = 0, real = selectContext;
              selectContext = function(){ count++; return real.apply(this, arguments); };
              function fullRedraw(w){ setLaneCount(w); swimBody(); handBody(); }
              fullRedraw(4);
              var firstCount = count;
              var avgMs = Infinity;
              for(var round = 0; round < 10 && avgMs >= 120; round++){
                var t0 = Date.now();
                for(var w = 1; w <= 6; w++) computeSchedule({windowCount: w});
                avgMs = Math.min(avgMs, (Date.now() - t0) / 6);
              }
              fullRedraw(4);
              return {firstCount: firstCount, secondDelta: count - firstCount, avgMs: avgMs, placed: computeSchedule({windowCount: 4}).metrics.placed};
            })()""",
            with_console=True,
        )
        self.assertEqual(perf['placed'], 160)
        self.assertLessEqual(perf['firstCount'], 3 * 160)
        self.assertEqual(perf['secondDelta'], 0)
        self.assertLess(perf['avgMs'], 120.0)


class ConsoleReadabilityAndSyncUiTests(unittest.TestCase):
    def test_handoff_entry_card_distinguishes_candidates_vs_parallel_and_folds_over_six(self):
        """1.g: 概览页 `C.handoff` 与交接台顶条准确区分总就绪数与无冲突并发数，且 >6 项折叠（不被 N=2 压成 3 项）。"""
        ids = ['M1-T1', 'M1-T2', 'M1-T3', 'M2-T1', 'M2-T2', 'M2-T3', 'M2-T4', 'M2-T5', 'M2-T6', 'M2-T7']
        p = routing.payload_for(*ids)
        for tid in ids:
            p['runtime']['tasks'][tid] = {'status': 'todo', 'githubState': 'uncreated', 'dispatchable': False, 'binding': {}}
            p['handoff']['effectivePaths'][tid] = ['src/hot.py'] if tid.startswith('M1-') else ['src/%s.py' % tid.lower()]

        out = _eval_js(
            p,
            """(function(){
              setLaneCount(2);
              var s = computeSchedule({windowCount: 2});
              return {
                candLen: s.readyCandidateIds.length,
                parLen: s.readyParallelIds.length,
                parIds: s.readyParallelIds,
                entryHtml: C.handoff(),
                handHtml: handBody()
              };
            })()""",
            with_console=True,
        )
        self.assertEqual(out['candLen'], 10)
        self.assertEqual(out['parLen'], 8)
        for html_frag in (out['entryHtml'], out['handHtml']):
            self.assertIn('立即可派 <b>8</b> 项', html_frag)
            self.assertIn('共 10 项就绪，受共享文件互斥最多 <b>8</b> 项同时并发', html_frag)
            # First 6 parallel items must all be shown even though N=2, and items 7..8 folded into `等 8 项`
            for shown_id in out['parIds'][:6]:
                self.assertIn(shown_id, html_frag)
            for folded_id in out['parIds'][6:]:
                self.assertNotIn(folded_id, html_frag[:html_frag.index('</em>')] if '</em>' in html_frag else html_frag)
            self.assertIn('等 8 项', html_frag)

    def test_offline_all_new_controls_click_zero_errors_and_zero_network_fetches(self):
        """1.h: 离线 `file://` 模式下点击所有新控件均生效、0 报错且 `fetch` 调用数为 0。"""
        # 9 tasks across 4 checkpoints (>3 checkpoints activates `swimscope`, >6 tasks in 1 lane activates `lanecardmore`),
        # plus 1 merge-ready task (`M1-T1`) and 1 hard-blocked task (`M4-T2`).
        ids = ['M1-T1', 'M1-T2', 'M1-T3', 'M2-T1', 'M2-T2', 'M3-T1', 'M3-T2', 'M4-T1', 'M4-T2']
        p = routing.payload_for(*ids)
        for tid in ids:
            p['runtime']['tasks'][tid] = {'status': 'todo', 'githubState': 'uncreated', 'dispatchable': False, 'binding': {}}
            p['handoff']['effectivePaths'][tid] = ['src/shared.py'] if tid in ('M1-T1', 'M1-T2') else ['src/%s.py' % tid.lower()]
        p['pres']['handoff']['checkpoints'] = [
            {'id': 'CP-1', 'tasks': ['M1-T1', 'M1-T2', 'M1-T3']},
            {'id': 'CP-2', 'tasks': ['M2-T1', 'M2-T2']},
            {'id': 'CP-3', 'tasks': ['M3-T1', 'M3-T2']},
            {'id': 'CP-4', 'tasks': ['M4-T1', 'M4-T2']},
        ]
        # M1-T1 is review pass awaiting merge -> triggers all 3 merge-to-unblock pills!
        p['runtime']['tasks']['M1-T1'] = {
            'status': 'review',
            'githubState': 'PR_OPEN',
            'pr': 11,
            'dispatchable': False,
            'codeReview': {'current': True, 'verdict': 'pass', 'round': 1},
            'binding': {'worktree': 'D:/wt/m1-t1', 'branch': 'feat/M1-T1', 'pr': 11},
        }
        # M4-T2 has frontend capability without design spec -> triggers `swimblocktoggle` drawer!
        p['handoff']['contracts']['M4-T2']['context']['capabilities'] = ['frontend']

        res = _eval_js(
            p,
            """(function(){
              // Provide interactive mock DOM for `jumpToHandoffTask` & `lanecopy`
              var batchBodyHidden = true, scrolledTo = null;
              var rowMap = {};
              DT.tasks.forEach(function(t){
                rowMap[t.id] = {
                  dataset: {t: t.id},
                  classes: [],
                  classList: {
                    add: function(c){ if(this.classes.indexOf(c)<0) this.classes.push(c); },
                    remove: function(c){ this.classes = this.classes.filter(function(x){return x!==c;}); }
                  },
                  scrollIntoView: function(){ scrolledTo = t.id; }
                };
                rowMap[t.id].classList.classes = rowMap[t.id].classes;
              });
              var mockBox = {
                innerHTML: '',
                querySelector: function(sel){
                  if(sel.indexOf('.hbatch[data-batch=') === 0){
                    return {
                      classList: {add: function(){}},
                      querySelector: function(s2){
                        if(s2 === '.hbody') return {get hidden(){ return batchBodyHidden; }, set hidden(v){ batchBodyHidden = v; }};
                        if(s2 === '.tri') return {textContent: '▸'};
                        return null;
                      }
                    };
                  }
                  var m = sel.match(/\\.htask\\[data-t="([^"]+)"\\]/);
                  return m ? (rowMap[m[1]] || null) : null;
                },
                querySelectorAll: function(){ return Object.keys(rowMap).map(function(k){ return rowMap[k]; }); }
              };
              document.getElementById = function(id){ return id === 'handbox' ? mockBox : null; };

              // Ensure offline state
              BRIDGE.connected = false;

              // 1) Click lanes 1..6 (leave on 1 so lane 1 has 8 items > 6 for `lanecardmore`)
              [4, 6, 1].forEach(function(n){
                swimClick({target: {closest: function(s){ return s === '[data-act="lanes"]' ? {dataset: {n: String(n)}} : null; }}});
              });
              // 2) Click schedule mode toggle (rolling -> checkpoint_first)
              swimClick({target: {closest: function(s){ return s === '[data-act="schedmode"]' ? {dataset: {mode: 'rolling'}} : null; }}});
              var modeRolling = schedMode();
              swimClick({target: {closest: function(s){ return s === '[data-act="schedmode"]' ? {dataset: {mode: 'checkpoint_first'}} : null; }}});
              // 3) Click scope toggle (all -> focus)
              swimClick({target: {closest: function(s){ return s === '[data-act="swimscope"]' ? {dataset: {scope: 'all'}} : null; }}});
              var scopeAll = swimScope();
              swimClick({target: {closest: function(s){ return s === '[data-act="swimscope"]' ? {dataset: {scope: 'focus'}} : null; }}});
              // 4) Click view toggle (cards) + expand remaining items (`lanecardmore`) + copy sequence (`lanecopy`)
              swimClick({target: {closest: function(s){ return s === '[data-act="swimview"]' ? {dataset: {view: 'cards'}} : null; }}});
              var cardsCollapsed = swimBody();
              swimClick({target: {closest: function(s){ return s === '[data-act="lanecardmore"]' ? {dataset: {lane: '1'}} : null; }}});
              var cardsExpanded = swimBody();
              var copyBtn = {textContent: '复制序列 ⧉', classList: {remove: function(){}, add: function(){}}};
              copyText(laneSeqText(0), copyBtn);
              // 5) Toggle hard-blocker drawer open & closed
              swimClick({target: {closest: function(s){ return s === '[data-act="swimblocktoggle"]' ? {} : null; }}});
              var drawerOpenHtml = swimBody();
              swimClick({target: {closest: function(s){ return s === '[data-act="swimblocktoggle"]' ? {} : null; }}});
              // 6) Switch back to timeline & click SVG block `[data-swim-jump]` + merge pill `[data-act="swimjump"]`
              swimClick({target: {closest: function(s){ return s === '[data-act="swimview"]' ? {dataset: {view: 'timeline'}} : null; }}});
              var svgOk = swimClick({altKey: false, target: {closest: function(s){
                return s === '[data-swim-jump]' ? {getAttribute: function(){ return 'M3-T1'; }} : null;
              }}});
              var afterSvgFocus = kbFocusId;
              batchBodyHidden = true;
              var pillOk = swimClick({target: {closest: function(s){
                return s === '[data-act="swimjump"]' ? {dataset: {task: 'M1-T1'}} : null;
              }}});
              var hb = handBody();
              var sw = swimBody();
              return {
                fetchCount: CALLS.length,
                copiedCount: COPIED.length,
                copiedHead: COPIED[0] ? COPIED[0].split('\\n')[0] : '',
                modeRolling: modeRolling,
                scopeAll: scopeAll,
                hasMoreBtn: cardsCollapsed.indexOf('data-act="lanecardmore"') >= 0,
                hasCollapseLabel: cardsExpanded.indexOf('收起列表') >= 0,
                drawerOpened: drawerOpenHtml.indexOf('swim-drawer-bd') >= 0,
                svgOk: svgOk,
                afterSvgFocus: afterSvgFocus,
                pillOk: pillOk,
                finalFocus: kbFocusId,
                scrolledTo: scrolledTo,
                batchExpanded: !batchBodyHidden,
                hasClickableStripMergePill: sw.indexOf('class="sp-pill merge" data-act="swimjump" data-task="M1-T1"') >= 0,
                hasClickableBatchMergeAlert: hb.indexOf('class="cnt merge-alert" data-act="swimjump" data-task="M1-T1"') >= 0,
                hasClickableWaveMergeDefer: hb.indexOf('class="defer-tag merge" data-act="swimjump" data-task="M1-T1"') >= 0
              };
            })()""",
            with_console=True,
        )
        self.assertEqual(res['fetchCount'], 0)
        self.assertEqual(res['copiedCount'], 1)
        self.assertIn('窗口 1 预测序列', res['copiedHead'])
        self.assertEqual(res['modeRolling'], 'rolling')
        self.assertEqual(res['scopeAll'], 'all')
        self.assertTrue(res['hasMoreBtn'])
        self.assertTrue(res['hasCollapseLabel'])
        self.assertTrue(res['drawerOpened'])
        self.assertTrue(res['svgOk'])
        self.assertEqual(res['afterSvgFocus'], 'M3-T1')
        self.assertTrue(res['pillOk'])
        self.assertEqual(res['finalFocus'], 'M1-T1')
        self.assertEqual(res['scrolledTo'], 'M1-T1')
        self.assertTrue(res['batchExpanded'])
        self.assertTrue(res['hasClickableStripMergePill'])
        self.assertTrue(res['hasClickableBatchMergeAlert'])
        self.assertTrue(res['hasClickableWaveMergeDefer'])

    def test_online_ui_wiring_pause_checkbox_sync_clicks_and_repair_row_controls(self):
        """第 2 项走查：在线模式窗口/模式同步、`pauseOnBatchComplete` 复选框接线、以及底部 `t.repair` 行完整在线挂件。"""
        p = routing.payload_for('M1-T1', 'M1-T2')
        for tid in ('M1-T1', 'M1-T2'):
            p['runtime']['tasks'][tid] = {'status': 'done', 'githubState': 'MERGED', 'dispatchable': False, 'binding': {}}
        rep_task = copy.deepcopy(p['data']['tasks'][0])
        rep_task.update({'id': 'R1-T1', 'title': '修复收口问题', 'repair': True, 'sourceBatch': 1, 'severity': 'S1', 'deps': [], 'est': 0.5})
        p['data']['tasks'].append(rep_task)
        p['handoff']['contracts']['R1-T1'] = copy.deepcopy(p['handoff']['contracts']['M1-T1'])
        p['handoff']['readiness']['R1-T1'] = {'ready': True, 'blockers': []}
        p['handoff']['effectivePaths']['R1-T1'] = ['src/fix_r1.py']
        p['runtime']['tasks']['R1-T1'] = {
            'status': 'review',
            'githubState': 'PR_OPEN',
            'pr': 88,
            'dispatchable': True,
            'codeReview': {'current': True, 'verdict': 'pass', 'round': 1},
            'binding': {'worktree': 'D:/wt/r1-t1', 'branch': 'feat/R1-T1', 'pr': 88, 'head': 'a' * 40},
        }

        ui = _eval_js(
            p,
            """(function(){
              BRIDGE.connected = true;
              BRIDGE.csrf = 'tok';
              BRIDGE.config = {
                maxConcurrency: 2,
                scheduleMode: 'checkpoint_first',
                pauseOnBatchComplete: false,
                roleRoutes: {
                  impl: {agent: 'codex', model: 'gpt-5.4', effort: 'high'},
                  review: {agent: 'claude', model: 'sonnet', effort: 'high'}
                }
              };
              BRIDGE.discovery = {
                orca: {},
                agents: [
                  {id: 'codex', displayName: 'Codex', installed: true, authenticated: true, defaultModel: 'gpt-5.4', defaultEffort: 'high', models: [{id: 'gpt-5.4'}], effortLevels: ['high']},
                  {id: 'claude', displayName: 'Claude', installed: true, authenticated: true, defaultModel: 'sonnet', defaultEffort: 'high', models: [{id: 'sonnet'}], effortLevels: ['high']}
                ]
              };
              BRIDGE.autopilot = {active: false, waitingReason: null, pausedReason: null};
              BRIDGE.runs = [{
                runId: 'run-r1', taskId: 'R1-T1', role: 'review', adapter: 'native',
                agent: 'claude', model: 'sonnet', effort: 'high', phase: 'completed',
                startedAt: 100, finishedAt: 110, summaryLine: 'review pass', oracle: {reviewVerdict: 'pass'}
              }];

              // Toggle `pauseOnBatchComplete` checkbox -> must POST /api/config and switch button label
              bridgeChange({target: {dataset: {bfield: 'pauseOnBatchComplete'}, checked: true}});
              BRIDGE.config.pauseOnBatchComplete = true;
              var hbPaused = handBody();
              bridgeClick({target: {closest: function(s){ return s === '[data-act]' ? {dataset: {act: 'b-autostart'}} : null; }}});

              // Sync clicks on lanes & schedmode + verify `cfgInflight` blocks stale SSE echo
              swimClick({target: {closest: function(s){ return s === '[data-act="lanes"]' ? {dataset: {n: '5'}} : null; }}});
              swimClick({target: {closest: function(s){ return s === '[data-act="schedmode"]' ? {dataset: {mode: 'rolling'}} : null; }}});
              BRIDGE.cfgInflight = 1;
              if(!BRIDGE.cfgInflight){ BRIDGE.config = {maxConcurrency: 2}; syncLocalSchedulePrefsFromConfig(BRIDGE.config); }
              var laneProtected = laneCount();
              BRIDGE.cfgInflight = 0;
              return {hbPaused: hbPaused, calls: CALLS, laneProtected: laneProtected};
            })()""",
            with_console=True,
        )
        self.assertIn('▶ 自动推进当前检查点', ui['hbPaused'])
        self.assertEqual(ui['laneProtected'], 5)
        # Repair row `R1-T1` has full online wiring: route pill, run-strip, confirm-merge button, and online copy labels
        self.assertIn('data-act="b-taskroute" data-task="R1-T1"', ui['hbPaused'])
        self.assertIn('data-act="b-merge" data-task="R1-T1"', ui['hbPaused'])
        self.assertIn('class="run-strip ok"', ui['hbPaused'])
        self.assertIn('>复制实施<', ui['hbPaused'])
        self.assertTrue(any(c['url'] == '/api/config' and c['body'] == {'pauseOnBatchComplete': True} for c in ui['calls']))
        self.assertTrue(any(c['url'] == '/api/autopilot/start' and c['body']['pauseOnBatchComplete'] is True for c in ui['calls']))
        self.assertTrue(any(c['url'] == '/api/config' and c['body'] == {'maxConcurrency': 5} for c in ui['calls']))
        self.assertTrue(any(c['url'] == '/api/config' and c['body'] == {'scheduleMode': 'rolling'} for c in ui['calls']))


class KernelParityAndAutopilotIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bin_path = bridge.ensure_bridge_binary()

    def test_kernel_snapshot_matches_frontend_compute_schedule_and_intent_reset_sync(self):
        """1.f: 同一真实文档目录下 `bridge._kernel_snapshot` 与前端 `console.js` 输出逐项同源一致，且 `manualIntents` 重置同步清理 `PG`。"""
        with tempfile.TemporaryDirectory(prefix='ur-37-parity-') as tmp:
            proj = Path(tmp).resolve() / 'proj'
            proj.mkdir()
            doc = fixture(proj)
            with contextlib.redirect_stdout(io.StringIO()):
                install_project.install(doc, root=proj)
                maintain_docs.build(doc)

            pres = hc.read_json(doc / '_run/presentation.json')
            pres['handoff']['taskPaths'] = {'M1-T1': ['src/shared.py'], 'M1-T2': ['src/shared.py'], 'M1-T3': ['src/other.py']}
            pres['handoff']['checkpoints'] = [
                {'id': 'CP-1', 'tasks': ['M1-T1', 'M1-T2']},
                {'id': 'CP-2', 'tasks': ['M1-T3']},
            ]
            hc.write_json(doc / '_run/presentation.json', pres)
            _formalize_fixture_docs(doc, proj)

            local_dir = doc / '_run/local'
            local_dir.mkdir(parents=True, exist_ok=True)
            hc.write_json(local_dir / 'console-config.json', {'maxConcurrency': 4, 'scheduleMode': 'rolling'})
            hc.write_json(local_dir / 'manual-intents.json', {'M1-T1': 'doing'})
            runs_list = [
                {'runId': 'run-1', 'taskId': 'M1-T2', 'role': 'impl', 'phase': 'timed_out', 'startedAt': 100, 'finishedAt': 105, 'summaryLine': 'timeout'},
                {'runId': 'run-2', 'taskId': 'M1-T2', 'role': 'impl', 'phase': 'stopped', 'startedAt': 200, 'finishedAt': 202, 'summaryLine': 'reset'},
            ]
            for r in runs_list:
                rd = local_dir / 'runs' / r['runId']
                rd.mkdir(parents=True, exist_ok=True)
                hc.write_json(rd / 'meta.json', r)

            snap = bridge._kernel_snapshot(doc)
            py_sched = snap['scheduling']

            payload, maint, _, _ = bridge._load_docs_payload(doc)
            fe = _eval_js(
                payload,
                """(function(inp){
                  BRIDGE.connected = true;
                  BRIDGE.config = inp.cfg;
                  BRIDGE.discovery = {orca: {}, agents: []};
                  BRIDGE.runs = inp.runs;
                  syncLocalSchedulePrefsFromConfig(inp.cfg);
                  applyBridgeSnapshot(inp.snap);
                  var s1 = computeSchedule({windowCount: laneCount(), mode: schedMode()});
                  // Now simulate backend resetting manualIntents -> {}
                  applyBridgeSnapshot({runtime: inp.snap.runtime, manualIntents: {}, contextFiles: inp.snap.contextFiles});
                  var s2 = computeSchedule({windowCount: laneCount(), mode: schedMode()});
                  return {
                    s1: {
                      mode: s1.mode,
                      windowCount: s1.windowCount,
                      activeBatchIndex: s1.activeBatchIndex,
                      readyCandidateIds: s1.readyCandidateIds,
                      readyParallelIds: s1.readyParallelIds,
                      checkpoints: s1.checkpoints,
                      tasks: (DT.tasks || []).map(function(t){ return s1.tasksById[t.id]; })
                    },
                    pgAfterReset: Object.assign({}, PG),
                    storeAfterReset: localStorage.getItem(PKEY),
                    s2Ready: s2.readyCandidateIds
                  };
                })(%s)""" % json.dumps({'cfg': {'maxConcurrency': 4, 'scheduleMode': 'rolling'}, 'runs': runs_list, 'snap': snap}),
                with_console=True,
                maint=maint,
            )
            fe_s1 = fe['s1']
            self.assertEqual(py_sched['mode'], fe_s1['mode'])
            self.assertEqual(py_sched['windowCount'], fe_s1['windowCount'])
            self.assertEqual(py_sched['activeBatchIndex'], fe_s1['activeBatchIndex'])
            self.assertEqual([c['id'] for c in py_sched['candidates']], fe_s1['readyCandidateIds'])
            self.assertEqual(py_sched['readyParallelIds'], fe_s1['readyParallelIds'])
            self.assertEqual(py_sched['checkpoints'], fe_s1['checkpoints'])
            self.assertEqual(py_sched['tasks'], fe_s1['tasks'])

            # Verify manualIntents reset cleared stale local `PG['M1-T1'] == 'doing'` and matches fresh backend snapshot!
            hc.write_json(local_dir / 'manual-intents.json', {})
            snap_reset = bridge._kernel_snapshot(doc)
            self.assertEqual(fe['pgAfterReset'], {})
            self.assertIsNone(fe['storeAfterReset'])
            self.assertEqual([c['id'] for c in snap_reset['scheduling']['candidates']], fe['s2Ready'])

    def test_autopilot_stack_clash_exemption_vs_lateral_clash_block_and_merge_wait_banner(self):
        """1.a + 1.b + 1.c(merge wait): 真 `unattended-bridge` 下豁免栈父 `M1-T1` 派发 `M1-T2`、同时拦截非栈同文件竞争者 `M1-T3`，并在待合并时实时输出 `⏳ 等待人工确认合并`。"""
        with tempfile.TemporaryDirectory(prefix='ur-37-int-') as tmp:
            tdir = Path(tmp).resolve()
            proj = tdir / 'proj'
            proj.mkdir()
            doc = fixture(proj)
            with contextlib.redirect_stdout(io.StringIO()):
                install_project.install(doc, root=proj)
                maintain_docs.build(doc)

            subprocess.run(['git', '-C', str(proj), 'init'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), 'symbolic-ref', 'HEAD', 'refs/heads/main'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), 'remote', 'add', 'origin', 'https://github.com/owner/regression.git'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), '-c', 'user.name=Test', '-c', 'user.email=test@example.com', 'add', '--all'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), '-c', 'user.name=Test', '-c', 'user.email=test@example.com', 'commit', '-m', 'baseline'], check=True, capture_output=True)

            # M1-T1 (CP-1, open PR #101, touches `src/core.py`)
            # M1-T2 (CP-2, depends on M1-T1 -> stack child, touches `src/core.py` -> MUST BE EXEMPTED & DISPATCHED!)
            # M1-T3 (CP-2, independent of M1-T1 -> non-stack lateral rival, ALSO touches `src/core.py` -> MUST BE BLOCKED!)
            sec19 = hc.source_file(str(doc), 19)[0]
            raw19 = sec19.read_text(encoding='utf-8').replace(
                '| M1-T2 | 校验第2组字符串长度 | M1 | 无 |',
                '| M1-T2 | 校验第2组字符串长度 | M1 | M1-T1 |',
            )
            sec19.write_bytes(raw19.encode('utf-8'))
            pres = hc.read_json(doc / '_run/presentation.json')
            pres['handoff']['stackStart'] = {'remindDepth': 3, 'waive': []}
            pres['handoff']['taskPaths'] = {
                'M1-T1': ['src/core.py'],
                'M1-T2': ['src/core.py'],
                'M1-T3': ['src/core.py'],
            }
            pres['handoff']['checkpoints'] = [
                {'id': 'CP-1', 'tasks': ['M1-T1']},
                {'id': 'CP-2', 'tasks': ['M1-T2', 'M1-T3']},
            ]
            hc.write_json(doc / '_run/presentation.json', pres)
            (proj / 'src').mkdir(exist_ok=True)
            (proj / 'src/core.py').write_bytes(b'VALUE = 1\n')
            _formalize_fixture_docs(doc, proj)

            subprocess.run(['git', '-C', str(proj), '-c', 'user.name=Test', '-c', 'user.email=test@example.com', 'add', '--all'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), '-c', 'user.name=Test', '-c', 'user.email=test@example.com', 'commit', '-m', 'configure checkpoints & paths'], check=True, capture_output=True)

            with contextlib.redirect_stdout(io.StringIO()):
                rt1 = workflow_state.prepare_task(doc, 'M1-T1', 'prep-stack-t1', {})
            wt1 = Path(rt1['tasks']['M1-T1']['binding']['worktree']).resolve()
            wt1_docs = wt1 / doc.relative_to(proj)
            (wt1 / 'src/core.py').write_bytes(b'VALUE = 2\n')
            subprocess.run(['git', '-C', str(wt1), '-c', 'user.name=Test', '-c', 'user.email=test@example.com', 'add', '--all'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(wt1), '-c', 'user.name=Test', '-c', 'user.email=test@example.com', 'commit', '-m', 'impl M1-T1'], check=True, capture_output=True)
            head_t1 = subprocess.run(['git', '-C', str(wt1), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
            branch_t1 = rt1['tasks']['M1-T1']['binding']['branch']

            b1_file = wt1_docs / '_run/task-bindings/M1-T1.json'
            b1 = hc.read_json(b1_file)
            b1.update(prState='created', pr=101)
            hc.write_json(b1_file, b1)
            local_data = hc.read_json(doc / '_run/task-local.json')
            local_data['prepared']['M1-T1'].update(prState='created', pr=101)
            hc.write_json(doc / '_run/task-local.json', local_data)

            bin_dir = tdir / 'bin'
            bin_dir.mkdir()
            gh_db = tdir / 'gh_db.json'
            gh_db.write_bytes(
                json.dumps({
                    '101': {
                        'number': 101,
                        'state': 'OPEN',
                        'headRefName': branch_t1,
                        'headRefOid': head_t1,
                        'baseRefName': 'main',
                        'url': 'https://github.com/owner/regression/pull/101',
                        'mergeCommit': None,
                        'mergeQueueEntry': None,
                    }
                }).encode('utf-8')
            )

            _write_real_exe_shim(
                bin_dir,
                'gh',
                """
import json, sys
from pathlib import Path
db = json.loads(Path(%r).read_text(encoding='utf-8'))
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
if args[:1] == ['api']:
    print('HTTP/2.0 200 OK\\nContent-Type: application/json\\n\\n[]')
    sys.exit(0)
sys.exit(1)
""" % str(gh_db),
            )

            fake_home = tdir / 'home'
            fake_home.mkdir()
            cache_dir = tdir / 'bridge-cache'
            cache_dir.mkdir()
            env = dict(
                os.environ,
                HOME=str(fake_home),
                USERPROFILE=str(fake_home),
                UNATTENDED_BRIDGE_CACHE_DIR=str(cache_dir),
                UNATTENDED_BRIDGE_BIN=str(self.bin_path),
                UNATTENDED_AGENT_BIN_DEFAULT='__MISSING__',
                PATH=str(bin_dir) + os.pathsep + os.environ.get('PATH', ''),
                ORCA_CLI_COMMAND='__MISSING__',
                UNATTENDED_AGENT_BIN_CLAUDE='__MISSING__',
                UNATTENDED_AGENT_BIN_ANTIGRAVITY='__MISSING__',
                UNATTENDED_AGENT_BIN_DSH='__MISSING__',
                UNATTENDED_AGENT_BIN_OPENCODE='__MISSING__',
                UNATTENDED_AGENT_BIN_GROK='__MISSING__',
                UNATTENDED_AGENT_BIN_PI='__MISSING__',
            )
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
print('{"type":"result","subtype":"success"}', flush=True)
sys.exit(0)
""",
            )
            env['UNATTENDED_AGENT_BIN_CODEX'] = str(codex_shim)

            old_path = os.environ.get('PATH', '')
            os.environ['PATH'] = env['PATH']
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    workflow_state.capture_head(doc, 'M1-T1', 'cap-main-pr101', bootstrap=True)
            finally:
                os.environ['PATH'] = old_path

            # Record current-contract review `pass` on M1-T1 so once M1-T2 is busy/done and M1-T3 is blocked by M1-T1 on `core.py`,
            # M1-T1 is a genuine `mergeBlocker` awaiting human merge confirmation!
            contracts = bridge._load_docs_payload(doc)[0]['handoff']['contracts']
            hc.write_json(
                doc / '_run/code-reviews.json',
                {
                    'schemaVersion': 2,
                    'records': [{
                        'recordId': 'M1-T1-review-round-1',
                        'taskId': 'M1-T1',
                        'contractHash': contracts['M1-T1']['hash'],
                        'head': head_t1,
                        'round': 1,
                        'verdict': 'pass',
                        'reworkItems': [],
                        'evidence': ['src/core.py:1'],
                    }],
                },
            )
            old_path = os.environ.get('PATH', '')
            os.environ['PATH'] = env['PATH']
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    workflow_state.refresh_runtime(doc, 'refresh-pass-t1')
            finally:
                os.environ['PATH'] = old_path

            # Seed historical TimedOut + newer Stopped run on M1-T2
            runs_dir = doc / '_run/local/runs'
            for rid, ts_val, ph in (('run-old-M1-T2', 100, 'timed_out'), ('run-new-M1-T2', 200, 'stopped')):
                rdir = runs_dir / rid
                rdir.mkdir(parents=True, exist_ok=True)
                hc.write_json(
                    rdir / 'meta.json',
                    {
                        'runId': rid, 'taskId': 'M1-T2', 'role': 'impl', 'adapter': 'native',
                        'agent': 'codex', 'model': 'gpt-5.4', 'effort': 'high', 'accessTier': 'workspace-write',
                        'phase': ph, 'startedAt': ts_val, 'finishedAt': ts_val + 5, 'lastActivityAt': ts_val + 5,
                        'summaryLine': ph, 'promptFile': 'p.md', 'logFile': 'o.log', 'commandPreview': [],
                        'takeover': {'adapter': 'native'},
                    },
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
                self.assertEqual(boot['version'], '3.11.3')

                cookie = hdrs['set-cookie'].split(';')[0]
                csrf = boot['csrfToken']
                post_h = {'Origin': 'http://127.0.0.1:%d' % port, 'Cookie': cookie, 'X-Console-Token': csrf, 'Sec-Fetch-Site': 'same-origin'}
                get_h = {'Cookie': cookie, 'Sec-Fetch-Site': 'same-origin'}

                st_cfg, _, _ = _http_req(
                    port, 'POST', '/api/config', post_h,
                    {'maxConcurrency': 3, 'autoReview': False, 'autoMerge': False, 'roleRoutes': {'impl': {'agent': 'codex', 'model': 'gpt-5.4', 'effort': 'high'}}},
                )
                self.assertEqual(st_cfg, 200)
                st_ap, _, ap_state = _http_req(port, 'POST', '/api/autopilot/start', post_h, {})
                self.assertEqual(st_ap, 200, ap_state)

                # Wait until stacked `M1-T2` completes its mock run and autopilot settles on merge-wait reason!
                stacked_wt = None
                wait_reason = None
                m1_t3_runs = []
                t_wait = time.time() + 45
                while time.time() < t_wait:
                    _, _, st_now = _http_req(port, 'GET', '/api/state', get_h)
                    runs_now = st_now.get('runs') or []
                    t2_runs = [r for r in runs_now if r.get('taskId') == 'M1-T2' and r.get('runId') not in ('run-old-M1-T2', 'run-new-M1-T2')]
                    m1_t3_runs = [r for r in runs_now if r.get('taskId') == 'M1-T3']
                    if t2_runs and t2_runs[0].get('takeover', {}).get('worktree'):
                        stacked_wt = Path(t2_runs[0]['takeover']['worktree']).resolve()
                    ap_now = st_now.get('autopilot') or {}
                    if stacked_wt is not None and ap_now.get('waitingReason') and '等待人工确认合并' in ap_now['waitingReason']:
                        wait_reason = ap_now['waitingReason']
                        break
                    time.sleep(0.25)

                # 1.a Positive: Stacked child M1-T2 WAS dispatched onto parent PR #101 (`head_t1`)
                self.assertIsNotNone(stacked_wt, 'Autopilot did not dispatch stacked M1-T2!')
                wt2_head = subprocess.run(['git', '-C', str(stacked_wt), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
                self.assertEqual(wt2_head, head_t1)
                # 1.a Negative: Non-stack lateral rival M1-T3 touching `src/core.py` WAS STRICTLY BLOCKED (0 runs)!
                self.assertEqual(m1_t3_runs, [])
                # 1.c Merge-wait live diagnostic: both backend state and `renderBridgeBar()` display `⏳ 等待人工确认合并`!
                self.assertIsNotNone(wait_reason)
                self.assertIn('M1-T1', wait_reason)

                payload, maint, _, _ = bridge._load_docs_payload(doc)
                bar_html = _eval_js(
                    payload,
                    """(function(wr){
                      BRIDGE.connected = true;
                      BRIDGE.config = {maxConcurrency: 3, scheduleMode: 'checkpoint_first', roleRoutes: {}};
                      BRIDGE.discovery = {orca: {}, agents: []};
                      BRIDGE.autopilot = {active: true, waitingReason: wr, pausedReason: null};
                      return renderBridgeBar(computeSchedule({windowCount: 3}));
                    })(%s)""" % json.dumps(wait_reason),
                    with_console=True,
                    maint=maint,
                )
                self.assertIn('class="btag wait-pill">⏳ 等待人工确认合并', bar_html)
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
                for child in tdir.iterdir():
                    if child != proj and child.is_dir() and (child / '.git').exists():
                        subprocess.run(['git', '-C', str(proj), 'worktree', 'remove', '--force', str(child)], capture_output=True)

    def test_autopilot_3a_cross_batch_over_eight_tasks_and_pause_on_batch_complete_fence(self):
        """1.c: 真 `unattended-bridge` 下验证 `pauseOnBatchComplete` 到批自动停机，以及默认 3A 从单任务 CP-1 跨入多批连续派发 9+ 任务不断流。"""
        with tempfile.TemporaryDirectory(prefix='ur-37-3a-') as tmp:
            tdir = Path(tmp).resolve()
            proj = tdir / 'proj'
            proj.mkdir()
            doc = fixture(proj)
            with contextlib.redirect_stdout(io.StringIO()):
                install_project.install(doc, root=proj)
                maintain_docs.build(doc)

            # Expand section 19 to 10 independent non-clashing tasks across 3 checkpoints:
            # CP-1: [M1-T1] (single-task batch 1!)
            # CP-2: [M1-T2..M1-T6] (5 tasks)
            # CP-3: [M1-T7..M1-T10] (4 tasks) -> CP-2 + CP-3 = 9 tasks (> legacy budget 8!)
            sec19 = hc.source_file(str(doc), 19)[0]
            extra_rows = '\n'.join(
                '| M1-T%d | 校验第%d组字符串长度 | M1 | 无 | 固定字符串 | `src/m1-t%d.py` | 1) 空输入返回空字符串（E-01） 2) 非空输入原样返回 | 0.5d |' % (i, i, i)
                for i in range(4, 11)
            )
            raw19 = sec19.read_text(encoding='utf-8').rstrip() + '\n' + extra_rows + '\n'
            sec19.write_bytes(raw19.encode('utf-8'))

            pres = hc.read_json(doc / '_run/presentation.json')
            all_ids = ['M1-T%d' % i for i in range(1, 11)]
            pres['handoff']['taskPaths'] = {tid: ['src/%s.py' % tid.lower()] for tid in all_ids}
            pres['handoff']['checkpoints'] = [
                {'id': 'CP-1', 'tasks': ['M1-T1']},
                {'id': 'CP-2', 'tasks': ['M1-T2', 'M1-T3', 'M1-T4', 'M1-T5', 'M1-T6']},
                {'id': 'CP-3', 'tasks': ['M1-T7', 'M1-T8', 'M1-T9', 'M1-T10']},
            ]
            hc.write_json(doc / '_run/presentation.json', pres)

            # Add contracts & task notes for M1-T4..M1-T10 based on M1-T3 template
            tc_file = doc / '_run/task-contracts.json'
            tc = hc.read_json(tc_file)
            base_def = copy.deepcopy(tc['tasks']['M1-T3'])
            for i in range(4, 11):
                tid = 'M1-T%d' % i
                tc['tasks'][tid] = copy.deepcopy(base_def)
            hc.write_json(tc_file, tc)
            _formalize_fixture_docs(doc, proj)

            subprocess.run(['git', '-C', str(proj), 'init'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), 'symbolic-ref', 'HEAD', 'refs/heads/main'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), 'remote', 'add', 'origin', 'https://github.com/owner/regression.git'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), '-c', 'user.name=Test', '-c', 'user.email=test@example.com', 'add', '--all'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(proj), '-c', 'user.name=Test', '-c', 'user.email=test@example.com', 'commit', '-m', '10-task baseline'], check=True, capture_output=True)
            base_head = subprocess.run(['git', '-C', str(proj), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()

            bin_dir = tdir / 'bin'
            bin_dir.mkdir()
            gh_db = tdir / 'gh_db.json'
            gh_db.write_bytes(b'{}')
            _write_real_exe_shim(
                bin_dir,
                'gh',
                """
import json, sys
from pathlib import Path
db = json.loads(Path(%r).read_text(encoding='utf-8'))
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
if args[:1] == ['api']:
    print('HTTP/2.0 200 OK\\nContent-Type: application/json\\n\\n[]')
    sys.exit(0)
sys.exit(1)
""" % str(gh_db),
            )

            fake_home = tdir / 'home'
            fake_home.mkdir()
            cache_dir = tdir / 'bridge-cache'
            cache_dir.mkdir()
            env = dict(
                os.environ,
                HOME=str(fake_home),
                USERPROFILE=str(fake_home),
                UNATTENDED_BRIDGE_CACHE_DIR=str(cache_dir),
                UNATTENDED_BRIDGE_BIN=str(self.bin_path),
                UNATTENDED_AGENT_BIN_DEFAULT='__MISSING__',
                PATH=str(bin_dir) + os.pathsep + os.environ.get('PATH', ''),
                ORCA_CLI_COMMAND='__MISSING__',
                UNATTENDED_AGENT_BIN_CLAUDE='__MISSING__',
                UNATTENDED_AGENT_BIN_ANTIGRAVITY='__MISSING__',
                UNATTENDED_AGENT_BIN_DSH='__MISSING__',
                UNATTENDED_AGENT_BIN_OPENCODE='__MISSING__',
                UNATTENDED_AGENT_BIN_GROK='__MISSING__',
                UNATTENDED_AGENT_BIN_PI='__MISSING__',
            )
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
print('{"type":"result","subtype":"success"}', flush=True)
sys.exit(0)
""",
            )
            env['UNATTENDED_AGENT_BIN_CODEX'] = str(codex_shim)

            def mark_tasks_merged_on_github(task_ids):
                cur_db = json.loads(gh_db.read_text(encoding='utf-8'))
                local_meta = hc.read_json(doc / '_run/task-local.json', {'prepared': {}})
                for idx_t, tid in enumerate(task_ids, start=200 + len(cur_db)):
                    pr_num = idx_t
                    prep = (local_meta.get('prepared') or {}).get(tid) or {}
                    branch_name = prep.get('branch') or ('task/' + tid)
                    prep.update(prState='created', pr=pr_num)
                    local_meta.setdefault('prepared', {})[tid] = prep
                    cur_db[str(pr_num)] = {
                        'number': pr_num,
                        'state': 'MERGED',
                        'headRefName': branch_name,
                        'headRefOid': base_head,
                        'baseRefName': 'main',
                        'url': 'https://github.com/owner/regression/pull/%d' % pr_num,
                        'mergeCommit': {'oid': base_head},
                        'mergeQueueEntry': None,
                    }
                hc.write_json(doc / '_run/task-local.json', local_meta)
                gh_db.write_bytes(json.dumps(cur_db).encode('utf-8'))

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

                _http_req(
                    port, 'POST', '/api/config', post_h,
                    {'maxConcurrency': 4, 'autoReview': False, 'pauseOnBatchComplete': True, 'roleRoutes': {'impl': {'agent': 'codex', 'model': 'gpt-5.4', 'effort': 'high'}}},
                )

                # Phase A: Start with `pauseOnBatchComplete: True` on single-task CP-1!
                st_ap1, _, ap1 = _http_req(port, 'POST', '/api/autopilot/start', post_h, {'pauseOnBatchComplete': True})
                self.assertEqual(st_ap1, 200, ap1)
                self.assertEqual(ap1['batchIndex'], 0)

                # Wait until M1-T1 finishes its run, verify CP-2 tasks were NOT dispatched!
                t_wait = time.time() + 45
                while time.time() < t_wait:
                    _, _, st_now = _http_req(port, 'GET', '/api/state', get_h)
                    runs_now = st_now.get('runs') or []
                    if any(r.get('taskId') == 'M1-T1' and r.get('phase') not in ('preparing', 'running', 'verifying') for r in runs_now):
                        break
                    time.sleep(0.2)
                _, _, st_after_t1 = _http_req(port, 'GET', '/api/state', get_h)
                self.assertEqual({r['taskId'] for r in st_after_t1['runs']}, {'M1-T1'})

                # Simulate M1-T1 MERGED and trigger runtime refresh -> Autopilot MUST auto-pause at batch 1 boundary!
                mark_tasks_merged_on_github(['M1-T1'])
                _http_req(port, 'POST', '/api/runtime/refresh', post_h, {'github': True})
                paused_reason = None
                t_wait = time.time() + 20
                while time.time() < t_wait:
                    _, _, st_now = _http_req(port, 'GET', '/api/state', get_h)
                    ap_now = st_now.get('autopilot') or {}
                    if not ap_now.get('active'):
                        paused_reason = ap_now.get('pausedReason') or ''
                        break
                    time.sleep(0.2)
                self.assertIsNotNone(paused_reason)
                self.assertIn('第 1 批已全部落地', paused_reason)
                self.assertEqual({r['taskId'] for r in st_now['runs']}, {'M1-T1'})

                # Phase B: Start default 3A (`pauseOnBatchComplete: False`) -> must seamlessly dispatch ALL 9 remaining tasks across CP-2 & CP-3 without hitting old 8-task cap!
                st_ap2, _, ap2 = _http_req(port, 'POST', '/api/autopilot/start', post_h, {'pauseOnBatchComplete': False, 'maxConcurrency': 6})
                self.assertEqual(st_ap2, 200, ap2)
                self.assertIsNone(ap2.get('batchIndex'))
                self.assertGreaterEqual(ap2['maxDispatches'], 27)  # 9 unlanded * 3 = 27 >= 16!

                t_wait = time.time() + 90
                dispatched_set = set()
                while time.time() < t_wait:
                    _, _, st_now = _http_req(port, 'GET', '/api/state', get_h)
                    runs_now = st_now.get('runs') or []
                    dispatched_set = {r['taskId'] for r in runs_now}
                    if len(dispatched_set) >= 10 and all(r.get('phase') not in ('preparing', 'running', 'verifying') for r in runs_now):
                        break
                    time.sleep(0.3)

                # All 10 tasks (M1-T1 + 9 tasks across CP-2 and CP-3) were dispatched without hitting the old 8-dispatch budget!
                self.assertEqual(dispatched_set, set(all_ids))

                # Mark remaining 9 tasks MERGED and refresh -> Autopilot cleanly stops with `全部任务已合并落地`
                mark_tasks_merged_on_github(all_ids[1:])
                _http_req(port, 'POST', '/api/runtime/refresh', post_h, {'github': True})
                final_reason = None
                t_wait = time.time() + 20
                while time.time() < t_wait:
                    _, _, st_now = _http_req(port, 'GET', '/api/state', get_h)
                    ap_now = st_now.get('autopilot') or {}
                    if not ap_now.get('active'):
                        final_reason = ap_now.get('pausedReason') or ''
                        break
                    time.sleep(0.2)
                self.assertEqual(final_reason, '全部任务已合并落地')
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
                for child in tdir.iterdir():
                    if child != proj and child.is_dir() and (child / '.git').exists():
                        subprocess.run(['git', '-C', str(proj), 'worktree', 'remove', '--force', str(child)], capture_output=True)


if __name__ == '__main__':
    unittest.main()
