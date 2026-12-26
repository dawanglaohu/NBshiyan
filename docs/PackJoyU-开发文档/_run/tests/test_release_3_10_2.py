#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.10.2 回归套件：内核回复体积与读取上限、批次收口提示词去重、devin 周额度耗尽的分类。
1) `prepare-and-compile` 不再把整份快照夹在回复里（`--no-snapshot`，快照另走 `snapshot` 调用），回复只剩提示词和身份字段；
2) 批次收口提示词里，多个任务共享的同一前置只展开一次代码位置（最多 16 处，其余指向 `$DOCS/图谱/任务/<ID>.md`），
   同一条款在后一个任务里写成“与某任务相同”；实施提示词等其他角色不受影响；
3) 桥接读内核标准输出的上限是 4 MiB，触顶返回 `KERNEL_STDOUT_TRUNCATED` 而不是半截 JSON；解析失败的预览不超过 240 字节（Rust 单测）；
4) “Your weekly usage quota has been exhausted” 归 `AGENT_BILLING`：第一次出现就暂停自动推进，不计入连续失败。
"""
import copy
import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import hc, SCRIPTS
from test_release_3_4 import RealGitConsoleFixture, _http_req, _start_bridge_server, _stop_bridge_server, _write_cross_platform_cli
from test_release_3_9_11 import ERROR_SHIM, ROUTES
import test_release_2_3_prompts as prompts
import test_release_3_2 as fixtures
import bridge
import install_project

BASE_REFS = 40


def batch_fixture(landed=True, dependents=('M1-T2', 'M1-T3')):
    """M1-T0 with many code locations, and tasks that all depend on it (they land in the second batch layer)."""
    data = prompts.prompt_fixture()
    base = data['data']['tasks'][0]
    dep = copy.deepcopy(base)
    dep.update(id='M1-T0', title='底座', deps=[],
               codeRefs=['- `src/base.rs:%d` — 代码位置说明 %d，写得足够长以便统计字节数，写得足够长以便统计字节数。' % (i, i) for i in range(1, BASE_REFS + 1)])
    data['data']['tasks'].append(dep)
    for tid in dependents:
        task = copy.deepcopy(base)
        task.update(id=tid, title='依赖底座 ' + tid, deps=['M1-T0'])
        data['data']['tasks'].append(task)
    for tid in ('M1-T0',) + tuple(dependents):
        data['handoff']['contracts'][tid] = copy.deepcopy(data['handoff']['contracts']['M1-T1'])
        data['handoff']['readiness'][tid] = copy.deepcopy(data['handoff']['readiness'].get('M1-T1', {}))
        data['handoff']['effectivePaths'][tid] = copy.deepcopy(data['handoff']['effectivePaths'].get('M1-T1', []))
        data['runtime']['tasks'][tid] = copy.deepcopy(data['runtime']['tasks']['M1-T1'])
    for tid, row in data['runtime']['tasks'].items():
        if landed or tid == 'M1-T0':
            row.update(prompts.LANDED)
    return data


@unittest.skipUnless(shutil.which('node'), 'needs node')
class Release3102BatchPromptTests(unittest.TestCase):
    def batch_text(self, **options):
        result = prompts.compile_expression(batch_fixture(**options), 'compileBatch(1)')
        self.assertEqual(result['status'], 'ready', result['diagnostics'])
        return result['text']

    def test_a_prerequisite_shared_by_several_tasks_lists_its_code_locations_once_and_capped(self):
        text = self.batch_text()
        self.assertIn('任务集合：M1-T2、M1-T3', text)
        self.assertEqual(text.count('src/base.rs:'), 16 + 1, 'sixteen locations, and the first one again in the "same as" pointer')
        self.assertIn('（另 %d 处代码位置见 $DOCS/图谱/任务/M1-T0.md）' % (BASE_REFS - 16), text)
        self.assertEqual(text.count('相同：'), 1)
        self.assertRegex(text, r'M1-T3 \| （与 M1-T2 相同：- `src/base\.rs:1` ')

    def test_the_prompt_does_not_grow_with_the_number_of_tasks_that_share_a_prerequisite(self):
        two = len(self.batch_text(dependents=('M1-T2', 'M1-T3')).encode('utf-8'))
        six = len(self.batch_text(dependents=('M1-T2', 'M1-T3', 'M1-T4', 'M1-T5', 'M1-T6', 'M1-T7')).encode('utf-8'))
        per_extra_task = (six - two) / 4
        full_copy = sum(len(('- `src/base.rs:%d` — 代码位置说明 %d，写得足够长以便统计字节数，写得足够长以便统计字节数。' % (i, i)).encode('utf-8')) for i in range(1, BASE_REFS + 1))
        self.assertLess(per_extra_task, full_copy / 4, 'an extra task adds its own rows, not another copy of the locations (%d vs %d)' % (per_extra_task, full_copy))

    def test_other_roles_still_get_every_location_of_their_prerequisites(self):
        result = prompts.compile_expression(batch_fixture(landed=False), "compileTask(taskById('M1-T2'), 'impl')")
        self.assertEqual(result['status'], 'ready', result['diagnostics'])
        self.assertEqual(result['text'].count('src/base.rs:'), 16)
        self.assertIn('（另 %d 处代码位置见 $DOCS/图谱/任务/M1-T0.md）' % (BASE_REFS - 16), result['text'])

    def test_short_rows_and_a_single_task_batch_read_as_before(self):
        text = prompts.compile_expression(batch_fixture(), 'compileBatch(0)')['text']
        self.assertNotIn('相同：', text)
        self.assertEqual(text.count('src/base.rs:'), 0)


class Release3102KernelReplyTests(unittest.TestCase):
    setUp = fixtures.AssembledEvidenceTests.setUp

    def test_prepare_and_compile_leaves_the_snapshot_out_when_asked(self):
        with_snapshot = bridge._kernel_prepare_and_compile(self.docs, 'M1-T1', 'resume')
        without = bridge._kernel_prepare_and_compile(self.docs, 'M1-T1', 'resume', with_snapshot=False)
        self.assertIn('snapshot', with_snapshot)
        self.assertNotIn('snapshot', without)
        self.assertEqual({k: v for k, v in with_snapshot.items() if k != 'snapshot'}, without)
        self.assertGreaterEqual(len(json.dumps(with_snapshot)) - len(json.dumps(without)), len(json.dumps(with_snapshot['snapshot'])) - 32)
        self.assertLess(len(json.dumps(without)), len(json.dumps(with_snapshot)))

    def test_the_kernel_op_takes_the_flag(self):
        replies = {}
        for name, extra in (('full', []), ('slim', ['--no-snapshot'])):
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                bridge.run_kernel(self.docs, 'prepare-and-compile', ['--task', 'M1-T1', '--role', 'resume'] + extra)
            replies[name] = json.loads(buffer.getvalue().strip().splitlines()[-1])
        self.assertIn('snapshot', replies['full'])
        self.assertNotIn('snapshot', replies['slim'])
        self.assertEqual(replies['slim']['status'], replies['full']['status'])
        self.assertEqual(replies['slim']['prompt'], replies['full']['prompt'])

    def test_the_batch_wrapup_reply_can_leave_the_snapshot_out_too(self):
        source = (SCRIPTS / 'bridge.py').read_text(encoding='utf-8')
        self.assertIn('with_snapshot=with_snapshot', source)
        self.assertIn("if with_snapshot:\n        out['snapshot'] = _kernel_snapshot(docs)", source)


class Release3102BillingTests(RealGitConsoleFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def test_a_weekly_quota_error_pauses_the_pipeline_at_once_as_a_billing_fault(self):
        with tempfile.TemporaryDirectory(prefix='ur-3102-quota-') as tmp:
            tdir = Path(tmp).resolve()
            trace = tdir / 'trace'
            trace.mkdir()
            (trace / 'error.txt').write_text('Your weekly usage quota has been exhausted. Visit https://app.devin.ai/settings/usage to purchase on-demand usage (trace ID: 6b2019950000000017f98acc0505bc13)', encoding='utf-8')
            bins = tdir / 'bins'
            bins.mkdir()
            shim = _write_cross_platform_cli(bins, 'dsh', ERROR_SHIM % json.dumps(str(trace)))
            env = self._base_env(tdir, UNATTENDED_AGENT_BIN_DSH=str(shim))
            proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, self.doc, tdir / 'ready.json', env)
            try:
                _http_req(port, 'POST', '/api/config', post_h, {'roleRoutes': ROUTES})
                _http_req(port, 'POST', '/api/autopilot/start', post_h, {'maxConcurrency': 1})
                deadline = time.time() + 120
                state = None
                while time.time() < deadline:
                    state = _http_req(port, 'GET', '/api/state', get_h)[2]
                    if not state['autopilot']['active'] and state['autopilot'].get('pausedReason'):
                        break
                    time.sleep(0.4)
                runs = list(state['runs'])
                self.assertEqual(len(runs), 1, [(r['runId'], r['phase']) for r in runs])
                self.assertEqual(runs[0]['phase'], 'failed', runs[0])
                self.assertTrue(runs[0]['summaryLine'].startswith('AGENT_BILLING: '), runs[0]['summaryLine'])
                self.assertIn('weekly usage quota has been exhausted', runs[0]['summaryLine'])
                self.assertNotIn('6b2019950000000017f98acc0505bc13', runs[0]['summaryLine'])
                ap = state['autopilot']
                self.assertEqual(ap['consecutiveFailures'], 0, ap)
                self.assertTrue(ap['pausedReason'].startswith('AGENT_BILLING: '), ap['pausedReason'])
                self.assertIn('不计入连续失败', ap['pausedReason'])
            finally:
                _stop_bridge_server(proc, port, post_h)


class Release3102VersionTests(unittest.TestCase):
    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_10_2.py', install_project.TESTS)
        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        self.assertIn('version: "3.11.3"', (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig'))
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.10.2（2026-12-14）', zh_hist)
        for token in ('KERNEL_STDOUT_TRUNCATED', '4 MiB', '--no-snapshot', 'AGENT_BILLING', 'usage quota has been exhausted', '240'):
            self.assertIn(token, zh_hist)
        self.assertIn('version = "3.11.3"', (skill_root / 'native/bridge/Cargo.toml').read_text(encoding='utf-8'))
        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            self.assertIn('version: "3.11.3"', (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig'))
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.10.2 (2026-12-14)', en_hist)
            for token in ('KERNEL_STDOUT_TRUNCATED', '4 MiB', '--no-snapshot', 'AGENT_BILLING', 'usage quota has been exhausted', '240'):
                self.assertIn(token, en_hist)
        for vault in (repo_root / 'obsidian-vault/SKILL.md', repo_root / '_install/claude/obsidian-vault/SKILL.md'):
            if vault.is_file():
                self.assertIn('version: "3.11.3"', vault.read_text(encoding='utf-8-sig'))


if __name__ == '__main__':
    unittest.main()
