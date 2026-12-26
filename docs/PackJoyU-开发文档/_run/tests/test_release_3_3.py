#!/usr/bin/env python3
"""3.3.0 回归：前端样式台账与探针、前台拆文件与交接台脉络视图、代码邻域与 P2-12。"""
import contextlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import fixture, hc, review, SCRIPTS
import build_docs
import install_project
import stage
import test_prompt_routing as routing


class FrontendConsistencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)

    browser = routing.PromptRoutingTests.browser
    run_node = routing.PromptRoutingTests.run_node

    def test_stage_s5_prompts_frontend_foundation_and_ledger(self):
        self.assertIn('_run/style-ledger.json', stage.PROMPTS['S5'])
        self.assertIn('foundationTask', stage.PROMPTS['S5'])

    def test_review_x23_warns_only_when_multiple_frontend_tasks_skip_foundation(self):
        with tempfile.TemporaryDirectory(prefix='x23-') as tmp:
            doc = fixture(Path(tmp))
            hc.source_file(doc, 11)[0].write_text(
                '# UI\n\nregister 判定：product\n\n```css\n:root { --ink: #111; }\n```\n\n'
                '### 间距与容器契约\n\nDENSITY 8\n', encoding='utf-8')
            pres = hc.read_json(doc / '_run/presentation.json')
            pres['handoff']['design'] = {
                'register': 'product', 'style': 'ink', 'tokens': '--ink:#111',
                'components': 'Button', 'spacing': 'D8', 'foundationTask': 'M1-T1'
            }
            pres['handoff']['capabilities'] = ['frontend']
            hc.write_json(doc / '_run/presentation.json', pres)
            # M1-T1、M1-T2 均为 frontend，且 19 节默认 M1-T2 无依赖 -> 触发 X23 WARN（不阻断）
            tc = hc.read_json(doc / '_run/task-contracts.json')
            tc['tasks']['M1-T1']['capabilities'] = ['frontend']
            tc['tasks']['M1-T2']['capabilities'] = ['frontend']
            hc.write_json(doc / '_run/task-contracts.json', tc)
            rep = review.review(str(doc))
            x23 = [i for i in rep.items if i['code'] == 'X23']
            self.assertEqual(len(x23), 1)
            self.assertEqual(x23[0]['level'], 'WARN')
            # 让 M1-T2 依赖 M1-T1 后 X23 消失
            t19 = hc.source_file(doc, 19)[0]
            t19.write_text(t19.read_text(encoding='utf-8').replace('| M1-T2 | 校验第2组字符串长度 | M1 | 无 |',
                                                                   '| M1-T2 | 校验第2组字符串长度 | M1 | M1-T1 |'),
                           encoding='utf-8')
            rep2 = review.review(str(doc))
            self.assertEqual([i for i in rep2.items if i['code'] == 'X23'], [])

    def test_style_card_and_components_injected_for_non_foundation_frontend_tasks(self):
        p = routing.payload_for('M1-T1', 'M1-T2', deps={'M1-T2': ['M1-T1']})
        routing.set_frontend(p, 'M1-T1', 'M1-T2')
        p['styleLedger'] = {
            'schemaVersion': 2,
            'foundationTask': 'M1-T1',
            'card': 'register=product; slug=catalog-slug | tokens: --ink=#14181d; --accent=#3a4e7a',
            'tokensCount': 2,
            'components': [{'name': 'Button', 'path': 'src/Button.tsx', 'states': ['default', 'disabled']}],
            'densityWaivers': {'dashboard': {'lines': ['D3'], 'reason': '双栏留白'}}
        }
        t1 = self.browser(p)['tasks']['M1-T1']['implementation']
        p['runtime']['tasks']['M1-T1']['status'] = 'done'
        p['runtime']['tasks']['M1-T1']['githubState'] = 'MERGED'
        t2 = self.browser(p)['tasks']['M1-T2']['implementation']
        self.assertIn('本任务为设计基座：落 token 与基础组件后登记进', t1)
        self.assertIn('样式卡（按基座 M1-T1 落地）', t2)
        self.assertIn('已有组件清单', t2)
        self.assertIn('Button(src/Button.tsx:default/disabled)', t2)
        self.assertIn('style_probe.js', t2)
        self.assertIn('--waivers', t2)
        self.assertIn('不重新搜索或更换slug', t2)
        self.assertIn('既定slug=catalog-slug', t2)

    def test_build_style_ledger_caps_card_length(self):
        with tempfile.TemporaryDirectory(prefix='ledger-cap-') as tmp:
            doc = fixture(Path(tmp))
            (doc / '_run/style-ledger.json').write_text(json.dumps({
                'schemaVersion': 2, 'foundationTask': 'M1-T1',
                'tokens': [{'name': '--tok-%02d' % i, 'value': '#1122%02d' % i, 'category': 'color'} for i in range(40)],
                'components': [{'name': 'Card', 'path': 'src/Card.tsx', 'states': ['default']}],
                'forbidden': ['禁止内联颜色']
            }, ensure_ascii=False), encoding='utf-8')
            sl = build_docs.build_style_ledger(doc, {'handoff': {'design': {'register': 'product', 'style': 'ink'}}})
            self.assertIsNotNone(sl)
            self.assertLessEqual(len(sl['card']), 1200)
            self.assertEqual(sl['tokensCount'], 40)


class ProbesTests(unittest.TestCase):
    def node(self, script, args=(), env=None):
        import os
        return subprocess.run(['node'] + list(args) + ([] if script is None else ['-e', script]),
                              text=True, encoding='utf-8', capture_output=True, timeout=60,
                              env=dict(os.environ, **(env or {})))

    def test_style_probe_notices_clusters_waivers_and_non_blocking_cli(self):
        sp = SCRIPTS / 'style_probe.js'
        self.assertEqual(self.node(None, args=['--check', str(sp)]).returncode, 0)
        script = r"""
const p = require(%s);
const out = p.evaluateStyles([
  {path: 'main > a', color: '#14181d', backgroundColor: '#ffffff', fontSize: '15px', borderRadius: '4px'},
  {path: 'main > b', color: '#991b1b', fontSize: '14px', borderRadius: '6px'},
  {path: 'main > c', color: '#161a20', fontSize: '16px'},
  {path: 'main > d', color: '#181d24'}
], {
  tokens: [
    {name: '--ink', value: '#14181d', category: 'color'},
    {name: '--fs', value: '15px', category: 'fontSize'},
    {name: '--rad', value: '4px', category: 'radius'}
  ],
  waivers: [{rule: 'color', value: '#ffffff', page: 'dash', reason: '卡片白底'}]
}, [], 'dash');
process.stdout.write(JSON.stringify(out));
""" % json.dumps(str(sp))
        r = self.node(script)
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertFalse(data['blocking'])
        self.assertTrue(data['pass'])
        self.assertTrue(any(n['kind'] == 'color' and n['value'] == '#991b1b' for n in data['notices']))
        self.assertTrue(any(w['kind'] == 'color' for w in data['warnings']))
        self.assertTrue(any(w['kind'] == 'fontSize' for w in data['warnings']))
        self.assertEqual([w['value'] for w in data['waived']], ['#ffffff'])

        with tempfile.TemporaryDirectory(prefix='style-cli-') as tmp:
            pw = Path(tmp) / 'pw.js'
            pw.write_text("""module.exports = {chromium: {launch: async () => ({
              newContext: async () => ({newPage: async () => ({goto: async () => {}, waitForTimeout: async () => {},
                evaluate: async () => ({probe: 'style', blocking: false, pass: true, notices: [{kind: 'color', value: '#ff0000'}], warnings: [], waived: [], summary: {notices: 1, warnings: 0, waived: 0}})}),
                close: async () => {}}), close: async () => {}})}};""", encoding='utf-8')
            res = self.node(None, args=[str(sp), 'http://127.0.0.1:9/'], env={'STYLE_PROBE_PLAYWRIGHT': str(pw)})
            # 即使有 notices 也不阻断，CLI 退出码必须为 0
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertFalse(json.loads(res.stdout)['blocking'])

    def test_density_probe_page_waivers_and_non_tailwind_reason(self):
        dp = SCRIPTS / 'density_probe.js'
        self.assertEqual(self.node(None, args=['--check', str(dp)]).returncode, 0)
        script = r"""
const dp = require(%s);
const w = dp.resolveWaivers({densityWaivers: {dash: {lines: ['D3'], reason: '对齐预留'}}}, 'dash', ['D5'], '人工标注');
const c = dp.contract({density: 8});
const v = dp.verdict({fill: 0.9, leftGap: 16, rightGap: 16, growth: [], spacingClasses: 0,
                      emptyTracks: [{wasted: 200}], gapOffenders: [], padOffenders: [], sparseBlocks: [],
                      contentFound: true, avail: {width: 1400}, interiorBand: {px: 0}}, 'work', c, false, w.lines);
process.stdout.write(JSON.stringify({w, v}));
""" % json.dumps(str(dp))
        r = self.node(script)
        self.assertEqual(r.returncode, 0, r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual(res['w']['lines'], ['D3', 'D5'])
        self.assertEqual(res['v']['D1'], 'n/a')
        self.assertFalse(res['v']['tailwindDetected'])
        self.assertEqual(res['v']['d1Reason'], 'non-tailwind-na')
        self.assertEqual(res['v']['D3'], 'waived')
        self.assertTrue(res['v']['pass'])


class FrontendSplitAndLineageTests(unittest.TestCase):
    def test_split_assets_syntax_and_installer_registration(self):
        for name in ('style_probe.js', 'reader.css', 'reader.js', 'console.js'):
            self.assertIn(name, install_project.RUNTIME)
            self.assertIn(name, hc.COMPILERS)
            self.assertTrue((SCRIPTS / name).is_file(), name)
            if name.endswith('.js'):
                res = subprocess.run(['node', '--check', str(SCRIPTS / name)], capture_output=True, text=True, encoding='utf-8')
                self.assertEqual(res.returncode, 0, res.stderr)
        html = build_docs.HTML
        self.assertNotIn('<script src="http', html)
        self.assertLess(html.index('var HO = PR.handoff || {};'), html.index('C.metrics = function(){'))
        self.assertLess(html.index('function handBody(){'), html.index('/* ── 并行窗口调度的渲染 ── */'))

    def test_console_lineage_view_helpers_and_rendering(self):
        p = routing.payload_for('M1-T1', 'M1-T2', 'M1-T3', deps={'M1-T2': ['M1-T1']})
        p['handoff']['effectivePaths'] = {
            'M1-T1': ['src/router.ts'],
            'M1-T2': ['src/pages/a.ts'],
            'M1-T3': ['src/pages/b.ts', 'src/router.ts'],
        }
        p['runtime']['tasks']['M1-T1']['status'] = 'doing'
        p['runtime']['tasks']['M1-T1']['updatedAt'] = '2026-12-02T00:00:00Z'
        script = r"""
const vm = require('vm');
const data = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const ctx = {C: {}, D: data, DT: data.data, PR: data.pres, window: {MAINTENANCE: {pendingTasks: [], needsReview: []}},
  localStorage: {getItem: () => null, setItem: () => {}}, esc: s => String(s == null ? '' : s),
  document: {querySelector: () => null, getElementById: () => null}};
vm.createContext(ctx);
vm.runInContext(data._core + '\n' + data._cons, ctx);
const hb = ctx.handBody(), sw = ctx.swimBody(), rh = ctx.renderHandoff();
process.stdout.write(JSON.stringify({
  crit: ctx.criticalIds(),
  unlock: ctx.unlockStats('M1-T1'),
  cdT2: ctx.conflictDetails('M1-T2'),
  cdT3: ctx.conflictDetails('M1-T3'),
  reasonsT2: ctx.blockerReasons('M1-T2'),
  elapT1: ctx.stateElapsed('M1-T1', Date.parse('2026-12-02T01:30:00Z')),
  hb: hb, sw: sw, rh: rh
}));
"""
        html = build_docs.HTML
        p['_core'] = html[html.index('var HO = PR.handoff || {};'):html.index('C.metrics = function(){')]
        p['_cons'] = html[html.index('function handBody(){'):html.index('C.html = function')]
        res = subprocess.run(['node', '-e', script], input=json.dumps(p, ensure_ascii=False),
                             capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertTrue(out['crit'].get('M1-T1') and out['crit'].get('M1-T2'))
        self.assertEqual(out['unlock']['count'], 1)
        self.assertEqual(out['unlock']['direct'], ['M1-T2'])
        self.assertTrue(any(x['taskId'] == 'M1-T1' and x['wiring'] for x in out['cdT3']['file']))
        self.assertTrue(any(x['taskId'] == 'M1-T2' for x in out['cdT3']['dir']))
        self.assertEqual(out['elapT1'], '1时')
        self.assertIn('class="depth">L1', out['hb'])
        self.assertIn('★ 关键', out['hb'])
        self.assertIn('解锁 1', out['hb'])
        self.assertIn('✕ 同文件', out['hb'])
        self.assertIn('△ 同目录', out['hb'])
        self.assertIn('class="reason-btn"', out['hb'])
        self.assertIn('class="tok-hint"', out['hb'])
        self.assertNotIn('不翻文档也能开工', out['rh'])


class CodeNeighbourhoodAndModuleRangeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)

    browser = routing.PromptRoutingTests.browser
    run_node = routing.PromptRoutingTests.run_node

    def test_no_legacy_two_digit_module_regex_in_scripts(self):
        for py in SCRIPTS.glob('*.py'):
            self.assertNotRegex(py.read_text(encoding='utf-8'), r'M\\d\{1,2\}', py.name)

    def test_module_and_task_above_99_and_code_neighbourhood(self):
        with tempfile.TemporaryDirectory(prefix='m100-') as tmp:
            root = Path(tmp)
            doc = fixture(root)
            (doc / '02-设计/06-系统架构与模块划分.md').write_text(
                '# 系统架构与模块划分\n\n| ID | 职责 | 依赖 |\n|---|---|---|\n| M100 | 三位模块 | 无 |\n', encoding='utf-8')
            (doc / '03-质量/13-边界问题与异常处理.md').write_text(
                '# 边界\n\n| ID | 场景 | 触发 | 期望 | 模块 |\n|---|---|---|---|---|\n| E-01 | 请求处理越界 | 请求超过最大超时时间 | 超过阈值后返回明确超时错误码与提示 | M100 |\n', encoding='utf-8')
            (doc / '04-执行/19-模块任务拆分.md').write_text(
                '# 模块任务拆分\n\n| ID | 标题 | 模块 | 依赖 | 输入 | 产出 | 验收标准 | 预估 |\n|---|---|---|---|---|---|---|---|\n'
                '| M100-T1 | 高位模块处理 | M100 | 无 | 输入 | src/m100.ts | 1) 完成（E-01） 2) 核实通过 | 1d |\n', encoding='utf-8')
            pres = hc.read_json(doc / '_run/presentation.json')
            pres['handoff']['taskPaths'] = {'M100-T1': ['src/m100.ts']}
            hc.write_json(doc / '_run/presentation.json', pres)
            hc.write_json(doc / '_run/task-contracts.json', {'schemaVersion': 2, 'tasks': {
                'M100-T1': {'capabilities': ['types'], 'ruleIds': [], 'stage': 'integration'}
            }})
            (doc / '_run/code_graph.json').write_text(json.dumps({
                'schemaVersion': 2,
                'files': {
                    'src/m100.ts': {'imports': ['src/shared/util.ts'], 'importedBy': ['src/pages/home.ts']},
                    'src/shared/util.ts': {'imports': [], 'importedBy': ['src/m100.ts']},
                    'src/pages/home.ts': {'imports': ['src/m100.ts'], 'importedBy': []}
                }
            }), encoding='utf-8')
            rep = review.review(str(doc))
            self.assertEqual(rep.count('BLOCK'), 0, rep.items)
            from unittest import mock
            with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(sys, 'argv', ['build_docs.py', str(doc)]):
                self.assertEqual(build_docs.main(), 0)
            payload_js = (doc / 'docs-data.js').read_text(encoding='utf-8')
            payload = json.loads(payload_js[payload_js.index('{'):payload_js.rindex('}') + 1])
            self.assertEqual(payload['codeNeighbourhood']['M100-T1']['imports'], ['src/shared/util.ts'])
            self.assertEqual(payload['codeNeighbourhood']['M100-T1']['importedBy'], ['src/pages/home.ts'])
            p_m100 = routing.payload_for('M100-T1')
            p_m100['codeNeighbourhood'] = payload['codeNeighbourhood']
            out_m100 = self.browser(p_m100)
            self.assertIn('邻域｜代码依赖：导入 src/shared/util.ts；被导入 src/pages/home.ts',
                          out_m100['tasks']['M100-T1']['implementation'])


if __name__ == '__main__':
    unittest.main()
