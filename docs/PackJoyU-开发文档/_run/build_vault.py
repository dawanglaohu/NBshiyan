#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""项目知识库构建器（Obsidian vault）

用法:
    python build_vault.py <文档目录>
    python build_vault.py <文档目录> --check          # 只校验，一个字不写
    python build_vault.py <文档目录> --root <项目根>   # 手动指定 AGENTS.md 的落点
    python build_vault.py <文档目录> --mode brownfield # 强制存量模式（默认自动判）

两种模式:
    新建 greenfield   先有文档、再有代码。19 节任务表是主干，笔记面向「即将开工」：
                      验收标准、栈分支、落地前回填。unattended-run 走的是这条。

    存量 brownfield   代码已经在跑，文档是补的。19 节任务表可以为空，主干换成
                      模块笔记 + 边界笔记，「代码位置」是最要紧的一段；项目根的
                      引导文件也换成「改之前先读、改之后就更新」的规矩。

    不传 --mode 时按 19 节判：抽到任务走新建，抽不到走存量。存量项目后续要开工，
    往 19 节加任务行即可，自动切回新建那套派活流程。

做什么:
    把 24 节文档里的表格反编译成一层原子笔记，让文档变成能用 Obsidian 打开的知识库。

    图谱/模块/M1.md      职责、依赖、下辖任务、代码位置
    图谱/任务/M1-T1.md   任务卡、验收标准、边界、代码位置、实施沉淀
    图谱/边界/E-01.md    触发与期望、被哪些任务兜底、验证记录
    _MOC.md              总索引，人和模型的统一入口
    .obsidian/app.json   把 _run/ 排除出图谱（已存在则不动）

    <项目根>/AGENTS.md   告诉 codex 之类的 CLI「这个项目的知识在哪」
    <项目根>/CLAUDE.md   同上

三类笔记全部由本脚本从表格派生，互相 [[wikilink]]。Obsidian 的 Graph View
会直接显示「模块 ← 任务 → 边界」的网络，不用手画。

★ 受保护区块 ★
    笔记里 <!-- code:begin --> … <!-- code:end --> 和
           <!-- notes:begin --> … <!-- notes:end -->
    之间的内容是人和模型回填的，重跑时原样保留，只重写区块之外的部分。
    没有这个机制，跑一次冲一次，就没人愿意回填了——知识库都是这么烂掉的。

    AGENTS.md / CLAUDE.md 同理：只替换 <!-- vault:begin --> … <!-- vault:end -->
    这一段，已有内容不动。

数据来源（靠表格解析，所以文档必须按约定用表格）:
    06 架构      | M1 | 职责 | 依赖 |
    13 边界      | E-01 | 场景 | 触发条件 | 期望行为 | 模块 |
    19 任务拆分  | M1-T1 | 标题 | 模块 | 依赖 | 输入 | 产出 | 验收标准 | 预估 |
                 （存量模式下这张表可以为空）

    _run/code_map.json   可选，由同目录的 scan_repo.py 生成：
                 {"M1": ["- `src/order/` — 模块根目录", …]}
                 模块笔记的「代码位置」还没人回填时，拿它当初始内容。
                 一旦回填过，以回填的为准，这里的内容不再顶上去。

退出码:
    0  正常
    1  --check 发现问题
    2  用法/读取错误
"""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import os
import re
import subprocess
import sys

FENCE = chr(96) * 3
GROUP_ORDER = ["00-概览", "01-约束", "02-设计", "03-质量", "04-执行", "05-附录"]

DIR_MOD, DIR_TASK, DIR_EDGE = "图谱/模块", "图谱/任务", "图谱/边界"
DIR_SECTION = "图谱/小节"
DIR_STYLE, DIR_COMP = "图谱/样式", "图谱/组件"

# 受保护区块：重跑时区块内的内容原样搬过来
BLOCK_RE = re.compile(r"<!--\s*([a-z][a-z0-9_-]*):begin\s*-->(.*?)<!--\s*\1:end\s*-->", re.S)

PH_CODE = "_（实施后回填。一行一处，格式：`路径:行号` — 说明）_"
PH_CODE_TASK = "_（**落地前必须回填**。一行一处，格式：`路径:行号` — 说明）_"
PH_CODE_MOD_BF = "_（**存量项目必填**：这个模块的代码在哪。一行一处，格式：`路径:行号` — 说明）_"
PH_NOTES_MOD = "_（本模块的设计取舍、踩过的坑。没有就留空。）_"
PH_NOTES_MOD_BF = "_（这个模块为什么长成现在这样、哪里不能碰、踩过什么坑。存量项目里这段最值钱。）_"
PH_NOTES_TASK = "_（**落地前必须回填**：怎么实现的、为什么这么选、踩了什么坑）_"
PH_NOTES_EDGE = "_（这条边界实测怎么验的、验过没有）_"
PH_VERIFICATION = "_（交审前回填：实际命令、结果、版本与证据位置）_"


# ---------- 基础工具 ----------

def read(p):
    with open(p, encoding="utf-8", newline="") as f:
        return f.read()


def write(p, text):
    d = os.path.dirname(p)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    if os.path.exists(p) and read(p) == text:
        return False
    import tempfile
    fd, temp = tempfile.mkstemp(prefix=".vault-", dir=d or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(temp, p)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return True


def tables(text):
    """抽出所有表格（已去掉分隔行）。解析规则与 unattended-run 共用，转义的竖线不分列。"""
    here = Path(__file__).resolve().parent
    runtime = here if here.name == '_run' else here.parents[1] / 'unattended-run' / 'scripts'
    if str(runtime) not in sys.path:
        sys.path.insert(0, str(runtime))
    from handoff_contract import parse_tables
    return parse_tables(text)


def rows_by_id(text, pat):
    return [r for tb in tables(text) for r in tb if r and re.fullmatch(pat, r[0])]


def cell(r, i):
    return r[i].strip() if len(r) > i else ""


def est_days(s):
    m = re.search(r"(\d+(?:\.\d+)?)\s*[dD天]", s or "")
    return float(m.group(1)) if m else 0.0


def num(v):
    """3.0 → 3，1.5 → 1.5，省得笔记里到处是 .0"""
    return int(v) if float(v) == int(v) else v


def mid(s):
    """mermaid 节点 ID 不能带连字符，M1-T1 → M1_T1"""
    return s.replace("-", "_")


def cut(s, n):
    """节点标签要短，否则图会宽到没法看。括号里的补充说明一律砍掉"""
    s = re.sub(r"[（(].*$", "", s or "").strip().replace('"', "'")
    return s if len(s) <= n else s[:n - 1] + "…"


def task_dag(tasks, modules, limit=28):
    """按模块分组的任务依赖图。任务太多就不画——糊成一团不如不画，
    那种规模去看阅读器里可点、可高亮关键路径的交互式图"""
    if not tasks:
        return None
    if len(tasks) > limit:
        return False
    by_mod = {}
    for t in tasks:
        by_mod.setdefault(t["module"], []).append(t)
    roles = {m["id"]: m["role"] for m in modules}
    L = ["graph LR"]
    for m in sorted(by_mod):
        L.append('  subgraph %s["%s　%s"]'
                 % (mid(m), m, cut(roles.get(m, "").split("：")[0], 10)))
        for t in sorted(by_mod[m], key=lambda x: x["id"]):
            L.append('    %s["%s<br/>%s"]' % (mid(t["id"]), t["id"], cut(t["title"], 12)))
        L.append("  end")
    ids = {t["id"] for t in tasks}
    for t in sorted(tasks, key=lambda x: x["id"]):
        for d in t["deps"]:
            if d in ids:
                L.append("  %s --> %s" % (mid(d), mid(t["id"])))
    return L


# ---------- 采集文档 ----------

def collect(root):
    """扫出各节正文，按节号建索引；同时记下节的文件名（wikilink 要用）"""
    by_num, titles = {}, {}
    names = [d for d in sorted(os.listdir(root))
             if os.path.isdir(os.path.join(root, d))
             and not d.startswith("_") and not d.startswith(".") and d != "图谱"]
    names.sort(key=lambda n: (GROUP_ORDER.index(n) if n in GROUP_ORDER else 99, n))
    groups = []
    for g in names:
        gd = os.path.join(root, g)
        docs = []
        for f in sorted(x for x in os.listdir(gd) if x.endswith(".md")):
            m = re.match(r"^(\d{1,2})[-_.]?\s*(.+)\.md$", f)
            if not m:
                continue
            n = int(m.group(1))
            if n in by_num:
                raise ValueError('SECTION_DUPLICATE: %02d at %s and %s' % (n, titles[n], os.path.join(gd, f)))
            by_num[n] = read(os.path.join(gd, f))
            titles[n] = f[:-3]          # 不含扩展名的文件名，即 wikilink 目标
            docs.append((n, f[:-3]))
        if docs:
            groups.append((g, docs))
    return by_num, titles, groups


def extract(by_num):
    """表格 → 结构化数据。与 build_docs.py 的契约保持一致"""
    t6, t13, t19 = by_num.get(6, ""), by_num.get(13, ""), by_num.get(19, "")

    modules = [{"id": cell(r, 0), "role": cell(r, 1),
                "deps": re.findall(r"\bM\d+\b", cell(r, 2))}
               for r in rows_by_id(t6, r"M\d+")]

    tasks = [{"id": cell(r, 0), "title": cell(r, 1), "module": cell(r, 2),
              "deps": re.findall(r"M\d+-T\d{1,3}", cell(r, 3)),
              "input": cell(r, 4), "output": cell(r, 5),
              "accept": cell(r, 6), "est": est_days(cell(r, 7)),
              "edges": sorted(set(re.findall(r"E-\d{1,3}", cell(r, 6))))}
             for r in rows_by_id(t19, r"M\d+-T\d{1,3}")]

    edges = [{"id": cell(r, 0), "scene": cell(r, 1), "trigger": cell(r, 2),
              "expect": cell(r, 3), "module": cell(r, 4)}
             for r in rows_by_id(t13, r"E-\d{1,3}")]

    return modules, tasks, edges


def accept_lines(s):
    """「1) … 2) …」挤在一格，拆回逐条。
    编号只认行首或空白之后的，否则「（E-04）」里的「4）」会被当成条目编号"""
    t = re.sub(r"<br\s*/?>", "\n", s or "", flags=re.I)
    t = re.sub(r"(^|[\s;；])\s*([1-9][)）、])", r"\1\n\2", t)
    parts = [x.strip() for x in re.split(r"[\n;；]", t)]
    parts = [x for x in parts if len(x) > 2]
    return parts or [(s or "").strip() or "（文档里没写验收标准）"]


def layers(items, deps_of):
    """按依赖算层级；有环就地截断，不死循环"""
    ids = [x["id"] for x in items]
    lv = {}

    def walk(i, stack):
        if i in lv:
            return lv[i]
        if i in stack:
            return 0
        m = 0
        for p in deps_of(i):
            if p in ids:
                m = max(m, walk(p, stack + [i]) + 1)
        lv[i] = m
        return m

    for i in ids:
        walk(i, [])
    return lv


# ---------- 受保护区块 ----------

def protected_blocks(text, source):
    matches = list(BLOCK_RE.finditer(text))
    names = [m.group(1) for m in matches]
    begins = re.findall(r"<!--\s*([a-z][a-z0-9_-]*):begin\s*-->", text)
    ends = re.findall(r"<!--\s*([a-z][a-z0-9_-]*):end\s*-->", text)
    if len(names) != len(set(names)) or sorted(names) != sorted(begins) or sorted(names) != sorted(ends):
        raise ValueError('PROTECTED_BLOCK_INVALID: ' + str(source))
    return {m.group(1): m.group(2) for m in matches}


def harvest(path):
    return protected_blocks(read(path), path) if os.path.exists(path) else {}


def keep(kept, name, placeholder):
    body = kept[name] if name in kept else "\n" + placeholder + "\n"
    return "<!-- %s:begin -->%s<!-- %s:end -->" % (name, body, name)


def preserve_fields(body, old, kept):
    present = set(protected_blocks(body, 'generated note'))
    for name, content in kept.items():
        if name not in present:
            body += "\n" + keep({name: content}, name, '') + "\n"
    old_fm = re.match(r'^---\r?\n(.*?)\r?\n---', old, re.S)
    new_fm = re.match(r'^---\n(.*?)\n---', body, re.S)
    if old_fm and new_fm:
        new_keys = set(re.findall(r'^([A-Za-z_][\w-]*):', new_fm.group(1), re.M))
        fields = re.findall(r'^[A-Za-z_][\w-]*:[^\n]*(?:\r?\n(?![A-Za-z_][\w-]*:).*)*', old_fm.group(1), re.M)
        extras = [field for field in fields if field.split(':', 1)[0] not in new_keys and field.split(':', 1)[0] not in ('source_version', 'runtime_source_version', 'runtime_status', 'status', 'runtime_source')]
        if extras:
            body = body[:new_fm.end()-4] + '\n' + '\n'.join(extras) + body[new_fm.end()-4:]
    return body


def filled(kept, name, placeholder):
    """这个区块到底回填过没有"""
    body = kept.get(name, "")
    return bool(body.strip()) and body.strip() != placeholder.strip()


# ---------- 笔记生成 ----------

def fm(pairs):
    """YAML frontmatter。值原样写，调用方保证格式"""
    out = ["---"]
    for k, v in pairs:
        out.append("%s: %s" % (k, v))
    out.append("---")
    return "\n".join(out)


def ylist(xs):
    return "[%s]" % ", ".join(xs) if xs else "[]"


def mermaid(lines):
    return FENCE + "mermaid\n" + "\n".join(lines) + "\n" + FENCE


def module_note(m, tasks, edges, modules, titles, kept, mode="greenfield", seed=None):
    mine = [t for t in tasks if t["module"] == m["id"]]
    days = round(sum(t["est"] for t in mine), 1)
    rdeps = [x["id"] for x in modules if m["id"] in x["deps"]]
    my_edges = sorted({e for t in mine for e in t["edges"]} |
                      {e["id"] for e in edges if m["id"] in re.findall(r"\bM\d+\b", e["module"])},
                      key=lambda x: int(x.split("-")[1]))
    by_id = {e["id"]: e for e in edges}
    bf = mode == "brownfield"

    g = ["graph LR"]
    for d in m["deps"]:
        g.append("  %s[%s] --> %s[%s]" % (mid(d), d, mid(m["id"]), m["id"]))
    for d in rdeps:
        g.append("  %s[%s] --> %s[%s]" % (mid(m["id"]), m["id"], mid(d), d))
    if len(g) == 1:
        g.append("  %s[%s]" % (mid(m["id"]), m["id"]))
    g.append("  style %s stroke-width:3px" % mid(m["id"]))

    L = [fm([("type", "module"), ("id", m["id"]),
             ("depends_on", ylist(m["deps"])), ("required_by", ylist(rdeps)),
             ("task_count", len(mine)), ("est_days", num(days))]),
         "",
         "# %s　%s" % (m["id"], m["role"]),
         ""]

    # 存量项目里「代码在哪」比「有什么任务」重要，提到最前面
    if bf:
        L += ["## 代码位置", "",
              "> 要改这个模块，从这里进去。", "",
              keep(kept, "code", seed or PH_CODE_MOD_BF), ""]

    L += ["## 依赖关系",
          "",
          "- 本模块依赖：" + ("、".join("[[%s]]" % d for d in m["deps"])
                          or ("无" if bf else "无，可最先开工")),
          "- 被依赖：" + ("、".join("[[%s]]" % d for d in rdeps) or "无，没有模块等它"),
          "",
          mermaid(g),
          "",
          "## %s（%d 个 · %s 人天）" % ("待办任务" if bf else "下辖任务",
                                    len(mine), num(days)),
          ""]

    if mine:
        L += ["| 任务 | 标题 | 预估 | 覆盖边界 |", "|---|---|---|---|"]
        for t in sorted(mine, key=lambda x: x["id"]):
            L.append("| [[%s]] | %s | %s | %s |" % (
                t["id"], t["title"], (str(num(t["est"])) + "d") if t["est"] else "—",
                "、".join("[[%s]]" % e for e in t["edges"]) or "—"))
    elif bf:
        L.append("_没有待办。要改这个模块时，往 19 节加一行任务，"
                 "重跑脚本就会在这里出现任务卡。_")
    else:
        L.append("_这个模块一个任务都没有——回 19 节补上，否则它没人做。_")

    L += ["", "## 涉及的边界", ""]
    if my_edges:
        for e in my_edges:
            L.append("- [[%s]]　%s" % (e, by_id[e]["scene"] if e in by_id else ""))
    elif bf:
        L.append("_还没从代码里捞过这个模块的边界。去看它的错误分支、重试、"
                 "超时、空值兜底和并发保护，每找到一处就往 13 节记一条。_")
    else:
        L.append("_没有边界挂到这个模块。八类边界不太可能一条都不沾，回 13 节看看。_")

    if not bf:
        L += ["", "## 代码位置", "", keep(kept, "code", seed or PH_CODE)]

    L += ["", "## 备注", "",
          keep(kept, "notes", PH_NOTES_MOD_BF if bf else PH_NOTES_MOD), ""]
    return "\n".join(L)


def task_note(t, tasks, edges, modules, repo, main_branch, kept, links=None, style_links=None):
    by_edge = {e["id"]: e for e in edges}
    by_mod = {m["id"]: m for m in modules}
    unlocks = [x["id"] for x in tasks if t["id"] in x["deps"]]
    mod = by_mod.get(t["module"])

    repair_fields = []
    if t.get('repair'):
        repair_fields = [('source_batch', t['sourceBatch']), ('stable_key', t['stableKey']),
                         ('record', t['record']), ('severity', t['severity']),
                         ('jev', json.dumps(t['jev'], ensure_ascii=False))]
    L = [fm([("type", "task"), ("id", t["id"]), ("module", t["module"]),
             ("depends_on", ylist(t["deps"])), ("unlocks", ylist(unlocks)),
             ("edges", ylist(t["edges"])), ("est_days", num(t["est"])),
             ("branch", "task/" + t["id"])] + repair_fields),
         "",
         "# %s　%s" % (t["id"], t["title"]),
         "",
         "- 所属模块：[[%s]]%s" % (t["module"], "　" + mod["role"] if mod else ""),
         "- 前置依赖：" + ("、".join("[[%s]]" % d for d in t["deps"]) or "无，可直接开工"),
         "- 完成后解锁：" + ("、".join("[[%s]]" % d for d in unlocks) or "无，它不卡别人"),
         "",
         "## 输入 / 产出",
         "",
         "- **输入**：" + (t["input"] or "无"),
         "- **产出**：" + (t["output"] or "见验收标准"),
         "",
         "## 验收标准",
         "",
         "> 逐条都要满足，这是验收时的唯一依据。",
         ""]
    if t.get('repair'):
        insert = ["- 修复来源：第 %s 批；记录 `%s`；stable-key `%s`" % (t['sourceBatch'], t['record'], t['stableKey']),
                  "- 来源任务：" + "、".join('[[%s]]' % item for item in t['sourceTasks']),
                  "- 严重级：" + t['severity'], "- Jev 裁决：" + t['jev'],
                  "- 有效路径：" + "、".join('`%s`' % path for path in t['paths']), ""]
        offset = L.index('## 输入 / 产出')
        L[offset:offset] = insert
    for line in accept_lines(t["accept"]):
        L.append(re.sub(r"(E-\d{1,3})", r"[[\1]]", line))

    L += ["", "## 必须处理的边界", ""]
    if t["edges"]:
        for e in t["edges"]:
            d = by_edge.get(e)
            if d:
                L.append("- [[%s]]　%s" % (e, d["scene"]))
                L.append("    - 触发：%s" % (d["trigger"] or "—"))
                L.append("    - 期望：%s" % (d["expect"] or "—"))
            else:
                L.append("- [[%s]]　_文档里没找到这条边界的定义_" % e)
    else:
        L.append("_验收标准没挂边界编号。仍要按常识处理空输入、失败路径和重复提交。_")

    if links:
        L += ["", "## 引用的小节与邻域", ""] + links
    if style_links:
        L += ["", "## 样式与组件", ""] + style_links
    L += ["", "## 代码位置", "", keep(kept, "code", PH_CODE_TASK),
          "", "## 实施沉淀", "", keep(kept, "notes", PH_NOTES_TASK),
          "", "## 验证记录", "", keep(kept, "verification", PH_VERIFICATION),
          "",
          "---",
          "",
          "栈分支 `task/%s` @ `%s`　落地进 `%s`"
          % (t["id"], repo, main_branch), ""]
    return "\n".join(L)


def edge_note(e, tasks, kept, mode="greenfield"):
    cover = [t for t in tasks if e["id"] in t["edges"]]
    L = [fm([("type", "edge"), ("id", e["id"]), ("module", e["module"] or "-"),
             ("covered_by", ylist([t["id"] for t in cover]))]),
         "",
         "# %s　%s" % (e["id"], e["scene"]),
         "",
         "| | |",
         "|---|---|",
         "| 触发条件 | %s |" % (e["trigger"] or "—"),
         "| 期望行为 | %s |" % (e["expect"] or "—"),
         "| 归属模块 | %s |" % "、".join("[[%s]]" % owner for owner in re.findall(r"\bM\d+\b", e["module"])),
         "",
         "## 被这些任务兜底",
         ""]
    if cover:
        for t in sorted(cover, key=lambda x: x["id"]):
            L.append("- [[%s]]　%s" % (t["id"], t["title"]))
    elif mode == "brownfield":
        L.append("_没有任务引用它。存量项目里这很正常——代码可能早就处理了。_")
        L.append("**「验证记录」要写清：现在的代码到底处理了没有、在哪一行、怎么验的。**"
                 " 如果发现根本没处理，往 19 节加一条任务。")
    else:
        L.append("**没有任何任务的验收标准引用这条边界。**")
        L.append("开发时没人负责它——要么挂到某个任务上，要么在 21 节写明为什么本期不处理。")

    L += ["", "## 验证记录", "", keep(kept, "notes", PH_NOTES_EDGE), ""]
    return "\n".join(L)


def sec(titles, n):
    """指向某节的 wikilink。那一节还没写就不要生成链接——
    Obsidian 会把指向不存在笔记的链接画成幽灵节点，比缺个链接更糟"""
    t = titles.get(n)
    return "[[%s]]" % t if t else "_（第 %02d 节还没写）_" % n


def moc_note(project, modules, tasks, edges, titles, groups, mode="greenfield", seeds=None, sections=None, has_tokens=False, comp_names=None):
    days = round(sum(t["est"] for t in tasks), 1)
    covered = len({e for t in tasks for e in t["edges"]} & {e["id"] for e in edges})
    rate = round(100 * covered / len(edges)) if edges else 0
    by_mod = {m["id"]: m for m in modules}
    by_edge = {e["id"]: e for e in edges}
    bf = mode == "brownfield"
    seeds = seeds or {}

    g = ["graph LR"]
    for m in modules:
        g.append('  %s["%s %s"]' % (mid(m["id"]), m["id"], m["role"].split("：")[0][:12]))
    for m in modules:
        for d in m["deps"]:
            if d in by_mod:
                g.append("  %s --> %s" % (mid(d), mid(m["id"])))

    L = ["# %s　项目知识库" % project,
         "",
         "> 这是本项目的入口。**任何人或模型要动这个项目，从这一页开始。**",
         ""] + ([
         "_这是一个已经在跑的项目，文档是补出来的。"
         "以代码为准：文档和代码打架时，先信代码，然后把文档改对。_",
         ""] if bf else []) + [
         "## 查东西去哪",
         "",
         "| 你想知道 | 去哪 |",
         "|---|---|",
         "| 项目干什么、不干什么 | %s、%s |" % (sec(titles, 1), sec(titles, 2)),
         "| 用什么技术、否掉过什么 | %s |" % sec(titles, 5),
         "| 某个模块负责什么、代码在哪 | `图谱/模块/<模块ID>.md` |",
         "| 某个任务怎么做、做完没有 | `图谱/任务/<任务ID>.md` |",
         "| 某种异常该怎么处理 | `图谱/边界/<边界ID>.md` |",
         "| 代码怎么摆、分几层 | %s、%s |" % (sec(titles, 7), sec(titles, 8)),
         "| 接口长什么样 | %s |" % sec(titles, 10),
         "| 界面该长什么样 | %s、%s |" % (sec(titles, 11), sec(titles, 12)),
         "| 为什么这么设计 | %s |" % sec(titles, 22),
         "| 有什么风险没解决 | %s |" % sec(titles, 21),
         "",
         "## 规模",
         "",
         ("%d 个模块 · %d 条边界 · %d 个待办任务"
          % (len(modules), len(edges), len(tasks))) if bf else
         ("%d 个模块 · %d 个任务 · %s 人天 · %d 条边界（%d%% 被任务覆盖）"
          % (len(modules), len(tasks), num(days), len(edges), rate)),
         "",
         "## 模块地图",
         "",
         mermaid(g),
         ""]

    # 存量项目：一眼看到哪个模块对应哪块代码
    if seeds:
        L += ["## 代码位置速查", "", "| 模块 | 代码在哪 |", "|---|---|"]
        for m in sorted(modules, key=lambda x: x["id"]):
            first = ""
            for ln in (seeds.get(m["id"]) or "").split("\n"):
                hit = re.search(r"`([^`]+)`", ln)
                if hit:
                    first = "`%s`" % hit.group(1)
                    break
            L.append("| [[%s]] | %s |" % (m["id"], first or "_见模块笔记_"))
        L += ["", "_完整清单在各模块笔记的「代码位置」一段，那里才是可回填的。_", ""]

    L += ["## 模块", ""]
    for m in sorted(modules, key=lambda x: x["id"]):
        mine = [t for t in tasks if t["module"] == m["id"]]
        if bf and not mine:
            L.append("- [[%s]]　%s" % (m["id"], m["role"]))
            continue
        L.append("- [[%s]]　%s　· %d 任务 · %s 人天"
                 % (m["id"], m["role"], len(mine),
                    num(round(sum(t["est"] for t in mine), 1))))

    if not tasks and bf:
        L += ["", "## 待办任务", "",
              "_目前没有待办。要动这个项目时，往 %s 加一行，重跑 `build_vault.py` "
              "就会生成任务卡，接上和全新项目一样的派活与回填流程。_" % sec(titles, 19), ""]

    originals = [task for task in tasks if not task.get('repair')]
    repairs = [task for task in tasks if task.get('repair')]
    lv = layers(originals, lambda i: next((t["deps"] for t in originals if t["id"] == i), []))
    buckets = {}
    for t in originals:
        buckets.setdefault(lv[t["id"]], []).append(t)

    if tasks:
        L += ["", "## %s（按开工批次）" % ("待办任务" if bf else "任务"), "",
              "依赖层用于查看任务关系；实际开工按自身前置、有效路径冲突及最新收口记录核验。", ""]
    for k in sorted(buckets):
        g2 = sorted(buckets[k], key=lambda x: x["id"])
        L.append("### 第 %d 批　%d 个 · %s 人天%s"
                 % (k + 1, len(g2), num(round(sum(t["est"] for t in g2), 1)),
                    "　（无前置依赖，执行前核验准入）" if k == 0 else ""))
        for t in g2:
            L.append("- [[%s]]　%s" % (t["id"], t["title"]))
        L.append("")

    if repairs:
        L += ["## 批次修复任务", "", "修复任务计入模块与边界关系，保留原批次成员身份。", ""]
        for repair in sorted(repairs, key=lambda item: item['id']):
            L.append('- [[%s]]　%s　· 来源第 %s 批 / %s' % (repair['id'], repair['title'], repair['sourceBatch'], repair['stableKey']))
        L.append('')
    dag = task_dag(tasks, modules)
    if dag:
        L += ["### 依赖全景", "",
              "箭头指向被阻塞的一方；同一列内的任务互不依赖。", "", mermaid(dag), ""]
    elif dag is False:
        L += ["### 依赖全景", "",
              "任务共 %d 个，画成一张图会糊。去阅读器 `index.html` 概览页看"
              "可点、可高亮关键路径的交互式依赖图。" % len(tasks), ""]

    L += ["## 边界", ""]
    if edges:
        for e in sorted(edges, key=lambda x: int(x["id"].split("-")[1])):
            cover = [t["id"] for t in tasks if e["id"] in t["edges"]]
            tail = "、".join("[[%s]]" % c for c in cover)
            if not tail:
                tail = "_见验证记录_" if bf else "**没有任务兜底**"
            L.append("- [[%s]]　%s　→ %s" % (e["id"], e["scene"], tail))
    elif bf:
        L.append("_还没从代码里捞过边界。这是存量项目补文档时最容易跳过、"
                 "也最容易出事的一步——去 13 节。_")
    else:
        L.append("_13 节没抽到边界表。_")

    if sections:
        L += ["", "## 引用的小节", ""]
        for ref, name in sorted(sections.items(), key=lambda item: item[1]):
            L.append("- [[%s]]　`%s` # %s" % (name, ref[0], ref[1]))
    if has_tokens or comp_names:
        L += ["", "## 样式与组件台账", ""]
        if has_tokens:
            L.append("- Token 与约束：[[design-tokens]]")
        for cname in comp_names or ():
            L.append("- 组件：[[%s]]" % cname)
    L += ["", "## 章节目录", ""]
    for gname, docs in groups:
        L.append("**%s**" % gname.split("-", 1)[-1])
        L.append("　".join("[[%s]]" % t for _, t in docs))
        L.append("")

    L += ["---", "",
          "_`图谱/` 下的笔记由 `build_vault.py` 从 24 节的表格派生。"
          "改这些笔记的正文没用，下次重跑会被覆盖——"
          "要改内容请改对应章节的表格，再重跑脚本。"
          "只有「代码位置」「实施沉淀」「验证记录」这几段是受保护的，重跑不动它们。_", ""]
    return "\n".join(L)


# ---------- 项目根的模型引导文件 ----------

VAULT_BEGIN, VAULT_END = "<!-- vault:begin -->", "<!-- vault:end -->"


def agents_block(project, doc_rel, modules, tasks, edges, mode="greenfield"):
    bf = mode == "brownfield"
    L = [VAULT_BEGIN,
         "## 项目知识库（需要时查）",
         "",
         "本项目的设计、任务拆分、边界处理、实现记录，全部沉淀在这里：",
         "",
         "    %s/" % doc_rel,
         "",
         "任务提示词已经带齐本任务的验收、边界、路径和邻域（模块、前置、解锁谁、供需双方、同改文件的任务），开工不需要先读总索引。"
         "需要跨模块查笔记、边界或代码位置时，再读 `%s/_MOC.md`：它是总索引，告诉你查什么去哪找。"
         % doc_rel,
         ""] + ([
         "这是一个**已经在跑的项目**，文档是补出来的。文档和代码打架时以代码为准，"
         "然后把文档改对——别反过来改代码迁就文档。",
         "",
         "规模：%d 个模块 · %d 条边界 · %d 个待办任务。"
         % (len(modules), len(edges), len(tasks))] if bf else [
         "规模：%d 个模块 · %d 个任务 · %d 条边界。"
         % (len(modules), len(tasks), len(edges))]) + [
         "",
         "### 查东西去哪",
         "",
         "| 你要找 | 路径 |",
         "|---|---|",
         "| 项目目标、明确不做什么 | `%s/00-概览/` |" % doc_rel,
         "| 技术栈与被否方案 | `%s/01-约束/05-技术栈.md` |" % doc_rel,
         "| 架构、数据模型、接口约定 | `%s/02-设计/` |" % doc_rel,
         "| 前后端目录与分层 | `%s/02-设计/07-前端架构.md`、`08-后端架构.md` |" % doc_rel,
         "| 界面风格与交互规范 | `%s/02-设计/11-UI.md`、`12-UX.md` |" % doc_rel,
         "| **某个模块负责什么、代码在哪** | `%s/图谱/模块/<模块ID>.md` |" % doc_rel,
         "| **某个任务的完整要求与实现记录** | `%s/图谱/任务/<任务ID>.md` |" % doc_rel,
         "| **某种异常情况该怎么处理** | `%s/图谱/边界/<边界ID>.md` |" % doc_rel,
         "",
         "任务 ID 形如 `M1-T1`，模块 `M1`，边界 `E-01`。三类笔记互相 `[[链接]]`，",
         "顺着链接走能从任何一个点找到相关的全部上下文。",
         "",
         "### 动代码的规矩",
         ""] + ([
         "**改之前：**",
         "",
         "- 先定位到模块。不知道改哪就看 `_MOC.md` 的「代码位置速查」。",
         "- 读那篇模块笔记的「代码位置」和「备注」——「备注」写的是哪里不能碰、"
         "为什么长成这样，比读代码省时间。",
         "- 看这个模块「涉及的边界」。改动最容易踩掉的就是某条已有的兜底。",
         "",
         "**改之后（同一次提交里做完，不留到下次）：**",
         "",
         "- 代码位置变了（挪了文件、拆了函数、加了入口），更新对应模块笔记的"
         "「代码位置」。**过期的路径比没有路径更坏。**",
         "- 做了非显而易见的取舍，写进「备注」。标准是：三个月后有人要动这块，"
         "这句话能不能拦住他踩同一个坑。",
         "- 发现新的边界情况，往 `%s/03-质量/13-边界问题与异常处理.md` 加一行，"
         "重跑 `build_vault.py`。" % doc_rel,
         "",
         "**成规模的改动**（重构、新功能、迁移）先立任务：往 "
         "`%s/04-执行/19-模块任务拆分.md` 加任务行，重跑脚本生成任务卡，再按任务卡开工。"
         "这样验收标准、覆盖的边界、最后落在哪几行，全都留得下来。" % doc_rel,
         "",
         "- 模块划分要和真实目录对得上。**目录动了，06 节的表也要跟着动**，"
         "否则笔记里每一条代码位置都会错位。"] if bf else [
         "- 一个任务一层栈分支 `task/<任务ID>`，做完提交并 `gh stack push`，**不自己合并**。",
         "  落地由审查方做：栈里只有一个开放 PR（GitHub 不为单个 PR 建栈对象）就按普通 PR `gh pr merge --merge`；"
         "两个以上才走 `gh stack merge`。任务的前置都已落地时，单 PR 是常态，不用为了凑栈去等下一个任务。",
         "- 并行开工时每个任务用自己的 git worktree（仓库旁边的同级目录，实施提示词第 0 步给命令），不在别人的检出里切分支；planning 类工作文件放仓库外。",
         "- 建分支前核对任务、仓库、实际工作树、分支、PR与官方栈绑定；新任务、恢复原任务、接入开放链三个动作互斥，按核验结果执行。",
         "- 只做当前任务范围内的事，不提前做后面的。",
         "- 验收标准和边界编号是硬指标，不是参考。每条都要能指到具体代码。",
         "- 实施方不擅改任务定义；审查方可依据原始需求和已定契约定点修正文档、任务配置及有效范围。不得降低验收标准迁就错误代码。",
         "- 源契约变化在原任务分支登记修订ID、变化字段和契约版本，运行 `maintain_docs.py begin/sync/verify` 同步并复验，沿用原PR。",
         "- 实施、审查、并行排程共用有效路径（taskPaths + task-contracts.json 的 supportPaths）；漏列的必要支持文件由审查方补齐并核对冲突，不私自无限扩大范围。",
         "- 实施方更新任务笔记的code、notes、verification区块，连同代码提交后交审；保留已有历史记录。",
         "  代码位置格式：`` `路径:行号` — 说明 ``，一行一处。",
         "  没回填不得落地——知识库烂掉，都是从没人回填开始的。"]) + [
         "",
         "_本段由 build_vault.py 生成，重跑会覆盖；这两个标记之外的内容不会动。_",
         VAULT_END]
    return "\n".join(L)


def upsert_block(path, block, header):
    """把 vault 段插进去或就地更新，不碰文件里别的内容"""
    if os.path.exists(path):
        old = read(path)
        if VAULT_BEGIN in old and VAULT_END in old:
            new = re.sub(re.escape(VAULT_BEGIN) + r".*?" + re.escape(VAULT_END),
                         lambda _: block, old, flags=re.S)
            return new, "更新"
        return old.rstrip() + "\n\n" + block + "\n", "追加"
    return header + "\n\n" + block + "\n", "新建"


# ---------- 校验 ----------

def source_issues(modules, tasks, edges, mode):
    issues = []
    ids = {'module': {m['id'] for m in modules}, 'task': {t['id'] for t in tasks}, 'edge': {e['id'] for e in edges}}
    def issue(subject, missing, source):
        issues.append({'code': 'REFERENCE_ERROR', 'subjectId': subject, 'missing': missing, 'source': source})
    if not modules:
        issue('modules', 'nonempty module table', '06')
    if not tasks and mode == 'greenfield':
        issue('tasks', 'nonempty task table', '19')
    for kind, rows in (('module', modules), ('task', tasks), ('edge', edges)):
        seen = set()
        for row in rows:
            if row['id'] in seen:
                issue(row['id'], 'unique ' + kind + ' ID', kind + ' table')
            seen.add(row['id'])
    for m in modules:
        if not m['role'].strip() or re.match(r'^\s*TODO', m['role']):
            issue(m['id'], 'completed module responsibility', '06#' + m['id'])
        for dep in m['deps']:
            if dep not in ids['module']:
                issue(m['id'], dep, '06#' + m['id'] + '.dependencies')
    for t in tasks:
        if t['module'] not in ids['module']:
            issue(t['id'], t['module'], '19#' + t['id'] + '.module')
        for dep in t['deps']:
            if dep not in ids['task']:
                issue(t['id'], dep, '19#' + t['id'] + '.dependencies')
        for edge in t['edges']:
            if edge not in ids['edge']:
                issue(t['id'], edge, '19#' + t['id'] + '.acceptance')
    for e in edges:
        owners = re.findall(r'\bM\d+\b', e['module'])
        if not owners:
            issue(e['id'], 'declared module owner', '13#' + e['id'] + '.module')
        for owner in owners:
            if owner not in ids['module']:
                issue(e['id'], owner, '13#' + e['id'] + '.module')
        if mode == 'greenfield' and not any(e['id'] in t['edges'] for t in tasks):
            issue(e['id'], 'task acceptance owner', '13#' + e['id'])
    for label, rows in (('module', modules), ('task', tasks)):
        by_id = {row['id']: row for row in rows}
        visited, active = set(), set()
        def visit(key):
            if key in active:
                issue(key, 'acyclic dependencies', label + ' table')
                return
            if key in visited or key not in by_id:
                return
            active.add(key)
            for dep in by_id[key]['deps']:
                visit(dep)
            active.remove(key)
            visited.add(key)
        for key in by_id:
            visit(key)
    return issues


def source_version(body):
    body = body.replace('\r\n', '\n').replace('\r', '\n')
    text = re.sub(r'^source_version: [^\n]*\n', '', body, flags=re.M)
    text = re.sub(r'<!-- vault-source:[0-9a-f]+ -->\n', '', text)
    text = BLOCK_RE.sub(lambda m: '<!-- ' + m.group(1) + ':protected -->', text)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def stamp(body):
    version = source_version(body)
    if body.startswith('---\n'):
        return body.replace('---\n', '---\nsource_version: ' + version + '\n', 1)
    return '<!-- vault-source:' + version + ' -->\n' + body


def generated_prose(body):
    """Note text without protected blocks, fenced code and inline code.

    Hand-written backfill and code samples legitimately contain double brackets
    (shell tests, nested arrays, TOML tables); only generated links are checked.
    """
    body = BLOCK_RE.sub('', body.replace('\r\n', '\n'))
    body = re.sub(r'^(`{3,}|~{3,})[^\n]*\n.*?^\1[^\n]*$', '', body, flags=re.S | re.M)
    return re.sub(r'`[^`\n]*`', '', body)


def orphan_notes(doc, modules, tasks, edges, sections=None, styles=None, comps=None):
    """Notes whose ID is no longer in the source tables, e.g. after a task was renamed, removed or split."""
    task_ids = {t['id'] for t in tasks}
    if (doc / '04-执行' / '遗留issue-20261024.md').is_file():
        from packjoyu_ledger import load_issue_ledger
        task_ids.update(task['id'] for task in load_issue_ledger(doc))
    live = ((DIR_MOD, {m['id'] for m in modules}), (DIR_TASK, task_ids), (DIR_EDGE, {e['id'] for e in edges}))
    if sections is not None:
        live += ((DIR_SECTION, set(sections)),)
    if styles is not None:
        live += ((DIR_STYLE, set(styles)),)
    if comps is not None:
        live += ((DIR_COMP, set(comps)),)
    return sorted(path for folder, ids in live for path in (doc / folder).glob('*.md') if path.stem not in ids)


def archive_orphans(doc, data, orphans):
    """Move orphan notes, bytes unchanged, to 图谱/归档/<kind>/ so their protected blocks stay readable."""
    payload = {}
    for path in orphans:
        target = doc / '图谱/归档' / path.parent.name / path.name
        content = path.read_bytes()
        if target.exists() and target.read_bytes() != content:
            raise ValueError('ARCHIVE_TARGET_OCCUPIED: ' + str(target))
        payload[target] = content
    if payload:
        transaction = 'vault-archive-' + data.digest({str(path): data.digest(content) for path, content in payload.items()})[:24]
        data.atomic_publish(doc, transaction, payload, allowed_roots=[doc], projection=True)
        for path in orphans:
            path.unlink()
    return [path.relative_to(doc).as_posix() for path in orphans]


def artifact_issues(plan, doc, modules, tasks, mode, read_content, include_backfill=True, selected=None):
    issues = []
    for path, expected in plan.items():
        if path.suffix != '.md' or path.parent == doc.parent:
            continue
        actual = read_content(path)
        if actual is None:
            issues.append({'code': 'NOT_GENERATED', 'subjectId': path.stem, 'missing': str(path), 'source': str(doc)})
            continue
        if path.name in ('AGENTS.md', 'CLAUDE.md'):
            continue
        expected_version = source_version(expected)
        version = re.search(r'^source_version: ([0-9a-f]+)$|<!-- vault-source:([0-9a-f]+) -->', actual.replace('\r\n', '\n'), re.M)
        if not version or (version.group(1) or version.group(2)) != expected_version or source_version(actual) != expected_version:
            issues.append({'code': 'VERSION_MISMATCH', 'subjectId': path.stem, 'missing': expected_version, 'source': str(path)})
        required = set(protected_blocks(expected, path))
        existing = protected_blocks(actual, path)
        for name in required - set(existing):
            issues.append({'code': 'BLOCK_MISSING', 'subjectId': path.stem, 'missing': name, 'source': str(path)})
        known = {p.stem for p in plan if p.suffix == '.md'}
        known.update(p.stem for p in doc.glob('*/*.md') if not p.parent.name.startswith('_'))
        for ref in re.findall(r'\[\[([^]|#]+)', generated_prose(actual)):
            if ref not in known:
                issues.append({'code': 'REFERENCE_ERROR', 'subjectId': path.stem, 'missing': ref, 'source': str(path)})
    if include_backfill:
        required = [(doc / DIR_TASK / (t['id'] + '.md'), {'code': PH_CODE_TASK, 'notes': PH_NOTES_TASK, 'verification': PH_VERIFICATION}) for t in tasks if selected is None or t['id'] in selected]
        if mode == 'brownfield':
            required += [(doc / DIR_MOD / (m['id'] + '.md'), {'code': PH_CODE_MOD_BF}) for m in modules]
        placeholders = {PH_CODE, PH_CODE_TASK, PH_CODE_MOD_BF, PH_NOTES_MOD, PH_NOTES_MOD_BF, PH_NOTES_TASK, PH_NOTES_EDGE, PH_VERIFICATION}
        for path, fields in required:
            text = read_content(path)
            if text is None:
                continue
            blocks = protected_blocks(text, path)
            for name in fields:
                if not blocks.get(name, '').strip() or blocks[name].strip() in placeholders:
                    issues.append({'code': 'NOT_BACKFILLED', 'subjectId': path.stem, 'missing': name, 'source': str(path)})
    return issues


SECTION_UNSAFE = set('/:*?"<>|#^[]' + chr(92))


def load_contracts(doc, folder):
    """Per task, what its contract adds to the task table: the section blocks it cites, what it provides and requires, and
    its paths. A vault built without unattended-run's task contracts has none of this and is generated as before."""
    if not (doc / '_run/task-contracts.json').is_file() or not (folder / 'maintain_docs.py').is_file():
        return {}
    try:
        import importlib
        if str(folder) not in sys.path:
            sys.path.insert(0, str(folder))
        contracts = importlib.import_module('maintain_docs').state(doc)[1]['contracts']
    except (ImportError, OSError, ValueError, KeyError, TypeError):
        return {}
    found = {}
    for task, contract in contracts.items():
        context = contract.get('context') or {}
        definition = context.get('definition') or {}
        needs = [{'task': need} if isinstance(need, str) else dict(need) for need in definition.get('requires') or [] if isinstance(need, (str, dict))]
        found[task] = {'refs': [(ref['path'], ref['block']) for ref in context.get('sectionRefs') or []],
                       'provides': list(definition.get('provides') or []), 'requires': needs, 'paths': list(context.get('effectivePaths') or [])}
    return found


def section_names(contracts):
    """{(path, heading): note name} for every section block a task cites: S<section number>-<heading>, safe as a file name."""
    names, taken = {}, set()
    for ref in sorted({ref for item in contracts.values() for ref in item['refs']}):
        number = re.match(r'[0-9]+', Path(ref[0]).name)
        heading = re.sub('-+', '-', ''.join('-' if ch in SECTION_UNSAFE or ch.isspace() else ch for ch in ref[1])).strip('-')[:60]
        name = 'S%s-%s' % (number.group(0) if number else '00', heading or 'section')
        if name in taken:
            name += '-' + hashlib.sha256('#'.join(ref).encode('utf-8')).hexdigest()[:4]
        taken.add(name)
        names[ref] = name
    return names


def section_note(name, path, block, cited_by):
    return "\n".join([fm([("type", "section"), ("id", name), ("path", path), ("block", json.dumps(block, ensure_ascii=False)),
                          ("cited_by", ylist(cited_by))]),
                      "", "# %s" % block, "",
                      "- 来源：`%s` 的小节「%s」" % (path, block),
                      "- 引用它的任务：" + ("、".join("[[%s]]" % task for task in cited_by) or "无"),
                      "",
                      "正文不复制到这里。`read_context.py <文档根> --task <任务ID>` 按任务契约读出它引用的全部小节。", ""])


def shared_path(mine, theirs):
    """The first path of one task that lies under a path of the other, or the other way round: the rule the console uses."""
    def under(path, whole):
        return path == whole or path.startswith(whole if whole.endswith('/') else whole + '/')
    for path in mine:
        for other in theirs:
            if under(path, other) or under(other, path):
                return path
    return None


def task_links(task, tasks, contracts, names):
    """Lines of a task note that come from its contract: the sub-sections it cites, who consumes what it provides, who
    provides what it requires, and which tasks change the same files. Empty when the project has no task contracts."""
    own = contracts.get(task['id'])
    if not own:
        return []
    lines = ['- 引用小节：[[%s]]　`%s` # %s' % (names[ref], ref[0], ref[1]) for ref in own['refs'] if ref in names]
    for capability in own['provides']:
        users = [other['id'] for other in tasks if other['id'] != task['id'] and any(
            need.get('capability') == capability and need.get('task') in (None, task['id'])
            for need in (contracts.get(other['id']) or {}).get('requires', []))]
        if users:
            lines.append('- 供给 %s → %s' % (capability, '、'.join('[[%s]]' % user for user in users)))
    known = {other['id'] for other in tasks}
    for need in own['requires']:
        if need.get('capability') and need.get('task') in known:
            lines.append('- 需求 %s ← [[%s]]' % (need['capability'], need['task']))
    rivals = []
    for other in tasks:
        if other['id'] != task['id'] and not other.get('repair'):
            shared = shared_path(own['paths'], (contracts.get(other['id']) or {}).get('paths', []))
            if shared:
                rivals.append('[[%s]]（`%s`）' % (other['id'], shared))
    if rivals:
        lines.append('- 同改文件：' + '、'.join(rivals))
    return lines


def load_style_ledger(doc):
    """Load _run/style-ledger.json when present; returns empty dict if absent."""
    p = doc / '_run/style-ledger.json'
    if not p.is_file():
        return {}
    data = json.loads(read(str(p)))
    if not isinstance(data, dict):
        raise ValueError('STYLE_LEDGER_INVALID: ' + str(p))
    return data


def safe_component_stem(name):
    cleaned = re.sub('-+', '-', ''.join('-' if ch in SECTION_UNSAFE or ch.isspace() else ch for ch in str(name or ''))).strip('-')[:60]
    return cleaned or 'component'


def component_entries(ledger):
    entries, seen = [], set()
    for comp in (ledger.get('components') or []):
        if not isinstance(comp, dict) or not comp.get('name'):
            continue
        stem = safe_component_stem(comp['name'])
        if stem in seen:
            stem += '-' + hashlib.sha256(str(comp.get('path') or comp['name']).encode('utf-8')).hexdigest()[:4]
        seen.add(stem)
        entries.append((comp, stem))
    return entries


def style_ledger_has_tokens(ledger):
    return bool(ledger.get('tokens') or ledger.get('forbidden') or ledger.get('waivers') or ledger.get('foundationTask'))


def style_tokens_note(ledger, known_tasks):
    base = ledger.get('foundationTask')
    base_link = ('[[%s]]' % base) if base in known_tasks else ('`%s`' % base if base else '未指定')
    tokens = ledger.get('tokens') or []
    forbidden = ledger.get('forbidden') or []
    waivers = ledger.get('waivers') or []
    L = [fm([('type', 'style-ledger'), ('id', 'design-tokens'), ('foundation_task', base or '')]),
         '', '# 设计 Token 与样式台账', '',
         '- 设计基座任务：%s' % base_link,
         '']
    if tokens:
        L += ['## Token 定义', '', '| 名称 | 取值 | 类别 | 代码位置 |', '|---|---|---|---|']
        for tok in tokens:
            L.append('| `%s` | `%s` | %s | `%s` |' % (
                tok.get('name', ''), tok.get('value', ''), tok.get('category', ''), tok.get('source', '')))
        L.append('')
    if forbidden:
        L += ['## 禁用写法', ''] + ['- ' + str(item) for item in forbidden] + ['']
    if waivers:
        L += ['## 已登记样式豁免', '', '| 规则 | 取值 | 页面 | 理由 |', '|---|---|---|---|']
        for w in waivers:
            L.append('| `%s` | `%s` | `%s` | %s |' % (w.get('rule', ''), w.get('value', ''), w.get('page', '*'), w.get('reason', '')))
        L.append('')
    return '\n'.join(L)


def component_note(stem, comp, known_tasks):
    owner = comp.get('owner') or ''
    owner_ref = ('[[%s]]' % owner) if owner in known_tasks else ('`%s`' % owner if owner else '未指定')
    used_by = [u for u in (comp.get('usedBy') or []) if u]
    used_refs = [('[[%s]]' % u) if u in known_tasks else ('`%s`' % u) for u in used_by]
    states = [str(s) for s in (comp.get('states') or []) if s]
    L = [fm([('type', 'component'), ('id', stem), ('name', comp.get('name', stem)),
             ('path', comp.get('path', '')), ('owner', owner), ('used_by', ylist(used_by))]),
         '', '# 组件：%s' % comp.get('name', stem), '',
         '- 代码位置：`%s`' % (comp.get('path') or '待登记'),
         '- 产出任务：%s' % owner_ref,
         '- 覆盖状态：%s' % ('、'.join(states) if states else '默认'),
         '- 复用任务：%s' % ('、'.join(used_refs) if used_refs else '暂无'),
         '']
    return '\n'.join(L)


def task_style_links(task_id, ledger, comp_stems, has_tokens):
    if not ledger:
        return []
    lines = []
    if has_tokens and ledger.get('foundationTask') == task_id:
        lines.append('- 负责样式基座：[[design-tokens]]')
    elif has_tokens:
        lines.append('- 样式基准：[[design-tokens]]')
    for comp, stem in comp_stems:
        if comp.get('owner') == task_id:
            lines.append('- 产出组件：[[%s]]（`%s`）' % (stem, comp.get('path', '')))
        if task_id in (comp.get('usedBy') or []):
            lines.append('- 复用组件：[[%s]]（`%s`）' % (stem, comp.get('path', '')))
    return lines if (ledger.get('foundationTask') == task_id or any(
        comp.get('owner') == task_id or task_id in (comp.get('usedBy') or []) for comp, _ in comp_stems)) else []


def load_code_graph(doc):
    p = doc / '_run/code_graph.json'
    if not p.is_file():
        return {}
    data = json.loads(read(str(p)))
    return data if isinstance(data, dict) else {}


def code_links_for_paths(paths, code_graph):
    if not paths or not (code_graph or {}).get('files'):
        return []
    import scan_repo
    nb = scan_repo.code_neighbourhood(code_graph, paths)
    lines = []
    if nb['imports']:
        lines.append('- 代码邻域（导入）：' + '、'.join('`%s`' % p for p in nb['imports']))
    if nb['importedBy']:
        lines.append('- 代码邻域（被导入）：' + '、'.join('`%s`' % p for p in nb['importedBy']))
    return lines


def workflow_tools(doc):
    """Installed projects use their pinned runtime; source skills use the sibling source."""
    here = Path(__file__).resolve().parent
    folder = doc / '_run' if here.name == '_run' else here.parents[1] / 'unattended-run' / 'scripts'
    path = folder / 'workflow_data.py'
    if not path.is_file():
        raise ValueError('WORKFLOW_RUNTIME_MISSING: ' + str(path))
    sys.path.insert(0, str(folder))
    spec = importlib.util.spec_from_file_location('workflow_data', path)
    data = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(data)
    sys.modules['workflow_data'] = data
    return data, folder


def include_repair_tasks(doc, folder, modules, tasks, edges):
    records_dir = doc / '_run/batch-records'
    if not records_dir.is_dir() or not any(records_dir.glob('*.json')):
        return tasks
    helper = folder / 'build_docs.py'
    if not helper.is_file():
        raise ValueError('REPAIR_RUNTIME_MISSING: ' + str(helper))
    spec = importlib.util.spec_from_file_location('vault_repair_reader', helper)
    reader = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(reader)
    except (ImportError, OSError) as exc:
        raise ValueError('REPAIR_RUNTIME_INVALID: ' + str(exc)) from exc
    records = reader.read_batch_records(doc)
    data = {'modules': modules, 'tasks': list(tasks), 'edges': edges}
    repairs, _ = reader.inject_repair_tasks(data, records)
    details = {repair['id']: repair for repair in repairs}
    for task in data['tasks']:
        if task.get('repair'):
            task['paths'] = list(details[task['id']]['paths'])
    return data['tasks']


def load_runtime(doc, folder, tasks):
    path = folder / 'workflow_state.py'
    if not path.is_file():
        raise ValueError('WORKFLOW_RUNTIME_MISSING: ' + str(path))
    spec = importlib.util.spec_from_file_location('vault_workflow_state', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.read_runtime(doc, [t['id'] for t in tasks])


def prepare_plan(doc, root, modules, tasks, edges, titles, groups, mode, runtime, config, contracts=None, style_ledger=None, code_graph=None):
    cm = doc / '_run/code_map.json'
    seeds = json.loads(read(cm)) if cm.exists() else {}
    if not isinstance(seeds, dict) or any(not isinstance(v, (str, list)) for v in seeds.values()):
        raise ValueError('CODE_MAP_INVALID: ' + str(cm))
    seeds = {key: '\n'.join(value) if isinstance(value, list) else value for key, value in seeds.items()}
    presentation = doc / '_run/presentation.json'
    handoff = (json.loads(read(presentation)).get('handoff') or {}) if presentation.exists() else {}
    repo, branch = handoff.get('repo') or root.name, handoff.get('mainBranch') or 'main'
    plan, codes = {}, {}
    def add_note(path, body, old, kept):
        plan[path] = stamp(preserve_fields(body, old, kept))
    for m in modules:
        path = doc / DIR_MOD / (m['id'] + '.md')
        old = read(path) if path.exists() else ''
        kept = protected_blocks(old, path)
        placeholder = PH_CODE_MOD_BF if mode == 'brownfield' else PH_CODE
        seed = seeds.get(m['id'])
        # Seeds initialize only an absent or unchanged placeholder block.
        if seed and kept.get('code', '').strip() in ('', PH_CODE, PH_CODE_MOD_BF):
            kept['code'] = '\n' + seed + '\n'
        body = module_note(m, tasks, edges, modules, titles, kept, mode, seed)
        add_note(path, body, old, kept)
        codes[m['id']] = protected_blocks(plan[path], path).get('code', '')
    contracts = contracts or {}
    names = section_names(contracts)
    for ref, name in sorted(names.items(), key=lambda item: item[1]):
        cited = [t['id'] for t in tasks if ref in (contracts.get(t['id']) or {}).get('refs', [])]
        plan[doc / DIR_SECTION / (name + '.md')] = stamp(section_note(name, ref[0], ref[1], cited))
    style_ledger = style_ledger or {}
    known_tasks = {t['id'] for t in tasks}
    has_tokens = style_ledger_has_tokens(style_ledger)
    if has_tokens:
        plan[doc / DIR_STYLE / 'design-tokens.md'] = stamp(style_tokens_note(style_ledger, known_tasks))
    comp_stems = component_entries(style_ledger)
    for comp, stem in comp_stems:
        plan[doc / DIR_COMP / (stem + '.md')] = stamp(component_note(stem, comp, known_tasks))
    for t in tasks:
        path = doc / DIR_TASK / (t['id'] + '.md')
        old = read(path) if path.exists() else ''
        kept = protected_blocks(old, path)
        links = task_links(t, tasks, contracts, names)
        t_paths = (contracts.get(t['id']) or {}).get('paths') or t.get('paths') or []
        links = links + code_links_for_paths(t_paths, code_graph)
        s_links = task_style_links(t['id'], style_ledger, comp_stems, has_tokens)
        body = task_note(t, tasks, edges, modules, repo, branch, kept, links, s_links)
        # A note is committed, and what a checkout sees of GitHub is not: the state of a task is read from the runtime snapshot,
        # the console and `status`. A note that carried it would be rewritten by every build in every checkout.
        add_note(path, body, old, kept)
    for e in edges:
        path = doc / DIR_EDGE / (e['id'] + '.md')
        old = read(path) if path.exists() else ''
        kept = protected_blocks(old, path)
        add_note(path, edge_note(e, tasks, kept, mode), old, kept)
    project = doc.name.replace('-开发文档', '')
    plan[doc / '_MOC.md'] = stamp(moc_note(project, modules, tasks, edges, titles, groups, mode, codes, names, has_tokens, [s for _, s in comp_stems]))
    ob = doc / '.obsidian/app.json'
    if not ob.exists():
        plan[ob] = json.dumps({'userIgnoreFilters': ['_run/'], 'attachmentFolderPath': './'}, ensure_ascii=False, indent=2) + '\n'
    block = agents_block(project, os.path.relpath(doc, root).replace('\\', '/'), modules, tasks, edges, mode)
    for name in ('AGENTS.md', 'CLAUDE.md'):
        if in_tracked_task_worktree(root, name):
            continue
        plan[root / name] = upsert_block(str(root / name), block, '# ' + project)[0]
    if config is not None:
        plan[doc / '_run/project-config.json'] = json.dumps(config, ensure_ascii=False, indent=2) + '\n'
    return plan


def in_tracked_task_worktree(root, name):
    """True for a tracked `name` in a linked git worktree on a `task/*` branch.

    A task worktree carries the base branch's AGENTS.md and CLAUDE.md. Rewriting their generated block there (the task count
    changed on the base branch since the worktree was cut) dirties the tree and drags the head of an already-reviewed task.
    The main checkout and the wrap-up worktrees are not task worktrees and keep regenerating them.
    """
    def git(*args):
        try:
            return subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None
    git_dir, common_dir = git('rev-parse', '--git-dir'), git('rev-parse', '--git-common-dir')
    if not git_dir or not common_dir or git_dir.returncode or common_dir.returncode:
        return False
    if (Path(root) / git_dir.stdout.strip()).resolve() == (Path(root) / common_dir.stdout.strip()).resolve():
        return False
    branch = git('symbolic-ref', '--short', '-q', 'HEAD')
    if not branch or branch.returncode or not branch.stdout.strip().startswith('task/'):
        return False
    tracked = git('ls-files', '--error-unmatch', '--', name)
    return bool(tracked) and tracked.returncode == 0


def emit_issues(issues):
    for issue in issues:
        print(json.dumps(dict(status='blocked', retry='correct source or backfill; rerun build_vault.py', **issue), ensure_ascii=False))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('docs')
    parser.add_argument('--root')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--artifacts-only', action='store_true', help='check generated structure without requiring future implementation backfill')
    parser.add_argument('--check-source', action='store_true', help='validate source relationships before first generation')
    parser.add_argument('--mode', choices=('greenfield', 'brownfield'))
    parser.add_argument('--tasks', help='validate selected IDs; only changed projections are written')
    parser.add_argument('--archive-orphans', action='store_true',
                        help='move notes whose ID left the source tables to 图谱/归档/ and stop')
    args = parser.parse_args(argv)
    doc = Path(args.docs).resolve()
    try:
        if not doc.is_dir():
            raise ValueError('DOCS_ROOT_MISSING: ' + str(doc))
        data, folder = workflow_tools(doc)
        config_path = doc / '_run/project-config.json'
        config = None
        if config_path.exists():
            roots = data.resolve_roots(doc)
            root = Path(roots['projectRoot'])
            if args.root and Path(args.root).resolve() != root:
                raise ValueError('PROJECT_ROOT_MISMATCH: --root and project-config.json')
        elif args.root:
            root = Path(args.root).resolve()
            if not root.is_dir():
                raise ValueError('PROJECT_ROOT_MISSING: ' + str(root))
            config = data.project_config(root, doc)
        else:
            raise ValueError('PROJECT_CONFIG_MISSING: use --root for initialization')
        by_num, titles, groups = collect(str(doc))
        modules, tasks, edges = extract(by_num)
        tasks = include_repair_tasks(doc, folder, modules, tasks, edges)
        vault_config = doc / '_run/vault-config.json'
        saved_mode = json.loads(read(str(vault_config))).get('mode') if vault_config.is_file() else None
        if saved_mode not in (None, 'greenfield', 'brownfield'):
            raise ValueError('VAULT_CONFIG_INVALID: ' + str(vault_config))
        # The first run decides the mode and records it; a task table added later does not turn
        # an existing-repository vault into a greenfield one. --mode switches it explicitly.
        mode = args.mode or saved_mode or ('greenfield' if tasks else 'brownfield')
        issues = source_issues(modules, tasks, edges, mode)
        if args.tasks:
            unknown = set(args.tasks.split(',')) - {t['id'] for t in tasks}
            if unknown:
                issues.append({'code': 'REFERENCE_ERROR', 'subjectId': '--tasks', 'missing': sorted(unknown), 'source': 'CLI'})
        if issues:
            emit_issues(issues)
            return 1
        contracts = load_contracts(doc, folder)
        style_ledger = load_style_ledger(doc)
        code_graph = load_code_graph(doc)
        sections = set(section_names(contracts).values()) if contracts else None
        has_tokens = style_ledger_has_tokens(style_ledger)
        live_styles = {'design-tokens'} if has_tokens else (set() if style_ledger else None)
        live_comps = {stem for _, stem in component_entries(style_ledger)} if style_ledger else None
        if args.archive_orphans:
            archived = archive_orphans(doc, data, orphan_notes(doc, modules, tasks, edges, sections, live_styles, live_comps))
            print(json.dumps({'status': 'pass', 'scope': 'archive-orphans', 'archived': archived}, ensure_ascii=False))
            return 0
        if args.check_source:
            print(json.dumps({'status': 'pass', 'scope': 'source', 'modules': len(modules), 'tasks': len(tasks), 'edges': len(edges)}))
            return 0
        runtime = load_runtime(doc, folder, tasks) if config_path.exists() else {'status': 'blocked', 'tasks': {}, 'sourceVersion': None}
        plan = prepare_plan(doc, root, modules, tasks, edges, titles, groups, mode, runtime, config, contracts, style_ledger, code_graph)
        plan[vault_config] = json.dumps({'schemaVersion': 2, 'mode': mode}, ensure_ascii=False, indent=2) + '\n'
        orphans = orphan_notes(doc, modules, tasks, edges, sections, live_styles, live_comps)
        def disk(path):
            return read(path) if path.is_file() else None
        if args.check:
            issues = artifact_issues(plan, doc, modules, tasks, mode, disk, include_backfill=not args.artifacts_only,
                                     selected=set(args.tasks.split(',')) if args.tasks else None)
            if config is not None:
                issues.append({'code': 'NOT_GENERATED', 'subjectId': 'project-config', 'missing': str(config_path), 'source': '--root'})
            emit_issues(issues)
            if not issues:
                print(json.dumps({'status': 'pass', 'scope': 'artifacts', 'orphans': [path.stem for path in orphans]}, ensure_ascii=False))
            return 1 if issues else 0
        publication = dict(plan)
        if args.tasks:
            selected = set(args.tasks.split(','))
            for task in tasks:
                path = doc / DIR_TASK / (task['id'] + '.md')
                if task['id'] not in selected:
                    publication[path] = disk(path)
        issues = artifact_issues(plan, doc, modules, tasks, mode, lambda path: publication.get(path), include_backfill=False)
        if issues:
            emit_issues(issues)
            return 1
        payload = {path: body.encode('utf-8') for path, body in publication.items()}
        observed = {str(path): data.digest(path.read_bytes()) if path.is_file() else None for path in payload}
        target = {str(path): data.digest(body) for path, body in payload.items()}
        transaction = 'vault-' + data.digest({'before': observed, 'after': target})[:24]
        if observed != target:
            data.atomic_publish(doc, transaction, payload, allowed_roots=[doc, root], projection=True)
        issues = artifact_issues(plan, doc, modules, tasks, mode, disk, include_backfill=False)
        if issues:
            emit_issues(issues)
            return 1
        print(json.dumps({'status': 'pass', 'scope': 'generated-artifacts', 'transactionId': transaction,
                          'modules': len(modules), 'tasks': len(tasks), 'edges': len(edges), 'runtimeStatus': runtime['status'],
                          'mode': mode, 'orphans': [path.stem for path in orphans]}, ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        diagnostic = getattr(exc, 'diagnostic', None)
        if diagnostic:
            print(json.dumps(diagnostic, ensure_ascii=False))
        else:
            emit_issues([{'code': 'VAULT_INPUT_INVALID', 'subjectId': doc.name, 'missing': str(exc), 'source': str(doc)}])
        return 2


if __name__ == '__main__':
    sys.exit(main())
