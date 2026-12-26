#!/usr/bin/env python3
"""2.3.0：提示词只引用章节，正文由第一步的命令读取；规则来源、技能位置和文档根各写一次（文档根是 DOCS="…"，命令写 $DOCS）。

长度变短不能靠丢内容换来。这里分四组：长度上限；引用、读取步骤和 CONTEXT 证据；规则、技能、命令参数和证据字段
逐项仍在；提示词里的读取命令照原样执行。
"""
import contextlib
import copy
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import warnings

SCRIPTS = Path(__file__).resolve().parents[1]
if (SCRIPTS / 'scripts').is_dir():
    SCRIPTS /= 'scripts'
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_docs
import handoff_contract as hc
import maintain_docs
import read_context
import workflow_state
from test_maintenance import fixture, update_definitions
from test_prompt_commands import ENVIRONMENT, command_shell, docs_assignment, git, quiet, run_as_written
from test_workflow_prompts import fixture as prompt_fixture, run as compile_expression

# 字符数上限。实施、审查、查 bug 的数字取自 12 个任务的试运行项目压缩后的中位数再留约一成余量；
# 批次收口的数字只对标准夹具这样的小批次成立（规则和各任务的事实按红线留在提示词里，批次越大越长）。
LIMITS = {'implementation': 9000, 'review': 10000, 'bug': 6500, 'batch': 5000}
CONTRACT = '3f9a2c1d5e6f' + '0' * 52
SECTION_VERSION = 'ab' * 32
MARKER = '只在章节正文里出现的一句话'
READ = 'node "$DOCS/_run/run.js" read_context.py "$DOCS" --task '
ENTRY = 'node "$DOCS/_run/run.js" maintain_docs.py "$DOCS" '


def section(text):
    """prompt -> {section name: body}"""
    parts = re.split(r'^## (.+)$', text, flags=re.M)
    return {parts[index]: parts[index + 1].strip('\n') for index in range(1, len(parts), 2)}


def compiled(data, expression):
    result = compile_expression(data, expression)
    if result['status'] != 'ready':
        raise AssertionError(json.dumps(result['diagnostics'], ensure_ascii=False))
    return result['text']


def cited(content='## 错误协议\n' + MARKER):
    """The in-memory order fixture with two cited blocks and a contract hash shaped like a real one."""
    data = prompt_fixture()
    contract = data['handoff']['contracts']['M1-T1']
    contract['hash'] = CONTRACT
    contract['context']['sectionRefs'] = [
        dict(path='02-设计/10-接口约定.md', block='错误协议', version=SECTION_VERSION, content=content),
        dict(path='02-设计/09-数据模型.md', block='订单', version='v7', content='## 订单\n' + MARKER)]
    return data


def in_state(data, **state):
    data = copy.deepcopy(data)
    data['runtime']['tasks']['M1-T1'].update(state)
    return data


LANDED = dict(status='done', githubState='MERGED', mergeCommit='b' * 40, reviewHead='c' * 40, githubHead='a' * 40)
# (模式, 运行状态, 编译表达式, 这个模式写不写任务笔记)
MODES = [('首次实施', {}, "compileTask(DT.tasks[0],'impl')", 'writes'),
         ('原任务续做', dict(status='doing'), "compileTask(DT.tasks[0],'resume')", 'writes'),
         ('首次代码审查', dict(status='review'), "compileTask(DT.tasks[0],'review')", 'reviews'),
         ('返工复核', dict(status='review', reviewRound=1), "compileTask(DT.tasks[0],'review')", 'reviews'),
         ('查bug', dict(status='review'), "compileTask(DT.tasks[0],'bug')", 'writes'),
         ('契约预审', {}, "compileTask(DT.tasks[0],'review')", 'reads'),
         ('已落地审计', LANDED, "compileTask(DT.tasks[0],'review')", 'reads'),
         ('已落地复验', LANDED, "(MAINT.needsReview.push('M1-T1'),compileTask(DT.tasks[0],'review'))", 'reviews'),
         ('查bug', LANDED, "compileTask(DT.tasks[0],'bug')", 'reads')]


class CitationTests(unittest.TestCase):
    """Section text is cited, read by the first action, and recorded as evidence."""

    def every_mode(self, data):
        for mode, state, expression, kind in MODES:
            result = compile_expression(in_state(data, **state), expression)
            self.assertEqual(result['status'], 'ready', (mode, result['diagnostics']))
            self.assertEqual(result['mode'], mode)
            yield mode, kind, result['text']

    def test_every_mode_cites_the_blocks_and_reads_them_first(self):
        for mode, kind, text in self.every_mode(cited()):
            parts = section(text)
            with self.subTest(mode=mode, kind=kind):
                self.assertNotIn(MARKER, text)
                self.assertIn('引用 02-设计/10-接口约定.md # 错误协议 @ abababab\n', parts['必须满足'] + '\n')
                self.assertIn('引用 02-设计/09-数据模型.md # 订单 @ v7', parts['必须满足'])
                self.assertNotIn(SECTION_VERSION, text)
                first = parts['本轮动作'].split('\n')[0]
                self.assertTrue(first.startswith('第1步（先于其余动作）：执行 ' + READ + 'M1-T1@3f9a2c1d5e6f；输出分页，'), first)
                self.assertIn('命令报错时停止', first)
                evidence = [line for line in parts['完成证据'].split('\n') if line.startswith('CONTEXT：')]
                self.assertEqual(len(evidence), 1, parts['完成证据'])
                self.assertIn('第1步末页的清单（路径 # 区块 @ 版本）', evidence[0])
                self.assertEqual('原样写入verification区块' in evidence[0], mode in ('首次实施', '原任务续做'))
                self.assertEqual('核verification区块里实施方记录的CONTEXT' in evidence[0], kind == 'reviews')

    def test_prompt_length_does_not_depend_on_the_cited_text(self):
        short = {mode + kind: len(text) for mode, kind, text in self.every_mode(cited('## 错误协议\n短'))}
        long = {mode + kind: len(text) for mode, kind, text in self.every_mode(cited('## 错误协议\n' + '很长的正文。' * 4000))}
        self.assertEqual(short, long)
        batch = [len(compiled(in_state(cited(content), **LANDED), 'compileBatch(0)')) for content in ('短', '很长的正文。' * 4000)]
        self.assertEqual(batch[0], batch[1])

    def test_a_task_without_citations_has_no_read_step_and_no_context_evidence(self):
        for mode, state, expression, _ in MODES:
            text = compiled(in_state(prompt_fixture(), **state), expression)
            with self.subTest(mode=mode):
                self.assertNotIn('第1步', text)
                self.assertNotIn('read_context.py "$DOCS" --task', text)
                self.assertNotIn('CONTEXT：', text)
                self.assertNotIn('引用区块', text)
        text = compiled(in_state(prompt_fixture(), **LANDED), 'compileBatch(0)')
        self.assertNotIn('第1步', text)
        self.assertNotIn('CONTEXT：', text)

    def test_batch_lists_each_block_once_with_its_tasks_and_reads_only_citing_tasks(self):
        data = cited()
        for name, refs in (('M1-T2', data['handoff']['contracts']['M1-T1']['context']['sectionRefs'][:1]), ('M1-T3', [])):
            task = copy.deepcopy(data['data']['tasks'][0])
            task['id'] = name
            data['data']['tasks'].append(task)
            contract = copy.deepcopy(data['handoff']['contracts']['M1-T1'])
            contract['hash'] = name[-1] * 64
            contract['context']['sectionRefs'] = copy.deepcopy(refs)
            data['handoff']['contracts'][name] = contract
            data['handoff']['readiness'][name] = {'ready': True, 'blockers': []}
            data['handoff']['effectivePaths'][name] = ['src/' + name + '.ts']
            data['runtime']['tasks'][name] = copy.deepcopy(data['runtime']['tasks']['M1-T1'])
        for row in data['runtime']['tasks'].values():
            row.update(LANDED)
        parts = section(compiled(data, 'compileBatch(0)'))
        self.assertNotIn(MARKER, parts['必须满足'])
        self.assertIn('引用 02-设计/10-接口约定.md # 错误协议 @ abababab（适用任务 M1-T1、M1-T2）', parts['必须满足'])
        self.assertIn('引用 02-设计/09-数据模型.md # 订单 @ v7（适用任务 M1-T1）', parts['必须满足'])
        self.assertEqual(parts['必须满足'].count('# 错误协议 @'), 1)
        first = parts['本轮动作'].split('\n')[0]
        self.assertTrue(first.startswith('第1步（先于其余动作）：执行 ' + READ + 'M1-T1@3f9a2c1d5e6f M1-T2@222222222222；输出分页，'), first)
        self.assertIn('CONTEXT：第1步末页的清单（路径 # 区块 @ 版本）。', parts['完成证据'])
        self.assertIn('工作根：D:/fixture/orders；文档根：DOCS="docs/orders"（下列命令和路径里的$DOCS指它', parts['本轮任务'])
        # 每个任务自己的事实仍然逐条带任务前缀，规则正文仍在。
        for name in ('M1-T1', 'M1-T2', 'M1-T3'):
            self.assertIn(name + ' | 验收：返回真实订单与明确的不存在错误', parts['必须满足'])
        self.assertIn('共享规则 errors@v1，适用任务 M1-T1、M1-T2、M1-T3：错误码采用ORDER_MISSING', parts['必须满足'])


class RetainedContentTests(unittest.TestCase):
    """What must not be traded for length: rule text, skill duties, every command parameter, every evidence field."""

    def test_rule_text_stays_and_its_source_is_reached_by_one_command(self):
        data = prompt_fixture()
        rule = data['handoff']['contracts']['M1-T1']['context']['rules'][0]
        rule['source']['version'] = 'cd' * 32
        for mode, state, expression, _ in MODES:
            text = compiled(in_state(data, **state), expression)
            with self.subTest(mode=mode):
                if mode == '查bug':
                    self.assertIn('errors@cdcdcdcd', text)
                    if state != LANDED:
                        self.assertIn('规则 errors@cdcdcdcd：错误码采用ORDER_MISSING\n', compile_expression(in_state(data, **state), "laterText(DT.tasks[0],'fix')"))
                else:
                    self.assertIn('规则 errors@cdcdcdcd：错误码采用ORDER_MISSING\n', text)
                    self.assertEqual(text.count(ENTRY + 'source-version --rule <规则ID>'), 1)
                self.assertNotIn('cd' * 32, text)
                self.assertNotIn('01-约束/06-架构.md', text)
        text = compiled(in_state(data, **LANDED), 'compileBatch(0)')
        self.assertIn('共享规则 errors@cdcdcdcd，适用任务 M1-T1：错误码采用ORDER_MISSING\n', text)
        self.assertEqual(text.count('source-version --rule <规则ID>'), 1)

    def test_a_prompt_without_rules_does_not_explain_rule_sources(self):
        data = prompt_fixture()
        context = data['handoff']['contracts']['M1-T1']['context']
        context['rules'], context['definition']['ruleIds'] = [], []
        self.assertNotIn('source-version', compiled(data, "compileTask(DT.tasks[0],'impl')"))

    def test_skill_duties_stay_while_the_shared_root_and_check_are_written_once(self):
        shared_check = prompt_fixture()['skillCatalog'][0]['dependencyCheck']
        for mode, state, expression, _ in MODES:
            result = compile_expression(in_state(prompt_fixture(), **state), expression)
            body = section(result['text'])['必须调用']
            enabled = [skill for skill in result['skills'] if skill['status'] == 'enabled']
            with self.subTest(mode=mode):
                self.assertGreaterEqual(len(enabled), 2)
                self.assertEqual(body.count('D:/fixture/skills'), 1)
                self.assertIn('D:/fixture/skills', body.split('\n')[0])
                self.assertEqual(body.count(shared_check), 1)
                # 每张卡都说明什么时候才读全文；开工时不要求读任何技能的全文。
                self.assertEqual(body.count('；读全文：'), len(enabled))
                for skill in enabled:
                    self.assertIn('\n' + skill['name'] + '@fixture-v1\n', body)
                    for field in ('when', 'input', 'actions', 'forbidden', 'evidence'):
                        self.assertIn(skill[field], body, (skill['name'], field))

    def test_a_skill_outside_the_shared_root_or_with_its_own_check_says_so(self):
        data = prompt_fixture()
        data['skillAvailability']['gh-stack']['path'] = 'E:/elsewhere/gh-stack/SKILL.md'
        data['skillAvailability']['typesafe-ai']['version'] = 'ef' * 32
        data['pres']['handoff']['taskSkills'] = {'M1-T1': [dict(name='diagram-generator', roles=['impl'], when='复核流程', why='画流程', input='流程',
                                                               actions='核验', forbidden='不写代码', evidence='图', dependencyCheck='核读取')]}
        data['skillAvailability']['diagram-generator'] = {'status': 'available', 'path': 'D:/fixture/skills/diagram-generator/SKILL.md', 'version': 'fixture-v1'}
        body = section(compiled(data, "compileTask(DT.tasks[0],'impl')"))['必须调用']
        self.assertIn('\ngh-stack@fixture-v1〔E:/elsewhere/gh-stack/SKILL.md〕\n', body)
        self.assertIn('\ntypesafe-ai@efefefef\n', body)
        self.assertNotIn('ef' * 32, body)
        own = [line for line in body.split('\n') if line.startswith('触发/时机：画流程')]
        self.assertEqual(len(own), 1, body)
        self.assertIn('证据：图', own[0])
        self.assertIn('；依赖检查：核读取', own[0])
        self.assertIn('\ndiagram-generator@fixture-v1\n', body)

    def test_one_enabled_skill_keeps_its_own_location_and_check(self):
        data = prompt_fixture()
        data['skillCatalog'] = [skill for skill in data['skillCatalog'] if skill['name'] == 'gh-stack']
        body = section(compiled(data, "compileTask(DT.tasks[0],'impl')"))['必须调用']
        self.assertIn('\ngh-stack@fixture-v1〔D:/fixture/skills/gh-stack/SKILL.md〕\n', '\n' + body)
        self.assertIn('；依赖检查：' + data['skillCatalog'][0]['dependencyCheck'], body)

    def test_commands_keep_every_parameter_and_name_the_documentation_root_once(self):
        entry = ENTRY
        ask = ('node "$DOCS/_run/run.js" typesafe_ask.py --log "$DOCS/_run/judgments.jsonl" --label M1-T1 run adjudicate '
               '--state "$DOCS/_run/control-inputs/M1-T1.judgment-state.json"')
        capture = entry + 'capture-head --task M1-T1 --transaction "cap-M1-T1-$(git rev-parse --short=12 HEAD)"'
        note = ('node "$DOCS/_run/run.js" read_context.py "$DOCS/图谱/任务/M1-T1.md" --version fixture-note --blocks code notes verification')
        review_cmd = entry + 'record-review --task M1-T1 --verdict <pass|rework|doc-issue>'
        expected = {
            '首次实施': [capture, 'execution-check --task M1-T1 --action submit', 'cap-pushed-M1-T1-', ask, '仅回填 $DOCS/图谱/任务/M1-T1.md 的 code、notes、verification区块'],
            '原任务续做': [capture, 'execution-check --task M1-T1 --action submit', ask, note],
            '首次代码审查': [capture, ask, note, review_cmd, entry + 'next --task M1-T1 --after review'],
            '返工复核': [review_cmd, entry + 'next --task M1-T1 --after review'],
            '契约预审': [entry + 'export-evidence --task M1-T1', entry + 'verify --task M1-T1 --evidence "<打印出的模板路径>"'],
            '已落地复验': [review_cmd,
                      entry + 'confirm-revalidation --task M1-T1 --record M1-T1-review-round-1 --transaction M1-T1-review-round-1-confirm'],
        }
        later_expected = {
            '首次代码审查': ['execution-check --action merge', '--through <PR号>', 'gh stack sync',
                       entry + 'archive-control --task M1-T1 --destination "D:/fixture/orders/docs" --transaction "archive-M1-T1-$(git rev-parse --short=12 HEAD)"'],
            '返工复核': ['execution-check --action merge', '--through <PR号>', 'gh stack sync'],
        }
        seen = set()
        for mode, state, expression, kind in MODES:
            text = compiled(in_state(cited(), **state), expression)
            for command in expected.get(mode, []) if kind != 'reads' or mode == '契约预审' else []:
                self.assertIn(command, text, mode)
            if mode in later_expected:
                merging = compile_expression(in_state(cited(), **state), "laterText(DT.tasks[0],'review')")
                for command in later_expected[mode]:
                    self.assertIn(command, text + '\n' + merging, mode)
            seen.add(mode)
            # 文档根在“本轮任务”里赋值一次；写任务的模式是任务工作树里的文档根，只读模式是主检出的。此外命令里不再出现它的绝对路径。
            docs = 'docs/orders' if kind == 'reads' or mode == '已落地复验' else 'D:/fixture/orders-M1-T1/docs'
            self.assertIn('；文档根：DOCS="' + docs + '"（下列命令和路径里的$DOCS指它；shell不保留变量时，每次执行前先写这句赋值）', section(text)['本轮任务'])
            self.assertEqual(text.count('DOCS="'), 1)
            self.assertEqual(text.count('D:/fixture/orders-M1-T1/docs'), 1 if docs.startswith('D:') else 0)
            self.assertEqual('；契约来源：docs/orders' in section(text)['本轮任务'], docs.startswith('D:'))
            self.assertNotIn('node "D:', text)
            self.assertNotIn('node "docs', text)
        self.assertTrue(set(expected) <= seen)
        batch = compiled(in_state(cited(), **LANDED), 'compileBatch(0)')
        self.assertIn('node "$DOCS/_run/run.js" build_docs.py "$DOCS" --batches', batch)
        self.assertIn('将本轮结果写入 $DOCS/_run/batches/batch-1-round-1.md；id=batch-1-round-1，round=1，batch=1', batch)
        self.assertEqual(batch.count('DOCS="'), 1)

    def test_evidence_fields_of_every_mode_stay(self):
        common = ['逐项记录验收、边界、注册点与实际入口证据；代码位置使用文件:行号。', 'CHECKS：实际命令、核验head、退出码及pass/fail/blocked',
                  'SKILLS：', 'DECISION：', 'NEXT：依据真实结果给下一状态和未完成条目。']
        review = ['CODE_REVIEW：执行 ' + ENTRY + 'record-review --task M1-T1 --verdict <pass|rework|doc-issue>',
                  'recordId（本轮 M1-T1-review-round-', '、contractHash、head和round由工具按当前绑定填写',
                  '判准使用pass/rework/doc-issue；返工按REVIEW-ROUND及完整rework围栏交付。']
        own = {'writes': ['CODE / NOTES / VERIFICATION：授权回填位置、提交hash、实际PR状态（uncreated/PR_OPEN/waiting_merge/MERGED/CLOSED_UNMERGED）。'],
               'reviews': review}
        for mode, state, expression, kind in MODES:
            body = section(compiled(in_state(cited(), **state), expression))['完成证据']
            with self.subTest(mode=mode, kind=kind):
                expected_rows = common + (['FINDINGS：'] if mode == '查bug' and kind == 'writes' else own.get(kind, []))
                for line in expected_rows:
                    self.assertIn(line, body)
                if mode in ('首次实施', '原任务续做'):
                    self.assertIn('finish --task M1-T1', body)
                if mode == '首次代码审查':
                    self.assertIn('M1-T1-review-round-1', body)
                if mode == '返工复核':
                    self.assertIn('M1-T1-review-round-2', body)
                if mode == '已落地复验':
                    self.assertIn('githubHead（' + 'a' * 40 + '）与mergeCommit（' + 'b' * 40 + '）由工具填写', body)
                if mode == '契约预审':
                    self.assertIn('TASK_CONTRACT：pending/pass/revise', body)
                if kind == 'reads' and mode != '契约预审':
                    self.assertIn('AUDIT：pass/rework/doc-issue，已核验mergeCommit、任务与证据位置', body)
        batch = section(compiled(in_state(cited(), **LANDED), 'compileBatch(0)'))
        self.assertIn('BATCH_SUMMARY / TESTS / BUGS / FIXED / NOT_FIXED / TASKS / SUSPECT / RECORD / NEXT', batch['完成证据'])
        for field in ('stable-key、title、module、source-tasks、depends-on、input、output、acceptance、edges、paths、estimate、severity、jev、capabilities、stage、rule-ids',
                      'verdict仅open/clean/fixed；tests仅pass/fail/skipped', 'required_checks填写本轮必需检查项数组'):
            self.assertIn(field, batch['本轮动作'])

    def test_task_facts_stay_in_every_mode(self):
        for mode, state, expression, _ in MODES:
            body = section(compiled(in_state(cited(), **state), expression))['必须满足']
            with self.subTest(mode=mode):
                facts = ['验收：返回真实订单与明确的不存在错误', '允许路径：src/orders.ts', '阶段：integration',
                         'E-01 订单不存在；触发：未知ID；期望：返回404', '接口：GET /orders/:id；参数："id"；响应："Order"；权限："signed-in"',
                         '注册点 backendRoutes：["src/routes.ts"]；证据：真实路由可请求并返回业务数据']
                if mode in ('首次实施', '原任务续做', '契约预审'):
                    facts.append('输入：订单ID')
                if mode != '查bug':
                    facts.append('产出：订单查询结果')
                for fact in facts:
                    self.assertIn(fact, body)

    def test_a_documentation_root_that_is_the_work_root_is_named_the_same_way(self):
        data = cited()
        data['docsRelative'] = '.'
        text = compiled(data, "compileTask(DT.tasks[0],'impl')")
        self.assertIn('工作根：D:/fixture/orders-M1-T1；文档根：DOCS="D:/fixture/orders-M1-T1"（', text)
        self.assertIn(READ + 'M1-T1@3f9a2c1d5e6f；输出分页，', text)
        self.assertIn(ENTRY + 'capture-head --task M1-T1 ', text)


def trial_scale():
    """One task at the scale of the 12-task trial project: its median count and size of rules, boundaries, paths and citations."""
    data = cited()
    task = data['data']['tasks'][0]
    task.update(input='上游任务的输入原语；共用约定和注册表；初始表；创建与列表契约', output='带标签创建链路、关联 SQL、标签集合幂等比对及 HTTP 回归',
                accept='；'.join('%d) 从入口可达并在真实服务上验证第 %d 条验收：成功路径、失败路径与持久化结果各有可复现证据（E-%02d）' % (n, n, n) for n in range(1, 5)),
                edges=['E-%02d' % n for n in range(1, 9)], deps=[])
    data['data']['edges'] = [dict(id='E-%02d' % n, scene='边界场景 %d' % n, trigger='触发条件：重复、缺失、越界或并发写入', expect='期望：整体拒绝并保持原状态，返回稳定错误码', module='M1')
                             for n in range(1, 9)]
    data['handoff']['effectivePaths']['M1-T1'] = ['src/module-%d/' % n for n in range(1, 9)]
    context = data['handoff']['contracts']['M1-T1']['context']
    context['rules'] = [dict(id='arch-rule-%02d' % n, roles=['impl', 'review', 'resume', 'bug', 'batch'], action='validate',
                             text=('第 %d 条架构规则：' % n) + '职责只放在声明的模块内，跨层调用按既定方向进行；禁止绕过声明入口、重复定义含义或引入未裁定的依赖。' * 3,
                             source={'path': '02-设计/06-系统架构与模块划分.md', 'block': '规则 %d' % n, 'version': ('%02x' % n) * 32}) for n in range(1, 15)]
    context['definition']['ruleIds'] = [rule['id'] for rule in context['rules']]
    context['sectionRefs'] = [dict(path='02-设计/%02d-章节.md' % n, block='章节 %d' % n, version=('%02x' % (n + 32)) * 32, content='## 章节\n' + '章节正文。' * 2000)
                              for n in range(6, 10)]
    context['wiring'] = {'backendRoutes': ['src/web.ts'], 'container': ['src/app.ts']}
    return data


def budget(case, kind, size, detail):
    """A ceiling is a reminder first: more than a tenth over it warns, more than twice the ceiling fails."""
    limit = LIMITS[kind]
    case.assertLessEqual(size, 2 * limit, detail)
    if size > limit * 1.1:
        warnings.warn('PROMPT_BUDGET_EXCEEDED %s: %d characters, ceiling %d' % (kind, size, limit))


class PromptLengthTests(unittest.TestCase):
    """Ceilings on the four kinds of prompt, so that later changes cannot quietly grow them back."""

    def test_a_task_of_trial_project_scale_stays_under_the_ceilings(self):
        data = trial_scale()
        sizes = {'implementation': len(compiled(data, "compileTask(DT.tasks[0],'impl')")),
                 'review': len(compiled(in_state(data, status='review'), "compileTask(DT.tasks[0],'review')")),
                 'bug': len(compiled(in_state(data, status='review'), "compileTask(DT.tasks[0],'bug')"))}
        for kind, size in sizes.items():
            budget(self, kind, size, sizes)
            # 夹具确实有试运行项目的规模：离上限不到四成，上限才拦得住回弹。
            self.assertGreater(size, LIMITS[kind] * 0.6, sizes)

    def test_the_standard_fixture_stays_under_the_ceilings(self):
        if not shutil.which('node'):
            self.skipTest('needs node')
        with tempfile.TemporaryDirectory(prefix='prompt-length-') as temp:
            project = Path(temp).resolve() / 'proj'
            project.mkdir()
            docs = fixture(project)
            quiet(maintain_docs.build, docs)
            payload = json.loads(build_docs.js_payload((docs / 'docs-data.js').read_text(encoding='utf-8'), 'window.DOCS = '))
        # 本机路径换成固定值，长度在每台机器上相同。
        handoff = payload['pres']['handoff']
        handoff.update(projectRoot='D:/work/regression', docsPath='D:/work/regression/' + payload['docsRelative'], wrapupGate=False)
        for name, entry in payload['skillAvailability'].items():
            entry['path'] = 'D:/skills/' + name + '/SKILL.md'
        tasks = [task['id'] for task in payload['data']['tasks']]
        self.assertEqual(tasks, ['M1-T1', 'M1-T2', 'M1-T3'])

        def state(current, status, github):
            rows = {}
            for task in tasks:
                binding = {'taskId': task, 'repository': 'owner/regression', 'worktree': 'D:/work/regression-' + task.lower(), 'mainWorktree': 'D:/work/regression',
                           'branch': 'task/' + task, 'baseBranch': 'main', 'setupState': 'ready', 'head': 'a' * 40}
                rows[task] = dict(LANDED, dispatchable=False, binding=binding, reviewRound=0)
            if current:
                rows[current].update(status=status, githubState=github, dispatchable=status == 'todo')
            data = copy.deepcopy(payload)
            data['runtime'] = {'schemaVersion': 2, 'status': 'current', 'sourceVersion': payload['runtime'].get('sourceVersion'), 'tasks': rows}
            data['contextFiles'] = {'图谱/任务/' + task + '.md': {'path': '图谱/任务/' + task + '.md', 'version': 'f' * 64} for task in tasks}
            return data

        sizes = {}
        for task in tasks:
            pick = "taskById('" + task + "')"
            sizes[task] = {'implementation': len(compiled(state(task, 'todo', 'uncreated'), 'compileTask(' + pick + ",'impl')")),
                           'review': len(compiled(state(task, 'review', 'PR_OPEN'), 'compileTask(' + pick + ",'review')")),
                           'bug': len(compiled(state(task, 'review', 'PR_OPEN'), 'compileTask(' + pick + ",'bug')"))}
        sizes['batch'] = {'batch': len(compiled(state(None, None, None), 'compileBatch(0)'))}
        for subject, row in sizes.items():
            for kind, size in row.items():
                budget(self, kind, size, (subject, sizes))

    def test_loaded_frontend_dependent_page_stays_strictly_within_hard_ceilings(self):
        data = trial_scale()
        base_refs = ['src/ui/base-%02d.tsx:12 — 前端基座组件与工作台布局容器注册点说明 %02d' % (i, i) for i in range(1, 41)]
        base_task = {
            'id': 'M1-T0',
            'title': '前端设计基座与通用工作台骨架',
            'module': 'M1',
            'deps': [],
            'input': '设计规范与皮肤 Token',
            'output': '全局 CSS 变量与 12 个基础组件',
            'accept': '基座组件与四视口骨架通过密度探针',
            'edges': ['E-01'],
            'est': 1,
            'codeRefs': base_refs,
        }
        data['data']['tasks'].insert(0, base_task)
        target = data['data']['tasks'][1]
        target['deps'] = ['M1-T0']

        base_contract = copy.deepcopy(data['handoff']['contracts']['M1-T1'])
        base_contract['hash'] = '0' * 64
        base_contract['context']['capabilities'] = ['frontend']
        base_contract['context']['definition']['capabilities'] = ['frontend']
        data['handoff']['contracts']['M1-T0'] = base_contract
        data['handoff']['readiness']['M1-T0'] = {'ready': True, 'blockers': []}
        data['handoff']['effectivePaths']['M1-T0'] = ['src/ui/']
        data['runtime']['tasks']['M1-T0'] = dict(
            LANDED,
            dispatchable=False,
            binding={'head': '0' * 40, 'mainWorktree': 'D:/fixture/orders', 'branch': 'task/M1-T0', 'worktree': 'D:/fixture/orders-M1-T0', 'repo': 'orders'},
        )

        cx = data['handoff']['contracts']['M1-T1']['context']
        cx['capabilities'] = ['backend', 'frontend']
        cx['definition']['capabilities'] = ['backend', 'frontend']
        cx['definition']['requires'] = [{'task': 'M1-T0', 'capability': 'ui-foundation'}]
        page_decl = {'id': 'page-workbench', 'ownerTask': 'M1-T1', 'entryType': 'menu', 'route': '/workbench'}
        cx['pages'] = [page_decl]
        cx['definition']['pages'] = ['page-workbench']
        cx['wiring']['frontendRoutes'] = ['src/routes/workbench.tsx']

        data['pres']['handoff']['wrapupGate'] = False
        data['pres']['handoff']['design'] = {
            'register': 'product',
            'style': 'neo-brutalist',
            'foundationTask': 'M1-T0',
            'spacing': 'DENSITY 8 -> 页边距 16 · 块间距 12 · 卡片内边距 14',
        }
        data['contextFiles']['_run/stylekit-spec.json'] = {
            'path': 'D:/fixture/orders-M1-T1/docs/_run/stylekit-spec.json',
            'version': 'ef' * 32,
        }
        data['styleLedger'] = {
            'schemaVersion': 2,
            'foundationTask': 'M1-T0',
            'tokensCount': 24,
            'card': (':root { --sk-bg: #0b0f14; --sk-ink: #e5e7eb; --sk-accent: #ff4d00; --sk-border: 2px solid #111; } ' * 15).strip(),
            'components': [
                {
                    'name': 'WorkbenchComp%02d' % i,
                    'path': 'src/ui/WorkbenchComp%02d.tsx' % i,
                    'states': ['default', 'hover', 'active', 'disabled'],
                    'slots': ['header', 'body', 'actions'],
                }
                for i in range(1, 13)
            ],
            'styleTerms': [
                {'term': 'VisualTerm%02d' % i, 'definition': '高密度工作台模块化分区与主次视觉层级约束说明第 %02d 条' % i}
                for i in range(1, 9)
            ],
            'layoutBlueprints': {
                'page-workbench': {
                    'archetype': 'workbench-split',
                    'primaryFocus': '实时行情流监控矩阵与任务队列主工作面',
                    'zones': {
                        'topbar': '1440/1024/390: 全局过滤与健康摘要条',
                        'matrix': '1440: 左侧 70% 实时主表；1024: 主表优先；390: 单列卡片流',
                        'inspector': '1440: 右侧 30% 详情抽屉；1024/390: 折叠详情抽屉',
                    },
                    'metricOwnership': {
                        'topbar': ['activeStreams', 'dropRatePct'],
                        'matrix': ['symbol', 'lastTickMs', 'throughputPerSec'],
                        'inspector': ['reconnectAttempts', 'lastError'],
                    },
                    'surfaceTiers': {
                        'canvas': '#0b0f14 深色工作台底板',
                        'primary': '#111822 实时主表容器',
                        'auxiliary': '#161f2c 侧栏诊断与过滤条',
                    },
                }
            },
        }

        rework_state = {
            'reviewRecordId': 'M1-T1-review-round-1',
            'reviewVerdict': 'rework',
            'reviewRound': 1,
            'hasPriorRework': True,
            'reworkItems': [
                '第 %d 条返工要求：修复 src/module-%d/panel.tsx:%d 在 1024x768 视口下侧栏挤压主表及错误态回退缺失问题，补齐四视口密度探针回归证据。' % (k, k, k * 10)
                for k in range(1, 4)
            ],
            'reviewEvidence': [
                'src/module-1/panel.tsx:10 1024x768 视口主表列宽被挤压',
                'node _run/density_probe.js 退出码 1（D3 失败）',
                'src/module-2/panel.tsx:20 缺少 E-02 错误徽章回退',
            ],
        }

        impl_txt = compiled(data, "compileTask(taskById('M1-T1'),'impl')")
        resume_txt = compiled(in_state(data, status='doing', githubState='PR_OPEN', **rework_state), "compileTask(taskById('M1-T1'),'resume')")
        review_hosted_txt = compiled(
            in_state(data, status='review', githubState='PR_OPEN', **rework_state),
            "(globalThis.EXTRA={hosted:true},compileTask(taskById('M1-T1'),'review'))",
        )
        bug_txt = compiled(in_state(data, status='review', githubState='PR_OPEN'), "compileTask(taskById('M1-T1'),'bug')")

        self.assertEqual(impl_txt.count('src/ui/base-'), 16)
        self.assertIn('（另 24 处代码位置见 $DOCS/图谱/任务/M1-T0.md）', impl_txt)
        self.assertEqual(bug_txt.count('src/ui/base-'), 16)
        self.assertIn('```review-verdict', review_hosted_txt)

        hard_limits = [
            ('impl', impl_txt, 9000),
            ('resume', resume_txt, 9000),
            ('review(hosted)', review_hosted_txt, 10000),
            ('bug', bug_txt, 6500),
        ]
        for label, txt, limit in hard_limits:
            with self.subTest(role=label, chars=len(txt), limit=limit):
                self.assertLessEqual(len(txt), limit, '%s exceeded hard ceiling: %d > %d' % (label, len(txt), limit))


class ReadContextTests(unittest.TestCase):
    """The reader behind the first action, on the standard fixture."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='read-context-')
        self.addCleanup(self.temp.cleanup)
        self.docs = fixture(Path(self.temp.name).resolve())
        update_definitions(self.docs, {'M1-T1': {'sectionRefs': [{'section': 1, 'block': '概述与目标'}, {'section': 2, 'block': '非目标'}]},
                                       'M1-T2': {'sectionRefs': [{'section': 1, 'block': '概述与目标'}]}})
        self.contracts = maintain_docs.state(self.docs)[1]['contracts']

    def cli(self, *arguments):
        return subprocess.run([sys.executable, '-B', str(SCRIPTS / 'read_context.py'), str(self.docs), *arguments],
                              capture_output=True, env=ENVIRONMENT, timeout=300)

    def test_blocks_come_from_the_current_contract_each_once(self):
        result = read_context.task_blocks(self.docs, [('M1-T1', self.contracts['M1-T1']['hash'][:12]), ('M1-T2', None), ('M1-T3', None)])
        self.assertEqual([(block['path'], block['block'], block['tasks']) for block in result['blocks']],
                         [('00-概览/01-概述与目标.md', '概述与目标', ['M1-T1', 'M1-T2']), ('00-概览/02-非目标.md', '非目标', ['M1-T1'])])
        cited_versions = {reference['block']: reference['version'] for reference in self.contracts['M1-T1']['context']['sectionRefs']}
        for block in result['blocks']:
            self.assertEqual(block['version'], cited_versions[block['block']])
            self.assertEqual(block['version'], hc.digest(block['content']))
            self.assertTrue(block['content'].startswith('# ' + block['block']))
        self.assertEqual([task['taskId'] for task in result['tasks']], ['M1-T1', 'M1-T2', 'M1-T3'])

    def test_text_output_ends_with_the_list_in_the_prompt_notation(self):
        done = self.cli('--task', 'M1-T1@' + self.contracts['M1-T1']['hash'][:12])
        self.assertEqual(done.returncode, 0, done.stderr.decode('utf-8', 'replace'))
        text = done.stdout.decode('utf-8')                      # UTF-8 whatever the console code page
        versions = [read_context.short(reference['version']) for reference in self.contracts['M1-T1']['context']['sectionRefs']]
        self.assertIn('CONTEXT：2 个区块，第 1/1 页；M1-T1 契约 ' + self.contracts['M1-T1']['hash'][:12] + '\n===== 1/2 00-概览/01-概述与目标.md # 概述与目标 @ ' + versions[0] + ' =====\n# 概述与目标\n', text)
        self.assertTrue(text.endswith('===== 清单（原样记入完成证据的 CONTEXT）=====\n00-概览/01-概述与目标.md # 概述与目标 @ ' + versions[0]
                                      + '\n00-概览/02-非目标.md # 非目标 @ ' + versions[1] + '\n'), text[-300:])
        several = self.cli('--task', 'M1-T1', 'M1-T2').stdout.decode('utf-8')
        self.assertIn('00-概览/01-概述与目标.md # 概述与目标 @ ' + versions[0] + '（M1-T1、M1-T2）\n', several)
        whole = json.loads(self.cli('--task', 'M1-T1', '--json').stdout.decode('utf-8'))
        self.assertEqual([block['version'] for block in whole['blocks']],
                         [reference['version'] for reference in self.contracts['M1-T1']['context']['sectionRefs']])

    def test_long_text_comes_in_pages_that_no_harness_truncates(self):
        """各家 harness 会截断过长的命令输出，有的只留头尾：中间的规范丢了，末尾的清单却还在。所以正文分页，清单只在末页。"""
        source = hc.source_file(self.docs, 2)[0]
        rows = ['第 %03d 条：%s' % (number, '对输入逐项校验并返回可观察结果。' * (1 + number % 7)) for number in range(1, 401)]
        source.write_text('# 非目标\n\n' + '\n'.join(rows) + '\n\n```text\n' + '\n'.join('x' * (number % 9) for number in range(400)) + '\n```\n', encoding='utf-8')
        contract = maintain_docs.state(self.docs)[1]['contracts']['M1-T1']
        request = 'M1-T1@' + contract['hash'][:12]
        first = self.cli('--task', request).stdout.decode('utf-8')
        total = int(re.match(r'CONTEXT：2 个区块，第 1/(\d+) 页；M1-T1 契约 ', first).group(1))
        self.assertGreater(total, 3)
        seen, listed = [], None
        for page in range(1, total + 1):
            done = self.cli('--task', request, '--page', str(page)) if page > 1 else self.cli('--task', request)
            self.assertEqual(done.returncode, 0)
            self.assertLessEqual(len(done.stdout), read_context.PAGE_BYTES + 1200, page)
            lines = done.stdout.decode('utf-8').rstrip('\n').split('\n')
            self.assertLessEqual(len(lines), read_context.PAGE_LINES + 8, page)
            self.assertEqual(lines[0], 'CONTEXT：2 个区块，第 %d/%d 页；M1-T1 契约 %s' % (page, total, contract['hash'][:12]))
            if page < total:
                self.assertEqual(lines[-1], '===== 未完：还有 %d 页。下一页：同一条命令末尾加 --page %d =====' % (total - page, page + 1))
                self.assertNotIn('清单', done.stdout.decode('utf-8'))
                body = lines[1:-1]
            else:
                mark = lines.index('===== 清单（原样记入完成证据的 CONTEXT）=====')
                body, listed = lines[1:mark], lines[mark + 1:]
            seen += [line for line in body if not re.match(r'===== \d/2 .* =====$', line)]
            if page > 1:
                self.assertRegex(body[0], r'^===== \d/2 .*（接上页，第 \d+ 行起） =====$|^===== \d/2 [^（]* =====$')
        # 各页拼起来就是全部区块的正文，一行不多一行不少。
        blocks = read_context.task_blocks(self.docs, [('M1-T1', None)])['blocks']
        self.assertEqual(seen, [line for block in blocks for line in block['content'].split('\n')])
        self.assertEqual(listed, [read_context.label(block, False) for block in blocks])
        beyond = self.cli('--task', request, '--page', str(total + 1))
        self.assertEqual(beyond.returncode, 1)
        self.assertIn('CONTEXT_PAGE_INVALID: 第 %d 页不存在，共 %d 页' % (total + 1, total), json.loads(beyond.stdout.decode('utf-8'))['missing'])

    def test_a_contract_that_changed_since_the_prompt_is_reported_not_read(self):
        prompt_contract = self.contracts['M1-T1']['hash'][:12]
        source = hc.source_file(self.docs, 2)[0]
        source.write_text(source.read_text(encoding='utf-8') + '\n修订：新增一条非目标。\n', encoding='utf-8')
        failed = self.cli('--task', 'M1-T1@' + prompt_contract)
        self.assertEqual(failed.returncode, 1)
        report = json.loads(failed.stdout.decode('utf-8'))
        self.assertEqual((report['status'], report['code']), ('blocked', 'CONTEXT_READ_FAILED'))
        self.assertIn('CONTEXT_CONTRACT_MISMATCH: M1-T1 提示词的契约 ' + prompt_contract, report['missing'])
        self.assertNotIn('本节约束字符串处理', failed.stdout.decode('utf-8'))
        # M1-T2 不引用第 2 节，它的契约没变，照常读取。
        self.assertEqual(self.cli('--task', 'M1-T2@' + self.contracts['M1-T2']['hash'][:12]).returncode, 0)

    def test_requests_that_cannot_be_checked_are_refused(self):
        for arguments, code in ((['--task', 'M1-T9'], 'CONTEXT_TASK_UNKNOWN: M1-T9'), (['--task', 'M1-T1@3f9a'], 'CONTEXT_REQUEST_INVALID'),
                                (['--task', 'M1-T1@' + 'f' * 12], 'CONTEXT_CONTRACT_MISMATCH')):
            failed = self.cli(*arguments)
            self.assertEqual(failed.returncode, 1, arguments)
            self.assertIn(code, json.loads(failed.stdout.decode('utf-8'))['missing'])
        self.assertEqual(self.cli('--task', 'M1-T1', '--blocks', 'code').returncode, 2)
        self.assertEqual(self.cli().returncode, 2)
        with self.assertRaisesRegex(ValueError, 'CONTEXT_REFERENCE_INVALID'):
            update_definitions(self.docs, {'M1-T3': {'sectionRefs': [{'section': 1, 'block': '不存在的标题'}]}})
            read_context.task_blocks(self.docs, [('M1-T3', None)])


class PromptReadCommandTests(unittest.TestCase):
    """A prepared task in a real worktree of a project with installed tools; commands are taken from the prompts and run as written."""

    def setUp(self):
        import install_project
        self.shell = command_shell()
        if not self.shell or not shutil.which('node'):
            self.skipTest('needs a POSIX shell (Git Bash on Windows) and node')
        self.temp = tempfile.TemporaryDirectory(prefix='prompt-context-')
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name).resolve() / 'proj'
        self.project.mkdir()
        self.docs = fixture(self.project)
        source = {'path': '00-概览/01-概述与目标.md', 'block': '概述与目标'}
        presentation = hc.read_json(self.docs / '_run/presentation.json')
        presentation['handoff']['ruleRegistry'] = [{'id': 'explicit-validation', 'roles': ['impl', 'review', 'resume', 'bug', 'batch'], 'action': 'validate',
                                                    'text': '所有输入显式校验并返回可观察结果', 'capabilities': ['types'],
                                                    'source': dict(source, version=hc.source_version_of(self.docs, source)['version'])}]
        hc.write_json(self.docs / '_run/presentation.json', presentation)
        update_definitions(self.docs, {'M1-T1': {'ruleIds': ['explicit-validation'], 'sectionRefs': [{'section': 1, 'block': '概述与目标'}, {'section': 2, 'block': '非目标'}]},
                                       'M1-T2': {'sectionRefs': [{'section': 1, 'block': '概述与目标'}]}})
        quiet(install_project.install, self.docs, self.project)
        quiet(maintain_docs.build, self.docs)
        git(self.project, 'init')
        git(self.project, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        git(self.project, 'config', 'core.autocrlf', 'true')
        git(self.project, 'remote', 'add', 'origin', 'https://github.com/owner/repo.git')
        git(self.project, 'add', '--all')
        git(self.project, 'commit', '-m', 'baseline')
        self.relative = self.docs.relative_to(self.project).as_posix()

    def prepare(self):
        self.worktree = self.project / 'task-worktree'
        quiet(workflow_state.prepare_task, self.docs, 'M1-T1', 'prepare-one', {'worktree': 'task-worktree'})
        quiet(maintain_docs.build, self.docs)
        self.addCleanup(subprocess.run, ['git', '-C', str(self.project), 'worktree', 'remove', '--force', str(self.worktree)], capture_output=True)
        self.task_docs = self.worktree / self.relative
        prompt = hc.read_json(self.docs / '_run/dispatch.json')['tasks']['M1-T1']['implementation']
        self.assertTrue(prompt, hc.read_json(self.docs / '_run/dispatch.json')['tasks']['M1-T1']['diagnostics'])
        return prompt

    def test_the_first_action_reads_what_the_prompt_cites(self):
        prompt = self.prepare()
        parts = section(prompt)
        self.assertNotIn('本节约束字符串处理', prompt)
        citations = [line[len('引用 '):] for line in parts['必须满足'].split('\n') if line.startswith('引用 ')]
        self.assertEqual([line.split(' @ ')[0] for line in citations], ['00-概览/01-概述与目标.md # 概述与目标', '00-概览/02-非目标.md # 非目标'])
        match = re.match(r'第1步（先于其余动作）：执行 (node "\$DOCS/_run/run\.js" read_context\.py "\$DOCS" --task M1-T1@[0-9a-f]{12})；输出分页，', parts['本轮动作'])
        self.assertIsNotNone(match, parts['本轮动作'][:300])
        setup = docs_assignment(prompt)
        self.assertEqual(Path(setup[len('DOCS="'):-1]), self.task_docs)
        done = run_as_written(self.shell, match.group(1), self.worktree, setup)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        for title in ('# 概述与目标', '# 非目标'):
            self.assertIn(title + '\n\n本节约束字符串处理的输入、输出与错误分支。', done.stdout)
        # 输出末尾的清单与提示词的引用清单逐字相同：实施方照抄进 CONTEXT，审查方拿它和自己提示词里的清单比。
        self.assertEqual(done.stdout.rstrip('\n').split('\n')[-len(citations):], citations)
        # 规则只带 ID 和版本前 8 位；来源用提示词给的命令查。
        rule = re.search(r'规则 explicit-validation@([0-9a-f]{8})：所有输入显式校验并返回可观察结果', parts['必须满足'])
        self.assertIsNotNone(rule, parts['必须满足'])
        hint = re.search(r'(node "\$DOCS/_run/run\.js" maintain_docs\.py "\$DOCS" source-version --rule) <规则ID>', parts['必须满足'])
        looked = run_as_written(self.shell, hint.group(1) + ' explicit-validation', self.worktree, setup)
        self.assertEqual(looked.returncode, 0, looked.stdout + looked.stderr)
        row = json.loads(looked.stdout)
        self.assertEqual((row['path'], row['block'], row['match']), ('00-概览/01-概述与目标.md', '概述与目标', True))
        self.assertTrue(row['version'].startswith(rule.group(1)))
        # 工作树里的章节与提示词编译时不同：读取命令报错，不给出正文。
        revised = hc.source_file(self.task_docs, 2)[0]
        revised.write_text(revised.read_text(encoding='utf-8') + '\n修订：新增一条非目标。\n', encoding='utf-8')
        stale = run_as_written(self.shell, match.group(1), self.worktree, setup)
        self.assertEqual(stale.returncode, 1, stale.stdout + stale.stderr)
        self.assertIn('CONTEXT_CONTRACT_MISMATCH', stale.stdout)
        self.assertNotIn('本节约束字符串处理', stale.stdout)

    def test_prompt_commands_reach_the_task_worktree_whatever_the_current_directory(self):
        """文档根只在提示词里赋值一次（DOCS="…"），命令经 $DOCS 指向任务工作树里的文档根。

        没有这句赋值，命令立刻失败。写成相对当前目录的路径做不到：主检出里同样的相对路径也有一套工具，
        它记着自己准备过的任务，同一条命令在那里会被接受，证据就写到了主检出。
        """
        prompt = self.prepare()
        setup = docs_assignment(prompt)
        capture = re.search(r'node "\$DOCS/_run/run\.js" maintain_docs\.py "\$DOCS" capture-head --task M1-T1 --transaction "[^"]+"', prompt).group(0)
        (self.worktree / 'src').mkdir(exist_ok=True)
        (self.worktree / 'src/task-1.ts').write_text('module.exports.echo = value => value;\n', encoding='utf-8')
        git(self.worktree, 'add', '--', 'src/task-1.ts', self.relative + '/_run/task-bindings/M1-T1.json')
        git(self.worktree, 'commit', '-m', 'implement echo')
        def heads(docs):
            path = docs / '_run/task-heads.json'
            return path.read_bytes() if path.is_file() else None
        before = {'main': heads(self.docs), 'task': heads(self.task_docs)}
        for directory in (self.project, self.worktree):
            unset = run_as_written(self.shell, capture, directory)
            self.assertNotEqual(unset.returncode, 0, unset.stdout + unset.stderr)
            self.assertEqual({'main': heads(self.docs), 'task': heads(self.task_docs)}, before)
        placed = run_as_written(self.shell, capture, self.project, setup)
        self.assertEqual(placed.returncode, 0, placed.stdout + placed.stderr)
        self.assertEqual(hc.read_json(self.task_docs / '_run/task-heads.json')['tasks']['M1-T1']['head'], git(self.worktree, 'rev-parse', 'HEAD'))
        self.assertEqual(heads(self.docs), before['main'])

    def test_the_batch_prompt_reads_the_blocks_of_its_citing_tasks(self):
        payload = json.loads(build_docs.js_payload((self.docs / 'docs-data.js').read_text(encoding='utf-8'), 'window.DOCS = '))
        main = payload['pres']['handoff']['projectRoot']
        for task, row in payload['runtime']['tasks'].items():
            row.update(LANDED, dispatchable=False, binding={'taskId': task, 'worktree': main, 'mainWorktree': main, 'branch': 'task/' + task, 'head': 'a' * 40})
        text = compiled(payload, 'compileBatch(0)')
        parts = section(text)
        self.assertIn('工作根：' + main + '；文档根：DOCS="' + self.docs.as_posix() + '"（', parts['本轮任务'])
        match = re.match(r'第1步（先于其余动作）：执行 (node "\$DOCS/_run/run\.js" read_context\.py "\$DOCS" --task M1-T1@[0-9a-f]{12} M1-T2@[0-9a-f]{12})；输出分页，', parts['本轮动作'])
        self.assertIsNotNone(match, parts['本轮动作'][:300])
        done = run_as_written(self.shell, match.group(1), self.project, docs_assignment(text))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        citations = [line[len('引用 '):] for line in parts['必须满足'].split('\n') if line.startswith('引用 ')]
        self.assertEqual(len(citations), 2)
        listed = done.stdout.rstrip('\n').split('\n')[-2:]
        self.assertEqual([line.replace('（适用任务 ', '（') for line in citations], listed)
        self.assertIn('（M1-T1、M1-T2）', listed[0])


if __name__ == '__main__':
    unittest.main()
