#!/usr/bin/env python3
"""3.0 第 1A 期：技能卡覆盖常规路径、项目根文件只放指针、交接台一次重画不重复编译、门禁分级。

这里写的是不变量：什么必须在，什么情况必须拦，什么情况只提醒。措辞不逐字断言；四类提示词的全文记在
prompt_snapshot.txt，有意改动措辞时用 UPDATE_SNAPSHOTS=1 重写它，在评审里看差异。
"""
import copy
import difflib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import warnings

SCRIPTS = Path(__file__).resolve().parents[1]
if (SCRIPTS / 'scripts').is_dir():
    SCRIPTS /= 'scripts'
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_docs
import install_project
import maintain_docs
import read_context
import stage
import test_prompt_routing as routing
from test_maintenance import fixture, update_definitions
from test_prompt_commands import quiet
from test_release_1_4_gate import payload_for as gate_payload
from test_release_2_3_prompts import LANDED, LIMITS, MODES, budget, cited, compiled, in_state, section
from test_workflow_prompts import fixture as prompt_fixture, run as compile_expression

SNAPSHOT = Path(__file__).resolve().with_name('prompt_snapshot.txt')
PROBE = SCRIPTS / 'density_probe.js'
FREQUENT = ('gh-stack', 'dsh-pre-push-checks', 'dsh-code-review')


def codes(result):
    return [reason['code'] for reason in result['reasons']]


class SkillCardTests(unittest.TestCase):
    """A card covers the routine path and says when the skill's own text is needed; no skill is read in full because a session starts."""

    def test_every_catalog_entry_says_when_its_full_text_is_needed(self):
        catalog = prompt_fixture()['skillCatalog']
        for entry in catalog:
            with self.subTest(skill=entry['id']):
                self.assertTrue(str(entry.get('readWhen') or '').strip())
        routine = {entry['name']: entry['routine'] for entry in catalog if entry.get('routine')}
        self.assertTrue(set(FREQUENT) <= set(routine), sorted(routine))
        # 续做不得重新建栈：常规路径里只有对已有栈的操作，而且都是非交互写法。
        self.assertNotIn('gh stack init', routine['gh-stack'])
        self.assertNotIn('gh stack add', routine['gh-stack'])
        for command in ('gh stack view --json', 'gh stack submit --auto', 'gh stack merge <目标> --yes'):
            self.assertIn(command, routine['gh-stack'])
        self.assertIn('--force-with-lease=', routine['dsh-pre-push-checks'])

    def test_cards_carry_the_routine_path_and_the_condition_for_the_full_text(self):
        seen = set()
        for mode, state, expression, _ in MODES:
            result = compile_expression(in_state(prompt_fixture(), **state), expression)
            body = section(result['text'])['必须调用']
            enabled = [skill for skill in result['skills'] if skill['status'] == 'enabled']
            with self.subTest(mode=mode):
                self.assertTrue(enabled)
                for skill in enabled:
                    self.assertIn(skill['readWhen'], body, skill['name'])
                    if skill.get('routine'):
                        seen.add(skill['name'])
                        self.assertIn(skill['routine'], body, skill['name'])
        self.assertEqual(seen, set(FREQUENT))


class FrontendBaseTests(unittest.TestCase):
    """Heavy front-end skills are read in full when the style is decided and by the first front-end task; later tasks build on its base."""

    def data(self, *frontend):
        payload = routing.payload_for('M1-T1', 'M1-T2', 'M1-T3', deps={'M1-T2': ['M1-T1'], 'M1-T3': ['M1-T2']})
        payload['pres']['handoff']['wrapupGate'] = False
        if frontend:
            routing.set_frontend(payload, *frontend)
        return payload

    def card(self, data, task, name='stylekit'):
        result = compile_expression(data, "compileTask(taskById('%s'),'impl')" % task)
        return next((skill for skill in result['skills'] if skill['name'] == name and skill['status'] == 'enabled'), None)

    def test_the_first_frontend_task_is_the_base_and_later_ones_point_to_it(self):
        data = self.data('M1-T2', 'M1-T3')
        self.assertEqual(compile_expression(data, 'frontendBase()'), 'M1-T2')
        default = next(entry['readWhen'] for entry in data['skillCatalog'] if entry['name'] == 'stylekit')
        base, later = self.card(data, 'M1-T2'), self.card(data, 'M1-T3')
        self.assertNotEqual(base['readWhen'], later['readWhen'])
        self.assertNotIn('M1-T2', base['readWhen'])
        self.assertIn('M1-T2', later['readWhen'])
        self.assertNotIn(default, (base['readWhen'], later['readWhen']))
        # 后端任务不带这张卡。
        self.assertIsNone(self.card(data, 'M1-T1'))

    def test_a_heavy_skill_added_for_one_task_follows_the_same_rule(self):
        data = self.data('M1-T2', 'M1-T3')
        added = dict(name='custom-ui-kit', fullText='frontendBase', roles=['impl'], when='做界面时', why='界面质量', input='规格',
                     actions='按规格落组件', forbidden='不换风格', evidence='截图', dependencyCheck='核读取', readWhen='每次都读')
        data['pres']['handoff']['taskSkills'] = {'M1-T2': [dict(added)], 'M1-T3': [dict(added)]}
        data['skillAvailability']['custom-ui-kit'] = {'status': 'available', 'path': 'D:/fixture/skills/custom-ui-kit/SKILL.md', 'version': 'fixture-v1'}
        base, later = self.card(data, 'M1-T2', 'custom-ui-kit'), self.card(data, 'M1-T3', 'custom-ui-kit')
        self.assertNotEqual(base['readWhen'], '每次都读')
        self.assertIn('M1-T2', later['readWhen'])

    def test_a_project_without_frontend_tasks_has_no_base(self):
        self.assertIsNone(compile_expression(self.data(), 'frontendBase()'))


class StageThreeGateTests(unittest.TestCase):
    """The S3 gate follows the declared capabilities; a list of front-end modules is not required."""

    DESIGN = {'register': 'product', 'style': 'ink-ledger', 'tokens': '--ink:#111;', 'components': 'button height 32px', 'spacing': '24px'}

    def errors(self, **handoff):
        with tempfile.TemporaryDirectory() as temp, patch.object(stage, 'section_body', return_value='# UI\nDeclared interface.'), \
                patch.object(stage, 'load_pres', return_value={'handoff': dict(handoff, design=dict(self.DESIGN))}), \
                patch.object(stage, 'preview_roots', return_value=[]):
            return stage.gate_s3(Path(temp), [])

    def test_declared_ui_capability_is_enough(self):
        for capabilities in (['backend', 'frontend'], ['desktop']):
            errors = self.errors(capabilities=capabilities)
            with self.subTest(capabilities=capabilities):
                self.assertFalse([error for error in errors if 'frontendModules' in error or 'DESIGN_WITHOUT_UI_CAPABILITY' in error], errors)

    def test_a_design_that_reaches_no_task_is_reported(self):
        for handoff in ({'capabilities': ['backend']}, {}, {'capabilities': ['backend'], 'frontendModules': ['M1']}):
            with self.subTest(handoff=handoff):
                self.assertTrue(any('DESIGN_WITHOUT_UI_CAPABILITY' in error for error in self.errors(**handoff)))


class HandoffPointerTests(unittest.TestCase):
    """AGENTS.md and CLAUDE.md carry a pointer. Every session loads those files whole; the manual is read when a situation calls for it."""

    def setUp(self):
        self.manual = install_project.manual_source(SCRIPTS).read_text(encoding='utf-8-sig')
        self.pointer = install_project.pointer_source(SCRIPTS).read_text(encoding='utf-8-sig')

    def test_the_pointer_names_exactly_the_sections_of_the_manual(self):
        headings = [line[3:].strip() for line in self.manual.split('\n') if line.startswith('## ')]
        rows = [[cell.strip() for cell in line.strip().strip('|').split('|')] for line in self.pointer.split('\n') if line.startswith('|')]
        named = [row[1] for row in rows[2:]]
        self.assertGreater(len(headings), 3)
        self.assertEqual(named, headings)

    def test_the_rendered_block_is_short_and_leads_to_the_installed_manual(self):
        with tempfile.TemporaryDirectory(prefix='pointer-') as temp:
            project = Path(temp).resolve() / 'proj'
            project.mkdir()
            docs = fixture(project)
            block = install_project.render_manual(self.pointer, project, docs)
            whole = install_project.render_manual(self.manual, project, docs)
            relative = docs.relative_to(project).as_posix()
        self.assertIn(relative + '/_run/handoff-manual.md', block)
        self.assertNotIn('<docs>', block)
        self.assertNotIn('<repo>', block)
        # 指针要比手册小一个数量级，否则它没有省下每个会话都要付的那部分。
        self.assertLess(len(block), 2400)
        self.assertLess(len(block) * 5, len(whole))


class ConsoleCacheTests(unittest.TestCase):
    """One redraw of the console builds each task's context once; what is cached never differs from what a fresh page computes."""

    def test_a_repeated_compilation_equals_a_fresh_one(self):
        for mode, state, expression, _ in MODES:
            again = expression.replace('compileTask(', 'JSON.stringify(compileTask(').replace("')", "'))") if expression.startswith('compileTask(') else None
            if again is None:
                continue
            script = '(function(){var a=%s,b=%s;MEMO={};var c=%s;return [a===b,a===c];})()' % (again, again, again)
            with self.subTest(mode=mode):
                self.assertEqual(compile_expression(in_state(cited(), **state), script), [True, True])

    def test_the_light_answer_agrees_with_the_full_one(self):
        script = ("(function(){var t=DT.tasks[0];return ['impl','review','resume','bug'].map(function(role){var a=compileTask(t,role,true),b=compileTask(t,role);"
                  "return [a.status===b.status,a.mode===b.mode,JSON.stringify(a.diagnostics)===JSON.stringify(b.diagnostics),a.text===undefined];});})()")
        for mode, state, _, _ in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(compile_expression(in_state(cited(), **state), script), [[True, True, True, True]] * 4)

    def test_a_change_of_state_is_seen_through_the_cache(self):
        script = ("(function(){var t=DT.tasks[0],a=compileTask(t,'impl').mode,locked=implLocked(t.id);setSt(t.id,'doing');var b=compileTask(t,'impl'),after=implLocked(t.id);"
                  "MEMO={};var c=compileTask(t,'impl');return [a,b.mode,JSON.stringify(b)===JSON.stringify(c),locked,after];})()")
        first, second, same, locked, after = compile_expression(cited(), script)
        self.assertEqual((first, second, same), ('首次实施', '原任务续做', True))
        self.assertEqual((locked, after), (False, True))

    def test_the_second_redraw_builds_no_context(self):
        data = routing.chain()
        script = ("(function(){var n=0,real=selectContext;selectContext=function(){n++;return real.apply(this,arguments);};"
                  "function redraw(){dispatchable();planLanes(laneCount());DT.tasks.forEach(function(t){implLocked(t.id);implLockTitle(t.id);rivalsOf(t.id);"
                  "roleButtonAttrs('review',t.id);roleButtonAttrs('bug',t.id);});}"
                  "redraw();var first=n;redraw();return [first,n-first,DT.tasks.length];})()")
        first, second, tasks = compile_expression(data, script)
        self.assertEqual(second, 0)
        self.assertGreater(first, 0)
        # 每个任务每个角色各一次：实施准入、审查、查 bug。
        self.assertLessEqual(first, 3 * tasks)

    def test_one_navigation_renders_once(self):
        if not shutil.which('node'):
            self.skipTest('needs node')
        html = build_docs.HTML
        view = html[html.index('var SELF_HASH = null;'):html.index('/* ── 搜索：')]
        route = html[html.index('function routeTo(hash, noHash){'):html.index('routeTo(location.hash, true);\n})();')]
        code = r"""
const vm=require('vm'),x=JSON.parse(require('fs').readFileSync(0,'utf8'));
const listeners=[];let renders=0;
const location={value:'',get hash(){return this.value;},set hash(v){v=v.charAt(0)==='#'?v:'#'+v;if(v!==this.value){this.value=v;listeners.slice().forEach(f=>f());}}};
const c={docs:[],app:{innerHTML:'',appendChild(){}},card:{hidden:false},handBtn:{},location,
 document:{querySelectorAll:()=>[],createElement:()=>({})},
 window:{addEventListener:(name,f)=>{if(name==='hashchange')listeners.push(f);},scrollTo(){}},
 renderHandoff:()=>{renders++;return '';},renderOverview:()=>{renders++;return '';},chipify(){},sortable(){},fitTables(){},esc:String,md:String};
vm.createContext(c);vm.runInContext(x.view,c);vm.runInContext(x.route,c);
const out=[];
c.open(-2);out.push([renders,location.hash]);                       // the page navigates and writes the hash itself
location.hash='#'+encodeURIComponent('概览');out.push(renders);      // the user goes back or edits the address
location.hash='#'+encodeURIComponent('交接台');out.push(renders);
c.open(-2);out.push(renders);                                        // already there: rendered again on request, no hash change
console.log(JSON.stringify(out));
"""
        done = subprocess.run(['node', '-e', code], input=json.dumps({'view': view, 'route': route}, ensure_ascii=False), capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), [[1, '#%E4%BA%A4%E6%8E%A5%E5%8F%B0'], 2, 3, 4])


class PayloadTests(unittest.TestCase):
    """The reader's data cites section blocks; their text stays in the sections and is read from there."""

    def test_contracts_in_the_payload_cite_blocks_without_their_text(self):
        if not shutil.which('node'):
            self.skipTest('needs node')
        with tempfile.TemporaryDirectory(prefix='payload-') as temp:
            project = Path(temp).resolve() / 'proj'
            project.mkdir()
            docs = fixture(project)
            update_definitions(docs, {'M1-T1': {'sectionRefs': [{'section': 1, 'block': '概述与目标'}, {'section': 2, 'block': '非目标'}]},
                                      'M1-T2': {'sectionRefs': [{'section': 1, 'block': '概述与目标'}]}})
            quiet(maintain_docs.build, docs, delivery_mode='draft')
            payload = json.loads(build_docs.js_payload((docs / 'docs-data.js').read_text(encoding='utf-8'), 'window.DOCS = '))
            blocks = read_context.task_blocks(docs, [('M1-T1', None)])['blocks']
        references = payload['handoff']['contracts']['M1-T1']['context']['sectionRefs']
        self.assertEqual([(reference['path'], reference['block'], reference['version']) for reference in references],
                         [(block['path'], block['block'], block['version']) for block in blocks])
        for name, contract in payload['handoff']['contracts'].items():
            for reference in contract['context'].get('sectionRefs', []):
                self.assertNotIn('content', reference, name)
        # 正文仍然读得到，而且在数据里只有章节那一份。
        self.assertTrue(all(block['content'].strip() for block in blocks))
        sections = json.dumps(payload['groups'], ensure_ascii=False)
        handoff = json.dumps(payload['handoff'], ensure_ascii=False)
        for block in blocks:
            line = json.dumps(max(block['content'].split('\n'), key=len), ensure_ascii=False)[1:-1]
            self.assertIn(line, sections)
            if len(line) >= 12:
                self.assertNotIn(line, handoff)


class GradedGateTests(unittest.TestCase):
    """Hard gates protect consistency. A wrap-up that has not been done is a reminder, until its open record leaves a top-severity repair unlanded."""

    def payload(self, verdict=None, severity=None, repair_landed=False, **handoff):
        data = gate_payload('M1-T1', 'M1-T2', deps={'M1-T2': ['M1-T1']}, landed=('M1-T1',))
        data['pres']['handoff']['wrapupGate'] = True
        data['pres']['handoff'].update(handoff)
        if verdict:
            data['batchRecords'] = {'first': {'tasks': ['M1-T1'], 'verdict': verdict, 'round': 1, 'tests': 'fail' if verdict == 'open' else 'pass', 'batch': 1}}
        if severity:
            task = copy.deepcopy(data['data']['tasks'][0])
            task.update(id='R1-T1', deps=[], repair=True, sourceBatch=1, severity=severity)
            data['data']['tasks'].append(task)
            for key in ('contracts', 'readiness', 'effectivePaths'):
                data['handoff'][key]['R1-T1'] = copy.deepcopy(data['handoff'][key]['M1-T1'])
            data['handoff']['effectivePaths']['R1-T1'] = ['src/repair.ts']
            row = copy.deepcopy(data['runtime']['tasks']['M1-T2'])
            if repair_landed:
                row.update(LANDED, dispatchable=False)
            data['runtime']['tasks']['R1-T1'] = row
        return data

    def blocked(self, data):
        return 'BATCH_OPEN' in codes(compile_expression(data, "admission('M1-T2')"))

    def test_a_missing_wrap_up_reminds_and_does_not_block(self):
        data = self.payload()
        self.assertFalse(self.blocked(data))
        self.assertTrue(compile_expression(data, "admission('M1-T2').allowed"))
        self.assertTrue(compile_expression(data, 'wrapupNotice()'))

    def test_an_open_record_blocks_only_while_a_top_severity_repair_is_unlanded(self):
        cases = [(dict(verdict='open'), False),
                 (dict(verdict='open', severity='S2'), False),
                 (dict(verdict='open', severity='S1'), True),
                 (dict(verdict='open', severity='S1', repair_landed=True), False),
                 (dict(verdict='open', severity='S1', wrapupGateSkipRecords={'1': 'first'}), False),
                 (dict(verdict='open', severity='S1', wrapupGateSkipRecords={'1': 'another'}), True),
                 (dict(verdict='fixed', severity='S1'), False),
                 (dict(verdict='clean'), False)]
        for options, expected in cases:
            with self.subTest(**options):
                self.assertEqual(self.blocked(self.payload(**options)), expected)

    def test_strict_keeps_the_old_rule_and_false_turns_the_gate_off(self):
        self.assertTrue(self.blocked(self.payload(wrapupGate='strict')))
        self.assertTrue(self.blocked(self.payload(verdict='open', wrapupGate='strict')))
        self.assertFalse(self.blocked(self.payload(verdict='clean', wrapupGate='strict')))
        self.assertFalse(self.blocked(self.payload(verdict='open', severity='S1', wrapupGate=False)))

    def test_a_record_with_an_unknown_verdict_blocks_in_every_grade(self):
        for setting in (True, 'strict'):
            with self.subTest(setting=setting):
                self.assertTrue(self.blocked(self.payload(verdict='unknown', wrapupGate=setting)))

    def test_the_length_budget_warns_before_it_fails(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            budget(self, 'batch', LIMITS['batch'], None)
            budget(self, 'batch', int(LIMITS['batch'] * 1.1), None)
            self.assertEqual(len(caught), 0)
            budget(self, 'batch', int(LIMITS['batch'] * 1.2), None)
            self.assertEqual(len(caught), 1)
        with self.assertRaises(AssertionError):
            budget(self, 'batch', LIMITS['batch'] * 2 + 1, None)


class DensityWaiverTests(unittest.TestCase):
    """A density line can be waived for a page with a reason; it is still measured and reported."""

    def verdicts(self, cases):
        script = r"""
const p = require(%s), cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const c = p.contract({density: 8});
const base = {growth: [], emptyTracks: [], gapOffenders: [], padOffenders: [], sparseBlocks: [], contentFound: true,
              avail: {width: 1648}, interiorBand: {px: 0}, fill: 0.95, leftGap: 16, rightGap: 16, overflowX: 0};
console.log(JSON.stringify(cases.map(x => p.verdict(Object.assign({}, base, x.m), 'work', c, false, x.waive))));
""" % json.dumps(str(PROBE))
        done = subprocess.run(['node', '-e', script], input=json.dumps(cases), capture_output=True, text=True, encoding='utf-8', timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_waived_line_is_reported_and_does_not_fail_the_page(self):
        if not shutil.which('node'):
            self.skipTest('needs node')
        plain, waived, other, overflow = self.verdicts([
            {'m': {'fill': 0.5}}, {'m': {'fill': 0.5}, 'waive': ['D2']}, {'m': {'fill': 0.5}, 'waive': ['D3']},
            {'m': {'fill': 0.5, 'overflowX': 40}, 'waive': ['D2', 'overflow']}])
        self.assertEqual((plain['D2'], plain['pass'], plain['waived']), ('fail', False, []))
        self.assertEqual((waived['D2'], waived['pass'], waived['waived']), ('waived', True, ['D2']))
        # 豁免别的底线不影响这一条；横向溢出不能豁免。
        self.assertEqual((other['D2'], other['pass'], other['waived']), ('fail', False, []))
        self.assertEqual((overflow['D2'], overflow['overflow'], overflow['pass']), ('waived', 'fail', False))

    def test_the_breakpoint_line_does_not_apply_without_utility_classes(self):
        if not shutil.which('node'):
            self.skipTest('needs node')
        growth = [{'path': 'main', 'cls': 'lg:p-8', 'from': 16, 'to': 32}]
        none, some, grown = self.verdicts([{'m': {'spacingClasses': 0}}, {'m': {'spacingClasses': 7}}, {'m': {'spacingClasses': 7, 'growth': growth}}])
        self.assertEqual((none['D1'], some['D1'], grown['D1']), ('n/a', 'pass', 'fail'))
        self.assertTrue(none['pass'])

    def test_a_waiver_without_a_reason_or_for_an_unknown_line_is_refused(self):
        if not shutil.which('node'):
            self.skipTest('needs node')
        for arguments in (['--waive', 'D2'], ['--waive', 'D9', '--reason', '图表页'], ['--waive', 'overflow', '--reason', '图表页']):
            done = subprocess.run(['node', str(PROBE), 'http://127.0.0.1:9/', '--type', 'work'] + arguments, capture_output=True, text=True, encoding='utf-8', timeout=60)
            with self.subTest(arguments=arguments):
                self.assertEqual(done.returncode, 2)
                self.assertIn('--reason', done.stderr)


def render_snapshot():
    """The four kinds of prompt on the in-memory fixture, with two cited blocks."""
    data = cited()
    prompts = [('implementation', compiled(data, "compileTask(DT.tasks[0],'impl')")),
               ('review', compiled(in_state(data, status='review'), "compileTask(DT.tasks[0],'review')")),
               ('bug', compiled(in_state(data, status='review'), "compileTask(DT.tasks[0],'bug')")),
               ('batch', compiled(in_state(data, **LANDED), 'compileBatch(0)'))]
    return ''.join('===== %s =====\n%s\n' % (name, text.rstrip('\n')) for name, text in prompts)


class PromptSnapshotTests(unittest.TestCase):
    """Wording is recorded, not asserted line by line: a change shows as a diff and is accepted with one command."""

    def test_prompts_match_the_recorded_text(self):
        if not SNAPSHOT.is_file():
            self.skipTest('the snapshot ships with the skill source, not with installed tools')
        current = render_snapshot()
        if os.environ.get('UPDATE_SNAPSHOTS') == '1':
            SNAPSHOT.write_bytes(current.encode('utf-8'))
            return
        recorded = SNAPSHOT.read_bytes().decode('utf-8').replace('\r\n', '\n')
        if recorded != current:
            diff = list(difflib.unified_diff(recorded.split('\n'), current.split('\n'), 'recorded', 'current', lineterm='', n=1))
            self.fail('提示词的文字与 prompt_snapshot.txt 不同。有意改动时执行 UPDATE_SNAPSHOTS=1 python -m unittest '
                      'test_release_3_0.PromptSnapshotTests（在 tests 目录下）重写快照，并在评审里核对差异：\n' + '\n'.join(diff[:80]))


if __name__ == '__main__':
    unittest.main()
