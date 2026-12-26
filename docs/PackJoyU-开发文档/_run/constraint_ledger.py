"""Normative sentences of the specification, and where each of them goes.

Sections 09, 10 and 12 to 18 state constraints in prose: "must", "must not", "only". A sentence that no task acceptance,
registered rule or project-wide invariant takes up reaches an implementer only if the section happens to be cited. The
ledger gives every such sentence a destination:

    acceptance      the acceptance of one task carries it            target: task ID
    rule            a registered rule carries it                     target: rule ID
    invariant       it holds for the whole project                   shown to every task by read_context.py
    not-applicable  it constrains no task (an example, a rationale)  reason: why

The ledger is `_run/constraint-ledger.json`. Nothing here blocks a build or a stage: the report is a reminder.
"""
import hashlib
import json
from pathlib import Path
import re

LEDGER = '_run/constraint-ledger.json'
SECTIONS = (9, 10, 12, 13, 14, 15, 16, 17, 18)
DISPOSITIONS = ('acceptance', 'rule', 'invariant', 'not-applicable')
MARK = re.compile('禁止|必须|不得|严禁|不允许|只能|不能|不可')
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})')
PUNCTUATION = re.compile(r'[\s`*|#>\-—：:；;，,。.（）()“”"\'、/\\\[\]]')


def sentences(text):
    """Sentences of Markdown prose that carry a normative word, in order; fenced code is skipped."""
    found, fence = [], False
    for line in text.split('\n'):
        if FENCE.match(line):
            fence = not fence
            continue
        if fence:
            continue
        for part in re.split('[。；;]', line):
            part = part.strip(' |\t').lstrip('-*> ').strip()
            if MARK.search(part) and len(part) >= 8:
                found.append(part)
    return found


def entry_id(section, text):
    return 'C-%02d-%s' % (section, hashlib.sha256(text.encode('utf-8')).hexdigest()[:8])


def scan(root):
    """[{id, section, path, text}] for every normative sentence in the scanned sections, each sentence once per section."""
    from handoff_contract import section_catalog
    root = Path(root)
    rows, seen = [], set()
    for item in section_catalog(root)['sections']:
        if item['num'] not in SECTIONS:
            continue
        path = root / item['file']
        for text in sentences(path.read_text(encoding='utf-8-sig')):
            name = entry_id(item['num'], text)
            if name not in seen:
                seen.add(name)
                rows.append({'id': name, 'section': item['num'], 'path': item['file'], 'text': text})
    return rows


def grams(text):
    text = PUNCTUATION.sub('', text)
    return {text[index:index + 2] for index in range(len(text) - 1)}


def suggestion(text, tasks, rules):
    """The rule or task acceptance that already says most of a sentence, if any: a starting point for whoever assigns it."""
    own, best = grams(text), None
    for kind, target, body in ([('rule', rule.get('id'), rule.get('text') or '') for rule in rules]
                               + [('acceptance', task['id'], task.get('accept') or '') for task in tasks]):
        share = len(own & grams(body)) / max(len(own), 1)
        if share >= 0.6 and (best is None or share > best['coverage']):
            best = {'disposition': kind, 'target': target, 'coverage': round(share, 2)}
    return best


def load(root):
    path = Path(root) / LEDGER
    if not path.is_file():
        return {'schemaVersion': 2, 'entries': {}}
    value = json.loads(path.read_text(encoding='utf-8'))
    if value.get('schemaVersion') != 2 or not isinstance(value.get('entries'), dict):
        raise ValueError('CONSTRAINT_LEDGER_INVALID: %s 须为 {"schemaVersion": 2, "entries": {…}}' % LEDGER)
    return value


def problem(entry, task_ids, rule_ids):
    """Why an entry does not count as assigned, or None."""
    kind = entry.get('disposition')
    if kind not in DISPOSITIONS:
        return '没有去向'
    if kind == 'acceptance' and entry.get('target') not in task_ids:
        return '去向是任务验收，但 target 不是现有任务'
    if kind == 'rule' and entry.get('target') not in rule_ids:
        return '去向是规则，但 target 不是已登记的规则'
    if kind == 'not-applicable' and not str(entry.get('reason') or '').strip():
        return '不适用要写理由'
    return None


def report(root, tasks, rules):
    """What the sections say, what the ledger assigns, and what is left. Read-only."""
    found, ledger = scan(root), load(root)['entries']
    task_ids, rule_ids = {task['id'] for task in tasks}, {rule.get('id') for rule in rules}
    assigned = {kind: 0 for kind in DISPOSITIONS}
    unassigned = []
    for row in found:
        entry = ledger.get(row['id'])
        reason = '未登记' if entry is None else problem(entry, task_ids, rule_ids)
        if reason is None:
            assigned[entry['disposition']] += 1
        else:
            unassigned.append(dict(row, reason=reason, suggestion=suggestion(row['text'], tasks, rules)))
    current = {row['id'] for row in found}
    out = {'status': 'ok', 'ledger': LEDGER, 'sections': list(SECTIONS), 'sentences': len(found), 'assigned': assigned,
           'unassigned': unassigned, 'stale': sorted(name for name in ledger if name not in current)}
    rooms_dir = Path(root) / '_run/local/rooms'
    if rooms_dir.is_dir():
        reminders = []
        found_grams = [grams(row['text']) for row in found]
        for sub in sorted(rooms_dir.iterdir()):
            c_file = sub / 'consensus.json'
            if not c_file.is_file():
                continue
            try:
                c_obj = json.loads(c_file.read_text(encoding='utf-8'))
            except Exception:
                continue
            for q in (c_obj.get('questions') or []):
                if q.get('normative') and q.get('resolution') in ('unanimous', 'majority') and q.get('recommendedStance'):
                    probe_txt = '%s %s' % (q.get('recommendedStance'), q.get('summaryReason') or '')
                    own = grams(probe_txt)
                    covered = bool(own) and any((len(own & fg) / max(len(own), 1)) >= 0.5 for fg in found_grams)
                    if not covered:
                        reminders.append({
                            'roomId': c_obj.get('roomId') or sub.name,
                            'questionId': q.get('id'),
                            'stance': q.get('recommendedStance'),
                            'hint': '房间规范性共识尚未在 09–18 节找到对应约束句（提醒，不阻断）',
                        })
        if reminders:
            out['roomNormativeReminders'] = reminders
    return out


def draft(root, tasks, rules):
    """The ledger with an entry for every sentence it does not hold yet: no destination, and a suggestion where one exists."""
    ledger = load(root)
    added = []
    for row in scan(root):
        if row['id'] not in ledger['entries']:
            ledger['entries'][row['id']] = {'section': row['section'], 'text': row['text'], 'disposition': None, 'target': None, 'reason': '',
                                            'suggestion': suggestion(row['text'], tasks, rules)}
            added.append(row['id'])
    return ledger, added


def for_task(root, task_id):
    """What the ledger sends to one task: the project-wide invariants, and the sentences assigned to its acceptance."""
    entries = load(root)['entries']
    current = {row['id'] for row in scan(root)}
    rows = sorted(((name, entry) for name, entry in entries.items() if name in current), key=lambda item: item[0])
    return {'invariants': [entry['text'] for _, entry in rows if entry.get('disposition') == 'invariant'],
            'acceptance': [entry['text'] for _, entry in rows if entry.get('disposition') == 'acceptance' and entry.get('target') == task_id]}
