#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.10.0 回归套件：构建缓存与非系统盘临时目录、桥接代记审查结论、审查自动重试加备用审查模型。
1) `buildCache.rootDir` 留空时一切照旧；配置后每个原生运行得到自己的缓存槽位（per_slot，最低空闲号）或共享目录（shared），
   构建工具环境变量与 TEMP/TMP/TMPDIR 指向缓存根，运行结束回收自己的临时目录，缓存根非法（与工作目录重叠）时拒绝派发；
2) 审查员回复末尾的 `review-verdict` 围栏经 10 条护栏后由桥接代记 pass 或 rework，任何一条不满足都不记，已有记录时沿用，
   纯文字结论仍需人工确认；托管版提示词给出围栏样例，控制台复制版不变；
3) 自动流水线里审查缺记录、异常退出或超时时，同一任务同一 head 严格重试一次（配了备用审查模型就换它），控制台能配置。
Rust 侧的路径逃逸、哨兵、清扫、槽位、心跳和重试判定另有单元测试。
"""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import hc, SCRIPTS
from test_release_3_4 import RealGitConsoleFixture, _http_req, _start_bridge_server, _stop_bridge_server, _write_cross_platform_cli
from test_release_3_9_14 import compile_text
import test_release_2_3_prompts as prompts
import test_release_3_2 as fixtures
import bridge
import install_project
import review_reply
import workflow_data
import workflow_state

BLOCK_FENCE = '```review-verdict'

CACHE_SHIM = """
import json, os, sys, time
TRACE = __TRACE__
args = sys.argv[1:]
if '--profile' in args and 'acp' in args:
    sid = 'dsh-cache-1'
    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
        msg = json.loads(raw)
        mid = msg.get('id')
        mth = msg.get('method')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': 1, 'agentInfo': {'version': '0.2.2-rc.5'}}}), flush=True)
        elif mth == 'session/new':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {
                'sessionId': sid,
                'configOptions': [
                    {'id': 'model', 'category': 'model', 'currentValue': '["magpie","auto/gpt-6.2-sol"]', 'options': [
                        {'group': 'magpie', 'name': 'Magpie', 'options': [{'value': '["magpie","auto/gpt-6.2-sol"]', 'name': 'auto/gpt-6.2-sol'}]}
                    ]},
                    {'id': 'reasoning_effort', 'category': 'thought_level', 'currentValue': 'medium', 'options': [{'value': 'medium'}, {'value': 'high'}]}
                ]
            }}), flush=True)
        elif mth == 'session/set_config_option':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'configOptions': [
                {'id': 'reasoning_effort', 'category': 'thought_level', 'currentValue': 'medium', 'options': [{'value': 'medium'}, {'value': 'high'}]}
            ]}}), flush=True)
        elif mth == 'session/prompt':
            seen = {k: os.environ.get(k) for k in ('CARGO_TARGET_DIR', 'TEMP', 'TMP', 'TMPDIR', 'GOCACHE')}
            with open(os.path.join(TRACE, 'env-%d.json' % os.getpid()), 'w', encoding='utf-8') as handle:
                json.dump(seen, handle)
            try:
                hold = float(open(os.path.join(TRACE, 'hold.txt'), encoding='utf-8').read().strip() or 0)
            except OSError:
                hold = 0
            time.sleep(hold)
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': 'end_turn'}}), flush=True)
        elif mth == 'session/close':
            break
    sys.exit(0)
sys.exit(0)
"""

ROUTES = {role: {'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'xhigh'} for role in ('impl', 'resume', 'review', 'bug')}


@unittest.skipUnless(shutil.which('node'), 'needs node')
class Release3100PromptTests(unittest.TestCase):
    def modes(self):
        for mode, state, expression, _ in prompts.MODES:
            yield mode, prompts.in_state(prompts.cited(), **state), expression

    def test_the_hosted_review_prompt_asks_for_the_verdict_block_with_a_sample(self):
        for mode, data, expression in self.modes():
            if mode not in ('首次代码审查', '返工复核'):
                continue
            with self.subTest(mode=mode):
                text = compile_text(data, expression, True)
                row = next(line for line in prompts.section(text)['完成证据'].splitlines() if line.startswith('CODE_REVIEW'))
                self.assertIn(BLOCK_FENCE, row)
                self.assertIn('"verdict":"pass"', row)
                self.assertIn('"checks":[{"cmd":', row)
                self.assertIn('"reworkItems":[]', row)
                self.assertIn('record-review', row)
                self.assertIn(str(data['runtime']['tasks']['M1-T1']['binding']['head'])[:12], row)
                self.assertLessEqual(len(text), prompts.LIMITS['review'])

    def test_the_console_copy_and_the_other_modes_keep_the_record_review_command(self):
        for mode, data, expression in self.modes():
            with self.subTest(mode=mode):
                manual = compile_text(data, expression, False)
                self.assertNotIn(BLOCK_FENCE, manual)
                if mode in ('首次代码审查', '返工复核', '已落地复验'):
                    row = next(line for line in prompts.section(manual)['完成证据'].splitlines() if line.startswith('CODE_REVIEW'))
                    self.assertIn('record-review --task M1-T1 --verdict', row)
                if mode == '已落地复验':
                    self.assertNotIn(BLOCK_FENCE, compile_text(data, expression, True))


class Release3100VerdictBlockTests(unittest.TestCase):
    def test_a_well_formed_block_is_read_and_cut_out_of_the_rest_of_the_reply(self):
        text = '看完了。\n' + BLOCK_FENCE + '\n{"verdict":"pass","head":"3784562baedb","summary":"ok","checks":[{"cmd":"cargo test","exit":0}],"evidence":["src/a.rs:10 要点"],"reworkItems":[]}\n```\n'
        parsed = review_reply.parse_reply(text)
        block = parsed['verdict_block']
        self.assertTrue(block['ok'], block)
        self.assertEqual((block['verdict'], block['head'], block['checks']), ('pass', '3784562baedb', [{'cmd': 'cargo test', 'exit': 0}]))
        self.assertEqual((parsed['signal'], parsed['verdicts'], parsed['fences']), ('none', [], ''))
        self.assertNotIn('review-verdict', parsed['clean'])

    def test_malformed_blocks_say_why(self):
        def block(body):
            return review_reply.extract_verdict_block(BLOCK_FENCE + '\n' + body + '\n```\n')
        good = {'verdict': 'pass', 'head': 'a' * 12, 'checks': [{'cmd': 'x', 'exit': 0}], 'evidence': [], 'reworkItems': []}
        self.assertFalse(review_reply.extract_verdict_block('没有围栏')['present'])
        cases = {
            'VERDICT_BLOCK_NOT_JSON': '{oops',
            'VERDICT_BLOCK_NOT_OBJECT': '[1]',
            'VERDICT_BLOCK_VERDICT_INVALID': json.dumps(dict(good, verdict='doc-issue')),
            'VERDICT_BLOCK_HEAD_INVALID': json.dumps(dict(good, head='abc')),
            'VERDICT_BLOCK_CHECK_INVALID': json.dumps(dict(good, checks=[{'cmd': 'x', 'exit': '0'}])),
            'VERDICT_BLOCK_EVIDENCE_INVALID': json.dumps(dict(good, evidence=[1])),
            'VERDICT_BLOCK_TOO_LARGE': json.dumps(dict(good, summary='x' * 20000)),
        }
        for reason, body in cases.items():
            with self.subTest(reason=reason):
                result = block(body)
                self.assertEqual((result['present'], result['ok'], result['reason']), (True, False, reason))
        two = BLOCK_FENCE + '\n' + json.dumps(good) + '\n```\n' + BLOCK_FENCE + '\n' + json.dumps(dict(good, verdict='rework')) + '\n```\n'
        self.assertEqual(review_reply.extract_verdict_block(two)['reason'], 'VERDICT_BLOCK_CONFLICT')
        same = BLOCK_FENCE + '\n' + json.dumps(good) + '\n```\n' + BLOCK_FENCE + '\n' + json.dumps(dict(good, summary='again')) + '\n```\n'
        self.assertEqual(review_reply.extract_verdict_block(same)['summary'], 'again')


class Release3100VerdictIngestTests(unittest.TestCase):
    setUp = fixtures.AssembledEvidenceTests.setUp
    review = fixtures.AssembledEvidenceTests.review

    def block(self, **changes):
        data = dict(verdict='pass', head=self.head[:12], summary='ok', checks=[{'cmd': 'cargo test', 'exit': 0}],
                    evidence=['src/task-1.ts:1 echo 原样返回输入'], reworkItems=[])
        data.update(changes)
        return BLOCK_FENCE + '\n' + json.dumps(data, ensure_ascii=False) + '\n```\n'

    def handoff(self, reply, **options):
        path = Path(self.temp.name) / 'reply.txt'
        path.write_text(reply, encoding='utf-8')
        options.setdefault('allow_ingest', True)
        options.setdefault('exit_code', 0)
        return bridge._kernel_review_handoff(self.docs, 'M1-T1', 'run-x', str(path), **options)

    def records(self):
        return workflow_state.read_code_reviews(self.task_docs)['records']

    def refusal(self, reply, exit_code=0, cur=None, parsed_changes=None):
        parsed = review_reply.parse_reply(reply)
        parsed.update(parsed_changes or {})
        return bridge._verdict_ingest_refusal(parsed, parsed['verdict_block'], self.head, self.worktree, cur or {}, exit_code)

    def test_a_clean_pass_block_is_recorded_for_the_reviewer(self):
        out = self.handoff('审查完毕。\n' + self.block())
        self.assertEqual((out['action'], out['source'], out['verdict']), ('ingested', 'review-verdict', 'pass'), out)
        record, = self.records()
        self.assertEqual((record['verdict'], record['round'], record['head'], record['reworkItems']), ('pass', 1, self.head, []))
        self.assertTrue(all(item.startswith('[review-verdict] ') for item in record['evidence']))
        self.assertIn('cargo test 退出码 0', record['evidence'][-1])
        # The same reply again finds the record and records nothing more.
        again = self.handoff('审查完毕。\n' + self.block())
        self.assertEqual((again['action'], again['recordId']), ('recorded', record['recordId']))
        self.assertEqual(len(self.records()), 1)

    def test_a_rework_block_is_recorded_with_its_items(self):
        out = self.handoff(self.block(verdict='rework', checks=[{'cmd': 'cargo test', 'exit': 101}], reworkItems=['1. 空输入没有测试 src/task-1.ts:1']))
        self.assertEqual((out['action'], out['verdict'], out['itemCount']), ('ingested', 'rework', 1), out)
        self.assertEqual(self.records()[0]['reworkItems'], ['1. 空输入没有测试 src/task-1.ts:1'])

    def test_a_record_the_reviewer_made_is_reused(self):
        made = self.review(verdict='pass')
        out = self.handoff(self.block())
        self.assertEqual((out['action'], out['recordId']), ('recorded', made['recordId']))
        self.assertEqual(len(self.records()), 1)

    def test_every_guard_refuses_and_records_nothing(self):
        stray = self.worktree / 'stray.txt'
        cases = [
            ('1 exit code', self.block(), dict(exit_code=1), 'RUN_NOT_CLEAN_EXIT'),
            ('2 head', self.block(head='deadbeefdead'), {}, 'HEAD_MISMATCH'),
            ('3 conflicting text verdict', self.block() + '\nVERDICT: rework\n', {}, 'CONFLICTING_TEXT_VERDICT'),
            ('4 failed check', self.block(checks=[{'cmd': 'cargo test', 'exit': 101}]), {}, 'FAILED_CHECK_WITH_PASS'),
            ('5 no check', self.block(checks=[]), {}, 'NO_CHECK_EVIDENCE'),
            ('6 no located evidence', self.block(evidence=['看起来没问题']), {}, 'NO_LOCATED_EVIDENCE'),
            ('7 rework items on a pass', self.block(reworkItems=['1. 还有问题']), {}, 'PASS_WITH_REWORK_ITEMS'),
            ('8 rework without items', self.block(verdict='rework'), {}, 'REWORK_WITHOUT_ITEMS'),
            ('9 doc-issue is never recorded', self.block(verdict='doc-issue'), {}, 'VERDICT_BLOCK_VERDICT_INVALID'),
            ('10 not json', BLOCK_FENCE + '\n{oops\n```\n', {}, 'VERDICT_BLOCK_NOT_JSON'),
        ]
        for name, reply, options, reason in cases:
            with self.subTest(name):
                out = self.handoff(reply, **options)
                self.assertEqual((out['action'], out['reason']), ('declined', reason), out)
                self.assertEqual(self.records(), [])
        with self.subTest('11 dirty worktree'):
            stray.write_text('x', encoding='utf-8')
            self.addCleanup(lambda: stray.exists() and stray.unlink())
            out = self.handoff(self.block())
            self.assertEqual((out['action'], out['reason']), ('declined', 'WORKTREE_DIRTY'), out)
            self.assertEqual(self.records(), [])

    def test_guards_that_need_a_crafted_state(self):
        landed = self.refusal(self.block(), cur={'githubState': 'MERGED'})
        self.assertEqual(landed, 'LANDED_AUDIT')
        self.assertEqual(self.refusal(self.block(), parsed_changes={'fences': '1. 返工条目'}), 'REWORK_CONTENT_WITH_PASS')
        self.assertEqual(self.refusal(self.block(), parsed_changes={'rework_prompt': '先改'}), 'REWORK_CONTENT_WITH_PASS')
        self.assertEqual(self.refusal('没有围栏'), 'NO_VERDICT_BLOCK')
        self.assertEqual(self.refusal(self.block()), '')
        self.assertEqual(self.refusal(self.block(verdict='rework', reworkItems=['1. x'])), '')

    def test_without_permission_or_a_block_nothing_is_recorded(self):
        out = self.handoff(self.block(), allow_ingest=False)
        self.assertEqual(out['action'], 'none')
        out = self.handoff('审查：VERDICT: pass\n')
        self.assertEqual((out['action'], out['textVerdict']), ('text-verdict', 'pass'))
        out = self.handoff('审查：VERDICT: pass\n', allow_ingest=False, exit_code=None)
        self.assertEqual(out['action'], 'text-verdict')
        self.assertEqual(self.records(), [])

    def test_a_stale_head_in_the_record_layer_is_declined_not_raised(self):
        out = self.handoff(self.block())
        self.assertEqual(out['action'], 'ingested')
        workflow_state.refresh_runtime(self.task_docs, 'after-ingest')
        self.assertEqual(len(self.records()), 1)


class Release3100BuildCacheTests(RealGitConsoleFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def start(self, tdir, hold='0'):
        trace = tdir / 'trace'
        trace.mkdir()
        (trace / 'hold.txt').write_text(hold, encoding='utf-8')
        bins = tdir / 'bins'
        bins.mkdir()
        shim = _write_cross_platform_cli(bins, 'dsh', CACHE_SHIM.replace('__TRACE__', json.dumps(str(trace))))
        env = self._base_env(tdir, UNATTENDED_AGENT_BIN_DSH=str(shim))
        env.pop('UNATTENDED_BUILD_CACHE_ROOT', None)
        proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, self.doc, tdir / 'ready.json', env)
        _http_req(port, 'POST', '/api/config', post_h, {'roleRoutes': ROUTES})
        return trace, env, proc, port, get_h, post_h

    @staticmethod
    def config(port, post_h, patch=None):
        status, _, body = _http_req(port, 'POST', '/api/config', post_h, patch or {})
        assert status == 200, body
        return body

    @staticmethod
    def runs(port, get_h):
        return _http_req(port, 'GET', '/api/state', get_h)[2]['runs']

    def dispatch(self, port, post_h, task):
        body = {'taskId': task, 'role': 'bug', 'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'xhigh',
                'customPrompt': 'PROMPT', 'customCwd': str(self.project)}
        return _http_req(port, 'POST', '/api/dispatch', post_h, body)

    def wait_done(self, port, get_h, run_ids, seconds=90):
        deadline = time.time() + seconds
        while time.time() < deadline:
            runs = {r['runId']: r for r in self.runs(port, get_h)}
            if all(runs.get(i, {}).get('phase') not in (None, 'preparing', 'running', 'verifying') for i in run_ids):
                return [runs[i] for i in run_ids]
            time.sleep(0.3)
        raise AssertionError('runs did not finish: ' + json.dumps(self.runs(port, get_h), ensure_ascii=False)[:2000])

    @staticmethod
    def seen(trace):
        return [json.loads(p.read_text(encoding='utf-8')) for p in sorted(trace.glob('env-*.json'))]

    def test_per_slot_gives_each_live_run_its_own_cache_and_cleans_the_temp_dir(self):
        with tempfile.TemporaryDirectory(prefix='ur-3100-slots-') as tmp:
            tdir = Path(tmp).resolve()
            root = tdir / 'cache'
            trace, _, proc, port, get_h, post_h = self.start(tdir, hold='4')
            try:
                config = self.config(port, post_h, {'buildCache': {'rootDir': str(root), 'mode': 'per_slot'}})
                self.assertEqual((config['buildCache']['rootDir'], config['buildCache']['mode'], config['reviewIngest']), (str(root), 'per_slot', 'on'))
                first = self.dispatch(port, post_h, 'M1-T1')
                second = self.dispatch(port, post_h, 'M1-T2')
                self.assertEqual((first[0], second[0]), (200, 200), (first, second))
                done = self.wait_done(port, get_h, [first[2]['runId'], second[2]['runId']])
                self.assertEqual(sorted(r['cacheSlot'] for r in done), [1, 2], done)
                self.assertTrue(all(r['phase'] == 'completed' for r in done), done)
                env_files = self.seen(trace)
                self.assertEqual(len(env_files), 2)
                targets = sorted(Path(e['CARGO_TARGET_DIR']) for e in env_files)
                self.assertEqual([t.name for t in targets], ['cargo-target', 'cargo-target'])
                self.assertEqual(sorted(t.parent.name for t in targets), ['slot-1', 'slot-2'])
                self.assertEqual(len({t.parent.parent for t in targets}), 1)
                self.assertEqual(targets[0].parent.parent.parent, root)
                for e in env_files:
                    self.assertEqual({e['TEMP'], e['TMP'], e['TMPDIR']}, {e['TEMP']})
                    self.assertEqual(Path(e['TEMP']).parent.parent, root / 'tmp')
                    self.assertTrue(Path(e['TEMP']).name.startswith('run-'))
                    self.assertFalse(Path(e['TEMP']).exists(), 'the run temp dir is removed when the run ends')
                self.assertTrue((root / '.unattended-cache').is_file())
                self.assertEqual(list(root.glob('tmp/*/run-*')), [])
                # A later run takes the lowest free slot again.
                third = self.dispatch(port, post_h, 'M1-T3')
                self.assertEqual(self.wait_done(port, get_h, [third[2]['runId']])[0]['cacheSlot'], 1)
                prompt = Path(done[0]['promptFile']).read_text(encoding='utf-8')
                self.assertIn('构建缓存', prompt)
                self.assertIn('不要另设 CARGO_TARGET_DIR', prompt)
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_shared_mode_uses_one_directory_and_no_slot(self):
        with tempfile.TemporaryDirectory(prefix='ur-3100-shared-') as tmp:
            tdir = Path(tmp).resolve()
            root = tdir / 'cache'
            trace, _, proc, port, get_h, post_h = self.start(tdir, hold='3')
            try:
                _http_req(port, 'POST', '/api/config', post_h, {'buildCache': {'rootDir': str(root), 'mode': 'shared', 'tools': ['cargo', 'go']}})
                first = self.dispatch(port, post_h, 'M1-T1')
                second = self.dispatch(port, post_h, 'M1-T2')
                done = self.wait_done(port, get_h, [first[2]['runId'], second[2]['runId']])
                self.assertTrue(all(r.get('cacheSlot') is None and r['cacheDir'].endswith('shared') for r in done), done)
                env_files = self.seen(trace)
                self.assertEqual(len({e['CARGO_TARGET_DIR'] for e in env_files}), 1)
                self.assertTrue(env_files[0]['CARGO_TARGET_DIR'].endswith('shared' + os.sep + 'cargo-target') or env_files[0]['CARGO_TARGET_DIR'].endswith('shared/cargo-target'))
                self.assertTrue(env_files[0]['GOCACHE'].endswith('go-build'))
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_nothing_changes_while_no_root_is_configured(self):
        with tempfile.TemporaryDirectory(prefix='ur-3100-off-') as tmp:
            tdir = Path(tmp).resolve()
            trace, env, proc, port, get_h, post_h = self.start(tdir)
            try:
                run = self.dispatch(port, post_h, 'M1-T1')
                done = self.wait_done(port, get_h, [run[2]['runId']])[0]
                self.assertTrue('cacheSlot' not in done and 'cacheDir' not in done, done)
                seen, = self.seen(trace)
                self.assertEqual(seen['CARGO_TARGET_DIR'], env.get('CARGO_TARGET_DIR'))
                self.assertEqual(seen['TEMP'], env.get('TEMP'))
                self.assertNotIn('构建缓存', Path(done['promptFile']).read_text(encoding='utf-8'))
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_a_root_that_overlaps_the_work_is_refused_and_no_run_starts(self):
        with tempfile.TemporaryDirectory(prefix='ur-3100-bad-') as tmp:
            tdir = Path(tmp).resolve()
            trace, _, proc, port, get_h, post_h = self.start(tdir)
            try:
                before = len(self.runs(port, get_h))
                for bad in (str(self.project), str(self.project.parent), 'relative/cache'):
                    with self.subTest(root=bad):
                        _http_req(port, 'POST', '/api/config', post_h, {'buildCache': {'rootDir': bad}})
                        status, _, body = self.dispatch(port, post_h, 'M1-T1')
                        self.assertNotEqual(status, 200, body)
                        self.assertIn('BUILD_CACHE_ROOT_INVALID', json.dumps(body, ensure_ascii=False))
                        self.assertEqual(len(self.runs(port, get_h)), before)
                self.assertEqual(self.seen(trace), [])
            finally:
                _stop_bridge_server(proc, port, post_h)

    def test_the_console_settings_round_trip_and_reject_what_they_must(self):
        with tempfile.TemporaryDirectory(prefix='ur-3100-cfg-') as tmp:
            tdir = Path(tmp).resolve()
            _, _, proc, port, get_h, post_h = self.start(tdir)
            try:
                config = self.config(port, post_h)
                self.assertEqual((config['buildCache']['rootDir'], config['reviewIngest']), ('', 'on'))
                self.assertNotIn('fallbackReviewRoute', config)
                route = {'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'high'}
                config = self.config(port, post_h, {'fallbackReviewRoute': route, 'reviewIngest': 'off',
                                     'buildCache': {'mode': 'bogus', 'tools': ['cargo', ' '], 'slotGc': True, 'maxSlotBytes': 1048576}})
                self.assertEqual(config['fallbackReviewRoute'], route)
                self.assertEqual(config['reviewIngest'], 'off')
                self.assertNotIn('mode', config['buildCache'])
                self.assertEqual((config['buildCache']['tools'], config['buildCache']['slotGc'], config['buildCache']['maxSlotBytes']), (['cargo'], True, 1048576))
                config = self.config(port, post_h, {'fallbackReviewRoute': None, 'reviewIngest': 'maybe'})
                self.assertNotIn('fallbackReviewRoute', config)
                self.assertEqual(config['reviewIngest'], 'on')
            finally:
                _stop_bridge_server(proc, port, post_h)


class Release3100ConsoleTests(unittest.TestCase):
    def test_the_console_offers_the_cache_root_the_fallback_review_model_and_the_ingest_switch(self):
        if SCRIPTS.name != 'scripts':
            self.skipTest('source layout only')
        text = (SCRIPTS / 'console.js').read_text(encoding='utf-8')
        for token in ('renderBuildCachePanel', 'data-bcfield="rootDir"', 'data-bcfield="mode"', 'data-bcfield="reviewIngest"',
                      'renderRoleSelector("fallbackReview"', 'b-fallback-set', 'b-fallback-clear', 'fallbackReviewRoute'):
            self.assertIn(token, text)
        if shutil.which('node'):
            import subprocess
            done = subprocess.run(['node', '-e', "new Function(require('fs').readFileSync(process.argv[1],'utf8'))", str(SCRIPTS / 'console.js')], capture_output=True)
            self.assertEqual(done.returncode, 0, done.stderr)


class Release3100VersionTests(unittest.TestCase):
    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_10_0.py', install_project.TESTS)
        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        self.assertIn('version: "3.11.3"', (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig'))
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.10.0（2026-12-13）', zh_hist)
        for token in ('buildCache', 'UNATTENDED_BUILD_CACHE_ROOT', 'review-verdict', 'fallbackReviewRoute', '.unattended-cache'):
            self.assertIn(token, zh_hist)
        self.assertIn('version = "3.11.3"', (skill_root / 'native/bridge/Cargo.toml').read_text(encoding='utf-8'))
        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            self.assertIn('version: "3.11.3"', (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig'))
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.10.0 (2026-12-13)', en_hist)
            for token in ('buildCache', 'UNATTENDED_BUILD_CACHE_ROOT', 'review-verdict', 'fallbackReviewRoute', '.unattended-cache'):
                self.assertIn(token, en_hist)
        for vault in (repo_root / 'obsidian-vault/SKILL.md', repo_root / '_install/claude/obsidian-vault/SKILL.md'):
            if vault.is_file():
                self.assertIn('version: "3.11.3"', vault.read_text(encoding='utf-8-sig'))


if __name__ == '__main__':
    unittest.main()
