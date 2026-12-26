#!/usr/bin/env python3
"""任务契约、范围、版本与原子写入。仅用标准库，不对自由文本作语义通过承诺。"""
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from workflow_data import digest, read_json

VERSION = '3.11.3'
SCHEMA_VERSION = 2
TASK_RE = re.compile(r'(?:M\d+-T\d{1,3}|R\d{1,3}-T\d{1,8})')
# handoff.wiring 与任务 wiring 共用的类别。
WIRING_KEYS = ('backendRoutes', 'container', 'frontendRoutes', 'buildPipeline', 'sharedTypes',
               'eventKinds', 'migrations', 'jobs', 'shellBridge', 'judgments')
# H12 的关键词表：任务标题/产出/验收命中即「疑似接线任务」，大小写不敏感
WIRING_HINT_RE = re.compile(r'路由|接口|端点|/api/|页面|挂到|挂进|路由表|service|服务|job|后台任务|事件|kind|迁移|migration|壳|bridge|判断|judgment|typesafe|置信|confidence', re.I)
SOURCE_EXCLUDES = {'_run', '图谱', '.obsidian'}
COMPILERS = ('handoff_contract.py', 'build_docs.py', 'packjoyu_ledger.py', 'compile_prompts.js', 'prompt_engine.js',
             'skill_requirements.json', 'skill_registry.py', 'review.py', 'maintain_docs.py',
             'workflow_data.py', 'workflow_state.py', 'install_project.py', 'stage.py',
             'check_stale.py', 'density_probe.js', 'style_probe.js', 'reader.css', 'reader.js', 'console.js',
             'typesafe_ask.py', 'read_context.py', 'github_stack.py', 'constraint_ledger.py', 'bridge.py', 'stage_collab.py', 'review_reply.py')


REQUIRED_SECTIONS = [
    # (编号, 名称, 关键词, 排除词)
    (1, "概述与目标", ["概述", "目标"], ["非目标"]),
    (2, "非目标", ["非目标"], []),
    (3, "术语表", ["术语", "词汇"], []),
    (4, "开发条件", ["开发条件", "前置"], []),
    (5, "技术栈", ["技术栈", "选型"], []),
    # 6 排在 7/8 之前且关键词含「架构」，不排除前后端就会在 06 缺失时认领 07
    (6, "系统架构与模块划分", ["架构", "模块划分"], ["前端", "后端"]),
    (7, "前端架构", ["前端架构", "前端框架", "前端"], []),
    (8, "后端架构", ["后端架构", "后端框架", "后端"], []),
    (9, "数据模型", ["数据模型", "数据结构"], []),
    (10, "接口约定", ["接口"], []),
    (11, "UI", ["UI", "界面"], []),
    (12, "UX", ["UX", "交互", "体验"], []),
    (13, "边界问题与异常处理", ["边界", "异常"], []),
    (14, "安全与权限", ["安全", "权限"], []),
    (15, "性能与容量假设", ["性能", "容量"], []),
    (16, "可观测性", ["可观测", "监控"], []),
    (17, "测试策略", ["测试"], []),
    (18, "部署与运维", ["部署", "运维", "发布"], []),
    (19, "模块任务拆分", ["任务拆分", "任务分解"], []),
    (20, "里程碑与交付顺序", ["里程碑", "交付顺序"], []),
    (21, "风险与未决事项", ["风险", "未决"], []),
    (22, "决策记录", ["决策记录"], []),
    (23, "变更记录", ["变更"], []),
    (24, "参考资料", ["参考"], []),
]

# 章节所属分组（多文件模式下的目录名），用于校验文件摆放
SECTION_GROUP = {
    1: "00-概览", 2: "00-概览", 3: "00-概览",
    4: "01-约束", 5: "01-约束",
    6: "02-设计", 7: "02-设计", 8: "02-设计", 9: "02-设计",
    10: "02-设计", 11: "02-设计", 12: "02-设计",
    13: "03-质量", 14: "03-质量", 15: "03-质量", 16: "03-质量", 17: "03-质量",
    18: "04-执行", 19: "04-执行", 20: "04-执行", 21: "04-执行",
    22: "05-附录", 23: "05-附录", 24: "05-附录",
}


def title_matches(title, kws, negs):
    t = title.lower()
    if any(n.lower() in t for n in negs):
        return False
    for k in kws:
        k = k.lower()
        if k.isascii():
            if re.search(r"(?<![a-z])" + re.escape(k) + r"(?![a-z])", t):
                return True
        elif k in t:
            return True
    return False


def split_table_row(line):
    """Cells of one Markdown table row; a backslash-escaped pipe stays in its cell without the backslash."""
    body = line.strip()
    if body.startswith('|'):
        body = body[1:]
    cells, current, index = [], [], 0
    while index < len(body):
        char = body[index]
        if char == '\\' and body[index + 1:index + 2] == '|':
            current.append('|')
            index += 2
            continue
        if char == '|':
            cells.append(''.join(current).strip())
            current = []
        else:
            current.append(char)
        index += 1
    tail = ''.join(current).strip()
    if tail or not cells:
        cells.append(tail)
    return cells


def parse_tables(text, raw=False, strict=False, source=''):
    """Tables of a Markdown text: each a list of rows, header first, separator rows dropped.

    raw=True yields (cells, original line) pairs. strict=True raises ValueError when a row
    has more cells than its header. An unescaped pipe inside a cell otherwise shifts every
    later column of that row without any error.
    """
    tables, current, width = [], [], 0
    for number, line in enumerate(text.split('\n'), 1):
        stripped = line.strip()
        if stripped.startswith('|'):
            cells = split_table_row(stripped)
            if all(re.fullmatch(r':?-{2,}:?', cell) for cell in cells if cell):
                continue
            if not current:
                width = len(cells)
            elif strict and len(cells) > width:
                raise ValueError('TABLE_COLUMN_OVERFLOW: %s第 %d 行有 %d 列，表头只有 %d 列；单元格里的竖线要写成 %s| ：%s'
                                 % (source + ' ' if source else '', number, len(cells), width, '\\', stripped[:80]))
            current.append((cells, line) if raw else cells)
        elif current:
            tables.append(current)
            current = []
    if current:
        tables.append(current)
    return tables


CAPABILITIES = {'frontend', 'backend', 'cli', 'desktop', 'docs', 'types', 'productJudgment'}
ROLES = {'impl', 'review', 'resume', 'bug', 'batch'}
HTTP_METHODS = {'GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS', 'TRACE', 'CONNECT'}
ENTRY_TYPES = {'menu', 'deepLink', 'embedded'}


def section_catalog(root):
    """Read authoritative sections once and validate filename identity without title reassignment."""
    root = Path(root)
    sections, units, issues = [], [], []
    required = {n: (name, kws, negs) for n, name, kws, negs in REQUIRED_SECTIONS}
    for path in sorted(root.rglob('*.md')):
        rel = path.relative_to(root)
        if any(part in SOURCE_EXCLUDES or part.startswith(('_', '.')) for part in rel.parts[:-1]):
            continue
        if path.name.lower() == '_moc.md':
            continue
        text = path.read_text(encoding='utf-8-sig')
        units.append({'file': rel.as_posix(), 'lines': text.splitlines()})
        match = re.fullmatch(r'(\d{1,2})[-_.](.+)\.md', path.name)
        if not match:
            continue
        num, title = int(match[1]), match[2].strip()
        section = {'num': num, 'title': title, 'body': text.strip(), 'start': 0,
                   'file': rel.as_posix(), 'group': rel.parts[0] if len(rel.parts) > 1 else '',
                   'version': digest(text)}
        sections.append(section)
        def invalid(code, msg):
            issues.append({'level': 'BLOCK', 'code': code, 'msg': msg, 'where': rel.as_posix(), 'section': num})
        if num not in required:
            invalid('SECTION_NUMBER_INVALID', '章节编号超出01–24：' + str(num))
        elif not title_matches(title, required[num][1], required[num][2]):
            invalid('SECTION_TITLE_MISMATCH', '章节 %d. 文件标题必须对应%s：%s' % (num, required[num][0], title))
        heading = re.search(r'^#\s+(.+)$', text, re.M)
        if heading:
            hm = re.fullmatch(r'(?:第\s*)?(\d{1,2})[.、\s]+(.+)', heading[1])
            heading_title = hm[2] if hm else heading[1]
            if hm and int(hm[1]) != num:
                invalid('SECTION_HEADING_MISMATCH', '章节 %d. 正文一级标题编号为%s' % (num, hm[1]))
            if num in required and not title_matches(heading_title, required[num][1], required[num][2]):
                invalid('SECTION_HEADING_MISMATCH', '章节 %d. 正文一级标题与文件不对应' % num)
    by_number = {}
    for section in sections:
        by_number.setdefault(section['num'], []).append(section)
    for num, matches in by_number.items():
        if len(matches) > 1:
            issues.append({'level': 'BLOCK', 'code': 'SECTION_DUPLICATE', 'msg': '章节 %d. 出现%d份声明' % (num, len(matches)),
                           'where': ', '.join(s['file'] for s in matches), 'section': num})
    return {'sections': sorted(sections, key=lambda x: (x['num'], x['file'])), 'units': units, 'issues': issues}


def section_reference(root, section, block):
    """Resolve one exact Markdown heading, including its children, to a versioned read contract."""
    if not isinstance(section, int) or not isinstance(block, str) or not block.strip():
        raise ValueError('SECTION_REFERENCE_INVALID: section与block必须明确')
    paths = source_file(root, section)
    if len(paths) != 1:
        raise ValueError('SECTION_SOURCE_MISSING: ' + str(section))
    text = paths[0].read_text(encoding='utf-8-sig')
    lines, headings, fence = text.splitlines(), [], None
    for index, line in enumerate(lines):
        marker = re.match(r'^ {0,3}(`{3,}|~{3,})', line)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and not line[marker.end():].strip():
                fence = None
            continue
        heading = re.match(r'^(#{1,6})\s+(.+?)\s*#*$', line) if fence is None else None
        if heading:
            headings.append((index, len(heading[1]), heading[2].strip()))
    selected = [h for h in headings if h[2] == block]
    if len(selected) != 1:
        raise ValueError('SECTION_BLOCK_INVALID: %s #%s匹配%d处' % (paths[0], block, len(selected)))
    start, level, _ = selected[0]
    end = next((i for i, size, _ in headings if i > start and size <= level), len(lines))
    content = '\n'.join(lines[start:end]).strip()
    return {'section': section, 'path': paths[0].relative_to(Path(root)).as_posix(),
            'block': block, 'version': digest(content), 'action': 'read', 'content': content}


def write_text(path, text):
    """内容不变则不碰 mtime。写入经登记写入器：记入所在事务的撤销日志，临时文件、fsync、replace。"""
    from workflow_data import _record_write, _write_bytes
    p = Path(path)
    if p.exists() and p.read_text(encoding='utf-8-sig') == text:
        return False
    data = text.encode('utf-8')
    _record_write(p, data)
    _write_bytes(p, data)
    return True


def write_json(path, value):
    return write_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n')


def input_hashes(root):
    root = Path(root)
    result = {}
    for p in sorted(root.rglob('*.md')):
        rel = p.relative_to(root)
        if any(part in SOURCE_EXCLUDES or part.startswith('.') for part in rel.parts[:-1]):
            continue
        if p.name == '_MOC.md':
            continue
        result[rel.as_posix()] = digest(p.read_text(encoding='utf-8-sig'))
    for name in ('presentation.json', 'task-contracts.json'):
        p = root / '_run' / name
        if p.exists():
            result['_run/' + name] = digest(read_json(p))
    # Track only declared rule sources selected by current task definitions.
    presentation = read_json(root / '_run/presentation.json', {})
    definitions = read_json(root / '_run/task-contracts.json', {})
    task_definitions = definitions.get('tasks', {}) if isinstance(definitions, dict) else {}
    handoff = presentation.get('handoff', {}) if isinstance(presentation, dict) else {}
    registry = handoff.get('ruleRegistry', []) if isinstance(handoff, dict) else []
    selected = set()
    if isinstance(task_definitions, dict):
        for definition in task_definitions.values():
            ids = definition.get('ruleIds', []) if isinstance(definition, dict) else []
            if isinstance(ids, list):
                selected.update(rule_id for rule_id in ids if isinstance(rule_id, str))
    # Normalized records with repair contracts are authoritative task sources.
    batches = root / '_run' / 'batch-records'
    if batches.is_dir():
        for path in sorted(batches.glob('*.json')):
            record = read_json(path)
            if not isinstance(record, dict) or record.get('schemaVersion') != SCHEMA_VERSION:
                raise ValueError('BATCH_SCHEMA_INVALID: ' + path.as_posix())
            if record.get('repairTasks'):
                result['_run/batch-records/' + path.name] = digest(record)
                for task in record['repairTasks']:
                    ids = task.get('ruleIds', []) if isinstance(task, dict) else []
                    if isinstance(ids, list):
                        selected.update(rule_id for rule_id in ids if isinstance(rule_id, str))
    if isinstance(registry, list):
        for rule in registry:
            if not isinstance(rule, dict) or rule.get('id') not in selected:
                continue
            source = rule.get('source')
            resolve_source(root, source)
            path = source['path']
            if path not in result:
                result[path] = digest((root / path).read_text(encoding='utf-8-sig'))
    return result


def compiler_hash():
    """生成器指纹只进 source_version / manifest / stale_reasons，提醒重跑 build；
    不进任务契约哈希——否则改一行生成器就让全部复核记录失配，逐任务重新 verify。"""
    here = Path(__file__).parent
    sources = {name: (here / name).read_text(encoding='utf-8-sig')
               for name in COMPILERS if (here / name).exists()}
    for extra in ('build_vault.py', 'scan_repo.py'):
        p = here / extra
        if not p.exists():
            p = here.parents[1] / ('obsidian-vault/scripts/' + extra)
        if p.exists():
            sources[extra] = p.read_text(encoding='utf-8-sig')
    return digest(sources)


def source_version(root):
    return digest({'inputs': input_hashes(root), 'compiler': compiler_hash()})


def source_file(root, section):
    catalog = section_catalog(root)
    errors = [i for i in catalog['issues'] if i.get('section') == section]
    if errors:
        raise ValueError('; '.join(i['code'] + ': ' + i['msg'] for i in errors))
    return [Path(root) / item['file'] for item in catalog['sections'] if item['num'] == section]


def ancestors(task_id, tasks):
    found, todo = set(), list(tasks.get(task_id, {}).get('deps', []))
    while todo:
        dep = todo.pop()
        if dep in found:
            continue
        found.add(dep)
        todo.extend(tasks.get(dep, {}).get('deps', []))
    return found - {task_id}


# PackJoyU App Router directories are literal segments in task paths, never patterns.
_APP_SEGMENTS = {'[locale]', '[slug]', '[category]', '[file]', '[id]', '[...nextauth]'}


def path_valid(path):
    return (isinstance(path, str) and bool(path) and path == path.strip()
            and '\\' not in path and not path.startswith('/')
            and not re.match(r'^[A-Za-z]:', path)
            and not any(part in ('.', '..', '') for part in path.rstrip('/').split('/'))
            and all(not any(ch in part for ch in '*?[]{}')
                    or (path.startswith('src/app/') and part in _APP_SEGMENTS)
                    for part in path.split('/')))


def under(path, scope):
    return path == scope or path.startswith(scope.rstrip('/') + '/')


def wiring_registry(ho):
    """handoff.wiring 归一成 {类别: [路径]}。未知类别由 analyze 报 H14；取值类型不对直接拒绝。"""
    raw = ho.get('wiring', {})
    if not isinstance(raw, dict):
        raise ValueError('handoff.wiring 必须是对象（类别 → 路径或路径数组）')
    registry = {}
    for key, value in raw.items():
        values = value if isinstance(value, list) else [value]
        if not all(isinstance(v, str) for v in values):
            raise ValueError('handoff.wiring.' + str(key) + ' 必须是路径或路径数组')
        registry[str(key)] = list(dict.fromkeys(values))
    return registry


def endpoint_identity(endpoint):
    if not isinstance(endpoint, dict):
        raise ValueError('INTERFACE_IDENTITY_REQUIRED: method/path对象必需')
    method = str(endpoint.get('method', '')).strip().strip('`').upper()
    path = str(endpoint.get('path', '')).strip().strip('`')
    if method not in HTTP_METHODS or not path.startswith('/') or any(c.isspace() for c in path):
        raise ValueError('INTERFACE_IDENTITY_INVALID: method与完整path必需')
    return method, path


def endpoint_paths(endpoints):
    """Endpoint identity retains method and the complete path."""
    return list(dict.fromkeys(endpoint_identity(e) for e in endpoints or []))


def mentions(text, path):
    return re.search(r'(?<![A-Za-z0-9_/.:{}%~\-])' + re.escape(path)
                     + r'(?![A-Za-z0-9_/.:{}%~\-])', text or '') is not None


def mentions_endpoint(text, identity):
    method, path = identity
    return re.search(r'(?<![A-Za-z])' + re.escape(method) + r'\s+`?' + re.escape(path)
                     + r'(?![A-Za-z0-9_/.:{}%~\-])', text or '', re.I) is not None


ENTRY_FACTS = ('id', 'path', 'entryType', 'parameters', 'visibility', 'permissions')
ENTRY_SECTIONS = {'routes': 7, 'pages': 11}


def entry_declaration_blocks(text):
    """Extract top-level entry-declarations fences; quoted fenced examples are not declarations."""
    blocks, token, capture, body = [], None, False, []
    for line in text.splitlines():
        marker = re.match(r'^ {0,3}(`{3,}|~{3,})(.*)$', line)
        if token is None:
            if marker:
                token = marker[1]
                capture = token[0] == '`' and marker[2].strip() == 'entry-declarations'
                body = []
            continue
        if marker and marker[1][0] == token[0] and len(marker[1]) >= len(token) and not marker[2].strip():
            if capture:
                blocks.append('\n'.join(body))
            token, capture, body = None, False, []
        elif capture:
            body.append(line)
    if capture:
        raise ValueError('unterminated entry-declarations fence')
    return blocks


def valid_entry_facts(value):
    """Required facts distinguish explicit empty values from absent declarations."""
    if not isinstance(value, dict):
        return ['entry object']
    missing = [key for key in ENTRY_FACTS if key not in value]
    identity = value.get('id')
    if not isinstance(identity, str) or not identity or identity != identity.strip():
        missing.append('nonempty stable id')
    kind = value.get('entryType')
    if kind not in ENTRY_TYPES:
        missing.append('entryType=menu/deepLink/embedded')
    path = value.get('path')
    if kind == 'embedded':
        if path is not None:
            missing.append('embedded path=null')
    elif not isinstance(path, str) or not path.strip():
        missing.append('nonempty path for menu/deepLink')
    if not isinstance(value.get('parameters'), (list, dict)):
        missing.append('parameters array/object')
    visibility = value.get('visibility')
    if not (isinstance(visibility, bool) or isinstance(visibility, (str, dict)) and bool(visibility)):
        missing.append('explicit visibility')
    if not isinstance(value.get('permissions'), (list, dict)):
        missing.append('permissions array/object')
    return list(dict.fromkeys(missing))


def source_entry_registry(root, issue):
    """Sections 07 and 11 are authoritative entry declarations; no prose inference or synthesis."""
    catalog = section_catalog(root)
    result = {'routes': {}, 'pages': {}}
    for kind, number in ENTRY_SECTIONS.items():
        sections = [section for section in catalog['sections'] if section['num'] == number]
        source = sections[0]['file'] if len(sections) == 1 else '%02d' % number
        if len(sections) != 1 or any(item.get('section') == number for item in catalog['issues']):
            issue('ENTRY_SOURCE_SECTION_INVALID', '章节 %d. 必须有唯一有效的%s声明源' % (number, kind), [], source=source)
            continue
        try:
            blocks = entry_declaration_blocks(sections[0]['body'])
            if len(blocks) != 1:
                raise ValueError('exactly one entry-declarations block is required, found %d' % len(blocks))
            declaration = json.loads(blocks[0])
            if (not isinstance(declaration, dict) or declaration.get('schemaVersion') != 2
                    or set(declaration) != {'schemaVersion', kind} or not isinstance(declaration[kind], list)):
                raise ValueError('schemaVersion=2 and explicit %s array are required' % kind)
        except (ValueError, TypeError) as exc:
            issue('ENTRY_SOURCE_FORMAT_INVALID', '章节 %d. %s' % (number, exc), [], source=source)
            continue
        for entry in declaration[kind]:
            invalid = valid_entry_facts(entry)
            if isinstance(entry, dict) and 'ownerTask' in entry:
                invalid.append('ownerTask belongs in handoff registry, not the source facts')
            if invalid:
                issue('ENTRY_SOURCE_FACT_INVALID', '章节 %d. %s声明无效：%s' % (number, kind, '/'.join(invalid)), [], source=source)
                continue
            identity = entry['id']
            if identity in result[kind]:
                issue('ENTRY_SOURCE_ID_DUPLICATE', '章节 %d. %s重复id：%s' % (number, kind, identity), [], source=source)
                continue
            result[kind][identity] = {'facts': entry, 'source': {'path': source,
                'block': 'entry-declarations/' + kind + '/' + identity, 'version': digest(entry)}}
    return result


def reconcile_entry_sources(root, registry, issue):
    source_registry = source_entry_registry(root, issue)
    for kind in ENTRY_SECTIONS:
        source_ids, registered_ids = set(source_registry[kind]), set(registry[kind])
        for identity in sorted(source_ids - registered_ids):
            source = source_registry[kind][identity]['source']['path']
            issue('ENTRY_REGISTRY_MISSING', kind + '/' + identity + '已在权威章节声明但handoff台账缺失', [], source=source)
        for identity in sorted(registered_ids - source_ids):
            owner = registry[kind][identity].get('ownerTask')
            issue('ENTRY_SOURCE_MISSING', kind + '/' + identity + '台账项没有对应权威章节声明', [owner] if owner else [], source='_run/presentation.json#handoff.' + kind)
        for identity in sorted(source_ids & registered_ids):
            declaration = source_registry[kind][identity]
            registered = {key: value for key, value in registry[kind][identity].items() if key != 'ownerTask'}
            if registered != declaration['facts']:
                fields = sorted(key for key in set(registered) | set(declaration['facts'])
                                if key not in registered or key not in declaration['facts'] or registered[key] != declaration['facts'][key])
                owner = registry[kind][identity].get('ownerTask')
                issue('ENTRY_SOURCE_FACT_MISMATCH', kind + '/' + identity + '章节与台账事实不一致：' + '/'.join(fields),
                      [owner] if owner else [], source=declaration['source']['path'])
    return source_registry


def entry_registry(handoff, tasks, definitions, issue):
    """Validate declaration ownership and reverse task references by stable IDs."""
    registry = {'pages': {}, 'routes': {}}
    for kind in registry:
        declarations = handoff.get(kind, [])
        if not isinstance(declarations, list):
            raise ValueError('handoff.' + kind + '必须为声明数组')
        for declaration in declarations:
            if not isinstance(declaration, dict) or not isinstance(declaration.get('id'), str) or not declaration['id'].strip():
                issue('ENTRY_ID_REQUIRED', kind + '声明缺稳定id', [])
                continue
            eid = declaration['id']
            if eid in registry[kind]:
                issue('ENTRY_ID_DUPLICATE', kind + '重复id：' + eid, [])
                continue
            registry[kind][eid] = declaration
            owner = declaration.get('ownerTask')
            if owner not in tasks:
                issue('ENTRY_OWNER_INVALID', kind + '/' + eid + '缺有效ownerTask', [])
            elif eid not in definitions.get(owner, {}).get(kind, []):
                issue('ENTRY_UNCOVERED', kind + '/' + eid + '未由ownerTask反向引用', [owner])
            if declaration.get('entryType') not in ENTRY_TYPES:
                issue('ENTRY_TYPE_INVALID', kind + '/' + eid + 'entryType必须为menu/deepLink/embedded', [owner] if owner else [])
            missing = [key for key in ('parameters', 'visibility', 'permissions') if key not in declaration]
            if missing:
                issue('ENTRY_CONTRACT_INCOMPLETE', kind + '/' + eid + '缺' + '/'.join(missing), [owner] if owner else [])
            if 'parameters' in declaration and not isinstance(declaration['parameters'], (list, dict)):
                issue('ENTRY_CONTRACT_INVALID', kind + '/' + eid + 'parameters必须为数组或对象', [owner] if owner else [])
            if 'visibility' not in declaration or declaration['visibility'] in (None, '', {}):
                issue('ENTRY_CONTRACT_INVALID', kind + '/' + eid + 'visibility必须明确', [owner] if owner else [])
            if kind == 'routes' and declaration.get('entryType') != 'embedded' and not declaration.get('path'):
                issue('ENTRY_PATH_REQUIRED', 'routes/' + eid + '缺path', [owner] if owner else [])
    for tid, definition in definitions.items():
        for kind in registry:
            refs = definition.get(kind, [])
            if not isinstance(refs, list) or not all(isinstance(x, str) for x in refs):
                raise ValueError(tid + ' ' + kind + '必须为稳定ID数组')
            for eid in refs:
                if eid not in registry[kind]:
                    issue('ENTRY_REFERENCE_INVALID', tid + '引用不存在的' + kind + '/' + eid, [tid])
                    continue
                owner = registry[kind][eid].get('ownerTask')
                if owner in tasks and owner != tid and tid not in ancestors(owner, tasks):
                    issue('ENTRY_DEPENDENCY_MISSING', owner + '未依赖入口辅助任务' + tid, [owner, tid])
    return registry


def read_source(root, source):
    """Read the block a rule cites. Returns (value, facts); facts hold the kind and, for Markdown, the 1-based line range."""
    if not isinstance(source, dict) or not all(isinstance(source.get(k), str) and source[k] for k in ('path', 'block')):
        raise ValueError('SOURCE_REFERENCE_INCOMPLETE')
    relative = source['path']
    if not path_valid(relative):
        raise ValueError('SOURCE_PATH_INVALID: ' + str(relative))
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if root not in path.parents or not path.is_file():
        raise ValueError('SOURCE_FILE_MISSING: ' + relative)
    if path.suffix.lower() == '.json':
        value = read_json(path)
        for key in source['block'].split('.'):
            if not isinstance(value, dict) or key not in value:
                raise ValueError('SOURCE_BLOCK_MISSING: ' + relative + '#' + source['block'])
            value = value[key]
        return value, {'kind': 'json'}
    text = path.read_text(encoding='utf-8-sig')
    heads, fence = [], None
    for match in re.finditer(r'^.*$', text, re.M):
        line = match[0]
        marker = re.match(r'^ {0,3}(`{3,}|~{3,})', line)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and not line[marker.end():].strip():
                fence = None
            continue
        heading = re.match(r'^(#{1,6})\s+(.+?)\s*#*$', line) if fence is None else None
        if heading:
            heads.append((match.start(), len(heading[1]), heading[2].strip()))
    found = [h for h in heads if h[2] == source['block']]
    if not found:
        titles = [h[2] for h in heads]
        raise ValueError('SOURCE_BLOCK_INVALID: ' + relative + '#' + source['block'] + ' 没有这个标题；该文件的标题：'
                         + '、'.join(titles[:20]) + ('…' if len(titles) > 20 else ''))
    if len(found) > 1:
        raise ValueError('SOURCE_BLOCK_INVALID: ' + relative + '#' + source['block'] + ' 标题重名，出现 %d 次；区块标题必须唯一' % len(found))
    offset, level, _ = found[0]
    end = next((i for i, size, _ in heads if i > offset and size <= level), len(text))
    value = text[offset:end].strip()
    first = text.count('\n', 0, offset) + 1
    return value, {'kind': 'markdown', 'lines': [first, first + value.count('\n')]}


def source_version_of(root, source):
    """The version a rule must register for this source: the digest of the cited value, not of the file."""
    value, facts = read_source(root, source)
    return dict(path=source['path'], block=source['block'], version=digest(value), **facts)


def resolve_source(root, source):
    """Read one declared source block and verify its exact current version."""
    if not isinstance(source, dict) or not all(source.get(k) for k in ('path', 'block', 'version')):
        raise ValueError('SOURCE_REFERENCE_INCOMPLETE')
    value, _ = read_source(root, source)
    actual = digest(value)
    if actual != source['version']:
        raise ValueError('SOURCE_VERSION_MISMATCH: ' + source['path'] + '#' + source['block']
                         + ' 登记 ' + str(source['version']) + ' 当前 ' + actual)
    return value


def selected_rules(root, handoff, definition, capabilities, task_id, issue):
    registry, selected = {}, []
    raw = handoff.get('ruleRegistry', [])
    if not isinstance(raw, list):
        raise ValueError('handoff.ruleRegistry必须为数组')
    for rule in raw:
        if not isinstance(rule, dict) or not isinstance(rule.get('id'), str):
            issue('RULE_ID_REQUIRED', 'ruleRegistry缺稳定id', [])
            continue
        if rule['id'] in registry:
            issue('RULE_ID_DUPLICATE', '重复规则' + rule['id'], [])
        registry[rule['id']] = rule
    if 'ruleIds' not in definition:
        issue('RULE_SELECTION_REQUIRED', task_id + '必须显式声明ruleIds数组', [task_id])
    ids = definition.get('ruleIds', [])
    if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
        raise ValueError(task_id + ' ruleIds必须为规则ID数组')
    for rid in dict.fromkeys(ids):
        rule = registry.get(rid)
        if rule is None:
            issue('RULE_REFERENCE_INVALID', task_id + '缺规则' + rid, [task_id])
            continue
        source = rule.get('source')
        missing = [k for k in ('roles', 'action', 'text', 'capabilities', 'source') if k not in rule]
        if missing or not isinstance(source, dict) or not all(source.get(k) for k in ('path', 'block', 'version')):
            issue('RULE_CONTRACT_INCOMPLETE', task_id + '规则' + rid + '缺适用条件或版本来源', [task_id])
            continue
        if not isinstance(rule['roles'], list) or not rule['roles'] or not set(rule['roles']) <= ROLES:
            issue('RULE_ROLE_INVALID', task_id + '规则' + rid + '角色非法', [task_id])
            continue
        if not isinstance(rule['capabilities'], list) or not set(rule['capabilities']) <= CAPABILITIES:
            issue('RULE_CAPABILITY_INVALID', task_id + '规则' + rid + '能力条件非法', [task_id])
            continue
        if rule['capabilities'] and not set(rule['capabilities']).intersection(capabilities):
            issue('RULE_NOT_APPLICABLE', task_id + '规则' + rid + '与声明能力不匹配', [task_id])
            continue
        try:
            resolve_source(root, source)
        except ValueError as exc:
            issue('RULE_SOURCE_INVALID', task_id + '规则' + rid + '：' + str(exc), [task_id])
            continue
        selected.append(rule)
    return selected


def with_local_config(root, presentation):
    """Presentation with this machine's overrides applied in memory.

    presentation.json is tracked and must not name directories of one machine. Skill roots that exist
    only here go into the untracked _run/local-config.json as {"skillRoots": [...]}; a leading ~ is
    expanded when the roots are searched.
    """
    local = read_json(Path(root) / '_run/local-config.json', {}) or {}
    roots = local.get('skillRoots') if isinstance(local, dict) else None
    if not roots or not isinstance(presentation, dict):
        return presentation
    merged = dict(presentation)
    merged['handoff'] = dict(presentation.get('handoff') or {}, skillRoots=roots)
    return merged


def absolute_notation(path):
    """Whether a path string is machine-specific: POSIX absolute, a drive path, or written with backslashes."""
    return isinstance(path, str) and (path.startswith('/') or chr(92) in path or bool(re.match('^[A-Za-z]:', path)))


HASH_MIGRATIONS = '_run/contract-hash-migrations.json'


def contract_semantics(context):
    """The part of a task context that its reviews and bindings are bound to."""
    task, design = context['task'], context.get('design') or {}
    frontend = any(name in context['capabilities'] for name in ('frontend', 'desktop'))
    return {'task': {key: task.get(key) for key in ('id', 'deps', 'input', 'output', 'accept', 'edges')},
            'edges': context['edges'], 'effectivePaths': context['effectivePaths'], 'definition': context['definition'],
            'capabilities': context['capabilities'], 'acceptanceStage': context['acceptanceStage'],
            'integrationTask': context['integrationTask'], 'rules': context['rules'], 'sections': context['sections'],
            'pages': context['pages'], 'routes': context['routes'], 'interfaces': context['interfaces'],
            'wiring': context.get('wiring'),
            'design': {key: design.get(key) for key in ('register', 'style', 'spacing')} if frontend else None}


def hash_equivalents(root):
    """Contract hashes recorded before 2.1.0, mapped by an explicit migration to the hashes that replaced them."""
    value = read_json(Path(root) / HASH_MIGRATIONS, {}) or {}
    return {task: {item['from']: item['to'] for item in items}
            for task, items in (value.get('tasks') or {}).items()}


def _task_architecture(raw_arch, capabilities):
    """Select the handoff.architecture slices applicable to a task's capabilities without altering contract_semantics."""
    if not isinstance(raw_arch, dict) or not raw_arch:
        return {}
    caps = set(capabilities or ())
    has_fe = any(c in caps for c in ('frontend', 'desktop'))
    has_be = any(c in caps for c in ('backend', 'cli', 'data', 'worker')) or (not has_fe and bool(caps - {'docs'}))
    out = {}
    if raw_arch.get('shared'):
        out['shared'] = raw_arch['shared']
    if has_fe and raw_arch.get('frontend'):
        out['frontend'] = raw_arch['frontend']
    if has_be and raw_arch.get('backend'):
        out['backend'] = raw_arch['backend']
    return out


def analyze(root, tasks, pres, edges=None, endpoints=None, repair_contracts=None):
    """可确定的关系作阻断；缺少结构化约束不编造通过，交逐任务语义复核。
    H12（疑似接线任务未列注册点）与 H13（消费端点但提供方不在前置）是 WARN，不锁派发；
    H14（wiring 未知类别）阻断。endpoints 是 10 节接口总表，缺省时不做 H13。"""
    root = Path(root)
    by_id = {t['id']: t for t in tasks}
    # Many PackJoyU tasks cite the same sections. Only share the immutable text during this analysis.
    section_reads = {}
    if not isinstance(pres, dict):
        raise ValueError('presentation.json 必须是对象')
    ho = pres.get('handoff') or {}
    if not isinstance(ho, dict):
        raise ValueError('handoff 必须是对象')
    if not isinstance(ho.get('taskPaths', {}), dict):
        raise ValueError('handoff.taskPaths 必须是任务 ID 到路径数组的对象')
    config = read_json(root / '_run/task-contracts.json', {})
    if not isinstance(config, dict) or config.get('schemaVersion') != SCHEMA_VERSION:
        raise ValueError('SCHEMA_MIGRATION_REQUIRED: task-contracts.json schemaVersion必须为2，先执行显式迁移')
    definitions = config.get('tasks') or {}
    if not isinstance(definitions, dict):
        raise ValueError('task-contracts.json tasks 必须是对象')
    definitions = dict(definitions)
    for tid, spec in (repair_contracts or {}).items():
        if tid in definitions:
            raise ValueError('返工任务与 task-contracts.json ID 冲突：' + tid)
        definitions[tid] = spec
    edge_map = {e['id']: e for e in (edges or [])}
    issues, contexts, paths, owners, direct = [], {}, {}, {}, {}
    registry = wiring_registry(ho)
    api_index = {endpoint_identity(e): dict(e, method=endpoint_identity(e)[0], path=endpoint_identity(e)[1]) for e in endpoints or []}

    def issue(code, text, ids, level='BLOCK', source=None):
        issues.append({'level': level, 'code': code, 'msg': text,
                       'where': source or ', '.join(ids), 'taskIds': ids,
                       'subjectId': ids[0] if ids else 'project',
                       'missing': text, 'source': source or '_run/task-contracts.json',
                       'retry': 'maintain_docs.py build'})

    for tid in sorted(set(definitions) - set(by_id)):
        issue('H01', '契约引用了不存在的任务 ' + tid, [tid])
    for key in sorted(set(registry) - set(WIRING_KEYS)):
        issue('H14', 'wiring 未知类别 ' + key + '（handoff.wiring 只允许 ' + '/'.join(WIRING_KEYS) + '）', [])
    registry_files = []
    for key in sorted(registry):
        for p in registry[key]:
            if not path_valid(p):
                issue('H03', 'handoff.wiring.' + key + ' 范围须为无通配符的仓库相对路径：' + str(p), [])
            elif key in WIRING_KEYS and p not in registry_files:
                registry_files.append(p)
    issues.extend(section_catalog(root)['issues'])
    providers_of = {}
    for identity in api_index:
        providers_of[identity] = [t['id'] for t in tasks if mentions_endpoint(t.get('output', ''), identity)]
    for tid, spec in definitions.items():
        if not isinstance(spec, dict):
            raise ValueError(tid + ' 契约必须是对象')
        for key in ('provides', 'requires', 'supportPaths', 'outputPaths', 'sectionRefs', 'wiring', 'capabilities', 'interfaces'):
            if key in spec and not isinstance(spec[key], list):
                raise ValueError(tid + ' ' + key + ' 必须是数组')
        if not all(isinstance(c, str) for c in spec.get('wiring', [])):
            raise ValueError(tid + ' wiring 必须是类别字符串数组')
        if spec.get('stage') not in (None, 'primitive', 'integration'):
            raise ValueError(tid + ' stage 只允许 primitive/integration')
        if 'integrationTask' in spec and not isinstance(spec['integrationTask'], str):
            raise ValueError(tid + ' integrationTask 必须是任务 ID')
        for interface in spec.get('interfaces', []):
            identity = endpoint_identity(interface)
            if identity in providers_of and interface.get('role') == 'provide' and tid not in providers_of[identity]:
                providers_of[identity].append(tid)
        for cap in spec.get('provides', []):
            if not isinstance(cap, str):
                raise ValueError(tid + ' provides 必须是字符串数组')
            owners.setdefault(cap, []).append(tid)
    entries = entry_registry(ho, by_id, definitions, issue)
    entry_sources = reconcile_entry_sources(root, entries, issue)
    for cap, ids in owners.items():
        if len(ids) > 1:
            issue('H02', '能力 ' + cap + ' 有多个提供方；必须指定唯一归属', ids)
    for t in tasks:
        tid, module = t['id'], t.get('module', '')
        spec = definitions.get(tid, {})
        declared = (ho.get('taskPaths') or {}).get(tid, [])
        support = spec.get('supportPaths', [])
        if not isinstance(declared, list) or not isinstance(support, list):
            raise ValueError(tid + ' taskPaths/supportPaths 必须是数组')
        effective = []
        for p in declared + support:
            if not path_valid(p):
                issue('H03', tid + ' 范围须为无通配符的仓库相对路径：' + str(p), [tid])
            elif p not in effective:
                effective.append(p)
        # 任务声明的接线类别：对应注册点并入有效范围（来源 wiring），并进契约 context
        wired = {}
        for cat in spec.get('wiring', []):
            if cat not in WIRING_KEYS:
                issue('H14', tid + ' wiring 未知类别 ' + cat + '（只允许 ' + '/'.join(WIRING_KEYS) + '）', [tid])
            elif not registry.get(cat):
                issue('H14', tid + ' wiring 类别 ' + cat + ' 未在 handoff.wiring 登记非空路径', [tid])
            else:
                wired[cat] = list(registry[cat])
                for p in registry[cat]:
                    if path_valid(p) and p not in effective:
                        effective.append(p)
        paths[tid] = sorted(effective)
        if not effective:
            issue('H04', tid + ' 未声明有效改动路径', [tid])
        closure = ancestors(tid, by_id)
        suppliers = {dep for dep in t.get('deps', []) if dep in by_id}
        if registry_files and not spec.get('wiring'):
            hint_text = ' '.join((t.get('title', ''), t.get('output', ''), t.get('accept', '')))
            hits = sorted(set(m.group(0).lower() for m in WIRING_HINT_RE.finditer(hint_text)))
            if hits and not any(under(w, s) for w in registry_files for s in effective):
                issue('H12', tid + ' 疑似接线任务未列注册点（命中：' + '、'.join(hits) + '）', [tid], 'WARN')
        explicit_interfaces = spec.get('interfaces', [])
        interface_ids = set()
        for interface in explicit_interfaces:
            identity = endpoint_identity(interface)
            if identity not in api_index:
                issue('INTERFACE_REFERENCE_INVALID', tid + '引用不存在的接口' + ' '.join(identity), [tid])
            elif interface.get('role') not in ('provide', 'consume'):
                issue('INTERFACE_ROLE_REQUIRED', tid + '接口声明必须指定provide/consume', [tid])
            else:
                interface_ids.add(identity)
        use_text = ' '.join(str(t.get(k, '')) for k in ('title', 'input', 'output', 'accept'))
        interface_ids.update(identity for identity in api_index if mentions_endpoint(use_text, identity))
        for identity in interface_ids:
            providers = providers_of.get(identity, [])
            if tid not in providers:
                suppliers.update(providers)
            if tid not in providers and providers and not any(provider in closure for provider in providers):
                issue('H13', tid + '消费端点' + ' '.join(identity) + '但提供方' + providers[0] + '不在前置', [tid], 'WARN')
        # 输入列是已声明的供给；产出/验收提到的未来消费者不自动变成依赖。
        required = [{'task': x} for x in sorted(set(TASK_RE.findall(t.get('input', ''))) - {tid})]
        # A repair task states its prerequisites in the required `depends-on` field; its `input` is free text the wrap-up
        # model wrote, so a task id mentioned there (often a downstream task, as background) is context, not a prerequisite.
        if t.get('repair'):
            required = [dict(x, inferred=True) for x in required]
        required += spec.get('requires', [])
        for req in required:
            if isinstance(req, str):
                req = {'task': req}
            if not isinstance(req, dict):
                raise ValueError(tid + ' requires 只接受任务 ID 或 task/capability 对象')
            provider = req.get('task')
            if req.get('inferred') and (provider not in by_id or provider not in closure):
                issue('H05', tid + ' 的 input 提到 ' + str(provider) + '，但它不在 depends-on 中，按上下文处理，不作前置', [tid], 'WARN')
                continue
            cap = req.get('capability')
            if not provider and cap and len(owners.get(cap, [])) == 1:
                provider = owners[cap][0]
            if provider in by_id:
                suppliers.add(provider)
            if provider != tid and (provider not in by_id or provider not in closure):
                issue('H05', tid + ' 缺少能力前置 ' + str(provider or cap), [tid])
            if cap and provider not in owners.get(cap, []):
                issue('H06', tid + ' 的能力 ' + cap + ' 未由 ' + str(provider) + ' 提供', [tid])
        if not all(isinstance(p, str) for p in spec.get('outputPaths', [])):
            raise ValueError(tid + ' outputPaths 必须为字符串数组')
        outputs = list(spec.get('outputPaths', []))
        # 只提取完整路径，绝不靠模块编号猜目录。
        outputs += re.findall(r'`((?:packages/|\.github/)[^`\s]+)`', t.get('output', ''))
        for p in sorted(set(outputs)):
            if not path_valid(p):
                issue('H07', tid + ' 产出路径非法：' + p, [tid])
            elif not p.endswith('/') and not any(under(p, s) for s in effective):
                issue('H08', tid + ' 产出文件未包含在有效范围：' + p, [tid])
            elif p in spec.get('outputPaths', []) and not any(under(p, s) for s in effective):
                issue('H08', tid + ' 结构化产出路径未包含在有效范围：' + p, [tid])
        integration = spec.get('integrationTask')
        if spec.get('stage') == 'primitive' and not integration:
            issue('H09', tid + ' 原语阶段必须指定后续集成验收任务', [tid])
        if integration and t.get('repair'):
            # An overlay repair task is not in the 19 节 graph, so its integration owner cannot depend on it there: the
            # owner only has to exist, and the scheduler makes the owner wait for the repair (prompt_engine.js waitingOn).
            if integration not in by_id or integration == tid:
                issue('H10', tid + ' 集成任务不存在：' + integration, [tid])
        elif integration and (integration not in by_id or tid not in ancestors(integration, by_id)):
            issue('H10', tid + ' 集成任务不存在或没有依赖该原语：' + integration, [tid])
        capabilities = spec.get('capabilities')
        if not isinstance(capabilities, list) or not capabilities or not all(isinstance(c, str) for c in capabilities):
            issue('CAPABILITY_REQUIRED', tid + '必须声明非空capabilities', [tid])
            capabilities = []
        elif not set(capabilities) <= CAPABILITIES:
            issue('CAPABILITY_INVALID', tid + '含未知capabilities：' + '/'.join(sorted(set(capabilities) - CAPABILITIES)), [tid])
        capabilities = list(dict.fromkeys(capabilities))
        selected_entries = {kind: [dict(entries[kind][eid], declarationSource=entry_sources[kind].get(eid, {}).get('source'))
                                  for eid in spec.get(kind, []) if eid in entries[kind]] for kind in entries}
        if any(selected_entries.values()) and 'frontend' not in capabilities:
            capabilities.append('frontend')
        fe = any(name in capabilities for name in ('frontend', 'desktop'))
        refs = []
        for ref in spec.get('sectionRefs', []):
            try:
                if not isinstance(ref, dict):
                    raise ValueError('sectionRefs条目必须为section/block对象')
                number, block = ref.get('section'), ref.get('block')
                if type(number) is not int or not isinstance(block, str):
                    raise ValueError('SECTION_REFERENCE_INVALID: section与block必须明确')
                key = (number, block)
                if key not in section_reads:
                    section_reads[key] = section_reference(root, number, block)
                refs.append(dict(section_reads[key]))
            except ValueError as exc:
                issue('SECTION_REFERENCE_INVALID', tid + ' ' + str(exc), [tid])
        rules = selected_rules(root, ho, spec, capabilities, tid, issue)
        section_sources = {ref['path'] + '#' + ref['block']: ref['version'] for ref in refs}
        contexts[tid] = {'task': t, 'taskId': tid, 'effectivePaths': paths[tid], 'definition': spec,
                         'edges': [edge_map[e] for e in t.get('edges', []) if e in edge_map],
                         'sections': section_sources, 'sectionRefs': refs,
                         'capabilities': capabilities, 'pages': selected_entries['pages'], 'routes': selected_entries['routes'],
                         'interfaces': [api_index[key] for key in sorted(interface_ids)],
                         'acceptanceStage': spec.get('stage', 'integration'), 'integrationTask': integration,
                         'rules': rules, 'architecture': _task_architecture(ho.get('architecture'), capabilities), 'design': ho.get('design') if fe else None,
                         'module': module, 'project': pres.get('project'),
                         'handoff': {k: ho.get(k) for k in ('stack', 'docsPath', 'repo', 'branchPrefix', 'mainBranch')},
                         'skills': (ho.get('taskSkills') or {}).get(tid, [])}
        contexts[tid]['sourceVersion'] = digest({'sections': section_sources, 'rules': rules,
                                                'entries': selected_entries, 'interfaces': contexts[tid]['interfaces']})
        direct[tid] = sorted(suppliers - {tid})
        # 注册点仅进入实际使用该类别的任务上下文。
        if wired:
            contexts[tid]['wiring'] = wired
    def surface(tid):
        """What a task hands to its consumers: capabilities, output paths, interfaces it provides, entries it owns."""
        spec = definitions.get(tid, {})
        return {'provides': sorted(spec.get('provides', [])), 'outputPaths': sorted(spec.get('outputPaths', [])),
                'interfaces': [api_index[identity] for identity in sorted(api_index) if tid in providers_of.get(identity, [])],
                'pages': sorted(eid for eid, entry in entries['pages'].items() if entry.get('ownerTask') == tid),
                'routes': sorted(eid for eid, entry in entries['routes'].items() if entry.get('ownerTask') == tid)}

    surfaces = {tid: digest(surface(tid)) for tid in contexts}
    legacy = {tid: digest(context) for tid, context in contexts.items()}
    contracts = {}
    for tid, context in contexts.items():
        # hash：任务自己的语义字段，加直接供给方的对外面。上游改验收文字而对外面不变时，下游的记录仍然有效；
        # 项目名、技术栈描述、标题、工期、追加技能这类展示字段只进 packageHash。
        # legacyHash 是 2.0.x 的算法（整段上下文加全部祖先的整段上下文），只用于识别和迁移旧记录。
        supplied = {dep: surfaces[dep] for dep in direct[tid] if dep in surfaces}
        contracts[tid] = {'hash': digest({'contract': contract_semantics(context), 'suppliers': supplied}),
                          'packageHash': digest({'context': context, 'suppliers': supplied}),
                          'legacyHash': digest({'context': context, 'providers': {
                              dep: legacy[dep] for dep in sorted(ancestors(tid, by_id)) if dep in legacy}}),
                          'suppliers': direct[tid], 'effectivePaths': paths[tid], 'context': context}
    return {'version': VERSION, 'schemaVersion': SCHEMA_VERSION, 'sourceVersion': source_version(root),
            'contracts': contracts, 'issues': issues, 'effectivePaths': paths}


EVIDENCE_LOCATOR = re.compile(
    r'[A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8}(?::\d+)?|\d{1,2}\s*节|§\s*\d|E-\d{1,3}|(?:M\d+|R\d{1,3})-T\d|https?://|#\S|退出码\s*\d|exit(?: code)?\s*\d', re.I)


def evidence_located(text):
    """Whether an evidence entry points at something checkable.

    Accepted locators: a file (optionally with :line), a section or record ID, a URL,
    a #block, or a command with its exit code. Applied when a record is written;
    records already stored are not re-judged.
    """
    return isinstance(text, str) and bool(EVIDENCE_LOCATOR.search(text))


def readiness(root, analysis, structural=None):
    records = read_json(Path(root) / '_run/task-reviews.json', {})
    if not isinstance(records, dict):
        raise ValueError('REVIEW_RECORD_INVALID: task-reviews必须为任务ID对象')
    checks = {}
    for tid, contract in analysis['contracts'].items():
        ctx = contract.get('context') or {}
        is_ui_task = (any(c in (ctx.get('capabilities') or ()) for c in ('frontend', 'desktop'))
                      or bool(ctx.get('pages') or ctx.get('routes')))
        errors = [i['msg'] for i in analysis['issues'] if i['level'] == 'BLOCK'
                  and (not i.get('taskIds') or tid in i['taskIds'])]
        for i in (structural or []):
            if i.get('level') != 'BLOCK' or i['msg'] in errors:
                continue
            scoped = i.get('taskIds')
            if scoped:
                if tid in scoped:
                    errors.append(i['msg'])
            elif i.get('code') != 'X24' or is_ui_task:
                errors.append(i['msg'])
        # WARN（H12/H13/S7 X24）只进 reasons 提醒审查方，不进 blockers、不锁派发
        warnings = [i['msg'] for i in analysis['issues'] if tid in i.get('taskIds', []) and i['level'] == 'WARN']
        warnings += [i['msg'] for i in (structural or []) if i.get('level') == 'WARN'
                     and tid in (i.get('taskIds') or ()) and i['msg'] not in warnings]
        record = records.get(tid, {})
        if not isinstance(record, dict):
            raise ValueError('REVIEW_RECORD_INVALID: ' + tid)
        if record.get('contractHash') and record['contractHash'] == contract.get('legacyHash') != contract['hash']:
            raise ValueError('HASH_MIGRATION_REQUIRED: ' + tid + ' 的契约审查记录用的是 2.1.0 之前的契约哈希；'
                             '先执行 node DOCS/_run/run.js maintain_docs.py DOCS migrate --root PROJECT --transaction ID，迁移前有效的记录保持有效')
        evidence = record.get('evidence')
        evidence_valid = (isinstance(evidence, list) and bool(evidence)
                          and all(isinstance(value, str) and value.strip() and value.strip().lower() not in ('todo', 'none', 'pending') for value in evidence))
        verified = (record.get('contractHash') == contract['hash'] and record.get('verdict') == 'pass'
                    and evidence_valid)
        current_record = record.get('contractHash') == contract['hash']
        verdict = record.get('verdict', 'pending') if current_record else 'pending'
        if verdict not in ('pending', 'pass', 'revise'):
            errors.append('任务契约审查结论非法：' + str(verdict))
        if current_record and verdict in ('pass', 'revise') and not evidence_valid:
            errors.append('REVIEW_EVIDENCE_INVALID：当前审查必须具有非空真实证据数组')
        if verdict == 'revise':
            errors.append('当前契约审查要求返工：' + ('; '.join(evidence) if evidence_valid else '证据格式无效'))
        checks[tid] = {'ready': verified and not errors, 'contractHash': contract['hash'],
                       'semanticVerdict': verdict, 'implementationEligible': not errors,
                       'granularity': granularity_diagnostic(contract['context'], record.get('granularity')),
                       'blockers': list(errors),
                       'reasons': (list(errors) or ([] if verified else ['任务契约待语义复核；可在当前审查内完成，无需重跑生成流程'])) + warnings}
    return checks



def task_clauses(context):
    """Stable coverage IDs for every original semantic clause, including inputs and outputs."""
    task, definition = context.get('task', {}), context.get('definition', {})
    def fragments(value):
        return [part.strip() for part in re.split(r'(?:<br\s*/?>|[;；\n])', str(value or '')) if part.strip()]
    groups = {'inputs': fragments(task.get('input')), 'outputs': fragments(task.get('output')),
              'acceptance': fragments(task.get('accept')), 'boundaries': context.get('edges', []),
              'paths': context.get('effectivePaths', []), 'provides': definition.get('provides', []),
              'requires': definition.get('requires', []),
              'wiring': [{'category': k, 'paths': v} for k, v in sorted(context.get('wiring', {}).items())],
              'skills': context.get('skills', []), 'integrationEvidence': definition.get('integrationEvidence', []),
              'interfaces': context.get('interfaces', []), 'rules': context.get('rules', []),
              'sectionRefs': context.get('sectionRefs', []),
              'entries': [dict({'kind': kind}, **{key: value for key, value in entry.items() if key != 'ownerTask'})
                          for kind in ('pages', 'routes') for entry in context.get(kind, [])]}
    return [{'id': '%s:%d' % (category, index), 'category': category, 'value': value}
            for category, values in groups.items() for index, value in enumerate(values)]


def granularity_diagnostic(context, record):
    """Validate reviewer semantic evidence; text length never produces a split decision."""
    required = ('independentObjectives', 'acceptanceBoundaries', 'sharedInvariants', 'evidence')
    record = record if isinstance(record, dict) else {}
    missing = [key for key in required if key not in record]
    for key in ('independentObjectives', 'acceptanceBoundaries', 'sharedInvariants', 'evidence'):
        if key in record and (not isinstance(record[key], list) or not all(isinstance(x, str) and x.strip() for x in record[key])):
            missing.append(key)
    if record.get('diagnostic') not in ('keep', 'split', 'insufficient_data'):
        missing.append('diagnostic')
    if not record.get('evidence'):
        missing.append('evidence')
    diagnostic = 'insufficient_data' if missing else record['diagnostic']
    if diagnostic == 'split' and (len(record['independentObjectives']) < 2 or len(record['acceptanceBoundaries']) < 2):
        diagnostic = 'insufficient_data'
        missing.append('independentObjectives/acceptanceBoundaries require two independent owners')
    return {'taskId': context.get('task', {}).get('id'), 'diagnostic': diagnostic,
            'missing': sorted(set(missing)), 'evidence': record.get('evidence', []),
            'splitAuthorized': False, 'semanticSplit': diagnostic == 'split'}


def validate_split_coverage(original, children, coverage):
    expected = {clause['id']: clause for clause in task_clauses(original)}
    targets = {tid: {c['id']: c for c in task_clauses(ctx)} for tid, ctx in children.items()}
    issues, mapped = [], {}
    if not isinstance(coverage, list):
        raise ValueError('SPLIT_COVERAGE_INVALID: coverage必须为数组')
    for item in coverage:
        if not isinstance(item, dict):
            raise ValueError('SPLIT_COVERAGE_INVALID: coverage条目必须为对象')
        source = item.get('sourceId')
        owner, target = item.get('ownerTask'), item.get('targetId')
        if source in mapped:
            issues.append({'code': 'SPLIT_OWNER_DUPLICATE', 'sourceId': source})
        mapped[source] = item
        if source not in expected or owner not in targets or target not in targets.get(owner, {}):
            issues.append({'code': 'SPLIT_REFERENCE_INVALID', 'sourceId': source})
        elif expected[source]['category'] != targets[owner][target]['category'] or expected[source]['value'] != targets[owner][target]['value']:
            issues.append({'code': 'SPLIT_CLAUSE_CHANGED', 'sourceId': source})
    for source in sorted(set(expected) - set(mapped)):
        issues.append({'code': 'SPLIT_OWNER_MISSING', 'sourceId': source})
    return {'status': 'fail' if issues else 'pass', 'issues': issues, 'clauses': len(expected)}


def split_cost_comparison(original, candidate):
    """Compute all six cost measures from same-generator output and bound action lists."""
    if not original.get('generatorVersion') or original.get('generatorVersion') != candidate.get('generatorVersion'):
        raise ValueError('SPLIT_GENERATOR_MISMATCH: 两版必须使用同一生成器版本')
    def measure(bundle):
        tasks = bundle.get('tasks')
        if not isinstance(tasks, list) or not tasks:
            raise ValueError('SPLIT_TASKS_REQUIRED')
        task_ids, actions, dependencies, lengths, total = set(), {}, set(), [], 0
        for task in tasks:
            if not isinstance(task, dict) or not task.get('id') or task['id'] in task_ids:
                raise ValueError('SPLIT_TASK_ID_INVALID')
            task_ids.add(task['id'])
            if not all(isinstance(task.get(key), str) and task[key] for key in ('implementation', 'review')):
                raise ValueError('SPLIT_PROMPTS_REQUIRED')
            if not isinstance(task.get('dependencies'), list) or not isinstance(task.get('actions'), list):
                raise ValueError('SPLIT_ACTIONS_REQUIRED')
            lengths.append(len(task['implementation']))
            total += len(task['implementation']) + len(task['review'])
            for dependency in task['dependencies']:
                if not isinstance(dependency, str) or not dependency:
                    raise ValueError('SPLIT_DEPENDENCY_INVALID')
                dependencies.add((task['id'], dependency))
            kinds = set()
            for action in task['actions']:
                if not isinstance(action, dict) or action.get('kind') not in ('pr', 'review', 'backfill') or not action.get('id'):
                    raise ValueError('SPLIT_ACTION_INVALID')
                identity = action['id']
                if identity in actions and actions[identity] != action['kind']:
                    raise ValueError('SPLIT_ACTION_COLLISION')
                actions[identity] = action['kind']
                kinds.add(action['kind'])
            if kinds != {'pr', 'review', 'backfill'}:
                raise ValueError('SPLIT_ACTIONS_INCOMPLETE: 每任务明确绑定PR、审查轮次和回填动作')
        return {'longestImplementation': max(lengths), 'implementationAndFirstReview': total,
                'dependencies': len(dependencies), 'prs': sum(v == 'pr' for v in actions.values()),
                'reviewRounds': sum(v == 'review' for v in actions.values()),
                'backfills': sum(v == 'backfill' for v in actions.values())}
    before, after = measure(original), measure(candidate)
    return {'generatorVersion': original['generatorVersion'], 'original': before, 'candidate': after,
            'added': {key: after[key] - before[key] for key in ('dependencies', 'prs', 'reviewRounds', 'backfills')}}


def validate_split_integration(original, children, proposal):
    """Assign shared responsibilities individually; independent deliverables need no artificial edge."""
    kinds = ('sharedInvariants', 'crossTaskAcceptance')
    definition = original.get('definition', {})
    source_clauses = {clause['id'] for clause in task_clauses(original)}
    coverage = {item.get('sourceId'): item.get('ownerTask') for item in proposal.get('coverage', []) if isinstance(item, dict)}
    child_tasks = {task_id: context.get('task', {}) for task_id, context in children.items()}
    stages = {task_id: context.get('acceptanceStage') or context.get('definition', {}).get('stage')
              for task_id, context in children.items()}
    owners = {task_id for task_id, stage in stages.items() if stage == 'integration'}
    issues, declared = [], {}
    def problem(code, subject, missing):
        issues.append({'code': code, 'subjectId': subject, 'missing': missing})
    for kind in kinds:
        values = definition.get(kind)
        if not isinstance(values, list):
            problem('SPLIT_RESPONSIBILITY_SOURCE_MISSING', kind, 'explicit source array, including [] when none')
            continue
        for item in values:
            if (not isinstance(item, dict) or not isinstance(item.get('id'), str) or not item['id'].strip()
                    or not isinstance(item.get('text'), str) or not item['text'].strip()
                    or not isinstance(item.get('clauses'), list) or not item['clauses']
                    or not all(isinstance(clause, str) and clause in source_clauses for clause in item['clauses'])):
                problem('SPLIT_RESPONSIBILITY_SOURCE_INVALID', kind, 'id/text/nonempty source clause IDs')
                continue
            key = (kind, item['id'])
            if key in declared:
                problem('SPLIT_RESPONSIBILITY_DUPLICATE', item['id'], kind)
            declared[key] = item
    records = proposal.get('integrationResponsibilities')
    if not isinstance(records, list):
        problem('SPLIT_RESPONSIBILITY_MAP_MISSING', 'integrationResponsibilities', 'explicit array')
        records = []
    assigned = {}
    for record in records:
        if not isinstance(record, dict):
            problem('SPLIT_RESPONSIBILITY_RECORD_INVALID', 'integrationResponsibilities', 'object')
            continue
        if record.get('kind') not in kinds or not isinstance(record.get('id'), str):
            problem('SPLIT_RESPONSIBILITY_RECORD_INVALID', 'integrationResponsibilities', 'kind and stable id')
            continue
        key = (record['kind'], record['id'])
        if key not in declared:
            problem('SPLIT_RESPONSIBILITY_REFERENCE_INVALID', str(record.get('id')), 'declared source responsibility')
            continue
        if key in assigned:
            problem('SPLIT_RESPONSIBILITY_OWNER_DUPLICATE', record['id'], 'one owner per responsibility')
        assigned[key] = record
        owner, participants = record.get('ownerTask'), record.get('participants')
        if owner not in owners:
            problem('SPLIT_RESPONSIBILITY_OWNER_INVALID', record['id'], 'integration child task')
            continue
        if (not isinstance(participants, list) or not participants
                or not all(isinstance(task, str) and task in children for task in participants)
                or len(set(participants)) != len(participants)):
            problem('SPLIT_RESPONSIBILITY_PARTICIPANTS_INVALID', record['id'], 'nonempty unique child task IDs')
            continue
        expected = {coverage.get(clause) for clause in declared[key]['clauses']}
        if None in expected or not expected <= set(participants):
            problem('SPLIT_RESPONSIBILITY_PARTICIPANT_MISSING', record['id'], sorted(str(task) for task in expected))
        if not set(participants) - {owner} <= ancestors(owner, child_tasks):
            problem('SPLIT_RESPONSIBILITY_DEPENDENCY_MISSING', record['id'], 'owner depends on every participating child')
        target = children[owner].get('definition', {}).get(record['kind'], [])
        if not isinstance(target, list) or not any(isinstance(item, dict) and item.get('id') == record['id']
                and item.get('text') == declared[key]['text'] for item in target):
            problem('SPLIT_RESPONSIBILITY_NOT_PRESERVED', record['id'], 'source responsibility in owner contract')
    for key in sorted(set(declared) - set(assigned)):
        problem('SPLIT_RESPONSIBILITY_OWNER_MISSING', key[1], key[0])
    for task_id, context in children.items():
        stage = stages[task_id]
        if stage == 'primitive':
            integration = context.get('definition', {}).get('integrationTask')
            if integration not in owners or task_id not in ancestors(integration, child_tasks):
                problem('SPLIT_PRIMITIVE_INTEGRATION_MISSING', task_id, 'actual integrationTask depending on this primitive')
        elif stage != 'integration':
            problem('SPLIT_ACCEPTANCE_STAGE_REQUIRED', task_id, 'primitive or integration')
    source_invariants = [item['text'] for (kind, _), item in declared.items() if kind == 'sharedInvariants']
    semantic_record = proposal.get('semantic') if isinstance(proposal.get('semantic'), dict) else {}
    if semantic_record.get('sharedInvariants') != source_invariants:
        problem('SPLIT_INVARIANT_REVIEW_MISMATCH', 'sharedInvariants', 'review the confirmed source invariants')
    return {'valid': len(children) >= 2 and bool(owners) and not issues,
            'owners': sorted(owners), 'issues': issues, 'assignments': records}


def assess_split(original, children, proposal, original_prompts, candidate_prompts, landed):
    """Produce a reviewable split decision; mutation remains the caller's explicit action."""
    semantic = granularity_diagnostic(original, proposal.get('semantic'))
    coverage = validate_split_coverage(original, children, proposal.get('coverage', []))
    costs = split_cost_comparison(original_prompts, candidate_prompts)
    original_id = original.get('task', {}).get('id')
    if [task['id'] for task in original_prompts['tasks']] != [original_id]:
        raise ValueError('SPLIT_ORIGINAL_BINDING_MISMATCH')
    if {task['id'] for task in candidate_prompts['tasks']} != set(children):
        raise ValueError('SPLIT_CANDIDATE_BINDING_MISMATCH')
    integration = validate_split_integration(original, children, proposal)
    if any(item['code'] == 'SPLIT_RESPONSIBILITY_SOURCE_MISSING' for item in integration['issues']):
        semantic.update(diagnostic='insufficient_data', semanticSplit=False)
    eligible = (isinstance(landed, bool) and not landed and semantic['semanticSplit']
                and coverage['status'] == 'pass' and integration['valid'])
    return {'taskId': original_id, 'diagnostic': semantic['diagnostic'],
            'splitAuthorized': eligible, 'status': 'pass' if eligible else 'blocked',
            'semantic': semantic, 'coverage': coverage, 'costs': costs,
            'integrationOwnerValid': integration['valid'], 'integration': integration,
            'reason': 'unlanded semantic split with complete coverage, bound costs and assigned integration responsibilities' if eligible else 'landed or incomplete split contract'}


def file_digest(path):
    """生成器文件的指纹按 LF 归一：仓库 eol=lf 检出与技能源 CRLF 副本是同一份工具。"""
    raw = Path(path).read_bytes()
    return hashlib.sha256(raw.replace(b'\r\n', b'\n')).hexdigest(), hashlib.sha256(raw).hexdigest()


def runtime_drift(root):
    """生成器在项目 _run/ 里的两种漂移，各给一条原因：
    (a) 与 tool-version.json 登记的指纹不一致——本地补丁没登记，重装技能会覆盖；
    (b) 在 git 仓库内且有未提交改动——不当场提交就会随下一次检出/合并丢失。
    只报告，不阻断；调用方决定退出码。"""
    run = Path(root) / '_run'
    names = list(COMPILERS) + ['build_vault.py', 'scan_repo.py']
    reasons = []
    recorded = (read_json(run / 'tool-version.json', {}) or {}).get('files') or {}
    for name in names:
        p = run / name
        if not p.exists() or name not in recorded:
            continue
        if recorded[name] not in file_digest(p):
            reasons.append('生成器与 tool-version.json 不一致：' + name + '；本地补丁未登记，重装技能会覆盖')
    present = [name for name in names if (run / name).exists()]

    def git(*arguments):
        return subprocess.run(['git', '-C', str(run), '-c', 'core.quotepath=false', *arguments], capture_output=True, text=True, encoding='utf-8', errors='replace')

    # Four Git calls for the whole set. One call per file and question meant about 36 processes on every Stop hook.
    inside = git('rev-parse', '--is-inside-work-tree') if present else None
    if inside is not None and inside.returncode == 0 and inside.stdout.strip() == 'true':
        has_head = git('rev-parse', '--verify', '-q', 'HEAD').returncode == 0
        listed = git('ls-files', '--', *present)          # paths come back relative to _run/, as they were given
        tracked = set(listed.stdout.splitlines()) if listed.returncode == 0 else set()
        changed = set()
        if has_head and tracked:
            differing = git('diff', '--name-only', '--relative', 'HEAD', '--', *sorted(tracked))
            changed = set(differing.stdout.splitlines()) if differing.returncode == 0 else set(tracked)
        for name in present:
            if name not in tracked or not has_head or name in changed:
                reasons.append('生成器有未提交改动：' + name + ('（未跟踪）' if name not in tracked else '')
                               + '；当场提交进主干，否则会随下一次检出/合并丢失')
    return reasons


def manifest(root, products):
    root = Path(root)
    return {'schemaVersion': SCHEMA_VERSION, 'sourceVersion': source_version(root),
            'inputs': input_hashes(root), 'compiler': compiler_hash(),
            'products': {name: digest((root / name).read_text(encoding='utf-8-sig'))
                         for name in products if (root / name).exists()}}


def stale_reasons(root):
    root = Path(root)
    m = read_json(root / '_run/build-manifest.json', {})
    if not m:
        return ['缺少构建清单；用 maintain_docs.py build 建立版本基线']
    reasons = []
    now = input_hashes(root)
    for name in sorted(set(now) | set(m.get('inputs', {}))):
        if now.get(name) != m.get('inputs', {}).get(name):
            reasons.append('源已变更或删除：' + name)
    if m.get('compiler') != compiler_hash():
        reasons.append('生成器版本已变更')
    for name in ('index.html', 'docs-data.js', '_run/dispatch.json', '_MOC.md'):
        if not (root / name).exists():
            reasons.append('产物缺失：' + name)
    for name, expected in m.get('products', {}).items():
        if not (root / name).exists() or digest((root / name).read_text(encoding='utf-8-sig')) != expected:
            reasons.append('产物与构建清单不符：' + name)
    return sorted(set(reasons))


_PROTECTED_SKIN_ROOTS = {
    'name', 'nameEn', 'slug', 'category', 'styleType', 'description', 'philosophy',
    'tags', 'keywords', 'colors', 'provenance', '_stylekitSource', 'schemaVersion',
    '_sanitizedForRegister', '_strippedContainerRules',
}
_PROTECTED_TOKEN_KEYS = {'colors', 'typography', 'border', 'shadow', 'interaction', 'forbidden'}
_BRIEF_SPACING_REQUIRED = {'section', 'container', 'card', 'gap'}
_BRIEF_GAP_REQUIRED = {'sm', 'md', 'lg'}
_CONTAINER_KEY_NORM_RE = re.compile(
    r'^(?:page_?max_?width|page_?width|max_?width|container_?max_?width|container_?width|'
    r'section_?gap|section_?spacing|section_?padding|card_?padding)$'
)
_MARKETING_TW_TOKEN_RE = re.compile(
    r'^(?:(?:sm|md|lg|xl|2xl):)?(?:'
    r'max-w-(?:4xl|5xl|6xl|7xl|screen-(?:md|lg|xl|2xl)|\[(?:960|10\d\d|11\d\d|12\d\d|13\d\d|14\d\d)px\])|'
    r'py-(?:12|14|16|20|24|28|32)|pt-(?:12|16|20|24)|pb-(?:12|16|20|24)|'
    r'p-(?:8|10|12|14|16)|px-(?:8|10|12|14|16)|'
    r'gap-(?:[xy]-)?(?:8|10|12|16)|space-y-(?:8|10|12|16))$'
)
_TW_SPACING_RE = re.compile(
    r'^(?:(sm|md|lg|xl|2xl):)?(-?)(px|py|pt|pr|pb|pl|p|mx|my|mt|mr|mb|ml|m|gap-x|gap-y|gap|space-x|space-y)-(.+)$'
)
_TW_FAMILY = {
    'px': 'p', 'py': 'p', 'pt': 'p', 'pr': 'p', 'pb': 'p', 'pl': 'p',
    'mx': 'm', 'my': 'm', 'mt': 'm', 'mr': 'm', 'mb': 'm', 'ml': 'm',
    'gap-x': 'gap', 'gap-y': 'gap',
}
_BREAKPOINT_GROWTH_TW_RE = re.compile(
    r'^(?:sm|md|lg|xl|2xl):(?:p|px|py|pt|pb|pl|pr|gap|gap-x|gap-y|space-x|space-y)-(?:6|7|8|9|10|11|12|14|16|20|24)$'
)
_MARKETING_RULE_RE = re.compile(
    r'(?:'
    r'page\s*max-width|'
    r'(?:container|page|layout|wrapper|content)[^\n;]{0,48}max-width\s*[:=]?\s*(?:960|10\d\d|11\d\d|12\d\d|13\d\d|14\d\d)px|'
    r'\bmax-width\s*[:=]\s*(?:960|10\d\d|11\d\d|12\d\d|13\d\d|14\d\d)px|'
    r'\b(?:1100|1120|1140|1200|1280)px\b|'
    r'(?:(?:sm|md|lg|xl|2xl):)?max-w-(?:4xl|5xl|6xl|7xl|screen-(?:md|lg|xl|2xl)|\[(?:960|10\d\d|11\d\d|12\d\d|13\d\d|14\d\d)px\])|'
    r'section\s*(?:gap|spacing|padding)\s*[:=]?\s*(?:32|40|48|56|64|72|80|96)px|'
    r'card\s*padding\s*[:=]?\s*(?:24|28|32|40|48)px|'
    r'\b(?:(?:sm|md|lg|xl|2xl):)?(?:py-(?:12|14|16|20|24|28|32)|pt-(?:12|16|20|24)|pb-(?:12|16|20|24)|'
    r'p-(?:8|10|12|14|16)|px-(?:8|10|12|14|16)|gap-(?:[xy]-)?(?:8|10|12|16)|space-y-(?:8|10|12|16))\b'
    r')',
    re.I,
)
_SPACING_PX_CAP_RE = re.compile(r'\b(?:1100|1120|1140|1200|1280|24|28|32|40|48|56|64|72|80|96)px\b', re.I)
_CSS_CONFLICT_DECL_RE = re.compile(
    r'(?:'
    r'--(?:page|container|content|layout)-max-width\s*:\s*(?:960|10\d\d|11\d\d|12\d\d|13\d\d|14\d\d)px\s*;?|'
    r'--(?:section-gap|section-padding|card-padding)\s*:\s*(?:24|28|32|40|48|56|64|72|80|96)px\s*;?|'
    r'\bmax-width\s*:\s*(?:960|10\d\d|11\d\d|12\d\d|13\d\d|14\d\d)px\s*;?|'
    r'\bpadding(?:-block|-top|-bottom)?\s*:\s*(?:48|56|64|72|80|96)px(?:\s+[^;{}\n]*)?\s*;?|'
    r'\bpadding(?:-block|-top|-bottom)?\s*:\s*(?:3|3\.5|4|4\.5|5|6)rem(?:\s+[^;{}\n]*)?\s*;?'
    r')',
    re.I,
)


def _norm_key_name(key):
    s = str(key or '').strip()
    s = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1_\2', s)
    s = re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', s)
    return re.sub(r'[\s_\-]+', '_', s.lower()).strip('_')


def _tw_spacing_px(val):
    s = str(val or '')
    if s == 'px':
        return 1.0
    if re.fullmatch(r'\d+(?:\.\d+)?', s):
        return float(s) * 4.0
    m = re.fullmatch(r'\[(.+)\]', s)
    if not m:
        return None
    inner = m.group(1).strip()
    m_px = re.fullmatch(r'(\d+(?:\.\d+)?)px', inner)
    if m_px:
        return float(m_px.group(1))
    m_rem = re.fullmatch(r'(\d+(?:\.\d+)?)rem', inner)
    if m_rem:
        return float(m_rem.group(1)) * 16.0
    return None


def _d1_growth_classes(tokens):
    """Mirror density_probe.js `growthOf`: find responsive spacing utilities larger than their unprefixed axis base."""
    base = {}
    pref = []
    for raw_tok in tokens:
        c = str(raw_tok or '').strip('`"\',;()')
        m = _TW_SPACING_RE.match(c)
        if not m or m.group(2) == '-':
            continue
        bp, prop, raw_val = m.group(1), m.group(3), m.group(4)
        if raw_val == 'auto':
            continue
        px = _tw_spacing_px(raw_val)
        if not bp:
            base[prop] = px
        elif px is not None:
            pref.append((prop, px, c))
    offenders = set()
    for prop, px, cls in pref:
        parent = _TW_FAMILY.get(prop)
        key = prop if prop in base else (parent if parent and parent in base else None)
        b = 0.0 if key is None else base[key]
        if b is None:
            continue
        if px > b:
            offenders.add(cls)
    return offenders


def _line_matches_marketing_or_d1(line):
    if _MARKETING_RULE_RE.search(line):
        return True
    words = [w.strip('`"\',;()') for w in str(line or '').split()]
    return bool(_d1_growth_classes(words))


def _record_stripped(stripped, seen, entry):
    item = re.sub(r'\s+', ' ', str(entry or '').strip())
    if len(item) > 120:
        item = item[:117] + '...'
    if item and item not in seen:
        seen.add(item)
        stripped.append(item)


def _strip_marketing_tokens_from_string(value, path_label, stripped, seen, strip_spacing_px=False, is_container_slot=False, extra_d1=None):
    tokens = value.split()
    if not tokens:
        return value
    d1_bad = set(extra_d1 or ()) | _d1_growth_classes([t.strip(',;') for t in tokens])
    had_max_w = False
    removed = []
    kept = []
    for tok in tokens:
        clean_tok = tok.strip(',;')
        if (_MARKETING_TW_TOKEN_RE.match(clean_tok)
                or _BREAKPOINT_GROWTH_TW_RE.match(clean_tok)
                or clean_tok in d1_bad
                or (is_container_slot and clean_tok in ('container', 'mx-auto'))
                or (strip_spacing_px and _SPACING_PX_CAP_RE.fullmatch(clean_tok))):
            if clean_tok.startswith('max-w-') or ':max-w-' in clean_tok:
                had_max_w = True
            removed.append(clean_tok)
        else:
            kept.append(tok)
    if had_max_w and 'mx-auto' in kept:
        kept = [t for t in kept if t != 'mx-auto']
        removed.append('mx-auto')
    if removed:
        _record_stripped(stripped, seen, '%s: %s' % (path_label, ' '.join(removed)))
        return ' '.join(kept)
    return value


_PURE_CONTAINER_PROSE_RE = re.compile(
    r'(?:'
    r'page\s*max-width|'
    r'(?:container|page|layout|wrapper|content)[^\n;]{0,48}max-width\s*[:=]?\s*(?:960|10\d\d|11\d\d|12\d\d|13\d\d|14\d\d)px|'
    r'\bmax-width\s*[:=]\s*(?:960|10\d\d|11\d\d|12\d\d|13\d\d|14\d\d)px|'
    r'section\s*(?:gap|spacing|padding)\s*[:=]?\s*(?:32|40|48|56|64|72|80|96)px|'
    r'card\s*padding\s*[:=]?\s*(?:24|28|32|40|48)px'
    r')',
    re.I,
)
_SKIN_UTILITY_HINT_RE = re.compile(
    r'(?:^|[\s`"\'(])(?:(?:hover|active|focus|dark|group-hover):)*(?:'
    r'border(?:-[0248]|-[txbrlxy])?(?:-[A-Za-z0-9_\[\]#/.%]+)?|'
    r'shadow(?:-[A-Za-z0-9_\[\]#,.()_%]+)?|'
    r'rounded(?:-[A-Za-z0-9_\[\].%]+)?|'
    r'bg-[A-Za-z0-9_\[\]#/.%]+|'
    r'text-(?:xs|sm|base|lg|xl|[2-9]xl|black|white|current|transparent|[a-z]+-\d{2,3}|\[[^\]]+\])|'
    r'font-(?:mono|sans|serif|thin|light|normal|medium|semibold|bold|extrabold|black)|'
    r'ring(?:-[A-Za-z0-9_\[\]#/.%]+)?|'
    r'outline(?:-[A-Za-z0-9_\[\]#/.%]+)?|'
    r'cursor-[a-z\-]+|uppercase|lowercase|tracking-[A-Za-z0-9_\[\].\-]+|leading-[A-Za-z0-9_\[\].\-]+|'
    r'transition(?:-[a-z]+)?|duration-\d+'
    r')(?=$|[\s`"\'),;>])'
)
_CLASS_ATTR_RE = re.compile(
    r'\b(class(?:Name)?)\s*=\s*(?:(["\'])(.*?)\2|\{\s*(`)(.*?)\4\s*\})',
    re.S,
)


def _strip_tokens_in_markup_or_code(text, path_label, stripped, seen):
    removed = []

    def _is_marketing_or_d1_tok(tok, d1_bad):
        return bool(_MARKETING_TW_TOKEN_RE.match(tok) or _BREAKPOINT_GROWTH_TW_RE.match(tok) or tok in d1_bad)

    def _clean_class_attr(match):
        attr_name = match.group(1)
        is_tpl = match.group(4) is not None
        quote = match.group(4) if is_tpl else match.group(2)
        inner = match.group(5) if is_tpl else match.group(3)
        all_parts = inner.split()
        d1_bad = _d1_growth_classes(all_parts)
        had_mw = any(('max-w-' in tok) and _is_marketing_or_d1_tok(tok, d1_bad) for tok in all_parts)

        def _drop(tok):
            return _is_marketing_or_d1_tok(tok, d1_bad) or (had_mw and tok == 'mx-auto')

        if '\n' not in inner:
            kept = []
            for tok in all_parts:
                if _drop(tok):
                    removed.append(tok)
                else:
                    kept.append(tok)
            cleaned_inner = ' '.join(kept)
        else:
            raw_lines = inner.split('\n')
            out_lines = []
            for rln in raw_lines:
                if not rln.strip():
                    out_lines.append(rln)
                    continue
                indent = re.match(r'^[ \t]*', rln).group(0)
                l_kept = []
                for tok in rln.split():
                    if _drop(tok):
                        removed.append(tok)
                    else:
                        l_kept.append(tok)
                if l_kept:
                    out_lines.append(indent + ' '.join(l_kept))
            cleaned_inner = '\n'.join(out_lines)
        if is_tpl:
            return '%s={`%s`}' % (attr_name, cleaned_inner)
        return '%s=%s%s%s' % (attr_name, quote, cleaned_inner, quote)

    updated = _CLASS_ATTR_RE.sub(_clean_class_attr, text)
    if updated == text and '<' not in text and '>' not in text and '\n' not in text:
        return _strip_marketing_tokens_from_string(text, path_label, stripped, seen)
    if removed:
        _record_stripped(stripped, seen, '%s: %s' % (path_label, ' '.join(dict.fromkeys(removed))))
    return updated


def _strip_inline_code_or_mixed_line(line, path_label, stripped, seen):
    parts = re.split(r'(\s+)', line)
    core_tokens = []
    for seg in parts:
        if not seg or seg.isspace():
            continue
        m = re.match(r'^([`"\'({[]*)([A-Za-z0-9_:.\-\[\]/%#]+)([`"\')}\],;:.>/]*)$', seg)
        if m:
            core_tokens.append(m.group(2))
    d1_bad = _d1_growth_classes(core_tokens)
    had_mw = any(
        ('max-w-' in c) and (_MARKETING_TW_TOKEN_RE.match(c) or _BREAKPOINT_GROWTH_TW_RE.match(c) or c in d1_bad)
        for c in core_tokens
    )
    removed = []
    out_segs = []
    for seg in parts:
        if not seg or seg.isspace():
            out_segs.append(seg)
            continue
        m = re.match(r'^([`"\'({[]*)([A-Za-z0-9_:.\-\[\]/%#]+)([`"\')}\],;:.>/]*)$', seg)
        if m:
            pre, core, suf = m.group(1), m.group(2), m.group(3)
            if (_MARKETING_TW_TOKEN_RE.match(core)
                    or _BREAKPOINT_GROWTH_TW_RE.match(core)
                    or core in d1_bad
                    or (had_mw and core == 'mx-auto')
                    or _SPACING_PX_CAP_RE.fullmatch(core)):
                removed.append(core)
                if pre and pre == suf and pre in ('`',):
                    continue
                shell = pre + suf
                if shell:
                    out_segs.append(shell)
                continue
        out_segs.append(seg)
    rebuilt = ''.join(out_segs)
    rebuilt = re.sub(r'[ \t]{2,}', ' ', rebuilt)
    indent = re.match(r'^[ \t]*', line).group(0)
    rebuilt = indent + rebuilt.lstrip(' \t')
    if _CSS_CONFLICT_DECL_RE.search(rebuilt):
        for hit in _CSS_CONFLICT_DECL_RE.finditer(rebuilt):
            removed.append(hit.group(0).strip())
        rebuilt = _CSS_CONFLICT_DECL_RE.sub('', rebuilt)
    if removed:
        _record_stripped(stripped, seen, '%s: %s' % (path_label, ' '.join(dict.fromkeys(removed))))
    return rebuilt


def _is_code_or_mixed_skin_line(line):
    has_markup = bool(
        re.search(r'</?[A-Za-z]|/>|\bclass(?:Name)?\s*=|[{}]', line)
        or (line.rstrip().endswith('>') and ('"' in line or "'" in line))
    )
    if has_markup:
        return True
    if _PURE_CONTAINER_PROSE_RE.search(line):
        return False
    return bool(_SKIN_UTILITY_HINT_RE.search(line))


def _sanitize_global_css(css_text, stripped, seen):
    if not isinstance(css_text, str) or not css_text:
        return css_text
    hits = [m.group(0).strip() for m in _CSS_CONFLICT_DECL_RE.finditer(css_text)]
    if not hits:
        return css_text
    for hit in hits:
        _record_stripped(stripped, seen, 'globalCss: ' + hit)
    cleaned = _CSS_CONFLICT_DECL_RE.sub('', css_text)
    cleaned = re.sub(r'(?m)^[ \t]*[^{}\n]+\{\s*\}[ \t]*\n?', '', cleaned)
    return cleaned


def _sanitize_multiline_rules(text, path_label, stripped, seen):
    updated = _strip_tokens_in_markup_or_code(text, path_label, stripped, seen)
    lines = updated.split('\n')
    kept = []
    for ln in lines:
        if not _line_matches_marketing_or_d1(ln):
            kept.append(ln)
            continue
        if _is_code_or_mixed_skin_line(ln):
            cleaned_ln = _strip_inline_code_or_mixed_line(ln, path_label, stripped, seen)
            if _line_matches_marketing_or_d1(cleaned_ln) and not re.search(r'[<>{}]|\bclass(?:Name)?\s*=', cleaned_ln):
                _record_stripped(stripped, seen, '%s: %s' % (path_label, ln.strip()))
                continue
            if cleaned_ln.strip() and not re.fullmatch(r'[-*+•]\s*', cleaned_ln.strip()):
                kept.append(cleaned_ln)
        else:
            _record_stripped(stripped, seen, '%s: %s' % (path_label, ln.strip()))
    return '\n'.join(kept)


def sanitize_stylekit_spec(spec_obj, register='product'):
    """Physically strip marketing-site container caps & large spacing params for `product` register while preserving 100% of visual skin."""
    if not isinstance(spec_obj, dict):
        return copy.deepcopy(spec_obj)
    reg = str(register or '').strip()
    if reg != 'product':
        return copy.deepcopy(spec_obj)

    out = copy.deepcopy(spec_obj)
    prior = out.get('_strippedContainerRules')
    stripped = [str(x) for x in prior] if isinstance(prior, list) else []
    seen = set(stripped)

    def _walk(node, path):
        if isinstance(node, dict):
            if len(path) == 1 and path[0] in _PROTECTED_SKIN_ROOTS:
                return node
            if len(path) >= 2 and path[0] == 'tokens' and path[1] in _PROTECTED_TOKEN_KEYS:
                return node
            if len(path) >= 2 and path[0] == 'lintRules' and path[1] in ('forbiddenClasses', 'forbiddenPatterns', 'sources', 'exempt'):
                return node
            if len(path) >= 2 and path[0] == 'readiness' and path[1] in ('coverage', 'darkMode', 'motion', 'accessibility', 'performance'):
                return node

            is_brief_spacing = (path == ('tokens', 'spacing'))
            is_brief_gap = (path == ('tokens', 'spacing', 'gap'))
            for k in list(node.keys()):
                if not path and k in _PROTECTED_SKIN_ROOTS:
                    continue
                child_path = path + (str(k),)
                label = '.'.join(child_path)
                kn = _norm_key_name(k)
                keep_required_key = (is_brief_spacing and k in _BRIEF_SPACING_REQUIRED) or (is_brief_gap and k in _BRIEF_GAP_REQUIRED)
                if not keep_required_key and _CONTAINER_KEY_NORM_RE.match(kn):
                    val = node.pop(k)
                    _record_stripped(stripped, seen, '%s=%s' % (label, val))
                    continue
                node[k] = _walk(node[k], child_path)
            return node

        if isinstance(node, list):
            label = '.'.join(path)
            is_class_list = (
                (len(path) >= 2 and path[0] == 'tokens' and path[1] == 'required')
                or (len(path) >= 3 and path[0] == 'lintRules' and path[1] == 'required' and path[-1] == 'classes')
            )
            cross_d1 = set()
            if is_class_list:
                flat_tokens = [tok.strip(',;') for it in node if isinstance(it, str) for tok in it.split()]
                cross_d1 = _d1_growth_classes(flat_tokens)
            new_list = []
            for item in node:
                if isinstance(item, str):
                    if is_class_list:
                        cleaned_tok = _strip_marketing_tokens_from_string(item, label, stripped, seen, extra_d1=cross_d1)
                        if cleaned_tok.strip():
                            new_list.append(cleaned_tok)
                    elif _line_matches_marketing_or_d1(item):
                        _record_stripped(stripped, seen, '%s: %s' % (label, item))
                    else:
                        new_list.append(item)
                else:
                    new_list.append(_walk(item, path))
            return new_list

        if isinstance(node, str):
            label = '.'.join(path)
            if path == ('globalCss',):
                return _sanitize_global_css(node, stripped, seen)
            if len(path) >= 2 and path[0] == 'tokens' and path[1] == 'spacing':
                cleaned = _strip_marketing_tokens_from_string(
                    node, label, stripped, seen, strip_spacing_px=True, is_container_slot=(path[-1] == 'container')
                )
                if _SPACING_PX_CAP_RE.search(cleaned):
                    _record_stripped(stripped, seen, '%s: %s' % (label, cleaned))
                    cleaned = _SPACING_PX_CAP_RE.sub('', cleaned).strip()
                return cleaned
            if path and path[0] in ('components', 'recipes'):
                return _strip_tokens_in_markup_or_code(node, label, stripped, seen)
            if '\n' in node:
                if any(_line_matches_marketing_or_d1(ln) for ln in node.split('\n')):
                    return _sanitize_multiline_rules(node, label, stripped, seen)
                return node
            if _line_matches_marketing_or_d1(node):
                _record_stripped(stripped, seen, '%s: %s' % (label, node))
                return ''
            return node

        return node

    _walk(out, ())
    out['_sanitizedForRegister'] = 'product'
    out['_strippedContainerRules'] = stripped
    return out


def sanitize_stylekit_spec_file(spec_path, register='product', write_back=True):
    """Read, sanitize (when register == 'product'), and optionally persist a StyleKit spec JSON file."""
    p = Path(spec_path)
    if not p.is_file():
        return None
    try:
        raw_obj = json.loads(p.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
    if not isinstance(raw_obj, dict):
        return None
    sanitized = sanitize_stylekit_spec(raw_obj, register=register)
    if write_back and str(register or '').strip() == 'product' and sanitized != raw_obj:
        write_json(p, sanitized)
    return sanitized


def _cli(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ('-h', '--help'):
        print('Usage: handoff_contract.py sanitize-stylekit-spec <spec_path> [--register product|brand|commerce|h5]')
        return 0 if args else 2
    if args[0] == 'sanitize-stylekit-spec' and len(args) >= 2:
        spec_file = Path(args[1])
        reg = 'product'
        idx = 2
        while idx < len(args):
            if args[idx] == '--register' and idx + 1 < len(args):
                reg = args[idx + 1]
                idx += 2
            else:
                print('Unknown option: ' + args[idx], file=sys.stderr)
                return 2
        if not spec_file.is_file():
            print(json.dumps({'status': 'blocked', 'code': 'STYLEKIT_SPEC_MISSING', 'source': spec_file.as_posix()}, ensure_ascii=False))
            return 1
        res = sanitize_stylekit_spec_file(spec_file, register=reg, write_back=True)
        if res is None:
            print(json.dumps({'status': 'blocked', 'code': 'STYLEKIT_SPEC_INVALID_JSON', 'source': spec_file.as_posix()}, ensure_ascii=False))
            return 1
        print(json.dumps({
            'status': 'ok',
            'path': spec_file.as_posix(),
            'register': reg,
            'sanitizedForRegister': res.get('_sanitizedForRegister'),
            'strippedCount': len(res.get('_strippedContainerRules') or []),
            'strippedContainerRules': res.get('_strippedContainerRules') or [],
        }, ensure_ascii=False))
        return 0
    print('Unknown command: ' + args[0], file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(_cli())
