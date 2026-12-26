#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.11.1 回归套件：S3 视觉画像、无偏见视觉裁决、跨语域布局蓝图与 vibehub S1/S3 术语校准。

覆盖：
a) typesafe_ask.t_design 消除无条件素朴偏见（Prefer the plainer option...），将克制偏好限定于无观感偏好的高频内部运维/监控后台；
b) S3 提示词与双语文档的视觉画像（Visual Persona）流水线，review.py X24 覆盖 6 大跨语域 LAYOUT_ARCHETYPES
   （monitor-matrix、workbench-split、list-detail、editorial、commerce-grid、landing，兼容 form-wizard），
   以及 density_probe.js 支持 --type editorial|commerce-grid|brand|landing（尊重叙事留白 D1/D2/D4/D5/D6 -> n/a，
   同时严格阻断横向溢出与 6 类内部排版几何穿模/错列）；
c) vibehub 在 skill_requirements.json 归位 stages=['S1','S3']、required=False（只做 resolve 术语校准与参考链接查询），
   skill_registry.phase_skills('S1'/'S3') 在技能缺失时优雅降级不阻断关卡，且 S7 默认静默省略；
d) 版本号 3.11.1、双语文档逐命题配对、零 U+FFFD 乱码与零禁词校验。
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import fixture, hc, review, SCRIPTS
import install_project
import skill_registry
import stage
import test_prompt_routing as routing
import typesafe_ask


CROSS_REGISTER_ARCHETYPES = (
    'monitor-matrix',
    'workbench-split',
    'list-detail',
    'editorial',
    'commerce-grid',
    'landing',
)


def sample_blueprint(archetype='editorial'):
    return {
        'archetype': archetype,
        'primaryFocus': '单品手冲豆风味宣言与当季微批次展示区',
        'zones': {
            'heroEditorial': '1440: 叙事头图与产区故事；1024/390: 单列左对齐呼吸排版',
            'beanShowcase': '1440: 3列豆单网格；1024: 2列；390: 1列',
            'brewGuide': '1440: 双列冲煮参数 <dl> 与门店预约条；390: 单列',
        },
        'metricOwnership': {
            'heroEditorial': ['harvestSeason', 'roasteryAltitude'],
            'beanShowcase': ['cuppingScore', 'roastLevel', 'pricePerBag'],
            'brewGuide': ['waterTempC', 'pourRatio'],
        },
        'surfaceTiers': {
            'canvas': '#faf6f0 暖亚麻纸底布',
            'primary': '#fffdf9 微批次豆单主展示面',
            'auxiliary': '#f2ebe1 冲煮指南与预约细线分隔带',
        },
    }


class UnbiasedDesignAdjudicationTests(unittest.TestCase):
    def test_t_design_removes_unconditional_plainer_bias_and_scopes_restraint(self):
        state = {
            'requirement': '独立精品咖啡烘焙门店与当季手冲豆单展示页，面向精品咖啡爱好者，传递温暖纸感杂志叙事气质。',
            'question': '在四个真实 StyleKit 目录候选中选定最契合项目性格的 slug',
            'options': {
                'A': 'editorial-magazine：温暖纸感衬线标题与瑞士杂志网格',
                'B': 'swiss-minimal：干净理性网格与大字阶留白',
                'C': 'organic-craft：大地色自然手作肌理',
                'D': 'admin-gray：紧凑素灰后台表格',
            },
        }
        questions = typesafe_ask.t_design(state)
        self.assertEqual(sorted(questions.keys()), ['pick', 'register', 'stated', 'token_only'])
        pick_inst = questions['pick']['instructions']
        self.assertNotIn('Prefer the plainer option', pick_inst)
        self.assertIn(
            'which option in `options` best fits the target users, industry domain, and brand or product character described in the specification?',
            pick_inst,
        )
        self.assertIn(
            'Prefer a restrained option only when the project is a high-frequency internal operations or monitoring back-office tool and the specification expresses no visual or tonal preference at all.',
            pick_inst,
        )
        self.assertEqual(set(questions['pick']['criteria']), {'A', 'B', 'C', 'D'})
        self.assertEqual(
            set(questions['register']['criteria']),
            {'product_backoffice', 'product_workbench', 'brand', 'commerce', 'h5'},
        )

    def test_t_design_cli_dry_run_and_option_bounds(self):
        buf = io.StringIO()
        state = {
            'requirement': 'Minimalist personal knowledge vault and daily research workbench',
            'question': 'Choose workbench StyleKit slug',
            'options': {'A': 'notion-clean', 'B': 'bento-ivory'},
        }
        with contextlib.redirect_stdout(buf):
            code = typesafe_ask.main(['run', 'design', '--dry', '--state-json', json.dumps(state)])
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload['status'], 'dry')
        self.assertEqual(sorted(payload['questions']), ['pick', 'register', 'stated', 'token_only'])
        with self.assertRaises(ValueError):
            typesafe_ask.t_design({'requirement': 'r', 'question': 'q', 'options': {'A': 'only-one'}})


class VisualPersonaAndCrossRegisterArchetypeTests(unittest.TestCase):
    def test_s3_prompt_establishes_visual_persona_and_cross_register_archetypes(self):
        with tempfile.TemporaryDirectory(prefix='s3-persona-') as tmp:
            doc = fixture(Path(tmp))
            text = stage.render_prompt('S3', doc)
        for token in (
            '视觉画像（Visual Persona）',
            'fetch-style.py --search',
            'typesafe_ask.py',
            'design',
            'monitor-matrix/workbench-split/list-detail/editorial/commerce-grid/landing',
            'vibehub.mjs resolve',
            '间距与容器契约',
            'register/style/tokens/components/spacing 五键齐',
        ):
            self.assertIn(token, text)

    def test_review_x24_accepts_all_cross_register_archetypes_and_blocks_invalid_ones(self):
        for arch in CROSS_REGISTER_ARCHETYPES + ('form-wizard',):
            self.assertIn(arch, review.LAYOUT_ARCHETYPES)

        with tempfile.TemporaryDirectory(prefix='x24-cross-reg-') as tmp:
            doc = fixture(Path(tmp))
            ui_path = hc.source_file(doc, 11)[0]
            pres = hc.read_json(doc / '_run/presentation.json')
            pres['handoff']['capabilities'] = ['frontend']
            pres['handoff']['design'] = {
                'register': 'brand',
                'style': 'editorial-warm',
                'tokens': ':root { --bg: #faf6f0; --ink: #1e1a17; }',
                'components': 'FilterPill 36px, RecipeCard 1px warm border',
                'spacing': 'Editorial rhythm: section gap 48px, container 1240px',
            }
            hc.write_json(doc / '_run/presentation.json', pres)

            pages_ledger = {
                'pages': [
                    {'id': 'page-' + arch, 'layoutBlueprint': sample_blueprint(arch)}
                    for arch in CROSS_REGISTER_ARCHETYPES + ('form-wizard',)
                ]
            }
            ui_body = (
                '# 11. UI\n\n'
                '## 视觉画像（Visual Persona）\n\n'
                '- register: brand\n'
                '- 视觉调性关键词: 温暖纸感、独立烘焙、瑞士杂志排版\n'
                '- 明暗色彩情绪: 暖白亚麻浅色基调\n'
                '- 核心页 archetype: editorial\n\n'
                '```css\n:root { --bg: #faf6f0; --ink: #1e1a17; }\n```\n\n'
                '```entry-declarations\n{"schemaVersion": 2, "pages": []}\n```\n'
            )
            ui_path.write_text(ui_body, encoding='utf-8')
            (doc / '_run/style-ledger.json').write_text(
                json.dumps(pages_ledger, ensure_ascii=False), encoding='utf-8'
            )

            rep = review.review(str(doc))
            self.assertEqual([i for i in rep.items if i['code'] == 'X24'], [])
            self.assertEqual(stage.gate_s3(doc, rep.items), [])

            # 非法 archetype 仍被 X24 与 S3 关卡严格阻断
            bad_bp = sample_blueprint('unknown-chaos-grid')
            (doc / '_run/style-ledger.json').write_text(
                json.dumps({'layoutBlueprint': bad_bp}, ensure_ascii=False), encoding='utf-8'
            )
            rep_bad = review.review(str(doc))
            x24_items = [i for i in rep_bad.items if i['code'] == 'X24']
            self.assertEqual(len(x24_items), 1)
            self.assertEqual(x24_items[0]['level'], 'BLOCK')
            self.assertIn('unknown-chaos-grid', x24_items[0]['msg'])
            self.assertTrue(any('[X24]' in p for p in stage.gate_s3(doc, rep_bad.items)))


@unittest.skipUnless(shutil.which('node'), 'needs node')
class CrossRegisterDensityProbeTests(unittest.TestCase):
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

    def test_editorial_and_commerce_grid_respect_breathing_room_while_catching_geometry_defects(self):
        script = r"""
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
    _style: Object.assign({
      display: 'block', visibility: 'visible', opacity: '1', position: 'static',
      overflowX: 'hidden', paddingTop: '0px', paddingRight: '0px', paddingBottom: '0px', paddingLeft: '0px',
      borderTopWidth: '0px', borderRightWidth: '0px', borderBottomWidth: '0px', borderLeftWidth: '0px',
      borderTopStyle: 'none', borderRightStyle: 'none', borderBottomStyle: 'none', borderLeftStyle: 'none',
      backgroundColor: 'transparent', backgroundImage: 'none', maxWidth: 'none',
      marginLeft: '0px', marginRight: '0px', columnGap: '0px', rowGap: '0px',
      justifyContent: 'flex-start', flexDirection: 'row', flexWrap: 'nowrap',
      gridTemplateColumns: '', left: 'auto', right: 'auto', borderTopLeftRadius: '0px'
    }, opts.style || {}),
    _rect: rect,
    _textRect: opts.textRect || null,
    getAttribute: function(k) {
      if (k === 'class') return this.className || null;
      if (k === 'role') return opts.role || null;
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
        const mRole = /^\[role="?([^"\]]+)"?\]$/.exec(p);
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

function runDom(vw, vh, probeOpts, buildFn, overflowExtra) {
  const body = makeNode('BODY', {rect: {left: 0, top: 0, width: vw, height: vh}});
  const main = makeNode('MAIN', {id: 'editorial-root', rect: {left: 0, top: 0, width: vw, height: vh}});
  body.append(main);
  buildFn(main);
  const doc = {
    body,
    documentElement: {clientWidth: vw, scrollWidth: vw + (overflowExtra || 0), _style: {getPropertyValue: () => ''}},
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

// 1) 温暖编辑叙事布局：居中容器（宽 880 / 1440 => fill ~0.61）、大节间距 56px、大内边距 40px、响应式放大类名 py-8 lg:py-16，以及整齐 2 列 <dl>
function buildBreathingEditorial(main) {
  const hero = makeNode('SECTION', {
    id: 'hero',
    cls: 'py-8 lg:py-16 px-6 lg:px-12',
    rect: {left: 280, top: 40, width: 880, height: 180},
    style: {
      maxWidth: '880px', marginLeft: '280px', marginRight: '280px',
      paddingTop: '40px', paddingBottom: '40px', paddingLeft: '36px', paddingRight: '36px',
      backgroundColor: 'rgb(255, 253, 249)', borderTopLeftRadius: '8px'
    }
  }).append('山雾烘焙 · 秋季高海拔单品手冲豆单');

  const dl = makeNode('DL', {
    id: 'brew-recipe',
    rect: {left: 280, top: 276, width: 880, height: 80},
    style: {display: 'grid', gridTemplateColumns: '140px 720px', columnGap: '20px', rowGap: '12px'}
  });
  dl.append(
    makeNode('DT', {rect: {left: 280, top: 276, width: 140, height: 28}}).append('建议水温'),
    makeNode('DD', {rect: {left: 440, top: 276, width: 720, height: 28}}).append('92°C – 93°C 软水冲煮')
  );
  main.append(hero, dl);
}

const cleanEditorial = runDom(1440, 900, {type: 'editorial'}, buildBreathingEditorial, 0);
const cleanCommerce = runDom(1440, 900, {type: 'commerce-grid'}, buildBreathingEditorial, 0);
const cleanBrand = runDom(1440, 900, {type: 'brand'}, buildBreathingEditorial, 0);
const cleanLanding = runDom(1440, 900, {type: 'landing'}, buildBreathingEditorial, 0);
const strictWorkSameDom = runDom(1440, 900, {type: 'work', density: 8}, buildBreathingEditorial, 0);

// 2) 编辑叙事页若存在真实几何缺陷（3列奇数 <dl> 错位、未裁剪 badge 溢出、兄弟元素重叠、3行 flex-wrap 漂移），必须全部被拦截！
const brokenEditorial = runDom(1440, 900, {type: 'editorial'}, (main) => {
  buildBreathingEditorial(main);
  const badBadge = makeNode('SPAN', {
    cls: 'badge',
    rect: {left: 280, top: 400, width: 90, height: 24},
    clientWidth: 90, scrollWidth: 165,
    style: {overflowX: 'visible'}
  }).append('ANAEROBIC_NATURAL_LIMITED_LOT');
  const badDl = makeNode('DL', {
    rect: {left: 280, top: 440, width: 600, height: 60},
    style: {display: 'grid', gridTemplateColumns: '180px 180px 180px'}
  }).append(
    makeNode('DT', {rect: {left: 280, top: 440, width: 180, height: 24}}).append('海拔'),
    makeNode('DD', {rect: {left: 470, top: 440, width: 180, height: 24}}).append('2150m')
  );
  const overlapBox = makeNode('DIV', {rect: {left: 280, top: 520, width: 300, height: 40}});
  overlapBox.append(
    makeNode('DIV', {rect: {left: 280, top: 520, width: 160, height: 32}}).append('A'),
    makeNode('DIV', {rect: {left: 410, top: 524, width: 160, height: 32}}).append('B')
  );
  const wrapToolbar = makeNode('DIV', {
    cls: 'filter-toolbar',
    rect: {left: 280, top: 580, width: 260, height: 110},
    style: {display: 'flex', flexDirection: 'row', flexWrap: 'wrap'}
  }).append(
    makeNode('BUTTON', {rect: {left: 280, top: 580, width: 120, height: 30}}).append('全部'),
    makeNode('BUTTON', {rect: {left: 280, top: 616, width: 120, height: 30}}).append('水洗'),
    makeNode('BUTTON', {rect: {left: 280, top: 652, width: 120, height: 30}}).append('厌氧日晒')
  );
  main.append(badBadge, badDl, overlapBox, wrapToolbar);
}, 0);

// 3) 手机端 commerce-grid 若出现横向溢出或 sticky 列 > 35%，同样阻断
const brokenMobileCommerce = runDom(390, 844, {type: 'commerce-grid'}, (main) => {
  const tbl = makeNode('TABLE', {rect: {left: 16, top: 24, width: 358, height: 60}});
  const tr = makeNode('TR', {rect: {left: 16, top: 24, width: 358, height: 30}});
  tr.append(
    makeNode('TD', {rect: {left: 16, top: 24, width: 160, height: 30}, style: {position: 'sticky', left: '0px'}}).append('批次豆名'),
    makeNode('TD', {rect: {left: 176, top: 24, width: 182, height: 30}}).append('风味')
  );
  tbl.append(tr);
  main.append(tbl);
}, 24);

process.stdout.write(JSON.stringify({
  cleanEditorial, cleanCommerce, cleanBrand, cleanLanding,
  strictWorkSameDom, brokenEditorial, brokenMobileCommerce
}));
""".replace('__PROBE_PATH__', json.dumps(str(self.PROBE)))
        res = self.run_js(script)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)

        for key, expected_type in (
            ('cleanEditorial', 'editorial'),
            ('cleanCommerce', 'commerce-grid'),
            ('cleanBrand', 'brand'),
            ('cleanLanding', 'landing'),
        ):
            item = out[key]
            self.assertEqual(item['type'], expected_type)
            v = item['verdict']
            for d_rule in ('D1', 'D2', 'D4', 'D5', 'D6'):
                self.assertEqual(v[d_rule], 'n/a', (key, d_rule, v))
            self.assertEqual(v['D3'], 'pass')
            self.assertEqual(v['overflow'], 'pass')
            self.assertTrue(v['layoutPass'], v)
            self.assertTrue(v['pass'], v)
            self.assertEqual(item['layoutIssues'], [])

        # 同一宽留白 DOM 在 product work 模式下依然严格触发 D1/D2/D4/D5/D6 阻断
        work_v = out['strictWorkSameDom']['verdict']
        for d_rule in ('D1', 'D2', 'D4', 'D5', 'D6'):
            self.assertEqual(work_v[d_rule], 'fail', (d_rule, work_v))
        self.assertFalse(work_v['pass'])

        # 非后台语域遇到真实内部排版穿模/错列时严格阻断
        bad_v = out['brokenEditorial']['verdict']
        self.assertEqual(bad_v['D2'], 'n/a')
        self.assertEqual(bad_v['TEXT_OVERFLOW_CLIP_RISK'], 'fail')
        self.assertEqual(bad_v['DL_KV_MISALIGNED'], 'fail')
        self.assertEqual(bad_v['SIBLING_OVERLAP'], 'fail')
        self.assertEqual(bad_v['ROW_WRAP_OVERLOAD'], 'fail')
        self.assertFalse(bad_v['layoutPass'])
        self.assertFalse(bad_v['pass'])

        mob_v = out['brokenMobileCommerce']['verdict']
        self.assertEqual(mob_v['overflow'], 'fail')
        self.assertEqual(mob_v['MOBILE_STICKY_EXCESS'], 'fail')
        self.assertFalse(mob_v['pass'])


class VibehubRepositioningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)

    browser = routing.PromptRoutingTests.browser
    compiled = routing.PromptRoutingTests.compiled
    run_node = routing.PromptRoutingTests.run_node

    def test_catalog_declares_vibehub_optional_in_s1_and_s3_with_terminology_only_scope(self):
        catalog = skill_registry.load_catalog()
        vb = next((item for item in catalog if item['id'] == 'vibehub:vibehub'), None)
        self.assertIsNotNone(vb)
        self.assertEqual(vb['stages'], ['S1', 'S3'])
        self.assertIs(vb['required'], False)
        self.assertIn('vibehub.mjs resolve --query', vb['actions'])
        self.assertIn('静默降级', vb['actions'])
        self.assertIn('不声称拉取风格库或输出设计token', vb['forbidden'])

    def test_phase_skills_degrades_gracefully_when_vibehub_missing_in_s1_and_s3(self):
        with tempfile.TemporaryDirectory(prefix='vb-degrade-') as tmp:
            roots_dir = Path(tmp) / 'skills-without-vibehub'
            for item in skill_registry.load_catalog():
                if item['name'] == 'vibehub':
                    continue
                sdir = roots_dir / item['name']
                sdir.mkdir(parents=True, exist_ok=True)
                (sdir / 'SKILL.md').write_text('# ' + item['name'] + '\n', encoding='utf-8')

            # S1：缺 vibehub 时 status 仍为 pass，diagnostics 为空，标注 optional 降级
            s1 = skill_registry.phase_skills('S1', {'skillRoots': [str(roots_dir)]})
            self.assertEqual(s1['status'], 'pass', s1['diagnostics'])
            self.assertEqual(s1['diagnostics'], [])
            self.assertIn('vibehub', [r['name'] for r in s1['requirements']])
            self.assertEqual(s1['availability']['vibehub']['status'], 'missing')
            self.assertTrue(s1['availability']['vibehub'].get('optional'))

            # S3（有前端能力）：缺 vibehub 时同样优雅降级，不报 SKILL_DEPENDENCY_MISSING
            s3 = skill_registry.phase_skills('S3', {'capabilities': ['frontend'], 'skillRoots': [str(roots_dir)]})
            self.assertEqual(s3['status'], 'pass', s3['diagnostics'])
            self.assertEqual(s3['diagnostics'], [])
            self.assertIn('vibehub', [r['name'] for r in s3['requirements']])
            self.assertEqual(s3['availability']['vibehub']['degraded'], 'optional_skill_missing')

            # S3（纯后端无界面项目）：stylekit 与 vibehub 均归入 disabled
            s3_be = skill_registry.phase_skills('S3', {'capabilities': ['backend', 'cli'], 'skillRoots': [str(roots_dir)]})
            self.assertEqual(s3_be['status'], 'pass')
            disabled_names = {d['name'] for d in s3_be['disabled']}
            self.assertIn('stylekit', disabled_names)
            self.assertIn('vibehub', disabled_names)

            # 对照：必需技能 stylekit 缺失时 S3 依然严格返回 blocked + SKILL_DEPENDENCY_MISSING
            shutil.rmtree(roots_dir / 'stylekit')
            s3_missing_req = skill_registry.phase_skills('S3', {'capabilities': ['frontend'], 'skillRoots': [str(roots_dir)]})
            self.assertEqual(s3_missing_req['status'], 'blocked')
            self.assertEqual([d['missing'] for d in s3_missing_req['diagnostics']], ['stylekit'])

    def test_s7_prompts_stay_clean_and_omit_vibehub_by_default(self):
        p = routing.payload_for('M1-T1')
        routing.set_frontend(p, 'M1-T1')
        p['pres']['handoff'].pop('vibehub', None)
        p['skillAvailability'].pop('vibehub', None)
        compiled_unconf = self.compiled(p)['tasks']['M1-T1']
        for role in ('implementation', 'review', 'resume', 'bug'):
            self.assertNotIn('vibehub', compiled_unconf[role])
        self.assertNotIn('vibehub', self.browser(p)['pure0'])

        p['pres']['handoff']['vibehub'] = {'enabled': False}
        self.assertNotIn('vibehub', self.compiled(p)['tasks']['M1-T1']['implementation'])


class Release3111VersionAndParityTests(unittest.TestCase):
    def test_version_3_11_1_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_11_1.py', install_project.TESTS)
        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        forbidden = 'fin' + 'esse'

        self.assertIn('version: "3.11.3"', (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig'))
        self.assertIn('version = "3.11.3"', (skill_root / 'native/bridge/Cargo.toml').read_text(encoding='utf-8'))

        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.11.1（2026-12-16）', zh_hist)
        for token in ('Visual Persona', 't_design', 'editorial', 'commerce-grid', 'vibehub'):
            self.assertIn(token, zh_hist)

        zh_checks = {
            'SKILL.md': ('视觉画像', 'editorial', 'commerce-grid', 'vibehub.mjs resolve'),
            'references/stages.md': ('视觉画像（Visual Persona）', 'fetch-style.py --search', 'commerce-grid', 'required: false'),
            'references/doc-structure.md': ('视觉画像（Visual Persona）', 'editorial', 'commerce-grid', 'vibehub.mjs resolve'),
            'references/density.md': ('editorial', 'commerce-grid', 'D1/D2/D4/D5/D6'),
            'references/presentation.md': ('视觉画像', 'commerce-grid', 'S1/S3可选术语校准'),
        }
        for rel, tokens in zh_checks.items():
            txt = (skill_root / rel).read_text(encoding='utf-8-sig')
            self.assertNotIn('\ufffd', txt, rel)
            self.assertNotIn(forbidden, txt.lower(), rel)
            for tok in tokens:
                self.assertIn(tok, txt, (rel, tok))

        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            self.assertIn('version: "3.11.3"', (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig'))
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.11.1 (2026-12-16)', en_hist)
            for token in ('Visual Persona', 't_design', 'editorial', 'commerce-grid', 'vibehub'):
                self.assertIn(token, en_hist)

            en_checks = {
                'SKILL.md': ('Visual Persona', 'editorial', 'commerce-grid', 'vibehub.mjs resolve'),
                'references/stages.md': ('Visual Persona', 'fetch-style.py --search', 'commerce-grid', 'required: false'),
                'references/doc-structure.md': ('Visual Persona', 'editorial', 'commerce-grid', 'vibehub.mjs resolve'),
                'references/density.md': ('editorial', 'commerce-grid', 'D1/D2/D4/D5/D6'),
                'references/presentation.md': ('Visual Persona', 'commerce-grid', 'S1/S3 optional terminology calibration'),
            }
            for rel, tokens in en_checks.items():
                txt = (en_pkg / rel).read_text(encoding='utf-8-sig')
                self.assertNotIn('\ufffd', txt, rel)
                self.assertNotIn(forbidden, txt.lower(), rel)
                for tok in tokens:
                    self.assertIn(tok, txt, ('en:' + rel, tok))

        for vault in (repo_root / 'obsidian-vault/SKILL.md', repo_root / '_install/claude/obsidian-vault/SKILL.md'):
            if vault.is_file():
                self.assertIn('version: "3.11.3"', vault.read_text(encoding='utf-8-sig'))


if __name__ == '__main__':
    unittest.main()
