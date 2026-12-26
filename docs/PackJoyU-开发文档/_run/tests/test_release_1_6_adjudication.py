"""Jev 最终裁决与批次收口返工任务的 1.6 回归。"""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_release_1_3 as release13
import test_prompt_routing as routing

import build_docs
import handoff_contract as hc
import maintain_docs as maintenance
import typesafe_ask
import install_project


TASK = """```task
stable-key: api-timeout-retry
title: 修复超时重试并从真实入口返回成功
module: M1
source-tasks: M1-T1, M1-T2
depends-on: M1-T1, M1-T2
input: 收口复现日志与原任务接口
output: src/task-1.ts, test/task-1.test.ts
acceptance: 1) 超时后只重试一次 2) 回归测试失败前红、修复后绿 3) 真实入口通过
edges: E-01, E-04
paths: src/task-1.ts, test/task-1.test.ts
estimate: 1d
severity: S2
capabilities: backend
stage: integration
rule-ids: none
jev: adjudicate: pick=A(high 0.91) adopt=take(A); model=jev-1.13.0
```"""


class AdjudicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)

    run_node = routing.PromptRoutingTests.run_node
    browser = routing.PromptRoutingTests.browser

    def test_all_execution_modes_keep_final_adjudication(self):
        payload=routing.payload_for('M1-T1');routing.set_frontend(payload,'M1-T1')
        result=self.browser(payload,progress={'M1-T1':'doing'})
        for kind in ('resume','review','bug'):
            text=result['tasks']['M1-T1'][kind]
            self.assertIn('run adjudicate --state',text);self.assertIn('--log',text);self.assertIn('awaiting_judgment',text)
        self.assertIn('typesafe-ai@',result['pure0'])


    def test_adopt_uses_low_confidence_pick_and_only_owner_is_red_line(self):
        low = {'pick': {'choice': 'B', 'band': 'low'}, 'needs_owner': {'verdict': 'no'},
               'spec_change': {'verdict': 'no'}, 'outside_stack': {'verdict': 'no'}}
        self.assertEqual(typesafe_ask.adopt_rule('adjudicate', low)['option'], 'B')
        self.assertEqual(typesafe_ask.adopt_rule('adjudicate', low)['action'], 'take')
        low['needs_owner'] = {'verdict': 'yes'}
        self.assertEqual(typesafe_ask.adopt_rule('adjudicate', low)['action'], 'red_line')
        with self.assertRaises(ValueError):
            typesafe_ask.t_adjudicate({'requirement': 'r', 'task': {}, 'conflict': 'c', 'options': {'A': 'only'}})

    def test_current_release_installs_adjudication_regression(self):
        self.assertEqual(hc.VERSION,'3.11.3');self.assertIn('test_release_1_6_adjudication.py',install_project.TESTS)


    def test_adjudicate_cli_emits_final_adopt_and_rejects_invalid_pick(self):
        temp = tempfile.TemporaryDirectory(prefix='adjudication-cli-')
        self.addCleanup(temp.cleanup)
        log = str(Path(temp.name) / 'judgments.jsonl')
        state = json.dumps({'requirement': 'Keep the documented behavior',
                            'task': {'title': 'Repair retry', 'accept': 'One retry'},
                            'conflict': 'The current retry loops forever',
                            'options': {'A': 'Disable retries', 'B': 'Retry once'}})
        base = {'pick': {'type': 'choice', 'choice': 'B', 'probabilities': {'A': 0.4, 'B': 0.6}, 'confidence': 0.2},
                'spec_change': {'type': 'noul', 'noul': 0.1}, 'outside_stack': {'type': 'noul', 'noul': 0.1},
                'needs_owner': {'type': 'noul', 'noul': 0.1}, 'reversible': {'type': 'noul', 'noul': 0.9}}

        def run(answers):
            buf = io.StringIO()
            with unittest.mock.patch.object(typesafe_ask, 'find_key', return_value=('key', 'test', [])), \
                    unittest.mock.patch.object(typesafe_ask, 'run_request', return_value=(200, {'model': 'jev-test', 'usage': {'input_tokens': 12, 'output_tokens': 4}, 'answers': answers}, {})), \
                    contextlib.redirect_stdout(buf):
                code = typesafe_ask.main(['--log', log, 'run', 'adjudicate', '--state-json', state])
            return code, json.loads(buf.getvalue())

        code, out = run(base)
        self.assertEqual((code, out['status']), (0, 'ok'))
        self.assertEqual(out['verdicts']['adopt']['option'], 'B')
        self.assertEqual(out['verdicts']['adopt']['confidence'], 'low')
        self.assertIn('adopt=take(B)', out['line'])
        unsure = dict(base, needs_owner={'type': 'noul', 'noul': 0.5})
        code, out = run(unsure)
        self.assertEqual(out['verdicts']['adopt']['action'], 'red_line')
        invalid = dict(base, pick={'type': 'choice', 'choice': 'Z', 'probabilities': {'Z': 1.0}, 'confidence': 1.0})
        code, out = run(invalid)
        self.assertEqual((code, out['status']), (4, 'blocked'))
        self.assertEqual(out['judgmentState'], 'awaiting_judgment')


class RepairTaskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)

    run_node = routing.PromptRoutingTests.run_node
    browser = routing.PromptRoutingTests.browser

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='skill-repair-v2-')
        self.base = Path(self.temp.name) / 'proj'
        self.base.mkdir()
        self.doc = release13.fixture(self.base)
        self.addCleanup(self.temp.cleanup)
        self.round = 0
        self.refresh_round = 0
        self.landed = set()
        self.intents = {}
        self.pr_numbers = {}

    def record(self, name, body=TASK, date='2026-09-21', batch=1, verdict='open'):
        self.round += 1
        return release13.write_record(self.doc, name, round=self.round, batch=batch,
            tasks='M1-T1, M1-T2, M1-T3', date=date, verdict=verdict,
            extra='repair_schema: 1' if body else '', body='## 返工任务\n\n' + body if body else '')

    def refresh(self):
        from workflow_state import refresh_runtime, identity_hash, write_bindings
        data, checked = maintenance.state(self.doc)
        bindings = {}
        for task in data['tasks']:
            tid = task['id']
            binding = {'taskId': tid, 'repository': 'fixture/repairs', 'worktree': 'work-' + tid,
                'branch': 'task/' + tid, 'setupState': 'ready', 'prState': 'uncreated',
                'contractHash': checked['contracts'][tid]['hash']}
            if tid in self.landed:
                self.pr_numbers.setdefault(tid, len(self.pr_numbers) + 1)
                binding.update(prState='created', pr=self.pr_numbers[tid])
            bindings[tid] = binding
        write_bindings(self.doc, {'schemaVersion': 2, 'tasks': bindings})
        hc.write_json(self.doc / '_run/task-heads.json', {'schemaVersion': 2, 'tasks': {tid: {
            'head': 'a' * 40, 'contractHash': binding['contractHash'], 'bindingHash': identity_hash(binding),
            'checkoutRole': 'task', 'checkoutRoot': str(self.base / binding['worktree']), 'checkoutBranch': binding['branch'],
            'purpose': 'submit', 'remoteHead': 'a' * 40 if tid in self.landed else None}
            for tid, binding in bindings.items()}})
        hc.write_json(self.doc / '_run/task-intents.json', {'schemaVersion': 2, 'tasks': dict(self.intents)})
        def query(binding):
            return {'number': binding['pr'], 'headRefOid': binding['head'], 'headRefName': binding['branch'],
                'baseRefName': 'main', 'url': 'https://github.com/' + binding['repository'] + '/pull/' + str(binding['pr']),
                'state': 'MERGED', 'mergeCommit': {'oid': 'b' * 40}}
        self.refresh_round += 1
        return refresh_runtime(self.doc, 'fixture-refresh-' + str(self.refresh_round), query=query)

    def build(self):
        with contextlib.redirect_stdout(io.StringIO()):
            build_docs.import_batch_records(self.doc)
            self.refresh()
            return maintenance.build(self.doc)

    def payload(self):
        text = (self.doc / 'docs-data.js').read_text(encoding='utf-8')
        return json.loads(text[len('window.DOCS = '):].strip().rstrip(';'))

    def test_open_record_generates_stable_todo_task_and_dispatch(self):
        self.record('batch-1-first')
        self.build()
        payload = self.payload()
        repairs = payload['repairTasks']
        self.assertEqual(len(repairs), 1)
        task = repairs[0]
        self.assertRegex(task['id'], r'^R1-T\d{8}$')
        self.assertTrue(next(t for t in payload['data']['tasks'] if t['id'] == task['id'])['repair'])
        self.assertEqual(payload['runtime']['tasks'][task['id']]['status'], 'todo')
        dispatch = hc.read_json(self.doc / '_run/dispatch.json')['tasks'][task['id']]
        self.assertIn('修复超时重试', dispatch['review'])
        self.assertEqual(dispatch['implementation'], '')
        self.assertTrue(any(item['code'] == 'DEPENDENCY_UNLANDED' for item in dispatch['diagnostics']['implementation']))
        self.assertEqual(payload['handoff']['contracts'][task['id']]['context']['capabilities'], ['backend'])
        note = self.doc / '图谱/任务' / (task['id'] + '.md')
        self.assertTrue(note.exists())
        self.assertNotRegex(note.read_text(encoding='utf-8'), r'(?m)^(status|runtime_source):')
        self.assertIn('api-timeout-retry', note.read_text(encoding='utf-8'))
        for block in ('code', 'notes', 'verification'):
            self.assertIn('<!-- ' + block + ':begin -->', note.read_text(encoding='utf-8'))
        self.assertEqual(hc.read_json(self.doc / '_run/dispatch.json')['batches']['0']['tasks'], ['M1-T1', 'M1-T2', 'M1-T3'])

    def test_repair_dispatch_does_not_reopen_original_batch(self):
        self.record('batch-1-first')
        self.landed.update(('M1-T1', 'M1-T2', 'M1-T3'))
        self.build()
        payload = self.payload()
        tid = payload['repairTasks'][0]['id']
        result = self.browser(payload)
        self.assertFalse(result['tasks'][tid]['locked'])
        self.assertIn(tid, result['tasks'][tid]['implementation'])
        self.assertEqual(result['tasks'][tid]['state'], 'todo')
        self.assertEqual(hc.read_json(self.doc / '_run/dispatch.json')['batches']['0']['tasks'], sorted(self.landed))
        from test_release_1_4_gate import surfaces
        rendered = surfaces(payload)
        self.assertIn('批次收口返工', rendered['hand'])
        self.assertIn('data-t="' + tid + '"', rendered['hand'])

    def test_record_matches_batch_by_task_set(self):
        self.record('renumbered', batch=77)
        self.build()
        repair = self.payload()['repairTasks'][0]
        task = next(t for t in self.payload()['data']['tasks'] if t['id'] == repair['id'])
        self.assertEqual(repair['batch'], 77)
        self.assertEqual(task['currentSourceBatch'], 1)
        self.assertEqual(task['sourceBatchTasks'], ['M1-T1', 'M1-T2', 'M1-T3'])

    def test_repair_review_does_not_fake_landing_but_merged_fact_does(self):
        self.record('batch-1-first')
        self.build()
        tid = self.payload()['repairTasks'][0]['id']
        contract = maintenance.state(self.doc)[1]['contracts'][tid]
        evidence = self.doc / '_run/repair-evidence.json'
        hc.write_json(evidence, {'scope': 'task-contract', 'tasks': {tid: {
            'contractHash': contract['hash'], 'verdict': 'pass',
            'evidence': ['收口复现、路径、验收及原任务依赖已逐项核对（19 节）。']}}})
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(maintenance.verify(self.doc, type('Args', (), {'task': tid, 'evidence': str(evidence), 'patch': None})()), 0)
            self.assertEqual(build_docs.mark_landed(self.doc, [tid]), 1)
        self.landed.add(tid)
        self.refresh()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(build_docs.mark_landed(self.doc, [tid]), 0)
        self.build()
        self.assertEqual(self.payload()['runtime']['tasks'][tid]['status'], 'done')
        self.assertNotRegex((self.doc / '图谱/任务' / (tid + '.md')).read_text(encoding='utf-8'), r'(?m)^(status|runtime_source):')

    def test_identical_stable_key_deduplicates_and_preserves_backfill(self):
        self.record('batch-1-first')
        self.record('batch-1-second')
        self.build()
        first = self.payload()['repairTasks'][0]
        self.assertEqual(len(self.payload()['repairTasks']), 1)
        note = self.doc / '图谱/任务' / (first['id'] + '.md')
        code = self.base / 'src/task-1.ts'
        code.parent.mkdir(parents=True, exist_ok=True)
        code.write_text('// fixture line\n' * 11 + 'export const retry = 1;\n', encoding='utf-8')
        note.write_text(note.read_text(encoding='utf-8').replace('<!-- code:begin -->', '<!-- code:begin -->\n`src/task-1.ts:12` — retry implementation'), encoding='utf-8')
        self.intents[first['id']] = 'review'
        self.build()
        self.assertEqual(self.payload()['repairTasks'][0]['id'], first['id'])
        self.assertIn('src/task-1.ts:12', note.read_text(encoding='utf-8'))
        self.assertEqual(self.payload()['runtime']['tasks'][first['id']]['status'], 'review')
        self.assertNotRegex(note.read_text(encoding='utf-8'), r'(?m)^(status|runtime_source):')

    def test_conflicting_same_key_is_rejected_without_publishing(self):
        self.record('batch-1-first')
        self.record('batch-1-second', body=TASK.replace('修复超时重试', '修改超时次数'))
        with self.assertRaisesRegex(ValueError, 'EVIDENCE_CONFLICT'):
            build_docs.import_batch_records(self.doc)
        self.assertFalse((self.doc / '_run/batch-records').exists())

    def test_bad_task_block_fails_at_explicit_import(self):
        self.record('bad', body=TASK.replace('paths: src/task-1.ts, test/task-1.test.ts\n', ''))
        self.assertEqual(build_docs.read_batch_records(self.doc), {})
        with self.assertRaisesRegex(ValueError, '缺字段.*paths'):
            build_docs.import_batch_records(self.doc)

    def test_duplicate_key_and_fake_jev_evidence_are_rejected(self):
        for body, message in ((TASK + '\n' + TASK, '重复 stable-key'),
                              (TASK.replace('adopt=take(A); model=jev-1.13.0', 'Jev chose A'), 'model=.*adopt=')):
            with self.subTest(message=message):
                path = self.record('invalid', body=body)
                with self.assertRaisesRegex(ValueError, message):
                    build_docs.import_batch_records(self.doc)
                path.unlink()

    def test_legacy_markdown_is_visible_only_after_explicit_migration(self):
        path = self.record('legacy', body='')
        path.write_text(release13.RECORD.format(batch=1, tasks='M1-T1', date='2026-09-21', verdict='open'), encoding='utf-8')
        before = path.read_bytes()
        self.assertEqual(build_docs.read_batch_records(self.doc), {})
        with self.assertRaisesRegex(ValueError, 'BATCH_MIGRATION_REQUIRED'):
            build_docs.import_batch_records(self.doc)
        self.assertEqual(path.read_bytes(), before)

    def test_current_record_without_repairs_has_explicit_empty_array(self):
        self.record('clean', body='', verdict='clean')
        record = build_docs.import_batch_records(self.doc)['clean']
        self.assertEqual(record['schemaVersion'], 2)
        self.assertEqual(record['repairTasks'], [])
        self.assertEqual(record['round'], 1)
        self.assertEqual(build_docs.read_batch_records(self.doc)['clean'], record)

    def test_fixed_cannot_bypass_unlanded_repair(self):
        self.record('batch-1-open')
        self.build()
        path = self.record('batch-1-fixed', body='', verdict='fixed')
        with self.assertRaisesRegex(ValueError, 'BATCH_REPAIRS_UNLANDED'):
            build_docs.import_batch_records(self.doc)
        self.assertFalse((self.doc / '_run/batch-records' / (path.stem + '.json')).exists())

    def test_same_problem_after_fixed_starts_new_unlanded_episode(self):
        self.record('batch-1-open-1')
        self.build()
        first = self.payload()['repairTasks'][0]
        self.landed.add(first['id'])
        self.refresh()
        self.record('batch-1-fixed', body='', verdict='fixed')
        build_docs.import_batch_records(self.doc)
        self.record('batch-1-open-2')
        self.build()
        repairs = self.payload()['repairTasks']
        self.assertEqual(len(repairs), 2)
        self.assertNotEqual(repairs[0]['id'], repairs[1]['id'])
        self.assertEqual(sorted(self.payload()['runtime']['tasks'][task['id']]['status'] for task in repairs), ['done', 'todo'])
        self.assertEqual(sorted(task['episode'] for task in repairs), [1, 2])

    def test_hash_collision_between_episodes_is_rejected(self):
        parsed = build_docs.parse_repair_tasks(TASK, 'first', 1)[0]
        first = dict(parsed, id='R1-T00000000', episode=1)
        second = dict(parsed, id='R1-T00000000', episode=2)
        records = {'first': {'round': 1, 'tasks': ['M1-T1', 'M1-T2', 'M1-T3'], 'repairTasks': [first]},
                   'second': {'round': 3, 'tasks': ['M1-T1', 'M1-T2', 'M1-T3'], 'repairTasks': [second]}}
        with self.assertRaisesRegex(ValueError, 'ID 哈希冲突'):
            build_docs.collect_repair_tasks(records)


if __name__ == '__main__':
    unittest.main()
