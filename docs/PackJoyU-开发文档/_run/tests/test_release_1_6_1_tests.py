"""Execution evidence and fail-closed required-check semantics."""
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_prompt_routing as routing
from test_release_1_3 import write_record
from test_maintenance import fixture,hc
import build_docs
import install_project

class TestStepPromptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):routing.PromptRoutingTests.setUpClass.__func__(cls)
    browser=routing.PromptRoutingTests.browser
    run_node=routing.PromptRoutingTests.run_node
    def test_implementation_requires_red_green_before_submission(self):
        text=self.browser(routing.payload_for('M1-T1'))['tasks']['M1-T1']['implementation'];actions=text.split('## 本轮动作')[1].split('## 完成证据')[0]
        self.assertLess(actions.index('失败复现'),actions.index('capture-head'));self.assertIn('实际命令',text);self.assertIn('退出码',text)
    def test_review_checks_exact_head_and_reports_evidence(self):
        text=self.browser(routing.payload_for('M1-T1'),progress={'M1-T1':'review'})['tasks']['M1-T1']['review'];self.assertIn('实际测试检出等于待审head',text);self.assertIn('record-review --task M1-T1 --verdict',text)
    def test_missing_test_conditions_are_blocked_without_invented_commands(self):
        result=self.browser(routing.payload_for('M1-T1'))
        for text in [result['tasks']['M1-T1']['implementation'],result['pure0']]:self.assertIn('blocked',text);self.assertNotIn('pnpm test',text)
    def test_wrapup_explains_explicit_skip_conditions(self):
        text=self.browser(routing.payload_for('M1-T1'))['pure0'];self.assertIn('required_checks为空',text);self.assertIn('skip_reason',text);self.assertIn('--batches',text)

class SkippedRecordGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='skip-gate-');self.addCleanup(self.tmp.cleanup);self.root=fixture(Path(self.tmp.name))
    def test_missing_reason_is_rejected(self):
        write_record(self.root,'bad',tests='skipped',required_checks='[]')
        with self.assertRaisesRegex(ValueError,'BATCH_REQUIRED_CHECK_BLOCKED'):build_docs.import_batch_records(self.root)
    def test_zero_required_checks_and_explicit_source_are_preserved(self):
        write_record(self.root,'none',tests='skipped',required_checks='[]',extra='skip_reason: 所有非必需项显式关闭\nskip_source: verified-config')
        record=build_docs.import_batch_records(self.root)['none'];self.assertEqual(record['required_checks'],[]);self.assertEqual(record['skip_source'],'verified-config')
    def test_required_check_missing_environment_remains_blocked(self):
        write_record(self.root,'bad',tests='skipped',required_checks='["integration"]',extra='skip_reason: 无运行环境\nskip_source: config')
        with self.assertRaisesRegex(ValueError,'BATCH_REQUIRED_CHECK_BLOCKED'):build_docs.import_batch_records(self.root)
    def test_fail_cannot_close_clean_or_fixed(self):
        write_record(self.root,'bad',tests='fail',verdict='fixed')
        with self.assertRaisesRegex(ValueError,'BATCH_FAILED_CHECKS'):build_docs.import_batch_records(self.root)

class ReleaseTests(unittest.TestCase):
    def test_current_release_ships_regression(self):
        self.assertEqual(hc.VERSION,'3.11.3');self.assertIn('test_release_1_6_1_tests.py',install_project.TESTS)

if __name__=='__main__':unittest.main()
