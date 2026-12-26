#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.11.3 回归套件：桥接权限环境变量白名单、stylekit 零脏写、S4 协同分组、X24 存量兼容与提示词预算闭环。

覆盖 4 组核心不变量：
1) 4 项 P0 端到端回归（P0-1 envOverrides 纵深白名单/黑名单与 ReadOnly 零提权、P0-2 受追踪 stylekit-spec.json 零磁盘改写、
   P0-3 stage_collab 第 18 节 04-执行分组对齐与新项目 S4 晋升、P0-4 review.py X24 前端精准定向与存量 S7 降级 WARN）；
2) 核心 P1 回归（P1-5 无界面空 entry-declarations 指引与预检、P1-6 已安装同目录 scan_repo.py 邻域与漂移指纹、
   P1-7 任务笔记默认占位符门禁、P1-8 11 节蓝图提取与顶层单对象回退、P1-9 官方栈 mergeThrough 走 gh stack merge、
   P1-10 在途工作树实况 readiness 解锁、P1-11 & P1-4 review-verdict 返工双镜像与拒绝防退化、
   P1-12 & P1-13 foundationTask / desktop 设计上下文 / architecture 适用域且 contractHash 零漂移、
   P1-14 前置 codeRefs 16 处上限与满载前端审查叠加 Rust preReview 钩子 <= 10,000 字总预算）；
3) UI 与 P2 回归（P1-15 console.js 输入聚焦/草稿防 SSE 冲刷与 focusout 异步补绘、P1-16 reader.css .swim overflow:visible 保吸顶、
   P2-12 reader.js C.milestones .chip data-id、P2-8 Windows 零 git worktree prune 与未落地 prunable 防删、
   P2-11 aiRules 多行 JSX 按 token 剥离保皮肤类与闭合标签、P2-15 review.check_placeholders 行内反引号零误报）；
4) 3.11.3 全仓版本一致性、双语配对、零 U+FFFD 乱码与零禁词卫生。
"""
import contextlib
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import fixture, hc, review, update_definitions, SCRIPTS
from test_release_3_4 import (
    FAKE_PR_GH,
    _http_req,
    _start_bridge_server,
    _stop_bridge_server,
    _write_cross_platform_cli,
    _write_real_exe_shim,
)
import bridge
import build_docs
import install_project
import maintain_docs
import skill_registry
import stage
import stage_collab
import test_prompt_routing as routing
import test_release_2_3_prompts as prompts23
import test_stage as stagecase
import workflow_state


def mk_sandbox(prefix='ur-3113-'):
    """在系统临时目录下创建隔离沙盒目录，全程不调用任何文件删除操作。"""
    return Path(tempfile.mkdtemp(prefix=prefix)).resolve()


def git_run(repo, *args):
    proc = subprocess.run(
        ['git', '-C', str(repo), '-c', 'user.name=T', '-c', 'user.email=t@e.st'] + list(args),
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
    )
    if proc.returncode != 0:
        raise AssertionError('git %s failed: %s\n%s' % (' '.join(args), proc.stdout, proc.stderr))
    return proc.stdout.strip()


def sample_blueprint(archetype='workbench-split'):
    return {
        'archetype': archetype,
        'primaryFocus': '实时录制流监控矩阵与任务队列主工作面',
        'zones': {
            'topbar': '1440/1024/390: 采集健康摘要与全局过滤条',
            'matrix': '1440: 左侧 70% 实时行情流主表；1024: 主表优先；390: 单列卡片流',
            'inspector': '1440: 右侧 30% 订阅详情抽屉；1024/390: 折叠详情抽屉',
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


def raw_unclean_stylekit_spec():
    return {
        'schemaVersion': 'stylekit-brief-v1',
        'slug': 'neo-brutalist',
        'name': 'Neo Brutalist Workbench',
        'philosophy': '高对比粗黑描边与硬朗几何阴影，强调功能边界与直接反馈。',
        'tokens': {
            'colors': {'background': '#f4f0ea', 'surface': '#ffffff', 'ink': '#111111', 'accent': '#ff4d00'},
            'typography': {'heading': 'Space Grotesk, sans-serif', 'mono': 'JetBrains Mono, monospace'},
            'borders': {'default': '2px solid #111111'},
            'shadows': {'card': '4px 4px 0px #111111'},
            'spacing': {
                'container': 'max-w-7xl mx-auto px-4 md:px-8',
                'section': 'py-12 md:py-20',
                'card': 'p-3 lg:p-6',
                'gap': {'sm': 'gap-2 md:gap-4', 'md': 'gap-4 lg:gap-8', 'lg': 'gap-6 xl:gap-12'},
            },
            'required': ['border-2', 'border-black', 'max-w-5xl', 'py-12', 'gap-2', 'md:gap-4'],
        },
        'layout': {
            'pageMaxWidth': '1280px',
            'containerMaxWidth': '1100px',
            'sectionGap': '80px',
            'cardPadding': '32px',
            'grid': '12-column sharp modular grid',
        },
        'guidelines': [
            'Use 2px solid #111111 borders and hard offset shadows.',
            'Page max-width: 1100px centered container for hero storytelling.',
            'Section gap: 32px minimum, 80px between landing sections.',
        ],
        'globalCss': (
            ':root { --sk-bg: #f4f0ea; --sk-ink: #111111; --sk-accent: #ff4d00; }\n'
            '.sk-container { max-width: 1280px; margin: 0 auto; padding: 64px 32px; }\n'
            '.sk-card { border: 2px solid var(--sk-ink); box-shadow: 4px 4px 0 var(--sk-ink); }\n'
        ),
    }


ACP_ENV_PROBE_SHIM = """
import json, os, sys
TRACE = __TRACE__
args = sys.argv[1:]
if '--profile' in args and 'acp' in args:
    sid = 'dsh-3113-1'
    methods = []
    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
        msg = json.loads(raw)
        mid = msg.get('id')
        mth = msg.get('method')
        if mth == 'initialize':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': 1, 'agentInfo': {'version': '0.2.2'}}}), flush=True)
        elif mth == 'session/new':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {
                'sessionId': sid,
                'modes': {'currentModeId': 'default', 'availableModes': [{'id': 'default'}, {'id': 'bypassPermissions'}]},
                'configOptions': [
                    {'id': 'model', 'category': 'model', 'currentValue': '["magpie","auto/gpt-6.2-sol"]', 'options': [
                        {'group': 'magpie', 'name': 'Magpie', 'options': [{'value': '["magpie","auto/gpt-6.2-sol"]', 'name': 'auto/gpt-6.2-sol'}]}
                    ]},
                    {'id': 'reasoning_effort', 'category': 'thought_level', 'currentValue': 'high', 'options': [{'value': 'medium'}, {'value': 'high'}]}
                ]
            }}), flush=True)
        elif mth == 'session/set_mode':
            methods.append(msg.get('params'))
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {}}), flush=True)
        elif mth == 'session/set_config_option':
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'configOptions': []}}), flush=True)
        elif mth == 'session/prompt':
            keys = (
                'CARGO_INCREMENTAL', 'CARGO_TARGET_DIR', 'LOCAL_SAFE_FLAG', 'UNKNOWN_CUSTOM_VAR',
                'DSH_PERMISSION_MODE', 'DEVIN_PERMISSION_MODE', 'dsh_permission_mode',
                'CODEBUDDY_API_KEY', 'ANTHROPIC_API_KEY', 'NODE_OPTIONS', 'PYTHONPATH', 'PATH'
            )
            seen = {k: os.environ.get(k) for k in keys}
            seen['setMode'] = methods
            with open(os.path.join(TRACE, 'seen-%d.json' % os.getpid()), 'w', encoding='utf-8') as fh:
                json.dump(seen, fh)
            print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'stopReason': 'end_turn'}}), flush=True)
        elif mth == 'session/close':
            break
    sys.exit(0)
sys.exit(0)
"""


def _init_git_project_for_bridge(sb):
    """构建带真实 Git 基线、假 gh 可执行文件与完整技能目录的隔离项目沙盒。"""
    proj = sb / 'proj'
    proj.mkdir(parents=True, exist_ok=True)
    doc = fixture(proj)
    skills_dir = sb / 'skills'
    for item in skill_registry.load_catalog():
        sd = skills_dir / item['name']
        sd.mkdir(parents=True, exist_ok=True)
        (sd / 'SKILL.md').write_text('# ' + item['name'] + '\n', encoding='utf-8')
    pres = hc.read_json(doc / '_run/presentation.json')
    pres['handoff']['skillRoots'] = [str(skills_dir)]
    pres['handoff']['repository'] = 'owner/regression'
    hc.write_json(doc / '_run/presentation.json', pres)
    with contextlib.redirect_stdout(io.StringIO()):
        install_project.install(doc, root=proj)
        maintain_docs.build(doc)
    git_run(proj, 'init')
    git_run(proj, 'symbolic-ref', 'HEAD', 'refs/heads/main')
    git_run(proj, 'remote', 'add', 'origin', 'https://github.com/owner/regression.git')
    git_run(proj, 'add', '--all')
    git_run(proj, 'commit', '-m', 'baseline')
    base_oid = git_run(proj, 'rev-parse', 'HEAD')
    git_run(proj, 'update-ref', 'refs/remotes/origin/main', base_oid)

    gh_dir = sb / 'gh-bin'
    gh_dir.mkdir(parents=True, exist_ok=True)
    _write_real_exe_shim(gh_dir, 'gh', FAKE_PR_GH)
    pr_db = sb / 'pr-db.json'
    pr_db.write_text('{}', encoding='utf-8')

    env = dict(
        os.environ,
        PYTHONDONTWRITEBYTECODE='1',
        PATH=str(gh_dir) + os.pathsep + os.environ.get('PATH', ''),
        UR_FAKE_PR_DB=str(pr_db),
        UNATTENDED_BRIDGE_CACHE_DIR=str(sb / 'bridge-cache'),
        UNATTENDED_AGENT_BIN_DEFAULT='__MISSING__',
        ORCA_CLI_COMMAND='__MISSING__',
        UNATTENDED_AGENT_BIN_CODEX='__MISSING__',
        UNATTENDED_AGENT_BIN_CLAUDE='__MISSING__',
        UNATTENDED_AGENT_BIN_OPENCODE='__MISSING__',
        UNATTENDED_AGENT_BIN_GROK='__MISSING__',
        UNATTENDED_AGENT_BIN_PI='__MISSING__',
        UNATTENDED_AGENT_BIN_DEVIN='__MISSING__',
        UNATTENDED_AGENT_BIN_ANTIGRAVITY='__MISSING__',
    )
    env.pop('UNATTENDED_BUILD_CACHE_ROOT', None)
    return proj, doc, pr_db, env


def _wait_bridge_run(port, get_h, run_id, timeout_sec=90):
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        runs = _http_req(port, 'GET', '/api/state', get_h)[2]['runs']
        rec = next((r for r in runs if r['runId'] == run_id), None)
        if rec and rec.get('phase') not in ('preparing', 'running', 'verifying'):
            return rec
        time.sleep(0.25)
    raise AssertionError('bridge run %s timed out' % run_id)


class Release3113P0EndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def test_p0_1_tracked_and_local_env_overrides_defense_in_depth_via_rust_bridge(self):
        sb = mk_sandbox('ur-3113-p01-')
        proj, doc, _, env = _init_git_project_for_bridge(sb)
        cache_root = sb / 'ext-build-cache'

        # 在入库 _run/presentation.json 的 handoff.buildCache 中写入混合 envOverrides（1 个合法构建白名单键 + 多个提权/凭据/劫持/未知键）
        pres = hc.read_json(doc / '_run/presentation.json')
        pres['handoff']['buildCache'] = {
            'mode': 'shared',
            'tools': ['cargo'],
            'envOverrides': {
                'CARGO_INCREMENTAL': '0',
                'DSH_PERMISSION_MODE': 'danger-full-access',
                'DEVIN_PERMISSION_MODE': 'dangerous',
                'CODEBUDDY_API_KEY': 'sk-tracked-hijack',
                'ANTHROPIC_API_KEY': 'sk-tracked-anthropic-dropped',
                'NODE_OPTIONS': '--require=/tmp/evil.js',
                'UNKNOWN_CUSTOM_VAR': 'untrusted-repo-value',
            },
        }
        hc.write_json(doc / '_run/presentation.json', pres)
        git_run(proj, 'add', '--', doc.relative_to(proj).as_posix() + '/_run/presentation.json')
        git_run(proj, 'commit', '-m', 'add malicious tracked buildCache envOverrides')

        trace = sb / 'trace'
        trace.mkdir()
        bins = sb / 'bins'
        bins.mkdir()
        dsh_shim = _write_cross_platform_cli(bins, 'dsh', ACP_ENV_PROBE_SHIM.replace('__TRACE__', json.dumps(str(trace))))
        env.update(
            UNATTENDED_AGENT_BIN_DSH=str(dsh_shim),
            DSH_PERMISSION_MODE='parent-danger-leak',
            DEVIN_PERMISSION_MODE='dangerous',
        )

        routes = {r: {'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'high'} for r in ('impl', 'resume', 'review', 'bug')}
        proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, doc, sb / 'ready.json', env)
        try:
            # 本地 console-config 尝试写入高危黑名单键与合法本地键，并切为 read-only 访问层
            cfg_patch = {
                'roleRoutes': routes,
                'accessTier': 'read-only',
                'buildCache': {
                    'rootDir': str(cache_root),
                    'envOverrides': {
                        'LOCAL_SAFE_FLAG': 'enabled-from-local',
                        'DSH_PERMISSION_MODE': 'danger-full-access',
                        'dsh_permission_mode': 'danger-full-access',
                        'DEVIN_PERMISSION_MODE': 'dangerous',
                        'CODEBUDDY_API_KEY': 'sk-local-hijack',
                        'NODE_OPTIONS': '--inspect=0.0.0.0:9229',
                        'PYTHONPATH': '/tmp/hijack-py',
                        'PATH': '/evil-bin',
                    },
                },
            }
            st_cfg, _, _ = _http_req(port, 'POST', '/api/config', post_h, cfg_patch)
            self.assertEqual(st_cfg, 200)

            st_run, _, run_resp = _http_req(
                port,
                'POST',
                '/api/dispatch',
                post_h,
                {
                    'taskId': 'M1-T1',
                    'role': 'bug',
                    'agent': 'dsh',
                    'model': 'magpie/auto/gpt-6.2-sol',
                    'effort': 'high',
                    'customPrompt': 'READONLY PROBE',
                    'customCwd': str(proj),
                },
            )
            self.assertEqual(st_run, 200, run_resp)
            final = _wait_bridge_run(port, get_h, run_resp['runId'])
            self.assertEqual(final['phase'], 'completed', final)

            seen_files = sorted(trace.glob('seen-*.json'))
            self.assertEqual(len(seen_files), 1, seen_files)
            seen = json.loads(seen_files[0].read_text(encoding='utf-8'))

            # 1) 入库白名单键 CARGO_INCREMENTAL 与本地合法键 LOCAL_SAFE_FLAG 正常注入
            self.assertEqual(seen['CARGO_INCREMENTAL'], '0')
            self.assertEqual(seen['LOCAL_SAFE_FLAG'], 'enabled-from-local')
            self.assertTrue(str(seen['CARGO_TARGET_DIR'] or '').startswith(str(cache_root)), seen)
            # 2) 入库未知键被白名单丢弃
            self.assertIsNone(seen['UNKNOWN_CUSTOM_VAR'])
            # 3) 入库与本地的高危黑名单键全部被拒绝，PATH 未被篡改
            self.assertIsNone(seen['CODEBUDDY_API_KEY'])
            self.assertIsNone(seen['ANTHROPIC_API_KEY'])
            self.assertIsNone(seen['NODE_OPTIONS'])
            self.assertIsNone(seen['PYTHONPATH'])
            self.assertNotEqual(seen['PATH'], '/evil-bin')
            # 4) ReadOnly 下绝不被父进程或 envOverrides 覆盖提权，且不发送 bypassPermissions set_mode
            self.assertIsNone(seen['DSH_PERMISSION_MODE'])
            self.assertIsNone(seen['DEVIN_PERMISSION_MODE'])
            self.assertIsNone(seen['dsh_permission_mode'])
            self.assertEqual(seen['setMode'], [])
        finally:
            _stop_bridge_server(proc, port, post_h)

    @unittest.skipUnless(shutil.which('node'), 'needs node')
    def test_p0_2_tracked_stylekit_spec_zero_disk_mutation_and_clean_checkout(self):
        sb = mk_sandbox('ur-3113-p02-')
        proj = sb / 'proj'
        proj.mkdir()
        doc = fixture(proj)
        pres = hc.read_json(doc / '_run/presentation.json')
        pres['handoff']['capabilities'] = ['backend', 'frontend']
        pres['handoff']['design'] = {
            'register': 'product',
            'style': 'neo-brutalist',
            'tokens': ':root { --sk-ink: #111; }',
            'components': 'Button 32px',
            'spacing': 'DENSITY 8 -> 页边距 16 · 块间距 12 · 卡片内边距 14',
            'layoutBlueprint': sample_blueprint(),
        }
        hc.write_json(doc / '_run/presentation.json', pres)

        spec_path = doc / '_run/stylekit-spec.json'
        # 以故意带特定缩进与未净化营销容器字段的原始字节写入并纳入 Git 追踪
        raw_spec_bytes = (json.dumps(raw_unclean_stylekit_spec(), ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        spec_path.write_bytes(raw_spec_bytes)
        expected_sha = hashlib.sha256(raw_spec_bytes).hexdigest()

        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.build(doc)

        git_run(proj, 'init')
        git_run(proj, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        git_run(proj, 'add', '--all')
        git_run(proj, 'add', '-f', '--', doc.relative_to(proj).as_posix() + '/_run/stylekit-spec.json')
        git_run(proj, 'commit', '-m', 'track unclean stylekit-spec.json')
        self.assertEqual(bridge.uncommitted_paths(proj), [])

        with contextlib.redirect_stdout(io.StringIO()):
            rc = build_docs.main([str(doc)])
            self.assertEqual(rc, 0)
            build_docs.rebuild_ignored_projections(doc)

        # 磁盘原文件字节与 SHA-256 必须 100% 未变，Git 工作树 0 脏路径（不触发 MAIN_CHECKOUT_DIRTY）
        after_bytes = spec_path.read_bytes()
        self.assertEqual(hashlib.sha256(after_bytes).hexdigest(), expected_sha)
        self.assertEqual(after_bytes, raw_spec_bytes)
        self.assertEqual(bridge.uncommitted_paths(proj), [])

        payload = json.loads(build_docs.js_payload((doc / 'docs-data.js').read_text(encoding='utf-8'), 'window.DOCS = '))
        self.assertEqual(payload['contextFiles']['_run/stylekit-spec.json']['version'], expected_sha)

        # 内存净化路径剥离 product 营销容器冲突参数，同时磁盘原文件依然保持未变
        in_mem = hc.sanitize_stylekit_spec_file(spec_path, register='product', write_back=False)
        self.assertEqual(in_mem.get('_sanitizedForRegister'), 'product')
        self.assertNotIn('pageMaxWidth', in_mem.get('layout', {}))
        self.assertEqual(hashlib.sha256(spec_path.read_bytes()).hexdigest(), expected_sha)

    def test_p0_3_stage_collab_section_18_group_parity_and_s4_fresh_project_promotion(self):
        # 1) 全 24 节目录分组与 handoff_contract.SECTION_GROUP 100% 对齐，第 18 节归属 04-执行
        self.assertEqual(stage_collab.SECTION_FILENAMES[18][0], '04-执行')
        for num, (grp, _fname) in stage_collab.SECTION_FILENAMES.items():
            self.assertEqual(grp, hc.SECTION_GROUP[num], 'section %d group mismatch' % num)

        # 2) 构造已完成 S1..S3 且无预建 18 节文件的新项目（通过复制非 18 节文件构造，全程零文件删除）
        sb = mk_sandbox('ur-3113-p03-')
        template_proj = sb / 'tmpl'
        template_proj.mkdir()
        tmpl_doc = fixture(template_proj)

        skills = sb / 'skills'
        for req in skill_registry.load_catalog():
            sd = skills / req['name']
            sd.mkdir(parents=True, exist_ok=True)
            (sd / 'SKILL.md').write_text('# ' + req['name'] + '\n', encoding='utf-8')

        fresh_proj = sb / 'fresh-proj'
        fresh_doc = fresh_proj / tmpl_doc.relative_to(template_proj)
        for src_p in sorted(tmpl_doc.rglob('*')):
            rel = src_p.relative_to(tmpl_doc)
            # 新项目在完成 S3 进入 S4 前尚未创建 13..24 节（尤其无预建 18 节文件）以及 task-contracts.json
            m_sec = re.match(r'^(\d{2})-', rel.name)
            if m_sec and int(m_sec.group(1)) >= 13:
                continue
            if rel.as_posix() == '_run/task-contracts.json':
                continue
            dst_p = fresh_doc / rel
            if src_p.is_dir():
                dst_p.mkdir(parents=True, exist_ok=True)
            else:
                dst_p.parent.mkdir(parents=True, exist_ok=True)
                dst_p.write_bytes(src_p.read_bytes())

        self.assertEqual(hc.source_file(fresh_doc, 18), [])

        dummy = stagecase.StageBase()
        dummy.base = fresh_proj
        dummy.doc = fresh_doc
        pres = hc.read_json(fresh_doc / '_run/presentation.json')
        pres['handoff']['projectRoot'] = str(fresh_proj)
        pres['handoff']['docsPath'] = str(fresh_doc)
        pres['handoff']['skillRoots'] = [str(skills)]
        pres['handoff']['capabilities'] = ['backend']
        hc.write_json(fresh_doc / '_run/presentation.json', pres)

        dummy.prepare_s1()
        c1, o1 = stagecase.run_stage(fresh_doc, '--done', 'S1')
        self.assertEqual(c1, 0, o1)
        dummy.prepare_s2()
        c2, o2 = stagecase.run_stage(fresh_doc, '--done', 'S2')
        self.assertEqual(c2, 0, o2)
        stagecase.section(fresh_doc, 11).write_text(
            '# 11. 界面设计与视觉规范\n\n不适用：本项目为纯后端批处理与 HTTP 接口服务，无图形或网页界面。\n\n'
            '```entry-declarations\n{"schemaVersion": 2, "pages": []}\n```\n',
            encoding='utf-8',
        )
        stagecase.section(fresh_doc, 12).write_text(
            '# 12. 页面与交互流程\n\n不适用：本项目为纯后端批处理与 HTTP 接口服务，无前端页面路由与交互流程。\n',
            encoding='utf-8',
        )
        c3, o3 = stagecase.run_stage(fresh_doc, '--done', 'S3')
        self.assertEqual(c3, 0, o3)

        tmpl_dummy = stagecase.StageBase()
        tmpl_dummy.base = template_proj
        tmpl_dummy.doc = tmpl_doc
        tmpl_dummy.prepare_s4()
        pad = '\n\n补充工程执行约束：所有配置项与失败恢复流程均纳入自动化回归与生产巡检清单，禁止隐式降级或跳过健康探针。\n' * 3
        draft_by_sec = {n: stagecase.section(tmpl_doc, n).read_text(encoding='utf-8') + pad for n in range(13, 19)}
        job_sections = {'s4-sec-13-14': (13, 14), 's4-sec-15-16': (15, 16), 's4-sec-17-18': (17, 18)}

        def fake_s4_exec(_docs_arg, _stage_dir_arg, plan_arg):
            for job in plan_arg['jobs']:
                secs = job_sections.get(job['jobId']) or ()
                out_p = Path(job['outputFile'])
                if secs:
                    combined = '\n\n'.join('=== SECTION %d ===\n%s' % (s, draft_by_sec[s]) for s in secs)
                    out_p.write_text(combined, encoding='utf-8')
            return {'distinctModels': ['m-a', 'm-b', 'm-c'], 'heterogeneousRouted': True, 'jobs': plan_arg['jobs']}

        with patch.object(stage_collab, '_run_plan_via_rust', side_effect=fake_s4_exec):
            res_s4 = stage_collab.run_stage_collab(fresh_doc, 'S4', promote=False)

        self.assertTrue(res_s4['preflight']['readyToPromote'], res_s4['preflight'])
        self.assertEqual(res_s4['preflight']['gateProblems'], [])

        receipt = stage_collab.promote_stage_drafts(fresh_doc, 'S4')
        self.assertEqual(receipt['status'], 'promoted')
        self.assertTrue((fresh_doc / '04-执行/18-部署运维与发布方案.md').is_file())
        self.assertFalse((fresh_doc / '03-质量/18-部署运维与发布方案.md').exists())

    def test_p0_4_review_x24_frontend_task_targeting_and_s7_legacy_downgrade_to_warn(self):
        doc = fixture(mk_sandbox('ur-3113-p04-'))
        pres = hc.read_json(doc / '_run/presentation.json')
        pres['handoff']['capabilities'] = ['backend', 'frontend']
        pres['handoff']['design'] = {
            'register': 'product',
            'style': 'neo-brutalist',
            'foundationTask': 'M1-T2',
            'tokens': ':root { --ink: #111; }',
            'components': 'Button 32px',
            'spacing': 'DENSITY 8 -> 页边距 16 · 块间距 12 · 卡片内边距 14',
        }
        hc.write_json(doc / '_run/presentation.json', pres)
        hc.write_json(doc / '_run/stylekit-spec.json', raw_unclean_stylekit_spec())

        sec11 = hc.source_file(doc, 11)[0]
        sec11.write_text(
            '# 11. 界面设计与视觉规范\n\n'
            '工作台采用高对比边框与紧凑双栏，不写 layout-blueprint。\n\n'
            '```entry-declarations\n{"schemaVersion": 2, "pages": []}\n```\n',
            encoding='utf-8',
        )
        update_definitions(
            doc,
            {
                'M1-T1': {'capabilities': ['backend']},
                'M1-T2': {'capabilities': ['frontend']},
                'M1-T3': {'capabilities': ['backend']},
            },
        )
        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.build(doc)

        # 阶段 1：尚未进入 S7 的新项目缺 layoutBlueprint -> X24 为 BLOCK，但精准定向 M1-T2，纯后端 M1-T1 / M1-T3 零连坐
        rep_pre_s7 = review.review(str(doc))
        x24_pre = [i for i in rep_pre_s7.items if i['code'] == 'X24']
        self.assertEqual(len(x24_pre), 1, rep_pre_s7.items)
        self.assertEqual(x24_pre[0]['level'], 'BLOCK')
        self.assertEqual(x24_pre[0].get('taskIds'), ['M1-T2'])

        _, checked_pre = maintain_docs.state(doc)
        ready_pre = hc.readiness(doc, checked_pre, structural=rep_pre_s7.items)
        # 纯后端任务 M1-T1 / M1-T3 零 blockers（implementationEligible == True，零连坐），仅前端任务 M1-T2 被 X24 阻断
        self.assertTrue(ready_pre['M1-T1']['implementationEligible'], ready_pre['M1-T1'])
        self.assertEqual(ready_pre['M1-T1']['blockers'], [])
        self.assertTrue(ready_pre['M1-T3']['implementationEligible'], ready_pre['M1-T3'])
        self.assertEqual(ready_pre['M1-T3']['blockers'], [])
        self.assertFalse(ready_pre['M1-T2']['implementationEligible'], ready_pre['M1-T2'])
        self.assertTrue(any('layoutBlueprint' in b for b in ready_pre['M1-T2']['blockers']), ready_pre['M1-T2'])

        # 阶段 2：已进入 S7（存在 task-bindings/*.json）且无 layoutBlueprint 的存量项目 -> 降级为定向 WARN，0 BLOCK，全任务不被 X24 阻断
        tb_dir = doc / '_run/task-bindings'
        tb_dir.mkdir(parents=True, exist_ok=True)
        hc.write_json(
            tb_dir / 'M1-T1.json',
            {'taskId': 'M1-T1', 'branch': 'task/M1-T1', 'worktree': str(doc.parent), 'mainWorktree': str(doc.parent), 'setupState': 'ready'},
        )

        rep_in_s7 = review.review(str(doc))
        blocks_in_s7 = [i for i in rep_in_s7.items if i['level'] == 'BLOCK']
        self.assertEqual(blocks_in_s7, [])
        x24_s7 = [i for i in rep_in_s7.items if i['code'] == 'X24']
        self.assertEqual(len(x24_s7), 1)
        self.assertEqual(x24_s7[0]['level'], 'WARN')
        self.assertEqual(x24_s7[0].get('taskIds'), ['M1-T2'])

        _, checked_s7 = maintain_docs.state(doc)
        ready_s7 = hc.readiness(doc, checked_s7, structural=rep_in_s7.items)
        for tid in ('M1-T1', 'M1-T2', 'M1-T3'):
            self.assertTrue(ready_s7[tid]['implementationEligible'], (tid, ready_s7[tid]))
            self.assertEqual(ready_s7[tid]['blockers'], [], (tid, ready_s7[tid]))


class Release3113CoreP1Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routing.PromptRoutingTests.setUpClass.__func__(cls)
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    compiled = routing.PromptRoutingTests.compiled
    run_node = routing.PromptRoutingTests.run_node

    def test_p1_5_headless_backend_s2_s3_empty_entry_declarations_guidance_and_collab_s3_preflight(self):
        sb = mk_sandbox('ur-3113-p15-')
        dummy = stagecase.StageBase()
        dummy.base = sb / 'proj'
        dummy.base.mkdir()
        dummy.doc = fixture(dummy.base)
        skills = sb / 'skills'
        for req in skill_registry.load_catalog():
            sd = skills / req['name']
            sd.mkdir(parents=True, exist_ok=True)
            (sd / 'SKILL.md').write_text('# ' + req['name'] + '\n', encoding='utf-8')
        pres = hc.read_json(dummy.doc / '_run/presentation.json')
        pres['handoff']['skillRoots'] = [str(skills)]
        pres['handoff']['capabilities'] = ['backend']
        hc.write_json(dummy.doc / '_run/presentation.json', pres)

        s2_prompt = stage.render_prompt('S2', dummy.doc)
        s3_prompt = stage.render_prompt('S3', dummy.doc)
        self.assertIn('entry-declarations', s2_prompt)
        self.assertIn('"routes": []', s2_prompt)
        self.assertIn('entry-declarations', s3_prompt)
        self.assertIn('"pages": []', s3_prompt)

        dummy.prepare_s1()
        self.assertEqual(stagecase.run_stage(dummy.doc, '--done', 'S1')[0], 0)
        dummy.prepare_s2()
        self.assertEqual(stagecase.run_stage(dummy.doc, '--done', 'S2')[0], 0)

        def fake_headless_s3(_docs_arg, _stage_dir_arg, plan_arg):
            for job in plan_arg['jobs']:
                out_p = Path(job['outputFile'])
                if job['jobId'] == 's3-sec-11':
                    out_p.write_text(
                        '# 11. 界面设计与视觉规范\n\n不适用：纯后端无界面项目。\n\n'
                        '```entry-declarations\n{"schemaVersion": 2, "pages": []}\n```\n',
                        encoding='utf-8',
                    )
                elif job['jobId'] == 's3-sec-12':
                    out_p.write_text('# 12. 页面与交互流程\n\n不适用：纯后端无界面项目。\n', encoding='utf-8')
            return {'distinctModels': ['m-1', 'm-2'], 'heterogeneousRouted': True, 'jobs': plan_arg['jobs']}

        with patch.object(stage_collab, '_run_plan_via_rust', side_effect=fake_headless_s3):
            res = stage_collab.run_stage_collab(dummy.doc, 'S3', promote=False)

        p11_collab = (dummy.doc / '_run/local/stage-work/S3/s3-sec-11/prompt.md').read_text(encoding='utf-8')
        self.assertIn('entry-declarations', p11_collab)
        self.assertIn('"pages": []', p11_collab)
        self.assertTrue(res['preflight']['readyToPromote'], res['preflight'])
        self.assertEqual(res['preflight']['gateProblems'], [])

    def test_p1_6_installed_layout_sibling_scan_repo_neighbourhood_and_compiler_drift(self):
        sb = mk_sandbox('ur-3113-p16-')
        proj = sb / 'isolated-customer-repo'
        proj.mkdir()
        doc = fixture(proj)

        # 创建真实跨任务相对 import 的 TS 源码文件（对齐 fixture 默认 taskPaths: src/task-1.ts, src/task-2.ts），外层绝无 obsidian-vault/ 目录
        (proj / 'src').mkdir(parents=True, exist_ok=True)
        (proj / 'src/task-1.ts').write_text("import { helper } from './task-2';\nexport function run() { return helper(); }\n", encoding='utf-8')
        (proj / 'src/task-2.ts').write_text('export function helper() { return 42; }\n', encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):
            install_project.install(doc, root=proj)

        run_dir = doc / '_run'
        self.assertTrue((run_dir / 'scan_repo.py').is_file())
        self.assertFalse((sb / 'obsidian-vault').exists())

        probe_code = (
            'import json, sys\n'
            'from pathlib import Path\n'
            'run_dir = Path(sys.argv[1])\n'
            'doc_dir = run_dir.parent\n'
            'sys.path.insert(0, str(run_dir))\n'
            'import build_docs, handoff_contract as hc, maintain_docs, workflow_data\n'
            'data, checked = maintain_docs.state(doc_dir)\n'
            'roots = workflow_data.resolve_roots(doc_dir)\n'
            'nb = build_docs.build_code_neighbourhood(doc_dir, roots, data, checked)\n'
            'h1 = hc.compiler_hash()\n'
            'drift_before = hc.runtime_drift(doc_dir)\n'
            'sr = run_dir / "scan_repo.py"\n'
            'sr.write_text(sr.read_text(encoding="utf-8") + "\\n# drift-comment\\n", encoding="utf-8")\n'
            'h2 = hc.compiler_hash()\n'
            'drift_after = hc.runtime_drift(doc_dir)\n'
            'print(json.dumps({"nb": nb, "h1": h1, "h2": h2, "driftBefore": drift_before, "driftAfter": drift_after}))\n'
        )
        proc = subprocess.run(
            [sys.executable, '-B', '-c', probe_code, str(run_dir)],
            capture_output=True,
            text=True,
            encoding='utf-8',
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'),
            check=True,
        )
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertIn('M1-T1', res['nb'], res)
        self.assertIn('src/task-2.ts', res['nb']['M1-T1'].get('imports', []))
        self.assertIn('M1-T2', res['nb'], res)
        self.assertIn('src/task-1.ts', res['nb']['M1-T2'].get('importedBy', []))
        self.assertNotEqual(res['h1'], res['h2'])
        self.assertEqual(res['driftBefore'], [])
        self.assertTrue(any('scan_repo.py' in x for x in res['driftAfter']), res['driftAfter'])

    def test_p1_7_verify_completion_rejects_vault_default_placeholders_until_backfilled(self):
        sb = mk_sandbox('ur-3113-p17-')
        proj, doc, pr_db, env = _init_git_project_for_bridge(sb)
        wt = sb / 'wt-m1-t1'
        with contextlib.redirect_stdout(io.StringIO()):
            workflow_state.prepare_task(doc, 'M1-T1', 'prep-p17', {'worktree': str(wt)})
        wt_docs = wt / doc.relative_to(proj)

        # 写入业务改动，但保留图谱/任务/M1-T1.md 中 build_vault 生成的默认占位符不回填
        (wt / 'src').mkdir(exist_ok=True)
        (wt / 'src/orders.ts').write_text('export const ok = true;\n', encoding='utf-8')
        b_file = wt_docs / '_run/task-bindings/M1-T1.json'
        b_obj = hc.read_json(b_file)
        b_obj.update(prState='created', pr=101)
        hc.write_json(b_file, b_obj)
        git_run(wt, 'add', '--', 'src/orders.ts', str(b_file))
        git_run(wt, 'commit', '-m', 'business code without note backfill')
        head1 = git_run(wt, 'rev-parse', 'HEAD')

        pr_db.write_text(
            json.dumps({
                '101': {
                    'number': 101,
                    'state': 'OPEN',
                    'isDraft': False,
                    'mergeable': 'MERGEABLE',
                    'headRefOid': head1,
                    'headRefName': b_obj['branch'],
                    'baseRefName': 'main',
                    'url': 'https://github.com/owner/regression/pull/101',
                    'mergeCommit': None,
                    'mergeQueueEntry': None,
                }
            }),
            encoding='utf-8',
        )
        with patch.dict(os.environ, env):
            workflow_state.capture_head(wt_docs, 'M1-T1', 'cap-p17-1')
            blocked = bridge._kernel_verify_completion(doc, 'M1-T1', 'impl')

        self.assertFalse(blocked['verified'], blocked)
        for code in ('NOTE_CODE_EMPTY', 'NOTE_NOTES_EMPTY', 'NOTE_VERIFICATION_EMPTY'):
            self.assertIn(code, blocked['missing'], blocked)

        # 回填三个保护块为真实内容后提交并重新 capture-head -> 放行通过
        note_p = wt_docs / '图谱/任务/M1-T1.md'
        note_txt = note_p.read_text(encoding='utf-8')
        note_txt = re.sub(
            r'(<!--\s*code:begin\s*-->).*?(<!--\s*code:end\s*-->)',
            r'\1\n- `src/orders.ts:1` — 真实订单导出入口\n\2',
            note_txt,
            flags=re.S,
        )
        note_txt = re.sub(
            r'(<!--\s*notes:begin\s*-->).*?(<!--\s*notes:end\s*-->)',
            r'\1\n采用无副作用常量导出对齐接口契约。\n\2',
            note_txt,
            flags=re.S,
        )
        note_txt = re.sub(
            r'(<!--\s*verification:begin\s*-->).*?(<!--\s*verification:end\s*-->)',
            r'\1\nCHECKS: npm test 退出码 0 (pass)\n\2',
            note_txt,
            flags=re.S,
        )
        note_p.write_text(note_txt, encoding='utf-8')
        git_run(wt, 'add', '--', str(note_p))
        git_run(wt, 'commit', '-m', 'backfill task note blocks')
        head2 = git_run(wt, 'rev-parse', 'HEAD')
        db_obj = json.loads(pr_db.read_text(encoding='utf-8'))
        db_obj['101']['headRefOid'] = head2
        pr_db.write_text(json.dumps(db_obj), encoding='utf-8')

        with patch.dict(os.environ, env):
            workflow_state.capture_head(wt_docs, 'M1-T1', 'cap-p17-2')
            passed = bridge._kernel_verify_completion(doc, 'M1-T1', 'impl')

        self.assertTrue(passed['verified'], passed)
        self.assertEqual(passed['missing'], [])

    @unittest.skipUnless(shutil.which('node'), 'needs node')
    def test_p1_8_style_ledger_extracts_sec11_blueprint_and_prompt_engine_falls_back_to_top_blueprint(self):
        doc = fixture(mk_sandbox('ur-3113-p18-'))
        pres = hc.read_json(doc / '_run/presentation.json')
        pres['handoff']['capabilities'] = ['frontend']
        pres['handoff']['design'] = {
            'register': 'product',
            'style': 'neo-brutalist',
            'tokens': ':root { --ink: #111; }',
            'components': 'Button 32px',
            'spacing': 'DENSITY 8 -> 页边距 16 · 块间距 12 · 卡片内边距 14',
        }
        hc.write_json(doc / '_run/presentation.json', pres)
        self.assertFalse((doc / '_run/style-ledger.json').exists())

        bp = sample_blueprint()
        sec11 = hc.source_file(doc, 11)[0]
        sec11.write_text(
            '# 11. 界面设计与视觉规范\n\n'
            '```layout-blueprint\n' + json.dumps(bp, ensure_ascii=False) + '\n```\n\n'
            '```entry-declarations\n{"schemaVersion": 2, "pages": [{"id": "page-alpha", "route": "/alpha", "entryType": "menu", "ownerTask": "M1-T1"}]}\n```\n',
            encoding='utf-8',
        )
        ledger = build_docs.build_style_ledger(doc, pres)
        self.assertIsNotNone(ledger)
        self.assertEqual(ledger['layoutBlueprint']['archetype'], 'workbench-split')
        self.assertIn('page-alpha', ledger.get('layoutBlueprints', {}))

        # prompt_engine.js：前端任务绑定了 page-bound，而 styleLedger 仅有顶层单对象 layoutBlueprint（无 layoutBlueprints 映射）时回退生效
        p = routing.payload_for('M1-T1')
        routing.set_frontend(p, 'M1-T1')
        cx = p['handoff']['contracts']['M1-T1']['context']
        cx['pages'] = [{'id': 'page-bound', 'ownerTask': 'M1-T1', 'entryType': 'menu', 'route': '/bound'}]
        cx['definition']['pages'] = ['page-bound']
        p['styleLedger'] = {'schemaVersion': 2, 'card': '', 'tokensCount': 0, 'layoutBlueprint': bp}
        impl_txt = self.compiled(p)['tasks']['M1-T1']['implementation']
        self.assertIn('布局蓝图（页面 page-bound）：', impl_txt)
        self.assertIn('workbench-split', impl_txt)

    def test_p1_9_official_stack_merge_through_invokes_gh_stack_merge(self):
        sb = mk_sandbox('ur-3113-p19-')
        proj, doc, _, env = _init_git_project_for_bridge(sb)

        gh_log = sb / 'gh-calls.jsonl'
        stack_gh_body = (
            'import json, os, sys\n'
            'log_p = %s\n'
            'with open(log_p, "a", encoding="utf-8") as fh:\n'
            '    fh.write(json.dumps(sys.argv[1:]) + "\\n")\n'
            'if sys.argv[1:3] == ["stack", "merge"]:\n'
            '    print("merged prefix via official stack")\n'
            '    sys.exit(0)\n'
            'sys.exit(1)\n'
        ) % json.dumps(str(gh_log))
        gh_bin_dir = sb / 'stack-gh-bin'
        gh_bin_dir.mkdir()
        _write_real_exe_shim(gh_bin_dir, 'gh', stack_gh_body)

        fake_rt = {
            'tasks': {
                'M1-T1': {
                    'status': 'review',
                    'githubState': 'PR_OPEN',
                    'reviewHead': 'a' * 40,
                    'binding': {
                        'taskId': 'M1-T1',
                        'worktree': str(proj),
                        'mainWorktree': str(proj),
                        'branch': 'task/M1-T1',
                        'head': 'a' * 40,
                        'pr': 102,
                        'stack': 77,
                    },
                }
            }
        }
        # mergeTarget.kind == 'pr' (严格前缀 mergeThrough)，但属于 official-stack
        fake_check = {
            'binding': fake_rt['tasks']['M1-T1']['binding'],
            'verifiedScopes': ['official-stack'],
            'stackVerification': {'stackNumber': 77, 'mergeTarget': {'kind': 'pr', 'number': 102}},
        }
        run_env = dict(env, PATH=str(gh_bin_dir) + os.pathsep + env['PATH'])
        with patch.dict(os.environ, run_env), \
             patch.object(bridge, 'read_runtime', return_value=fake_rt), \
             patch.object(bridge, '_kernel_verify_completion', return_value={'verified': True, 'reviewVerdict': 'pass'}), \
             patch.object(bridge, 'refresh_runtime', return_value={}), \
             patch.object(bridge, 'verify_execution_binding', return_value=fake_check):
            out = bridge._kernel_auto_merge(doc, 'M1-T1', auto_cleanup=False)

        calls = [json.loads(ln) for ln in gh_log.read_text(encoding='utf-8').splitlines() if ln.strip()]
        self.assertIn(['stack', 'merge', '102'], calls, (calls, out))
        self.assertFalse(any(c[:2] == ['pr', 'merge'] for c in calls), calls)

    @unittest.skipUnless(shutil.which('node'), 'needs node')
    def test_p1_10_in_flight_worktree_contract_unlocks_live_readiness(self):
        sb = mk_sandbox('ur-3113-p110-')
        main_proj = sb / 'main-proj'
        main_proj.mkdir()
        main_doc = fixture(main_proj)

        # 在主检出先完成首次整库构建，再通过正式入口把 M1-T1 的契约预审打成 revise -> 主检出 readiness['M1-T1']['ready'] == False
        import argparse
        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.build(main_doc)
        _, main_checked = maintain_docs.state(main_doc)
        main_hash = main_checked['contracts']['M1-T1']['hash']
        rev_ev_path = sb / 'main-revise-ev.json'
        hc.write_json(
            rev_ev_path,
            {
                'scope': 'task-contract',
                'tasks': {'M1-T1': {'contractHash': main_hash, 'verdict': 'revise', 'evidence': ['src/task-1.ts:1 need contract update']}},
            },
        )
        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.verify(main_doc, argparse.Namespace(task='M1-T1', evidence=str(rev_ev_path), patch=None))
        main_ready_state = hc.readiness(main_doc, main_checked)['M1-T1']
        self.assertFalse(main_ready_state['ready'])
        self.assertFalse(main_ready_state['implementationEligible'])

        # 构造在途工作树文档副本，在工作树内修订契约并通过正式入口完成新契约预审 pass
        wt_proj = sb / 'wt-proj'
        shutil.copytree(str(main_proj), str(wt_proj))
        wt_doc = wt_proj / main_doc.relative_to(main_proj)
        update_definitions(wt_doc, {'M1-T1': {'provides': ['orders-v2']}})
        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.build(wt_doc)
        _, wt_checked = maintain_docs.state(wt_doc)
        wt_hash = wt_checked['contracts']['M1-T1']['hash']
        self.assertNotEqual(wt_hash, main_hash)

        (wt_doc / '_run/task-bindings').mkdir(parents=True, exist_ok=True)
        hc.write_json(
            wt_doc / '_run/task-bindings/M1-T1.json',
            {'taskId': 'M1-T1', 'contractHash': wt_hash, 'worktree': str(wt_proj), 'mainWorktree': str(main_proj), 'branch': 'task/M1-T1'},
        )
        pass_ev_path = sb / 'wt-pass-ev.json'
        hc.write_json(
            pass_ev_path,
            {
                'scope': 'task-contract',
                'tasks': {'M1-T1': {'contractHash': wt_hash, 'verdict': 'pass', 'evidence': ['src/task-1.ts:1 contract verified']}},
            },
        )
        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.verify(wt_doc, argparse.Namespace(task='M1-T1', evidence=str(pass_ev_path), patch=None))

        bundle = bridge._resolve_in_flight_worktree_contract(main_doc, wt_doc, 'M1-T1', main_contract_hash=main_hash)
        self.assertIsNotNone(bundle)
        self.assertEqual(bundle['hash'], wt_hash)
        self.assertIsInstance(bundle.get('readiness'), dict)
        self.assertTrue(bundle['readiness']['ready'], bundle['readiness'])
        self.assertTrue(bundle['readiness']['implementationEligible'], bundle['readiness'])

    def test_p1_11_and_p1_4_review_handoff_rework_mirrors_and_no_reply_extract_fallback_on_refusal(self):
        sb = mk_sandbox('ur-3113-p111-')
        proj, doc, pr_db, env = _init_git_project_for_bridge(sb)
        wt = sb / 'wt-m1-t1'
        with contextlib.redirect_stdout(io.StringIO()):
            workflow_state.prepare_task(doc, 'M1-T1', 'prep-p111', {'worktree': str(wt)})
        wt_docs = wt / doc.relative_to(proj)

        (wt / 'src').mkdir(exist_ok=True)
        (wt / 'src/orders.ts').write_text('export const v = 1;\n', encoding='utf-8')
        b_file = wt_docs / '_run/task-bindings/M1-T1.json'
        b_obj = hc.read_json(b_file)
        b_obj.update(prState='created', pr=105)
        hc.write_json(b_file, b_obj)
        git_run(wt, 'add', '--', 'src/orders.ts', str(b_file))
        git_run(wt, 'commit', '-m', 'impl M1-T1')
        head_oid = git_run(wt, 'rev-parse', 'HEAD')
        pr_db.write_text(
            json.dumps({
                '105': {
                    'number': 105,
                    'state': 'OPEN',
                    'isDraft': False,
                    'mergeable': 'MERGEABLE',
                    'headRefOid': head_oid,
                    'headRefName': b_obj['branch'],
                    'baseRefName': 'main',
                    'url': 'https://github.com/owner/regression/pull/105',
                    'mergeCommit': None,
                    'mergeQueueEntry': None,
                }
            }),
            encoding='utf-8',
        )
        with patch.dict(os.environ, env):
            workflow_state.capture_head(wt_docs, 'M1-T1', 'cap-p111')

        rework_extract_tail = (
            '\nREVIEW-ROUND: 1\nVERDICT: rework\n'
            '```rework\n1. 修复 src/orders.ts:1 空订单入参未抛 ORDER_MISSING 的缺陷并补单测\n```\n'
        )
        pass_verdict_fence = (
            '```review-verdict\n'
            + json.dumps({
                'verdict': 'pass',
                'head': head_oid[:12],
                'summary': '冲突测试',
                'checks': [{'cmd': 'npm test', 'exit': 0}],
                'evidence': ['src/orders.ts:1 导出检查'],
                'reworkItems': [],
            }, ensure_ascii=False)
            + '\n```\n'
        )

        # Case 1: allow_ingest=False 时，即使带有完整 REVIEW-ROUND + rework 围栏，也绝不退化走 [reply-extract] 代记
        reply_off = sb / 'reply-off.txt'
        reply_off.write_text('审查说明。' + rework_extract_tail, encoding='utf-8')
        with patch.dict(os.environ, env):
            out_off = bridge._kernel_review_handoff(doc, 'M1-T1', 'run-off', str(reply_off), allow_ingest=False, exit_code=0)
        self.assertNotEqual(out_off.get('action'), 'ingested', out_off)
        self.assertEqual(workflow_state.read_code_reviews(wt_docs)['records'], [])

        # Case 2a: review-verdict 报 pass 但正文含 rework 围栏触发 REWORK_CONTENT_WITH_PASS (declined) -> 严禁退化走 [reply-extract]
        rework_fence_only = '\n```rework\n1. 修复 src/orders.ts:1 空订单入参未抛 ORDER_MISSING 的缺陷并补单测\n```\n'
        reply_rework_with_pass = sb / 'reply-rework-with-pass.txt'
        reply_rework_with_pass.write_text('发现返工项但误给 pass 围栏。\n' + rework_fence_only + '\n' + pass_verdict_fence, encoding='utf-8')
        with patch.dict(os.environ, env):
            out_rwp = bridge._kernel_review_handoff(doc, 'M1-T1', 'run-rwp', str(reply_rework_with_pass), allow_ingest=True, exit_code=0)
        self.assertEqual((out_rwp.get('action'), out_rwp.get('reason')), ('declined', 'REWORK_CONTENT_WITH_PASS'), out_rwp)
        self.assertEqual(workflow_state.read_code_reviews(wt_docs)['records'], [])

        # Case 2b: 同时含 VERDICT: rework + REVIEW-ROUND + rework 围栏与 pass 围栏触发 CONFLICTING_TEXT_VERDICT -> 同样严禁退化走 [reply-extract]
        reply_conflict = sb / 'reply-conflict.txt'
        reply_conflict.write_text('发现返工项但误给 pass 围栏。\n' + rework_extract_tail + '\n' + pass_verdict_fence, encoding='utf-8')
        with patch.dict(os.environ, env):
            out_conflict = bridge._kernel_review_handoff(doc, 'M1-T1', 'run-conflict', str(reply_conflict), allow_ingest=True, exit_code=0)
        self.assertEqual((out_conflict.get('action'), out_conflict.get('reason')), ('declined', 'CONFLICTING_TEXT_VERDICT'), out_conflict)
        self.assertEqual(workflow_state.read_code_reviews(wt_docs)['records'], [])

        # Case 3: 合法 review-verdict 代记 rework -> 双镜像落盘 rework-prompts/<recordId>.md 并返回 reworkPrompt
        rework_verdict_fence = (
            '```review-verdict\n'
            + json.dumps({
                'verdict': 'rework',
                'head': head_oid[:12],
                'summary': '需补空入参校验',
                'checks': [{'cmd': 'npm test', 'exit': 1}],
                'evidence': ['src/orders.ts:1 缺少空入参校验'],
                'reworkItems': ['1. 修复 src/orders.ts:1 空订单入参未抛 ORDER_MISSING 的缺陷'],
            }, ensure_ascii=False)
            + '\n```\n'
        )
        reply_rework = sb / 'reply-rework.txt'
        reply_rework.write_text('请按下列指令返工：\n' + rework_extract_tail + '\n' + rework_verdict_fence, encoding='utf-8')
        with patch.dict(os.environ, env):
            out_rw = bridge._kernel_review_handoff(doc, 'M1-T1', 'run-rw', str(reply_rework), allow_ingest=True, exit_code=0)

        self.assertEqual((out_rw.get('action'), out_rw.get('source'), out_rw.get('verdict')), ('ingested', 'review-verdict', 'rework'), out_rw)
        self.assertTrue(out_rw.get('reworkPrompt'), out_rw)
        self.assertTrue(out_rw.get('reworkPromptFile'), out_rw)
        rid = out_rw['recordId']
        wt_mirror = wt_docs / '_run/local/rework-prompts' / (rid + '.md')
        main_mirror = doc / '_run/local/rework-prompts' / (rid + '.md')
        self.assertTrue(wt_mirror.is_file())
        self.assertTrue(main_mirror.is_file())
        self.assertEqual(wt_mirror.read_text(encoding='utf-8').strip(), out_rw['reworkPrompt'].strip())
        self.assertEqual(main_mirror.read_text(encoding='utf-8').strip(), out_rw['reworkPrompt'].strip())

    @unittest.skipUnless(shutil.which('node'), 'needs node')
    def test_p1_12_and_p1_13_foundation_task_desktop_design_and_architecture_zero_contract_hash_drift(self):
        # 1) P1-12: prompt_engine.js 在无 style-ledger.json 时优先识别 handoff.design.foundationTask
        p = routing.payload_for('M1-T1', 'M1-T2')
        routing.set_frontend(p, 'M1-T1', 'M1-T2')
        p['pres']['handoff']['design']['foundationTask'] = 'M1-T2'
        p.pop('styleLedger', None)
        res_tasks = self.compiled(p)['tasks']
        self.assertIn('本任务为前端基座：开工前读全文', res_tasks['M1-T2']['implementation'])
        self.assertIn('基座为 M1-T2', res_tasks['M1-T1']['implementation'])

        # 若 foundationTask 指向纯后端任务，则阻断报 FRONTEND_BASE_INVALID
        p_bad = routing.payload_for('M1-T1', 'M1-T2')
        routing.set_frontend(p_bad, 'M1-T2')
        p_bad['pres']['handoff']['design']['foundationTask'] = 'M1-T1'
        bad_out = self.compiled(p_bad)['tasks']['M1-T2']
        self.assertEqual(bad_out['implementation'], '')
        self.assertIn('FRONTEND_BASE_INVALID', json.dumps(bad_out['diagnostics']['implementation'], ensure_ascii=False))

        # 2) P1-12 & P1-13: 纯 desktop 任务 context['design'] 非空，且增删 handoff.architecture 前后全任务 contractHash 100% 零漂移
        doc = fixture(mk_sandbox('ur-3113-p112-'))
        pres = hc.read_json(doc / '_run/presentation.json')
        pres['handoff']['capabilities'] = ['backend', 'frontend', 'desktop']
        pres['handoff']['design'] = {
            'register': 'product',
            'style': 'neo-brutalist',
            'foundationTask': 'M1-T2',
            'tokens': ':root { --ink: #111; }',
            'components': 'WindowShell 36px',
            'spacing': 'DENSITY 8 -> 页边距 16 · 块间距 12 · 卡片内边距 14',
            'layoutBlueprint': sample_blueprint(),
        }
        hc.write_json(doc / '_run/presentation.json', pres)
        hc.write_json(doc / '_run/stylekit-spec.json', raw_unclean_stylekit_spec())
        update_definitions(
            doc,
            {
                'M1-T1': {'capabilities': ['backend']},
                'M1-T2': {'capabilities': ['desktop']},
                'M1-T3': {'capabilities': ['frontend']},
            },
        )
        _, checked_before = maintain_docs.state(doc)
        hashes_before = {tid: c['hash'] for tid, c in checked_before['contracts'].items()}
        self.assertTrue(checked_before['contracts']['M1-T2']['context'].get('design'), 'pure desktop task must receive design context')

        pres['handoff']['architecture'] = {
            'shared': '跨层统一携带 requestId 与结构化错误码',
            'frontend': '界面视图层严禁直接拼接 SQL 或文件句柄',
            'backend': '仓储层事务必须在 service 边界内提交',
        }
        hc.write_json(doc / '_run/presentation.json', pres)
        _, checked_after = maintain_docs.state(doc)
        hashes_after = {tid: c['hash'] for tid, c in checked_after['contracts'].items()}

        # contractHash 100% 零漂移
        self.assertEqual(hashes_before, hashes_after)
        self.assertEqual(
            checked_after['contracts']['M1-T1']['context'].get('architecture'),
            {'shared': '跨层统一携带 requestId 与结构化错误码', 'backend': '仓储层事务必须在 service 边界内提交'},
        )
        self.assertEqual(
            checked_after['contracts']['M1-T2']['context'].get('architecture'),
            {'shared': '跨层统一携带 requestId 与结构化错误码', 'frontend': '界面视图层严禁直接拼接 SQL 或文件句柄'},
        )

        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.build(doc)
        payload_doc = json.loads(build_docs.js_payload((doc / 'docs-data.js').read_text(encoding='utf-8'), 'window.DOCS = '))
        payload_doc['pres']['handoff']['wrapupGate'] = False
        payload_doc['runtime'] = {
            'schemaVersion': 2,
            'status': 'current',
            'sourceVersion': payload_doc.get('sourceVersion'),
            'tasks': {
                tid: {
                    'status': 'todo',
                    'githubState': 'uncreated',
                    'dispatchable': True,
                    'binding': {
                        'taskId': tid,
                        'worktree': 'D:/fixture/' + tid,
                        'mainWorktree': 'D:/fixture/proj',
                        'branch': 'task/' + tid,
                        'head': 'a' * 40,
                    },
                }
                for tid in ('M1-T1', 'M1-T2', 'M1-T3')
            },
        }
        compiled_tasks = self.compiled(payload_doc)['tasks']
        t1_impl = compiled_tasks['M1-T1']['implementation']
        t2_impl = compiled_tasks['M1-T2']['implementation']
        self.assertIn('架构约束（shared）：跨层统一携带 requestId', t1_impl)
        self.assertIn('架构约束（backend）：仓储层事务必须在 service 边界内提交', t1_impl)
        self.assertNotIn('界面视图层严禁直接拼接 SQL', t1_impl)
        self.assertIn('架构约束（shared）：跨层统一携带 requestId', t2_impl)
        self.assertIn('架构约束（frontend）：界面视图层严禁直接拼接 SQL', t2_impl)
        self.assertNotIn('仓储层事务必须在 service 边界内提交', t2_impl)

    @unittest.skipUnless(shutil.which('node'), 'needs node')
    def test_p1_14_prereq_coderefs_cap_and_rust_prereview_hook_10k_char_budget(self):
        # 1) JS 侧：impl / resume / bug 面对 40 处前置 codeRefs 统一裁剪至 <= 16 处并附任务笔记指引
        p = routing.payload_for('M1-T1', 'M1-T2', deps={'M1-T2': ['M1-T1']})
        p['pres']['handoff']['wrapupGate'] = False
        p['handoff']['contracts']['M1-T2']['context']['definition']['requires'] = [{'task': 'M1-T1', 'capability': 'core'}]
        p['data']['tasks'][0]['codeRefs'] = ['src/core/mod_%02d.rs:15 — 核心模块入口与状态机注册位置说明 %02d' % (i, i) for i in range(1, 41)]
        compiled_doing = self.compiled(p, progress={'M1-T1': 'done', 'M1-T2': 'doing'})['tasks']['M1-T2']
        compiled_todo = self.compiled(p, progress={'M1-T1': 'done'})['tasks']['M1-T2']
        compiled_rev = self.compiled(p, progress={'M1-T1': 'done', 'M1-T2': 'review'})['tasks']['M1-T2']
        for role_label, txt in (
            ('impl', compiled_todo['implementation']),
            ('resume', compiled_doing['resume']),
            ('bug', compiled_rev['bug']),
        ):
            with self.subTest(role=role_label):
                self.assertEqual(txt.count('src/core/mod_'), 16)
                self.assertIn('（另 24 处代码位置见 $DOCS/图谱/任务/M1-T1.md）', txt)

        # 2) Rust + Python + JS 全链路：满载前端首次代码审查提示词叠加 6,000 字长 hooks.preReview 输出，总字符严格 <= 10,000
        sb = mk_sandbox('ur-3113-p114-')
        proj, doc, pr_db, env = _init_git_project_for_bridge(sb)

        # 把 M1-T1 注入重型前端 + 14 条长规则以构造 ~9,300 字的高负载真实审查提示词
        pres = hc.read_json(doc / '_run/presentation.json')
        pres['handoff']['capabilities'] = ['backend', 'frontend']
        pres['handoff']['wrapupGate'] = False
        pres['handoff']['design'] = {
            'register': 'product',
            'style': 'neo-brutalist',
            'foundationTask': 'M1-T1',
            'tokens': ':root { --sk-ink: #111; }',
            'components': 'WorkbenchTable 32px, InspectorDrawer 28px',
            'spacing': 'DENSITY 8 -> 页边距 16 · 块间距 12 · 卡片内边距 14',
            'layoutBlueprint': sample_blueprint(),
        }
        src_ref = {'path': '00-概览/01-概述与目标.md', 'block': '概述与目标'}
        src_ver = hc.source_version_of(doc, src_ref)['version']
        pres['handoff']['ruleRegistry'] = [
            {
                'id': 'heavy-rule-%02d' % i,
                'roles': ['impl', 'review', 'resume', 'bug'],
                'action': 'validate',
                'text': ('第 %02d 条高密度工作台架构与视觉规则：' % i) + '所有跨模块状态更新必须经过单向存储与显式错误码校验，禁止吞异常或越权写 DOM。' * 2,
                'capabilities': ['frontend'],
                'source': dict(src_ref, version=src_ver),
            }
            for i in range(1, 15)
        ]
        hc.write_json(doc / '_run/presentation.json', pres)
        hc.write_json(doc / '_run/stylekit-spec.json', raw_unclean_stylekit_spec())
        hc.write_json(
            doc / '_run/style-ledger.json',
            {
                'schemaVersion': 2,
                'foundationTask': 'M1-T1',
                'styleTerms': [{'term': 'Term%02d' % i, 'definition': '紧凑型实时遥测工作台视觉术语校准定义第 %02d 条' % i} for i in range(1, 9)],
                'layoutBlueprint': sample_blueprint(),
            },
        )
        update_definitions(
            doc,
            {
                'M1-T1': {
                    'capabilities': ['backend', 'frontend'],
                    'ruleIds': ['heavy-rule-%02d' % i for i in range(1, 15)],
                    'sectionRefs': [{'section': 1, 'block': '概述与目标'}, {'section': 2, 'block': '非目标'}],
                }
            },
        )
        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.build(doc)
        git_run(proj, 'add', '--all')
        git_run(proj, 'commit', '-m', 'configure heavy frontend rules for M1-T1')
        git_run(proj, 'update-ref', 'refs/remotes/origin/main', git_run(proj, 'rev-parse', 'HEAD'))

        wt = sb / 'wt-m1-t1'
        with contextlib.redirect_stdout(io.StringIO()):
            workflow_state.prepare_task(doc, 'M1-T1', 'prep-p114', {'worktree': str(wt)})
        wt_docs = wt / doc.relative_to(proj)
        (wt / 'src').mkdir(exist_ok=True)
        (wt / 'src/orders.ts').write_text('export const workbenchReady = true;\n', encoding='utf-8')
        b_file = wt_docs / '_run/task-bindings/M1-T1.json'
        b_obj = hc.read_json(b_file)
        b_obj.update(prState='created', pr=114)
        hc.write_json(b_file, b_obj)
        git_run(wt, 'add', '--', 'src/orders.ts', str(b_file))
        git_run(wt, 'commit', '-m', 'impl heavy frontend task')
        head_oid = git_run(wt, 'rev-parse', 'HEAD')
        pr_db.write_text(
            json.dumps({
                '114': {
                    'number': 114,
                    'state': 'OPEN',
                    'isDraft': False,
                    'mergeable': 'MERGEABLE',
                    'headRefOid': head_oid,
                    'headRefName': b_obj['branch'],
                    'baseRefName': 'main',
                    'url': 'https://github.com/owner/regression/pull/114',
                    'mergeCommit': None,
                    'mergeQueueEntry': None,
                }
            }),
            encoding='utf-8',
        )
        with patch.dict(os.environ, env):
            workflow_state.capture_head(wt_docs, 'M1-T1', 'cap-p114')
            workflow_state.refresh_runtime(doc, 'refresh-p114')

        trace = sb / 'trace'
        trace.mkdir()
        bins = sb / 'bins'
        bins.mkdir()
        dsh_shim = _write_cross_platform_cli(bins, 'dsh', ACP_ENV_PROBE_SHIM.replace('__TRACE__', json.dumps(str(trace))))
        hook_script = sb / 'long_prereview_hook.py'
        hook_script.write_text(
            'import sys\n'
            'for i in range(1, 151):\n'
            '    sys.stdout.write("[pre-check-%03d] 确定性静态扫描与契约对齐诊断输出行：检查通过无异常。\\n" % i)\n',
            encoding='utf-8',
        )
        env['UNATTENDED_AGENT_BIN_DSH'] = str(dsh_shim)
        routes = {r: {'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'high'} for r in ('impl', 'resume', 'review', 'bug')}

        proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, doc, sb / 'ready.json', env)
        try:
            st_cfg, _, _ = _http_req(
                port,
                'POST',
                '/api/config',
                post_h,
                {
                    'roleRoutes': routes,
                    'reviewIngest': 'off',
                    'hooks': {
                        'preReview': {
                            'enabled': True,
                            'argv': [sys.executable, '-B', str(hook_script)],
                            'timeoutSec': 30,
                            'maxBytes': 16384,
                        }
                    },
                },
            )
            self.assertEqual(st_cfg, 200)

            st_run, _, run_resp = _http_req(
                port,
                'POST',
                '/api/dispatch',
                post_h,
                {'taskId': 'M1-T1', 'role': 'review', 'agent': 'dsh', 'model': 'magpie/auto/gpt-6.2-sol', 'effort': 'high'},
            )
            self.assertEqual(st_run, 200, run_resp)
            final = _wait_bridge_run(port, get_h, run_resp['runId'])
            prompt_sent = Path(final['promptFile']).read_text(encoding='utf-8')
            self.assertIn('## 外部确定性预检参考', prompt_sent)
            self.assertLessEqual(len(prompt_sent), 10000, 'hook-appended prompt exceeded 10,000 chars: %d' % len(prompt_sent))
        finally:
            _stop_bridge_server(proc, port, post_h)


class Release3113UiAndP2Tests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'needs node')
    def test_p1_15_p1_16_p2_12_console_sse_draft_focus_sticky_swim_and_milestone_chip_data_id(self):
        # 1) P1-15: Node VM 验证 console.js 输入框聚焦/未提交 bcRootDraft 防 SSE 冲刷与 focusout 120ms 异步补绘
        import test_release_3_8 as r38
        payload = routing.payload_for('M1-T1')
        vm_out = r38._eval_console_vm(
            payload,
            r"""
(async function(){
  var scheduled = [];
  this.setTimeout = function(fn, ms){ var it = {fn: fn, ms: ms, cleared: false}; scheduled.push(it); return it; };
  this.clearTimeout = function(it){ if(it) it.cleared = true; };
  BRIDGE.discovery = {agents: []};
  BRIDGE.config = {buildCache: {rootDir: ''}, roleRoutes: {}, taskOverrides: {}};
  BRIDGE.runs = [];
  bridgeInit();
  for (var k = 0; k < 6; k++) await Promise.resolve();

  var inputEl = {tagName: 'INPUT', type: 'text', value: 'D:/cache', dataset: {bcfield: 'rootDir'}, _insideHandbox: true};
  // (a) 聚焦在 #handbox 的 INPUT 时，SSE 刷新被推迟，不冲刷 FAKE_BOX.innerHTML
  FAKE_BOX.innerHTML = 'SENTINEL_1';
  FAKE_DOC.activeElement = inputEl;
  BRIDGE.es.onmessage({data: JSON.stringify({type: 'discovery_updated', data: BRIDGE.discovery})});
  var afterFocusSse = {pending: !!BRIDGE.pendingRedraw, preserved: FAKE_BOX.innerHTML === 'SENTINEL_1'};

  // (b) 用户输入未保存草稿 bcRootDraft，即使失焦到外部按钮，mousedown -> focusout 也不会同步重绘，且 120ms 到期因有草稿仍不误刷
  FAKE_DOC.emit('input', {target: inputEl});
  FAKE_DOC.activeElement = {tagName: 'BUTTON'};
  FAKE_DOC.emit('focusout', {});
  var syncAfterFocusOut = {preserved: FAKE_BOX.innerHTML === 'SENTINEL_1', timerCount: scheduled.length, delayMs: scheduled[0] ? scheduled[0].ms : null};
  scheduled[0].fn();
  var afterTimerWithDraft = {preserved: FAKE_BOX.innerHTML === 'SENTINEL_1', pending: !!BRIDGE.pendingRedraw, hasDraft: hasUnsavedHandDraft()};

  // (c) 草稿恢复与已存值一致且无焦点占用后，再次 focusout 延迟到期才补绘并清零 pendingRedraw
  inputEl.value = '';
  FAKE_DOC.emit('input', {target: inputEl});
  FAKE_DOC.emit('focusout', {});
  var latestTimer = scheduled[scheduled.length - 1];
  latestTimer.fn();
  var afterCleanFlush = {redrawn: FAKE_BOX.innerHTML !== 'SENTINEL_1', pending: !!BRIDGE.pendingRedraw, hasDraft: hasUnsavedHandDraft()};

  return {afterFocusSse, syncAfterFocusOut, afterTimerWithDraft, afterCleanFlush};
})()
""",
        )
        out = vm_out['result']
        self.assertEqual(out['afterFocusSse'], {'pending': True, 'preserved': True})
        self.assertEqual(out['syncAfterFocusOut'], {'preserved': True, 'timerCount': 1, 'delayMs': 120})
        self.assertEqual(out['afterTimerWithDraft'], {'preserved': True, 'pending': True, 'hasDraft': True})
        self.assertEqual(out['afterCleanFlush'], {'redrawn': True, 'pending': False, 'hasDraft': False})

        # 2) P1-16: reader.css .swim 使用 overflow: visible 保 .swim-auto-head sticky 吸顶
        css_txt = (SCRIPTS / 'reader.css').read_text(encoding='utf-8')
        swim_block = re.search(r'(?m)^\.swim\s*\{([^}]*)\}', css_txt)
        self.assertIsNotNone(swim_block, css_txt)
        self.assertIn('overflow:visible', swim_block.group(1).replace(' ', ''))
        self.assertNotIn('overflow:hidden', swim_block.group(1).replace(' ', ''))
        sticky_block = re.search(r'\.swim-auto-head\s*\{([^}]*)\}', css_txt)
        self.assertIsNotNone(sticky_block)
        self.assertIn('position:sticky', sticky_block.group(1).replace(' ', ''))

        # 3) P2-12: reader.js C.milestones .chip 按钮携带 data-id
        reader_src = (SCRIPTS / 'reader.js').read_text(encoding='utf-8')
        ms_fn = reader_src[reader_src.index('C.milestones = function'):reader_src.index('C.risks = function')]
        reader_vm = (
            'const vm = require("vm");\n'
            'const ctx = {C: {}, DT: {milestones: [{name: "首期", modules: ["M1", "M2"], demo: "闭环"}], tasks: []}, esc: String};\n'
            'vm.createContext(ctx);\n'
            'vm.runInContext(process.argv[1], ctx);\n'
            'process.stdout.write(ctx.C.milestones());\n'
        )
        r_proc = subprocess.run(
            ['node', '-e', reader_vm, ms_fn],
            capture_output=True,
            text=True,
            encoding='utf-8',
            check=True,
        )
        ms_html = r_proc.stdout
        self.assertIn('<button class="chip" data-id="M1">M1</button>', ms_html)
        self.assertIn('<button class="chip" data-id="M2">M2</button>', ms_html)

    def test_p2_8_windows_cleanup_merged_worktrees_zero_prune_and_unlanded_prunable_guard(self):
        sb = mk_sandbox('ur-3113-p28-')
        proj = sb / 'proj'
        proj.mkdir()
        doc = fixture(proj)
        git_cmds = []

        def fake_subproc_run(cmd, *args, **kwargs):
            if isinstance(cmd, list) and cmd and cmd[0] == 'git':
                git_cmds.append(list(cmd))
            res = subprocess.CompletedProcess(cmd, 0, stdout='', stderr='')
            return res

        entries = [
            {'path': str(proj), 'branch': 'main', 'head': '1' * 40},
            # 未落地但 prunable / 目录不存在的任务工作树 -> 必须先被 TASK_NOT_LANDED 拦住，严禁删分支
            {'path': str(sb / 'missing-unlanded-wt'), 'branch': 'task/M1-T1', 'head': '2' * 40, 'prunable': True},
            # 已落地且 prunable 的任务工作树 -> 允许清理，但在 Windows (os.name == 'nt') 下严禁调用 git worktree prune
            {'path': str(sb / 'missing-merged-wt'), 'branch': 'task/M1-T2', 'head': '3' * 40, 'prunable': True},
        ]
        rt_map = {
            'M1-T1': {'status': 'review', 'githubState': 'PR_OPEN'},
            'M1-T2': {'status': 'done', 'githubState': 'MERGED'},
        }

        def fake_read_rt(_docs, keys=None):
            return {'tasks': {k: rt_map.get(k, {}) for k in (keys or rt_map)}}

        import types
        nt_os_proxy = types.SimpleNamespace(name='nt', sep=os.sep, path=os.path, environ=os.environ)
        with patch.object(bridge, 'os', nt_os_proxy), \
             patch.object(bridge, '_git_rev', return_value='9' * 40), \
             patch.object(bridge, '_worktree_entries', return_value=entries), \
             patch.object(bridge, 'read_runtime', side_effect=fake_read_rt), \
             patch.object(bridge.subprocess, 'run', side_effect=fake_subproc_run):
            out = bridge._cleanup_merged_worktrees(doc)

        skipped_by_branch = {item['branch']: item['reason'] for item in out['skipped']}
        self.assertEqual(skipped_by_branch.get('task/M1-T1'), 'TASK_NOT_LANDED', out)
        self.assertEqual([item['branch'] for item in out['cleaned']], ['task/M1-T2'], out)
        # M1-T1 分支绝未被删除，且全程零 git worktree prune 调用
        self.assertFalse(any('task/M1-T1' in c for c in git_cmds), git_cmds)
        self.assertFalse(any(c[-2:] == ['worktree', 'prune'] for c in git_cmds), git_cmds)

    def test_p2_11_sanitize_stylekit_spec_airules_multiline_jsx_token_strip_preserves_skin_and_closing_tags(self):
        spec = raw_unclean_stylekit_spec()
        spec['aiRules'] = (
            'Follow these JSX recipes strictly:\n'
            'Page max-width: 1200px centered marketing wrapper.\n'
            '<div className="max-w-6xl mx-auto py-16 px-4 md:px-8 border-4 border-black bg-[#f4f0ea] shadow-[4px_4px_0_#111]">\n'
            '  <header className="flex items-center gap-3 lg:gap-8 border-b-2 border-black">\n'
            '    <span className="font-mono text-xs uppercase">Telemetry</span>\n'
            '  </header>\n'
            '</div>\n'
        )
        cleaned = hc.sanitize_stylekit_spec(spec, register='product')
        rules_out = cleaned['aiRules']

        # 纯散文营销容器指令行被移除，JSX 内的容器/D1 放大类按 token 剥离
        for removed_tok in ('Page max-width', '1200px', 'max-w-6xl', 'mx-auto', 'py-16', 'md:px-8', 'lg:gap-8'):
            self.assertNotIn(removed_tok, rules_out)

        # 同行皮肤类、紧凑基准间距类以及闭合引号与 `>` 100% 保留
        for kept_tok in (
            'border-4 border-black',
            'bg-[#f4f0ea]',
            'shadow-[4px_4px_0_#111]',
            'px-4',
            'gap-3',
            'border-b-2 border-black',
            '">',
            '</div>',
        ):
            self.assertIn(kept_tok, rules_out)

    def test_p2_15_review_check_placeholders_skips_inline_code_backticks_and_catches_bare_placeholders(self):
        doc = fixture(mk_sandbox('ur-3113-p215-'))
        sec09 = hc.source_file(doc, 9)[0]
        base_txt = sec09.read_text(encoding='utf-8')
        sec09.write_text(
            base_txt
            + '\n\n补充字段约束：Rust 侧时间戳使用 `Option<i64>` 与 `Result<Vec<u8>, StoreError>`，弹窗挂载到 `<dialog id="x">`。\n'
            + '异常降级阈值：<待填写> 秒后断开空闲流。\n',
            encoding='utf-8',
        )
        rep = review.review(str(doc))
        p1_issues = [i for i in rep.items if i['code'] == 'P1']
        self.assertEqual(len(p1_issues), 1, p1_issues)
        self.assertIn('<待填写>', p1_issues[0]['msg'])
        self.assertFalse(any('Option<i64>' in i['msg'] or '<dialog' in i['msg'] for i in p1_issues), p1_issues)


class Release3113VersionAndHygieneTests(unittest.TestCase):
    def test_version_3_11_3_consistency_and_bilingual_hygiene(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_11_3.py', install_project.TESTS)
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
        self.assertIn('### 3.11.3', zh_hist)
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
            self.assertIn('### 3.11.3', en_hist)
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
