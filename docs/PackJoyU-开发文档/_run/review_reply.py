#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Sanitize, parse and compose review-reply digests without mutating code-reviews schema."""
import json
import re
from pathlib import Path

import handoff_contract as hc
import read_context

MAX_FENCES_CHARS = 6000
MAX_TAIL_CHARS = 4000
MAX_DIGEST_CHARS = 12000
MAX_REWORK_PROMPT_CHARS = 64000
MAX_ITEMS = 20
MAX_ITEM_CHARS = 300
MAX_EVIDENCE = 8

ANSI_RE = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')
CTRL_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
SECRET_RULES = (
    (re.compile(r'sk-[A-Za-z0-9_-]{16,}'), '[REDACTED]'),
    (re.compile(r'ghp_[A-Za-z0-9]{20,}'), '[REDACTED]'),
    (re.compile(r'github_pat_[A-Za-z0-9_]{20,}'), '[REDACTED]'),
    (re.compile(r'xox[baprs]-[A-Za-z0-9-]{10,}'), '[REDACTED]'),
    (re.compile(r'AKIA[0-9A-Z]{16}'), '[REDACTED]'),
    (re.compile(r'(?i)(bearer\s+)[A-Za-z0-9._~+/-]{16,}'), r'\1[REDACTED]'),
    (re.compile(r'(?i)((?:api[_-]?key|token|secret|password)\s*[=:]\s*)\S{8,}'), r'\1[REDACTED]'),
)
FENCE_OPEN_RE = re.compile(r'^\s*(`{3,}|~{3,})\s*(.*)$')
ITEM_RE = re.compile(r'^\s*(?:\d{1,2}[.)、]|REWORK[-\s]?\d+[:：])\s*(.+)')
REWORK_HEADING_RE = re.compile(r'^\s*(?:#+\s*)?(?:REWORK|返工(?:清单|条目|意见)?)(?:[:：\s]|$)', re.I)
REWORK_PROMPT_HEADING_RE = re.compile(
    r'^\s*(?:#{1,6}\s*|\*{2})?(?:返工提示词|返工执行指令|返工指令|直接返工提示词|REWORK[\s_-]*PROMPT)(?:\*{2})?(?:\s*[:：].*|\s*)$',
    re.I,
)
REVIEW_CLOSING_HEADING_RE = re.compile(
    r'^\s*(?:#{1,6}\s+|\*{2})(?:CHECKS|SKILLS|CONTEXT|DECISION|NEXT|FINDINGS|AUDIT|NOTES|NON[\s_-]*BLOCKING(?:\s+SUGGESTIONS|\s+NOTES)?|完成证据|非阻断(?:建议|意见|项|备注)?|改进建议|可选建议|备注|补充说明)(?:\*{2})?(?:[:：\s\u3000]|$)',
    re.I,
)
SUB_ITEM_HEADING_RE = re.compile(
    r'^\s*#{1,6}\s+(?:\d{1,2}[.)、:：\s]|REWORK[-\s]?\d+\b|R\d+\b|返工项\s*\d+|问题\s*\d+)',
    re.I,
)
VERDICT_FENCE_RE = re.compile(r'(?ms)^[ \t]*(`{3,}|~{3,})[ \t]*review-verdict[ \t]*\r?\n(.*?)^[ \t]*\1[ \t]*$')
MAX_VERDICT_BLOCK = 16384
HEAD_RE = re.compile(r'^[0-9a-f]{12,40}$')
VERDICT_RE = re.compile(r'(?i)(?<![A-Za-z0-9_])(?:VERDICT|结论|CODE_REVIEW)\s*[:：]\s*(pass|rework|doc-issue)\b')


def _clip(text, limit):
    s = re.sub(r'\s+', ' ', str(text or '')).strip()
    if len(s) <= limit:
        return s
    return s[: max(1, limit - 1)].rstrip() + '…'


def sanitize(text):
    """Strip ANSI escapes/control chars and redact common secret tokens."""
    s = str(text or '').replace('\r\n', '\n').replace('\r', '\n')
    s = ANSI_RE.sub('', s)
    s = CTRL_RE.sub('', s)
    redactions = 0
    for pattern, repl in SECRET_RULES:
        s, count = pattern.subn(repl, s)
        redactions += count
    return s, redactions


def extract_rework_fences(text):
    """Extract inner bodies of all ```rework / ~~~rework fenced blocks without cutting nested code snippets."""
    blocks = []
    lines = str(text or '').splitlines()
    fence_char = None
    fence_len = 0
    in_rework = False
    nested_depth = 0
    buf = []

    for line in lines:
        m = FENCE_OPEN_RE.match(line)
        if not fence_char:
            if m:
                mark, info = m.group(1), m.group(2).strip().lower()
                fence_char = mark[0]
                fence_len = len(mark)
                first_word = info.split()[0] if info else ''
                in_rework = (first_word == 'rework')
                nested_depth = 0
                buf = []
            continue
        stripped = line.lstrip()
        if stripped.startswith(fence_char * fence_len):
            rest = stripped[fence_len:].strip()
            is_closing = (not rest) or all(ch == fence_char for ch in stripped.strip())
            if is_closing:
                if in_rework and nested_depth > 0:
                    nested_depth -= 1
                    buf.append(line)
                    continue
                if in_rework:
                    body = '\n'.join(buf).strip()
                    if body:
                        blocks.append(body)
                fence_char = None
                fence_len = 0
                in_rework = False
                nested_depth = 0
                buf = []
                continue
            if in_rework:
                nested_depth += 1
        if in_rework:
            buf.append(line)
    return blocks


def _unwrap_single_outer_fence(body):
    """If `body` is wrapped as a single outer markdown/text/rework fence, unwrap that outer shell only."""
    lines = str(body or '').strip().splitlines()
    if len(lines) < 3:
        return str(body or '').strip()
    m_open = FENCE_OPEN_RE.match(lines[0])
    if not m_open:
        return str(body or '').strip()
    mark, info = m_open.group(1), m_open.group(2).strip().lower()
    lang = info.split()[0] if info else ''
    if lang not in ('', 'rework', 'markdown', 'md', 'text', 'txt', 'prompt'):
        return str(body or '').strip()
    f_ch, f_len = mark[0], len(mark)
    last_s = lines[-1].strip()
    if not (last_s.startswith(f_ch * f_len) and all(ch == f_ch for ch in last_s)):
        return str(body or '').strip()
    depth = 0
    for mid in lines[1:-1]:
        s = mid.lstrip()
        if s.startswith(f_ch * f_len):
            rest = s[f_len:].strip()
            if not rest or all(ch == f_ch for ch in s.strip()):
                if depth == 0:
                    return str(body or '').strip()
                depth -= 1
            else:
                depth += 1
    if depth != 0:
        return str(body or '').strip()
    return '\n'.join(lines[1:-1]).strip()


def _extract_heading_section(lines, heading_re):
    """Extract the last top-level section matching `heading_re` up to the next closing review heading,
    tracking markdown code fences so inner `#` comments or commands are never mistaken for headings."""
    starts = []
    fence_char = None
    fence_len = 0
    for idx, line in enumerate(lines):
        m = FENCE_OPEN_RE.match(line)
        if not fence_char:
            if m:
                fence_char = m.group(1)[0]
                fence_len = len(m.group(1))
                continue
            if heading_re.match(line):
                starts.append(idx)
        else:
            s = line.lstrip()
            if s.startswith(fence_char * fence_len):
                rest = s[fence_len:].strip()
                if not rest or all(ch == fence_char for ch in s.strip()):
                    fence_char = None
                    fence_len = 0
    if not starts:
        return ''
    start_idx = starts[-1]
    start_line = lines[start_idx]
    hm_start = re.match(r'^\s*(#{1,6})\s+', start_line)
    start_level = len(hm_start.group(1)) if hm_start else 3
    inline_m = re.match(r'^[^:：]+[:：]\s*(.+)$', start_line.strip())
    buf = []
    if inline_m and not start_line.lstrip().startswith('#'):
        first_inline = inline_m.group(1).strip()
        if first_inline:
            buf.append(first_inline)
    fence_char = None
    fence_len = 0
    for line in lines[start_idx + 1:]:
        m = FENCE_OPEN_RE.match(line)
        if not fence_char:
            if REVIEW_CLOSING_HEADING_RE.match(line):
                break
            hm_cur = re.match(r'^\s*(#{1,6})\s+\S', line)
            if hm_cur:
                cur_level = len(hm_cur.group(1))
                if cur_level <= start_level and not heading_re.match(line) and not SUB_ITEM_HEADING_RE.match(line):
                    break
            if m:
                fence_char = m.group(1)[0]
                fence_len = len(m.group(1))
            buf.append(line)
        else:
            buf.append(line)
            s = line.lstrip()
            if s.startswith(fence_char * fence_len):
                rest = s[fence_len:].strip()
                if not rest or all(ch == fence_char for ch in s.strip()):
                    fence_char = None
                    fence_len = 0
    raw_body = '\n'.join(buf).strip()
    return _unwrap_single_outer_fence(raw_body) if raw_body else ''


def extract_rework_prompt(text):
    """Extract the full verbatim rework prompt produced at the bottom of a reviewer reply.

    Preserves file paths, line numbers, code snippets, reproduction steps, and verification commands
    without `clipText` or `MAX_FENCES_CHARS` truncation.
    """
    clean, _ = sanitize(text)
    if not clean.strip():
        return ''
    lines = clean.splitlines()
    explicit_sec = _extract_heading_section(lines, REWORK_PROMPT_HEADING_RE)
    fence_blocks = []
    for blk in extract_rework_fences(clean):
        b_trim = blk.strip()
        if b_trim and b_trim not in fence_blocks:
            fence_blocks.append(b_trim)
    joined_fences = '\n\n'.join(fence_blocks).strip()

    chosen = ''
    if explicit_sec:
        chosen = explicit_sec
        for blk in fence_blocks:
            if blk not in chosen:
                chosen = chosen + '\n\n' + blk
    elif joined_fences:
        chosen = joined_fences
    else:
        fallback_sec = _extract_heading_section(lines, REWORK_HEADING_RE)
        if fallback_sec:
            chosen = fallback_sec

    chosen = chosen.strip()
    if len(chosen) > MAX_REWORK_PROMPT_CHARS:
        chosen = chosen[:MAX_REWORK_PROMPT_CHARS].rstrip()
    return chosen


def _collect_items(lines, out):
    for line in lines:
        m = ITEM_RE.match(line)
        if not m:
            continue
        item = _clip(m.group(1), MAX_ITEM_CHARS)
        if item and item not in out:
            out.append(item)
            if len(out) >= MAX_ITEMS:
                break


def _tail_rework_section_lines(text):
    tail_lines = str(text or '').splitlines()[-160:]
    found = []
    capturing = False
    for line in tail_lines:
        if REWORK_HEADING_RE.match(line):
            capturing = True
            continue
        if capturing and re.match(r'^\s*#{1,6}\s+\S', line):
            capturing = False
        if capturing:
            found.append(line)
    return found


def parse_items(block_or_text):
    """Parse numbered rework items from rework fences first, then tail REWORK heading."""
    s = str(block_or_text or '')
    items = []
    fences = extract_rework_fences(s)
    if fences:
        for blk in fences:
            _collect_items(blk.splitlines(), items)
            if len(items) >= MAX_ITEMS:
                break
    if not items:
        _collect_items(_tail_rework_section_lines(s), items)
    return items[:MAX_ITEMS]


def _verdict_block(body):
    """One review-verdict fence body as a checked dict, or `{'ok': False, 'reason': CODE}`."""
    if len(body) > MAX_VERDICT_BLOCK:
        return {'ok': False, 'reason': 'VERDICT_BLOCK_TOO_LARGE'}
    try:
        data = json.loads(body)
    except ValueError:
        return {'ok': False, 'reason': 'VERDICT_BLOCK_NOT_JSON'}
    if not isinstance(data, dict):
        return {'ok': False, 'reason': 'VERDICT_BLOCK_NOT_OBJECT'}
    verdict = str(data.get('verdict') or '').strip().lower()
    if verdict not in ('pass', 'rework'):
        return {'ok': False, 'reason': 'VERDICT_BLOCK_VERDICT_INVALID'}
    head = str(data.get('head') or '').strip().lower()
    if not HEAD_RE.match(head):
        return {'ok': False, 'reason': 'VERDICT_BLOCK_HEAD_INVALID'}
    checks = []
    for item in data.get('checks') or []:
        code = item.get('exit') if isinstance(item, dict) else None
        cmd = str(item.get('cmd') or '').strip() if isinstance(item, dict) else ''
        if not cmd or isinstance(code, bool) or not isinstance(code, int):
            return {'ok': False, 'reason': 'VERDICT_BLOCK_CHECK_INVALID'}
        checks.append({'cmd': _clip(cmd, MAX_ITEM_CHARS), 'exit': code})
    lists = {}
    for key in ('evidence', 'reworkItems'):
        raw = data.get(key) or []
        if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
            return {'ok': False, 'reason': 'VERDICT_BLOCK_%s_INVALID' % key.upper()}
        lists[key] = [_clip(x.strip(), MAX_ITEM_CHARS) for x in raw if x.strip()][:MAX_ITEMS]
    return {'ok': True, 'verdict': verdict, 'head': head, 'summary': _clip(str(data.get('summary') or '').strip(), 600),
            'checks': checks[:MAX_ITEMS], 'evidence': lists['evidence'], 'reworkItems': lists['reworkItems']}


def extract_verdict_block(text):
    """The structured review-verdict block of a reply: `{'present': False}` without one; otherwise the last block, checked.
    Several blocks must agree on the verdict."""
    matches = list(VERDICT_FENCE_RE.finditer(text or ''))
    if not matches:
        return {'present': False}
    blocks = [_verdict_block(m.group(2)) for m in matches]
    last = dict(blocks[-1], present=True, count=len(blocks))
    if last['ok'] and any(not b['ok'] or b['verdict'] != last['verdict'] for b in blocks[:-1]):
        return {'present': True, 'ok': False, 'reason': 'VERDICT_BLOCK_CONFLICT', 'count': len(blocks)}
    return last


def detect_verdicts(text):
    """Detect explicit text verdict declarations such as `VERDICT: pass`."""
    return {m.lower() for m in VERDICT_RE.findall(str(text or ''))}


def _truncate_middle(text, limit):
    if len(text) <= limit:
        return text, False
    marker = '\n…（中间已截断）…\n'
    budget = limit - len(marker)
    if budget <= 40:
        return text[-limit:], True
    head_len = max(20, budget // 3)
    tail_len = budget - head_len
    return text[:head_len].rstrip() + marker + text[-tail_len:].lstrip(), True


def parse_reply(raw):
    """Parse and sanitize raw assistant reply into structured rework/verdict signals."""
    full, redactions = sanitize(raw)
    verdict_block = extract_verdict_block(full)
    clean = VERDICT_FENCE_RE.sub('', full)
    fence_blocks = extract_rework_fences(clean)
    joined_fences = '\n\n'.join(fence_blocks).strip()
    truncated = False
    if len(joined_fences) > MAX_FENCES_CHARS:
        joined_fences = joined_fences[:MAX_FENCES_CHARS - 12].rstrip() + '\n…（已截断）'
        truncated = True

    tail, tail_cut = _truncate_middle(clean.strip(), MAX_TAIL_CHARS)
    if tail_cut:
        truncated = True

    items = parse_items(clean)

    rework_prompt = extract_rework_prompt(clean)
    if not items and rework_prompt:
        _collect_items(rework_prompt.splitlines(), items)

    candidate_lines = []
    for blk in fence_blocks:
        candidate_lines.extend(blk.splitlines())
    if rework_prompt:
        candidate_lines.extend(rework_prompt.splitlines())
    if not candidate_lines:
        candidate_lines.extend(_tail_rework_section_lines(clean))
    candidate_lines.extend(items)

    evidence = []
    for line in candidate_lines:
        trimmed = line.strip()
        if not trimmed or trimmed in ('---',):
            continue
        if hc.evidence_located(trimmed):
            ev = _clip(trimmed, MAX_ITEM_CHARS)
            if ev not in evidence:
                evidence.append(ev)
                if len(evidence) >= MAX_EVIDENCE:
                    break

    verdicts = sorted(detect_verdicts(clean))
    only_doc_issue = (verdicts == ['doc-issue'])
    non_rework_verdict = any(v in ('pass', 'doc-issue') for v in verdicts)
    has_rework_content = bool(fence_blocks or items or rework_prompt)
    conflict = has_rework_content and ('pass' in verdicts)
    rework_ok = (len(items) >= 1) and (len(evidence) >= 1) and (not non_rework_verdict)

    reason = ''
    if only_doc_issue:
        signal = 'text_verdict'
        reason = 'DOC_ISSUE_REQUIRES_CONTRACT_DECISION'
    elif has_rework_content:
        if conflict:
            signal = 'rework_draft'
            reason = 'CONFLICT_PASS_AND_REWORK'
        elif rework_ok:
            signal = 'rework_extract'
        else:
            signal = 'rework_draft'
            if len(items) == 0:
                reason = 'MISSING_NUMBERED_ITEMS'
            else:
                reason = 'MISSING_LOCATABLE_EVIDENCE'
    elif non_rework_verdict:
        signal = 'text_verdict'
        reason = 'TEXT_VERDICT_REQUIRES_CONFIRMATION'
    else:
        signal = 'none'

    return {
        'clean': clean,
        'verdict_block': verdict_block,
        'fences': joined_fences,
        'rework_prompt': '' if non_rework_verdict else rework_prompt,
        'tail': tail,
        'items': items,
        'evidence': evidence,
        'verdicts': verdicts,
        'truncated': truncated,
        'redactions': redactions,
        'rework_ok': rework_ok,
        'signal': signal,
        'reason': reason,
    }


def compose_digest(record_or_none, parsed, run_id, source):
    """Compose clean <=12k Markdown review digest for read_context.py --review-digest."""
    rec = record_or_none or {}
    rid = rec.get('recordId') or run_id or 'review-digest'
    task_id = rec.get('taskId') or ''
    rnd = rec.get('round') or ''
    verdict = rec.get('verdict') or (','.join(parsed.get('verdicts') or []) or 'rework')
    items = list(rec.get('reworkItems') or parsed.get('items') or [])
    evidence = list(rec.get('evidence') or parsed.get('evidence') or [])

    lines = [
        '# 审查摘要 %s' % rid,
        '',
        '- 任务：%s | 轮次：%s | 结论：%s | 来源：%s' % (task_id or '-', rnd or '-', verdict, source),
        '- 审查 run：%s | 是否截断：%s | 脱敏计数：%d' % (
            run_id or '-', '是' if parsed.get('truncated') else '否', int(parsed.get('redactions') or 0)),
        '',
        '## 结构化返工条目',
    ]
    if items:
        for idx, it in enumerate(items, 1):
            lines.append('%d. %s' % (idx, it))
    else:
        lines.append('（无）')

    lines.extend(['', '## 证据'])
    if evidence:
        for ev in evidence:
            lines.append('- %s' % ev)
    else:
        lines.append('（无）')

    lines.extend(['', '## 审查会话末尾正文（已清洗）'])
    fences = (parsed.get('fences') or '').strip()
    tail = (parsed.get('tail') or '').strip()
    if fences:
        lines.extend(['', '```rework', fences, '```'])
    if tail:
        lines.extend(['', tail])
    elif not fences:
        lines.append('（无正文摘录）')

    text = '\n'.join(lines).strip() + '\n'
    if len(text) > MAX_DIGEST_CHARS:
        notice = '\n…（摘要总长已截断至 12000 字符上限）\n'
        text = text[: MAX_DIGEST_CHARS - len(notice)].rstrip() + notice
    return text.replace('\r\n', '\n')


def write_digest(docs, record_id, text):
    """Write review digest to the canonical path shared with read_context.py."""
    path = read_context.review_digest_path(docs, record_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(str(text or '').replace('\r\n', '\n').encode('utf-8'))
    return path


def write_rework_prompt(docs, record_id, text):
    """Persist verbatim reviewer rework prompt to `_run/local/rework-prompts/<recordId>.md`."""
    clean_text = str(text or '').replace('\r\n', '\n').replace('\r', '\n').strip()
    if not clean_text:
        return None
    path = read_context.rework_prompt_path(docs, record_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((clean_text + '\n').encode('utf-8'))
    return path


def read_rework_prompt(docs, record_id):
    """Read stored verbatim reviewer rework prompt if present, else empty string."""
    try:
        path = read_context.rework_prompt_path(docs, record_id)
    except ValueError:
        return ''
    if not path.is_file():
        return ''
    return path.read_text(encoding='utf-8', errors='replace').replace('\r\n', '\n').strip()
