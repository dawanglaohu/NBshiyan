#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从schemaVersion=2权威输入生成离线阅读器与派发包。

用法：
    python build_docs.py DOCS
    python build_docs.py DOCS --batches
    python build_docs.py DOCS --landed TASK_ID

正式读取统一章节、任务契约、规范批次记录及已核验运行快照。
--batches显式导入本轮Markdown记录并完整重建相关投影；旧记录原字节保留。
--landed仅确认已有MERGED事实，不写入或伪造落地状态。
浏览器和Node导出执行同一个prompt_engine.js：先选适用内容，再去重，最后验证。
本地点击只记录doing/review意图，done来自GitHub核验；窗口数仅控制预测。
知识库笔记由配套build_vault.py统一生成，回填与代码在绑定工作树中提交。
"""

import datetime
import hashlib
import json
import os
import re
import sys
import subprocess
from pathlib import Path
from handoff_contract import (analyze, digest, parse_tables, readiness, read_json, write_text, write_json,
                              source_version, manifest, stale_reasons, path_valid, section_catalog, compiler_hash,
                              source_file, entry_declaration_blocks, sanitize_stylekit_spec, sanitize_stylekit_spec_file)

from workflow_data import require_schema, resolve_roots, atomic_publish, encode
from workflow_state import read_code_reviews, read_runtime
from skill_registry import load_catalog, discover_skills

GROUP_ORDER = ["00-概览", "01-约束", "02-设计", "03-质量", "04-执行", "05-附录"]
FENCE = chr(96) * 3

HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>开发文档</title>
<script src="docs-data.js"></script>
<script src="_run/progress.js"></script>
<script src="_run/maintenance.js"></script>
<style>
/* __READER_CSS__ */
</style>
</head>
<body>
<header class="top">
  <button id="menu" class="tbtn" aria-label="目录">☰</button>
  <div class="brand"><b id="proj">开发文档</b><span id="gen"></span></div>
  <div class="spacer"></div>
  <span id="rev" class="badge"><i class="dot"></i><span>未审查</span></span>
  <button class="tbtn" id="print">打印全文</button>
</header>

<div class="wrap">
  <nav class="side" id="side">
    <div class="search"><input id="q" type="search" placeholder="搜任务 / 边界 / 接口 / 术语（按 /）" autocomplete="off"></div>
    <div id="tree"></div>
    <div id="hits" class="hits" hidden></div>
  </nav>
  <main class="main" id="app"></main>
</div>
<div id="printall"></div>
<div class="card" id="card" hidden></div>

<script>
(function(){
"use strict";
/* __READER_JS__ */})();
</script>
</body>
</html>
"""


def _asset(name):
    return Path(__file__).with_name(name).read_text(encoding='utf-8')


HTML = (HTML
        .replace('/* __READER_CSS__ */', _asset('reader.css'))
        .replace('/* __READER_JS__ */', _asset('reader.js'))
        .replace('/* __WORKFLOW_CORE__ */', _asset('prompt_engine.js'))
        .replace('/* __CONSOLE_CORE__ */', _asset('console.js')))



# ---------- 解析 ----------

def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def tables(text):
    """抽出所有表格（已去掉分隔行）"""
    return parse_tables(text)


def rows_by_id(text, pat):
    return [r for tb in tables(text) for r in tb if r and re.fullmatch(pat, r[0])]


def first_table(text, min_cols):
    """第一张够宽的表，去掉表头行"""
    for tb in tables(text):
        if len(tb) > 1 and len(tb[0]) >= min_cols:
            return tb[1:]
    return []


def cell(r, i):
    return r[i].strip() if len(r) > i else ""


def strip_h1(text):
    """去掉文件开头的一级标题——阅读器会自己渲染标题，留着会重复显示"""
    lines = text.split("\n")
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i < len(lines) and re.match(r"^#\s+\S", lines[i]):
        del lines[i]
    return "\n".join(lines).strip()


def collect(root):
    """Read the shared section catalog; invalid identities stop extraction."""
    catalog = section_catalog(root)
    if catalog['issues']:
        raise ValueError(json.dumps(catalog['issues'], ensure_ascii=False))
    groups, by_num = [], {}
    for group in GROUP_ORDER:
        docs = []
        for section in catalog['sections']:
            num = section['num']
            path = Path(root) / section['file']
            if path.parent.name != group:
                continue
            body = strip_h1(read(path))
            by_num[int(num)] = body
            docs.append({'num': str(num).zfill(2), 'title': path.stem.split('-', 1)[-1],
                         'path': path.relative_to(root).as_posix(), 'md': body})
        if docs:
            groups.append({'name': group, 'docs': docs})
    return groups, by_num


def est_days(s):
    m = re.search(r"(\d+(?:\.\d+)?)\s*[dD天]", s or "")
    return float(m.group(1)) if m else 0.0


def norm_review(s):
    """代理用户的 QUESTION_REVIEW 归一化。中英文写法都收，认不出的按 sound 处理——
    「问题成立」是常态，误判成 flawed 会在时间线上凭空标一片红"""
    v = (s or "").strip().lower()
    if "flaw" in v or "counter" in v or "驳回" in v or "不成立" in v or "有问题" in v:
        return "flawed"
    if "incomplete" in v or "不全" in v or "信息不足" in v or "待补" in v:
        return "incomplete"
    return "sound"


def norm_conf(s):
    """CONFIDENCE 归一化。认不出按 high——低置信要进复核清单，宁可漏标不可错标"""
    v = (s or "").strip().lower()
    if v.startswith("l") or "低" in v:
        return "low"
    if v.startswith("m") or "中" in v:
        return "medium"
    return "high"


def dec_refs(s):
    """23 节末列的「涉及决策」→ 决策序号列表。收 13 / 1-12 / 1,3,5 / D7 几种写法"""
    out = []
    for part in re.split(r"[,，、\s]+", (s or "").strip()):
        if not part:
            continue
        m = re.fullmatch(r"[Dd]?(\d{1,3})\s*[-–~～至到]\s*[Dd]?(\d{1,3})", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            out.extend(range(min(a, b), max(a, b) + 1))
            continue
        m = re.fullmatch(r"[Dd]?(\d{1,3})", part)
        if m:
            out.append(int(m.group(1)))
    return sorted(set(out))


def extract(by_num):
    """把文档表格转成结构化数据——组件渲染的唯一输入"""
    for number, body in sorted(by_num.items()):
        parse_tables(body, strict=True, source='%02d 节' % number)
    t3, t6 = by_num.get(3, ""), by_num.get(6, "")
    t10, t13 = by_num.get(10, ""), by_num.get(13, "")
    t19, t20, t21 = by_num.get(19, ""), by_num.get(20, ""), by_num.get(21, "")
    t22, t23 = by_num.get(22, ""), by_num.get(23, "")

    modules = [{"id": cell(r, 0), "role": cell(r, 1),
                "deps": re.findall(r"\bM\d+\b", cell(r, 2))}
               for r in rows_by_id(t6, r"M\d+")]

    # 输入/产出（第 4、5 列）只有任务提示词用得上，图表不看
    tasks = [{"id": cell(r, 0), "title": cell(r, 1), "module": cell(r, 2),
              "deps": re.findall(r"(?:M\d+-T\d{1,3}|R\d{1,3}-T\d{1,8})", cell(r, 3)),
              "input": cell(r, 4), "output": cell(r, 5),
              "accept": cell(r, 6), "est": est_days(cell(r, 7)),
              "edges": sorted(set(re.findall(r"E-\d{1,3}", cell(r, 6))))}
             for r in rows_by_id(t19, r"M\d+-T\d{1,3}")]

    edges = [{"id": cell(r, 0), "scene": cell(r, 1), "trigger": cell(r, 2),
              "expect": cell(r, 3), "module": cell(r, 4)}
             for r in rows_by_id(t13, r"E-\d{1,3}")]

    milestones = [{"name": cell(r, 0), "modules": re.findall(r"\bM\d+\b", cell(r, 1)),
                   "days": cell(r, 2), "demo": cell(r, 3)}
                  for r in rows_by_id(t20, r"(第.{1,3}批|B\d+)")]

    risks = [{"risk": cell(r, 0), "impact": cell(r, 1),
              "mitigation": cell(r, 2), "trigger": cell(r, 3)}
             for r in first_table(t21, 4)]

    terms = [{"term": cell(r, 0), "meaning": cell(r, 1), "code": cell(r, 2)}
             for r in first_table(t3, 2)]

    def raw_tables(text):
        return parse_tables(text, raw=True)

    entity_table = next((tb for tb in raw_tables(by_num.get(9, ""))
                         if len(tb) > 1 and len(tb[0][0]) >= 3), [])
    entities = [{"name": cell(r, 0), "fields": cell(r, 1), "raw": raw}
                for r, raw in entity_table[1:]]

    # 接口总表必须是 10 节第一张 4 列以上的表；字段级契约那类宽表只能排在它后面
    api_tables = raw_tables(t10)
    api_index = next((i for i, tb in enumerate(api_tables)
                      if len(tb) > 1 and len(tb[0][0]) >= 4), None)
    endpoints = []
    if api_index is not None:
        for r, raw in api_tables[api_index][1:]:
            if not re.fullmatch(r"(GET|POST|PUT|PATCH|DELETE)", cell(r, 0), re.I):
                continue
            path = cell(r, 1).strip("`")
            fields = [row for tb in api_tables[api_index + 1:] if len(tb[0][0]) >= 4
                      for cells, row in tb[1:]
                      if (cell(cells, 0).upper() == cell(r, 0).upper() and cell(cells, 1).strip('`') == path) or re.search(r"(?<![A-Za-z])" + re.escape(cell(r, 0)) + r"\s+`?" + re.escape(path) + r"`?(?![\w/:.-])", row, re.I)]
            endpoints.append({"method": cell(r, 0), "path": cell(r, 1), "params": cell(r, 2),
                              "ret": cell(r, 3), "auth": cell(r, 4),
                              "raw": raw, "fieldContracts": fields})
            if len(r) > 5:
                headers = api_tables[api_index][0][0]
                endpoints[-1]['additionalFacts'] = [
                    {'name': cell(headers, index), 'value': cell(r, index)} for index in range(5, len(r))]

    # 22 节沿用 _run/decisions.md 的 8 列原样。首列是纯数字序号，用它筛掉说明性表格
    decisions = [{"n": int(cell(r, 0)), "q": cell(r, 1),
                  "review": norm_review(cell(r, 2)), "reviewRaw": cell(r, 2),
                  "choice": cell(r, 3), "why": cell(r, 4),
                  "edges": sorted(set(re.findall(r"E-\d{1,3}", cell(r, 5)))),
                  "assume": cell(r, 6),
                  "conf": norm_conf(cell(r, 7)), "confRaw": cell(r, 7)}
                 for r in rows_by_id(t22, r"\d{1,3}")]

    # 23 节的第 5 列「涉及决策」是可选的，缺了 decs 为空 → 该版本不挂决策，
    # 全部决策会由 evolution 组件兜到第一个版本下
    changes = [{"ver": cell(r, 0), "date": cell(r, 1), "what": cell(r, 2),
                "why": cell(r, 3), "decs": dec_refs(cell(r, 4))}
               for r in first_table(t23, 3) if cell(r, 0)]

    return {"modules": modules, "tasks": tasks, "edges": edges,
            "milestones": milestones, "risks": risks,
            "terms": terms, "endpoints": endpoints, "entities": entities,
            "decisions": decisions, "changes": changes}


def read_code_refs(root, tasks):
    """只读任务笔记的受保护代码块；空块与生成器的未回填占位不算代码位置。"""
    placeholders = {
        "_（**落地前必须回填**。一行一处，格式：`路径:行号` — 说明）_",
        "_（实施后回填。一行一处，格式：`路径:行号` — 说明）_",
    }
    snapshots = {}
    for task in tasks:
        task["codeRefs"] = []
        path = Path(root) / "图谱" / "任务" / (task["id"] + ".md")
        if not path.is_file():
            continue
        content = path.read_bytes()
        snapshots[task["id"]] = {"path":path.as_posix(), "version":hashlib.sha256(content).hexdigest()}
        match = re.search(r"<!--\s*code:begin\s*-->(.*?)<!--\s*code:end\s*-->", content.decode("utf-8"), re.S)
        if not match:
            continue
        lines = [line for line in match.group(1).splitlines() if line.strip()]
        if lines and re.fullmatch(r"\s*`{3,}[^`]*", lines[0]):
            lines.pop(0)
        if lines and re.fullmatch(r"\s*`{3,}\s*", lines[-1]):
            lines.pop()
        task["codeRefs"] = [line for line in lines if line.strip() not in placeholders]
    return snapshots


def chip_index(data):
    """芯片弹卡与图上节点点击用的查询表。
    modules 是给时序图/状态机图上的参与方用的——那里的参与方按约定写模块 ID，
    点了要能弹出职责，没有这张表就会显示「没找到这个编号的定义」"""
    tasks_of = {}
    for t in data["tasks"]:
        tasks_of.setdefault(t["module"], []).append(t["id"])
    return {
        "edges": {e["id"]: e for e in data["edges"]},
        "tasks": {t["id"]: {"title": t["title"], "module": t["module"],
                            "dep": "、".join(t["deps"]) or "无",
                            "accept": t["accept"], "est": (str(t["est"]) + "d") if t["est"] else ""}
                  for t in data["tasks"]},
        "modules": {m["id"]: {"role": m["role"],
                              "dep": "、".join(m["deps"]) or "无",
                              "tasks": tasks_of.get(m["id"], [])}
                    for m in data["modules"]},
    }


# ---------- 落地记录 ----------

ST_WORDS = {"done": ("done", "landed", "merged", "已落地", "已合并", "完成"),
            "review": ("review", "reviewing", "审查中"),
            "doing": ("doing", "wip", "进行中")}




def js_payload(text, prefix):
    """把「window.X = {...};」这类一行赋值剥成 JSON 文本：去前缀、strip、末尾的分号切掉。
    不用 3.9 才有的字符串后缀方法——项目实施方在 WSL 里跑的是 Python 3.8"""
    body = text[len(prefix):] if text.startswith(prefix) else text
    body = body.strip()
    if body.endswith(";"):
        body = body[:-1]
    return body




def progress_state(root, allow_main_fallback=False):
    """Project task states from the verified runtime snapshot without writes."""
    root_path = Path(root).resolve()
    runtime = read_runtime(root_path)
    if allow_main_fallback and runtime.get('status') != 'current' and not (root_path / '_run/runtime-state.json').is_file():
        try:
            from workflow_state import main_checkout_of
            top_proc = subprocess.run(
                ['git', '-C', str(root_path), 'rev-parse', '--show-toplevel'],
                capture_output=True, text=True, encoding='utf-8', timeout=15,
            )
            if top_proc.returncode == 0 and top_proc.stdout.strip():
                wt_top = Path(top_proc.stdout.strip()).resolve()
                rel = root_path.relative_to(wt_top)
                main_docs = (Path(main_checkout_of(wt_top)).resolve() / rel).resolve()
                if main_docs != root_path and (main_docs / '_run/runtime-state.json').is_file():
                    main_rt = read_runtime(main_docs)
                    if main_rt.get('tasks'):
                        runtime = main_rt
        except Exception:
            pass
    return {task: value['status'] for task, value in runtime.get('tasks', {}).items()}




def prompt_compiler_core(progress, maintenance):
    """共享浏览器提示词函数；导出只补入本次历史进度与复验标记，不改派发字段。"""
    core = HTML[HTML.index("var HO = PR.handoff || {};"):HTML.index("C.metrics = function(){")]
    return ("window.PROGRESS = " + json.dumps(progress, ensure_ascii=False) + ";\n"
            + "window.MAINTENANCE = " + json.dumps(maintenance, ensure_ascii=False) + ";\n"
            + core)






def task_layers(tasks):
    """交接台的「第 N 批」：{任务ID: 0 起层号}，层号 = 最长前驱链长度，有环就地截断。算法与 JS layerOf 相同"""
    ids = [t["id"] for t in tasks]
    deps = {t["id"]: list(t.get("deps") or []) for t in tasks}
    lv = {}

    def walk(tid, stack):
        if tid in lv:
            return lv[tid]
        if tid in stack:
            return 0
        m = 0
        for d in deps.get(tid, []):
            if d in deps:
                m = max(m, walk(d, stack + [tid]) + 1)
        lv[tid] = m
        return m

    for tid in ids:
        walk(tid, [])
    return lv


CHECKPOINT_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')


def validate_checkpoints(value, task_ids):
    """handoff.checkpoints -> [(id, [members that exist])], in order. A malformed list is an error, not a fallback."""
    if not isinstance(value, list):
        raise ValueError('CHECKPOINTS_INVALID handoff.checkpoints 须为数组 [{"id": "CP-1", "tasks": ["M1-T1"]}]')
    names, seen, out = set(), set(), []
    for item in value:
        if (not isinstance(item, dict) or not isinstance(item.get('id'), str) or not CHECKPOINT_ID.fullmatch(item['id'])
                or not isinstance(item.get('tasks'), list) or not all(isinstance(task, str) for task in item['tasks'])):
            raise ValueError('CHECKPOINTS_INVALID handoff.checkpoints 的每一项须为 {"id": 标识, "tasks": [任务ID]}')
        if item['id'] in names:
            raise ValueError('CHECKPOINTS_INVALID 检查点 ID 重复：' + item['id'])
        names.add(item['id'])
        for task in item['tasks']:
            if task in seen:
                raise ValueError('CHECKPOINTS_INVALID 任务出现在多个检查点：' + task)
            seen.add(task)
        out.append((item['id'], [task for task in item['tasks'] if task in task_ids]))
    return out


def task_groups(tasks, handoff=None):
    """({task ID: 0-based index of its wrap-up unit}, [unit IDs]). Same rule as batchLayers() in prompt_engine.js:
    handoff.checkpoints pins the units; without it a unit is a dependency layer. A task the list does not name joins
    one unit appended at the end."""
    originals = [task for task in tasks if not task.get('repair')]
    pinned = (handoff or {}).get('checkpoints')
    if not pinned and not isinstance(pinned, (dict, str)):
        layers = task_layers(originals)
        return layers, ['CP-%d' % (number + 1) for number in range(max(layers.values(), default=-1) + 1)]
    ids = [task['id'] for task in originals]
    groups = validate_checkpoints(pinned, set(ids))
    index = {task: number for number, (_, members) in enumerate(groups) for task in members}
    names = [name for name, _ in groups]
    rest = [task for task in ids if task not in index]
    if rest:
        default = 'CP-%d' % (len(groups) + 1)
        names.append('CP-unassigned' if default in names else default)
        index.update({task: len(groups) for task in rest})
    return index, names


def record_home(record, groups, names):
    """0-based index of the unit a wrap-up record belongs to, or None: the unit whose ID the record names, else the one
    that holds all of its tasks. Same rule as recordHome() in prompt_engine.js."""
    if record.get('checkpoint') in names:
        return names.index(record['checkpoint'])
    homes = {groups.get(task) for task in record['tasks']}
    return homes.pop() if len(homes) == 1 and None not in homes else None


def layer_checkpoints(tasks):
    """The dependency layers written down as checkpoints: what a project had before it pinned anything."""
    originals = [task for task in tasks if not task.get('repair')]
    layers = task_layers(originals)
    return [{'id': 'CP-%d' % (number + 1), 'tasks': sorted(task['id'] for task in originals if layers[task['id']] == number)}
            for number in range(max(layers.values(), default=-1) + 1)]


def default_checkpoints(tasks, most_tasks=4, most_days=3.0):
    """Tasks in dependency order (layer, then position in the task table), cut when a unit holds four tasks or the next
    task would take it past three person-days. Every prerequisite of a task is in its unit or an earlier one."""
    originals = [task for task in tasks if not task.get('repair')]
    layers = task_layers(originals)
    ordered = sorted(originals, key=lambda task: (layers[task['id']], originals.index(task)))
    units, current, days = [], [], 0.0
    for task in ordered:
        estimate = float(task.get('est') or 0)
        if current and (len(current) >= most_tasks or days + estimate > most_days):
            units.append(current)
            current, days = [], 0.0
        current.append(task['id'])
        days += estimate
    if current:
        units.append(current)
    return [{'id': 'CP-%d' % (number + 1), 'tasks': unit} for number, unit in enumerate(units)]


def validate_batch_record(record, source):
    required = ('id', 'round', 'batch', 'tasks', 'verdict', 'tests', 'required_checks', 'sourcePath', 'sourceHash')
    missing = [key for key in required if key not in record]
    if record.get('schemaVersion') != 2 or missing:
        raise ValueError('BATCH_SCHEMA_INVALID '+str(source)+': '+','.join(missing))
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', record['id']):
        raise ValueError('BATCH_ID_INVALID '+str(source))
    if type(record['round']) is not int or record['round'] < 1 or type(record['batch']) is not int or record['batch'] < 1:
        raise ValueError('BATCH_ROUND_INVALID '+str(source))
    if not isinstance(record['tasks'], list) or not record['tasks'] or len(set(record['tasks'])) != len(record['tasks']):
        raise ValueError('BATCH_TASKS_INVALID '+str(source))
    if record['verdict'] not in ('open','clean','fixed') or record['tests'] not in ('pass','fail','skipped'):
        raise ValueError('BATCH_ENUM_INVALID '+str(source))
    checks = record['required_checks']
    if not ((type(checks) is int and checks >= 0) or isinstance(checks, list)):
        raise ValueError('BATCH_CHECKS_INVALID '+str(source))
    if record['tests'] == 'skipped' and (bool(checks) or not record.get('skip_reason') or not record.get('skip_source')):
        raise ValueError('BATCH_REQUIRED_CHECK_BLOCKED '+str(source))
    if record['tests'] == 'fail' and record['verdict'] in ('clean','fixed'):
        raise ValueError('BATCH_FAILED_CHECKS '+str(source))
    if record.get('repairTasks') and record['verdict'] != 'open':
        raise ValueError('BATCH_REPAIRS_REQUIRE_OPEN '+str(source))
    record['tasks'] = sorted(record['tasks'])
    return record


def read_batch_records(root, *, verified_root=None):
    """Read only explicitly imported immutable version-2 batch records."""
    root = Path(root)
    out, rounds = {}, set()
    for path in sorted((root/'_run/batch-records').glob('*.json')):
        record = validate_batch_record(read_json(path, {}), path)
        if record['id'] != path.stem:
            raise ValueError('BATCH_ID_MISMATCH '+str(path))
        source = (root / record['sourcePath']).resolve()
        try:
            source.relative_to(root.resolve())
        except ValueError:
            raise ValueError('BATCH_SOURCE_OUTSIDE_ROOT '+str(path))
        raw_src = source.read_bytes() if source.is_file() else None
        if raw_src is None or (
            hashlib.sha256(raw_src).hexdigest() != record['sourceHash']
            and hashlib.sha256(raw_src.replace(b'\r\n', b'\n')).hexdigest() != record['sourceHash']
            and hashlib.sha256(raw_src.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')).hexdigest() != record['sourceHash']
        ):
            raise ValueError('BATCH_SOURCE_CHANGED '+str(path))
        key = (tuple(record['tasks']), record['round'])
        if key in rounds:
            raise ValueError('BATCH_ROUND_DUPLICATE '+str(path))
        rounds.add(key)
        out[record['id']] = record
    return finalize_batch_records(verified_root or root, out)


def finalize_batch_records(root, out, importing=False):
    groups = {}
    for name, record in out.items():
        groups.setdefault(tuple(record['tasks']), []).append((name, record))
    progress = None
    for records in groups.values():
        active, generation = {}, {}
        for name, record in sorted(records, key=lambda item:item[1]['round']):
            for task in record.get('repairTasks', []):
                key = task['stableKey']
                episode = generation.get(key, 1)
                task['episode'] = episode
                task['id'] = active.get(key, {}).get('id') or repair_id(task['batch'], key, episode)
                active[key] = task
            if record['verdict'] in ('clean','fixed') and active:
                if progress is None:
                    progress = progress_state(root, allow_main_fallback=not importing)
                pending = [task['id'] for task in active.values() if progress.get(task['id']) != 'done']
                if pending:
                    raise ValueError('BATCH_REPAIRS_UNLANDED '+name+': '+','.join(pending))
                for key in active:
                    generation[key] = generation.get(key, 1)+1
                active = {}
    return out


def import_batch_records(root):
    """Import new explicit Markdown results; prior source bytes remain immutable."""
    root = Path(root).resolve()
    existing = read_batch_records(root)
    sources = {record['sourcePath']:record for record in existing.values()}
    changes = {}
    for path in sorted((root/'_run/batches').glob('*.md')):
        relative = path.relative_to(root).as_posix()
        if relative in sources:
            continue
        text = path.read_text(encoding='utf-8-sig')
        match = re.match(r'^---\s*\n(.*?)\n---', text, re.S)
        if not match:
            raise ValueError('BATCH_METADATA_MISSING '+relative)
        fields = dict(re.findall(r'^([A-Za-z_][\w-]*)\s*:\s*(.*)$', match[1], re.M))
        for key in ('round','batch','required_checks'):
            if key not in fields:
                raise ValueError('BATCH_MIGRATION_REQUIRED '+relative+': '+key)
            fields[key] = json.loads(fields[key])
        record = {key:value.strip().strip('"\'') if isinstance(value,str) else value for key,value in fields.items()}
        record['schemaVersion'] = 2
        record['tasks'] = sorted({value for value in re.split(r'[,，、\s]+', record.get('tasks','')) if value})
        record['sourcePath'] = relative
        record['sourceHash'] = hashlib.sha256(path.read_bytes()).hexdigest()
        record['repairTasks'] = parse_repair_tasks(text,record.get('id',''),record['batch'])
        validate_batch_record(record,path)
        target = root/'_run/batch-records'/(record['id']+'.json')
        if target.exists():
            raise ValueError('EVIDENCE_CONFLICT '+str(target))
        key = (tuple(record['tasks']),record['round'])
        if any((tuple(r['tasks']),r['round'])==key for r in list(existing.values())):
            raise ValueError('BATCH_ROUND_DUPLICATE '+relative)
        existing[record['id']] = record
        changes[target] = encode(record)
    finalize_batch_records(root, existing, importing=True)
    repairs = collect_repair_tasks(existing)
    if changes and any(task.get('integrationTask') for task in repairs):
        groups, by_num = collect(root)
        if groups:
            check_repair_integration_owners({task['id'] for task in extract(by_num)['tasks']}, repairs)
    new_ids = {task['id'] for record in existing.values() if (root/'_run/batch-records'/(record['id']+'.json')) in changes
               for task in record.get('repairTasks', [])}
    if new_ids:
        blocked = repair_contract_blockers(root, existing, new_ids)
        if blocked:
            raise ValueError('REPAIR_CONTRACT_BLOCKED '+'；'.join('%s: %s' % (tid, '；'.join(items)) for tid, items in sorted(blocked.items()))
                             +'。修改本轮新记录里对应的 task 围栏后重新执行 --batches；未导入任何记录')
    if changes:
        atomic_publish(root,'batch-import-'+digest({str(p):hashlib.sha256(v).hexdigest() for p,v in changes.items()}),changes)
    return read_batch_records(root)


REPAIR_FIELDS = ('stable-key', 'title', 'module', 'source-tasks', 'depends-on', 'input', 'output',
                 'acceptance', 'edges', 'paths', 'estimate', 'severity', 'jev', 'capabilities', 'stage', 'rule-ids')


def split_list(value):
    return [x.strip() for x in re.split(r'[,，、\s]+', value or '') if x.strip() and x.strip().lower() != 'none']


def repair_id(batch, stable_key, episode=1):
    """一个未关闭周期内的 stable-key 映射稳定；修复关闭后同问题复发会得到新任务 ID。"""
    identity = stable_key.strip().lower() + '#%d' % episode
    token = int(hashlib.sha256(identity.encode('utf-8')).hexdigest()[:12], 16) % 100000000
    return 'R%d-T%08d' % (batch, token)


def parse_repair_tasks(text, record_name, batch):
    """解析收口记录里的 task 围栏。无遗留返回 []；坏围栏拒绝整次 --batches，避免静默丢任务。"""
    out, keys = [], set()
    for body in re.findall(r'```task\s*\n(.*?)\n```', text or '', re.S | re.I):
        values = {}
        for raw in body.splitlines():
            m = re.match(r'^([a-z][a-z-]*)\s*:\s*(.*)$', raw.strip(), re.I)
            if m:
                values[m.group(1).lower()] = m.group(2).strip()
        missing = [k for k in REPAIR_FIELDS if not values.get(k)]
        if missing:
            raise ValueError('%s 的返工任务缺字段：%s' % (record_name, ', '.join(missing)))
        key = values['stable-key'].lower()
        if not re.fullmatch(r'[a-z0-9][a-z0-9._-]{2,79}', key):
            raise ValueError('%s 的 stable-key 非法：%s' % (record_name, values['stable-key']))
        if key in keys:
            raise ValueError('%s 重复 stable-key：%s' % (record_name, key))
        keys.add(key)
        paths = split_list(values['paths'])
        if not paths or any(not path_valid(p) for p in paths):
            raise ValueError('%s/%s 的 paths 须为无通配符的仓库相对路径' % (record_name, key))
        module = values['module']
        if not re.fullmatch(r'M\d+', module):
            raise ValueError('%s/%s 的 module 须为 M<n>' % (record_name, key))
        edges = split_list(values['edges'])
        if any(not re.fullmatch(r'E-\d{1,3}', e) for e in edges):
            raise ValueError('%s/%s 的 edges 须为 E-XX 或 none' % (record_name, key))
        source_tasks = split_list(values['source-tasks'])
        deps = split_list(values['depends-on'])
        if not source_tasks or not deps:
            raise ValueError('%s/%s 须列出来源任务与前置依赖' % (record_name, key))
        deps = sorted(set(deps) | set(source_tasks))
        if values['severity'].upper() not in ('S1', 'S2', 'S3'):
            raise ValueError('%s/%s 的 severity 须为 S1/S2/S3' % (record_name, key))
        if values['jev'].lower() != 'none' and not all(marker in values['jev'] for marker in ('model=', 'adopt=')):
            raise ValueError('%s/%s 的 jev 须为 none 或包含真实 model= 与 adopt= 证据' % (record_name, key))
        estimate = est_days(values['estimate'])
        if not estimate or estimate <= 0:
            raise ValueError('%s/%s 的 estimate 须为正数；粒度由交付与验收责任判断' % (record_name, key))
        capabilities = split_list(values['capabilities'])
        if not capabilities or not set(capabilities) <= {'frontend','backend','cli','desktop','docs','types','productJudgment'}:
            raise ValueError('REPAIR_CAPABILITY_INVALID '+key)
        if values['stage'] not in ('primitive','integration'):
            raise ValueError('REPAIR_STAGE_INVALID '+key)
        if values['stage'] == 'primitive' and not values.get('integration-task'):
            raise ValueError('REPAIR_INTEGRATION_OWNER_MISSING '+key)
        out.append({'id': repair_id(batch, key), 'stableKey': key, 'record': record_name,
                    'batch': batch, 'title': values['title'], 'module': module,
                    'sourceTasks': source_tasks, 'deps': deps,
                    'input': values['input'], 'output': values['output'], 'accept': values['acceptance'],
                    'edges': edges, 'paths': paths, 'est': estimate, 'severity': values['severity'].upper(),
                    'jev': values['jev'], 'capabilities': capabilities, 'stage': values['stage'],
                    'ruleIds': split_list(values['rule-ids']), 'integrationTask': values.get('integration-task'),
                    'wiring': split_list(values.get('wiring', 'none'))})
    return out


def collect_repair_tasks(records):
    """Merge identical stable-key records; contradictory definitions stop publication."""
    first, origins = {}, {}
    fields = ('title','module','deps','input','output','accept','edges','paths',
              'capabilities','stage','ruleIds','integrationTask','wiring')
    for _, record in sorted(records.items(), key=lambda item:item[1]['round']):
        for task in record.get('repairTasks', []):
            key = (task['batch'], task['stableKey'], task.get('episode', 1))
            batch_tasks = tuple(record['tasks'])
            if key in origins and origins[key] != batch_tasks:
                raise ValueError('同一 stable-key/周期出现在不同任务集合的批次：'+task['stableKey'])
            origins[key] = batch_tasks
            if key in first:
                changed = [field for field in fields if first[key].get(field) != task.get(field)]
                if changed:
                    raise ValueError('EVIDENCE_CONFLICT '+task['stableKey']+': '+','.join(changed))
                if first[key]['id'] != task['id']:
                    raise ValueError('返工任务 stable-key 映射不稳定：'+task['stableKey'])
            first.setdefault(key, task)
    ids = {}
    for task in first.values():
        identity = (task['stableKey'], task.get('episode', 1))
        if task['id'] in ids and ids[task['id']] != identity:
            raise ValueError('返工任务 ID 哈希冲突：'+task['id'])
        ids[task['id']] = identity
    return sorted(first.values(), key=lambda task:task['id'])


def check_repair_integration_owners(originals, repairs):
    """The integration owner of a primitive repair task must exist: a 19 节 task or another repair task."""
    known = set(originals) | {task['id'] for task in repairs}
    for task in repairs:
        owner = task.get('integrationTask')
        if owner and (owner not in known or owner == task['id']):
            raise ValueError('REPAIR_INTEGRATION_OWNER_UNKNOWN %s: %s 的 integration-task 必须是已存在的其他任务：%s'
                             % (task.get('stableKey', ''), task['id'], owner))


REPAIR_FIX_HINTS = {
    'H03': 'paths 只写无通配符的仓库相对路径', 'H04': 'paths 至少列一个要改的文件', 'H05': '把必须先完成的任务写进 depends-on',
    'H06': '核对 capabilities 与任务提供的能力', 'H07': 'output 里的路径须是合法仓库相对路径', 'H08': 'output 里出现的文件必须在 paths 内，或从 output 删掉',
    'H09': 'stage: primitive 要填 integration-task', 'H10': 'integration-task 须是已存在的其他任务', 'H14': 'wiring 只用已在 handoff.wiring 登记的类别，或填 none',
    'CAPABILITY_REQUIRED': 'capabilities 至少填一项', 'CAPABILITY_INVALID': 'capabilities 只用 frontend/backend/cli/desktop/docs/types/productJudgment',
}


def repair_contract_blockers(root, records, ids=None):
    """BLOCK-level contract issues of repair tasks, from the analysis behind the console readiness; {task id: [text]}."""
    root = Path(root).resolve()
    pres_path = root/'_run/presentation.json'
    if not pres_path.is_file():
        return {}
    groups, by_num = collect(root)
    if not groups:
        return {}
    from handoff_contract import with_local_config
    pres = with_local_config(root, require_schema(read_json(pres_path, {}), pres_path))
    data = extract(by_num)
    repairs, contracts = inject_repair_tasks(data, records, pres.get('handoff') or {})
    checked = analyze(root, data['tasks'], pres, data['edges'], data['endpoints'], contracts)
    wanted = {task['id'] for task in repairs} if ids is None else set(ids)
    out = {}
    for item in checked['issues']:
        if item['level'] != 'BLOCK':
            continue
        hint = REPAIR_FIX_HINTS.get(item['code'])
        for tid in item.get('taskIds') or []:
            if tid in wanted:
                out.setdefault(tid, []).append('[%s] %s%s' % (item['code'], item['msg'], '（' + hint + '）' if hint else ''))
    return out


def inject_repair_tasks(data, records, handoff=None):
    """覆盖层任务只进派发/契约数据，不改 19 节，也不参与原任务的批次分层。"""
    repairs = collect_repair_tasks(records)
    originals = {t['id'] for t in data['tasks']}
    check_repair_integration_owners(originals, repairs)
    modules = {m['id'] for m in data['modules']}
    edges = {e['id'] for e in data['edges']}
    groups, names = task_groups(data['tasks'], handoff)
    repair_ids = {task['id'] for task in repairs}
    contracts = {}
    for task in repairs:
        if task['id'] in originals:
            raise ValueError('返工任务 ID 与 19 节冲突：' + task['id'])
        record = records[task['record']]
        if not set(task['sourceTasks']).issubset(set(record['tasks'])):
            raise ValueError('%s 的 source-tasks 不属于来源收口记录的任务集合' % task['id'])
        home = record_home(record, groups, names)
        unknown = [d for d in task['deps'] if d not in originals and d not in repair_ids]
        if unknown:
            raise ValueError('%s 的 depends-on 含未知任务：%s' % (task['id'], ', '.join(unknown)))
        if task['id'] in task['deps']:
            raise ValueError('%s 不能依赖自己' % task['id'])
        if any(s not in originals for s in task['sourceTasks']):
            raise ValueError('%s 的 source-tasks 含未知的 19 节原任务' % task['id'])
        if task['module'] not in modules:
            raise ValueError('%s 的 module 不存在：%s' % (task['id'], task['module']))
        if any(e not in edges for e in task['edges']):
            raise ValueError('%s 的 edges 含未知边界' % task['id'])
        item = {k: task[k] for k in ('id', 'title', 'module', 'deps', 'input', 'output', 'accept', 'est', 'edges')}
        item.update({'repair': True, 'stableKey': task['stableKey'], 'sourceBatch': task['batch'],
                     'sourceTasks': task['sourceTasks'], 'sourceBatchTasks': record['tasks'],
                     'currentSourceBatch': None if home is None else home + 1, 'record': task['record'],
                     'severity': task['severity'], 'jev': task['jev']})
        data['tasks'].append(item)
        contracts[task['id']] = {'supportPaths': task['paths'], 'outputPaths': [],
            'capabilities': task['capabilities'], 'stage': task['stage'], 'ruleIds': task['ruleIds'],
            'wiring': task.get('wiring', []), 'sectionRefs': []}
        if task.get('integrationTask'):
            contracts[task['id']]['integrationTask'] = task['integrationTask']
    deps_of = {task['id']: task['deps'] for task in repairs}
    seen, visiting = set(), set()

    def walk(tid):
        if tid in visiting:
            raise ValueError('返工任务存在依赖环：' + tid)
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
    return repairs, contracts






def write_batches(root):
    """Import explicit results and rebuild all consumers as one recoverable operation."""
    import maintain_docs
    from workflow_data import mutate_transaction
    root = Path(root).resolve()
    def publish():
        records = import_batch_records(root)
        maintain_docs.build(root)
        print(json.dumps({'status':'generated','records':len(records)}, ensure_ascii=False))
        return 0
    version = digest({path.name:hashlib.sha256(path.read_bytes()).hexdigest()
                      for path in sorted((root/'_run/batches').glob('*.md'))})
    return mutate_transaction(root, 'batch-publish-'+version, publish,
                              owned=maintain_docs.BUILD_OUTPUTS + ['_run/batch-records/'],
                              extra_paths=[Path(resolve_roots(root)['projectRoot']) / name for name in ('AGENTS.md', 'CLAUDE.md')])


def mark_landed(root, ids):
    """Confirm recorded MERGED facts and regenerate their display projection."""
    runtime = read_runtime(root, ids)
    missing = [task for task in ids if runtime.get('tasks', {}).get(task, {}).get('githubState') != 'MERGED']
    if runtime.get('status') != 'current' or missing:
        print(json.dumps({'status': 'blocked', 'code': 'MERGE_UNVERIFIED', 'tasks': missing,
                          'source': '_run/runtime-state.json', 'retry': 'maintain_docs.py DOCS refresh-runtime'}, ensure_ascii=False))
        return 1
    print('GitHub MERGED已核验：' + '、'.join(ids))
    return 0


def compile_timeout(task_count):
    """Seconds allowed for one prompt compilation.

    UNATTENDED_RUN_COMPILE_TIMEOUT overrides it; otherwise 60 seconds, or 30 plus 2 per task
    when that is more. A fixed short limit rolled back whole builds on a loaded machine.
    """
    configured = os.environ.get('UNATTENDED_RUN_COMPILE_TIMEOUT')
    if configured:
        try:
            seconds = float(configured)
        except ValueError:
            seconds = 0
        if seconds <= 0:
            raise ValueError('UNATTENDED_RUN_COMPILE_TIMEOUT 必须是正的秒数：' + configured)
        return seconds
    return max(60.0, 30.0 + 2.0 * task_count)


def compile_prompts(payload, maintenance):
    """Run the shared compiler under node; after a timeout, retry once with twice the time.

    Returns the completed process, or None when both attempts timed out. The limits also go
    to compile_prompts.js, whose vm timeouts must not fire before the process limit does.
    """
    limit = compile_timeout(len((payload.get('data') or {}).get('tasks') or []))
    script = str(Path(__file__).with_name('compile_prompts.js'))
    for attempt in (1, 2):
        seconds = limit * attempt
        request = json.dumps({'payload': payload, 'maintenance': maintenance,
                              'limits': {'loadMs': int(seconds * 250), 'compileMs': int(seconds * 750)}}, ensure_ascii=False)
        try:
            compiled = subprocess.run(['node', script], input=request, text=True, encoding='utf-8',
                                      capture_output=True, timeout=seconds)
        except subprocess.TimeoutExpired:
            pass
        else:
            if compiled.returncode == 0 or 'ERR_SCRIPT_EXECUTION_TIMEOUT' not in (compiled.stderr or ''):
                return compiled
        print(json.dumps({'status': 'retrying' if attempt == 1 else 'blocked', 'code': 'PROMPT_COMPILE_TIMEOUT',
                          'seconds': seconds, 'attempt': attempt}, ensure_ascii=False))
    return None


def orch_line(pres, blocks):
    if blocks:
        return "presentation.json（%d 块）" % len(blocks)
    if pres:
        return "默认排布（presentation.json 在，但没写 blocks）"
    return "默认（未提供 presentation.json）"


def _normalize_blueprint(bp):
    if not isinstance(bp, dict) or not bp:
        return None
    keep = {}
    for k in ('archetype', 'primaryFocus', 'zones', 'metricOwnership', 'surfaceTiers'):
        if k in bp and bp[k] is not None:
            keep[k] = bp[k]
    for k, v in bp.items():
        if k not in keep and v is not None:
            keep[k] = v
    return keep or None


def _clean_style_term_text(value):
    txt = str(value or '')
    txt = re.sub(r'\[([^\]]+)\]\(https?://[^)]+\)', r'\1', txt)
    txt = re.sub(r'https?://\S+', '', txt)
    return re.sub(r'\s+', ' ', txt).strip(' \t\r\n-–—:：;；')


def _normalize_style_terms(raw_terms):
    if not isinstance(raw_terms, list):
        return []
    out = []
    seen = set()
    total_chars = 0
    for item in raw_terms:
        term, definition = '', ''
        if isinstance(item, dict):
            term = _clean_style_term_text(item.get('term') or item.get('title') or item.get('name'))
            definition = _clean_style_term_text(item.get('definition') or item.get('tagline') or item.get('summary') or item.get('desc'))
        elif isinstance(item, str):
            cleaned = _clean_style_term_text(item)
            if not cleaned:
                continue
            parts = re.split(r'\s*[:：]\s*', cleaned, maxsplit=1)
            term = parts[0].strip()
            definition = parts[1].strip() if len(parts) > 1 else ''
        else:
            continue
        if not term:
            continue
        key = term.lower()
        if key in seen:
            continue
        if len(term) > 40:
            term = term[:39].rstrip() + '…'
        compact = term + ('：' + definition if definition else '')
        if len(compact) > 80:
            allow_def = max(0, 80 - len(term) - 2)
            definition = (definition[:allow_def].rstrip() + '…') if allow_def > 1 else ''
            compact = term + ('：' + definition if definition else '')
        sep_cost = 1 if out else 0
        if total_chars + sep_cost + len(compact) > 320:
            remain = 320 - total_chars - sep_cost
            if remain >= len(term) + 4 and definition:
                allow_def = remain - len(term) - 2
                definition = definition[:allow_def].rstrip() + '…'
                compact = term + '：' + definition
            elif remain >= len(term) and not definition:
                compact = term
            else:
                break
        seen.add(key)
        total_chars += sep_cost + len(compact)
        entry = {'term': term, 'definition': definition} if definition else {'term': term}
        out.append(entry)
        if len(out) >= 8:
            break
    return out


_BP_CORE_KEYS = ('archetype', 'primaryFocus', 'zones', 'metricOwnership', 'surfaceTiers')


def _is_valid_bp_dict(bp):
    return isinstance(bp, dict) and any(bp.get(k) for k in _BP_CORE_KEYS)


def _extract_sec11_blueprints(root):
    """Fallback: extract layout-blueprint fences from section 11 when style-ledger and handoff.design omit them."""
    try:
        paths = source_file(root, 11)
    except ValueError:
        return {}, None
    if len(paths) != 1 or not paths[0].is_file():
        return {}, None
    body = paths[0].read_text(encoding='utf-8-sig').strip()
    if not body or '不适用' in body[:40]:
        return {}, None
    declared_pages = []
    try:
        for raw_decl in entry_declaration_blocks(body):
            parsed_decl = json.loads(raw_decl)
            if isinstance(parsed_decl, dict) and isinstance(parsed_decl.get('pages'), list):
                for p in parsed_decl['pages']:
                    if isinstance(p, dict) and str(p.get('id') or '').strip():
                        declared_pages.append(str(p['id']).strip())
    except (ValueError, TypeError):
        pass
    by_page = {}
    unnamed = []
    for m in re.finditer(r'```(layout-blueprint|json)\s*\n(.*?)```', body, re.S | re.I):
        lang, raw = m.group(1).lower(), m.group(2).strip()
        if lang == 'json' and not any(tok in raw for tok in ('"layoutBlueprint"', '"layoutBlueprints"', '"metricOwnership"')):
            continue
        try:
            parsed = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(parsed, dict):
            continue
        matched_wrapper = False
        if isinstance(parsed.get('layoutBlueprints'), dict):
            matched_wrapper = True
            for k, v in parsed['layoutBlueprints'].items():
                nb = _normalize_blueprint(v)
                if _is_valid_bp_dict(nb):
                    by_page[str(k)] = nb
        if isinstance(parsed.get('pages'), list):
            matched_wrapper = True
            for idx, p in enumerate(parsed['pages']):
                if isinstance(p, dict) and isinstance(p.get('layoutBlueprint'), dict):
                    nb = _normalize_blueprint(p['layoutBlueprint'])
                    if _is_valid_bp_dict(nb):
                        pid = str(p.get('id') or p.get('pageId') or ('page-%d' % (idx + 1))).strip()
                        by_page[pid] = nb
        if isinstance(parsed.get('layoutBlueprint'), dict):
            matched_wrapper = True
            inner = parsed['layoutBlueprint']
            nb = _normalize_blueprint(inner)
            if _is_valid_bp_dict(nb):
                pid = str(parsed.get('pageId') or parsed.get('id') or parsed.get('page')
                          or inner.get('pageId') or inner.get('id') or '').strip()
                if pid:
                    by_page[pid] = nb
                else:
                    unnamed.append(nb)
        if not matched_wrapper:
            nb = _normalize_blueprint(parsed)
            if _is_valid_bp_dict(nb):
                pid = str(parsed.get('pageId') or parsed.get('id') or parsed.get('page') or '').strip()
                if pid:
                    by_page[pid] = nb
                else:
                    unnamed.append(nb)
    top_bp = None
    if len(unnamed) == 1:
        top_bp = unnamed[0]
        if len(declared_pages) == 1 and declared_pages[0] not in by_page:
            by_page[declared_pages[0]] = unnamed[0]
    elif len(unnamed) > 1:
        top_bp = unnamed[0]
        for idx, nb in enumerate(unnamed):
            pid = declared_pages[idx] if idx < len(declared_pages) else ('page-%d' % (idx + 1))
            by_page.setdefault(pid, nb)
    return by_page, top_bp


def build_style_ledger(root, pres):
    """Compile _run/style-ledger.json into a compact prompt card (~400-600 tokens), component/page inventory, styleTerms, and layoutBlueprints."""
    ho = pres.get('handoff') or {}
    design = ho.get('design') or {}
    ledger_path = root / '_run/style-ledger.json'
    has_file = ledger_path.is_file()
    ledger = read_json(ledger_path, {}) if has_file else {}
    if not isinstance(ledger, dict):
        ledger = {}
    design_bps = design.get('layoutBlueprints') if isinstance(design.get('layoutBlueprints'), dict) else {}
    design_bp = _normalize_blueprint(design.get('layoutBlueprint'))
    style_terms = _normalize_style_terms(ledger.get('styleTerms')) or _normalize_style_terms(design.get('styleTerms'))
    pages = []
    blueprints = {}
    for k, v in design_bps.items():
        nb = _normalize_blueprint(v)
        if nb:
            blueprints[str(k)] = nb
    raw_bps = ledger.get('layoutBlueprints')
    if isinstance(raw_bps, dict):
        for k, v in raw_bps.items():
            nb = _normalize_blueprint(v)
            if nb:
                blueprints[str(k)] = nb
    for p in (ledger.get('pages') or []):
        if not isinstance(p, dict):
            continue
        pid = str(p.get('id') or p.get('pageId') or p.get('name') or '').strip()
        p_entry = {}
        for fk in ('id', 'path', 'type', 'density', 'container', 'viewports', 'slots'):
            if p.get(fk) is not None:
                p_entry[fk] = p.get(fk)
        if pid and 'id' not in p_entry:
            p_entry['id'] = pid
        pbp = _normalize_blueprint(p.get('layoutBlueprint')) or (blueprints.get(pid) if pid else None)
        if pbp:
            p_entry['layoutBlueprint'] = pbp
            if pid:
                blueprints[pid] = pbp
        if p_entry:
            pages.append(p_entry)
    top_bp = _normalize_blueprint(ledger.get('layoutBlueprint')) or design_bp
    if not blueprints and not top_bp:
        sec11_bps, sec11_top = _extract_sec11_blueprints(root)
        if sec11_bps:
            blueprints.update(sec11_bps)
            for p_entry in pages:
                pid = str(p_entry.get('id') or '').strip()
                if pid and pid in blueprints and 'layoutBlueprint' not in p_entry:
                    p_entry['layoutBlueprint'] = blueprints[pid]
        if sec11_top and not top_bp:
            top_bp = sec11_top
    if not has_file and not blueprints and not top_bp and not style_terms:
        return None
    tokens = [t for t in (ledger.get('tokens') or []) if isinstance(t, dict) and t.get('name')]
    forbidden = [str(x).strip() for x in (ledger.get('forbidden') or []) if str(x).strip()]
    comps = []
    for c in (ledger.get('components') or []):
        if isinstance(c, dict) and c.get('name'):
            item = {'name': c.get('name', ''), 'path': c.get('path', ''), 'states': list(c.get('states') or [])}
            if c.get('slots') is not None:
                item['slots'] = list(c.get('slots') or [])
            comps.append(item)
    parts = []
    has_base_inventory = bool(tokens or forbidden or comps)
    if (design.get('style') or design.get('register')) and has_file and has_base_inventory:
        parts.append('register=%s; slug=%s' % (design.get('register', ''), design.get('style', '')))
    if tokens:
        tok_str = '; '.join('%s=%s' % (t['name'], t.get('value', '')) for t in tokens[:18])
        if len(tokens) > 18:
            tok_str += '; (+%d)' % (len(tokens) - 18)
        parts.append('tokens: ' + tok_str)
    if forbidden:
        parts.append('禁用: ' + '；'.join(forbidden[:6]))
    card = ' | '.join(parts)
    if len(card) > 1200:
        card = card[:1197] + '...'
    out = {'schemaVersion': 2,
           'foundationTask': ledger.get('foundationTask') or design.get('foundationTask') or ho.get('frontendBase'),
           'card': card,
           'tokensCount': len(tokens),
           'components': comps,
           'pages': pages,
           'densityWaivers': ledger.get('densityWaivers') if isinstance(ledger.get('densityWaivers'), dict) else {}}
    if ledger.get('slots') is not None:
        out['slots'] = ledger.get('slots')
    if blueprints:
        out['layoutBlueprints'] = blueprints
    if top_bp:
        out['layoutBlueprint'] = top_bp
    if style_terms:
        out['styleTerms'] = style_terms
    return out


def build_code_neighbourhood(root, roots, data, checked):
    """Compute per-task file-level import neighbourhood from _run/code_graph.json or sibling scan_repo.py."""
    graph_file = root / '_run/code_graph.json'
    graph = read_json(graph_file, {}) if graph_file.is_file() else {}
    if not (isinstance(graph, dict) and graph.get('files')):
        proj = Path(roots.get('projectRoot') or '')
        scan_path = Path(__file__).resolve().with_name('scan_repo.py')
        if not scan_path.is_file():
            scan_path = Path(__file__).resolve().parents[2] / 'obsidian-vault/scripts/scan_repo.py'
        if proj.is_dir() and scan_path.is_file():
            try:
                import importlib.util
                spec = importlib.util.spec_from_file_location('build_scan_repo', scan_path)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                graph = mod.build_file_graph(str(proj), max_files=400)
            except (ImportError, OSError, ValueError):
                graph = {}
    files = (graph.get('files') or {}) if isinstance(graph, dict) else {}
    if not files:
        return {}
    out = {}
    ep = checked.get('effectivePaths') or {}
    for task in data.get('tasks') or []:
        tid = task['id']
        tpaths = [str(p).strip().rstrip('/') for p in (ep.get(tid) or []) if str(p).strip()]
        if not tpaths:
            continue
        targets = {f for f in files for p in tpaths if f == p or f.startswith(p + '/')}
        if not targets:
            continue
        imps = sorted({x for f in targets for x in (files.get(f) or {}).get('imports') or [] if x not in targets})[:10]
        by = sorted({x for f in targets for x in (files.get(f) or {}).get('importedBy') or [] if x not in targets})[:10]
        if imps or by:
            out[tid] = {'imports': imps, 'importedBy': by}
    return out


def _git_tracked_rel_set(project_root, candidate_paths):
    import subprocess
    proj = Path(project_root).resolve()
    rels = []
    by_rel = {}
    for p in candidate_paths:
        try:
            r = Path(p).resolve().relative_to(proj).as_posix()
            rels.append(r)
            by_rel[r] = Path(p).resolve()
        except ValueError:
            continue
    if not rels:
        return set()
    proc = subprocess.run(
        ['git', '-C', str(proj), '-c', 'core.quotepath=false', 'ls-files', '--', *rels],
        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15,
    )
    if proc.returncode != 0:
        return set()
    return {by_rel[ln.strip()] for ln in proc.stdout.splitlines() if ln.strip() in by_rel}


def rebuild_ignored_projections(docs):
    """Refresh gitignored derived projections (`_run/review.json`, `docs-data.js`, `_run/dispatch.json`, `_run/progress.js`)
    after PR merges or external fast-forwards WITHOUT touching any tracked repository file (`git status` stays 100% clean)."""
    import io
    import contextlib
    import review as _review_mod
    root = Path(docs).resolve()
    roots = resolve_roots(root)
    proj_root = Path(roots['projectRoot']).resolve()
    cur_sv = source_version(root)
    rev_file = root / '_run/review.json'
    tracked_rev = _git_tracked_rel_set(proj_root, [rev_file])
    if rev_file not in tracked_rev:
        old_rev = read_json(rev_file, {}) or {}
        if old_rev.get('sourceVersion') != cur_sv:
            rep = _review_mod.review(str(root))
            rev_bytes = encode({
                'sourceVersion': cur_sv,
                'block': rep.count(_review_mod.BLOCK),
                'warn': rep.count(_review_mod.WARN),
                'info': rep.count(_review_mod.INFO),
                'items': rep.items,
            })
            atomic_publish(root, 'proj-rev-' + digest(rev_bytes)[:24], {rev_file: rev_bytes}, projection=True)
    with contextlib.redirect_stdout(io.StringIO()):
        return main([str(root), '--projections-only'])


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    projections_only = False
    if '--projections-only' in args:
        projections_only = True
        args = [a for a in args if a != '--projections-only']
    if '--landed' in args:
        index = args.index('--landed')
        return mark_landed(args[0], args[index + 1:]) if index == 1 and len(args) > 2 else 2
    if '--batches' in args:
        return write_batches(args[0]) if len(args) == 2 else 2
    if len(args) != 1 or not Path(args[0]).is_dir():
        print('用法：python build_docs.py DOCS')
        return 2
    root = Path(args[0]).resolve()
    roots = resolve_roots(root)
    from handoff_contract import absolute_notation, with_local_config
    pres = with_local_config(root, require_schema(read_json(root / '_run/presentation.json', {}), root / '_run/presentation.json'))
    ho = pres.get('handoff') or {}
    if absolute_notation(ho.get('docsPath')):
        print(json.dumps({'status':'blocked','code':'DOCS_PATH_ABSOLUTE','missing':'handoff.docsPath relative to the project root',
                          'source':'_run/presentation.json','retry':'node DOCS/_run/run.js maintain_docs.py DOCS migrate --root PROJECT --transaction ID'}, ensure_ascii=False))
        return 2
    missing = [key for key in ('repo', 'docsPath', 'mainBranch', 'branchPrefix') if not ho.get(key)]
    if missing:
        print(json.dumps({'status':'blocked','code':'HANDOFF_CONFIG_MISSING','missing':missing,'source':'_run/presentation.json'}, ensure_ascii=False))
        return 2
    try:
        docs_relative = root.relative_to(Path(roots['projectRoot'])).as_posix()
    except ValueError:
        raise ValueError('DOCUMENT_WORKTREE_MAPPING_REQUIRED: 文档根必须有已确认的仓库相对位置')
    groups, by_num = collect(root)
    if not groups:
        print('blocked: 没有有效章节')
        return 2
    data = extract(by_num)
    records = read_batch_records(root)
    repair_tasks, repair_contracts = inject_repair_tasks(data, records, ho)
    checked = analyze(root, data['tasks'], pres, data['edges'], data['endpoints'], repair_contracts)
    report = read_json(root / '_run/review.json', {})
    checked['readiness'] = readiness(root, checked, report.get('items', []))
    if report.get('sourceVersion') != checked['sourceVersion']:
        for entry in checked['readiness'].values():
            entry['ready'] = False
            entry.setdefault('blockers', []).append('结构检查缺失或已过期')
    data['tasks'] = [dict(task) for task in data['tasks']]
    runtime = read_runtime(root, [task['id'] for task in data['tasks']])
    progress = {key:value['status'] for key,value in runtime.get('tasks', {}).items()}
    catalog = load_catalog()
    names = [item['name'] for item in catalog]
    for skills in (ho.get('taskSkills') or {}).values():
        names.extend(item['name'] for item in skills)
    availability = discover_skills(ho, names)
    context_files = {}
    spec = root / '_run/stylekit-spec.json'
    if spec.is_file():
        raw_spec_bytes = spec.read_bytes()
        if str(((ho.get('design') or {}).get('register') or '')).strip() == 'product':
            sanitize_stylekit_spec_file(spec, register='product', write_back=False)
        context_files['_run/stylekit-spec.json'] = {'path':spec.as_posix(),'version':hashlib.sha256(raw_spec_bytes).hexdigest()}
    main_reviews = (read_code_reviews(root).get('records') or []) if root.is_dir() else []
    import bridge as _bridge_rt
    for task in data['tasks']:
        current = runtime.get('tasks', {}).get(task['id'], {})
        binding = current.get('binding') or {}
        if current.get('githubState') == 'MERGED':
            task_docs = root
        elif binding.get('worktree'):
            task_docs = Path(binding['worktree']) / ('' if docs_relative == '.' else docs_relative)
        else:
            task['codeRefs'] = []
            continue
        snapshots = read_code_refs(task_docs, [task])
        if task['id'] in snapshots:
            context_files['图谱/任务/'+task['id']+'.md'] = snapshots[task['id']]
        if current.get('githubState') != 'MERGED' and task_docs.is_dir():
            chk_c_hash = (checked['contracts'].get(task['id']) or {}).get('hash')
            short_c_hash = chk_c_hash if (chk_c_hash and binding.get('contractHash') == chk_c_hash) else None
            wt_rev_c = _bridge_rt._resolve_in_flight_worktree_contract(root, task_docs, task['id'], short_c_hash)
            if wt_rev_c:
                binding['contractHash'] = wt_rev_c['hash']
                current['contractHash'] = wt_rev_c['hash']
                checked['contracts'][task['id']] = wt_rev_c['contract']
                if wt_rev_c['effectivePaths'] is not None:
                    checked['effectivePaths'][task['id']] = wt_rev_c['effectivePaths']
                if wt_rev_c['readiness'] is not None:
                    checked['readiness'][task['id']] = wt_rev_c['readiness']
                t_row = wt_rev_c.get('taskRow')
                if isinstance(t_row, dict):
                    for fld in ('title', 'input', 'output', 'accept', 'deps', 'edges', 'est', 'module'):
                        if fld in t_row:
                            task[fld] = t_row[fld]
            wt_heads = (read_json(task_docs / '_run/task-heads.json', {}) or {}).get('tasks') or {}
            h_rec = wt_heads.get(task['id']) or {}
            if isinstance(h_rec.get('head'), str) and len(h_rec['head']) >= 40:
                binding['head'] = h_rec['head']
                current['head'] = h_rec['head']
            wt_revs = read_code_reviews(task_docs).get('records') or []
            seen_rids = set()
            merged_revs = []
            for r in wt_revs + main_reviews:
                rid = r.get('recordId')
                if r.get('taskId') == task['id'] and rid not in seen_rids:
                    seen_rids.add(rid)
                    merged_revs.append(r)
            c_hash = binding.get('contractHash')
            cur_head = binding.get('head')
            current['hasPriorRework'] = any(r.get('verdict') == 'rework' for r in merged_revs)
            exact_revs = [r for r in merged_revs if r.get('contractHash') == c_hash and r.get('head') == cur_head]
            rework_revs = [r for r in merged_revs if r.get('contractHash') == c_hash and r.get('verdict') == 'rework']
            latest_exact = max(exact_revs, key=lambda r: r.get('round', 0)) if exact_revs else None
            latest_rework = max(rework_revs, key=lambda r: r.get('round', 0)) if rework_revs else None
            active_rev = latest_exact or latest_rework
            if not active_rev and merged_revs and merged_revs[-1].get('verdict') == 'rework':
                active_rev = merged_revs[-1]
            if active_rev:
                current['reviewRound'] = active_rev.get('round', 0) if active_rev.get('contractHash') == c_hash else 0
                current['reviewRecordId'] = active_rev.get('recordId')
                current['reviewVerdict'] = latest_exact.get('verdict') if latest_exact else None
                is_rework = active_rev.get('verdict') == 'rework'
                current['reworkItems'] = list(active_rev.get('reworkItems') or []) if is_rework else []
                current['reviewEvidence'] = list(active_rev.get('evidence') or [])[:8] if is_rework else []
                current['reworkPrompt'] = _bridge_rt.resolve_task_rework_prompt(root, task_docs, task['id'], active_rev) if is_rework else ''
    resolved_pres = json.loads(json.dumps(pres))
    resolved_pres['handoff']['projectRoot'] = roots['projectRoot'].replace('\\', '/')
    resolved_pres['handoff']['docsPath'] = root.as_posix()
    # The reader and the prompt compiler cite section blocks by path, block and version. Their text is read from the sources
    # (read_context.py --task), so the payload does not repeat every cited section once per task.
    cited = json.loads(json.dumps(checked))
    for contract in cited['contracts'].values():
        for reference in contract['context'].get('sectionRefs', []):
            reference.pop('content', None)
    payload = {'schemaVersion':2,'docsRelative':docs_relative,'project':pres.get('project') or root.name,
               'sourceVersion':checked['sourceVersion'],'flowVersion':compiler_hash(),
               'generated':datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
               'groups':groups,'data':data,'pres':resolved_pres,'handoff':cited,
               'review':{'block':report.get('block',0),'warn':report.get('warn',0),'current':report.get('sourceVersion')==checked['sourceVersion']},
               'index':chip_index(data),'runtime':runtime,'progress':progress,'batchRecords':records,
               'repairTasks':repair_tasks,'skillCatalog':catalog,'skillAvailability':availability,'contextFiles':context_files,
               'styleLedger':build_style_ledger(root, resolved_pres),
               'codeNeighbourhood':build_code_neighbourhood(root, roots, data, checked)}
    ledger = root / '04-执行' / '遗留issue-20261024.md'
    if ledger.is_file():
        # Project issues keep their own status, dependencies and PR history outside the batch DAG.
        from packjoyu_ledger import inject_issue_tasks
        overlay = dict(data, tasks=list(data['tasks']))
        payload['issues'], _ = inject_issue_tasks(overlay, root)
    maintenance = {'pendingTasks':[], 'needsReview':sorted(read_json(root / '_run/revalidation.json', {}))}
    marker_file = root / '_run/maintenance.js'
    if marker_file.is_file():
        maintenance = json.loads(js_payload(read(marker_file), 'window.MAINTENANCE = '))
    compiled = compile_prompts(payload, maintenance)
    if compiled is None:
        print('提示词编译超时：重试一次后仍未完成。用环境变量 UNATTENDED_RUN_COMPILE_TIMEOUT（秒）放宽时限后重跑同一命令。')
        return 2
    if compiled.returncode:
        print('提示词编译失败：'+compiled.stderr)
        return 2
    result = json.loads(compiled.stdout)
    # Compiled prompts go to _run/dispatch.json only. The reader compiles from the same payload with the same engine, so a second copy in
    # docs-data.js would be data no page reads.
    dispatch, dispatch_batches = result['tasks'], {}
    for key, batch in result['batches'].items():
        batch['contractHash'] = digest(sorted([[task, checked['contracts'][task]['hash']] for task in batch['tasks']]))
        dispatch_batches[key] = batch
    old_file = root / 'docs-data.js'
    if old_file.is_file():
        old = json.loads(js_payload(read(old_file), 'window.DOCS = '))
        if {k:v for k,v in old.items() if k!='generated'} == {k:v for k,v in payload.items() if k!='generated'}:
            payload['generated'] = old.get('generated')
    open_console_cmd = (
        '@echo off\r\n'
        'setlocal\r\n'
        'cd /d "%~dp0"\r\n'
        'where node >nul 2>nul\r\n'
        'if errorlevel 1 (\r\n'
        '  echo [unattended-run] Node.js not found in PATH. Please install Node.js first.\r\n'
        '  pause\r\n'
        '  exit /b 1\r\n'
        ')\r\n'
        'node "_run' + chr(92) + 'run.js" bridge.py . open --trust-here\r\n'
        'if errorlevel 1 pause\r\n'
    ).encode('ascii')
    open_console_posix = (
        '#!/bin/sh\n'
        'cd "$(dirname "$0")" || exit 1\n'
        'exec node "_run/run.js" bridge.py . open --trust-here\n'
    ).encode('ascii')
    if projections_only:
        proj_candidates = {
            root / 'docs-data.js': ('window.DOCS = ' + json.dumps(payload, ensure_ascii=False) + ';\n').encode('utf-8'),
            root / '_run/dispatch.json': encode({'schemaVersion': 2, 'sourceVersion': checked['sourceVersion'], 'tasks': dispatch, 'batches': dispatch_batches}),
            root / '_run/progress.js': ('window.PROGRESS = ' + json.dumps(progress, ensure_ascii=False) + ';\n').encode('utf-8'),
        }
        if not marker_file.exists():
            proj_candidates[marker_file] = ('window.MAINTENANCE = ' + json.dumps(maintenance) + ';\n').encode('utf-8')
        tracked_set = _git_tracked_rel_set(roots['projectRoot'], list(proj_candidates.keys()))
        changes = {p: c for p, c in proj_candidates.items() if p not in tracked_set}
    else:
        changes = {root/'docs-data.js':('window.DOCS = '+json.dumps(payload,ensure_ascii=False)+';\n').encode('utf-8'),
                   root/'index.html':HTML.encode('utf-8'),
                   root/'open-console.cmd':open_console_cmd,
                   root/'open-console.command':open_console_posix,
                   root/'open-console.sh':open_console_posix,
                   root/'_run/dispatch.json':encode({'schemaVersion':2,'sourceVersion':checked['sourceVersion'],'tasks':dispatch,'batches':dispatch_batches}),
                   root/'_run/progress.js':('window.PROGRESS = '+json.dumps(progress,ensure_ascii=False)+';\n').encode('utf-8')}
        if not marker_file.exists():
            changes[marker_file] = ('window.MAINTENANCE = '+json.dumps(maintenance)+';\n').encode('utf-8')
    if changes:
        atomic_publish(root, 'reader-'+digest({str(path):hashlib.sha256(content).hexdigest() for path,content in changes.items()}), changes, projection=True)
    if not projections_only and os.name != 'nt':
        for launcher_name in ('open-console.command', 'open-console.sh'):
            try:
                os.chmod(root / launcher_name, 0o755)
            except OSError:
                pass
    budget = ho.get('promptBudget',12000)
    blocked = []
    for task, prompts in dispatch.items():
        for role in ('implementation','review','resume','bug'):
            if prompts['diagnostics'][role]:
                blocked.append({'task':task,'role':role,'diagnostics':prompts['diagnostics'][role]})
            if len(prompts[role]) > budget:
                largest = sorted(prompts['sections'][role],key=lambda item:item[1],reverse=True)[:3]
                print(json.dumps({'task':task,'role':role,'characters':len(prompts[role]),'budget':budget,'largest':largest},ensure_ascii=False))
    print(json.dumps({'status':'generated','tasks':len(data['tasks']),'runtime':runtime['status'],'blockedPrompts':blocked},ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ValueError as exc:
        # A diagnostic the caller can act on (a required migration, an invalid record), not a crash.
        print('构建未完成：' + str(exc), file=sys.stderr)
        sys.exit(2)
