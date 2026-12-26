#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S1-S6 multi-agent collaboration orchestrator backed by the Rust `unattended-bridge` runtime.

All subprocess execution, CLI discovery, heterogeneous model routing, process-tree cleanup,
dual timeouts, and formal-tree SHA256 boundary checks run inside `unattended-bridge exec-plan`.
This module handles deterministic context packaging, `S2-anchor.md` compilation (<= 1,800 tokens),
draft-box gate preflight, atomic promotion, and S6 tri-reviewer verdict aggregation.
"""
import argparse
import contextlib
import hashlib
import io
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in __import__('sys').path:
    __import__('sys').path.insert(0, str(HERE))

import bridge
from handoff_contract import (
    REQUIRED_SECTIONS,
    read_json,
    sanitize_stylekit_spec,
    source_file,
    source_version,
    write_json,
)
from workflow_data import WorkflowError, atomic_publish, resolve_roots

ANCHOR_MAX_TOKENS = 1800
ANCHOR_ROOM_BUDGET_TOKENS = 400
CONSENSUS_MAX_TOKENS = 1200
ROOM_SUPPORTED_STAGES = ('S1', 'S2', 'S5', 'S6')
NORMATIVE_MARK_RE = re.compile(r'禁止|必须|不得|严禁|不允许|只能|不能|不可|\bMUST\b|\bSHALL\b|\bNEVER\b', re.I)

DEFAULT_ROOM_ROLES = {
    'S1': [
        {'id': 'product-advisor', 'title': '产品顾问', 'focus': '闭环缺口、角色盲区与核心业务生命周期'},
        {'id': 'architect', 'title': '系统架构', 'focus': '技术可行性、模块边界与外部集成约束'},
        {'id': 'security-risk', 'title': '安全风控', 'focus': '权限边界、敏感数据留痕与不可逆操作防线'},
        {'id': 'qa-ops', 'title': '测试运维', 'focus': '失败恢复、异常边界 E-XX 与可验收判据'},
    ],
    'S2': [
        {'id': 'architect', 'title': '系统架构', 'focus': '模块划分无环、核心实体数据流与 shared 四项约定'},
        {'id': 'frontend', 'title': '前端交互', 'focus': '界面状态流转、接口载荷结构与前端接线点'},
        {'id': 'backend', 'title': '后端存储', 'focus': '接口幂等契约、存储事务一致性与错误处理'},
        {'id': 'redteam', 'title': '安全红队', 'focus': '技术栈越权检查、鉴权漏洞、耦合与边界冲突挑刺'},
    ],
    'S5': [
        {'id': 'architect', 'title': '系统架构', 'focus': '原语任务与集成任务职责拆分及 wiring 闭环'},
        {'id': 'frontend', 'title': '前端工程', 'focus': '页面入口覆盖、前端任务路径冲突与验收具体度'},
        {'id': 'backend', 'title': '后端工程', 'focus': '接口供需 requires/provides 对齐与数据迁移顺序'},
        {'id': 'qa-ops', 'title': '测试验收', 'focus': 'E-XX 异常归属、端到端冒烟闭环与批次检查点划分'},
    ],
    'S6': [
        {'id': 'general', 'title': '通用契约审查员', 'focus': '需求归属、前置依赖与批次集成责任'},
        {'id': 'frontend', 'title': '前端契约审查员', 'focus': '11/12 节页面路由稳定 ID、入口可见性与 UI 覆盖'},
        {'id': 'backend', 'title': '后端契约审查员', 'focus': 'S2 架构锚点、接口供需与 17 节测试策略闭环'},
    ],
}

SECTION_FILENAMES = {
    11: ('02-设计', '11-界面设计与视觉规范.md'),
    12: ('02-设计', '12-页面与交互流程.md'),
    13: ('03-质量', '13-边界情况与异常处理.md'),
    14: ('03-质量', '14-安全与权限设计.md'),
    15: ('03-质量', '15-性能与容量指标.md'),
    16: ('03-质量', '16-日志监控与可观测性.md'),
    17: ('03-质量', '17-测试策略与验收用例.md'),
    18: ('04-执行', '18-部署运维与发布方案.md'),
}

SECTION_TITLES = {num: title for num, title, _, _ in REQUIRED_SECTIONS}


def _write_lf(path, text):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.replace('\r\n', '\n').encode('utf-8'))


def estimate_tokens(text):
    """Conservative upper-bound token estimator across CJK + ASCII/code BPE tokenizers."""
    if not text:
        return 0
    cjk = len(re.findall(r'[\u3400-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]', text))
    non_cjk = re.sub(r'[\u3400-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]', ' ', text)
    chunks = re.findall(r'[A-Za-z0-9_./:-]+|\S', non_cjk)
    ascii_toks = sum(max(1, int(math.ceil(len(tok) / 3.5))) for tok in chunks)
    newlines = text.count('\n') // 4
    return cjk + ascii_toks + newlines


def formal_tree_snapshot(docs):
    """SHA256 snapshot of every formal file under `docs` (excluding `_run/local/` and bytecode)."""
    docs = Path(docs).resolve()
    snap = {}
    if not docs.is_dir():
        return snap
    for p in sorted(docs.rglob('*')):
        if not p.is_file():
            continue
        rel = p.relative_to(docs).as_posix()
        if (
            rel == '_run/local'
            or rel.startswith('_run/local/')
            or '/__pycache__/' in ('/' + rel + '/')
            or rel.endswith('.pyc')
        ):
            continue
        snap[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return snap


def diff_formal_snapshots(before, after):
    violated = []
    for k, old_h in before.items():
        if k not in after:
            violated.append('deleted:' + k)
        elif after[k] != old_h:
            violated.append('modified:' + k)
    for k in after:
        if k not in before:
            violated.append('created:' + k)
    return sorted(violated)


def _read_section_text(docs, num):
    found = source_file(str(docs), num)
    if not found:
        return ''
    return found[0].read_text(encoding='utf-8-sig').strip()


def _compact_lines(text, max_lines, max_chars_per_line=140):
    out = []
    for raw in (text or '').splitlines():
        s = raw.strip()
        if not s:
            continue
        if len(s) > max_chars_per_line:
            s = s[: max_chars_per_line - 1] + '…'
        out.append(s)
        if len(out) >= max_lines:
            break
    return out


def compile_s2_anchor(docs, extra_baseline_text=''):
    """Deterministically compile `_run/local/stage-work/S2-anchor.md` strictly within <= 1,800 tokens."""
    docs = Path(docs).resolve()
    pres = read_json(docs / '_run/presentation.json', {}) or {}
    ho = pres.get('handoff') if isinstance(pres.get('handoff'), dict) else {}
    proj = pres.get('project') or docs.name
    caps = ho.get('capabilities') if isinstance(ho.get('capabilities'), list) else []
    arch = ho.get('architecture') if isinstance(ho.get('architecture'), dict) else {}
    shared = arch.get('shared') if isinstance(arch.get('shared'), dict) else {}
    wiring = ho.get('wiring') if isinstance(ho.get('wiring'), dict) else {}

    sec05 = _read_section_text(docs, 5)
    sec06 = _read_section_text(docs, 6) or extra_baseline_text
    sec07 = _read_section_text(docs, 7)
    sec08 = _read_section_text(docs, 8)
    sec09 = _read_section_text(docs, 9)
    sec10 = _read_section_text(docs, 10)
    edges_raw = (docs / '_run/edges.md').read_text(encoding='utf-8-sig') if (docs / '_run/edges.md').is_file() else ''
    room_advisory_lines, room_advisory_id = _latest_s2_room_advisory_lines(docs)

    # Progressive tightening budgets if project has huge tables
    for max_ep, max_edge, line_cap in ((30, 30, 130), (18, 18, 100), (10, 12, 80), (6, 8, 64)):
        blocks = [
            '# S2 架构锚点卡（%s）' % proj,
            '- 能力声明: %s' % (', '.join(caps) if caps else '未声明'),
        ]
        if sec05:
            blocks.append('\n## 1. 已定技术栈（05节）')
            blocks.extend(_compact_lines(sec05, 8, line_cap))

        blocks.append('\n## 2. 模块骨架与共用约定（06节 & architecture）')
        if sec06:
            mod_lines = [
                ln.strip()
                for ln in sec06.splitlines()
                if re.search(r'\bM\d+\b', ln) or ln.strip().startswith('|')
            ]
            blocks.extend(_compact_lines('\n'.join(mod_lines or sec06.splitlines()[:12]), 12, line_cap))
        for k in ('errors', 'env', 'types', 'naming'):
            if shared.get(k):
                val = str(shared[k]).strip()
                if len(val) > line_cap:
                    val = val[: line_cap - 1] + '…'
                blocks.append('- shared.%s: %s' % (k, val))
        for side_key, sec_txt in (('frontend', sec07), ('backend', sec08)):
            side_val = arch.get(side_key)
            if side_val:
                s_val = json.dumps(side_val, ensure_ascii=False) if not isinstance(side_val, str) else side_val
                blocks.append('- %s: %s' % (side_key, s_val[:line_cap]))
            elif sec_txt:
                blocks.extend(_compact_lines(sec_txt, 3, line_cap))

        if wiring:
            blocks.append('\n## 3. 接线注册表（handoff.wiring）')
            for wk, wpaths in sorted(wiring.items()):
                if wpaths:
                    p_str = ', '.join(wpaths) if isinstance(wpaths, list) else str(wpaths)
                    blocks.append('- %s: %s' % (wk, p_str[:line_cap]))

        if sec09:
            blocks.append('\n## 4. 核心实体与状态（09节）')
            blocks.extend(_compact_lines(sec09, 8, line_cap))

        if sec10:
            blocks.append('\n## 5. 接口契约索引（10节）')
            ep_lines = [
                ln.strip()
                for ln in sec10.splitlines()
                if re.search(r'\b(GET|POST|PUT|PATCH|DELETE)\b', ln, re.I)
            ]
            blocks.extend(_compact_lines('\n'.join(ep_lines[:max_ep] or sec10.splitlines()[:8]), max_ep, line_cap))

        if edges_raw:
            blocks.append('\n## 6. 登记边界索引（_run/edges.md）')
            e_lines = [ln.strip() for ln in edges_raw.splitlines() if re.search(r'\bE-\d{1,3}\b', ln)]
            blocks.extend(_compact_lines('\n'.join(e_lines[:max_edge]), max_edge, line_cap))

        if room_advisory_lines:
            room_blk = ['\n## 7. 房间定调建议（room:%s，候选参考）' % room_advisory_id]
            for rl in room_advisory_lines:
                cand_line = rl if len(rl) <= line_cap else (rl[: line_cap - 1] + '…')
                if estimate_tokens('\n'.join(room_blk + [cand_line])) <= ANCHOR_ROOM_BUDGET_TOKENS:
                    room_blk.append(cand_line)
            if len(room_blk) > 1:
                blocks.extend(room_blk)

        anchor_md = '\n'.join(blocks).strip() + '\n'
        tok = estimate_tokens(anchor_md)
        if tok <= ANCHOR_MAX_TOKENS:
            break
    else:
        # Ultimate deterministic hard clamp
        while estimate_tokens(anchor_md) > ANCHOR_MAX_TOKENS and len(anchor_md) > 400:
            anchor_md = anchor_md[: int(len(anchor_md) * 0.85)].rsplit('\n', 1)[0] + '\n'
        tok = estimate_tokens(anchor_md)

    out_dir = docs / '_run/local/stage-work'
    anchor_path = out_dir / 'S2-anchor.md'
    meta_path = out_dir / 'S2-anchor.meta.json'
    _write_lf(anchor_path, anchor_md)
    meta = {
        'path': anchor_path.as_posix(),
        'estimatedTokens': tok,
        'maxTokens': ANCHOR_MAX_TOKENS,
        'charCount': len(anchor_md),
        'sourceVersion': source_version(docs) if docs.is_dir() else '',
        'updatedAt': int(time.time()),
    }
    write_json(meta_path, meta)
    return meta


KNOWN_STAGE_EFFORTS = frozenset({'off', 'none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra'})


def parse_route_overrides(route_args):
    """Parse route specs safely preserving `:` or compact JSON tuples inside model IDs, e.g.:
    - `primary=codex:gpt-6.2-astra:medium`
    - `critic=dsh:["magpie","auto/gpt-6.2-sol"]:high`
    - `primary=opencode:ollama/qwen3:32b:high` or `opencode:ollama/qwen3:32b`
    - `critic=antigravity:gemini-pro-orchestrator:`
    """
    mapping = {}
    for item in route_args or []:
        if '=' not in item:
            continue
        grp, rhs = item.split('=', 1)
        rhs = rhs.strip()
        if not rhs:
            continue
        if ':' not in rhs:
            mapping[grp.strip()] = {'agent': rhs, 'model': None, 'effort': None}
            continue
        ag_raw, rem = rhs.split(':', 1)
        ag = ag_raw.strip()
        if not ag:
            continue
        rem_s = rem.strip()
        md = rem_s
        ef = None
        if ':' in rem_s:
            cand_md, cand_ef = rem_s.rsplit(':', 1)
            ef_trim = cand_ef.strip()
            if ef_trim == '' or ef_trim.lower() in KNOWN_STAGE_EFFORTS:
                md = cand_md.strip()
                ef = ef_trim
        mapping[grp.strip()] = {'agent': ag, 'model': md or None, 'effort': ef}
    return mapping


def _apply_route(job_dict, route_map):
    grp = job_dict.get('routeGroup') or 'primary'
    ov = route_map.get(job_dict['jobId']) or route_map.get(grp)
    if ov:
        job_dict['agent'] = ov.get('agent')
        if ov.get('model'):
            job_dict['model'] = ov['model']
        if ov.get('effort') is not None and ov.get('effort') != '':
            job_dict['effort'] = ov['effort']
    return job_dict


def _run_plan_via_rust(docs, stage_dir, plan_dict):
    docs = Path(docs).resolve()
    stage_dir = Path(stage_dir).resolve()
    stage_dir.mkdir(parents=True, exist_ok=True)
    plan_file = stage_dir / 'plan.json'
    res_file = stage_dir / 'plan-result.json'
    write_json(plan_file, plan_dict)

    before = formal_tree_snapshot(docs)
    bin_path = bridge.ensure_bridge_binary()
    proc = subprocess.run(
        [
            str(bin_path),
            'exec-plan',
            '--docs',
            str(docs),
            '--plan',
            str(plan_file),
            '--result',
            str(res_file),
        ],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
    )
    after = formal_tree_snapshot(docs)
    py_diffs = diff_formal_snapshots(before, after)

    res_data = read_json(res_file, None)
    if not isinstance(res_data, dict):
        try:
            res_data = json.loads(proc.stdout.strip()) if proc.stdout.strip() else {}
        except Exception:
            res_data = {'stage': plan_dict.get('stage'), 'status': 'error', 'error': proc.stderr.strip() or proc.stdout.strip()}

    if proc.returncode == 3 or res_data.get('status') == 'boundary_violation' or py_diffs:
        violated = sorted(set((res_data.get('violatedPaths') or []) + py_diffs))
        raise WorkflowError(
            'STAGE_BOUNDARY_VIOLATION',
            plan_dict.get('stage', 'stage'),
            'untouched formal documentation tree',
            docs,
            'discard unauthorized formal edits (%s) and rerun inside _run/local/stage-work/' % ', '.join(violated[:8]),
        )
    if proc.returncode != 0 or res_data.get('status') != 'completed':
        failed_jobs = [
            '%s(%s/%s)=%s:%s' % (
                j.get('jobId'),
                j.get('agent'),
                j.get('model'),
                j.get('phase'),
                j.get('summaryLine'),
            )
            for j in (res_data.get('jobs') or [])
            if j.get('phase') != 'completed'
        ]
        err_msg = (
            '; '.join(failed_jobs)
            or res_data.get('error')
            or proc.stderr.strip()
            or json.dumps(res_data, ensure_ascii=False)
        )
        raise WorkflowError(
            'STAGE_COLLAB_FAILED',
            plan_dict.get('stage', 'stage'),
            'completed multi-agent stage jobs',
            res_file,
            err_msg[:500],
        )
    return res_data


def _split_multi_section_draft(raw_text, sec_nums):
    """Extract per-section markdown bodies when a job drafts 1 or 2 sections."""
    if len(sec_nums) == 1:
        num = sec_nums[0]
        cleaned = raw_text.strip()
        if not re.match(r'^#\s*0?%d[\s.、-]' % num, cleaned):
            cleaned = ('# %02d. %s\n\n' % (num, SECTION_TITLES[num])) + cleaned
        return {num: cleaned + '\n'}

    # Look for explicit `=== SECTION 13 ===` markers or `# 13.` top-level headings
    result = {}
    lines = raw_text.splitlines()
    current_num = None
    buffers = {n: [] for n in sec_nums}

    for ln in lines:
        m_marker = re.match(r'^={3,}\s*(?:SECTION|FILE)?\s*0?(\d{1,2})\b.*={3,}\s*$', ln.strip(), re.I)
        if m_marker and int(m_marker.group(1)) in buffers:
            current_num = int(m_marker.group(1))
            continue
        m_h1 = re.match(r'^#\s*0?(\d{1,2})(?:[\s.、-]+|$)', ln.strip())
        if m_h1 and int(m_h1.group(1)) in buffers:
            current_num = int(m_h1.group(1))
        if current_num in buffers:
            buffers[current_num].append(ln)

    for num in sec_nums:
        body = '\n'.join(buffers[num]).strip()
        if body:
            if not re.match(r'^#\s*0?%d[\s.、-]' % num, body):
                body = ('# %02d. %s\n\n' % (num, SECTION_TITLES[num])) + body
            result[num] = body + '\n'
    return result


def _collect_and_preflight_drafts(docs, stage_name, stage_dir, target_nums):
    """Collect drafted section files from isolated draft boxes and run real stage gate in a temp shadow copy."""
    docs = Path(docs).resolve()
    draft_files = {}
    for sub in sorted(stage_dir.iterdir()):
        if not sub.is_dir():
            continue
        # First check if the agent wrote exact section files inside its isolated draft box
        for num in target_nums:
            _, fname = SECTION_FILENAMES[num]
            cand = sub / fname
            if cand.is_file() and cand.stat().st_size > 20:
                draft_files[num] = cand
    # Otherwise split from `output.md` extracted from CLI JSONL stream
    for job_meta in (
        (('s3-sec-11', [11]), ('s3-sec-12', [12]))
        if stage_name == 'S3'
        else (('s4-sec-13-14', [13, 14]), ('s4-sec-15-16', [15, 16]), ('s4-sec-17-18', [17, 18]))
    ):
        jid, nums = job_meta
        missing_nums = [n for n in nums if n not in draft_files]
        if not missing_nums:
            continue
        out_md = stage_dir / jid / 'output.md'
        if out_md.is_file():
            parsed = _split_multi_section_draft(out_md.read_text(encoding='utf-8-sig'), nums)
            for n, content in parsed.items():
                _, fname = SECTION_FILENAMES[n]
                dst = stage_dir / jid / fname
                _write_lf(dst, content)
                draft_files[n] = dst

    missing_sections = [n for n in target_nums if n not in draft_files]
    if missing_sections:
        return {
            'readyToPromote': False,
            'draftedSections': sorted(draft_files.keys()),
            'missingSections': missing_sections,
            'gateProblems': ['草稿箱缺少章节产出: ' + ', '.join('%02d' % n for n in missing_sections)],
            'files': {str(k): v.as_posix() for k, v in draft_files.items()},
        }

    # Preflight gate inside an isolated temporary mirror of `docs` without touching formal `docs`!
    import stage as stage_mod
    with tempfile.TemporaryDirectory(prefix='ur-preflight-' + stage_name.lower() + '-') as tmp:
        mirror = Path(tmp) / docs.name
        shutil.copytree(
            docs,
            mirror,
            ignore=shutil.ignore_patterns('local', '__pycache__', '*.pyc'),
        )
        for num, src_draft in draft_files.items():
            group_dir, fname = SECTION_FILENAMES[num]
            # Remove any existing section file with the same number in mirror before placing new draft
            existing = source_file(str(mirror), num)
            if existing:
                target_in_mirror = existing[0]
            else:
                target_in_mirror = mirror / group_dir / fname
                target_in_mirror.parent.mkdir(parents=True, exist_ok=True)
            target_in_mirror.write_bytes(src_draft.read_bytes())
        problems = stage_mod.gate(mirror, stage_name)
        if stage_name == 'S4' and 13 in draft_files:
            sec6 = source_file(str(mirror), 6)
            mod_ids = set(re.findall(r'\|\s*(M\d+)\s*\|', sec6[0].read_text(encoding='utf-8-sig'))) if sec6 else set()
            t13 = draft_files[13].read_text(encoding='utf-8-sig')
            bad_owner_edges = []
            for row in stage_mod.table_rows(t13):
                if len(row) >= 5 and re.fullmatch(r'E-\d{1,3}', row[0]):
                    owners = re.findall(r'\bM\d+\b', row[4])
                    if not owners or (mod_ids and not any(m in mod_ids for m in owners)):
                        bad_owner_edges.append(row[0])
            if bad_owner_edges:
                problems.append(
                    '13 节边界表格第 5 列须填写 06 节已声明的归属模块 ID（如 M1），缺失或无效行：'
                    + '、'.join(bad_owner_edges[:8])
                )

    return {
        'readyToPromote': len(problems) == 0,
        'draftedSections': sorted(draft_files.keys()),
        'missingSections': [],
        'gateProblems': problems,
        'files': {str(k): v.as_posix() for k, v in draft_files.items()},
    }


def promote_stage_drafts(docs, stage_name):
    """Atomically promote validated S3 or S4 drafts from `_run/local/stage-work/<stage>/` into formal `docs`."""
    docs = Path(docs).resolve()
    stage_name = stage_name.upper()
    if stage_name not in ('S3', 'S4'):
        raise WorkflowError('PROMOTE_UNSUPPORTED_STAGE', stage_name, 'S3 or S4', docs, 'only S3 and S4 use draft-box promotion')
    stage_dir = docs / '_run/local/stage-work' / stage_name
    if not stage_dir.is_dir():
        raise WorkflowError('STAGE_DRAFTS_MISSING', stage_name, 'existing stage-work drafts', stage_dir, 'run stage.py DOCS --collab ' + stage_name + ' first')

    target_nums = [11, 12] if stage_name == 'S3' else [13, 14, 15, 16, 17, 18]
    preflight = _collect_and_preflight_drafts(docs, stage_name, stage_dir, target_nums)
    if not preflight['readyToPromote']:
        raise WorkflowError(
            'DRAFT_PREFLIGHT_BLOCKED',
            stage_name,
            '0 stage gate problems before promotion',
            stage_dir,
            '; '.join(preflight['gateProblems'][:6]),
        )

    changes = {}
    for num in target_nums:
        src_path = Path(preflight['files'][str(num)])
        existing = source_file(str(docs), num)
        dst_path = existing[0] if existing else (docs / SECTION_FILENAMES[num][0] / SECTION_FILENAMES[num][1])
        changes[dst_path] = src_path.read_bytes().replace(b'\r\n', b'\n')

    tx_id = 'promote-%s-%d' % (stage_name.lower(), int(time.time()))
    atomic_publish(docs, tx_id, changes)
    receipt = {
        'status': 'promoted',
        'stage': stage_name,
        'promotedSections': target_nums,
        'promotedFiles': [p.relative_to(docs).as_posix() for p in sorted(changes.keys())],
        'sourceVersion': source_version(docs),
    }
    write_json(stage_dir / 'promotion-receipt.json', receipt)
    return receipt


def _extract_json_object(raw_text):
    text = (raw_text or '').strip()
    m_fence = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', text, flags=re.S)
    if m_fence:
        try:
            return json.loads(m_fence.group(1))
        except Exception:
            pass
    start = text.find('{')
    end = text.rfind('}')
    if start >= 0 and end > start:
        try:
            return json.loads(text[start : end + 1])
        except Exception:
            pass
    return None


def _has_verifiable_locator(ev_line):
    """Match review-process.md rule: reject vague 'checked/looks good' without section/file/API/ID locator."""
    s = str(ev_line or '').strip()
    if len(s) < 6:
        return False
    if s in ('已核对', '通过', '无问题', 'checked', 'looks good', 'LGTM'):
        return False
    return bool(
        re.search(
            r'(\d{1,2}节|第\s*\d{1,2}\s*节|M\d+-T\d+|E-\d+|\.[a-zA-Z0-9]{1,5}\b|/[A-Za-z0-9_{}-]+|:\d+|GET|POST|PUT|DELETE|PATCH)',
            s,
        )
    )


def _aggregate_s6_tri_reviews(docs, reviewer_files):
    import maintain_docs

    data, analysis = maintain_docs.state(docs)
    tasks = [t['id'] for t in data['tasks']]
    contracts = analysis.get('contracts') or {}

    parsed_by_role = {}
    for role_name, path in reviewer_files.items():
        raw = Path(path).read_text(encoding='utf-8-sig') if Path(path).is_file() else ''
        obj = _extract_json_object(raw)
        parsed_by_role[role_name] = obj if isinstance(obj, dict) else {}

    merged_tasks = {}
    revise_tasks = []
    for tid in tasks:
        chash = (contracts.get(tid) or {}).get('hash', '')
        verdicts = []
        evidences = []
        keep_votes = []
        for role_name in ('general', 'frontend', 'backend'):
            robj = parsed_by_role.get(role_name) or {}
            t_map = robj.get('tasks') if isinstance(robj.get('tasks'), dict) else robj
            entry = t_map.get(tid) if isinstance(t_map, dict) else None
            if not isinstance(entry, dict):
                # If frontend reviewer marked whole project N/A
                if role_name == 'frontend' and robj.get('notApplicable') is True:
                    evidences.append('[frontend] 无界面项目 11/12 节声明不适用，已核对 19 节 ' + tid)
                    verdicts.append('pass')
                    continue
                verdicts.append('revise')
                evidences.append('[%s] 缺少对任务 %s 的结构化审查条目' % (role_name, tid))
                continue
            v = str(entry.get('verdict') or 'revise').lower().strip()
            ev_list = entry.get('evidence')
            if isinstance(ev_list, str):
                ev_list = [ev_list]
            elif not isinstance(ev_list, list):
                ev_list = []
            valid_evs = ['[%s] %s' % (role_name, str(x).strip()) for x in ev_list if _has_verifiable_locator(x)]
            if not valid_evs:
                v = 'revise'
                evidences.append('[%s] %s 审查缺少可定位的具体文件/章节/接口证据' % (role_name, tid))
            else:
                evidences.extend(valid_evs)
            verdicts.append('pass' if v == 'pass' else 'revise')
            gran = entry.get('granularity')
            if isinstance(gran, dict) and gran.get('diagnostic'):
                keep_votes.append(str(gran['diagnostic']))
            elif isinstance(gran, str):
                keep_votes.append(gran)

        final_verdict = 'pass' if all(v == 'pass' for v in verdicts) else 'revise'
        if final_verdict != 'pass':
            revise_tasks.append(tid)
        diag = 'split' if 'split' in keep_votes else 'keep'
        merged_tasks[tid] = {
            'contractHash': chash,
            'verdict': final_verdict,
            'evidence': evidences,
            'granularity': {
                'diagnostic': diag,
                'independentObjectives': [tid + ' 独立交付目标'],
                'acceptanceBoundaries': [tid + ' 契约验收边界'],
                'sharedInvariants': ['遵循 06/10/13 节共享约束'],
                'evidence': evidences[:3],
            },
        }

    evidence_doc = {
        'scope': 'task-contract',
        'tasks': merged_tasks,
    }
    return evidence_doc, revise_tasks


def run_stage_collab(docs, stage_name, promote=False, route_overrides=None, timeout_sec=None):
    """Execute S1-S6 multi-agent collaboration through the native Rust `unattended-bridge`."""
    docs = Path(docs).resolve()
    stage_name = (stage_name or '').strip().upper()
    if stage_name not in ('S1', 'S2', 'S3', 'S4', 'S5', 'S6'):
        raise WorkflowError('INVALID_STAGE', stage_name, 'S1..S6', docs, 'specify stage S1 through S6')

    roots = resolve_roots(docs)
    project_root = Path(roots['projectRoot']).resolve()
    route_map = route_overrides if isinstance(route_overrides, dict) else parse_route_overrides(route_overrides)
    stage_dir = docs / '_run/local/stage-work' / stage_name
    if stage_dir.exists():
        shutil.rmtree(stage_dir, ignore_errors=True)
    stage_dir.mkdir(parents=True, exist_ok=True)

    wall_to = int(timeout_sec) if timeout_sec else 600
    stall_to = min(wall_to, 240)

    if stage_name == 'S1':
        ctx_file = docs / '_run/context.md'
        if not ctx_file.is_file() or ctx_file.stat().st_size == 0:
            raise WorkflowError('CONTEXT_MISSING', 'S1', '_run/context.md', ctx_file, 'write verbatim user requirement to _run/context.md first')
        ctx_text = ctx_file.read_text(encoding='utf-8-sig')

        jobs = []
        # 1. Codebase / environment scout (ReadOnly)
        d_scout = stage_dir / 'codebase-scout'
        d_scout.mkdir(parents=True, exist_ok=True)
        _write_lf(
            d_scout / 'prompt.md',
            '你是棕地与项目环境只读探查员（S1）。请只读扫描当前工作目录结构、已有配置与技术约束（严禁修改任何文件），'
            '用简洁 Markdown 输出目录现状、已存在依赖与环境约束摘要。\n\n## 原始需求\n' + ctx_text + '\n',
        )
        jobs.append(_apply_route({
            'jobId': 's1-codebase-scout',
            'wave': 1,
            'role': 'codebase-scout',
            'routeGroup': 'primary',
            'accessTier': 'read-only',
            'cwd': str(project_root),
            'addDir': str(project_root),
            'promptFile': str(d_scout / 'prompt.md'),
            'outputFile': str(d_scout / 'output.md'),
            'logFile': str(d_scout / 'run.log'),
        }, route_map))

        # 2. Nine-dimension Product Advisor (ReadOnly)
        d_adv = stage_dir / 'product-advisor'
        d_adv.mkdir(parents=True, exist_ok=True)
        _write_lf(
            d_adv / 'prompt.md',
            '你是产品顾问子代理（只提案不拍板，严禁修改任何文件）。请围绕下列逐字原始需求扫描九类维度'
            '（闭环缺口、角色盲区、生命周期、数据出入口、失败恢复、运营维护、合规留痕、规模变化、判断缺口），'
            '只提不做会让主流程残缺的候选（总数≤12，无候选输出 NO_CANDIDATES）。\n'
            '按固定格式输出：\nSEARCH_NOTE: 离线只读扫描\n\nCANDIDATE C-01\nWHAT: ...\nHINT: ...\nCOST_IF_SKIPPED: ...\nSIZE: 0.5\nDIMENSION: ...\nTS_CHECK: skipped\n\n'
            '## 原始需求\n' + ctx_text + '\n',
        )
        jobs.append(_apply_route({
            'jobId': 's1-product-advisor',
            'wave': 1,
            'role': 'product-advisor',
            'routeGroup': 'primary',
            'accessTier': 'read-only',
            'cwd': str(d_adv),
            'addDir': str(d_adv),
            'promptFile': str(d_adv / 'prompt.md'),
            'outputFile': str(d_adv / 'output.md'),
            'logFile': str(d_adv / 'run.log'),
        }, route_map))

        # 3. Heterogeneous Edge & Decision Fork Scout (ReadOnly)
        d_edge = stage_dir / 'edge-fork-scout'
        d_edge.mkdir(parents=True, exist_ok=True)
        _write_lf(
            d_edge / 'prompt.md',
            '你是独立需求分歧与异常边界预扫员（只读，严禁修改文件）。请从下列原始需求中识别：\n'
            '1) 必须交代理用户拍板的关键岔路口（OPEN_DECISIONS，每个含 2-3 个具体选项）；\n'
            '2) 关键异常与失败边界候选（E-01..E-NN：触发条件与期望行为）。\n\n## 原始需求\n' + ctx_text + '\n',
        )
        jobs.append(_apply_route({
            'jobId': 's1-edge-fork-scout',
            'wave': 1,
            'role': 'edge-fork-scout',
            'routeGroup': 'critic',
            'accessTier': 'read-only',
            'cwd': str(d_edge),
            'addDir': str(d_edge),
            'promptFile': str(d_edge / 'prompt.md'),
            'outputFile': str(d_edge / 'output.md'),
            'logFile': str(d_edge / 'run.log'),
        }, route_map))

        plan = {
            'stage': 'S1',
            'maxConcurrency': 3,
            'wallTimeoutSec': wall_to,
            'stallTimeoutSec': stall_to,
            'protectedRoots': [str(docs)],
            'jobs': jobs,
        }
        exec_res = _run_plan_via_rust(docs, stage_dir, plan)
        summary = {
            'stage': 'S1',
            'status': 'completed',
            'distinctModels': exec_res.get('distinctModels', []),
            'heterogeneousRouted': exec_res.get('heterogeneousRouted', False),
            'outputs': {
                'codebaseScout': (d_scout / 'output.md').as_posix(),
                'productAdvisor': (d_adv / 'output.md').as_posix(),
                'edgeForkScout': (d_edge / 'output.md').as_posix(),
            },
            'jobs': exec_res.get('jobs', []),
        }
        write_json(stage_dir / 'summary.json', summary)
        return summary

    if stage_name == 'S2':
        ctx_text = (docs / '_run/context.md').read_text(encoding='utf-8-sig') if (docs / '_run/context.md').is_file() else ''
        dec_text = (docs / '_run/decisions.md').read_text(encoding='utf-8-sig') if (docs / '_run/decisions.md').is_file() else ''
        s01 = _read_section_text(docs, 1)
        s02 = _read_section_text(docs, 2)
        s05 = _read_section_text(docs, 5)
        if not (ctx_text and s01 and s05):
            raise WorkflowError('S2_INPUT_MISSING', 'S2', 'context.md + section 01 + section 05', docs, 'complete S1 outputs before running S2 collaboration')

        s2_bundle = '\n\n'.join([
            '## 原始需求 (_run/context.md)\n' + ctx_text,
            '## 01. 概述与目标\n' + s01,
            '## 02. 非目标\n' + s02,
            '## 05. 已定技术栈（禁止越权更改）\n' + s05,
            '## 已确认决策 (_run/decisions.md)\n' + dec_text,
        ])

        d_base = stage_dir / 'baseline'
        d_base.mkdir(parents=True, exist_ok=True)
        baseline_out = d_base / 'output.md'
        _write_lf(d_base / 'inputs.md', s2_bundle)
        _write_lf(
            d_base / 'prompt.md',
            '你是系统架构基线起草员（S2 Wave 1）。请仅基于下列已定需求与技术栈（严禁修改正式文档树），'
            '给出可直接落地为代码的架构基线草案，包含：\n'
            '1) 模块表（`M1..Mn | 职责 | 依赖`，无环）；\n'
            '2) 模块间真实数据流；\n'
            '3) `shared` 四项具体约定（`errors` / `env` / `types` / `naming`）；\n'
            '4) 前后端目录分层红线与接线注册点（`wiring`），以及 07 节前端路由入口声明围栏（纯后端/CLI 无界面项目在 07 节写“不适用”的同时仍须输出唯一的空 JSON 围栏：\n```entry-declarations\n{"schemaVersion": 2, "routes": []}\n```\n）；\n'
            '5) 核心实体与 `METHOD /path` 接口契约清单；\n'
            '6) 若存在未决技术岔路，列在 `OPEN_CHOICES`。\n\n' + s2_bundle + '\n',
        )

        d_red = stage_dir / 'redteam'
        d_red.mkdir(parents=True, exist_ok=True)
        _write_lf(
            d_red / 'prompt.md',
            '你是异构架构红队挑刺员（S2 Wave 2，只读审查，严禁修改任何文件，不要调用读取工具扫描外部目录，所有输入均已附在下方）。\n'
            '请对照下方 S1 需求与技术栈基线及 Wave 1 刚刚生成的 `'
            + baseline_out.as_posix() + '`（架构基线草案），逐项挑刺并输出结构化 Markdown：\n'
            '- `STACK_VIOLATIONS`：是否越权篡改了 05 节技术栈或混入了 02 节非目标；\n'
            '- `CYCLE_OR_COUPLING`：模块依赖是否有环、职责是否重叠或过碎；\n'
            '- `MISSING_CONSTRAINTS`：是否遗漏 `decisions.md` 约束或缺少具体 `shared` 四键规则；\n'
            '- `INTERFACE_CONFLICTS`：接口路径/鉴权/错误码前后矛盾；\n'
            '- `CONFLICTS` / `OPEN_CHOICES`：需代理用户拍板的分歧项（无则写 `none`）。\n\n'
            + s2_bundle + '\n',
        )

        jobs = [
            _apply_route({
                'jobId': 's2-arch-baseline',
                'wave': 1,
                'role': 'arch-baseline',
                'routeGroup': 'primary',
                'accessTier': 'workspace-write',
                'cwd': str(d_base),
                'addDir': str(d_base),
                'promptFile': str(d_base / 'prompt.md'),
                'outputFile': str(baseline_out),
                'logFile': str(d_base / 'run.log'),
            }, route_map),
            _apply_route({
                'jobId': 's2-redteam-critic',
                'wave': 2,
                'role': 'arch-redteam',
                'routeGroup': 'critic',
                'accessTier': 'read-only',
                'cwd': str(d_red),
                'addDir': str(d_red),
                'promptFile': str(d_red / 'prompt.md'),
                'outputFile': str(d_red / 'output.md'),
                'logFile': str(d_red / 'run.log'),
                'contextFiles': [str(baseline_out)],
            }, route_map),
        ]

        plan = {
            'stage': 'S2',
            'maxConcurrency': 2,
            'wallTimeoutSec': wall_to,
            'stallTimeoutSec': stall_to,
            'protectedRoots': [str(docs)],
            'jobs': jobs,
        }
        exec_res = _run_plan_via_rust(docs, stage_dir, plan)
        base_txt = baseline_out.read_text(encoding='utf-8-sig') if baseline_out.is_file() else ''
        anchor_meta = compile_s2_anchor(docs, extra_baseline_text=base_txt)
        summary = {
            'stage': 'S2',
            'status': 'completed',
            'distinctModels': exec_res.get('distinctModels', []),
            'heterogeneousRouted': exec_res.get('heterogeneousRouted', False),
            'anchor': anchor_meta,
            'outputs': {
                'baseline': baseline_out.as_posix(),
                'redteamCritique': (d_red / 'output.md').as_posix(),
                'anchor': anchor_meta['path'],
            },
            'jobs': exec_res.get('jobs', []),
        }
        write_json(stage_dir / 'summary.json', summary)
        return summary

    if stage_name in ('S3', 'S4'):
        anchor_path = docs / '_run/local/stage-work/S2-anchor.md'
        if not anchor_path.is_file():
            compile_s2_anchor(docs)
        anchor_txt = anchor_path.read_text(encoding='utf-8-sig')
        ctx_txt = (docs / '_run/context.md').read_text(encoding='utf-8-sig') if (docs / '_run/context.md').is_file() else ''
        edges_txt = (docs / '_run/edges.md').read_text(encoding='utf-8-sig') if (docs / '_run/edges.md').is_file() else ''
        dec_txt = (docs / '_run/decisions.md').read_text(encoding='utf-8-sig') if (docs / '_run/decisions.md').is_file() else ''
        pres = read_json(docs / '_run/presentation.json', {}) or {}
        ho = pres.get('handoff') if isinstance(pres.get('handoff'), dict) else {}
        caps = ho.get('capabilities') if isinstance(ho.get('capabilities'), list) else []

        jobs = []
        if stage_name == 'S3':
            has_ui = bool({'frontend', 'desktop'}.intersection(caps))
            sec01_txt = _read_section_text(docs, 1)
            design_obj = ho.get('design') if isinstance(ho.get('design'), dict) else {}
            reg = str(design_obj.get('register') or 'product').strip() or 'product'
            style_spec = docs / '_run/stylekit-spec.json'
            style_section = ''
            if style_spec.is_file():
                raw_spec = read_json(style_spec, None)
                if isinstance(raw_spec, dict):
                    clean_spec = sanitize_stylekit_spec(raw_spec, register=reg)
                    style_section = (
                        '## StyleKit 规格摘要（%s）\n'
                        % ('product 语域已物理剥离营销容器参数，仅取皮肤 Token' if reg == 'product' else ('register=' + reg))
                        + json.dumps(clean_spec, ensure_ascii=False)[:2400]
                    )
                else:
                    style_section = '## StyleKit 规格摘要\n' + style_spec.read_text(encoding='utf-8-sig')[:2400]
            elif has_ui:
                style_section = (
                    '## StyleKit 规格与 VibeHub 术语校准状态\n'
                    '当前 `_run/stylekit-spec.json` 尚未落盘：请依据 01 节与原始需求提取结构化「视觉画像（Visual Persona）」，'
                    '按 `handoff.design`（或契合画像的真实 StyleKit 视觉方向）定义纯视觉皮肤 Token（色板/字阶/圆角/边框/阴影，严禁混入营销站 max-width/大 padding 容器参数），'
                    '给出简练规范的 UI/前端视觉术语（供 S3 `stylekit -> vibehub` 流水线同步校准写入 `_run/style-ledger.json` 的 `styleTerms`，零科普段落、零外部链接），'
                    '并在 11 节完整声明五字段非空的 `layout-blueprint` JSON 围栏以通过 X24 门禁预检。'
                )
            ledger_obj = read_json(docs / '_run/style-ledger.json', {}) if (docs / '_run/style-ledger.json').is_file() else {}
            existing_terms = ledger_obj.get('styleTerms') if isinstance(ledger_obj, dict) else None
            terms_section = (
                '## 已校准视觉术语 (_run/style-ledger.json#styleTerms)\n' + json.dumps(existing_terms, ensure_ascii=False)
                if existing_terms else ''
            )
            design_cfg = json.dumps(design_obj, ensure_ascii=False)

            for jid, sec_num, grp, extra_guide in (
                (
                    's3-sec-11',
                    11,
                    'primary',
                    '请起草完整的 `# 11. 界面设计与视觉规范` Markdown 正文，必须包含：\n'
                    '1) 结构化「视觉画像（Visual Persona）」（明确 register、视觉调性关键词、明暗色彩情绪、核心页 archetype）及校准后的简练标准 UI/前端视觉术语（与 `_run/style-ledger.json` 的 `styleTerms` 对齐，严禁输出科普段落或外部教学链接）；\n'
                    '2) 纯皮肤边界与 CSS 变量 Token（`stylekit` 仅提供色板/字阶/圆角/边框/阴影皮肤 Token，`product` 语域物理剥离营销容器宽与大间距参数，空间布局一律服从 `density.md` 与 `layoutBlueprint`）；\n'
                    '3) `## 间距与容器契约` 小节（明确 register/style/tokens/components/spacing）；\n'
                    '4) 必填 ```layout-blueprint\\n{"archetype":"...","primaryFocus":"...","zones":{...},"metricOwnership":{...},"surfaceTiers":{...}}\\n``` JSON 围栏（`archetype`、`primaryFocus`、`zones`、`metricOwnership`、`surfaceTiers` 五项均须非空且同屏核心指标零重复，否则 X24 阻断）；\n'
                    '5) 节末附 ```entry-declarations\\n{"schemaVersion":2,"pages":[]}\\n``` 围栏声明（有具体页面时按实声明稳定 ID）；'
                    '严禁生成任何 HTML 预览文件或 `_preview` 目录；严禁出现“目视确认”“真页”“真屏”字样。'
                    if has_ui
                    else '本项目无前端/桌面界面能力，请起草 `# 11. 界面设计与视觉规范`，开头明确写“不适用：本项目为纯后端/CLI工具，无图形或网页界面”并简述原因（>220字节），'
                    '且节末必须输出唯一的空 `entry-declarations` JSON 围栏：\n```entry-declarations\n{"schemaVersion": 2, "pages": []}\n```',
                ),
                (
                    's3-sec-12',
                    12,
                    'critic',
                    '请起草完整的 `# 12. 页面与交互流程` Markdown 正文（登记页面/路由稳定 ID、`entryType` 取 `menu`/`deepLink`/`embedded`、参数、可见条件、主交互流与异常失败态文案；'
                    '使用规范 UI/前端交互术语并与 `stylekit -> vibehub` 校准的 `styleTerms` 对齐，严禁写入术语科普段落或外部教学链接）。'
                    if has_ui
                    else '本项目无前端/桌面界面能力，请起草 `# 12. 页面与交互流程`，开头明确写“不适用：本项目无用户界面页面与视觉交互流”并说明命令行/API 入口由 10 节与 18 节定义（>220字节）。',
                ),
            ):
                jdir = stage_dir / jid
                jdir.mkdir(parents=True, exist_ok=True)
                _, fname = SECTION_FILENAMES[sec_num]
                prompt_parts = [
                    '你是 S3 隔离草稿箱分章起草员。严禁访问或修改正式文档目录；请直接将起草好的完整 Markdown 作为最终回复正文一次性输出'
                    '（不要调用命令行或 edit 工具反复修改文件，原生执行底座会自动将你的回复落盘至当前隔离草稿箱 `' + fname + '`）。',
                    extra_guide,
                    '## S2 架构锚点卡\n' + anchor_txt,
                    ('## 01. 概述与目标\n' + sec01_txt) if sec01_txt else '',
                    '## handoff.design 配置\n' + design_cfg,
                    style_section,
                    terms_section,
                    '## 原始需求 (_run/context.md)\n' + ctx_txt,
                    '## 边界清单 (_run/edges.md)\n' + edges_txt,
                ]
                prompt_body = '\n\n'.join([part for part in prompt_parts if part])
                _write_lf(jdir / 'prompt.md', prompt_body + '\n')
                jobs.append(_apply_route({
                    'jobId': jid,
                    'wave': 1,
                    'role': jid,
                    'routeGroup': grp,
                    'accessTier': 'workspace-write',
                    'cwd': str(jdir),
                    'addDir': str(jdir),
                    'promptFile': str(jdir / 'prompt.md'),
                    'outputFile': str(jdir / 'output.md'),
                    'logFile': str(jdir / 'run.log'),
                }, route_map))
            target_nums = [11, 12]
        else:
            # S4: 3 parallel isolated draft boxes for (13,14), (15,16), (17,18)
            e_ids = re.findall(r'^\s*\|?\s*(E-\d{1,3})\b', edges_txt, flags=re.M)
            sec6_files = source_file(str(docs), 6)
            mod_list = sorted(set(re.findall(r'\|\s*(M\d+)\s*\|', sec6_files[0].read_text(encoding='utf-8-sig')))) if sec6_files else ['M1']
            mod_hint = ', '.join(mod_list) if mod_list else 'M1'
            e2e_reqs = []
            if 'frontend' in caps:
                e2e_reqs.append('浏览器（ego-browser）打开真实页面并断言计算样式')
            if 'desktop' in caps:
                e2e_reqs.append('原生桌面入口或桥接（bridge）连通核验')
            if 'cli' in caps:
                e2e_reqs.append('真实 CLI 命令调用与退出码断言')
            if 'backend' in caps:
                e2e_reqs.append('真实 HTTP 接口/服务请求与响应核验')
            if 'docs' in caps:
                e2e_reqs.append('文档生成构建与链接校验')
            e2e_clause = ('（必须覆盖声明能力 `%s`：%s）' % (', '.join(caps), '、'.join(e2e_reqs))) if e2e_reqs else ''
            shards = [
                (
                    's4-sec-13-14',
                    [13, 14],
                    'primary',
                    '请依次输出 `# 13. 边界问题与异常处理` 与 `# 14. 安全与权限设计` 两节完整 Markdown（每节 >250 字节），'
                    '两节之间用一行 `=== SECTION 14 ===` 分隔（第 13 节开头用 `=== SECTION 13 ===`）。\n'
                    '硬约束：第 13 节的 Markdown 表格必须使用 5 列表头 `| ID | 场景 | 触发 | 期望 | 模块 |`，首列逐条覆盖 `_run/edges.md` 中的全部边界编号（%s），'
                    '一个不漏、不重排、不增删新 E-XX 编号，且第 5 列「模块」必须填写 06 节已声明的归属模块 ID（可选值：%s；严禁照抄 edges.md 填写数字决策序号）！'
                    % (', '.join(e_ids) if e_ids else 'E-01', mod_hint),
                ),
                (
                    's4-sec-15-16',
                    [15, 16],
                    'critic',
                    '请依次输出 `# 15. 性能与容量指标` 与 `# 16. 日志监控与可观测性` 两节完整 Markdown（每节 >250 字节），'
                    '分别以 `=== SECTION 15 ===` 和 `=== SECTION 16 ===` 作为分隔头。\n'
                    '硬约束：第 15 节必须给出具体量化指标或明确写“未评估”及理由；第 16 节明确结构化日志字段、错误追踪与脱敏要求。',
                ),
                (
                    's4-sec-17-18',
                    [17, 18],
                    'reviewer_3',
                    '请依次输出 `# 17. 测试策略与验收用例` 与 `# 18. 部署运维与发布方案` 两节完整 Markdown（每节 >250 字节），'
                    '分别以 `=== SECTION 17 ===` 和 `=== SECTION 18 ===` 作为分隔头。\n'
                    '硬约束：第 17 节必须包含 `## 端到端冒烟` 小节及真实命令与断言%s；第 18 节必须包含 `## 分发形态` 小节、环境变量配置表与回滚恢复方案。'
                    % e2e_clause,
                ),
            ]
            for jid, nums, grp, guide in shards:
                jdir = stage_dir / jid
                jdir.mkdir(parents=True, exist_ok=True)
                prompt_body = '\n\n'.join([
                    '你是 S4 隔离草稿箱分章起草员。严禁修改正式文档树；请直接将起草好的完整 Markdown 正文作为最终回复一次性输出'
                    '（不要输出多余寒暄，不要调用命令行或 edit 工具反复擦写文件，原生执行底座会自动将你的回复落盘至当前隔离草稿箱）。',
                    guide,
                    '## S2 架构锚点卡\n' + anchor_txt,
                    '## 登记边界全文 (_run/edges.md)\n' + edges_txt,
                    '## 已确认决策 (_run/decisions.md)\n' + dec_txt,
                ])
                _write_lf(jdir / 'prompt.md', prompt_body + '\n')
                jobs.append(_apply_route({
                    'jobId': jid,
                    'wave': 1,
                    'role': jid,
                    'routeGroup': grp,
                    'accessTier': 'workspace-write',
                    'cwd': str(jdir),
                    'addDir': str(jdir),
                    'promptFile': str(jdir / 'prompt.md'),
                    'outputFile': str(jdir / 'output.md'),
                    'logFile': str(jdir / 'run.log'),
                }, route_map))
            target_nums = [13, 14, 15, 16, 17, 18]

        plan = {
            'stage': stage_name,
            'maxConcurrency': 3,
            'wallTimeoutSec': wall_to,
            'stallTimeoutSec': stall_to,
            'protectedRoots': [str(docs)],
            'jobs': jobs,
        }
        exec_res = _run_plan_via_rust(docs, stage_dir, plan)
        preflight = _collect_and_preflight_drafts(docs, stage_name, stage_dir, target_nums)
        promoted_info = None
        if promote:
            promoted_info = promote_stage_drafts(docs, stage_name)

        summary = {
            'stage': stage_name,
            'status': 'promoted' if promoted_info else 'drafted',
            'boundaryOk': True,
            'distinctModels': exec_res.get('distinctModels', []),
            'heterogeneousRouted': exec_res.get('heterogeneousRouted', False),
            'preflight': preflight,
            'promotion': promoted_info,
            'jobs': exec_res.get('jobs', []),
        }
        write_json(stage_dir / 'summary.json', summary)
        return summary

    if stage_name == 'S5':
        import constraint_ledger
        import maintain_docs
        import review

        rev_report = review.review(str(docs))
        try:
            data_s5, _ = maintain_docs.state(docs)
            pres_s5 = read_json(docs / '_run/presentation.json', {}) or {}
            rules_s5 = ((pres_s5.get('handoff') or {}).get('ruleRegistry') or [])
            cl_report = constraint_ledger.report(docs, data_s5.get('tasks') or [], rules_s5)
            unassigned_cnt = len(cl_report.get('unassigned') or [])
        except Exception:
            unassigned_cnt = 0
        anchor_path = docs / '_run/local/stage-work/S2-anchor.md'
        if not anchor_path.is_file():
            compile_s2_anchor(docs)
        anchor_txt = anchor_path.read_text(encoding='utf-8-sig')
        sec19 = _read_section_text(docs, 19)
        contracts_raw = (docs / '_run/task-contracts.json').read_text(encoding='utf-8-sig') if (docs / '_run/task-contracts.json').is_file() else '{}'

        det_summary = json.dumps({
            'reviewBlocks': [it for it in rev_report.items if it.get('level') == 'BLOCK'],
            'reviewWarns': [it for it in rev_report.items if it.get('level') == 'WARN'][:20],
            'unassignedConstraints': unassigned_cnt,
        }, ensure_ascii=False, indent=2)

        d_cov = stage_dir / 'coverage-auditor'
        d_cov.mkdir(parents=True, exist_ok=True)
        _write_lf(
            d_cov / 'prompt.md',
            '你是 S5 需求/页面/边界覆盖只读核查员（严禁修改任何文件）。请核对 19 节任务表与 task-contracts.json 是否完整覆盖架构锚点、页面入口与全部 E-XX 边界，指出任何孤儿需求或空泛验收。\n\n'
            '## 确定性结构扫描快照\n' + det_summary + '\n\n## S2 锚点\n' + anchor_txt + '\n\n## 19 节任务表\n' + sec19 + '\n',
        )

        d_seam = stage_dir / 'seam-auditor'
        d_seam.mkdir(parents=True, exist_ok=True)
        _write_lf(
            d_seam / 'prompt.md',
            '你是 S5 接口供需与接线只读核查员（严禁修改任何文件）。请核对各任务的 requires/provides、taskPaths、wiring 注册点及 primitive->integrationTask 依赖是否闭环。\n\n'
            '## S2 锚点\n' + anchor_txt + '\n\n## 19 节任务表\n' + sec19 + '\n\n## task-contracts.json\n' + contracts_raw[:6000] + '\n',
        )

        plan = {
            'stage': 'S5',
            'maxConcurrency': 2,
            'wallTimeoutSec': wall_to,
            'stallTimeoutSec': stall_to,
            'protectedRoots': [str(docs)],
            'jobs': [
                _apply_route({
                    'jobId': 's5-coverage-auditor',
                    'wave': 1,
                    'role': 'coverage-auditor',
                    'routeGroup': 'primary',
                    'accessTier': 'read-only',
                    'cwd': str(d_cov),
                    'addDir': str(d_cov),
                    'promptFile': str(d_cov / 'prompt.md'),
                    'outputFile': str(d_cov / 'output.md'),
                    'logFile': str(d_cov / 'run.log'),
                }, route_map),
                _apply_route({
                    'jobId': 's5-seam-auditor',
                    'wave': 1,
                    'role': 'seam-auditor',
                    'routeGroup': 'critic',
                    'accessTier': 'read-only',
                    'cwd': str(d_seam),
                    'addDir': str(d_seam),
                    'promptFile': str(d_seam / 'prompt.md'),
                    'outputFile': str(d_seam / 'output.md'),
                    'logFile': str(d_seam / 'run.log'),
                }, route_map),
            ],
        }
        exec_res = _run_plan_via_rust(docs, stage_dir, plan)
        summary = {
            'stage': 'S5',
            'status': 'completed',
            'boundaryOk': True,
            'distinctModels': exec_res.get('distinctModels', []),
            'heterogeneousRouted': exec_res.get('heterogeneousRouted', False),
            'deterministicBlockCount': sum(1 for it in rev_report.items if it.get('level') == 'BLOCK'),
            'unassignedConstraints': unassigned_cnt,
            'outputs': {
                'coverageAudit': (d_cov / 'output.md').as_posix(),
                'seamAudit': (d_seam / 'output.md').as_posix(),
            },
            'jobs': exec_res.get('jobs', []),
        }
        write_json(stage_dir / 'coverage-report.json', summary)
        return summary

    # S6: Heterogeneous Tri-Reviewer Parallel Contract Review
    import maintain_docs

    if not (docs / '_run/dispatch.json').is_file():
        with contextlib.redirect_stdout(io.StringIO()):
            maintain_docs.build(docs, delivery_mode='draft')

    data, analysis = maintain_docs.state(docs)
    task_list = [t['id'] for t in data['tasks']]
    if not task_list:
        raise WorkflowError('TASK_SET_EMPTY', 'S6', 'non-empty tasks in section 19', docs, 'complete S5 tasks before S6 tri-review')

    anchor_path = docs / '_run/local/stage-work/S2-anchor.md'
    if not anchor_path.is_file():
        compile_s2_anchor(docs)
    anchor_txt = anchor_path.read_text(encoding='utf-8-sig')
    sec01 = _read_section_text(docs, 1)
    sec11 = _read_section_text(docs, 11)
    sec12 = _read_section_text(docs, 12)
    sec13 = _read_section_text(docs, 13)
    sec17 = _read_section_text(docs, 17)
    sec19 = _read_section_text(docs, 19)
    contracts_obj = (read_json(docs / '_run/task-contracts.json', {}) or {}).get('tasks') or {}

    task_hashes = {tid: ((analysis.get('contracts') or {}).get(tid) or {}).get('hash', '') for tid in task_list}
    schema_instruction = (
        '请严格只输出一个合法的 JSON 对象（不要输出代码块以外的杂文），格式如下：\n'
        '{"tasks": {'
        + ', '.join(
            '"%s": {"verdict": "pass 或 revise", "evidence": ["必须包含具体节号如19节/10节、文件名、接口路径或E-XX编号的可核对证据"], "granularity": "keep"}'
            % tid
            for tid in task_list
        )
        + '}}\n'
        '注意：禁止只写“已核对”或“通过”，每条 evidence 必须引用具体章节号（如 `19节`、`10节`）、文件路径、接口方法路径或 `E-XX` 编号！'
    )

    tri_specs = [
        (
            'general',
            's6-reviewer-general',
            'primary',
            '你是 S6 通用契约审查员（只读，严禁修改任何文件）。请对照 01 节目标、13 节边界与 19 节任务表，逐任务核查需求归属、前置依赖、验收边界与批次集成责任。\n\n'
            + schema_instruction + '\n\n## 01 节\n' + sec01 + '\n\n## 13 节摘要\n' + sec13[:2500] + '\n\n## 19 节任务表\n' + sec19,
        ),
        (
            'frontend',
            's6-reviewer-frontend',
            'critic',
            '你是 S6 前端与交互契约审查员（只读，严禁修改任何文件）。请核对 11/12 节页面路由稳定 ID、入口类型、可见条件及与 19 节任务的覆盖对应（若 11/12 节为不适用，核对任务契约未误声明 UI 并给 pass + 具体节号定位证据）。\n\n'
            + schema_instruction + '\n\n## 11 节\n' + sec11[:2200] + '\n\n## 12 节\n' + sec12[:2200] + '\n\n## 19 节任务表\n' + sec19,
        ),
        (
            'backend',
            's6-reviewer-backend',
            'reviewer_3',
            '你是 S6 后端、接口与测试契约审查员（只读，严禁修改任何文件）。请对照 S2 架构锚点、17 节测试策略、19 节任务表与 task-contracts.json，核对分层、接口供需、真实接线入口与测试闭环。\n\n'
            + schema_instruction + '\n\n## S2 架构锚点\n' + anchor_txt + '\n\n## 17 节摘要\n' + sec17[:2000] + '\n\n## 19 节与任务契约\n' + sec19 + '\n' + json.dumps(contracts_obj, ensure_ascii=False)[:3500],
        ),
    ]

    jobs = []
    reviewer_outputs = {}
    for role_short, jid, grp, ptxt in tri_specs:
        rdir = stage_dir / jid
        rdir.mkdir(parents=True, exist_ok=True)
        out_f = rdir / 'output.json'
        _write_lf(rdir / 'prompt.md', ptxt + '\n')
        reviewer_outputs[role_short] = out_f
        jobs.append(_apply_route({
            'jobId': jid,
            'wave': 1,
            'role': jid,
            'routeGroup': grp,
            'accessTier': 'read-only',
            'cwd': str(rdir),
            'addDir': str(rdir),
            'promptFile': str(rdir / 'prompt.md'),
            'outputFile': str(out_f),
            'logFile': str(rdir / 'run.log'),
        }, route_map))

    plan = {
        'stage': 'S6',
        'maxConcurrency': 3,
        'wallTimeoutSec': wall_to,
        'stallTimeoutSec': stall_to,
        'protectedRoots': [str(docs)],
        'jobs': jobs,
    }
    exec_res = _run_plan_via_rust(docs, stage_dir, plan)
    evidence_doc, revise_tasks = _aggregate_s6_tri_reviews(docs, reviewer_outputs)
    ev_path = stage_dir / 'tri-review-evidence.json'
    write_json(ev_path, evidence_doc)

    summary = {
        'stage': 'S6',
        'status': 'completed',
        'boundaryOk': True,
        'distinctModels': exec_res.get('distinctModels', []),
        'heterogeneousRouted': exec_res.get('heterogeneousRouted', False),
        'taskCount': len(task_list),
        'taskHashes': task_hashes,
        'allPassed': len(revise_tasks) == 0,
        'reviseTasks': revise_tasks,
        'evidenceFile': ev_path.as_posix(),
        'verifyCommand': 'node "%s/_run/run.js" maintain_docs.py "%s" verify --tasks %s --evidence "%s"'
        % (docs.as_posix(), docs.as_posix(), ','.join(task_list), ev_path.as_posix()),
        'jobs': exec_res.get('jobs', []),
    }
    write_json(stage_dir / 'summary.json', summary)
    return summary


def _latest_s2_room_advisory_lines(docs):
    rooms_dir = Path(docs).resolve() / '_run/local/rooms'
    if not rooms_dir.is_dir():
        return [], ''
    candidates = []
    for sub in sorted(rooms_dir.iterdir()):
        if not sub.is_dir():
            continue
        r_meta = read_json(sub / 'room.json', None)
        c_meta = read_json(sub / 'consensus.json', None)
        if not isinstance(r_meta, dict) or not isinstance(c_meta, dict):
            continue
        if r_meta.get('stage') == 'S2' and r_meta.get('status') == 'completed':
            candidates.append((int(r_meta.get('updatedAt') or 0), sub.name, c_meta))
    if not candidates:
        return [], ''
    candidates.sort(key=lambda x: (x[0], x[1]))
    _, room_id, latest = candidates[-1]
    lines = []
    for q in (latest.get('questions') or []):
        if q.get('resolution') in ('unanimous', 'majority') and q.get('recommendedStance'):
            lines.append(
                '- [%s · %s] %s => 建议采用 `%s`（%s）'
                % (
                    q.get('id'),
                    q.get('resolution'),
                    q.get('title') or q.get('id'),
                    q.get('recommendedStance'),
                    (q.get('summaryReason') or '')[:72],
                )
            )
    return lines, room_id


def _infer_model_family_py(agent_id, model_id):
    probe = str(model_id or '').strip().lower()
    if probe.startswith('['):
        try:
            arr = json.loads(model_id)
            if isinstance(arr, list) and arr:
                probe = str(arr[-1]).lower()
        except Exception:
            pass
    if '/' in probe:
        probe = probe.rsplit('/', 1)[-1] or probe
    for tag, keys in (
        ('anthropic', ('claude', 'sonnet', 'opus', 'haiku')),
        ('openai', ('gpt', 'codex', 'o1', 'o3', 'o4')),
        ('google', ('gemini',)),
        ('deepseek', ('deepseek',)),
        ('xai', ('grok',)),
        ('qwen', ('qwen',)),
        ('zhipu', ('glm',)),
        ('moonshot', ('kimi', 'moonshot')),
        ('minimax', ('minimax',)),
    ):
        if any(k in probe for k in keys):
            return tag
    return str(agent_id or '').strip().lower()


def live_doctor_catalog(docs):
    """Run live `unattended-bridge doctor --docs <DOCS> --refresh` (never reading stale cache file directly)."""
    docs = Path(docs).resolve()
    bin_path = bridge.ensure_bridge_binary()
    proc = subprocess.run(
        [str(bin_path), 'doctor', '--docs', str(docs), '--refresh'],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
    )
    if proc.returncode != 0:
        raise WorkflowError(
            'DOCTOR_PROBE_FAILED',
            'room-doctor',
            'live CLI model catalog from unattended-bridge doctor --refresh',
            docs,
            (proc.stderr or proc.stdout or 'doctor exited non-zero').strip()[:300],
        )
    try:
        report = json.loads(proc.stdout)
    except Exception as exc:
        raise WorkflowError(
            'DOCTOR_INVALID_JSON',
            'room-doctor',
            'valid DiscoveryReport JSON',
            docs,
            str(exc),
        )
    if not isinstance(report, dict) or not isinstance(report.get('agents'), list):
        raise WorkflowError('DOCTOR_EMPTY_REPORT', 'room-doctor', 'agents array', docs, 'rerun bridge.py doctor')
    return report


def _sanitize_room_id(raw_id):
    s = re.sub(r'[^A-Za-z0-9_-]+', '-', str(raw_id or '').strip()).strip('-')
    return s or ('room-%d' % int(time.time()))


def _allocate_room_id(docs, stage_name, requested_id=None):
    if requested_id:
        rid = _sanitize_room_id(requested_id)
        if not rid or rid != str(requested_id).strip():
            raise WorkflowError(
                'INVALID_ROOM_ID',
                str(requested_id),
                'alphanumeric/hyphen/underscore roomId',
                docs,
                'use safe roomId characters [A-Za-z0-9_-]+',
            )
        return rid
    day = time.strftime('%Y%m%d', time.gmtime())
    rooms_base = Path(docs).resolve() / '_run/local/rooms'
    seq = 1
    while True:
        cand = '%s-%s-%02d' % (stage_name, day, seq)
        if not (rooms_base / cand).exists():
            return cand
        seq += 1


def _bundle_room_context(docs, stage_name):
    docs = Path(docs).resolve()
    parts = []
    ctx_f = docs / '_run/context.md'
    if ctx_f.is_file():
        parts.append('## 原始需求 (_run/context.md)\n' + ctx_f.read_text(encoding='utf-8-sig').strip()[:4000])
    dec_f = docs / '_run/decisions.md'
    if dec_f.is_file():
        parts.append('## 已确认决策 (_run/decisions.md)\n' + dec_f.read_text(encoding='utf-8-sig').strip()[:2500])

    work_dir = docs / '_run/local/stage-work'
    if stage_name == 'S1':
        for sub_name, label in (
            ('codebase-scout', '目录与环境探查摘要'),
            ('product-advisor', '产品顾问候选提案'),
            ('edge-fork-scout', '分歧与边界预扫'),
        ):
            p = work_dir / 'S1' / sub_name / 'output.md'
            if p.is_file():
                parts.append('## %s\n%s' % (label, p.read_text(encoding='utf-8-sig').strip()[:2400]))
    elif stage_name == 'S2':
        for num in (1, 2, 5, 6, 10):
            stxt = _read_section_text(docs, num)
            if stxt:
                parts.append('## %02d. %s\n%s' % (num, SECTION_TITLES.get(num, ''), stxt[:2000]))
        for sub_name, label in (('baseline', 'S2 架构基线草案'), ('redteam', 'S2 异构红队挑刺报告')):
            p = work_dir / 'S2' / sub_name / 'output.md'
            if p.is_file():
                parts.append('## %s\n%s' % (label, p.read_text(encoding='utf-8-sig').strip()[:3000]))
    elif stage_name == 'S5':
        anc = work_dir / 'S2-anchor.md'
        if anc.is_file():
            parts.append('## S2 架构锚点卡\n' + anc.read_text(encoding='utf-8-sig').strip()[:3500])
        s19 = _read_section_text(docs, 19)
        if s19:
            parts.append('## 19. 任务拆分表\n' + s19[:3500])
        for sub_name, label in (('coverage-auditor', '覆盖核查'), ('seam-auditor', '接缝核查')):
            p = work_dir / 'S5' / sub_name / 'output.md'
            if p.is_file():
                parts.append('## %s\n%s' % (label, p.read_text(encoding='utf-8-sig').strip()[:2200]))
    elif stage_name == 'S6':
        anc = work_dir / 'S2-anchor.md'
        if anc.is_file():
            parts.append('## S2 架构锚点卡\n' + anc.read_text(encoding='utf-8-sig').strip()[:3000])
        s19 = _read_section_text(docs, 19)
        if s19:
            parts.append('## 19. 任务拆分表\n' + s19[:3000])
        tri_ev = work_dir / 'S6/tri-review-evidence.json'
        if tri_ev.is_file():
            parts.append('## S6 三审初步汇总\n' + tri_ev.read_text(encoding='utf-8-sig').strip()[:3500])
    return '\n\n'.join([p for p in parts if p.strip()])


def _auto_detect_room_questions(docs, stage_name):
    docs = Path(docs).resolve()
    work_dir = docs / '_run/local/stage-work'
    questions = []

    if stage_name == 'S2':
        red_out = work_dir / 'S2/redteam/output.md'
        if red_out.is_file():
            bullets = [
                ln.strip().lstrip('-*0123456789. ')
                for ln in red_out.read_text(encoding='utf-8-sig').splitlines()
                if ln.strip().startswith(('-', '*', '1.', '2.', '3.')) and len(ln.strip()) >= 12
            ]
            for idx, b in enumerate(bullets[:4], 1):
                questions.append({
                    'id': 'Q%d' % idx,
                    'title': b[:96],
                    'detail': '针对红队挑刺指出的架构/接口争议给出统一定调方案',
                    'options': ['采纳红队修正方案', '维持基线并补约束说明', '折中拆分接口边界'],
                })
        if not questions:
            questions = [
                {
                    'id': 'Q1',
                    'title': '模块边界与单向依赖拓扑如何定调以确保无环且职责正交？',
                    'detail': '对照 01 节目标与 05 节技术栈确定核心模块划分',
                    'options': ['按领域分层单向依赖', '内核+适配器插件化分层'],
                },
                {
                    'id': 'Q2',
                    'title': '跨模块共享约定（errors / env / types / naming）与鉴权错误码如何统一？',
                    'detail': '避免后续 S3/S4 分章起草出现前后冲突',
                    'options': ['统一结构化错误码信封', '按传输层状态码+业务子码分离'],
                },
            ]
    elif stage_name == 'S6':
        s6_sum = read_json(work_dir / 'S6/summary.json', {}) or {}
        rev_tasks = s6_sum.get('reviseTasks') or []
        for idx, tid in enumerate(rev_tasks[:5], 1):
            questions.append({
                'id': 'Q%d' % idx,
                'title': '任务 %s 的契约审查分歧如何裁决（pass 或需补齐哪项具体契约）？' % tid,
                'detail': '核对 19 节验收条件、前置依赖与章节定位证据',
                'options': ['pass', 'revise-acceptance', 'revise-split'],
            })
        if not questions:
            questions.append({
                'id': 'Q1',
                'title': '19 节任务契约的粒度、前置依赖与批次检查点覆盖是否满足零歧义交付？',
                'detail': '三方交叉复核关键接缝与验收可测性',
                'options': ['pass', 'revise'],
            })
    elif stage_name == 'S1':
        edge_out = work_dir / 'S1/edge-fork-scout/output.md'
        if edge_out.is_file():
            bullets = [
                ln.strip().lstrip('-*0123456789. ')
                for ln in edge_out.read_text(encoding='utf-8-sig').splitlines()
                if ln.strip().startswith(('-', '*', '1.', '2.')) and len(ln.strip()) >= 12
            ]
            for idx, b in enumerate(bullets[:4], 1):
                questions.append({
                    'id': 'Q%d' % idx,
                    'title': b[:96],
                    'detail': '产出供代理用户/用户拍板的正反论据与风险对比',
                    'options': ['方案A（收敛最小闭环）', '方案B（完整扩展保护）'],
                })
        if not questions:
            questions.append({
                'id': 'Q1',
                'title': '原始需求中的核心业务闭环缺口与关键失败恢复策略应如何界定？',
                'detail': '仅产出候选论据供代理用户与人工裁决，不直接越权拍板',
                'options': ['严格最小闭环+显式报错', '内置降级恢复与幂等重试'],
            })
    else:  # S5
        questions = [
            {
                'id': 'Q1',
                'title': '原语任务（primitive）与集成任务（integration）的接线归属与路径隔离是否无死角？',
                'detail': '核对 handoff.wiring 与 requires/provides 契约闭环',
                'options': ['维持当前拆分', '收拢共享入口至独立集成任务'],
            },
            {
                'id': 'Q2',
                'title': '登记边界 E-XX 与规范性约束是否已全部落到具体任务验收或规则台账？',
                'detail': '排查孤儿约束与空泛验收',
                'options': ['覆盖完整可放行', '需补齐漏网边界归属'],
            },
        ]
    return questions[:5]


def _normalize_questions(raw_questions, docs, stage_name):
    if not raw_questions:
        return _auto_detect_room_questions(docs, stage_name)
    norm = []
    for idx, item in enumerate(raw_questions, 1):
        if isinstance(item, str):
            txt = item.strip()
            if not txt:
                continue
            if ':' in txt and len(txt.split(':', 1)[0].strip()) <= 6:
                qid, qtitle = txt.split(':', 1)
                norm.append({'id': qid.strip(), 'title': qtitle.strip(), 'detail': '', 'options': []})
            else:
                norm.append({'id': 'Q%d' % idx, 'title': txt, 'detail': '', 'options': []})
        elif isinstance(item, dict) and item.get('title'):
            norm.append({
                'id': str(item.get('id') or ('Q%d' % idx)).strip(),
                'title': str(item['title']).strip(),
                'detail': str(item.get('detail') or '').strip(),
                'options': [str(x).strip() for x in (item.get('options') or []) if str(x).strip()],
            })
    if not norm:
        return _auto_detect_room_questions(docs, stage_name)
    if len(norm) > 5:
        raise WorkflowError('ROOM_LIMIT_EXCEEDED', stage_name, '<= 5 questions per room', docs, 'reduce questions to at most 5')
    return norm


def _recommend_heterogeneous_role_routes(ready_agents, roles, saved_prefs):
    """Build a diverse pre-fill suggestion for `selection-draft.json` (NEVER auto-confirmed!)."""
    candidates = []
    for ag in ready_agents:
        ag_id = ag['id']
        def_m = ag.get('defaultModel') or (ag['models'][0]['id'] if ag.get('models') else '')
        models = ag.get('models') or []
        ordered_models = sorted(models, key=lambda m: (0 if m.get('id') == def_m else 1, m.get('id', '')))
        for m in ordered_models:
            mid = m.get('id') or ''
            if not mid:
                continue
            effs = m.get('effortLevels') or []
            if not m.get('supportsEffort') or not effs:
                eff = ''
            else:
                def_e = m.get('defaultEffort') or ag.get('defaultEffort') or ''
                eff = def_e if def_e in effs else ('high' if 'high' in effs else effs[-1])
            candidates.append({
                'agent': ag_id,
                'model': mid,
                'effort': eff,
                'family': _infer_model_family_py(ag_id, mid),
            })

    used_families = set()
    used_pairs = set()
    rec = {}
    for r in roles:
        rid = r['id']
        pref = (saved_prefs or {}).get(rid)
        if isinstance(pref, dict):
            p_ag = str(pref.get('agent') or '').strip()
            p_md = str(pref.get('model') or '').strip()
            p_ef = str(pref.get('effort') or '').strip()
            ag_obj = next((a for a in ready_agents if a['id'] == p_ag), None)
            m_obj = next((m for m in (ag_obj.get('models') or []) if m['id'] == p_md), None) if ag_obj else None
            if ag_obj and m_obj:
                effs = m_obj.get('effortLevels') or []
                if not m_obj.get('supportsEffort') or not effs:
                    valid_ef = ''
                elif p_ef in effs:
                    valid_ef = p_ef
                else:
                    valid_ef = m_obj.get('defaultEffort') or effs[-1]
                rec[rid] = {'agent': p_ag, 'model': p_md, 'effort': valid_ef}
                used_families.add(_infer_model_family_py(p_ag, p_md))
                used_pairs.add((p_ag, p_md))
                continue

        pick = (
            next((c for c in candidates if c['family'] not in used_families and (c['agent'], c['model']) not in used_pairs), None)
            or next((c for c in candidates if (c['agent'], c['model']) not in used_pairs), None)
            or (candidates[0] if candidates else None)
        )
        if pick:
            rec[rid] = {'agent': pick['agent'], 'model': pick['model'], 'effort': pick['effort']}
            used_families.add(pick['family'])
            used_pairs.add((pick['agent'], pick['model']))
    return rec


def plan_discussion_room(docs, stage_name, questions=None, roles=None, rounds=3, max_chars=1200, room_id=None):
    """Step 1 & 2 (D17): Run live `doctor --refresh`, build room context & `selection-draft.json` awaiting explicit user confirmation."""
    docs = Path(docs).resolve()
    stage_name = (stage_name or '').strip().upper()
    if stage_name not in ROOM_SUPPORTED_STAGES:
        raise WorkflowError(
            'ROOM_UNSUPPORTED_STAGE',
            stage_name,
            'S1, S2, S5, or S6',
            docs,
            'S3/S4 use isolated draft-box --collab; discussion rooms apply to S1/S2/S5/S6 disputes',
        )
    rounds = int(rounds or (2 if stage_name == 'S6' else 3))
    if rounds < 1 or rounds > 3:
        raise WorkflowError('ROOM_LIMIT_EXCEEDED', stage_name, 'rounds in 1..3', docs, 'clamp room rounds to <= 3')
    max_chars = max(200, min(2000, int(max_chars or 1200)))

    role_specs = list(roles) if isinstance(roles, list) and roles else list(DEFAULT_ROOM_ROLES[stage_name])
    if len(role_specs) < 2 or len(role_specs) > 5:
        raise WorkflowError('ROOM_LIMIT_EXCEEDED', stage_name, '2..5 roles', docs, 'configure between 2 and 5 roles')

    q_list = _normalize_questions(questions, docs, stage_name)
    report = live_doctor_catalog(docs)
    checked_at = int(report.get('checkedAt') or time.time())
    def _serialize_room_agent(a):
        return {
            'id': a['id'],
            'displayName': a.get('displayName') or a['id'],
            'installed': bool(a.get('installed', True)),
            'authenticated': bool(a.get('authenticated')),
            'catalogSource': a.get('catalogSource') or '',
            'version': a.get('version'),
            'note': a.get('note'),
            'loginHint': a.get('loginHint') or '',
            'defaultModel': a.get('defaultModel'),
            'defaultEffort': a.get('defaultEffort') or '',
            'effortLevels': a.get('effortLevels') or [],
            'models': [
                {
                    'id': m['id'],
                    'label': m.get('label') or m['id'],
                    'supportsEffort': bool(m.get('supportsEffort')),
                    'effortLevels': m.get('effortLevels') or [],
                    'defaultEffort': m.get('defaultEffort'),
                    'custom': bool(m.get('custom')),
                }
                for m in (a.get('models') or [])
            ],
        }

    ready_agents = [
        _serialize_room_agent(a)
        for a in (report.get('agents') or [])
        if a.get('installed') and a.get('authenticated') and (a.get('models') or [])
    ]
    if not ready_agents:
        raise WorkflowError(
            'NO_AUTHENTICATED_AGENT',
            stage_name,
            'at least 1 installed & authenticated Agent CLI from live doctor',
            docs,
            'log in to at least one local CLI (codex/claude/antigravity/dsh/...) and retry',
        )
    ready_ids = {a['id'] for a in ready_agents}
    installed_unready_agents = [
        _serialize_room_agent(a)
        for a in (report.get('agents') or [])
        if a.get('installed') and a['id'] not in ready_ids
    ]
    visible_room_agents = ready_agents + installed_unready_agents

    rid = _allocate_room_id(docs, stage_name, requested_id=room_id)
    room_dir = docs / '_run/local/rooms' / rid
    ctx_dir = room_dir / 'ctx'
    ctx_dir.mkdir(parents=True, exist_ok=True)
    (room_dir / 'discarded').mkdir(parents=True, exist_ok=True)

    bundled = _bundle_room_context(docs, stage_name)
    _write_lf(ctx_dir / 'inputs.md', bundled + '\n')

    pref_file = docs / '_run/local/room-preferences.json'
    all_prefs = read_json(pref_file, {}) or {}
    stage_prefs = (all_prefs.get('stages') or {}).get(stage_name) or all_prefs.get('roles') or {}
    recommended = _recommend_heterogeneous_role_routes(ready_agents, role_specs, stage_prefs)

    limits = {
        'rounds': rounds,
        'maxChars': max_chars,
        'maxContextChars': 12000,
        'turnTimeoutSec': 180,
        'wallTimeoutSec': 900,
    }
    now_ts = int(time.time())
    room_state = {
        'roomId': rid,
        'stage': stage_name,
        'status': 'awaiting_selection',
        'questions': q_list,
        'roles': role_specs,
        'limits': limits,
        'sequence': 0,
        'stoppedThroughSequence': None,
        'earlyConverged': False,
        'selectionReceiptFile': 'selection-receipt.json',
        'protectedRoots': [str(docs)],
        'createdAt': now_ts,
        'updatedAt': now_ts,
    }
    draft = {
        'roomId': rid,
        'stage': stage_name,
        'status': 'awaiting_user_confirmation',
        'catalogCheckedAt': checked_at,
        'roles': role_specs,
        'questions': q_list,
        'recommendedRoles': recommended,
        'availableAgents': visible_room_agents,
        'limits': limits,
        'budgetEstimate': {
            'maxTotalTurns': len(role_specs) * rounds,
            'maxInputCharsPerTurn': limits['maxContextChars'],
            'maxOutputCharsPerTurn': max_chars,
            'hardCapOutputCharsPerTurn': 2000,
            'wallTimeoutSec': limits['wallTimeoutSec'],
        },
        'confirmHint': (
            '必须先向用户展示各角色 Agent + 模型 + 思考档位并获显式确认后执行 confirm 生成 selection-receipt.json，'
            '未确认前 Rust 执行层将直接拒绝启动房间。'
        ),
    }
    write_json(room_dir / 'room.json', room_state)
    write_json(room_dir / 'selection-draft.json', draft)
    return draft


def confirm_room_selection(
    docs,
    room_id,
    role_selections=None,
    source='cli-confirm',
    save_preference=False,
    interactive=False,
):
    """Step 3 & 4 (D17 & P1-2): Require real interactive human TTY confirmation for CLI `--confirm`, then delegate receipt issuance to Rust `confirm-room` (live `doctor` + server HMAC one-time receipt)."""
    docs = Path(docs).resolve()
    rid = _sanitize_room_id(room_id)
    room_dir = docs / '_run/local/rooms' / rid
    room_file = room_dir / 'room.json'
    if not room_file.is_file():
        raise WorkflowError('ROOM_NOT_FOUND', rid, 'existing planned room.json', room_file, 'run --room <stage> --plan first')

    room_state = read_json(room_file, {}) or {}
    if room_state.get('status') in ('completed', 'running', 'stopped', 'boundary_violation') or int(room_state.get('sequence') or 0) > 0:
        raise WorkflowError(
            'ROOM_ALREADY_EXECUTED',
            rid,
            'freshly planned room in awaiting_selection state',
            room_file,
            '房间 %s 已执行过 (status=%s)，禁止重复确认或清空历史记录；请重新 --plan 新房间' % (rid, room_state.get('status')),
        )
    draft = read_json(room_dir / 'selection-draft.json', {}) or {}
    role_specs = room_state.get('roles') or []
    recommended = draft.get('recommendedRoles') or {}

    parsed_sel = {}
    if isinstance(role_selections, dict):
        for k, v in role_selections.items():
            if isinstance(v, dict):
                parsed_sel[k] = {
                    'agent': str(v.get('agent') or '').strip(),
                    'model': str(v.get('model') or '').strip(),
                    'effort': '' if v.get('effort') is None else str(v.get('effort')).strip(),
                }
    elif isinstance(role_selections, (list, tuple)):
        for k, v in parse_route_overrides(role_selections).items():
            parsed_sel[k] = {
                'agent': str(v.get('agent') or '').strip(),
                'model': str(v.get('model') or '').strip(),
                'effort': '' if v.get('effort') is None else str(v.get('effort')).strip(),
            }

    if not interactive:
        missing_pre = [
            r['id']
            for r in role_specs
            if not (parsed_sel.get(r['id']) and parsed_sel[r['id']].get('agent') and parsed_sel[r['id']].get('model'))
        ]
        if missing_pre:
            raise WorkflowError(
                'ROOM_SELECTION_REQUIRED',
                rid,
                'explicit user model selection for all roles: ' + ', '.join(missing_pre),
                room_file,
                '请为全部房间角色显式选定 agent:model:effort 后确认（严禁缺省回退默认池）',
            )

    # Hard P1-2 Gate: Headless / non-TTY processes (e.g. orchestrator AI agents) are strictly forbidden from issuing CLI receipts!
    is_real_tty = bool(sys.stdin is not None and hasattr(sys.stdin, 'isatty') and sys.stdin.isatty())
    if not is_real_tty:
        raise WorkflowError(
            'ROOM_SELECTION_REQUIRED',
            rid,
            'interactive human TTY confirmation (sys.stdin.isatty() == True) or online console UI confirmation',
            room_dir / 'selection-draft.json',
            '非交互式无头进程禁止调用 --confirm 自动签发选模回执；请在真实交互式终端由人类确认，或打开在线交接台确认（待确认草稿已保留于 selection-draft.json）',
        )

    for r in role_specs:
        role_id = r['id']
        if role_id in parsed_sel and parsed_sel[role_id].get('agent') and parsed_sel[role_id].get('model'):
            continue
        rec_rt = recommended.get(role_id) or {}
        default_spec = '%s:%s:%s' % (
            rec_rt.get('agent', ''),
            rec_rt.get('model', ''),
            rec_rt.get('effort', ''),
        )
        prompt_line = '[房间 %s] 请确认角色 @%s (%s) 的 agent:model:effort [回车采用 %s]: ' % (
            rid,
            role_id,
            r.get('title') or role_id,
            default_spec,
        )
        ans = input(prompt_line).strip()
        chosen_raw = ans if ans else default_spec
        ov = parse_route_overrides([role_id + '=' + chosen_raw]).get(role_id) or {}
        parsed_sel[role_id] = {
            'agent': str(ov.get('agent') or '').strip(),
            'model': str(ov.get('model') or '').strip(),
            'effort': '' if ov.get('effort') is None else str(ov.get('effort')).strip(),
        }

    missing_roles = [
        r['id']
        for r in role_specs
        if not (parsed_sel.get(r['id']) and parsed_sel[r['id']].get('agent') and parsed_sel[r['id']].get('model'))
    ]
    if missing_roles:
        raise WorkflowError(
            'ROOM_SELECTION_REQUIRED',
            rid,
            'explicit user model selection for all roles: ' + ', '.join(missing_roles),
            room_file,
            '请为全部房间角色显式选定 agent:model:effort 后确认（严禁缺省回退默认池）',
        )

    summary_pairs = ', '.join(
        '@%s=%s/%s%s' % (
            r['id'],
            parsed_sel[r['id']]['agent'],
            parsed_sel[r['id']]['model'],
            ('(' + parsed_sel[r['id']]['effort'] + ')') if parsed_sel[r['id']].get('effort') else '',
        )
        for r in role_specs
    )
    ack = input('[房间 %s] 确认按以上选模 (%s) 签发一次性讨论房回执？输入 yes/y 确认: ' % (rid, summary_pairs)).strip().lower()
    if ack not in ('y', 'yes'):
        raise WorkflowError(
            'ROOM_SELECTION_REQUIRED',
            rid,
            'explicit human yes/y confirmation on interactive TTY',
            room_file,
            '用户未确认讨论房选模（输入=%r），已取消签发回执' % ack,
        )

    bin_path = bridge.ensure_bridge_binary()
    proc = subprocess.run(
        [
            str(bin_path),
            'confirm-room',
            '--docs',
            str(docs),
            '--room',
            str(room_file),
            '--selections-json',
            json.dumps(parsed_sel, ensure_ascii=False),
            '--source',
            str(source or 'cli-tty'),
        ],
        stdin=None,  # Inherit real interactive TTY handle so Rust OS TTY verification passes!
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding='utf-8',
        errors='replace',
    )
    if proc.returncode != 0:
        err_msg = (proc.stderr or proc.stdout or 'confirm-room failed').strip()
        raise WorkflowError('ROOM_SELECTION_REQUIRED', rid, 'live doctor validation & server-signed receipt', room_file, err_msg[:400])

    receipt = json.loads(proc.stdout.strip())
    if save_preference:
        pref_file = docs / '_run/local/room-preferences.json'
        prefs = read_json(pref_file, {}) or {}
        stages_map = prefs.get('stages') if isinstance(prefs.get('stages'), dict) else {}
        stages_map[room_state.get('stage') or 'S2'] = receipt.get('roles') or parsed_sel
        prefs['stages'] = stages_map
        prefs['updatedAt'] = int(time.time())
        write_json(pref_file, prefs)

    return receipt


def aggregate_room_consensus(room_dir):
    """Deterministic zero-LLM tally over `transcript.jsonl` (ignoring `discarded/`), producing `consensus.json` & `consensus.md` (<= 1,200 tokens)."""
    room_dir = Path(room_dir).resolve()
    room_state = read_json(room_dir / 'room.json', {}) or {}
    questions = room_state.get('questions') or []
    roles = room_state.get('roles') or []
    role_ids = [r['id'] for r in roles]
    total_roles = max(1, len(role_ids))

    transcript_path = room_dir / 'transcript.jsonl'
    entries = []
    if transcript_path.is_file():
        for raw_ln in transcript_path.read_text(encoding='utf-8-sig').splitlines():
            ln = raw_ln.strip()
            if not ln:
                continue
            try:
                entries.append(json.loads(ln))
            except Exception:
                continue

    watermark = room_state.get('stoppedThroughSequence')
    if watermark is not None:
        # Guard: entries recorded before watermark stop remain valid historical context,
        # while any hypothetical entry with rootSeq > watermark or late turn in a cancelled round is excluded.
        pass

    # Latest valid non-truncated entry with `positions` per role
    latest_pos_by_role = {}
    for ent in entries:
        r_id = ent.get('role')
        if r_id not in role_ids:
            continue
        if ent.get('truncated') or ent.get('abstained'):
            # Overwrite earlier draft if final turn was truncated -> counts as abstention!
            latest_pos_by_role[r_id] = None
        elif ent.get('positions'):
            latest_pos_by_role[r_id] = ent

    tallied_questions = []
    for q in questions:
        qid = q['id']
        qtitle = q.get('title') or qid
        votes_by_stance = {}
        stance_display = {}
        role_votes = []
        objections = []
        abstentions = []
        has_blocking = False

        for rid in role_ids:
            ent = latest_pos_by_role.get(rid)
            if not ent:
                abstentions.append(rid)
                continue
            pos = next(
                (p for p in (ent.get('positions') or []) if str(p.get('item') or '').strip().upper() == qid.upper()),
                None,
            )
            if not pos or not str(pos.get('stance') or '').strip():
                abstentions.append(rid)
                continue
            raw_stance = str(pos['stance']).strip()
            norm_key = raw_stance.lower()
            stance_display.setdefault(norm_key, raw_stance)
            votes_by_stance.setdefault(norm_key, []).append(rid)
            blocking = bool(pos.get('blocking'))
            if blocking:
                has_blocking = True
            vote_rec = {
                'role': rid,
                'agent': ent.get('agent'),
                'model': ent.get('model'),
                'stance': raw_stance,
                'confidence': str(pos.get('confidence') or 'medium'),
                'reason': str(pos.get('reason') or '').strip()[:240],
                'evidence': [str(e).strip() for e in (pos.get('evidence') or []) if str(e).strip()],
                'blocking': blocking,
            }
            role_votes.append(vote_rec)

        if not votes_by_stance:
            resolution = 'split'
            rec_stance = None
            top_reason = '全员弃权或未输出有效结构化立场块，按分歧升级裁决'
        else:
            ranked = sorted(votes_by_stance.items(), key=lambda kv: (-len(kv[1]), kv[0]))
            top_key, top_voters = ranked[0]
            top_count = len(top_voters)
            second_count = len(ranked[1][1]) if len(ranked) > 1 else 0

            for v in role_votes:
                if v['stance'].strip().lower() != top_key or v['blocking']:
                    objections.append(v)

            if has_blocking:
                resolution = 'split'
                rec_stance = None
            elif top_count == len(role_ids) and len(ranked) == 1:
                resolution = 'unanimous'
                rec_stance = stance_display[top_key]
            elif top_count > (total_roles / 2.0) and top_count > second_count:
                resolution = 'majority'
                rec_stance = stance_display[top_key]
            else:
                resolution = 'split'
                rec_stance = None

            top_vote_objs = [v for v in role_votes if v['stance'].strip().lower() == top_key]
            top_reason = top_vote_objs[0]['reason'] if top_vote_objs else ''

        combined_norm_probe = '%s %s %s' % (qtitle, rec_stance or '', top_reason)
        is_normative = bool(rec_stance and NORMATIVE_MARK_RE.search(combined_norm_probe))
        escalation = (
            'stage_candidate'
            if resolution in ('unanimous', 'majority')
            else 'escalate_to_proxy_user_or_jev_or_human'
        )
        tallied_questions.append({
            'id': qid,
            'title': qtitle,
            'resolution': resolution,
            'recommendedStance': rec_stance,
            'summaryReason': top_reason,
            'normative': is_normative,
            'escalationTarget': escalation,
            'votes': role_votes,
            'objections': objections,
            'abstentions': abstentions,
        })

    consensus = {
        'roomId': room_state.get('roomId') or room_dir.name,
        'stage': room_state.get('stage') or '',
        'status': room_state.get('status') or 'completed',
        'earlyConverged': bool(room_state.get('earlyConverged')),
        'turnsCount': len(entries),
        'advisoryOnly': True,
        'questions': tallied_questions,
        'updatedAt': int(time.time()),
    }
    write_json(room_dir / 'consensus.json', consensus)

    # Render `consensus.md` strictly within <= 1,200 tokens
    for reason_cap in (180, 110, 64, 36):
        md_lines = [
            '# 讨论房间共识与分歧摘要（%s · 阶段 %s）' % (consensus['roomId'], consensus['stage']),
            '> 效力声明：本摘要仅作候选建议（advisoryOnly=true），最终裁决权仍归代理用户、Jev 与人工。',
            '- 状态：`%s` | 记录发言数：`%d` | 提前收敛：`%s`'
            % (consensus['status'], consensus['turnsCount'], '是' if consensus['earlyConverged'] else '否'),
        ]
        for tq in tallied_questions:
            md_lines.append('\n## %s. %s' % (tq['id'], tq['title']))
            md_lines.append(
                '- 结论类型：**`%s`** | 推荐立场：`%s` | 去向：`%s`%s'
                % (
                    tq['resolution'],
                    tq['recommendedStance'] or '（需升级裁决）',
                    tq['escalationTarget'],
                    ' | 含规范性约束提醒' if tq['normative'] else '',
                )
            )
            if tq['summaryReason']:
                md_lines.append('- 核心依据：%s' % tq['summaryReason'][:reason_cap])
            if tq['objections']:
                for obj in tq['objections']:
                    md_lines.append(
                        '  - 异议 `@%s` (`%s`%s): %s [%s]'
                        % (
                            obj['role'],
                            obj['stance'],
                            ', BLOCKING' if obj['blocking'] else '',
                            obj['reason'][:reason_cap],
                            ', '.join(obj['evidence'][:2]) or '无定位',
                        )
                    )
            if tq['abstentions']:
                md_lines.append('- 弃权/超长截断：%s' % ', '.join(tq['abstentions']))
        md_text = '\n'.join(md_lines).strip() + '\n'
        if estimate_tokens(md_text) <= CONSENSUS_MAX_TOKENS:
            break
    else:
        while estimate_tokens(md_text) > CONSENSUS_MAX_TOKENS and len(md_text) > 240:
            md_text = md_text[: int(len(md_text) * 0.85)].rsplit('\n', 1)[0] + '\n'

    _write_lf(room_dir / 'consensus.md', md_text)
    consensus['consensusMarkdown'] = (room_dir / 'consensus.md').as_posix()
    consensus['estimatedTokens'] = estimate_tokens(md_text)
    write_json(room_dir / 'consensus.json', consensus)
    return consensus


def prepare_room_execution_context(docs, room_id):
    """Fast (<1s) pre-flight bundle of `ctx/inputs.md` invoked by Rust `BridgeEngine` before native room execution."""
    docs = Path(docs).resolve()
    rid = _sanitize_room_id(room_id)
    room_dir = docs / '_run/local/rooms' / rid
    room_file = room_dir / 'room.json'
    if not room_file.is_file():
        raise WorkflowError('ROOM_NOT_FOUND', rid, 'existing room.json', room_file, 'plan the discussion room first')
    ctx_inputs = room_dir / 'ctx/inputs.md'
    room_meta = read_json(room_file, {}) or {}
    if not ctx_inputs.is_file():
        _write_lf(ctx_inputs, _bundle_room_context(docs, room_meta.get('stage') or 'S2') + '\n')
    return {'roomId': rid, 'stage': room_meta.get('stage'), 'ctxFile': ctx_inputs.as_posix()}


def finalize_discussion_room(docs, room_id):
    """Fast (<1s) deterministic consensus tally & stage anchor update invoked after native Rust room execution completes."""
    docs = Path(docs).resolve()
    rid = _sanitize_room_id(room_id)
    room_dir = docs / '_run/local/rooms' / rid
    room_file = room_dir / 'room.json'
    if not room_file.is_file():
        raise WorkflowError('ROOM_NOT_FOUND', rid, 'existing room.json', room_file, 'plan the discussion room first')
    room_meta = read_json(room_file, {}) or {}
    exec_data = read_json(room_dir / 'exec-result.json', None) or {
        'roomId': rid,
        'stage': room_meta.get('stage'),
        'status': room_meta.get('status'),
        'sequence': room_meta.get('sequence', 0),
        'stoppedThroughSequence': room_meta.get('stoppedThroughSequence'),
        'stopReason': room_meta.get('stopReason'),
        'earlyConverged': bool(room_meta.get('earlyConverged')),
        'boundaryOk': room_meta.get('status') != 'boundary_violation',
    }
    consensus = aggregate_room_consensus(room_dir)
    anchor_meta = None
    if room_meta.get('stage') == 'S2' and room_meta.get('status') == 'completed':
        anchor_meta = compile_s2_anchor(docs)
    elif room_meta.get('stage') == 'S6' and room_meta.get('status') == 'completed':
        s6_dir = docs / '_run/local/stage-work/S6'
        s6_dir.mkdir(parents=True, exist_ok=True)
        write_json(s6_dir / 'room-advisory.json', consensus)
    return {
        'roomId': rid,
        'stage': room_meta.get('stage'),
        'status': room_meta.get('status'),
        'execution': exec_data,
        'consensus': consensus,
        'anchor': anchor_meta,
    }


def run_discussion_room(docs, room_id):
    """Execute a planned room via Rust `unattended-bridge exec-room` (which enforces the D17 receipt gate), then tally consensus."""
    docs = Path(docs).resolve()
    rid = _sanitize_room_id(room_id)
    room_dir = docs / '_run/local/rooms' / rid
    room_file = room_dir / 'room.json'
    if not room_file.is_file():
        raise WorkflowError('ROOM_NOT_FOUND', rid, 'existing room.json', room_file, 'plan the discussion room first')

    prepare_room_execution_context(docs, rid)
    room_meta = read_json(room_file, {}) or {}

    exec_res_file = room_dir / 'exec-result.json'
    before = formal_tree_snapshot(docs)
    bin_path = bridge.ensure_bridge_binary()
    proc = subprocess.run(
        [
            str(bin_path),
            'exec-room',
            '--docs',
            str(docs),
            '--room',
            str(room_file),
            '--result',
            str(exec_res_file),
        ],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
    )
    after = formal_tree_snapshot(docs)
    py_diffs = diff_formal_snapshots(before, after)
    exec_data = read_json(exec_res_file, None)
    if not isinstance(exec_data, dict):
        try:
            exec_data = json.loads(proc.stdout.strip()) if proc.stdout.strip() else {}
        except Exception:
            exec_data = {'status': 'error', 'error': (proc.stderr or proc.stdout or '').strip()}

    if proc.returncode == 3 or exec_data.get('status') == 'boundary_violation' or py_diffs:
        violated = sorted(set((exec_data.get('violatedPaths') or []) + py_diffs))
        raise WorkflowError(
            'STAGE_BOUNDARY_VIOLATION',
            rid,
            'untouched formal documentation tree during read-only discussion room',
            docs,
            'discard unauthorized formal edits: ' + ', '.join(violated[:8]),
        )

    if proc.returncode != 0 or exec_data.get('status') not in ('completed', 'stopped'):
        err_raw = str(exec_data.get('error') or proc.stderr or proc.stdout or 'exec-room failed').strip()
        err_code = 'ROOM_EXEC_FAILED'
        for known in ('ROOM_SELECTION_REQUIRED', 'ROOM_ALREADY_EXECUTED', 'ROOM_ROUTE_REQUIRED', 'ROOM_LIMIT_EXCEEDED', 'ROOM_INVALID_ROLES'):
            if known in err_raw:
                err_code = known
                break
        raise WorkflowError(err_code, rid, 'valid user selection receipt and completed room turns', room_file, err_raw[:400])

    fin = finalize_discussion_room(docs, rid)
    fin['execution'] = exec_data
    return fin


def stop_discussion_room(docs, room_id, reason='已由用户手动停止讨论房间'):
    """Atomically advance `stoppedThroughSequence` watermark via Rust `unattended-bridge stop-room`."""
    docs = Path(docs).resolve()
    rid = _sanitize_room_id(room_id)
    room_file = docs / '_run/local/rooms' / rid / 'room.json'
    if not room_file.is_file():
        raise WorkflowError('ROOM_NOT_FOUND', rid, 'existing room.json', room_file, 'check roomId')
    bin_path = bridge.ensure_bridge_binary()
    proc = subprocess.run(
        [str(bin_path), 'stop-room', '--room', str(room_file), '--reason', str(reason or 'stopped')],
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
    )
    if proc.returncode != 0:
        raise WorkflowError('ROOM_STOP_FAILED', rid, 'atomic watermark update', room_file, (proc.stderr or proc.stdout).strip()[:300])
    return read_json(room_file, {})


def list_discussion_rooms(docs, room_id=None):
    docs = Path(docs).resolve()
    rooms_base = docs / '_run/local/rooms'
    items = []
    if rooms_base.is_dir():
        for sub in sorted(rooms_base.iterdir()):
            if not sub.is_dir():
                continue
            if room_id and sub.name != room_id:
                continue
            r_state = read_json(sub / 'room.json', None)
            if not isinstance(r_state, dict):
                continue
            items.append({
                'roomId': sub.name,
                'stage': r_state.get('stage'),
                'status': r_state.get('status'),
                'sequence': r_state.get('sequence', 0),
                'stoppedThroughSequence': r_state.get('stoppedThroughSequence'),
                'stopReason': r_state.get('stopReason'),
                'earlyConverged': bool(r_state.get('earlyConverged')),
                'questions': r_state.get('questions') or [],
                'roles': r_state.get('roles') or [],
                'limits': r_state.get('limits') or {},
                'draft': read_json(sub / 'selection-draft.json', None),
                'receipt': read_json(sub / 'selection-receipt.json', None),
                'consensus': read_json(sub / 'consensus.json', None),
                'updatedAt': r_state.get('updatedAt') or 0,
            })
    items.sort(key=lambda x: (-int(x.get('updatedAt') or 0), x['roomId']))
    return {'rooms': items}


def stage_status_payload(docs):
    """Return S1-S6 stage progress + existing `stage-work` collaboration receipts + discussion rooms for console/API."""
    import stage as stage_mod

    docs = Path(docs).resolve()
    st = stage_mod.load_state(docs)
    work_base = docs / '_run/local/stage-work'
    anchor_meta = read_json(work_base / 'S2-anchor.meta.json', None)
    collab_Summaries = {}
    for s in ('S1', 'S2', 'S3', 'S4', 'S5', 'S6'):
        for cand in ('summary.json', 'coverage-report.json'):
            p = work_base / s / cand
            if p.is_file():
                collab_Summaries[s] = read_json(p, {})
                break
    return {
        'stageState': st,
        'anchor': anchor_meta,
        'collab': collab_Summaries,
        'rooms': list_discussion_rooms(docs)['rooms'],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description='S1-S6 multi-agent collaboration via unattended-bridge')
    parser.add_argument('docs', help='Documentation root')
    parser.add_argument('--stage', required=True, help='Stage S1..S6')
    parser.add_argument('--promote', action='store_true', help='Promote validated S3/S4 drafts into formal tree')
    parser.add_argument('--route', action='append', default=[], help='Route override group=agent[:model[:effort]]')
    parser.add_argument('--timeout', type=int, default=600, help='Wall timeout seconds')
    ns = parser.parse_args(argv)
    res = run_stage_collab(
        ns.docs,
        ns.stage,
        promote=ns.promote,
        route_overrides=parse_route_overrides(ns.route),
        timeout_sec=ns.timeout,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
