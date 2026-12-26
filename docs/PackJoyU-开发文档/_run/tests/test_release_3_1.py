#!/usr/bin/env python3
"""3.1.0（第 1B 期）：栈上起步、检查点、前端基座任务的唯一判定。

写的是不变量：什么情况放行，什么情况仍然等，什么只提醒；提示词里出现的是哪个 PR、哪条链、哪个检查点。
措辞由 prompt_snapshot.txt 记录。
"""
import argparse
import contextlib
import copy
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
if (SCRIPTS / 'scripts').is_dir():
    SCRIPTS /= 'scripts'
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_docs
import handoff_contract as hc
import maintain_docs
import workflow_data
import workflow_state
import test_prompt_routing as routing
from test_maintenance import fixture
from test_prompt_commands import git as run_git, quiet
from test_release_1_4_gate import surfaces
from test_workflow_prompts import run as compile_expression

LANDED = dict(status='done', githubState='MERGED', dispatchable=False, mergeCommit='b' * 40, reviewHead='c' * 40, githubHead='a' * 40)
OPEN = dict(status='review', githubState='PR_OPEN')
LINES = "function lines(text,head){return text.split(String.fromCharCode(10)).filter(function(l){return l.indexOf(head)===0;});}"


def codes(data, task):
    return [reason['code'] for reason in compile_expression(data, "admission('%s')" % task)['reasons']]


def chain():
    """M1-T1 <- M1-T2 <- M1-T3, and M1-T4 that needs both M1-T1 and M1-T3."""
    data = routing.payload_for('M1-T1', 'M1-T2', 'M1-T3', 'M1-T4', deps={'M1-T2': ['M1-T1'], 'M1-T3': ['M1-T2'], 'M1-T4': ['M1-T1', 'M1-T3']})
    data['pres']['handoff']['wrapupGate'] = False
    return data


def on_pull_request(data, task, number):
    data['runtime']['tasks'][task]['binding']['parent'] = {'pr': number}


class StackStartTests(unittest.TestCase):
    """A task prepared on an open pull request does not wait for the one prerequisite that pull request carries."""

    def stacked(self):
        data = chain()
        data['runtime']['tasks']['M1-T1'].update(OPEN)
        on_pull_request(data, 'M1-T2', 7)
        return data

    def test_an_unprepared_task_still_waits_and_is_told_how_to_stack(self):
        data = chain()
        data['runtime']['tasks']['M1-T1'].update(OPEN)
        result = compile_expression(data, "admission('M1-T2')")
        waiting = [reason for reason in result['reasons'] if reason['code'] == 'DEPENDENCY_UNLANDED']
        self.assertEqual(len(waiting), 1)
        self.assertIn('prepare-task --task M1-T2 --parent-pr', waiting[0]['hint'])
        self.assertIn('--parent-pr', compile_expression(data, "implLockTitle('M1-T2')"))

    def test_a_task_prepared_on_an_open_pull_request_starts_now(self):
        data = self.stacked()
        self.assertNotIn('DEPENDENCY_UNLANDED', codes(data, 'M1-T2'))
        result = compile_expression(data, "(function(){" + LINES + "var c=compileTask(taskById('M1-T2'),'impl');return [c.status,c.mode,lines(c.text,'栈上起步'),lines(c.text,'栈深提醒')];})()")
        self.assertEqual(result[:2], ['ready', '首次实施'])
        self.assertEqual(len(result[2]), 1)
        self.assertIn('PR #7', result[2][0])
        self.assertIn('M1-T1', result[2][0])
        self.assertEqual(result[3], [])
        self.assertIn('M1-T2', compile_expression(data, 'dispatchable().map(function(t){return t.id;})'))

    def test_the_reviewer_of_a_stacked_task_sees_what_it_is_stacked_on(self):
        data = self.stacked()
        data['runtime']['tasks']['M1-T2'].update(OPEN)
        text = compile_expression(data, "compileTask(taskById('M1-T2'),'review').text")
        self.assertIn('PR #7', text)

    def test_two_unlanded_prerequisites_still_wait(self):
        data = self.stacked()
        on_pull_request(data, 'M1-T4', 9)
        self.assertIn('DEPENDENCY_UNLANDED', codes(data, 'M1-T4'))
        # 其中一个落地后只剩一个，可以起步。
        data['runtime']['tasks']['M1-T1'].update(LANDED)
        self.assertNotIn('DEPENDENCY_UNLANDED', codes(data, 'M1-T4'))

    def test_the_stack_below_is_not_a_path_conflict_but_other_work_in_flight_is(self):
        data = self.stacked()
        data['handoff']['effectivePaths'].update({'M1-T1': ['src/shared.ts'], 'M1-T2': ['src/shared.ts'], 'M1-T4': ['src/shared.ts']})
        self.assertNotIn('PATH_BUSY', codes(data, 'M1-T2'))
        data['runtime']['tasks']['M1-T4'].update(status='doing')
        busy = [reason for reason in compile_expression(data, "admission('M1-T2')")['reasons'] if reason['code'] == 'PATH_BUSY']
        self.assertEqual([reason['missing']['task'] for reason in busy], ['M1-T4'])

    def test_depth_three_reminds_without_blocking_and_can_be_waived(self):
        data = self.stacked()
        data['runtime']['tasks']['M1-T2'].update(OPEN)
        on_pull_request(data, 'M1-T3', 8)
        script = "(function(){" + LINES + "var c=compileTask(taskById('M1-T3'),'impl');return [c.status,stackChain('M1-T3'),lines(c.text,'栈深提醒')];})()"
        status, parents, reminder = compile_expression(data, script)
        self.assertEqual((status, parents), ('ready', ['M1-T2', 'M1-T1']))
        self.assertEqual(len(reminder), 1)
        self.assertIn('M1-T1 ← M1-T2 ← M1-T3', reminder[0])
        for setting in ({'waive': ['M1-T3']}, {'remindDepth': 4}):
            quieter = copy.deepcopy(data)
            quieter['pres']['handoff']['stackStart'] = setting
            with self.subTest(setting=setting):
                self.assertEqual(compile_expression(quieter, script), ['ready', ['M1-T2', 'M1-T1'], []])
        # 第二层不提醒。
        self.assertEqual(compile_expression(data, "(function(){" + LINES + "return lines(compileTask(taskById('M1-T2'),'review').text,'栈深提醒');})()"), [])

    def test_stack_start_can_be_turned_off(self):
        data = self.stacked()
        data['pres']['handoff']['stackStart'] = False
        self.assertIn('DEPENDENCY_UNLANDED', codes(data, 'M1-T2'))

    def test_the_console_row_says_stacked_instead_of_waiting(self):
        if not shutil.which('node'):
            self.skipTest('needs node')
        data = self.stacked()
        data['groups'] = []
        hand = surfaces(data)['hand']
        row = hand[hand.index('data-t="M1-T2"'):hand.index('data-t="M1-T3"')]
        self.assertIn('栈上 #7', row)
        self.assertNotIn('等 M1-T1', row)
        later = hand[hand.index('data-t="M1-T3"'):hand.index('data-t="M1-T4"')]
        self.assertIn('等 M1-T2', later)


def pinned(*units):
    return [{'id': name, 'tasks': list(tasks)} for name, tasks in units]


class CheckpointTests(unittest.TestCase):
    """The wrap-up unit is a checkpoint with a stable ID; a dependency edit does not regroup it, and a unit that grows keeps its records."""

    def data(self, checkpoints=None, landed=()):
        data = routing.payload_for('M1-T1', 'M1-T2', 'M1-T3', 'M1-T4', deps={'M1-T2': ['M1-T1'], 'M1-T3': ['M1-T1'], 'M1-T4': ['M1-T2']})
        data['pres']['handoff']['wrapupGate'] = True
        if checkpoints is not None:
            data['pres']['handoff']['checkpoints'] = checkpoints
        for task in landed:
            data['runtime']['tasks'][task].update(LANDED)
        return data

    def record(self, tasks, verdict='clean', round_number=1, **more):
        return dict({'tasks': list(tasks), 'verdict': verdict, 'round': round_number, 'tests': 'fail' if verdict == 'open' else 'pass', 'batch': 1}, **more)

    def test_without_pinned_checkpoints_a_unit_is_a_dependency_layer(self):
        self.assertEqual(compile_expression(self.data(), 'batchLayers().lv'), {'M1-T1': 0, 'M1-T2': 1, 'M1-T3': 1, 'M1-T4': 2})
        self.assertEqual(compile_expression(self.data(), '[checkpointId(0),checkpointId(2)]'), ['CP-1', 'CP-3'])

    def test_pinned_checkpoints_keep_members_and_ids_when_dependencies_change(self):
        data = self.data(pinned(('core', ['M1-T1', 'M1-T2']), ('edges', ['M1-T3', 'M1-T4'])))
        expected = {'M1-T1': 0, 'M1-T2': 0, 'M1-T3': 1, 'M1-T4': 1}
        self.assertEqual(compile_expression(data, 'batchLayers().lv'), expected)
        self.assertEqual(compile_expression(data, '[checkpointId(0),checkpointId(1)]'), ['core', 'edges'])
        for task in data['data']['tasks']:
            task['deps'] = []
        self.assertEqual(compile_expression(data, 'batchLayers().lv'), expected)

    def test_a_task_the_list_does_not_name_joins_a_unit_at_the_end_and_is_reported(self):
        data = self.data(pinned(('CP-1', ['M1-T1', 'M1-T2'])))
        self.assertEqual(compile_expression(data, 'batchLayers().lv'), {'M1-T1': 0, 'M1-T2': 0, 'M1-T3': 1, 'M1-T4': 1})
        self.assertEqual(compile_expression(data, 'checkpointId(1)'), 'CP-2')
        notice = compile_expression(data, 'recordNotice()')
        self.assertIn('M1-T3', notice)
        self.assertIn('M1-T4', notice)

    def test_a_malformed_list_is_reported_and_layers_are_used(self):
        for broken in (pinned(('CP-1', ['M1-T1']), ('CP-1', ['M1-T2'])), pinned(('CP-1', ['M1-T1']), ('CP-2', ['M1-T1'])), [{'id': 'has space', 'tasks': []}]):
            data = self.data(broken)
            with self.subTest(broken=broken):
                self.assertEqual(compile_expression(data, 'batchLayers().lv'), {'M1-T1': 0, 'M1-T2': 1, 'M1-T3': 1, 'M1-T4': 2})
                self.assertIn('handoff.checkpoints', compile_expression(data, 'recordNotice()'))
                with self.assertRaises(ValueError):
                    build_docs.task_groups(data['data']['tasks'], data['pres']['handoff'])

    def test_a_unit_that_grew_keeps_its_record_and_shows_what_the_record_does_not_cover(self):
        data = self.data(pinned(('core', ['M1-T1', 'M1-T2']), ('edges', ['M1-T3', 'M1-T4'])), landed=('M1-T1', 'M1-T2'))
        data['pres']['handoff']['wrapupGate'] = 'strict'
        data['batchRecords'] = {'first': self.record(['M1-T1'])}
        self.assertEqual(compile_expression(data, '[batchRecord(0).recordId,batchUncovered(0),batchRecord(1)]'), ['first', ['M1-T2'], None])
        # 继承的记录仍然有效：严格门禁下也不因为成员增加而锁下一个检查点；待收口的提醒里有它。
        self.assertNotIn('BATCH_OPEN', codes(data, 'M1-T3'))
        self.assertIn('1', compile_expression(data, 'wrapupNotice()'))
        data['batchRecords']['second'] = self.record(['M1-T1', 'M1-T2'], round_number=2)
        self.assertEqual(compile_expression(data, '[batchRecord(0).recordId,batchUncovered(0)]'), ['second', []])

    def test_a_record_follows_the_checkpoint_it_names_and_one_spread_over_units_is_reported(self):
        data = self.data(pinned(('core', ['M1-T1', 'M1-T2']), ('edges', ['M1-T3', 'M1-T4'])))
        data['batchRecords'] = {'named': self.record(['M1-T1'], checkpoint='edges'), 'spread': self.record(['M1-T2', 'M1-T3'], round_number=3)}
        self.assertEqual(compile_expression(data, "[batchRecordsOf(0).length,batchRecordsOf(1).map(function(r){return r.recordId;})]"), [0, ['named']])
        notice = compile_expression(data, 'recordNotice()')
        self.assertIn('spread', notice)
        self.assertNotIn('named', notice)
        tasks = data['data']['tasks']
        groups, names = build_docs.task_groups(tasks, data['pres']['handoff'])
        self.assertEqual((groups, names), ({'M1-T1': 0, 'M1-T2': 0, 'M1-T3': 1, 'M1-T4': 1}, ['core', 'edges']))
        self.assertEqual([build_docs.record_home(data['batchRecords'][name], groups, names) for name in ('named', 'spread')], [1, None])

    def test_the_wrap_up_prompt_names_its_checkpoint(self):
        data = self.data(pinned(('core', ['M1-T1', 'M1-T2']), ('edges', ['M1-T3', 'M1-T4'])), landed=('M1-T1', 'M1-T2'))
        result = compile_expression(data, 'compileBatch(0)')
        self.assertEqual(result['status'], 'ready', result['diagnostics'])
        self.assertIn('检查点：core', result['text'])
        self.assertIn('checkpoint=core', result['text'])
        self.assertIn('任务集合：M1-T1、M1-T2', result['text'])

    def test_python_groups_like_the_engine(self):
        for checkpoints in (None, pinned(('core', ['M1-T1', 'M1-T2']), ('edges', ['M1-T3', 'M1-T4'])), pinned(('CP-1', ['M1-T2'])), pinned(('CP-2', ['M1-T1', 'M1-T9']))):
            data = self.data(checkpoints)
            groups, names = build_docs.task_groups(data['data']['tasks'], data['pres']['handoff'])
            with self.subTest(checkpoints=checkpoints):
                self.assertEqual(groups, compile_expression(data, 'batchLayers().lv'))
                self.assertEqual(names[:max(groups.values()) + 1], compile_expression(data, 'Object.keys(batchLayers().by).map(function(k){return checkpointId(+k);})'))

    def test_default_units_follow_dependencies_and_stay_small(self):
        tasks = [dict(id='T%d' % number, deps=['T%d' % (number - 1)] if number > 1 and number != 5 else [], est=estimate)
                 for number, estimate in enumerate((2, 1, 1, 0.5, 0.5, 1, 4, 0.5), 1)]
        units = build_docs.default_checkpoints(tasks)
        self.assertEqual([unit['id'] for unit in units], ['CP-%d' % number for number in range(1, len(units) + 1)])
        self.assertEqual(sorted(task for unit in units for task in unit['tasks']), sorted(task['id'] for task in tasks))
        home = {task: number for number, unit in enumerate(units) for task in unit['tasks']}
        estimate = {task['id']: task['est'] for task in tasks}
        for task in tasks:
            for prerequisite in task['deps']:
                self.assertLessEqual(home[prerequisite], home[task['id']])
        for unit in units:
            self.assertLessEqual(len(unit['tasks']), 4)
            self.assertTrue(len(unit['tasks']) == 1 or sum(estimate[task] for task in unit['tasks']) <= 3.0, unit)
        layers = build_docs.layer_checkpoints(tasks)
        self.assertEqual(layers[0]['tasks'], ['T1', 'T5'])
        self.assertEqual(build_docs.task_groups(tasks, {'checkpoints': layers})[0], build_docs.task_layers(tasks))


class CheckpointCommandTests(unittest.TestCase):
    """`checkpoints` shows the units in effect; `--pin` writes them once, and keeps every record in the batch it was written for."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='checkpoints-')
        self.addCleanup(self.temp.cleanup)
        project = Path(self.temp.name).resolve() / 'proj'
        project.mkdir()
        self.docs = fixture(project)

    def run_command(self, **options):
        arguments = argparse.Namespace(**dict(dict(pin=False, layers=False, chunks=False, transaction=None), **options))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = maintain_docs.checkpoints(self.docs, arguments)
        return code, json.loads(output.getvalue())

    def stored(self):
        return hc.read_json(self.docs / '_run/presentation.json')['handoff'].get('checkpoints')

    def test_reading_changes_nothing_and_pinning_is_idempotent(self):
        before = (self.docs / '_run/presentation.json').read_bytes()
        code, report = self.run_command()
        self.assertEqual((code, report['pinned']), (0, False))
        self.assertEqual(sorted(task for unit in report['checkpoints'] for task in unit['tasks']), ['M1-T1', 'M1-T2', 'M1-T3'])
        self.assertEqual((self.docs / '_run/presentation.json').read_bytes(), before)
        with self.assertRaises(ValueError):
            self.run_command(pin=True)
        code, report = self.run_command(pin=True, transaction='pin-1')
        self.assertEqual((code, report['status']), (0, 'pinned'))
        stored = self.stored()
        self.assertEqual([unit['id'] for unit in stored], ['CP-%d' % number for number in range(1, len(stored) + 1)])
        self.assertEqual(self.run_command(pin=True, transaction='pin-2')[1]['status'], 'unchanged')
        self.assertEqual(self.stored(), stored)
        with self.assertRaises(ValueError):
            self.run_command(pin=True, layers=True, transaction='pin-3')
        # 固定之后照常构建，交接台按固定的分组派活。
        quiet(maintain_docs.build, self.docs, delivery_mode='draft')
        batches = hc.read_json(self.docs / '_run/dispatch.json')['batches']
        self.assertEqual([batches[str(number)]['tasks'] for number in range(len(stored))], [sorted(unit['tasks']) for unit in stored])

    # 三层的任务链：按依赖层是三个检查点，按默认切块是两个。
    CHAIN = [dict(id='M1-T1', deps=[], est=2), dict(id='M1-T2', deps=['M1-T1'], est=1), dict(id='M1-T3', deps=['M1-T2'], est=1)]

    def chained(self):
        return patch.object(build_docs, 'extract', return_value={'tasks': copy.deepcopy(self.CHAIN)})

    def test_a_project_with_wrap_up_records_is_pinned_by_its_layers(self):
        layers = build_docs.layer_checkpoints(self.CHAIN)
        self.assertEqual([unit['tasks'] for unit in layers], [['M1-T1'], ['M1-T2'], ['M1-T3']])
        self.assertEqual([unit['tasks'] for unit in build_docs.default_checkpoints(self.CHAIN)], [['M1-T1', 'M1-T2'], ['M1-T3']])
        record = {'second': {'tasks': ['M1-T2'], 'batch': 2, 'round': 1, 'verdict': 'clean', 'tests': 'pass'}}
        with self.chained(), patch.object(build_docs, 'read_batch_records', return_value=record):
            with self.assertRaises(ValueError) as refused:
                self.run_command(pin=True, chunks=True, transaction='pin-chunks')
            self.assertIn('CHECKPOINT_PIN_CONFLICT', str(refused.exception))
            self.assertIsNone(self.stored())
            code, report = self.run_command(pin=True, transaction='pin-layers')
        self.assertEqual((code, report['status']), (0, 'pinned'))
        self.assertEqual(self.stored(), layers)

    def test_tasks_added_after_pinning_are_appended_as_one_more_unit(self):
        with self.chained():
            self.run_command(pin=True, layers=True, transaction='pin-1')
            stored = self.stored()
            presentation = hc.read_json(self.docs / '_run/presentation.json')
            presentation['handoff']['checkpoints'] = stored[:-1]
            hc.write_json(self.docs / '_run/presentation.json', presentation)
            code, report = self.run_command()
            self.assertEqual(report['unassignedTasks'], ['M1-T3'])
            self.run_command(pin=True, transaction='pin-2')
        self.assertEqual(self.stored(), stored)


class FrontendBaseRuleTests(unittest.TestCase):
    """One base task for the project, whatever the number of front-end tasks that could start together."""

    def data(self, **handoff):
        payload = routing.payload_for('M1-T1', 'M1-T2', 'M1-T3', 'M1-T4', deps={'M1-T2': ['M1-T1'], 'M1-T3': ['M1-T1'], 'M1-T4': ['M1-T2']})
        payload['pres']['handoff']['wrapupGate'] = False
        routing.set_frontend(payload, 'M1-T2', 'M1-T3', 'M1-T4')
        payload['pres']['handoff'].update(handoff)
        return payload

    def card(self, data, task):
        result = compile_expression(data, "compileTask(taskById('%s'),'impl')" % task)
        return next(skill for skill in result['skills'] if skill['name'] == 'stylekit' and skill['status'] == 'enabled')['readWhen']

    def test_of_parallel_frontend_tasks_the_first_in_the_task_table_is_the_base(self):
        data = self.data()
        self.assertEqual(compile_expression(data, 'frontendBase()'), 'M1-T2')
        base, parallel, dependent = (self.card(data, task) for task in ('M1-T2', 'M1-T3', 'M1-T4'))
        self.assertEqual(len({base, parallel, dependent}), 3)
        self.assertNotIn('M1-T2', base)
        # 并行的那个不依赖基座：它被告知基座是谁，并且不自己定调。
        self.assertIn('M1-T2', parallel)
        self.assertIn('M1-T2', dependent)
        # 任务表里换个顺序，基座跟着换。
        data['data']['tasks'].insert(1, data['data']['tasks'].pop(2))
        self.assertEqual(compile_expression(data, 'frontendBase()'), 'M1-T3')

    def test_the_base_can_be_named_in_the_configuration(self):
        data = self.data(frontendBase='M1-T3')
        self.assertEqual(compile_expression(data, 'frontendBase()'), 'M1-T3')
        self.assertNotIn('M1-T3', self.card(data, 'M1-T3'))
        self.assertIn('M1-T3', self.card(data, 'M1-T2'))

    def test_naming_a_task_that_is_not_a_frontend_task_blocks_frontend_prompts_only(self):
        data = self.data(frontendBase='M1-T1')
        frontend = compile_expression(data, "compileTask(taskById('M1-T2'),'impl')")
        self.assertEqual(frontend['status'], 'blocked')
        self.assertIn('FRONTEND_BASE_INVALID', [item['code'] for item in frontend['diagnostics']])
        backend = compile_expression(data, "compileTask(taskById('M1-T1'),'impl')")
        self.assertNotIn('FRONTEND_BASE_INVALID', [item['code'] for item in backend['diagnostics']])


class NotesCarryNoRuntimeStateTests(unittest.TestCase):
    """Task notes are committed; what a checkout sees of GitHub is not. A build in a task worktree leaves the notes as committed."""

    def setUp(self):
        if not shutil.which('node') or not shutil.which('git'):
            self.skipTest('needs node and git')
        self.temp = tempfile.TemporaryDirectory(prefix='notes-clean-')
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name).resolve() / 'proj'
        self.project.mkdir()
        self.docs = fixture(self.project)
        quiet(maintain_docs.build, self.docs)
        run_git(self.project, 'init')
        run_git(self.project, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        run_git(self.project, 'config', 'core.autocrlf', 'true')
        run_git(self.project, 'remote', 'add', 'origin', 'https://github.com/owner/repo.git')
        run_git(self.project, 'add', '--all')
        run_git(self.project, 'commit', '-m', 'baseline')
        self.worktree = self.project / 'task-worktree'
        quiet(workflow_state.prepare_task, self.docs, 'M1-T1', 'prepare-one', {'worktree': 'task-worktree'})
        self.task_docs = self.worktree / self.docs.relative_to(self.project)
        self.addCleanup(subprocess.run, ['git', '-C', str(self.project), 'worktree', 'remove', '--force', str(self.worktree)], capture_output=True)

    def notes(self):
        return {path.name: path.read_bytes().replace(b'\r\n', b'\n') for path in sorted((self.task_docs / '图谱/任务').glob('*.md'))}

    def test_a_build_in_a_task_worktree_leaves_notes_clean_and_capture_head_passes(self):
        (self.worktree / 'src').mkdir(exist_ok=True)
        (self.worktree / 'src/task-1.ts').write_text('module.exports.echo = value => value;\n', encoding='utf-8')
        run_git(self.worktree, 'add', '--all')
        run_git(self.worktree, 'commit', '-m', 'implement echo')
        before = self.notes()
        self.assertEqual(len(before), 3)
        # 这个检出看到的状态与笔记提交时不同：任务已经在做。
        hc.write_json(self.task_docs / '_run/task-intents.json', {'schemaVersion': 2, 'tasks': {'M1-T1': 'doing'}})
        quiet(workflow_state.refresh_runtime, self.task_docs, 'notes-clean-refresh')
        self.assertEqual(workflow_state.read_runtime(self.task_docs)['tasks']['M1-T1']['status'], 'doing')
        quiet(maintain_docs.build, self.task_docs)
        self.assertEqual(self.notes(), before)
        changed = workflow_data.uncommitted_paths(self.worktree)
        self.assertFalse([path for path in changed if '图谱/' in str(path)], changed)
        quiet(workflow_state.capture_head, self.task_docs, 'M1-T1', 'notes-clean-head')
        self.assertEqual(hc.read_json(self.task_docs / '_run/task-heads.json')['tasks']['M1-T1']['head'], run_git(self.worktree, 'rev-parse', 'HEAD'))


if __name__ == '__main__':
    unittest.main()
