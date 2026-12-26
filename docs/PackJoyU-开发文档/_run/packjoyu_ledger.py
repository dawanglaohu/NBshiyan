"""PackJoyU 历史 issue 单列展示，不改变 3.11.3 的任务图、批次与 GitHub 状态。"""
import os
import re
from pathlib import Path

from build_docs import est_days, read, split_list, task_layers
from handoff_contract import TASK_RE, path_valid, write_text

ST_WORDS = {"done": ("done", "landed", "merged", "已落地", "已合并", "完成"),
            "review": ("review", "reviewing", "审查中"),
            "doing": ("doing", "wip", "进行中"),
            "hold": ("hold", "暂不派"),
            "merging": ("merging", "待合入"),
            "ops": ("ops", "运维执行")}


def note_status(text):
    """任务笔记头部的 status 归一化成四格之一；认不出按 todo"""
    m = re.match(r"^---\s*\n(.*?)\n---", text, re.S)
    if not m:
        return None, None
    fm = m.group(1)
    i = re.search(r"^id:\s*(\S+)", fm, re.M)
    s = re.search(r"^status:\s*(\S+)", fm, re.M)
    if not i:
        return None, None
    v = (s.group(1) if s else "todo").strip().strip("\"'").lower()
    for k, words in ST_WORDS.items():
        if v in words:
            return i.group(1), k
    return i.group(1), "todo"


ISSUE_FIELDS = ('id', 'title', 'module', 'status', 'gh', 'depends-on', 'paths', 'estimate',
                'input', 'output', 'acceptance', 'edges')
ISSUE_STATUSES = {'todo', 'doing', 'done', 'hold', 'merging', 'ops'}
ISSUE_STATUS_TEXT = {'todo': '待派', 'doing': '进行中', 'done': '已落地', 'hold': '暂不派',
                     'merging': '待合入', 'ops': '运维执行'}
ISSUE_ID_RE = re.compile(r'[A-Z][A-Z0-9]+(?:-[A-Z0-9]+)+')


def assert_issue_fences_closed(text, name):
    """未闭合的 issue 围栏必须报错。findall 会把没关上的最后一块静默丢掉。"""
    open_at = None
    for lineno, line in enumerate((text or '').splitlines(), 1):
        if re.match(r'^```issue\s*$', line, re.I):
            if open_at is not None:
                raise ValueError('%s:%d issue 围栏未闭合（从第 %d 行开始）' % (name, lineno, open_at))
            open_at = lineno
        elif open_at is not None and re.match(r'^```\s*$', line):
            open_at = None
    if open_at is not None:
        raise ValueError('%s:%d issue 围栏未闭合' % (name, open_at))


def parse_issue_tasks(text, name):
    """解析 04-执行/遗留issue-*.md 里的 issue 围栏。缺字段或坏状态直接拒绝，避免静默丢登记。"""
    assert_issue_fences_closed(text, name)
    out, seen = [], set()
    for index, body in enumerate(re.findall(r'```issue\s*\n(.*?)\n```', text or '', re.S | re.I), 1):
        values, current = {}, None
        for raw in body.splitlines():
            m = re.match(r'^([a-z][a-z0-9-]*)\s*:\s*(.*)$', raw.strip(), re.I)
            key = m.group(1).lower() if m else ''
            if key in ISSUE_FIELDS or key in ('note', 'review', 'pr', 'merged'):
                current = key
                values[current] = m.group(2).strip()
                continue
            if current is None:
                continue
            extra = raw.strip()
            if not extra:
                if values[current] and not values[current].endswith('\n'):
                    values[current] += '\n'
                continue
            values[current] = (values[current] + '\n' + extra) if values[current] else extra
        missing = [k for k in ISSUE_FIELDS if not str(values.get(k, '')).strip()]
        if missing:
            raise ValueError('%s 第 %d 个 issue 围栏缺字段：%s' % (name, index, ', '.join(missing)))
        tid = values['id']
        if not ISSUE_ID_RE.fullmatch(tid) or TASK_RE.fullmatch(tid):
            raise ValueError('%s 的任务 ID 非法：%s' % (name, tid))
        if tid in seen:
            raise ValueError('%s 重复任务 ID：%s' % (name, tid))
        seen.add(tid)
        status = values['status'].strip().lower()
        if status not in ISSUE_STATUSES:
            raise ValueError('%s/%s 的 status 非法：%s' % (name, tid, values['status']))
        paths = split_list(values['paths'])
        if not paths or any(not path_valid(p) for p in paths):
            raise ValueError('%s/%s 的 paths 须为无通配符的仓库相对路径' % (name, tid))
        module = values['module']
        if not re.fullmatch(r'M\d+', module):
            raise ValueError('%s/%s 的 module 须为 M<n>' % (name, tid))
        edges = split_list(values['edges'])
        if any(not re.fullmatch(r'E-\d{1,3}', e) for e in edges):
            raise ValueError('%s/%s 的 edges 须为 E-XX 或 none' % (name, tid))
        deps = split_list(values['depends-on'])
        if tid in deps:
            raise ValueError('%s 不能依赖自己' % tid)
        estimate = est_days(values['estimate'])
        if not estimate or estimate > 2:
            raise ValueError('%s/%s 的 estimate 须为 0.5d–2d' % (name, tid))
        review = (values.get('review') or '').strip().lower()
        if review and review not in ('bot', 'fullstack'):
            raise ValueError('%s/%s 的 review 只允许 bot 或 fullstack' % (name, tid))
        gh = values['gh'].strip()
        if gh not in ('待开', '无') and not re.fullmatch(r'\d{1,6}', gh):
            raise ValueError('%s/%s 的 gh 须为 issue 编号、「待开」或「无」' % (name, tid))
        pr = (values.get('pr') or '').strip()
        merged = (values.get('merged') or '').strip().lower()
        if status == 'done' and (not re.fullmatch(r'\d{1,6}', pr) or not re.fullmatch(r'[0-9a-f]{40}', merged)):
            raise ValueError('%s/%s 已落地登记须写 pr 与 40 位合并提交' % (name, tid))
        if status == 'merging' and not re.fullmatch(r'\d{1,6}', pr):
            raise ValueError('%s/%s 待合入登记须写 pr' % (name, tid))
        if pr and not re.fullmatch(r'\d{1,6}', pr):
            raise ValueError('%s/%s 的 pr 须为编号' % (name, tid))
        if merged and not re.fullmatch(r'[0-9a-f]{40}', merged):
            raise ValueError('%s/%s 的 merged 须为 40 位提交' % (name, tid))
        out.append({'id': tid, 'title': values['title'].strip(), 'module': module, 'deps': deps,
                    'input': values['input'].strip(), 'output': values['output'].strip(),
                    'accept': values['acceptance'].strip(), 'edges': edges, 'paths': paths,
                    'est': estimate, 'ledgerStatus': status, 'gh': gh, 'pr': pr, 'merged': merged,
                    'review': review, 'note': (values.get('note') or '').strip(), 'seq': index})
    return out


def load_issue_ledger(root):
    path = os.path.join(root, '04-执行', '遗留issue-20261024.md')
    if not os.path.isfile(path):
        return []
    return parse_issue_tasks(read(path), '遗留issue-20261024.md')


def persist_issue_landed(root, ids):
    """--landed 通过契约门之后，把 done 写回遗留 issue 源围栏。

    下次 build 按源文件重写任务笔记。只改生成的笔记时，状态会被还原。
    围栏里还没有合法 pr 与 40 位 merged 时拒绝，避免写成解析失败的 done。
    """
    path = os.path.join(root, '04-执行', '遗留issue-20261024.md')
    if not os.path.isfile(path):
        return []
    text = read(path)
    issues = {task['id']: task for task in parse_issue_tasks(text, '遗留issue-20261024.md')}
    targets = [tid for tid in ids if tid in issues]
    if not targets:
        return []
    blocked = [tid for tid in targets
               if issues[tid]['ledgerStatus'] != 'done' and (
                   not re.fullmatch(r'\d{1,6}', issues[tid].get('pr') or '')
                   or not re.fullmatch(r'[0-9a-f]{40}', issues[tid].get('merged') or ''))]
    if blocked:
        raise ValueError('按 issue 登记的任务落地前，源围栏须已写 pr 与 40 位合并提交：' + '、'.join(blocked))

    def rewrite(match):
        body = match.group(1)
        found = re.search(r'^id:\s*(\S+)\s*$', body, re.M)
        if not found or found.group(1) not in targets:
            return match.group(0)
        if re.search(r'^status:\s*done\s*$', body, re.M | re.I):
            return match.group(0)
        new_body, count = re.subn(r'^status:\s*\S+.*$', 'status: done', body, count=1, flags=re.M | re.I)
        if count != 1:
            raise ValueError('遗留issue-20261024.md/%s 没有 status 行，不能记落地' % found.group(1))
        return '```issue\n%s\n```' % new_body

    new_text = re.sub(r'```issue\s*\n(.*?)\n```', rewrite, text, flags=re.S | re.I)
    if new_text != text:
        write_text(path, new_text)
    return targets


def inject_issue_tasks(data, root):
    """覆盖层只进派发数据，不进 19 节，也不参与原批次分层。"""
    issues = load_issue_ledger(root)
    originals = {t['id'] for t in data['tasks'] if not t.get('repair') and not t.get('issue')}
    known = {t['id'] for t in data['tasks']}
    modules = {m['id'] for m in data['modules']}
    edges = {e['id'] for e in data['edges']}
    issue_ids = {task['id'] for task in issues}
    contracts = {}
    for task in issues:
        if task['id'] in known:
            raise ValueError('遗留 issue 与已有任务 ID 冲突：' + task['id'])
        if task['module'] not in modules:
            raise ValueError('%s 的 module 不存在：%s' % (task['id'], task['module']))
        if any(e not in edges for e in task['edges']):
            raise ValueError('%s 的 edges 含未知边界' % task['id'])
        unknown = [d for d in task['deps'] if d not in originals and d not in issue_ids and d not in known]
        if unknown:
            raise ValueError('%s 的 depends-on 含未知任务：%s' % (task['id'], ', '.join(unknown)))
        task['issue'] = True
        item = {k: task[k] for k in ('id', 'title', 'module', 'deps', 'input', 'output', 'accept', 'est', 'edges')}
        item.update({'issue': True, 'ledgerStatus': task['ledgerStatus'], 'gh': task['gh'],
                     'pr': task['pr'], 'merged': task['merged'], 'review': task['review'],
                     'note': task['note'], 'seq': task['seq']})
        data['tasks'].append(item)
        known.add(task['id'])
        contracts[task['id']] = {'supportPaths': task['paths'], 'outputPaths': []}
    deps_of = {task['id']: task['deps'] for task in issues}
    seen, visiting = set(), set()

    def walk(tid):
        if tid in visiting:
            raise ValueError('遗留 issue 存在依赖环：' + tid)
        if tid in seen:
            return
        visiting.add(tid)
        for dep in deps_of.get(tid, []):
            if dep in deps_of:
                walk(dep)
        visiting.remove(tid)
        seen.add(tid)

    for tid in deps_of:
        walk(tid)
    return issues, contracts


def ensure_issue_notes(root, issues):
    """覆盖层任务笔记。状态以登记文件为准；代码位置和实施沉淀两个受保护区块保留。"""
    directory = Path(root) / '图谱' / '任务'
    directory.mkdir(parents=True, exist_ok=True)
    for task in issues:
        path = directory / (task['id'] + '.md')
        old = path.read_text(encoding='utf-8-sig') if path.exists() else ''

        def kept(name, placeholder):
            found = re.search(r'<!-- %s:begin -->(.*?)<!-- %s:end -->' % (name, name), old, re.S)
            return ('<!-- %s:begin -->%s<!-- %s:end -->' % (name, found.group(1), name)
                    if found else '<!-- %s:begin -->\n%s\n<!-- %s:end -->' % (name, placeholder, name))

        if re.fullmatch(r'\d+', task['gh']):
            gh_label = '#%s' % task['gh']
        elif task['gh'] == '无':
            gh_label = '没有单独的 GitHub issue'
        else:
            gh_label = '待开 issue'
        bits = ['- GitHub：%s' % gh_label]
        if task.get('pr'):
            bits.append('- PR：#%s' % task['pr'])
        if task.get('merged'):
            bits.append('- 合并提交：`%s`' % task['merged'])
        if task.get('review') == 'fullstack':
            bits.append('- 审查：全栈审查')
        else:
            bits.append('- 审查：由 PR 上 bot 审查替代')
        bits.append('- 登记状态：%s' % ISSUE_STATUS_TEXT.get(task['ledgerStatus'], task['ledgerStatus']))
        if task.get('note'):
            bits.append('')
            bits.append(task['note'])
        text = '''---
type: task
id: {id}
status: {status}
module: {module}
origin: issue-ledger-20261024
---

# {id}　{title}

> 来自 `04-执行/遗留issue-20261024.md`。不进入 19 节原批次。状态以该登记为准。

- 所属模块：[[{module}]]
- 前置依赖：{deps}
{meta}

## 输入 / 产出

- **输入**：{input}
- **产出**：{output}
- **有效路径**：{paths}

## 验收标准

{acceptance}

## 必须处理的边界

{edges}

## 代码位置

{code}

## 实施沉淀

{notes}
'''
        fields = {
            'id': task['id'], 'status': task['ledgerStatus'], 'module': task['module'],
            'title': task['title'],
            'deps': '、'.join('[[%s]]' % d for d in task['deps']) or '无',
            'meta': '\n'.join(bits), 'input': task['input'], 'output': task['output'],
            'paths': '、'.join('`%s`' % p for p in task['paths']),
            'acceptance': task['accept'],
            'edges': '、'.join('[[%s]]' % edge for edge in task['edges']) or '无',
            'code': kept('code', '_落地前回填：`路径:行号` — 作用。_'),
            'notes': kept('notes', '_落地前回填实现选择、失败教训与维护约束。_'),
        }
        for key, value in fields.items():
            text = text.replace('{%s}' % key, value)
        write_text(path, text)


def unwrapped_batches(tasks, progress, records, include_open=False):
    """已全部落地、尚未收口的批：[(1 起批次号, [任务ID…])]。include_open 包含最新记录有遗留的批；按 tasks 集合匹配，不看批次号。
    遗留 issue 覆盖层不参与分层，避免改写原批次的任务集合。"""
    tasks = [t for t in tasks if not t.get('issue')]
    lv = task_layers(tasks)
    by = {}
    for t in tasks:
        by.setdefault(lv[t["id"]], []).append(t["id"])
    latest = {}
    for record in sorted(records.values(), key=lambda r: str(r.get("date", ""))):
        latest[tuple(sorted(record["tasks"]))] = record
    out = []
    for k in sorted(by):
        ids = sorted(by[k])
        record = latest.get(tuple(ids))
        if all(progress.get(i) == "done" for i in ids) and (record is None or (include_open and record.get("verdict") == "open")):
            out.append((k + 1, ids))
    return out


def validate_issue_note(issue, body):
    """Legacy issue notes own two protected blocks and derive their state from the ledger."""
    header = re.match(r'^---\s*\n(.*?)\n---', body, re.S)
    fields = dict(re.findall(r'^([a-z]+):\s*(.*?)\s*$', header[1], re.M)) if header else {}
    expected = {'id': issue['id'], 'type': 'task', 'module': issue['module'],
                'status': issue['ledgerStatus'], 'origin': 'issue-ledger-20261024'}
    problems = ['ISSUE_NOTE_MISMATCH：' + issue['id'] + '/' + key
                for key, value in expected.items() if fields.get(key) != value]
    for name in ('code', 'notes'):
        pattern = '<!-- ' + name + ':begin -->.*?<!-- ' + name + ':end -->'
        if len(re.findall(pattern, body, re.S)) != 1:
            problems.append('ISSUE_NOTE_BLOCK_INVALID：' + issue['id'] + '/' + name)
    return problems
