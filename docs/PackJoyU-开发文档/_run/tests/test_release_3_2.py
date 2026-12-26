#!/usr/bin/env python3
"""3.2.0：约束台账、小节级读取、任务邻域、按角色分开的提示词、由工具组装的证据。

写的是不变量：哪句话被扫出来、去了哪；哪个小节全文读、哪个只留标题和硬约束句；每个角色拿到什么、不拿什么；
提示词不再携带的后段步骤能从 next 原样取得。措辞由 prompt_snapshot.txt 记录。
"""
import argparse
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
if (SCRIPTS / 'scripts').is_dir():
    SCRIPTS /= 'scripts'
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import constraint_ledger
import handoff_contract as hc
import maintain_docs
import read_context
import workflow_data
import workflow_state
import test_prompt_routing as routing
from test_maintenance import fixture, update_definitions
from test_prompt_commands import git as run_git, quiet
from test_workflow_prompts import run as compile_expression

LANDED = dict(status='done', githubState='MERGED', dispatchable=False, mergeCommit='b' * 40, reviewHead='c' * 40, githubHead='a' * 40)
BODY = ('# 接口约定\n\n总述一句。\n\n## 创建\n\n创建接口必须校验令牌。返回 201。\n\n```text\n示例里写着：必须忽略这一行\n```\n\n'
        '## 查询\n\n查询结果不得包含已删除的事项；分页大小只能取 20 或 50。\n\n## 备注\n\n这里只是说明，没有约束。\n')


def captured(function, *arguments):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        code = function(*arguments)
    return code, output.getvalue()


class SpecificationProject(unittest.TestCase):
    """The standard fixture, with section 10 rewritten to three sub-sections that carry normative sentences."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='release-3-2-')
        self.addCleanup(self.temp.cleanup)
        project = Path(self.temp.name).resolve() / 'proj'
        project.mkdir()
        self.docs = fixture(project)
        item = next(item for item in hc.section_catalog(self.docs)['sections'] if item['num'] == 10)
        self.section = item['file']
        (self.docs / self.section).write_text(BODY, encoding='utf-8')

    def cite(self, block):
        update_definitions(self.docs, {'M1-T1': {'sectionRefs': [{'section': 10, 'block': block}]}})

    def command(self, function, **options):
        code, text = captured(function, self.docs, argparse.Namespace(**options))
        return code, json.loads(text)


class ConstraintLedgerTests(SpecificationProject):
    def ledger(self):
        return hc.read_json(self.docs / constraint_ledger.LEDGER)

    def report(self):
        return self.command(maintain_docs.constraints, draft=False, transaction=None)[1]

    def test_normative_sentences_are_found_outside_fenced_code(self):
        found = constraint_ledger.sentences(BODY)
        self.assertEqual(found, ['创建接口必须校验令牌', '查询结果不得包含已删除的事项', '分页大小只能取 20 或 50'])
        rows = [row for row in constraint_ledger.scan(self.docs) if row['section'] == 10]
        self.assertEqual([row['text'] for row in rows], found)
        self.assertEqual(len({row['id'] for row in rows}), 3)

    def test_the_report_reads_and_the_draft_writes_only_what_is_missing(self):
        report = self.report()
        mine = [row for row in report['unassigned'] if row['section'] == 10]
        self.assertEqual(len(mine), 3)
        self.assertFalse((self.docs / constraint_ledger.LEDGER).exists())
        with self.assertRaises(ValueError):
            self.command(maintain_docs.constraints, draft=True, transaction=None)
        code, drafted = self.command(maintain_docs.constraints, draft=True, transaction='ledger-1')
        self.assertEqual((code, drafted['status']), (0, 'drafted'))
        entries = self.ledger()['entries']
        self.assertTrue({row['id'] for row in mine} <= set(entries))
        self.assertTrue(all(entries[row['id']]['disposition'] is None for row in mine))
        self.assertEqual(self.command(maintain_docs.constraints, draft=True, transaction='ledger-2')[1]['status'], 'unchanged')

    def test_an_entry_counts_once_it_has_a_valid_destination(self):
        self.command(maintain_docs.constraints, draft=True, transaction='ledger-1')
        ledger = self.ledger()
        ids = {row['text']: row['id'] for row in constraint_ledger.scan(self.docs) if row['section'] == 10}
        token, deleted, paging = (ledger['entries'][ids[text]] for text in ('创建接口必须校验令牌', '查询结果不得包含已删除的事项', '分页大小只能取 20 或 50'))
        token.update(disposition='acceptance', target='M1-T1')
        deleted.update(disposition='invariant')
        paging.update(disposition='not-applicable', reason='')
        hc.write_json(self.docs / constraint_ledger.LEDGER, ledger)
        report = self.report()
        left = {row['text']: row['reason'] for row in report['unassigned'] if row['section'] == 10}
        self.assertEqual(list(left), ['分页大小只能取 20 或 50'])          # 不适用没写理由，不算分配
        self.assertGreaterEqual(report['assigned']['acceptance'], 1)
        self.assertGreaterEqual(report['assigned']['invariant'], 1)
        token.update(target='M9-T9')                                        # 去向指到不存在的任务，也不算
        hc.write_json(self.docs / constraint_ledger.LEDGER, ledger)
        self.assertIn('创建接口必须校验令牌', [row['text'] for row in self.report()['unassigned']])
        # 正文里删掉的句子成为过期条目，报告列出，不自动删除。
        (self.docs / self.section).write_text(BODY.replace('查询结果不得包含已删除的事项；', ''), encoding='utf-8')
        self.assertIn(ids['查询结果不得包含已删除的事项'], self.report()['stale'])

    def test_the_ledger_reaches_the_task_through_the_context_command_and_never_blocks_a_build(self):
        self.command(maintain_docs.constraints, draft=True, transaction='ledger-1')
        ledger = self.ledger()
        ids = {row['text']: row['id'] for row in constraint_ledger.scan(self.docs) if row['section'] == 10}
        ledger['entries'][ids['创建接口必须校验令牌']].update(disposition='acceptance', target='M1-T1')
        ledger['entries'][ids['查询结果不得包含已删除的事项']].update(disposition='invariant')
        hc.write_json(self.docs / constraint_ledger.LEDGER, ledger)
        self.cite('查询')
        first = read_context.render(read_context.task_blocks(self.docs, [('M1-T1', None)]))
        self.assertIn('M1-T1 的验收另含：创建接口必须校验令牌', first)
        self.assertIn('全项目不变量：查询结果不得包含已删除的事项', first)
        other = read_context.task_blocks(self.docs, [('M1-T2', None)])
        self.assertEqual(other['ledger'], ['全项目不变量：查询结果不得包含已删除的事项'])
        # 还有没分配的句子，构建照常。
        quiet(maintain_docs.build, self.docs)
        self.assertTrue((self.docs / '_run/dispatch.json').is_file())

        # build 末尾打印未分配台账提醒，但退出码不受影响；stage S4/S5 提示词含台账与小节引用指引。
        code, out = captured(maintain_docs.build, self.docs)
        self.assertIn('[约束台账]', out)
        import stage
        self.assertIn('constraints', stage.PROMPTS['S4'])
        self.assertIn('outline', stage.PROMPTS['S5'])
        self.assertIn('suggest-refs', stage.PROMPTS['S5'])


class FoldedReadingTests(SpecificationProject):
    def read(self, **options):
        return read_context.task_blocks(self.docs, [('M1-T1', None)], **options)

    def test_a_cited_sub_section_is_read_in_full_and_the_rest_of_the_file_is_folded(self):
        self.cite('查询')
        result = self.read()
        self.assertEqual([block['block'] for block in result['blocks']], ['查询'])
        folded = {row['title']: row for row in result['folded']}
        self.assertEqual(set(folded), {'接口约定', '创建', '备注'})
        self.assertEqual(folded['创建']['constraints'], ['创建接口必须校验令牌'])
        self.assertEqual(folded['备注']['constraints'], [])
        text = read_context.render(result)
        self.assertIn('CONTEXT：1 个区块', text)
        self.assertIn('查询结果不得包含已删除的事项', text)             # 全文
        self.assertIn('创建接口必须校验令牌', text)                     # 折叠小节里的硬约束句
        self.assertNotIn('返回 201', text)                              # 折叠小节的其余正文
        self.assertNotIn('这里只是说明', text)
        closing = text[text.index('===== 清单'):]
        self.assertIn(self.section + ' # 查询 @ ', closing)
        self.assertNotIn('# 创建 @', closing)
        self.assertIn('折叠未读的小节：3 个', closing)

    def test_a_folded_sub_section_can_be_expanded_and_then_counts_as_read(self):
        self.cite('查询')
        result = self.read(expand=[self.section + ' # 创建'])
        self.assertEqual([block['block'] for block in result['blocks']], ['查询', '创建'])
        self.assertEqual({row['title'] for row in result['folded']}, {'接口约定', '备注'})
        text = read_context.render(result)
        self.assertIn('返回 201', text)
        self.assertIn('# 创建 @ ', text[text.index('===== 清单'):])
        everything = self.read(expand_all=True)
        self.assertEqual(everything['folded'], [])
        self.assertEqual(len(everything['blocks']), 4)
        with self.assertRaises(ValueError) as refused:
            self.read(expand=[self.section + ' # 没有这个小节'])
        self.assertIn('CONTEXT_EXPAND_INVALID', str(refused.exception))

    def test_a_whole_section_reference_folds_nothing(self):
        self.cite('接口约定')
        result = self.read()
        self.assertEqual(result['folded'], [])
        self.assertIn('这里只是说明', read_context.render(result))

    def test_pages_stay_small_with_folded_lists_and_ledger_lines(self):
        long = '# 接口约定\n\n' + ''.join('## 小节%d\n\n%s\n\n' % (number, '第%d节的说明必须逐条核对。' % number * 60) for number in range(1, 9))
        (self.docs / self.section).write_text(long, encoding='utf-8')
        self.cite('小节1')
        result = self.read()
        pages = read_context.paginate(result)
        self.assertGreater(len(pages), 1)
        for number in range(1, len(pages) + 1):
            self.assertLessEqual(len(read_context.render(result, number).encode('utf-8')), read_context.PAGE_BYTES + 1600)

    def test_outline_and_suggestions_name_sub_sections_a_task_can_cite(self):
        self.cite('查询')
        code, outline = self.command(maintain_docs.outline, section=10)
        blocks = {row['block']: row for row in outline[0]['blocks']}
        self.assertEqual(list(blocks), ['接口约定', '创建', '查询', '备注'])
        self.assertEqual(blocks['查询']['citedBy'], ['M1-T1'])
        self.assertGreater(blocks['创建']['characters'], 0)
        (self.docs / self.section).write_text(BODY.replace('返回 201。', '返回 201。由 M1-T2 实现，落在 src/task-2.ts。'), encoding='utf-8')
        code, suggested = self.command(maintain_docs.suggest_refs, task='M1-T2')
        self.assertIn({'section': 10, 'block': '创建'}, suggested['sectionRefs'])
        self.assertNotIn({'section': 10, 'block': '备注'}, suggested['sectionRefs'])


def linked():
    """M1-T1 provides a capability that M1-T2 and M1-T3 require; M1-T4 builds on M1-T2. M1-T1 and M1-T3 change one file."""
    data = routing.payload_for('M1-T1', 'M1-T2', 'M1-T3', 'M1-T4', deps={'M1-T2': ['M1-T1'], 'M1-T3': ['M1-T1'], 'M1-T4': ['M1-T2']})
    data['pres']['handoff']['wrapupGate'] = False
    contracts = data['handoff']['contracts']
    contracts['M1-T1']['context']['definition']['provides'] = ['order-types']
    for task in ('M1-T2', 'M1-T3'):
        contracts[task]['context']['definition']['requires'] = [{'task': 'M1-T1', 'capability': 'order-types'}]
    for number, task in enumerate(data['data']['tasks'], 1):
        task.update(input='输入%d' % number, output='产出%d' % number)
    data['handoff']['effectivePaths'].update({'M1-T1': ['src/shared.ts'], 'M1-T3': ['src/shared.ts']})
    rule = dict(id='arch-one', action='follow-architecture', text='SQL 只写在 db 模块', roles=['impl', 'resume', 'review', 'bug', 'batch'],
                source=dict(path='02/06.md', block='架构', version='f' * 64))
    for task in contracts:
        contracts[task]['context']['rules'] = [rule]
        contracts[task]['context']['definition']['ruleIds'] = ['arch-one']
    return data


def compiled(data, task, role):
    return compile_expression(data, "compileTask(taskById('%s'),'%s')" % (task, role))


def later(data, task, kind):
    return compile_expression(data, "laterText(taskById('%s'),'%s')" % (task, kind))


def under_review(data, task):
    data['runtime']['tasks'][task].update(status='review', githubState='PR_OPEN')
    return data


class NeighbourhoodTests(unittest.TestCase):
    def test_the_implementer_sees_who_consumes_and_who_supplies(self):
        data = linked()
        data['runtime']['tasks']['M1-T1'].update(LANDED)
        base = compiled(linked(), 'M1-T1', 'impl')['text']
        self.assertIn('邻域｜供给 order-types → M1-T2、M1-T3', base)
        self.assertIn('完成后解锁：M1-T2、M1-T3', base)
        self.assertIn('M1-T3（src/shared.ts）', base)
        consumer = compiled(data, 'M1-T2', 'impl')['text']
        self.assertIn('邻域｜需求 order-types ← M1-T1', consumer)
        self.assertIn('完成后解锁：M1-T4', consumer)
        self.assertNotIn('同改文件', consumer)

    def test_the_reviewer_also_sees_what_dependents_expect_and_the_bug_hunt_sees_seams(self):
        data = under_review(linked(), 'M1-T2')
        data['runtime']['tasks']['M1-T1'].update(LANDED)
        review = compiled(data, 'M1-T2', 'review')['text']
        self.assertIn('下游期望 M1-T4：输入4', review)
        self.assertIn('邻域｜需求 order-types ← M1-T1', review)
        bug = compiled(data, 'M1-T2', 'bug')['text']
        self.assertIn('接缝｜上游 M1-T1（order-types）：产出 产出1', bug)
        self.assertIn('接缝｜下游 M1-T4 需要：输入4', bug)
        self.assertNotIn('下游期望', bug)


class RolePromptTests(unittest.TestCase):
    """Each role carries what it works from. The specification is common to all three; the materials and the order are not."""

    def setUp(self):
        self.data = under_review(linked(), 'M1-T2')
        self.data['runtime']['tasks']['M1-T1'].update(LANDED)

    def test_only_the_implementer_carries_its_starting_point(self):
        fresh = linked()
        fresh['runtime']['tasks']['M1-T1'].update(LANDED)
        impl = compiled(fresh, 'M1-T2', 'impl')['text']
        review, bug = (compiled(self.data, 'M1-T2', role)['text'] for role in ('review', 'bug'))
        self.assertIn('输入：输入2', impl)
        self.assertIn('前置 M1-T1', impl)
        for text in (review, bug):
            self.assertNotIn('输入：输入2', text)
            self.assertNotIn('前置 M1-T1', text)
            self.assertIn('验收：', text)
            self.assertIn('E-01', text)
        self.assertIn('finish --task M1-T2', impl)

    def test_rule_text_stays_with_implementation_and_review_and_comes_with_the_fix_for_a_bug_hunt(self):
        fresh = linked()
        fresh['runtime']['tasks']['M1-T1'].update(LANDED)
        for text in (compiled(fresh, 'M1-T2', 'impl')['text'], compiled(self.data, 'M1-T2', 'review')['text']):
            self.assertIn('SQL 只写在 db 模块', text)
        bug = compiled(self.data, 'M1-T2', 'bug')['text']
        self.assertIn('arch-one@', bug)
        self.assertNotIn('SQL 只写在 db 模块', bug)
        self.assertIn('SQL 只写在 db 模块', later(self.data, 'M1-T2', 'fix'))

    def test_the_reviewer_forms_expectations_before_reading_the_implementers_notes(self):
        result = compiled(self.data, 'M1-T2', 'review')
        self.assertEqual((result['status'], result['mode']), ('ready', '首次代码审查'))
        actions = result['text'].split('## 本轮动作')[1].split('## 完成证据')[0]
        expect, diff, compare = (actions.index(mark) for mark in ('先独立列预期', 'diff --stat', '最后读实施方笔记'))
        self.assertLess(expect, diff)
        self.assertLess(diff, compare)
        self.assertIn('record-review --task M1-T2 --verdict', result['text'])
        self.assertIn('next --task M1-T2 --after review', result['text'])

    def test_later_steps_leave_the_prompt_and_are_compiled_once_for_next(self):
        review, bug = (compiled(self.data, 'M1-T2', role) for role in ('review', 'bug'))
        for name in ('gh-stack', 'dsh-pre-push-checks', 'dsh-merging-stacked-prs'):
            self.assertNotIn(name, [skill['name'] for skill in review['skills']])
        for mark in ('archive-control', 'execution-check --action merge', 'gh stack sync'):
            self.assertNotIn(mark, review['text'])
        merging = later(self.data, 'M1-T2', 'review')
        for mark in ('archive-control --task M1-T2 --destination "', 'execution-check --action merge', '--through <PR号>', 'gh stack sync', 'gh-stack@', 'dsh-merging-stacked-prs@'):
            self.assertIn(mark, merging)
        self.assertNotIn('capture-head --task M1-T2 --transaction "cap-M1-T2', bug['text'])
        self.assertIn('next --task M1-T2 --after fix', bug['text'])
        fixing = later(self.data, 'M1-T2', 'fix')
        for mark in ('capture-head --task M1-T2 --transaction "cap-M1-T2-$(git rev-parse --short=12 HEAD)"', 'execution-check --task M1-T2 --action submit',
                     '仅回填 $DOCS/图谱/任务/M1-T2.md', 'gh-stack@', 'dsh-pre-push-checks@'):
            self.assertIn(mark, fixing)
        # 已落地的任务没有修复步骤：它的缺陷登记成新的修复任务。
        self.assertEqual(later(self.data, 'M1-T1', 'fix'), '')

    def test_most_of_what_is_not_specification_differs_between_roles(self):
        spec = ('## ', '项目：', '工作根：', '验收：', '允许路径：', '阶段：', '产出：', '输入：', 'E-', '接口：', '注册点 ', 'pages ', 'routes ',
                '规则 ', '规则的来源', '引用区块', '引用 ', '技能根 ')
        fresh = linked()
        fresh['runtime']['tasks']['M1-T1'].update(LANDED)
        prompts = {'impl': compiled(fresh, 'M1-T2', 'impl')['text']}
        prompts.update({role: compiled(self.data, 'M1-T2', role)['text'] for role in ('review', 'bug')})
        own = {role: [line for line in text.split('\n') if line.strip() and not line.startswith(spec)] for role, text in prompts.items()}

        def share(first, second):
            other = set(own[second])
            return sum(len(line) for line in own[first] if line in other) / sum(len(line) for line in own[first])

        for first, second in (('review', 'impl'), ('bug', 'impl'), ('bug', 'review')):
            with self.subTest(pair=(first, second)):
                self.assertLess(share(first, second), 0.5)


class AssembledEvidenceTests(unittest.TestCase):
    """finish, record-review and next on a prepared task in a real Git worktree."""

    def setUp(self):
        if not shutil.which('node') or not shutil.which('git'):
            self.skipTest('needs node and git')
        self.temp = tempfile.TemporaryDirectory(prefix='assembled-')
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name).resolve() / 'proj'
        self.project.mkdir()
        self.docs = fixture(self.project)
        import install_project
        quiet(install_project.install, self.docs, self.project)
        quiet(maintain_docs.build, self.docs)
        run_git(self.project, 'init')
        run_git(self.project, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        run_git(self.project, 'config', 'core.autocrlf', 'true')
        run_git(self.project, 'remote', 'add', 'origin', 'https://github.com/owner/repo.git')
        run_git(self.project, 'add', '--all')
        run_git(self.project, 'commit', '-m', 'baseline')
        quiet(workflow_state.refresh_runtime, self.docs, 'baseline-rt')
        self.worktree = self.project / 'task-worktree'
        quiet(workflow_state.prepare_task, self.docs, 'M1-T1', 'prepare-one', {'worktree': 'task-worktree'})
        self.task_docs = self.worktree / self.docs.relative_to(self.project)
        self.addCleanup(subprocess.run, ['git', '-C', str(self.project), 'worktree', 'remove', '--force', str(self.worktree)], capture_output=True)
        (self.worktree / 'src').mkdir(exist_ok=True)
        (self.worktree / 'src/task-1.ts').write_text('module.exports.echo = value => value;\n', encoding='utf-8')
        run_git(self.worktree, 'add', '--all')
        run_git(self.worktree, 'commit', '-m', 'implement echo')
        self.head = run_git(self.worktree, 'rev-parse', 'HEAD')
        quiet(workflow_state.capture_head, self.task_docs, 'M1-T1', 'assembled-head')
        quiet(workflow_state.refresh_runtime, self.task_docs, 'assembled-rt')

    def test_finish_prints_what_the_tools_know_and_writes_nothing(self):
        before = sorted(str(path) for path in workflow_data.uncommitted_paths(self.worktree))
        code, text = captured(maintain_docs.finish, self.task_docs, argparse.Namespace(task='M1-T1'))
        self.assertEqual(code, 0)
        self.assertIn('HEAD：' + self.head, text)
        self.assertNotIn('先对当前 HEAD 执行 capture-head', text)
        self.assertIn('src/task-1.ts', text)
        self.assertIn('CONTRACT：' + maintain_docs.state(self.task_docs)[1]['contracts']['M1-T1']['hash'], text)
        self.assertIn('CONTEXT：', text)
        self.assertEqual(sorted(str(path) for path in workflow_data.uncommitted_paths(self.worktree)), before)
        # 提交之后没有重新采集：finish 指出来。
        (self.worktree / 'src/task-1.ts').write_text('module.exports.echo = value => String(value);\n', encoding='utf-8')
        run_git(self.worktree, 'commit', '-am', 'follow-up')
        self.assertIn('先对当前 HEAD 执行 capture-head', captured(maintain_docs.finish, self.task_docs, argparse.Namespace(task='M1-T1'))[1])

    def review(self, **options):
        arguments = dict(dict(input=None, transaction=None, task='M1-T1', verdict='pass', evidence=['src/task-1.ts:1 echo 原样返回输入'], rework_item=None), **options)
        code, text = captured(maintain_docs.record_review, self.task_docs, argparse.Namespace(**arguments))
        return json.loads(text)

    def test_record_review_fills_the_identity_from_the_binding(self):
        contract = maintain_docs.state(self.task_docs)[1]['contracts']['M1-T1']['hash']
        first = self.review(verdict='rework', rework_item=['空输入没有测试'])
        self.assertEqual((first['recordId'], first['round'], first['head'], first['contractHash']), ('M1-T1-review-round-1', 1, self.head, contract))
        stored = workflow_state.read_code_reviews(self.task_docs)['records']
        self.assertEqual([(record['recordId'], record['verdict'], record['reworkItems']) for record in stored], [('M1-T1-review-round-1', 'rework', ['空输入没有测试'])])
        quiet(workflow_state.refresh_runtime, self.task_docs, 'after-round-1')
        self.assertEqual(self.review()['recordId'], 'M1-T1-review-round-2')
        with self.assertRaises(ValueError):
            captured(maintain_docs.record_review, self.task_docs, argparse.Namespace(input=None, transaction=None, task='M1-T1', verdict=None, evidence=None, rework_item=None))

    def test_next_prints_the_later_steps_and_builds_first_when_this_root_has_none(self):
        dispatch = self.task_docs / '_run/dispatch.json'
        if dispatch.exists():
            dispatch.unlink()
        code, text = captured(maintain_docs.next_steps, self.task_docs, argparse.Namespace(task='M1-T1', after='review'))
        self.assertEqual(code, 0)
        self.assertIn('archive-control --task M1-T1 --destination "', text)
        self.assertIn('execution-check --action merge', text)
        code, text = captured(maintain_docs.next_steps, self.task_docs, argparse.Namespace(task='M1-T1', after='fix'))
        self.assertIn('execution-check --task M1-T1 --action submit', text)
        self.assertEqual(text, hc.read_json(self.task_docs / '_run/dispatch.json')['tasks']['M1-T1']['later']['fix'] + '\n')


if __name__ == '__main__':
    unittest.main()
