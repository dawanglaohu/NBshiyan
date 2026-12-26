#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.11.2 回归套件：S3 stylekit->vibehub 流水线、product 容器物理剥离、X24 强制蓝图与探针反作弊加固。

覆盖 6 组核心不变量：
1) S3 stylekit -> vibehub 配合链路、build_style_ledger styleTerms 归一化/早建账本兼容，以及 S7 防教学污染；
2) 历史残留清理（density.md、HEAVY_FRONTEND=['stylekit']）、提示词瘦身、stage_collab S3 内存净化与预检，以及 ego-browser 统一；
3) product 语域物理剥离 stylekit 冲突营销容器参数（含 camelCase 键与全档位 D1 断点放大间距类）与幂等性，brand/commerce/h5 保持原样；
4) review.py X24 门禁补漏（前端项目缺 layoutBlueprint 报 BLOCK，补齐消失，纯后端/N/A 跳过）；
5) density_probe.js 反“应试 Hack”加固（colgroup/col 零误报、ROOT_OVERFLOW_MASKED、BLANKET_TEXT_TRUNCATION 与 CLI 禁豁免）；
6) 3.11.2 全仓版本一致性、双语配对、零 U+FFFD 乱码与零禁词卫生。
"""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import fixture, hc, review, SCRIPTS
import build_docs
import install_project
import skill_registry
import stage
import stage_collab
import test_prompt_routing as routing
import test_stage as stagecase


def mk_sandbox(prefix='ur-3112-'):
    """Create an isolated temp directory under %TEMP% / /tmp without invoking file deletion on exit."""
    return Path(tempfile.mkdtemp(prefix=prefix))


def sample_product_blueprint(archetype='workbench-split'):
    return {
        'archetype': archetype,
        'primaryFocus': '实时录制流监控矩阵与任务队列主面板',
        'zones': {
            'topbar': '1440/1024/390: 采集状态与全局过滤条',
            'matrix': '1440: 左侧 70% 实时行情流表；1024: 主表优先；390: 单列卡片流',
            'inspector': '1440: 右侧 30% 订阅详情抽屉；1024/390: 折叠详情面板',
        },
        'metricOwnership': {
            'topbar': ['activeStreamCount', 'dropRatePct'],
            'matrix': ['symbol', 'lastTickMs', 'throughputPerSec'],
            'inspector': ['reconnectAttempts', 'lastError'],
        },
        'surfaceTiers': {
            'canvas': '#0b0f14 深色工作台底板',
            'primary': '#111822 实时行情主表容器',
            'auxiliary': '#161f2c 侧栏诊断与过滤条',
        },
    }


def raw_marketing_stylekit_spec(slug='neo-brutalist'):
    return {
        'schemaVersion': 'stylekit-brief-v1',
        'slug': slug,
        'name': 'Neo Brutalist Workbench',
        'philosophy': '高对比粗黑描边与硬朗几何阴影，强调功能边界与直接反馈。',
        'tokens': {
            'colors': {
                'background': '#f4f0ea',
                'surface': '#ffffff',
                'ink': '#111111',
                'accent': '#ff4d00',
            },
            'typography': {
                'heading': 'Space Grotesk, sans-serif',
                'mono': 'JetBrains Mono, monospace',
            },
            'borders': {'default': '2px solid #111111'},
            'shadows': {'card': '4px 4px 0px #111111'},
            'radius': {'default': '0px'},
            'spacing': {
                'container': 'max-w-7xl mx-auto px-4 md:px-8',
                'section': 'py-12 md:py-20',
                'card': 'p-3 lg:p-6',
                'gap': {
                    'sm': 'gap-2 md:gap-4',
                    'md': 'gap-4 lg:gap-8',
                    'lg': 'gap-6 xl:gap-12',
                },
            },
            'required': [
                'border-2',
                'border-black',
                'max-w-5xl',
                'py-12',
                'gap-2',
                'md:gap-4',
            ],
        },
        'layout': {
            'pageMaxWidth': '1280px',
            'containerMaxWidth': '1100px',
            'sectionGap': '80px',
            'cardPadding': '32px',
            'grid': '12-column sharp modular grid',
        },
        'guidelines': [
            'Use 2px solid #111111 borders and hard offset shadows on interactive cards.',
            'Page max-width: 1100px centered container for hero storytelling.',
            'Section gap: 32px minimum, 80px between landing sections.',
            'Use py-12 and max-w-5xl on outer wrappers.',
        ],
        'globalCss': (
            ':root { --sk-bg: #f4f0ea; --sk-ink: #111111; --sk-accent: #ff4d00; }\n'
            '.sk-container { max-width: 1280px; margin: 0 auto; padding: 64px 32px; }\n'
            '.sk-card { border: 2px solid var(--sk-ink); box-shadow: 4px 4px 0 var(--sk-ink); }\n'
        ),
        'components': {
            'card': '<div class="sk-card border-2 border-black p-3 lg:p-6 max-w-5xl">Card</div>',
            'section': '<section class="py-12 md:py-20 px-4 lg:px-8"><div class="gap-2 md:gap-4 flex">Row</div></section>',
        },
    }


@unittest.skipUnless(shutil.which('node'), 'needs node')
class S3StylekitVibehubPipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)

    browser = routing.PromptRoutingTests.browser
    compiled = routing.PromptRoutingTests.compiled
    run_node = routing.PromptRoutingTests.run_node

    def test_s3_prompt_wires_stylekit_fetch_sanitize_and_vibehub_compact_resolve(self):
        doc = fixture(mk_sandbox('ur-3112-s3prompt-'))
        text = stage.render_prompt('S3', doc)
        for token in (
            'stylekit -> vibehub',
            'fetch-style.py',
            '_run/stylekit-spec.json',
            '--sanitize-spec',
            'vibehub.mjs resolve --query',
            '--compact',
            '_run/style-ledger.json',
            'styleTerms',
            '静默降级不阻断 S3',
            '严禁写入科普段落或外部教学链接',
        ):
            self.assertIn(token, text)

    def test_build_style_ledger_normalizes_style_terms_strips_urls_and_preserves_early_s3_card(self):
        doc = fixture(mk_sandbox('ur-3112-ledger-'))
        pres = hc.read_json(doc / '_run/presentation.json')
        pres['handoff']['capabilities'] = ['backend', 'frontend']
        pres['handoff']['design'] = {
            'register': 'product',
            'style': 'neo-brutalist',
            'tokens': ':root { --ink: #111; }',
            'components': 'Button 32px',
            'spacing': 'DENSITY 8 -> gutter 16 / gap 12 / pad 14',
        }
        hc.write_json(doc / '_run/presentation.json', pres)

        raw_terms = [
            {
                'term': 'Bento Grid',
                'definition': '模块化高密度分区的仪表盘网格，参考 [VibeHub词条](https://vibehub.dev/terms/bento) https://example.com/tutorial',
            },
            'Sticky Toolbar: 滚动时固定在视口顶部的紧凑操作栏 https://vibehub.dev/sticky',
            {'term': 'bento grid', 'definition': '大小写重复项应去重'},
            {'term': 'Skeleton Screen', 'definition': '首屏数据加载期的同构占位骨架，避免布局抖动（CLS）'},
            {'term': 'Drawer Inspector', 'definition': '不离开主列表上下文的侧边滑出详情抽屉'},
            {'term': 'Status Pill', 'definition': '承载离散运行态与语义色的小尺寸胶囊徽章'},
            {'term': 'Inline Sparkline', 'definition': '嵌入表格行内的无坐标轴微趋势折线'},
            {'term': 'Command Palette', 'definition': '键盘优先的全局动作与跳转检索面板'},
            {'term': 'Split Workbench', 'definition': '主工作面与辅助检查器按比例同屏并置的双栏台面'},
            {'term': 'Ninth Overflow Term', 'definition': '第 9 条应被 <=8 上限截断'},
            {'term': 'Tenth Overflow Term', 'definition': '第 10 条不应出现'},
        ]
        early_ledger = {
            'schemaVersion': 2,
            'styleTerms': raw_terms,
            'layoutBlueprints': {'page-main': sample_product_blueprint()},
        }
        hc.write_json(doc / '_run/style-ledger.json', early_ledger)

        compiled_ledger = build_docs.build_style_ledger(doc, pres)
        self.assertIsNotNone(compiled_ledger)
        # 早建 S3 style-ledger.json 尚无 tokens/components，card 必须为空且 tokensCount == 0
        self.assertEqual(compiled_ledger['card'], '')
        self.assertEqual(compiled_ledger['tokensCount'], 0)
        self.assertIn('styleTerms', compiled_ledger)
        terms = compiled_ledger['styleTerms']
        self.assertLessEqual(len(terms), 8)
        self.assertGreaterEqual(len(terms), 3)

        compact_parts = []
        for entry in terms:
            line = entry['term'] + ('：' + entry['definition'] if entry.get('definition') else '')
            self.assertLessEqual(len(line), 80, line)
            self.assertNotIn('http://', line)
            self.assertNotIn('https://', line)
            self.assertNotIn('](', line)
            compact_parts.append(line)
        self.assertLessEqual(len('；'.join(compact_parts)), 320)
        self.assertEqual(terms[0]['term'], 'Bento Grid')
        self.assertIn('VibeHub词条', terms[0]['definition'])

        # 注入 prompt_engine.js：早建账本不得破坏 M1-T1 基座与 M1-T2 依赖页的识别
        p = routing.payload_for('M1-T1', 'M1-T2', deps={'M1-T2': ['M1-T1']})
        routing.set_frontend(p, 'M1-T1', 'M1-T2')
        p['pres']['handoff'].pop('vibehub', None)
        p['styleLedger'] = compiled_ledger

        t1_impl = self.compiled(p)['tasks']['M1-T1']['implementation']
        t2_impl = self.compiled(p, progress={'M1-T1': 'done'})['tasks']['M1-T2']['implementation']

        # M1-T1 仍为基座：拿 stylekit 全文且不误输出“样式卡（按基座 ... 落地）”
        self.assertIn('本任务为前端基座：开工前读全文，落token与基础组件', t1_impl)
        self.assertIn('本任务为设计基座：落 token 与基础组件后登记进', t1_impl)
        self.assertNotIn('样式卡（按基座', t1_impl)

        # M1-T2 为依赖页：stylekit 卡片省略全文；因基座尚未落盘 tokens，仍读既定 stylekit-spec.json
        self.assertIn('仅S3与基座 M1-T1 读全文；本任务按已存规格、样式卡及11节执行', t2_impl)
        self.assertNotIn('样式卡（按基座', t2_impl)

        # 两者均注入校准后的视觉术语行且不含外链
        expected_prefix = '视觉术语（S3校准，仅按此实现UI，禁止输出术语科普或教学链接）：'
        for txt in (t1_impl, t2_impl):
            self.assertIn(expected_prefix, txt)
            self.assertIn('Bento Grid：', txt)
            self.assertNotIn('https://vibehub.dev', txt)

    def test_s7_prompts_omit_vibehub_by_default_forbid_teaching_and_s3_degrades_without_vibehub(self):
        p = routing.payload_for('M1-T1')
        routing.set_frontend(p, 'M1-T1')
        p['pres']['handoff'].pop('vibehub', None)
        p['styleLedger'] = {
            'schemaVersion': 2,
            'card': '',
            'tokensCount': 0,
            'styleTerms': [{'term': 'Bento Grid', 'definition': '模块化分区网格'}],
        }
        t1 = self.compiled(p)['tasks']['M1-T1']
        for role in ('implementation', 'review', 'resume', 'bug'):
            self.assertNotIn('vibehub', t1[role])
            self.assertIn('禁输出术语科普或教学链接', t1[role])
        self.assertNotIn('vibehub', self.browser(p)['pure0'])

        p['pres']['handoff']['vibehub'] = {'enabled': False}
        self.assertNotIn('vibehub', self.compiled(p)['tasks']['M1-T1']['implementation'])

        # S3 缺 vibehub 时优雅降级 status == 'pass'；缺必需技能 stylekit 时严格阻断（零文件删除：独立构造两个目录）
        sb = mk_sandbox('ur-3112-skills-')
        no_vibehub = sb / 'no-vibehub'
        no_stylekit = sb / 'no-stylekit'
        for item in skill_registry.load_catalog():
            if item['name'] != 'vibehub':
                d1 = no_vibehub / item['name']
                d1.mkdir(parents=True, exist_ok=True)
                (d1 / 'SKILL.md').write_text('# ' + item['name'] + '\n', encoding='utf-8')
            if item['name'] != 'stylekit':
                d2 = no_stylekit / item['name']
                d2.mkdir(parents=True, exist_ok=True)
                (d2 / 'SKILL.md').write_text('# ' + item['name'] + '\n', encoding='utf-8')

        s3_ok = skill_registry.phase_skills('S3', {'capabilities': ['frontend'], 'skillRoots': [str(no_vibehub)]})
        self.assertEqual(s3_ok['status'], 'pass', s3_ok['diagnostics'])
        self.assertEqual(s3_ok['diagnostics'], [])
        self.assertEqual(s3_ok['availability']['vibehub']['degraded'], 'optional_skill_missing')

        s3_blocked = skill_registry.phase_skills('S3', {'capabilities': ['frontend'], 'skillRoots': [str(no_stylekit)]})
        self.assertEqual(s3_blocked['status'], 'blocked')
        self.assertEqual([d['missing'] for d in s3_blocked['diagnostics']], ['stylekit'])


@unittest.skipUnless(shutil.which('node'), 'needs node')
class LegacyCleanupSlimmingAndEgoBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)

    compiled = routing.PromptRoutingTests.compiled
    run_node = routing.PromptRoutingTests.run_node

    def test_density_docs_and_heavy_frontend_remove_legacy_skill_residuals(self):
        engine_src = (SCRIPTS / 'prompt_engine.js').read_text(encoding='utf-8')
        eval_code = (
            'const fs = require("fs"), vm = require("vm");'
            'const src = fs.readFileSync(%s, "utf8");'
            'const m = /var\\s+HEAVY_FRONTEND\\s*=\\s*(\\[[^;]+\\]);/.exec(src);'
            'if (!m) process.exit(3);'
            'process.stdout.write(JSON.stringify(vm.runInNewContext(m[1])));'
        ) % json.dumps(str(SCRIPTS / 'prompt_engine.js'))
        proc = subprocess.run(['node', '-e', eval_code], capture_output=True, text=True, encoding='utf-8', check=True)
        heavy = json.loads(proc.stdout)
        self.assertEqual(heavy, ['stylekit'])
        for legacy in ('fin' + 'esse-ui', 'frontend-design', 'ui-ux-pro-max'):
            self.assertNotIn(legacy, heavy)
            self.assertNotIn(legacy, engine_src)

        p = routing.payload_for('M1-T1')
        routing.set_frontend(p, 'M1-T1')
        impl_txt = self.compiled(p)['tasks']['M1-T1']['implementation']
        for slimmed in ('Page max-width', 'max-w-5xl', '1100px', 'Section gap:32px', 'py-12'):
            self.assertNotIn(slimmed, impl_txt)
        for kept in ('stylekit仅取皮肤Token', 'density.md', 'layoutBlueprint', '禁输出术语科普或教学链接'):
            self.assertIn(kept, impl_txt)

        if SCRIPTS.name == 'scripts':
            skill_root = SCRIPTS.parent
            repo_root = skill_root.parent
            targets = [skill_root / 'references/density.md']
            en_density = repo_root / '_install/claude/unattended-run/references/density.md'
            if en_density.is_file():
                targets.append(en_density)
            for path in targets:
                txt = path.read_text(encoding='utf-8-sig')
                self.assertNotIn('ui-ux-pro-max', txt, str(path))
                self.assertNotIn('frontend-design', txt, str(path))

    def _prepare_s2_finished_doc(self, prefix):
        sb = mk_sandbox(prefix)
        dummy = stagecase.StageBase()
        dummy.base = sb / 'proj'
        dummy.base.mkdir()
        dummy.doc = fixture(dummy.base)
        skills = sb / 'fixture-skills'
        for req in skill_registry.load_catalog():
            sdir = skills / req['name']
            sdir.mkdir(parents=True, exist_ok=True)
            (sdir / 'SKILL.md').write_text('# ' + req['name'] + '\n', encoding='utf-8')
        pres = hc.read_json(dummy.doc / '_run/presentation.json')
        pres['handoff']['skillRoots'] = [str(skills)]
        pres['handoff']['capabilities'] = ['backend', 'frontend']
        hc.write_json(dummy.doc / '_run/presentation.json', pres)
        dummy.prepare_s1()
        self.assertEqual(stagecase.run_stage(dummy.doc, '--done', 'S1')[0], 0)
        dummy.prepare_s2()
        self.assertEqual(stagecase.run_stage(dummy.doc, '--done', 'S2')[0], 0)
        pres = hc.read_json(dummy.doc / '_run/presentation.json')
        pres['handoff']['design'] = {
            'register': 'product',
            'style': 'neo-brutalist',
            'tokens': ':root { --sk-bg: #f4f0ea; --sk-ink: #111111; }',
            'components': 'Button 32px, StatusPill 22px',
            'spacing': 'DENSITY 8 -> 页边距 16 · 块间距 12 · 卡片内边距 14',
        }
        hc.write_json(dummy.doc / '_run/presentation.json', pres)
        return dummy.doc

    def test_stage_collab_s3_handles_missing_or_unclean_spec_in_memory_and_passes_preflight(self):
        valid_sec11 = (
            '# 11. 界面设计与视觉规范\n\n'
            '## 视觉画像（Visual Persona）\n\n'
            '- register: product\n'
            '- 视觉调性关键词: 高对比粗黑描边、工业遥测工作台\n'
            '- 明暗色彩情绪: 暖米灰底配纯黑硬边\n'
            '- 核心页 archetype: workbench-split\n\n'
            '```css\n:root { --sk-bg: #f4f0ea; --sk-ink: #111111; --sk-accent: #ff4d00; }\n```\n\n'
            '组件皮肤规范：按钮高 32px，2px 实线黑边，禁用态 45% 透明。\n\n'
            '## 间距与容器契约\n\n'
            'DENSITY 8 -> 页边距 16 · 块间距 12 · 卡片内边距 14；主工作面吃满视口。\n\n'
            '```layout-blueprint\n'
            + json.dumps(sample_product_blueprint(), ensure_ascii=False)
            + '\n```\n\n'
            '```entry-declarations\n{"schemaVersion": 2, "pages": []}\n```\n'
        )
        valid_sec12 = (
            '# 12. 页面与交互流程\n\n'
            '主工作台路由 `/`（`entryType: menu`）：左侧展示实时录制流矩阵（Bento Grid），点击任意流打开右侧 Drawer Inspector 查看重连计数；'
            '输入为空或流异常时在顶栏 Status Pill 显示 E-01 告警文案。\n'
        )

        def fake_exec(docs_arg, stage_dir_arg, plan_arg):
            for job in plan_arg['jobs']:
                out_p = Path(job['outputFile'])
                if job['jobId'] == 's3-sec-11':
                    out_p.write_text(valid_sec11, encoding='utf-8')
                elif job['jobId'] == 's3-sec-12':
                    out_p.write_text(valid_sec12, encoding='utf-8')
            return {'distinctModels': ['m-primary', 'm-critic'], 'heterogeneousRouted': True, 'jobs': plan_arg['jobs']}

        # Case A: _run/stylekit-spec.json 不存在时安全渲染草稿提示词，不抛错，且合法 layout-blueprint 草稿通过预检
        doc_missing = self._prepare_s2_finished_doc('ur-3112-collab-nospec-')
        self.assertFalse((doc_missing / '_run/stylekit-spec.json').exists())
        with patch.object(stage_collab, '_run_plan_via_rust', side_effect=fake_exec):
            res_missing = stage_collab.run_stage_collab(doc_missing, 'S3', promote=False)
        self.assertTrue(res_missing['preflight']['readyToPromote'], res_missing['preflight'])
        self.assertEqual(res_missing['preflight']['gateProblems'], [])
        p11_missing = (doc_missing / '_run/local/stage-work/S3/s3-sec-11/prompt.md').read_text(encoding='utf-8')
        for tok in ('Visual Persona', 'stylekit -> vibehub', 'layout-blueprint', '尚未落盘'):
            self.assertIn(tok, p11_missing)

        # Case B: _run/stylekit-spec.json 存在且含营销容器参数时，内存中剥离，不改写磁盘原文件，且通过预检与晋升
        doc_with_spec = self._prepare_s2_finished_doc('ur-3112-collab-spec-')
        spec_path = doc_with_spec / '_run/stylekit-spec.json'
        hc.write_json(spec_path, raw_marketing_stylekit_spec())
        before_bytes = spec_path.read_bytes()

        with patch.object(stage_collab, '_run_plan_via_rust', side_effect=fake_exec):
            res_with_spec = stage_collab.run_stage_collab(doc_with_spec, 'S3', promote=False)

        self.assertEqual(spec_path.read_bytes(), before_bytes, 'collab S3 must not mutate formal _run/stylekit-spec.json')
        p11_spec = (doc_with_spec / '_run/local/stage-work/S3/s3-sec-11/prompt.md').read_text(encoding='utf-8')
        p12_spec = (doc_with_spec / '_run/local/stage-work/S3/s3-sec-12/prompt.md').read_text(encoding='utf-8')
        for tok in ('Visual Persona', 'styleTerms', 'layout-blueprint', '"_sanitizedForRegister": "product"'):
            self.assertIn(tok, p11_spec)
        self.assertIn('stylekit -> vibehub', p12_spec)
        p11_body_before_audit = p11_spec.split('"_strippedContainerRules"')[0]
        for stripped_tok in ('pageMaxWidth', '1280px', 'max-w-7xl', 'Section gap: 32px'):
            self.assertNotIn(stripped_tok, p11_body_before_audit)
        self.assertTrue(res_with_spec['preflight']['readyToPromote'], res_with_spec['preflight'])

        receipt = stage_collab.promote_stage_drafts(doc_with_spec, 'S3')
        self.assertEqual(receipt['status'], 'promoted')
        self.assertEqual(stagecase.run_stage(doc_with_spec, '--done', 'S3')[0], 0)

    def test_ego_browser_unified_across_collab_and_bilingual_docs(self):
        collab_src = (SCRIPTS / 'stage_collab.py').read_text(encoding='utf-8')
        self.assertIn('浏览器（ego-browser）打开真实页面并断言计算样式', collab_src)
        self.assertNotIn('浏览器（Playwright）', collab_src)

        if SCRIPTS.name == 'scripts':
            skill_root = SCRIPTS.parent
            repo_root = skill_root.parent
            doc_Groups = [skill_root]
            en_root = repo_root / '_install/claude/unattended-run'
            if en_root.is_dir():
                doc_Groups.append(en_root)
            for root in doc_Groups:
                skill_md = (root / 'SKILL.md').read_text(encoding='utf-8-sig')
                impl_md = (root / 'references/implementation-loop.md').read_text(encoding='utf-8-sig')
                density_md = (root / 'references/density.md').read_text(encoding='utf-8-sig')
                combined = skill_md + '\n' + impl_md + '\n' + density_md
                self.assertIn('ego-browser', combined, str(root))
                self.assertIn('density_probe.js', combined, str(root))
                self.assertIn('record-browser-gif', skill_md + '\n' + impl_md, str(root))


class ProductStylekitSanitizationTests(unittest.TestCase):
    def test_sanitize_stylekit_spec_strips_marketing_containers_camelcase_and_d1_growth_idempotently(self):
        raw = raw_marketing_stylekit_spec()
        sanitized = hc.sanitize_stylekit_spec(raw, register='product')

        self.assertEqual(sanitized.get('_sanitizedForRegister'), 'product')
        self.assertTrue(sanitized.get('_strippedContainerRules'))

        # CamelCase 容器与大间距键必须从 layout 中物理移除
        self.assertEqual(sanitized['layout'], {'grid': '12-column sharp modular grid'})

        # 皮肤哲学与色彩/字体/边框/阴影/圆角 Tokens 100% 保留
        self.assertEqual(sanitized['philosophy'], raw['philosophy'])
        self.assertEqual(sanitized['tokens']['colors'], raw['tokens']['colors'])
        self.assertEqual(sanitized['tokens']['typography'], raw['tokens']['typography'])
        self.assertEqual(sanitized['tokens']['borders'], raw['tokens']['borders'])
        self.assertEqual(sanitized['tokens']['shadows'], raw['tokens']['shadows'])

        # D1 断点放大间距（如 gap-2 md:gap-4, p-3 lg:p-6）被剥离，无前缀紧凑基准（gap-2, p-3）保留
        self.assertEqual(sanitized['tokens']['spacing']['gap']['sm'], 'gap-2')
        self.assertEqual(sanitized['tokens']['spacing']['card'], 'p-3')
        self.assertIn('gap-2', sanitized['tokens']['required'])
        self.assertNotIn('md:gap-4', sanitized['tokens']['required'])
        self.assertNotIn('max-w-5xl', sanitized['tokens']['required'])
        self.assertNotIn('py-12', sanitized['tokens']['required'])

        # 序列化检查：冲突营销容器参数已被彻底清除，而皮肤 CSS 规则仍保留
        dumped_without_audit = copy.deepcopy(sanitized)
        dumped_without_audit.pop('_strippedContainerRules', None)
        serialized = json.dumps(dumped_without_audit, ensure_ascii=False)
        for forbidden_param in (
            'Page max-width',
            'max-w-5xl',
            'max-w-7xl',
            '1100px',
            '1280px',
            'Section gap: 32px',
            '80px',
            'py-12',
            'md:gap-4',
            'lg:p-6',
            'pageMaxWidth',
            'sectionGap',
            'cardPadding',
        ):
            self.assertNotIn(forbidden_param, serialized)
        self.assertIn('--sk-accent: #ff4d00', sanitized['globalCss'])
        self.assertIn('box-shadow: 4px 4px 0 var(--sk-ink)', sanitized['globalCss'])
        self.assertIn('p-3', sanitized['components']['card'])
        self.assertIn('gap-2', sanitized['components']['section'])

        # 二次运行完全幂等
        sanitized_again = hc.sanitize_stylekit_spec(sanitized, register='product')
        self.assertEqual(sanitized_again, sanitized)

        # brand / commerce / h5 语域保持原样深拷贝不剥离
        for non_product_reg in ('brand', 'commerce', 'h5'):
            untouched = hc.sanitize_stylekit_spec(raw, register=non_product_reg)
            self.assertEqual(untouched, raw)
            self.assertIsNot(untouched, raw)
            self.assertNotIn('_sanitizedForRegister', untouched)

    def test_stage_sanitize_spec_cli_and_done_s3_persist_product_sanitization(self):
        doc = fixture(mk_sandbox('ur-3112-san-cli-'))
        pres = hc.read_json(doc / '_run/presentation.json')
        pres['handoff']['capabilities'] = ['frontend']
        pres['handoff']['design'] = {
            'register': 'product',
            'style': 'neo-brutalist',
            'tokens': ':root { --sk-ink: #111; }',
            'components': 'Button 32px',
            'spacing': 'DENSITY 8 -> 页边距 16 · 块间距 12 · 卡片内边距 14',
        }
        hc.write_json(doc / '_run/presentation.json', pres)

        spec_path = doc / '_run/stylekit-spec.json'
        hc.write_json(spec_path, raw_marketing_stylekit_spec())

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = stage.main([str(doc), '--sanitize-spec'])
        self.assertEqual(rc, 0)
        cli_out = json.loads(buf.getvalue())
        self.assertEqual(cli_out['status'], 'ok')
        self.assertEqual(cli_out['sanitizedForRegister'], 'product')
        self.assertGreater(cli_out['strippedCount'], 0)

        on_disk = hc.read_json(spec_path)
        self.assertEqual(on_disk['_sanitizedForRegister'], 'product')
        self.assertEqual(on_disk['layout'], {'grid': '12-column sharp modular grid'})

        # 再测 stage.py --done S3 自动原地净化重新写入的未净化 stylekit-spec.json
        helper = LegacyCleanupSlimmingAndEgoBrowserTests()
        doc_s3 = helper._prepare_s2_finished_doc('ur-3112-dones3-san-')
        stagecase.section(doc_s3, 11).write_text(stagecase.SEC11, encoding='utf-8')
        stagecase.section(doc_s3, 12).write_text(stagecase.SEC12, encoding='utf-8')
        s3_spec = doc_s3 / '_run/stylekit-spec.json'
        hc.write_json(s3_spec, raw_marketing_stylekit_spec())
        code, out = stagecase.run_stage(doc_s3, '--done', 'S3')
        self.assertEqual(code, 0, out)
        after_s3 = hc.read_json(s3_spec)
        self.assertEqual(after_s3.get('_sanitizedForRegister'), 'product')
        self.assertNotIn('pageMaxWidth', after_s3.get('layout', {}))


class ReviewX24MandatoryBlueprintTests(unittest.TestCase):
    def test_frontend_project_without_layout_blueprint_triggers_x24_block_until_supplied(self):
        doc = fixture(mk_sandbox('ur-3112-x24-fe-'))
        pres = hc.read_json(doc / '_run/presentation.json')
        pres['handoff']['capabilities'] = ['backend', 'frontend']
        pres['handoff']['design'] = {
            'register': 'product',
            'style': 'neo-brutalist',
            'tokens': ':root { --ink: #111; }',
            'components': 'Button 32px',
            'spacing': 'DENSITY 8 -> 页边距 16 · 块间距 12 · 卡片内边距 14',
        }
        hc.write_json(doc / '_run/presentation.json', pres)

        ui_path = hc.source_file(doc, 11)[0]
        ui_without_bp = (
            '# 11. UI\n\n'
            'register 判定：product（监控工作台）。\n\n'
            '```css\n:root { --ink: #111111; --bg: #f4f0ea; }\n```\n\n'
            '### 间距与容器契约\n\n'
            'DENSITY 8 -> 页边距 16 · 块间距 12 · 卡片内边距 14；主工作面吃满。\n\n'
            '```entry-declarations\n{"schemaVersion": 2, "pages": []}\n```\n'
        )
        ui_path.write_text(ui_without_bp, encoding='utf-8')

        rep_missing = review.review(str(doc))
        x24_missing = [i for i in rep_missing.items if i['code'] == 'X24']
        self.assertEqual(len(x24_missing), 1, rep_missing.items)
        self.assertEqual(x24_missing[0]['level'], 'BLOCK')
        self.assertIn('layoutBlueprint', x24_missing[0]['msg'])
        self.assertTrue(any('[X24]' in p for p in stage.gate_s3(doc, rep_missing.items)))

        # 补齐合法五字段非空 layout-blueprint 围栏后，X24 立即归零
        ui_with_bp = (
            ui_without_bp
            + '\n```layout-blueprint\n'
            + json.dumps(sample_product_blueprint(), ensure_ascii=False)
            + '\n```\n'
        )
        ui_path.write_text(ui_with_bp, encoding='utf-8')
        rep_ok = review.review(str(doc))
        self.assertEqual([i for i in rep_ok.items if i['code'] == 'X24'], [])
        self.assertEqual(stage.gate_s3(doc, rep_ok.items), [])

    def test_backend_only_or_na_ui_skips_x24(self):
        doc = fixture(mk_sandbox('ur-3112-x24-be-'))
        pres = hc.read_json(doc / '_run/presentation.json')
        pres['handoff']['capabilities'] = ['backend', 'cli']
        pres['handoff'].pop('design', None)
        hc.write_json(doc / '_run/presentation.json', pres)

        hc.source_file(doc, 7)[0].write_text('# 07. 前端架构\n\n不适用：纯命令行与后端批处理服务，无前端工程。\n', encoding='utf-8')
        hc.source_file(doc, 11)[0].write_text('# 11. UI\n\n不适用：本项目为纯后端/CLI工具，无图形或网页界面。\n', encoding='utf-8')
        hc.source_file(doc, 12)[0].write_text('# 12. UX\n\n不适用：无用户界面页面与视觉交互流。\n', encoding='utf-8')

        rep = review.review(str(doc))
        self.assertEqual([i for i in rep.items if i['code'] == 'X24'], [])


@unittest.skipUnless(shutil.which('node'), 'needs node')
class DensityProbeAntiHackTests(unittest.TestCase):
    PROBE = SCRIPTS / 'density_probe.js'

    def run_js(self, code, args=(), env=None):
        return subprocess.run(
            ['node'] + list(args) + ([] if code is None else ['-e', code]),
            text=True,
            encoding='utf-8',
            capture_output=True,
            timeout=60,
            env=dict(os.environ, **(env or {})),
        )

    def _dom_harness_prefix(self):
        return r"""
const fs = require('fs');
const vm = require('vm');
const probeSrc = fs.readFileSync(__PROBE_PATH__, 'utf8');

function makeNode(tag, opts) {
  opts = opts || {};
  const rect = Object.assign({left: 0, top: 0, width: 100, height: 30}, opts.rect || {});
  if (rect.right === undefined) rect.right = rect.left + rect.width;
  if (rect.bottom === undefined) rect.bottom = rect.top + rect.height;
  const node = {
    nodeType: 1,
    tagName: String(tag || 'DIV').toUpperCase(),
    id: opts.id || '',
    className: opts.cls || '',
    textContent: opts.text || '',
    clientWidth: opts.clientWidth !== undefined ? opts.clientWidth : rect.width,
    scrollWidth: opts.scrollWidth !== undefined ? opts.scrollWidth : rect.width,
    parentElement: null,
    children: [],
    childNodes: [],
    _inlineStyle: opts.inlineStyle || '',
    _style: Object.assign({
      display: 'block', visibility: 'visible', opacity: '1', position: 'static',
      overflowX: 'visible', overflowY: 'visible', textOverflow: 'clip', whiteSpace: 'normal',
      paddingTop: '0px', paddingRight: '0px', paddingBottom: '0px', paddingLeft: '0px',
      borderTopWidth: '0px', borderRightWidth: '0px', borderBottomWidth: '0px', borderLeftWidth: '0px',
      borderTopStyle: 'none', borderRightStyle: 'none', borderBottomStyle: 'none', borderLeftStyle: 'none',
      backgroundColor: 'transparent', backgroundImage: 'none', maxWidth: 'none',
      marginLeft: '0px', marginRight: '0px', columnGap: '0px', rowGap: '0px',
      justifyContent: 'flex-start', flexDirection: 'row', flexWrap: 'nowrap',
      gridTemplateColumns: '', left: 'auto', right: 'auto', borderTopLeftRadius: '0px',
      getPropertyValue: function() { return ''; }
    }, opts.style || {}),
    _rect: rect,
    _textRect: opts.textRect || null,
    getAttribute: function(k) {
      if (k === 'class') return this.className || null;
      if (k === 'role') return opts.role || null;
      if (k === 'style') return this._inlineStyle || null;
      return null;
    },
    getBoundingClientRect: function() { return this._rect; },
    contains: function(other) {
      for (let cur = other; cur; cur = cur.parentElement) if (cur === this) return true;
      return false;
    },
    matches: function(sel) {
      const parts = String(sel).split(',').map(s => s.trim()).filter(Boolean);
      const t = this.tagName.toLowerCase();
      const cls = (' ' + (this.className || '') + ' ');
      return parts.some(p => {
        if (p === t) return true;
        if (p.startsWith('.') && cls.includes(' ' + p.slice(1) + ' ')) return true;
        const mSub = /^\[class\*="([^"]+)"\]$/.exec(p);
        if (mSub && (this.className || '').includes(mSub[1])) return true;
        const mRole = /^\[role=["']?([^"'\]]+)["']?\]$/.exec(p);
        if (mRole && (opts.role || '') === mRole[1]) return true;
        return false;
      });
    },
    append: function(...kids) {
      kids.forEach(k => {
        if (typeof k === 'string') {
          this.childNodes.push({nodeType: 3, nodeValue: k, _rect: this._textRect || this._rect});
          this.textContent += k;
        } else {
          k.parentElement = this;
          this.children.push(k);
          this.childNodes.push(k);
        }
      });
      return this;
    },
    querySelectorAll: function(sel) {
      const out = [];
      function walk(n) {
        for (const ch of n.children) {
          if (sel === '*' || sel === 'body *' || (sel === '[class]' && ch.className) ||
              (sel === 'table' && ch.tagName === 'TABLE') || (sel === 'tr' && ch.tagName === 'TR') ||
              (sel === 'dl' && ch.tagName === 'DL') || ch.matches(sel)) {
            out.push(ch);
          }
          walk(ch);
        }
      }
      walk(this);
      return out;
    },
    querySelector: function(sel) { return this.querySelectorAll(sel)[0] || null; }
  };
  return node;
}

function runDom(vw, vh, probeOpts, buildFn, envOpts) {
  envOpts = envOpts || {};
  const body = makeNode('BODY', {
    rect: {left: 0, top: 0, width: vw, height: vh},
    style: envOpts.bodyStyle || {},
    inlineStyle: envOpts.bodyInlineStyle || ''
  });
  const main = makeNode('MAIN', {
    id: 'work-root',
    cls: 'p-3',
    rect: {left: 0, top: 0, width: vw, height: vh},
    style: {paddingLeft: '12px', paddingRight: '12px', paddingTop: '12px', paddingBottom: '12px'}
  });
  body.append(main);
  buildFn(main, body);
  const htmlStyle = Object.assign({
    overflowX: 'visible', overflowY: 'visible',
    getPropertyValue: () => ''
  }, envOpts.htmlStyle || {});
  const doc = {
    body,
    styleSheets: envOpts.styleSheets || [],
    documentElement: {
      tagName: 'HTML',
      clientWidth: vw,
      scrollWidth: vw + (envOpts.overflowExtra || 0),
      _style: htmlStyle,
      getAttribute: (k) => (k === 'style' ? (envOpts.htmlInlineStyle || null) : null),
      matches: (s) => /^(?:html|:root)$/i.test(String(s || '').trim())
    },
    querySelector: (sel) => (sel === 'main' || sel === '[role=main]') ? main : body.querySelector(sel),
    querySelectorAll: (sel) => sel === 'body *' ? [main].concat(main.querySelectorAll('*')) : body.querySelectorAll(sel),
    createRange: () => {
      let target = null;
      return {
        selectNodeContents: (n) => { target = n; },
        getBoundingClientRect: () => (target && target._rect) || {left: 0, right: 0, top: 0, bottom: 0, width: 0, height: 0}
      };
    }
  };
  const win = {
    innerWidth: vw,
    innerHeight: vh,
    location: {href: 'http://127.0.0.1:8123/'},
    getComputedStyle: (el) => el === doc.documentElement ? doc.documentElement._style : el._style
  };
  const ctx = {window: win, document: doc, Math, Number, String, Array, Object, RegExp, isFinite, parseFloat};
  vm.createContext(ctx);
  vm.runInContext(probeSrc, ctx);
  return ctx.densityProbe(probeOpts);
}
""".replace('__PROBE_PATH__', json.dumps(str(self.PROBE)))

    def test_colgroup_and_col_do_not_trigger_false_sibling_overlap_while_real_overlap_fails(self):
        script = self._dom_harness_prefix() + r"""
const tableWithColgroup = runDom(1440, 900, {type: 'work', density: 8}, (main) => {
  const tbl = makeNode('TABLE', {
    rect: {left: 12, top: 12, width: 1416, height: 120},
    style: {display: 'table', backgroundColor: 'rgb(17, 24, 34)'}
  });
  // <colgroup> / <col> 在 Chromium 中具有与 THEAD/TBODY 重叠的非零列几何矩形，且无 opacity: 0
  const cg = makeNode('COLGROUP', {
    rect: {left: 12, top: 12, width: 1416, height: 120},
    style: {display: 'table-column-group', opacity: '1'}
  }).append(
    makeNode('COL', {rect: {left: 12, top: 12, width: 400, height: 120}, style: {display: 'table-column', opacity: '1'}}),
    makeNode('COL', {rect: {left: 412, top: 12, width: 1016, height: 120}, style: {display: 'table-column', opacity: '1'}})
  );
  const thead = makeNode('THEAD', {rect: {left: 12, top: 12, width: 1416, height: 36}, style: {display: 'table-header-group'}});
  const trHead = makeNode('TR', {rect: {left: 12, top: 12, width: 1416, height: 36}, style: {display: 'table-row'}}).append(
    makeNode('TH', {rect: {left: 12, top: 12, width: 400, height: 36}}).append('交易对'),
    makeNode('TH', {rect: {left: 412, top: 12, width: 1016, height: 36}}).append('吞吐状态')
  );
  thead.append(trHead);
  const tbody = makeNode('TBODY', {rect: {left: 12, top: 48, width: 1416, height: 72}, style: {display: 'table-row-group'}});
  const trBody = makeNode('TR', {rect: {left: 12, top: 48, width: 1416, height: 36}, style: {display: 'table-row'}}).append(
    makeNode('TD', {rect: {left: 12, top: 48, width: 400, height: 36}}).append('BTC-USDT'),
    makeNode('TD', {rect: {left: 412, top: 48, width: 1016, height: 36}}).append('1,240 msg/s · 正常')
  );
  tbody.append(trBody);
  tbl.append(cg, thead, tbody);
  main.append(tbl);
});

const realOverlap = runDom(1440, 900, {type: 'work', density: 8}, (main) => {
  const row = makeNode('DIV', {rect: {left: 12, top: 12, width: 1416, height: 48}, style: {backgroundColor: 'rgb(17, 24, 34)'}});
  row.append(
    makeNode('DIV', {rect: {left: 12, top: 12, width: 220, height: 36}}).append('左侧操作组'),
    makeNode('DIV', {rect: {left: 180, top: 16, width: 220, height: 36}}).append('重叠穿模组')
  );
  main.append(row);
});

process.stdout.write(JSON.stringify({tableWithColgroup, realOverlap}));
"""
        res = self.run_js(script)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)

        clean_tbl = out['tableWithColgroup']
        self.assertEqual(clean_tbl['verdict']['SIBLING_OVERLAP'], 'pass', clean_tbl['siblingOverlaps'])
        self.assertEqual(clean_tbl['siblingOverlaps'], [])
        self.assertTrue(clean_tbl['verdict']['layoutPass'], clean_tbl['verdict'])
        self.assertTrue(clean_tbl['verdict']['pass'], clean_tbl['verdict'])

        bad_ov = out['realOverlap']
        self.assertEqual(bad_ov['verdict']['SIBLING_OVERLAP'], 'fail')
        self.assertGreaterEqual(len(bad_ov['siblingOverlaps']), 1)
        self.assertFalse(bad_ov['verdict']['layoutPass'])
        self.assertFalse(bad_ov['verdict']['pass'])

    def test_root_overflow_masked_blocks_hidden_horizontal_overflow_and_passes_clean_layout(self):
        script = self._dom_harness_prefix() + r"""
function fillCleanWork(main) {
  const split = makeNode('DIV', {
    rect: {left: 12, top: 80, width: 1416, height: 220},
    style: {display: 'flex', flexDirection: 'row', columnGap: '12px'}
  });
  split.append(
    makeNode('SECTION', {
      rect: {left: 12, top: 80, width: 980, height: 220},
      style: {backgroundColor: 'rgb(17, 24, 34)'}
    }).append('主工作面实时行情流矩阵'),
    makeNode('ASIDE', {
      rect: {left: 1004, top: 80, width: 424, height: 220},
      style: {backgroundColor: 'rgb(22, 31, 44)'}
    }).append('侧栏流健康检查器')
  );
  main.append(split);
}

// 1) html/body 设 overflow-x: hidden 且子元素真实横向超出视口 (right=1680 > 1440)
const maskedViewportOverflow = runDom(1440, 900, {type: 'work', density: 8}, (main) => {
  fillCleanWork(main);
  main.append(makeNode('DIV', {
    id: 'wide-bleed-panel',
    rect: {left: 12, top: 312, width: 1668, height: 48},
    scrollWidth: 1668
  }).append('被根 overflow-x:hidden 强行裁掉的超宽面板'));
}, {htmlStyle: {overflowX: 'hidden'}});

// 2) body 设 overflow-x: clip 且未设置真实超宽子元素（无样式表规则时纯 computed 无越界子元素为 pass；有样式表显式锁根 overflow-x: clip 则阻断）
const cleanNoOverflow = runDom(1440, 900, {type: 'work', density: 8}, (main) => {
  fillCleanWork(main);
}, {bodyStyle: {overflowX: 'clip'}});

const stylesheetRootMask = runDom(1440, 900, {type: 'work', density: 8}, (main) => {
  fillCleanWork(main);
}, {
  bodyStyle: {overflowX: 'hidden'},
  styleSheets: [{cssRules: [{selectorText: 'html, body', cssText: 'html, body { overflow-x: hidden; }', style: {overflowX: 'hidden'}}]}]
});

process.stdout.write(JSON.stringify({maskedViewportOverflow, cleanNoOverflow, stylesheetRootMask}));
"""
        res = self.run_js(script)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)

        masked = out['maskedViewportOverflow']
        self.assertEqual(masked['verdict']['ROOT_OVERFLOW_MASKED'], 'fail')
        self.assertFalse(masked['verdict']['layoutPass'])
        self.assertFalse(masked['verdict']['pass'])
        self.assertEqual(masked['rootOverflowMasked'][0]['reason'], 'viewport-overflow-masked')

        clean = out['cleanNoOverflow']
        self.assertEqual(clean['verdict']['ROOT_OVERFLOW_MASKED'], 'pass', clean['rootOverflowMasked'])
        self.assertTrue(clean['verdict']['layoutPass'], clean['verdict'])
        self.assertTrue(clean['verdict']['pass'], clean['verdict'])

        sheet_masked = out['stylesheetRootMask']
        self.assertEqual(sheet_masked['verdict']['ROOT_OVERFLOW_MASKED'], 'fail')
        self.assertFalse(sheet_masked['verdict']['layoutPass'])
        self.assertFalse(sheet_masked['verdict']['pass'])

    def test_blanket_text_truncation_blocks_button_and_dd_ellipsis_hacks_while_allowing_wrapping_and_single_badge(self):
        script = self._dom_harness_prefix() + r"""
function baseWorkBar(main) {
  const split = makeNode('DIV', {
    rect: {left: 12, top: 200, width: 1416, height: 220},
    style: {display: 'flex', flexDirection: 'row', columnGap: '12px'}
  });
  split.append(
    makeNode('SECTION', {
      rect: {left: 12, top: 200, width: 980, height: 220},
      style: {backgroundColor: 'rgb(17, 24, 34)'}
    }).append('主工作面实时行情流矩阵'),
    makeNode('ASIDE', {
      rect: {left: 1004, top: 200, width: 424, height: 220},
      style: {backgroundColor: 'rgb(22, 31, 44)'}
    }).append('侧栏流健康检查器')
  );
  main.append(split);
}

// 1) 样式表对裸 button / dd 一刀切设 nowrap + overflow:hidden + ellipsis
const sheetBlanketRule = runDom(1440, 900, {type: 'work', density: 8}, (main) => {
  baseWorkBar(main);
}, {
  styleSheets: [{
    cssRules: [{
      selectorText: 'button, dd',
      cssText: 'button, dd { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }',
      style: {whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis'}
    }]
  }]
});

// 2) DOM 中可见 button 与 <dd> 被设 nowrap + overflowX:hidden + ellipsis 且发生真实截断 (scrollWidth > clientWidth + 1)
const domElementTruncated = runDom(1440, 900, {type: 'work', density: 8}, (main) => {
  baseWorkBar(main);
  const btn = makeNode('BUTTON', {
    rect: {left: 12, top: 72, width: 88, height: 32},
    clientWidth: 88,
    scrollWidth: 164,
    style: {whiteSpace: 'nowrap', overflowX: 'hidden', textOverflow: 'ellipsis'}
  }).append('立即导出全部异常快照');
  const dl = makeNode('DL', {
    rect: {left: 12, top: 112, width: 600, height: 36},
    style: {display: 'grid', gridTemplateColumns: '120px 460px', columnGap: '12px'}
  }).append(
    makeNode('DT', {rect: {left: 12, top: 112, width: 120, height: 28}}).append('上游节点端点'),
    makeNode('DD', {
      rect: {left: 144, top: 112, width: 200, height: 28},
      clientWidth: 200,
      scrollWidth: 380,
      style: {whiteSpace: 'nowrap', overflowX: 'hidden', textOverflow: 'ellipsis'}
    }).append('wss://stream-cluster-ap-northeast-1.internal/v3/ticks')
  );
  main.append(btn, dl);
});

// 3) 正常换行的 button / <dd> 以及单枚窄状态徽章（.status-badge 带 ellipsis）为 pass
const cleanWrappingAndBadge = runDom(1440, 900, {type: 'work', density: 8}, (main) => {
  baseWorkBar(main);
  const btn = makeNode('BUTTON', {
    rect: {left: 12, top: 72, width: 180, height: 32},
    clientWidth: 180,
    scrollWidth: 180,
    style: {whiteSpace: 'normal', overflowX: 'visible', textOverflow: 'clip'}
  }).append('导出异常快照');
  const dl = makeNode('DL', {
    rect: {left: 12, top: 112, width: 800, height: 48},
    style: {display: 'grid', gridTemplateColumns: '120px 660px', columnGap: '12px'}
  }).append(
    makeNode('DT', {rect: {left: 12, top: 112, width: 120, height: 44}}).append('上游节点端点'),
    makeNode('DD', {
      rect: {left: 144, top: 112, width: 660, height: 44},
      clientWidth: 660,
      scrollWidth: 660,
      style: {whiteSpace: 'normal', overflowX: 'visible'}
    }).append('wss://stream-cluster-ap-northeast-1.internal/v3/ticks')
  );
  const badge = makeNode('SPAN', {
    cls: 'status-pill',
    rect: {left: 204, top: 76, width: 96, height: 22},
    clientWidth: 96,
    scrollWidth: 128,
    style: {whiteSpace: 'nowrap', overflowX: 'hidden', textOverflow: 'ellipsis'}
  }).append('CONNECTED_PRIMARY');
  main.append(btn, dl, badge);
}, {
  styleSheets: [{
    cssRules: [{
      selectorText: '.status-pill',
      cssText: '.status-pill { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }',
      style: {whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis'}
    }]
  }]
});

process.stdout.write(JSON.stringify({sheetBlanketRule, domElementTruncated, cleanWrappingAndBadge}));
"""
        res = self.run_js(script)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)

        for bad_key in ('sheetBlanketRule', 'domElementTruncated'):
            bad = out[bad_key]
            self.assertEqual(bad['verdict']['BLANKET_TEXT_TRUNCATION'], 'fail', (bad_key, bad))
            self.assertFalse(bad['verdict']['layoutPass'], bad_key)
            self.assertFalse(bad['verdict']['pass'], bad_key)
        self.assertEqual(out['sheetBlanketRule']['blanketTextTruncation'][0]['reason'], 'blanket-stylesheet-rule')
        self.assertEqual(out['domElementTruncated']['blanketTextTruncation'][0]['reason'], 'element-text-truncated')

        clean = out['cleanWrappingAndBadge']
        self.assertEqual(clean['verdict']['BLANKET_TEXT_TRUNCATION'], 'pass', clean['blanketTextTruncation'])
        self.assertEqual(clean['verdict']['TEXT_OVERFLOW_CLIP_RISK'], 'pass', clean['textOverflowClipRisks'])
        self.assertTrue(clean['verdict']['layoutPass'], clean['verdict'])
        self.assertTrue(clean['verdict']['pass'], clean['verdict'])

    def test_cli_rejects_waiving_root_overflow_masked_and_blanket_text_truncation(self):
        for unwaivable in ('ROOT_OVERFLOW_MASKED', 'BLANKET_TEXT_TRUNCATION'):
            proc = self.run_js(
                None,
                args=[
                    str(self.PROBE),
                    'http://127.0.0.1:9/',
                    '--type',
                    'work',
                    '--waive',
                    unwaivable,
                    '--reason',
                    'attempting to bypass anti-hack check',
                ],
            )
            self.assertEqual(proc.returncode, 2, (unwaivable, proc.stdout, proc.stderr))
            self.assertIn('--waive', proc.stderr)


class Release3112VersionAndHygieneTests(unittest.TestCase):
    def test_version_3_11_2_consistency_and_bilingual_hygiene(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_11_2.py', install_project.TESTS)
        if SCRIPTS.name != 'scripts':
            return

        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        forbidden = 'fin' + 'esse'

        self.assertIn('version: "3.11.3"', (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig'))
        self.assertIn('version = "3.11.3"', (skill_root / 'native/bridge/Cargo.toml').read_text(encoding='utf-8'))
        cargo_lock = (skill_root / 'native/bridge/Cargo.lock').read_text(encoding='utf-8')
        self.assertIn('name = "unattended-bridge"\nversion = "3.11.3"', cargo_lock)

        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.11.2', zh_hist)
        self.assertNotIn('\ufffd', zh_hist)

        for script_name in ('build_docs.py', 'stage.py', 'typesafe_ask.py', 'review.py', 'handoff_contract.py'):
            stxt = (SCRIPTS / script_name).read_text(encoding='utf-8')
            self.assertNotIn('\ufffd', stxt, script_name)
            self.assertNotIn(forbidden, stxt.lower(), script_name)

        doc_roots = [skill_root]
        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            doc_roots.append(en_pkg)
            self.assertIn('version: "3.11.3"', (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig'))
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.11.2', en_hist)
            self.assertNotIn('\ufffd', en_hist)

        for droot in doc_roots:
            md_files = [droot / 'SKILL.md'] + sorted((droot / 'references').glob('*.md'))
            for md in md_files:
                txt = md.read_text(encoding='utf-8-sig')
                self.assertNotIn('\ufffd', txt, str(md))
                if md.name != 'history.md':
                    self.assertNotIn(forbidden, txt.lower(), str(md))

        install_readme = repo_root / '_install/README.md'
        if install_readme.is_file():
            rtxt = install_readme.read_text(encoding='utf-8')
            self.assertIn('`unattended-run` 3.11.3', rtxt)
            self.assertIn('| `unattended-run` | 3.11.3 |', rtxt)
            self.assertIn('| `obsidian-vault` | 3.11.3 |', rtxt)
            self.assertNotIn('\ufffd', rtxt)

        for vault_md in (repo_root / 'obsidian-vault/SKILL.md', repo_root / '_install/claude/obsidian-vault/SKILL.md'):
            if vault_md.is_file():
                vtxt = vault_md.read_text(encoding='utf-8-sig')
                self.assertIn('version: "3.11.3"', vtxt)
                self.assertNotIn('\ufffd', vtxt)


if __name__ == '__main__':
    unittest.main()
