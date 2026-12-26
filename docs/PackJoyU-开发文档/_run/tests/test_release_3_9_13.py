import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_release_2_3_prompts as prompts
import test_release_3_2 as fixtures
import bridge
import workflow_state


class DocIssueTests(unittest.TestCase):
    setUp = fixtures.AssembledEvidenceTests.setUp
    review = fixtures.AssembledEvidenceTests.review

    def test_only_new_doc_issues_need_an_upstream_reference(self):
        for evidence in ('图谱/任务/M1-T1.md:64 措辞不准', 'src/task-1.ts:1 与 tests/task.test.ts:7 不一致'):
            with self.subTest(evidence=evidence):
                result = subprocess.run(
                    [sys.executable, '-B', str(prompts.SCRIPTS / 'maintain_docs.py'), str(self.task_docs),
                     'record-review', '--task', 'M1-T1', '--verdict', 'doc-issue', '--evidence', evidence],
                    capture_output=True)
                self.assertEqual(result.returncode, 2, result.stdout)
                self.assertIn(b'DOC_ISSUE_INVALID_SCOPE', result.stderr)
        self.assertEqual(workflow_state.read_code_reviews(self.task_docs)['records'], [])
        self.review(verdict='pass')
        path = self.task_docs / workflow_state.CODE_REVIEWS
        old = json.loads(path.read_text(encoding='utf-8'))
        old['records'][0]['verdict'] = 'doc-issue'
        path.write_text(json.dumps(old), encoding='utf-8')
        self.assertEqual(workflow_state.record_code_review(self.task_docs, old['records'][0], 'replay')['status'], 'pass')
        self.assertEqual(workflow_state.read_code_reviews(self.task_docs)['records'], old['records'])

    def test_cross_module_conflict_reaches_resume_without_becoming_rework(self):
        conflict = 'D1 doc-issue：02-设计/10-接口约定.md:32 要求返回字节数，基线 src/task-1.ts:1 返回字符串'
        self.review(verdict='doc-issue', evidence=['src/task-1.ts:1 ' + '通过' * 650, conflict])
        prepared = bridge._kernel_prepare_and_compile(self.docs, 'M1-T1', 'resume')
        self.assertEqual(prepared['status'], 'ready', prepared.get('diagnostics'))
        actions = prompts.section(prepared['prompt'])['本轮动作']
        self.assertIn(conflict, actions)
        self.assertIn('M1-T1-review-round-1', actions)
        self.assertNotIn('返工条目（审查记录', actions)
        self.assertFalse(prepared['snapshot']['runtime']['tasks']['M1-T1']['reworkItems'])

    def test_document_reference_in_summary_and_latest_round_only(self):
        self.review(verdict='doc-issue', evidence=['01-约束/05-技术栈.md:10 旧冲突'])
        workflow_state.refresh_runtime(self.task_docs, 'second-round')
        previous = workflow_state.read_code_reviews(self.task_docs)['records'][-1]
        for number, key in enumerate(('summary', 'findings'), start=2):
            message = r'04-执行\19-模块任务拆分.md:21 修订接口归属' + str(number)
            record = dict(previous, round=number, recordId='review-%d' % number, evidence=['src/task-1.ts:1'])
            record[key] = [message] if key == 'findings' else message
            workflow_state.record_code_review(self.task_docs, record, record['recordId'])
            workflow_state.refresh_runtime(self.task_docs, 'after-%d' % number)
            prompt = bridge._kernel_prepare_and_compile(self.docs, 'M1-T1', 'resume')['prompt']
            self.assertIn(message, prompt)
            self.assertNotIn('旧冲突', prompt)


@unittest.skipUnless(shutil.which('node'), 'needs node')
class ReviewPromptTests(unittest.TestCase):
    def test_review_rule_stays_in_the_existing_action(self):
        for mode, state, expression, _ in prompts.MODES:
            if mode not in ('首次代码审查', '返工复核'):
                continue
            with self.subTest(mode=mode):
                text = prompts.compiled(prompts.in_state(prompts.cited(), **state), expression)
                parts = prompts.section(text)
                self.assertEqual(list(parts), ['本轮任务', '必须满足', '必须调用', '本轮动作', '完成证据'])
                rule = next(line for line in parts['本轮动作'].splitlines() if '基线归责' in line)
                for token in ('图谱/任务/', '非关键测试', 'doc-issue', 'pass', '关键验证证据', 'rework'):
                    self.assertIn(token, rule)
                self.assertLessEqual(len(text), prompts.LIMITS['review'])
