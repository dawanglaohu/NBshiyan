"""Adjacent batch gates and the shipped UI share current-state admission."""
import contextlib
import copy
from html.parser import HTMLParser
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workflow_prompts import fixture, run, ENGINE
from test_maintenance import build_docs


def payload_for(*ids, deps=None, landed=()):
    data = fixture()
    original_task = data['data']['tasks'][0]
    original_contract = data['handoff']['contracts']['M1-T1']
    original_runtime = copy.deepcopy(data['runtime']['tasks']['M1-T1'])
    data['data']['tasks'] = []
    for key in ('contracts', 'readiness', 'effectivePaths'):
        data['handoff'][key] = {}
    data['runtime']['tasks'] = {}
    for task_id in ids:
        task = copy.deepcopy(original_task)
        task.update(id=task_id, deps=list((deps or {}).get(task_id, [])))
        data['data']['tasks'].append(task)
        data['handoff']['contracts'][task_id] = copy.deepcopy(original_contract)
        data['handoff']['readiness'][task_id] = {'ready': False, 'blockers': [], 'reasons': ['pending']}
        data['handoff']['effectivePaths'][task_id] = ['src/' + task_id + '.ts']
        runtime = copy.deepcopy(original_runtime)
        runtime.update(status='done' if task_id in landed else 'todo',
                       githubState='MERGED' if task_id in landed else 'uncreated',
                       dispatchable=True, head='a' * 40, mergeCommit='b' * 40)
        runtime['binding'].update(branch='task/' + task_id, worktree='D:/fixture/' + task_id)
        data['runtime']['tasks'][task_id] = runtime
        data['contextFiles']['图谱/任务/' + task_id + '.md'] = {
            'path': 'D:/fixture/' + task_id + '/docs/图谱/任务/' + task_id + '.md', 'version': 'fixture-note'}
    return data


class Buttons(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.impl = {}
        self.feed(text)

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if tag == 'button' and attributes.get('data-kind') == 'impl':
            self.impl[attributes['data-task']] = attributes


def surfaces(data):
    html = build_docs.HTML
    fragments = [html[html.index('function showCardAt('):html.index('function showCard(el, id)')],
                 html[html.index('function handBody(){'):html.index('/* ── 并行窗口调度的渲染 ── */')],
                 html[html.index('C.handoff = function(){'):html.index('/* 交接台整页：')]]
    code = r"""
const fs=require('fs'),vm=require('vm'),x=JSON.parse(fs.readFileSync(0,'utf8'));
x.data.index={tasks:Object.fromEntries(x.data.data.tasks.map(t=>[t.id,t])),edges:{},modules:{}};
const c={D:x.data,DT:x.data.data,PR:x.data.pres,C:{},window:{innerWidth:1000},
 localStorage:{getItem:()=>null,setItem:()=>{}},card:{dataset:{},style:{},innerHTML:'',hidden:true},
 esc:v=>String(v==null?'':v).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')};
vm.createContext(c);vm.runInContext(fs.readFileSync(x.engine,'utf8'),c);
x.fragments.forEach(f=>vm.runInContext(f,c));
const tasks={};x.data.data.tasks.forEach(t=>{c.showCardAt(0,0,t.id);tasks[t.id]={popup:c.card.innerHTML,title:c.implLockTitle(t.id)};});
console.log(JSON.stringify({tasks,hand:c.handBody(),entry:c.C.handoff()}));
"""
    result = subprocess.run(['node', '-e', code], input=json.dumps({'data': data, 'engine': str(ENGINE), 'fragments': fragments}, ensure_ascii=False), capture_output=True, text=True, encoding='utf-8', timeout=30)
    if result.returncode:
        raise AssertionError(result.stderr)
    return json.loads(result.stdout)


class WrapupGateTests(unittest.TestCase):
    def payload(self, landed=('M1-T1',)):
        # 这一组核的是 wrapupGate="strict"：上一批落齐而没有收口记录就锁下一批。默认的分级门禁见 test_release_3_0.py。
        data = payload_for('M1-T1', 'M1-T2', deps={'M1-T2': ['M1-T1']}, landed=landed)
        data['pres']['handoff']['wrapupGate'] = 'strict'
        return data

    def record(self, verdict='clean', tasks=None, round_number=1, batch=1):
        return {'tasks': tasks or ['M1-T1'], 'verdict': verdict, 'round': round_number,
                'tests': 'fail' if verdict == 'open' else 'pass', 'batch': batch}

    def view(self, payload=None, progress=None, maintenance=None):
        """Shared test helper: explicit progress fixtures represent verified runtime facts."""
        data = copy.deepcopy(payload if payload is not None else self.payload())
        if progress is not None:
            for task in data['data']['tasks']:
                state = progress.get(task['id'], 'todo')
                data['runtime']['tasks'][task['id']].update(status=state,
                    githubState='MERGED' if state == 'done' else 'PR_OPEN' if state == 'review' else 'uncreated')
        view = surfaces(data)
        prefix = 'MAINT=' + json.dumps(maintenance) + ';' if maintenance is not None else ''
        current = run(data, prefix + "({tasks:Object.fromEntries(DT.tasks.map(t=>[t.id,{locked:implLocked(t.id),block:wrapupBlocked(t.id),waiting:waitingOn(t),title:implLockTitle(t.id)}])),dispatchable:dispatchable().map(t=>t.id),bugAll:buildBugAll(),kickoff:buildKickoff()})")
        for task_id, fields in current['tasks'].items():
            view['tasks'][task_id].update(fields)
        view.update({key: value for key, value in current.items() if key != 'tasks'})
        return view

    def test_default_gate_blocks_recommendation_copy_and_keeps_intent(self):
        result = run(self.payload(), "({admit:admission('M1-T2'),copy:promptFor('impl','M1-T2'),ids:dispatchable().map(t=>t.id),state:PG})")
        self.assertFalse(result['admit']['allowed'])
        self.assertTrue(any(reason['code'] == 'BATCH_OPEN' for reason in result['admit']['reasons']))
        self.assertEqual(result['copy'], '')
        self.assertEqual(result['ids'], [])
        self.assertEqual(result['state'], {})

    def test_clean_and_fixed_unlock_open_blocks(self):
        for verdict in ('clean', 'fixed', 'open'):
            data = self.payload()
            data['batchRecords'] = {'record': self.record(verdict)}
            self.assertEqual(run(data, "admission('M1-T2').allowed"), verdict != 'open')

    def test_only_explicit_false_disables_gate(self):
        # 没有收口记录时：strict 锁下一批；false 关闭；其余取值都是分级门禁，只提醒。
        for setting in (False, True, None, 0, 'false', 'strict'):
            data = self.payload()
            data['pres']['handoff']['wrapupGate'] = setting
            self.assertEqual(run(data, "admission('M1-T2').allowed"), setting != 'strict', setting)

    def test_skip_is_bound_to_exact_open_record_and_expires_on_new_round(self):
        data = self.payload()
        data['batchRecords'] = {'first': self.record('open', round_number=2)}
        data['pres']['handoff']['wrapupGateSkipRecords'] = {'1': 'first'}
        self.assertTrue(run(data, "admission('M1-T2').allowed"))
        data['batchRecords']['second'] = self.record('open', round_number=10)
        self.assertFalse(run(data, "admission('M1-T2').allowed"))
        data['pres']['handoff']['wrapupGateSkipRecords'] = {'1': 'wrong-record'}
        self.assertFalse(run(data, "admission('M1-T2').allowed"))

    def test_unlanded_prerequisite_blocks_but_first_batch_is_free(self):
        data = self.payload(landed=())
        result = run(data, "({first:admission('M1-T1').allowed,second:admission('M1-T2'),gate:wrapupBlocked('M1-T2')})")
        self.assertTrue(result['first'])
        self.assertFalse(result['second']['allowed'])
        self.assertTrue(any(reason['code'] == 'DEPENDENCY_UNLANDED' for reason in result['second']['reasons']))
        self.assertIsNone(result['gate'])

    def test_rolling_dependency_rule_ignores_unlanded_sibling(self):
        data = payload_for('M1-T1', 'M1-T2', 'M1-T3', 'M1-T4',
            deps={'M1-T2': ['M1-T1'], 'M1-T3': ['M1-T1'], 'M1-T4': ['M1-T2']}, landed=('M1-T1', 'M1-T2'))
        data['pres']['handoff']['wrapupGate'] = 'strict'
        self.assertTrue(run(data, "admission('M1-T4').allowed"))
        data['runtime']['tasks']['M1-T3'].update(status='done', githubState='MERGED')
        self.assertFalse(run(data, "admission('M1-T4').allowed"))
        data['batchRecords'] = {'prior': self.record(tasks=['M1-T3', 'M1-T2'], batch=99)}
        self.assertTrue(run(data, "admission('M1-T4').allowed"))

    def test_matching_task_set_and_numeric_round_control_gate(self):
        data = self.payload()
        data['batchRecords'] = {'r2': self.record('open', round_number=2, batch=77),
                                'r10': self.record('fixed', round_number=10, batch=88),
                                'unrelated': self.record('open', tasks=['M1-T2'], round_number=11)}
        self.assertTrue(run(data, "admission('M1-T2').allowed"))
        self.assertEqual(run(data, 'batchRecord(0).round'), 10)

    def test_current_revise_and_sync_lock_block_while_pending_can_start(self):
        data = self.payload()
        data['pres']['handoff']['wrapupGate'] = False
        self.assertTrue(run(data, "admission('M1-T2').allowed"))
        data['handoff']['readiness']['M1-T2']['blockers'] = ['revise: acceptance not implemented']
        self.assertFalse(run(data, "admission('M1-T2').allowed"))
        data['handoff']['readiness']['M1-T2']['blockers'] = []
        self.assertFalse(run(data, "MAINT.pendingTasks=['M1-T2'];admission('M1-T2').allowed"))
        self.assertTrue(run(data, "MAINT.needsReview=['M1-T1'];admission('M1-T2').allowed"))

    def test_actual_row_and_popup_share_disabled_state_and_escaped_reason(self):
        data = self.payload()
        data['handoff']['readiness']['M1-T2']['blockers'] = ['missing "permission" <contract>']
        result = surfaces(data)
        for markup in (result['hand'], result['tasks']['M1-T2']['popup']):
            button = Buttons(markup).impl['M1-T2']
            self.assertIn('disabled', button)
            self.assertEqual(button['title'], result['tasks']['M1-T2']['title'])
        self.assertIn('收口', result['entry'])

    def test_lifecycle_prompts_preserve_contract_and_evidence_without_false_completion(self):
        data = self.payload(landed=())
        data['pres']['handoff']['wrapupGate'] = False
        text = run(data, 'buildReview(DT.tasks[1])')
        self.assertIn('契约预审', text)
        self.assertIn('pending/pass/revise', text)
        data['runtime']['tasks']['M1-T2'].update(status='review', githubState='PR_OPEN')
        text = run(data, 'buildReview(DT.tasks[1])')
        self.assertIn('base/head', text)
        self.assertIn('完成证据', text)
        self.assertIn('revise', run(data, 'buildBugAll()+buildKickoff()+buildReview(DT.tasks[0])'))

    def test_cli_batch_selects_actual_cli_evidence(self):
        data = self.payload(landed=())
        data['handoff']['contracts']['M1-T1']['context']['capabilities'] = ['cli']
        data['handoff']['contracts']['M1-T1']['context']['definition']['capabilities'] = ['cli']
        text = run(data, 'batchPrompt(0)')
        self.assertIn('CLI', text)
        self.assertNotIn('真浏览器打开首页', text)
        self.assertIn('本批任务全部MERGED', text)
        self.assertIn('--batches', text)
        self.assertIn('退出码', text)

    def test_local_done_and_stale_snapshots_cannot_unlock(self):
        data = self.payload(landed=())
        self.assertFalse(run(data, "setSt('M1-T1','done');admission('M1-T2').allowed"))
        data = self.payload()
        data['batchRecords'] = {'record': self.record()}
        data['runtime']['status'] = 'stale'
        self.assertFalse(run(data, "admission('M1-T2').allowed"))

    def test_window_count_changes_prediction_without_batch_identity(self):
        data = self.payload(landed=())
        before = run(data, "JSON.stringify(batchLayers().by)")
        after = run(data, "planLanes(4);JSON.stringify(batchLayers().by)")
        self.assertEqual(before, after)


class LandingGateTests(unittest.TestCase):
    def test_landing_requires_current_verified_merged_fact(self):
        for status, github_state, expected in (('current', 'MERGED', 0), ('current', 'QUEUED', 1), ('current', 'PR_OPEN', 1), ('stale', 'MERGED', 1)):
            runtime = {'status': status, 'tasks': {'M1-T1': {'githubState': github_state}}}
            with tempfile.TemporaryDirectory() as temp, patch.object(build_docs, 'read_runtime', return_value=runtime), contextlib.redirect_stdout(io.StringIO()) as output:
                root = Path(temp)
                code = build_docs.mark_landed(root, ['M1-T1'])
                self.assertEqual(code, expected)
                self.assertEqual(list(root.rglob('*')), [])
            self.assertIn('MERGED' if expected == 0 else 'MERGE_UNVERIFIED', output.getvalue())

    def test_missing_bound_task_does_not_announce_landing(self):
        with patch.object(build_docs, 'read_runtime', return_value={'status': 'current', 'tasks': {}}), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(build_docs.mark_landed(Path('.'), ['M1-T1']), 1)
        self.assertIn('M1-T1', output.getvalue())


if __name__ == '__main__':
    unittest.main()
