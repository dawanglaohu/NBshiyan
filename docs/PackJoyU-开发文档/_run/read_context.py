"""Read what a prompt cites instead of carrying.

    read_context.py NOTE --version SHA256 --blocks code notes verification
        The protected blocks of one file, after the whole file matched the version the prompt was compiled with.

    read_context.py DOCS --task M1-T1@3f9a2c1d5e6f [M1-T2@...] [--page N] [--expand "PATH # HEADING"]... [--expand-all]
        Every section block the current contracts of these tasks reference, read from the sources now.
        The part after @ is the contract hash the prompt was compiled with, or its first characters. The contract
        hash covers the version of every referenced block, so a contract that still matches means these are the
        blocks the prompt cites; one that does not is reported instead of read.
        Sub-sections of a cited file that no contract references are folded: their heading, their size and every
        sentence in them that states a hard constraint. --expand prints one of them in full, --expand-all all of them.
        What the constraint ledger sends to the tasks comes first.
        The text comes in pages small enough that no agent harness truncates the output of the command. A page that
        is not the last one ends with the option that prints the next; the last one ends with the list of blocks.

    read_context.py DOCS --review-digest RECORD_ID [--page N]
        Read a stored review digest (<docs>/_run/local/review-digests/<RECORD_ID>.md) in bounded pages.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

PREFIX_MINIMUM = 8
# One page of section text. Harnesses cut long command output, some at about 10 KiB or 256 lines, and keep its head
# and tail: the middle of a specification would be lost while the closing list still showed.
PAGE_BYTES, PAGE_LINES = 8000, 180
REVIEW_DIGEST_DIR = '_run/local/review-digests'
REWORK_PROMPT_DIR = '_run/local/rework-prompts'
REVIEW_RECORD_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$')
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})')
HEADING = re.compile(r'^(#{1,6})\s+(.+?)\s*#*$')


def read_blocks(path, version, blocks):
    path = Path(path)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != version:
        raise ValueError('CONTEXT_VERSION_MISMATCH: '+str(path))
    text = data.decode('utf-8-sig')
    result = {}
    for block in blocks:
        if block not in ('code','notes','verification'):
            raise ValueError('CONTEXT_BLOCK_INVALID: '+block)
        matches = re.findall(r'<!--\s*'+block+r':begin\s*-->(.*?)<!--\s*'+block+r':end\s*-->',text,re.S)
        if len(matches) != 1:
            raise ValueError('CONTEXT_BLOCK_MISSING_OR_DUPLICATE: '+block)
        result[block] = matches[0].strip()
    return {'path':str(path.resolve()),'version':version,'blocks':result}


def short(version):
    """How prompts and this reader show a version. Comparisons use the whole value."""
    version = str(version)
    return version[:8] if re.fullmatch(r'[0-9a-f]{16,}', version) else version


def parse_request(value):
    """'M1-T1@3f9a2c1d' -> ('M1-T1', '3f9a2c1d'); without @ the contract is not compared."""
    task, mark, expected = value.partition('@')
    if not task or (mark and len(expected) < PREFIX_MINIMUM):
        raise ValueError('CONTEXT_REQUEST_INVALID: %s；写成 任务ID@契约哈希（至少前 %d 位）' % (value, PREFIX_MINIMUM))
    return task, (expected if mark else None)


def segments(text):
    """[(1-based line of the heading, heading, own text)]: the file cut at every heading outside fenced code."""
    found, fence, start, title, lines = [], False, None, None, []
    for number, line in enumerate(text.split('\n'), 1):
        if FENCE.match(line):
            fence = not fence
        heading = None if fence else HEADING.match(line)
        if heading:
            if title is not None:
                found.append((start, title, '\n'.join(lines).strip()))
            start, title, lines = number, heading.group(2).strip(), []
        elif title is not None:
            lines.append(line)
    if title is not None:
        found.append((start, title, '\n'.join(lines).strip()))
    return found


def uncited_sections(root, path, cited):
    """Sub-sections of one file that lie in none of the cited blocks: [{path, title, characters, constraints, text}]."""
    import constraint_ledger
    from handoff_contract import read_source
    ranges = [read_source(root, {'path': path, 'block': block})[1]['lines'] for block in cited]
    text = (Path(root) / path).read_text(encoding='utf-8-sig')
    rows = []
    for line, title, own in segments(text):
        if own and not any(first <= line <= last for first, last in ranges):
            rows.append({'path': path, 'title': title, 'characters': len(own), 'constraints': constraint_ledger.sentences(own), 'text': own})
    return rows


def ledger_lines(root, tasks):
    """What the constraint ledger sends to these tasks: project-wide invariants, and sentences assigned to their acceptance."""
    try:
        import constraint_ledger
        lines = []
        for task in tasks:
            found = constraint_ledger.for_task(root, task)
            lines += ['全项目不变量：' + text for text in found['invariants'] if '全项目不变量：' + text not in lines]
            lines += [task + ' 的验收另含：' + text for text in found['acceptance']]
        return lines
    except (ImportError, ValueError, OSError, KeyError):
        # The ledger is a reminder. A project without one, or with one that cannot be read, still gets its cited blocks.
        return []


def task_blocks(root, requests, expand=(), expand_all=False):
    """Referenced section blocks of the given tasks, in contract order, each block once.

    requests: [(task ID, contract hash or its prefix, or None)]. expand: ['PATH # HEADING'] of uncited sub-sections to
    read in full. The result also holds 'folded' (uncited sub-sections left folded) and 'ledger'.
    """
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError('CONTEXT_DOCS_MISSING: ' + str(root))
    scripts = str(Path(__file__).resolve().parent)
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import maintain_docs
    from handoff_contract import digest
    analysis = maintain_docs.state(root)[1]
    tasks, blocks = [], {}
    for task, expected in requests:
        contract = analysis['contracts'].get(task)
        if contract is None:
            raise ValueError('CONTEXT_TASK_UNKNOWN: ' + task)
        if expected is not None and not contract['hash'].startswith(expected):
            raise ValueError('CONTEXT_CONTRACT_MISMATCH: %s 提示词的契约 %s，本文档根的当前契约 %s；章节、规则或验收在两者之间有修订'
                             % (task, expected, contract['hash']))
        broken = [issue['msg'] for issue in analysis['issues']
                  if issue.get('code') == 'SECTION_REFERENCE_INVALID' and task in (issue.get('taskIds') or [])]
        if broken:
            raise ValueError('CONTEXT_REFERENCE_INVALID: ' + '；'.join(broken))
        tasks.append({'taskId': task, 'contractHash': contract['hash']})
        for reference in contract['context'].get('sectionRefs', []):
            key = (reference['path'], reference['block'])
            entry = blocks.setdefault(key, {'path': reference['path'], 'block': reference['block'],
                                            'version': reference['version'], 'tasks': [], 'content': reference['content']})
            if task not in entry['tasks']:
                entry['tasks'].append(task)
    wanted = [item.partition(' # ') for item in expand]
    if any(not mark or not path.strip() or not title.strip() for path, mark, title in wanted):
        raise ValueError('CONTEXT_EXPAND_INVALID: --expand 写成 "路径 # 小节标题"')
    wanted = {(path.strip(), title.strip()) for path, _, title in wanted}
    folded, ordered = [], []
    for path in dict.fromkeys(block['path'] for block in blocks.values()):
        cited = [block for block in blocks.values() if block['path'] == path]
        ordered += cited
        for row in uncited_sections(root, path, [block['block'] for block in cited]):
            if expand_all or (path, row['title']) in wanted:
                wanted.discard((path, row['title']))
                ordered.append({'path': path, 'block': row['title'], 'version': digest(row['text']), 'tasks': [task['taskId'] for task in tasks],
                                'content': row['text'], 'expanded': True})
            else:
                folded.append({key: row[key] for key in ('path', 'title', 'characters', 'constraints')})
    if wanted:
        raise ValueError('CONTEXT_EXPAND_INVALID: 没有这个折叠的小节：' + '；'.join(path + ' # ' + title for path, title in sorted(wanted)))
    return {'docs': root.as_posix(), 'tasks': tasks, 'blocks': ordered, 'folded': folded, 'ledger': ledger_lines(root, [task for task, _ in requests])}


def label(block, with_tasks):
    """One line of the citation list, written the way the prompt writes it."""
    return '%s # %s @ %s' % (block['path'], block['block'], short(block['version'])) + (
        '（' + '、'.join(block['tasks']) + '）' if with_tasks else '')


def printed(result):
    """[(heading line, text)] in print order: the ledger, then per file its blocks and the list of its folded sub-sections.
    The blocks a session read in full are the real ones; the ledger and the folded lists are synthetic."""
    several = len(result['tasks']) > 1
    real = result['blocks']
    parts = []
    if result.get('ledger'):
        parts.append(('台账约束（约束台账分给本任务的句子，与引用的区块同等对待）', '\n'.join(result['ledger'])))
    for path in dict.fromkeys(block['path'] for block in real):
        for block in real:
            if block['path'] == path:
                parts.append(('%d/%d %s%s' % (real.index(block) + 1, len(real), label(block, several), '（按 --expand 展开）' if block.get('expanded') else ''), block['content']))
        rows = [row for row in result.get('folded', []) if row['path'] == path]
        if rows:
            lines = []
            for row in rows:
                lines.append('- %s（%d 字符，未展开）' % (row['title'], row['characters']))
                lines.extend('  · ' + sentence for sentence in row['constraints'])
            parts.append(('%s 里没有被引用的小节：%d 个，已折叠，下面是标题、字数和其中的硬约束句；要读全文，同一条命令加 --expand "%s # 小节标题" 或 --expand-all'
                          % (path, len(rows), path), '\n'.join(lines)))
    return parts


def paginate(result):
    """[[(part number, line number in the part, line)]]: everything printed, cut between lines into pages."""
    pages, page, size = [], [], 0
    for number, (_, content) in enumerate(printed(result), 1):
        for position, line in enumerate(content.split('\n'), 1):
            cost = len(line.encode('utf-8')) + 1
            if page and (size + cost > PAGE_BYTES or len(page) >= PAGE_LINES):
                pages.append(page)
                page, size = [], 0
            page.append((number, position, line))
            size += cost
    return pages + [page] if page or not pages else pages


def render(result, page=1):
    """One page. The last page closes with the list that goes into the completion evidence."""
    blocks, several = result['blocks'], len(result['tasks']) > 1
    parts, pages = printed(result), paginate(result)
    if not 1 <= page <= len(pages):
        raise ValueError('CONTEXT_PAGE_INVALID: 第 %d 页不存在，共 %d 页' % (page, len(pages)))
    lines = ['CONTEXT：%d 个区块，第 %d/%d 页；%s' % (len(blocks), page, len(pages), '、'.join(
        '%s 契约 %s' % (task['taskId'], task['contractHash'][:12]) for task in result['tasks']))]
    current = None
    for number, position, line in pages[page - 1]:
        if number != current:
            current = number
            lines.append('===== %s%s =====' % (parts[number - 1][0], '' if position == 1 else '（接上页，第 %d 行起）' % position))
        lines.append(line)
    if page < len(pages):
        lines.append('===== 未完：还有 %d 页。下一页：同一条命令末尾加 --page %d =====' % (len(pages) - page, page + 1))
    else:
        lines.append('===== 清单（原样记入完成证据的 CONTEXT）=====')
        lines.extend(label(block, several) for block in blocks)
        if result.get('folded'):
            lines.append('折叠未读的小节：%d 个（标题与硬约束句已在上面列出）' % len(result['folded']))
    return '\n'.join(lines) + '\n'


def review_digest_path(docs, record_id):
    """Canonical path for a review digest markdown file inside `_run/local/review-digests`."""
    rid = str(record_id or '').strip()
    if not REVIEW_RECORD_ID_RE.fullmatch(rid):
        raise ValueError('CONTEXT_DIGEST_ID_INVALID: ' + str(record_id))
    return Path(docs).resolve() / REVIEW_DIGEST_DIR / (rid + '.md')


def rework_prompt_path(docs, record_id):
    """Canonical path for a verbatim reviewer rework prompt inside `_run/local/rework-prompts`."""
    rid = str(record_id or '').strip()
    if not REVIEW_RECORD_ID_RE.fullmatch(rid):
        raise ValueError('CONTEXT_DIGEST_ID_INVALID: ' + str(record_id))
    return Path(docs).resolve() / REWORK_PROMPT_DIR / (rid + '.md')


def paginate_lines(lines):
    """Split lines by PAGE_BYTES and PAGE_LINES bounds."""
    pages, page, size = [], [], 0
    for line in lines:
        cost = len(line.encode('utf-8')) + 1
        if page and (size + cost > PAGE_BYTES or len(page) >= PAGE_LINES):
            pages.append(page)
            page, size = [], 0
        page.append(line)
        size += cost
    return pages + [page] if page or not pages else pages


def read_review_digest(docs, record_id, page=1):
    """Read stored review digest in bounded pages."""
    path = review_digest_path(docs, record_id)
    if not path.is_file():
        raise FileNotFoundError('REVIEW_DIGEST_MISSING: ' + str(path))
    raw = path.read_text(encoding='utf-8-sig').replace('\r\n', '\n')
    pages = paginate_lines(raw.splitlines())
    if not 1 <= page <= len(pages):
        raise ValueError('CONTEXT_PAGE_INVALID: 第 %d 页不存在，共 %d 页' % (page, len(pages)))
    rid = str(record_id).strip()
    body = '\n'.join(pages[page - 1])
    if page < len(pages):
        footer = '（第 %d/%d 页；下一页：--review-digest %s --page %d）' % (page, len(pages), rid, page + 1)
    else:
        footer = '（第 %d/%d 页，已读完）' % (page, len(pages))
    text = (body + '\n' + footer + '\n') if body else (footer + '\n')
    return {'recordId': rid, 'path': str(path), 'page': page, 'totalPages': len(pages), 'text': text}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('path', help='a note file, or with --task/--review-digest the documentation root')
    parser.add_argument('--version', help='sha256 of the whole note file')
    parser.add_argument('--blocks', nargs='+', help='code, notes, verification')
    parser.add_argument('--task', nargs='+', metavar='ID@CONTRACT', help='read the section blocks these task contracts reference')
    parser.add_argument('--review-digest', metavar='RECORD_ID', help='read stored review digest in bounded pages')
    parser.add_argument('--page', type=int, default=1, help='with --task or --review-digest: which page to print (default 1)')
    parser.add_argument('--expand', action='append', default=[], metavar='"PATH # HEADING"', help='with --task: read this uncited sub-section in full (repeatable)')
    parser.add_argument('--expand-all', action='store_true', help='with --task: read every uncited sub-section of the cited files in full')
    parser.add_argument('--json', action='store_true', help='print JSON output')
    args = parser.parse_args()
    if args.review_digest and (args.task or args.version or args.blocks):
        parser.error('--review-digest is not combined with --task, --version or --blocks')
    if args.task and (args.version or args.blocks):
        parser.error('--task is not combined with --version or --blocks')
    if not args.task and not args.review_digest and not (args.version and args.blocks):
        parser.error('give --version and --blocks for a note file, --task or --review-digest for a documentation root')
    if (args.task or args.review_digest) and hasattr(sys.stdout, 'reconfigure'):
        # Specification text goes out as UTF-8 whatever the console code page: a reader that decodes it otherwise acts on garbage.
        sys.stdout.reconfigure(encoding='utf-8', errors='replace', newline='\n')
    try:
        if args.review_digest:
            result = read_review_digest(args.path, args.review_digest, args.page)
            text = None if args.json else result['text']
        elif args.task:
            result = task_blocks(args.path, [parse_request(value) for value in args.task], args.expand, args.expand_all)
            text = None if args.json else render(result, args.page)
        else:
            result = read_blocks(args.path, args.version, args.blocks)
    except (ValueError, OSError, UnicodeError, KeyError) as exc:
        if args.review_digest:
            retry = '审查摘要尚未生成；以提示词列出的返工条目为准'
        elif args.task:
            retry = '把文档修订同步到本工作树，或在契约所在的检出重新 build 并重新复制提示词，再执行同一命令'
        else:
            retry = 'regenerate context from current inputs'
        print(json.dumps({'status': 'blocked', 'subjectId': args.path, 'code': 'CONTEXT_READ_FAILED', 'missing': str(exc),
                          'source': args.path, 'retry': retry}, ensure_ascii=False))
        return 1
    if (args.task or args.review_digest) and not args.json:
        sys.stdout.write(text)
        return 0
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
