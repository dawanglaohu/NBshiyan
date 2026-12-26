#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.11.0 回归套件：前端空间布局与质检体系升级。

覆盖：
1) 解绑 vibehub 强依赖（未配置或 enabled=false 时零报错且零占位输出，enabled=true 保持依赖校验）与 stylekit 皮肤红线；
2) build_style_ledger 保留 pages / slots / layoutBlueprint，S7 按任务绑定 pageId 精准注入本页 layoutBlueprint（兼容无该字段旧项目）；
3) review.py X24 与 stage.py S3 门禁校验 layoutBlueprint 必填五字段非空及同屏核心指标零重复分配；
4) density_probe.js 默认四视口（1440x900,1280x800,1024x768,390x844）、--screenshots-dir 落盘与 6 类确定性 DOM 几何检查；
5) frontendBase / frontendIntegration 审查提示词的四视口截图视觉复审规则及托管审查 10,000 字符上限；
6) 版本号 3.11.0、双语 history.md 与无禁词校验。
"""
import copy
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
import build_docs
import install_project
import test_prompt_routing as routing
import test_release_2_3_prompts as prompts
import test_stage as stagecase


SAMPLE_BP_MONITOR = {
    'archetype': 'monitor-matrix',
    'primaryFocus': '10路频道健康矩阵表（首屏占比>=65%）',
    'zones': {
        'topStrip': '全宽紧凑遥测带 <=44px',
        'primaryMatrix': '1440: minmax(0,1.95fr); 1024: 1fr 单列置顶; 390: 1fr 首列sticky<=32%',
        'auxRail': '1440: minmax(300px,340px); 1024/390: 主表下方单列',
    },
    'metricOwnership': {
        'topStrip': ['sessionState', 'activeChannels', 'aggregateMbps'],
        'primaryMatrix': ['channelStatus', 'lagMs', 'reconnectCount'],
        'auxRail': ['volumeFreeGb', 'walFlushLag', 'alertStream'],
    },
    'surfaceTiers': {
        'canvas': '#0a0e12 底布',
        'primary': '#10161d 主矩阵面板',
        'auxiliary': '无框弱分隔辅助侧栏',
    },
}

SAMPLE_BP_SETTINGS = {
    'archetype': 'form-wizard',
    'primaryFocus': '采集参数左对齐表单列',
    'zones': {
        'formMain': '1440: minmax(0,780px); 1024/390: 1fr',
        'previewSide': '1440: 320px; 1024/390: 下置折叠',
    },
    'metricOwnership': {
        'effectiveRateLimit': 'previewSide',
        'dirtyFieldCount': 'formMain',
    },
    'surfaceTiers': {
        'canvas': '#0a0e12',
        'primary': '#10161d',
        'auxiliary': 'transparent',
    },
}


@unittest.skipUnless(shutil.which('node'), 'needs node')
class VibehubAndStylekitBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)

    browser = routing.PromptRoutingTests.browser
    compiled = routing.PromptRoutingTests.compiled
    run_node = routing.PromptRoutingTests.run_node

    def test_vibehub_omitted_or_false_is_silent_and_true_enforces_availability(self):
        p = routing.payload_for('M1-T1')
        routing.set_frontend(p, 'M1-T1')
        # 1) 未配置 handoff.vibehub：不报 SKILL_CONFIG_MISSING，也不出现 vibehub 字样
        p['pres']['handoff'].pop('vibehub', None)
        res_unconfigured = self.compiled(p)
        impl_text = res_unconfigured['tasks']['M1-T1']['implementation']
        self.assertTrue(impl_text.startswith('## 本轮任务'), impl_text)
        self.assertNotIn('SKILL_CONFIG_MISSING', impl_text)
        self.assertNotIn('vibehub', impl_text)
        self.assertNotIn('vibehub', self.browser(p)['pure0'])

        # 2) enabled=False：同样静默省略，不输出 "vibehub：disabled"
        p['pres']['handoff']['vibehub'] = {'enabled': False}
        impl_false = self.compiled(p)['tasks']['M1-T1']['implementation']
        self.assertNotIn('vibehub', impl_false)
        self.assertNotIn('vibehub：disabled', impl_false)

        # 3) enabled=True：正常输出 vibehub 卡片；缺失技能时阻断派发
        p['pres']['handoff']['vibehub'] = {'enabled': True}
        impl_true = self.compiled(p)['tasks']['M1-T1']['implementation']
        self.assertIn('vibehub@', impl_true)
        p['skillAvailability'].pop('vibehub')
        blocked = self.browser(p, actions=[{'kind': 'impl', 'id': 'M1-T1'}])
        self.assertEqual(blocked['copied'], [])
        self.assertTrue(blocked['tasks']['M1-T1']['locked'])

    def test_stylekit_skin_boundary_ignores_marketing_container_params(self):
        p = routing.payload_for('M1-T1')
        routing.set_frontend(p, 'M1-T1')
        p['pres']['handoff'].pop('vibehub', None)
        text = self.compiled(p)['tasks']['M1-T1']['implementation']
        for token in ('stylekit仅取皮肤Token', '皮肤Token', 'density.md', 'layoutBlueprint', '禁输出术语科普或教学链接'):
            self.assertIn(token, text)
        for slimmed in ('Page max-width', 'max-w-5xl', '1100px', 'Section gap:32px', 'py-12'):
            self.assertNotIn(slimmed, text)


@unittest.skipUnless(shutil.which('node'), 'needs node')
class StyleLedgerAndLayoutBlueprintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)

    browser = routing.PromptRoutingTests.browser
    compiled = routing.PromptRoutingTests.compiled
    run_node = routing.PromptRoutingTests.run_node

    def test_build_style_ledger_preserves_pages_slots_and_layout_blueprints(self):
        with tempfile.TemporaryDirectory(prefix='ledger-v311-') as tmp:
            doc = fixture(Path(tmp))
            raw_ledger = {
                'schemaVersion': 2,
                'foundationTask': 'M1-T1',
                'tokens': [{'name': '--bg-canvas', 'value': '#0a0e12', 'category': 'color'}],
                'slots': ['topbar-telemetry', 'main-matrix', 'aux-rail'],
                'components': [
                    {'name': 'StatusPill', 'path': 'web/ui.js', 'states': ['ok', 'warn', 'paused'], 'slots': ['icon', 'label']}
                ],
                'pages': [
                    {
                        'id': 'page-monitor',
                        'path': '/',
                        'type': 'work',
                        'density': 8,
                        'slots': ['main-matrix', 'aux-rail'],
                        'layoutBlueprint': SAMPLE_BP_MONITOR,
                    },
                    {
                        'id': 'page-settings',
                        'path': '/settings',
                        'type': 'form',
                        'density': 7,
                        'layoutBlueprint': SAMPLE_BP_SETTINGS,
                    },
                ],
            }
            (doc / '_run/style-ledger.json').write_text(json.dumps(raw_ledger, ensure_ascii=False), encoding='utf-8')
            sl = build_docs.build_style_ledger(doc, {'handoff': {'design': {'register': 'product', 'style': 'developer-terminal'}}})
            self.assertIsNotNone(sl)
            self.assertEqual(sl['slots'], ['topbar-telemetry', 'main-matrix', 'aux-rail'])
            self.assertEqual(sl['components'][0]['slots'], ['icon', 'label'])
            self.assertEqual(len(sl['pages']), 2)
            self.assertEqual(sl['pages'][0]['id'], 'page-monitor')
            self.assertEqual(sl['pages'][0]['layoutBlueprint']['archetype'], 'monitor-matrix')
            self.assertIn('page-monitor', sl['layoutBlueprints'])
            self.assertIn('page-settings', sl['layoutBlueprints'])

    def test_prompt_injects_only_bound_page_layout_blueprint_and_tolerates_legacy_projects(self):
        p = routing.payload_for('M1-T1', 'M1-T2', 'M1-T3', deps={'M1-T2': ['M1-T1'], 'M1-T3': ['M1-T1']})
        routing.set_frontend(p, 'M1-T1', 'M1-T2', 'M1-T3')
        p['pres']['handoff'].pop('vibehub', None)
        # 旧项目无 layoutBlueprint：完全兼容（前置 M1-T1 已落地后解锁 M1-T2、M1-T3）
        legacy = self.compiled(p, progress={'M1-T1': 'done'})['tasks']['M1-T2']['implementation']
        self.assertTrue(legacy.startswith('## 本轮任务'))
        self.assertNotIn('布局蓝图（页面', legacy)

        # 绑定不同 pageId：M1-T2 -> page-monitor，M1-T3 -> page-settings
        p['handoff']['contracts']['M1-T2']['context']['pages'] = [
            {'id': 'page-monitor', 'ownerTask': 'M1-T2', 'entryType': 'menu', 'path': '/'}
        ]
        p['handoff']['contracts']['M1-T3']['context']['pages'] = [
            {'id': 'page-settings', 'ownerTask': 'M1-T3', 'entryType': 'menu', 'path': '/settings'}
        ]
        p['styleLedger'] = {
            'schemaVersion': 2,
            'foundationTask': 'M1-T1',
            'card': 'register=product; slug=developer-terminal | tokens: --bg=#0a0e12',
            'tokensCount': 1,
            'components': [{'name': 'MatrixTable', 'path': 'web/table.js', 'states': ['ready'], 'slots': ['colgroup']}],
            'pages': [
                {'id': 'page-monitor', 'layoutBlueprint': SAMPLE_BP_MONITOR},
                {'id': 'page-settings', 'layoutBlueprint': SAMPLE_BP_SETTINGS},
            ],
            'layoutBlueprints': {
                'page-monitor': SAMPLE_BP_MONITOR,
                'page-settings': SAMPLE_BP_SETTINGS,
            },
        }
        out = self.compiled(p, progress={'M1-T1': 'done'})['tasks']
        t2_impl = out['M1-T2']['implementation']
        t3_impl = out['M1-T3']['implementation']
        self.assertIn('布局蓝图（页面 page-monitor）：', t2_impl)
        self.assertIn('monitor-matrix', t2_impl)
        self.assertNotIn('page-settings', t2_impl)
        self.assertNotIn('form-wizard', t2_impl)

        self.assertIn('布局蓝图（页面 page-settings）：', t3_impl)
        self.assertIn('form-wizard', t3_impl)
        self.assertNotIn('page-monitor', t3_impl)
        self.assertNotIn('monitor-matrix', t3_impl)

    def test_review_x24_and_s3_gate_validate_layout_blueprint_fields_and_duplicate_metrics(self):
        with tempfile.TemporaryDirectory(prefix='x24-gate-') as tmp:
            doc = fixture(Path(tmp))
            ui_path = hc.source_file(doc, 11)[0]
            base_ui = (
                '# 11. UI\n\nregister 判定：product\n\n```css\n:root { --bg: #0a0e12; }\n```\n\n'
                '### 间距与容器契约\n\nDENSITY 8\n\n'
                '```entry-declarations\n{"schemaVersion": 2, "pages": []}\n```\n'
            )
            ui_path.write_text(base_ui, encoding='utf-8')
            pres = hc.read_json(doc / '_run/presentation.json')
            pres['handoff']['capabilities'] = ['frontend', 'backend']
            pres['handoff']['design'] = {
                'register': 'product',
                'style': 'developer-terminal',
                'tokens': '--bg:#0a0e12',
                'components': 'MatrixTable',
                'spacing': 'D8',
            }
            hc.write_json(doc / '_run/presentation.json', pres)

            # 1) 合法 layoutBlueprint（两种 metricOwnership 结构均应通过）
            (doc / '_run/style-ledger.json').write_text(
                json.dumps({'pages': [{'id': 'p1', 'layoutBlueprint': SAMPLE_BP_MONITOR},
                                      {'id': 'p2', 'layoutBlueprint': SAMPLE_BP_SETTINGS}]}, ensure_ascii=False),
                encoding='utf-8',
            )
            rep_ok = review.review(str(doc))
            self.assertEqual([i for i in rep_ok.items if i['code'] == 'X24'], [])

            # 2) 缺少必填字段 surfaceTiers -> X24 BLOCK
            bad_missing = copy.deepcopy(SAMPLE_BP_MONITOR)
            bad_missing['surfaceTiers'] = {}
            (doc / '_run/style-ledger.json').write_text(
                json.dumps({'layoutBlueprint': bad_missing}, ensure_ascii=False), encoding='utf-8'
            )
            rep_miss = review.review(str(doc))
            x24_miss = [i for i in rep_miss.items if i['code'] == 'X24']
            self.assertEqual(len(x24_miss), 1)
            self.assertEqual(x24_miss[0]['level'], 'BLOCK')
            self.assertIn('surfaceTiers', x24_miss[0]['msg'])

            # 3) 同一核心指标被重复分配到两个首屏区块（Zone -> Metrics 冲突）
            bad_dup_zone = copy.deepcopy(SAMPLE_BP_MONITOR)
            bad_dup_zone['metricOwnership'] = {
                'topStrip': ['activeChannels', 'aggregateMbps'],
                'auxRail': ['volumeFreeGb', 'aggregateMbps'],
            }
            (doc / '_run/style-ledger.json').write_text(
                json.dumps({'layoutBlueprint': bad_dup_zone}, ensure_ascii=False), encoding='utf-8'
            )
            rep_dup1 = review.review(str(doc))
            x24_dup1 = [i for i in rep_dup1.items if i['code'] == 'X24']
            self.assertEqual(len(x24_dup1), 1)
            self.assertIn('aggregateMbps', x24_dup1[0]['msg'])

            # 4) 同一核心指标被分配给列表中的两个区块（Metric -> [Zone1, Zone2] 冲突）与 S3 关卡阻断
            bad_dup_metric = copy.deepcopy(SAMPLE_BP_SETTINGS)
            bad_dup_metric['metricOwnership'] = {'effectiveRateLimit': ['formMain', 'previewSide']}
            (doc / '_run/style-ledger.json').write_text(
                json.dumps({'layoutBlueprint': bad_dup_metric}, ensure_ascii=False), encoding='utf-8'
            )
            s3_problems = stagecase.stage.gate_s3(doc, review.review(str(doc)).items)
            self.assertTrue(any('[X24]' in s and 'effectiveRateLimit' in s for s in s3_problems), s3_problems)


@unittest.skipUnless(shutil.which('node'), 'needs node')
class DensityProbeGeometryTests(unittest.TestCase):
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

    def test_six_new_dom_geometry_checks_in_browser_probe(self):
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
      const walk = (el) => {
        el.children.forEach(ch => {
          if (sel === '*' || sel === 'body *' || (sel === '[class]' && ch.className) || ch.matches(sel)) out.push(ch);
          walk(ch);
        });
      };
      walk(this);
      return out;
    },
    querySelector: function(sel) { return this.querySelectorAll(sel)[0] || null; }
  };
  if (opts.text) node.childNodes.push({nodeType: 3, nodeValue: opts.text, _rect: opts.textRect || rect});
  return node;
}

function runScene(vw, vh, buildFn) {
  const html = makeNode('HTML', {rect: {left: 0, top: 0, width: vw, height: vh}, clientWidth: vw, scrollWidth: vw});
  const body = makeNode('BODY', {rect: {left: 0, top: 0, width: vw, height: vh}});
  const main = makeNode('MAIN', {id: 'app-main', rect: {left: 16, top: 16, width: vw - 32, height: vh - 32},
    style: {backgroundColor: 'rgba(16, 22, 29, 1)'}});
  html.append(body);
  body.append(main);
  buildFn(main, makeNode);
  const doc = {
    documentElement: html,
    body: body,
    createRange: () => {
      let target = null;
      return {
        selectNodeContents: (n) => { target = n; },
        getBoundingClientRect: () => (target && (target._textRect || target._rect)) || {left: 0, right: 0, top: 0, bottom: 0, width: 0, height: 0}
      };
    },
    querySelector: (s) => (s === 'main' ? main : html.querySelector(s)),
    querySelectorAll: (s) => (s === 'body *' ? body.querySelectorAll('*') : html.querySelectorAll(s))
  };
  const win = {
    innerWidth: vw,
    innerHeight: vh,
    location: {href: 'http://127.0.0.1:8080/'},
    getComputedStyle: (el) => el._style
  };
  const ctx = {window: win, document: doc};
  vm.createContext(ctx);
  vm.runInContext(probeSrc, ctx);
  return ctx.densityProbe({type: 'work', density: 8});
}

// 场景 A：1440x900 触发 TEXT_OVERFLOW_CLIP_RISK + PRIMARY_TABLE_HSCROLL + DL_KV_MISALIGNED + SIBLING_OVERLAP
const desktopBad = runScene(1440, 900, (main, el) => {
  const wrap = el('DIV', {cls: 'table-wrap', rect: {left: 16, top: 20, width: 670, height: 300},
    clientWidth: 670, scrollWidth: 820, style: {overflowX: 'auto'}});
  const tbl = el('TABLE', {cls: 'matrix', rect: {left: 16, top: 20, width: 820, height: 260}, scrollWidth: 820});
  const tr = el('TR', {rect: {left: 16, top: 20, width: 820, height: 32}});
  const td1 = el('TD', {cls: 'status-cell', rect: {left: 16, top: 20, width: 80, height: 32},
    clientWidth: 80, scrollWidth: 148, text: 'PAUSED_LOW_DISK',
    textRect: {left: 16, top: 24, right: 164, bottom: 44, width: 148, height: 20},
    style: {overflowX: 'visible'}});
  const td2 = el('TD', {rect: {left: 96, top: 20, width: 120, height: 32}, text: '-9007199254740993'});
  tr.append(td1, td2);
  tbl.append(tr);
  wrap.append(tbl);

  const dl = el('DL', {cls: 'kv-grid', rect: {left: 700, top: 20, width: 720, height: 120},
    style: {display: 'grid', gridTemplateColumns: '220px 220px 220px'}});
  dl.append(
    el('DT', {rect: {left: 700, top: 20, width: 220, height: 24}, text: 'K1'}),
    el('DD', {rect: {left: 920, top: 20, width: 220, height: 24}, text: 'V1'}),
    el('DT', {rect: {left: 1140, top: 20, width: 220, height: 24}, text: 'K2'}),
    el('DD', {rect: {left: 700, top: 50, width: 220, height: 24}, text: 'V2'})
  );
  main.append(wrap, dl);
});

// 场景 B：1280x800 触发 MID_VIEWPORT_SQUEEZE（宽表在 50:50 分栏只占 <55%）+ ROW_WRAP_OVERLOAD（行内控件折 3 行）
const midBad = runScene(1280, 800, (main, el) => {
  const split = el('DIV', {cls: 'workspace-grid', rect: {left: 16, top: 20, width: 1248, height: 400},
    style: {display: 'grid', gridTemplateColumns: '618px 618px'}});
  const leftCol = el('SECTION', {cls: 'channels-col', rect: {left: 16, top: 20, width: 618, height: 380}});
  const rightCol = el('ASIDE', {cls: 'aux-col', rect: {left: 646, top: 20, width: 618, height: 380}});
  const tbl = el('TABLE', {rect: {left: 16, top: 20, width: 618, height: 300}, scrollWidth: 618});
  const tr = el('TR', {rect: {left: 16, top: 20, width: 618, height: 30}});
  for (let i = 0; i < 6; i++) tr.append(el('TD', {rect: {left: 16 + i * 100, top: 20, width: 100, height: 30}, text: 'C' + i}));
  tbl.append(tr);
  leftCol.append(tbl);

  const taskRow = el('DIV', {cls: 'task-row', rect: {left: 646, top: 30, width: 300, height: 110},
    style: {display: 'flex', flexDirection: 'row', flexWrap: 'wrap'}});
  taskRow.append(
    el('SPAN', {cls: 'badge', rect: {left: 646, top: 30, width: 120, height: 24}, text: 'B1'}),
    el('SPAN', {cls: 'badge', rect: {left: 646, top: 60, width: 120, height: 24}, text: 'B2'}),
    el('BUTTON', {rect: {left: 646, top: 90, width: 120, height: 28}, text: 'Act'})
  );
  rightCol.append(taskRow);
  split.append(leftCol, rightCol);
  main.append(split);
});

// 场景 C：390x844 触发 MOBILE_STICKY_EXCESS（两列 sticky 合计 210px / 390px = 53.8% > 35%）
const mobileBad = runScene(390, 844, (main, el) => {
  const tbl = el('TABLE', {cls: 'm-table', rect: {left: 12, top: 20, width: 366, height: 200}});
  const tr = el('TR', {rect: {left: 12, top: 20, width: 366, height: 32}});
  tr.append(
    el('TD', {cls: 'col-1', rect: {left: 12, top: 20, width: 95, height: 32}, style: {position: 'sticky', left: '0px'}, text: 'okx'}),
    el('TD', {cls: 'col-2', rect: {left: 107, top: 20, width: 115, height: 32}, style: {position: 'sticky', left: '95px'}, text: 'books5'}),
    el('TD', {cls: 'col-3', rect: {left: 222, top: 20, width: 144, height: 32}, text: 'RECORDING'})
  );
  tbl.append(tr);
  main.append(tbl);
});

// 场景 D：1440x900 合规页面（非对称双栏 + overflow:hidden 省略裁剪 + 2列 dl + 零横滚）-> 全部 pass
const desktopClean = runScene(1440, 900, (main, el) => {
  const split = el('DIV', {cls: 'layout', rect: {left: 16, top: 20, width: 1408, height: 500},
    style: {display: 'grid', gridTemplateColumns: '940px 456px', columnGap: '12px'}});
  const left = el('SECTION', {rect: {left: 16, top: 20, width: 940, height: 480},
    style: {backgroundColor: 'rgba(16, 22, 29, 1)'}});
  const tbl = el('TABLE', {rect: {left: 16, top: 20, width: 940, height: 320}, clientWidth: 940, scrollWidth: 940});
  const tr = el('TR', {rect: {left: 16, top: 20, width: 940, height: 30}});
  tr.append(
    el('TD', {rect: {left: 16, top: 20, width: 180, height: 30}, clientWidth: 180, scrollWidth: 210,
      style: {overflowX: 'hidden'}, text: 'PAUSED_LOW_DISK'}),
    el('TD', {rect: {left: 196, top: 20, width: 744, height: 30}, text: '-9007199254740993 ms'})
  );
  tbl.append(tr);
  left.append(tbl);

  const right = el('ASIDE', {rect: {left: 968, top: 20, width: 456, height: 480}});
  const dl = el('DL', {rect: {left: 968, top: 20, width: 456, height: 80},
    style: {display: 'grid', gridTemplateColumns: '120px 336px'}});
  dl.append(
    el('DT', {rect: {left: 968, top: 20, width: 120, height: 24}, text: 'WAL'}),
    el('DD', {rect: {left: 1088, top: 20, width: 336, height: 24}, text: '142.8 MB/s'})
  );
  right.append(dl);
  split.append(left, right);
  main.append(split);
});

process.stdout.write(JSON.stringify({desktopBad, midBad, mobileBad, desktopClean}));
""".replace('__PROBE_PATH__', json.dumps(str(self.PROBE)))
        res = self.run_js(script)
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)

        db = data['desktopBad']
        self.assertEqual(db['verdict']['TEXT_OVERFLOW_CLIP_RISK'], 'fail')
        self.assertEqual(db['verdict']['PRIMARY_TABLE_HSCROLL'], 'fail')
        self.assertEqual(db['verdict']['DL_KV_MISALIGNED'], 'fail')
        self.assertEqual(db['verdict']['SIBLING_OVERLAP'], 'fail')
        self.assertFalse(db['verdict']['layoutPass'])
        self.assertFalse(db['verdict']['pass'])

        mb = data['midBad']
        self.assertEqual(mb['verdict']['MID_VIEWPORT_SQUEEZE'], 'fail')
        self.assertEqual(mb['verdict']['ROW_WRAP_OVERLOAD'], 'fail')
        self.assertFalse(mb['verdict']['pass'])

        mob = data['mobileBad']
        self.assertEqual(mob['verdict']['MOBILE_STICKY_EXCESS'], 'fail')
        self.assertFalse(mob['verdict']['pass'])
        self.assertGreater(mob['mobileStickyExcess'][0]['ratio'], 0.35)

        clean = data['desktopClean']
        self.assertTrue(clean['verdict']['layoutPass'], clean['verdict'])
        self.assertTrue(clean['verdict']['pass'], clean['verdict'])
        self.assertEqual(clean['layoutIssues'], [])

    def test_cli_default_four_viewports_screenshots_dir_and_mobile_failure_exit_code(self):
        with tempfile.TemporaryDirectory(prefix='dp-v311-cli-') as tmp:
            tmp_path = Path(tmp)
            fake_pw = tmp_path / 'fake_pw.js'
            fake_pw.write_text(r"""
const fs = require('fs');
module.exports = {chromium: {launch: async () => ({
  newContext: async (opts) => ({
    addInitScript: async () => {},
    newPage: async () => {
      let cur = null;
      return {
        goto: async (u) => { cur = u; },
        waitForSelector: async () => {},
        waitForTimeout: async () => {},
        url: () => cur,
        evaluate: async () => {
          const w = opts.viewport.width, h = opts.viewport.height;
          const failMob = process.env.FAIL_MOBILE === '1' && w < 768;
          return {
            viewport: {width: w, height: h},
            verdict: {pass: !failMob, MOBILE_STICKY_EXCESS: failMob ? 'fail' : 'n/a'}
          };
        },
        screenshot: async (o) => { fs.writeFileSync(o.path, 'PNG-' + opts.viewport.width + 'x' + opts.viewport.height); }
      };
    },
    close: async () => {}
  }),
  close: async () => {}
})}};
""", encoding='utf-8')
            shots = tmp_path / 'shots'
            res = self.run_js(
                None,
                args=[str(self.PROBE), 'http://127.0.0.1:9/', '--type', 'work', '--screenshots-dir', str(shots)],
                env={'DENSITY_PROBE_PLAYWRIGHT': str(fake_pw)},
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            rows = json.loads(res.stdout)
            self.assertEqual(
                [(r['viewport']['width'], r['viewport']['height']) for r in rows],
                [(1440, 900), (1280, 800), (1024, 768), (390, 844)],
            )
            for vp_tag in ('1440x900', '1280x800', '1024x768', '390x844'):
                self.assertTrue((shots / ('density-' + vp_tag + '.png')).is_file(), vp_tag)

            # 手机端 MOBILE_STICKY_EXCESS 失败时，CLI 必须返回退出码 1（不能只在 >=1024 退出 1）
            res_mob_fail = self.run_js(
                None,
                args=[str(self.PROBE), 'http://127.0.0.1:9/', '--type', 'work'],
                env={'DENSITY_PROBE_PLAYWRIGHT': str(fake_pw), 'FAIL_MOBILE': '1'},
            )
            self.assertEqual(res_mob_fail.returncode, 1)


@unittest.skipUnless(shutil.which('node'), 'needs node')
class VisualReviewPromptAndCeilingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)

    browser = routing.PromptRoutingTests.browser
    compiled = routing.PromptRoutingTests.compiled
    run_node = routing.PromptRoutingTests.run_node

    def test_visual_review_rule_only_on_frontend_base_and_integration_reviews_within_ceiling(self):
        p = routing.payload_for('M1-T1', 'M1-T2', 'M1-T3', 'M1-T4',
                                deps={'M1-T2': ['M1-T1'], 'M1-T3': ['M1-T2']})
        # M1-T1: frontendBase (primitive), M1-T2: 非基座前端 primitive, M1-T3: frontendIntegration, M1-T4: backend integration
        routing.set_frontend(p, 'M1-T1', 'M1-T2', 'M1-T3')
        p['pres']['handoff'].pop('vibehub', None)
        p['pres']['handoff']['frontendBase'] = 'M1-T1'
        for tid in ('M1-T1', 'M1-T2'):
            cx = p['handoff']['contracts'][tid]['context']
            cx['acceptanceStage'] = 'primitive'
            cx['definition']['stage'] = 'primitive'
            cx['definition']['integrationTask'] = 'M1-T3'
        p['handoff']['contracts']['M1-T3']['context']['pages'] = [
            {'id': 'page-monitor', 'ownerTask': 'M1-T3', 'entryType': 'menu', 'path': '/'}
        ]
        p['styleLedger'] = {
            'schemaVersion': 2,
            'foundationTask': 'M1-T1',
            'card': 'register=product; slug=developer-terminal | tokens: --bg=#0a0e12',
            'tokensCount': 1,
            'components': [{'name': 'MatrixTable', 'path': 'web/table.js', 'states': ['ready']}],
            'layoutBlueprints': {'page-monitor': SAMPLE_BP_MONITOR},
        }
        res = self.browser(p, progress={'M1-T1': 'review', 'M1-T2': 'review', 'M1-T3': 'review', 'M1-T4': 'review'})['tasks']
        rule_tag = '四视口截图视觉复审'
        # frontendBase 与 frontendIntegration 的代码审查带此规则
        self.assertIn(rule_tag, res['M1-T1']['review'])
        self.assertIn(rule_tag, res['M1-T3']['review'])
        for item in ('主次焦点', '重复指标/卡片堆砌', '对齐基线', '中窄屏变形', 'CSS级返工点'):
            self.assertIn(item, res['M1-T3']['review'])
        # 非基座前端 primitive、纯后端任务、以及实施/续做/查 bug/契约预审均不带此规则
        self.assertNotIn(rule_tag, res['M1-T2']['review'])
        self.assertNotIn(rule_tag, res['M1-T4']['review'])
        self.assertNotIn(rule_tag, res['M1-T1']['compiled']['implementation'])
        self.assertNotIn(rule_tag, res['M1-T3']['compiled']['bug'])

        # 托管模式（EXTRA.hosted = true）审查提示词严格 <= 10,000 字符上限
        hosted_expr = "compileTask(ctx.DT.tasks[2],'review')"
        p_hosted = copy.deepcopy(p)
        p_hosted['runtime']['tasks']['M1-T3'].update(
            status='review',
            reviewRound=1,
            hasPriorRework=True,
            reviewRecordId='M1-T3-review-round-1',
            reworkItems=['修复中屏 1280px 双栏未退化为单列', '补充表格单元格 text-overflow: ellipsis'],
            reviewEvidence=['web/styles.css:164 50:50 分栏挤压宽表'],
        )
        script = (
            "const vm=require('vm'),fs=require('fs');"
            "const d=JSON.parse(fs.readFileSync(0,'utf8'));"
            "const ctx={D:d.p,DT:d.p.data,PR:d.p.pres,EXTRA:{hosted:true},"
            "window:{MAINTENANCE:{pendingTasks:[],needsReview:[]}},localStorage:{getItem:()=>null,setItem:()=>{}},esc:String};"
            "vm.createContext(ctx);vm.runInContext(d.core,ctx);"
            "process.stdout.write(JSON.stringify(ctx." + hosted_expr + "));"
        )
        core = build_docs.prompt_compiler_core({}, {'pendingTasks': [], 'needsReview': []})
        proc = subprocess.run(['node', '-e', script], input=json.dumps({'p': p_hosted, 'core': core}, ensure_ascii=False),
                              text=True, encoding='utf-8', capture_output=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        hosted_out = json.loads(proc.stdout)
        self.assertEqual(hosted_out['status'], 'ready', hosted_out['diagnostics'])
        self.assertIn(rule_tag, hosted_out['text'])
        self.assertIn('review-verdict', hosted_out['text'])
        self.assertLessEqual(len(hosted_out['text']), prompts.LIMITS['review'])


class Release3110VersionTests(unittest.TestCase):
    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_11_0.py', install_project.TESTS)
        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        self.assertIn('version: "3.11.3"', (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig'))
        self.assertIn('version = "3.11.3"', (skill_root / 'native/bridge/Cargo.toml').read_text(encoding='utf-8'))
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.11.0（2026-12-15）', zh_hist)
        for token in ('vibehub', 'layoutBlueprint', 'TEXT_OVERFLOW_CLIP_RISK', 'PRIMARY_TABLE_HSCROLL',
                      'MOBILE_STICKY_EXCESS', 'DL_KV_MISALIGNED', 'SIBLING_OVERLAP', 'MID_VIEWPORT_SQUEEZE', 'X24'):
            self.assertIn(token, zh_hist)
        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            self.assertIn('version: "3.11.3"', (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig'))
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.11.0 (2026-12-15)', en_hist)
            for token in ('vibehub', 'layoutBlueprint', 'TEXT_OVERFLOW_CLIP_RISK', 'PRIMARY_TABLE_HSCROLL',
                          'MOBILE_STICKY_EXCESS', 'DL_KV_MISALIGNED', 'SIBLING_OVERLAP', 'MID_VIEWPORT_SQUEEZE', 'X24'):
                self.assertIn(token, en_hist)
        for vault in (repo_root / 'obsidian-vault/SKILL.md', repo_root / '_install/claude/obsidian-vault/SKILL.md'):
            if vault.is_file():
                self.assertIn('version: "3.11.3"', vault.read_text(encoding='utf-8-sig'))


if __name__ == '__main__':
    unittest.main()
