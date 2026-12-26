#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""开发文档审查器（机械校验层）

用法:
    python review.py <文档目录>        # 多文件模式（推荐）
    python review.py <文档.md>         # 单文件模式（兼容旧格式）
    python review.py <路径> --json     # 机器可读，供 build_docs.py 读取审查状态

退出码:
    0  无阻断项
    1  有阻断项（BLOCK）
    2  用法/读取错误

多文件模式下，每个 `NN-名称.md` 文件算一节，编号取文件名前缀。
只做客观可判定的检查。语义质量由审查员子代理负责，两者配合使用。
"""

import json
import os
import re
import sys

from handoff_contract import (analyze, parse_tables, read_json, source_version, section_catalog,
                              REQUIRED_SECTIONS, SECTION_GROUP, title_matches, source_entry_registry,
                              entry_declaration_blocks)
from collections import defaultdict

# ---------- 约定 ----------

# 各节的语义锚点：编号 → 边界表所在节 / 任务表所在节 等
SEC_EDGES, SEC_TASKS, SEC_ARCH = 13, 19, 6
SEC_STACK, SEC_PERF, SEC_RISK, SEC_DEC = 5, 15, 21, 22
SEC_FE_ARCH, SEC_BE_ARCH, SEC_API = 7, 8, 10
SEC_UI = 11
SEC_TEST, SEC_OPS = 17, 18

# build_vault.py 的派生物。它们不是源文件，不参与本脚本的任何检查
DERIVED_DIRS = {"图谱"}
DERIVED_FILES = {"_moc.md"}

VALID_ESTIMATES = {0.5, 1.0, 1.5, 2.0}

VAGUE_WORDS = [
    "良好", "合理", "流畅", "友好", "美观", "尽量", "适当", "优化",
    "稳定", "快速", "方便", "完善", "健壮", "清晰", "正常工作", "体验好",
]

# 关键词只定位语义复核候选，阻断由可定位的契约或生产行为缺陷决定。
STUB_WORDS = ["占位", "桩", "待接入", "后续任务接", "后续接入", "TODO"]

# X22定位入口声明待核项；实际验证服从menu/deepLink/embedded类型。
PAGE_OUTPUT_RE = re.compile(r"pages?/|-page\.|页面装配|路由装配|挂进装配件")

BANNED_TITLE_PATTERNS = [
    (r"^实现\S{0,12}模块$", "「实现X模块」是模块不是任务"),
    (r"^\S{0,12}模块$", "光写模块名不是任务"),
    (r"^完成(后端|前端|开发|整体)", "「完成后端/前端」粒度过粗"),
    (r"^(后端|前端|全栈)开发$", "按角色划分不是按产出划分"),
    (r"^做\S*页面$", "「做X页面」没有可验收产出"),
    (r"(全部|所有|整个)(功能|页面|接口|模块)", "包含「全部/整个」说明没拆开"),
]

PLACEHOLDER_PATTERNS = [
    # 尖括号占位符，但放过 HTML 标签和 <http...> 这类正常写法
    (r"<(?!/?(?:br|b|i|u|s|em|strong|code|span|div|p|a|img|sub|sup)\b)(?!https?:)[^>\n]{1,40}>",
     "尖括号占位符"),
    (r"\bTODO\b", "TODO 残留"),
    (r"\bXXX\b", "XXX 残留"),
    (r"待补充", "「待补充」残留"),
    (r"待定(?!事项)", "「待定」残留"),
    (r"占位符", "「占位符」残留"),
    (r"\.\.\.\s*$", "省略号结尾，内容未写完"),
]

BLOCK, WARN, INFO = "BLOCK", "WARN", "INFO"


class Report:
    def __init__(self):
        self.items = []

    def add(self, level, code, msg, where=None, task_ids=None):
        item = {"level": level, "code": code, "msg": msg, "where": where}
        if task_ids:
            item["taskIds"] = list(task_ids)
        self.items.append(item)

    def block(self, code, msg, where=None, task_ids=None):
        self.add(BLOCK, code, msg, where, task_ids)

    def warn(self, code, msg, where=None, task_ids=None):
        self.add(WARN, code, msg, where, task_ids)

    def info(self, code, msg, where=None):
        self.add(INFO, code, msg, where)

    def count(self, level):
        return sum(1 for i in self.items if i["level"] == level)


# ---------- 解析 ----------

HEADING_RE = re.compile(r"^(#{1,4})\s*(?:第?\s*)?(\d{1,2})?[\.、\s]*(.+?)\s*$")
FILE_RE = re.compile(r"^(\d{1,2})[-_.]?\s*(.+)\.md$")


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def sections_from_text(lines, fname=""):
    """单文件模式：按 markdown 标题切节"""
    heads, in_fence = [], False
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = HEADING_RE.match(ln)
        if m and ln.startswith("#"):
            heads.append({"num": int(m.group(2)) if m.group(2) else None,
                          "title": m.group(3).strip(), "start": i, "file": fname})
    for idx, h in enumerate(heads):
        end = heads[idx + 1]["start"] if idx + 1 < len(heads) else len(lines)
        h["body"] = "\n".join(lines[h["start"] + 1:end]).strip()
    return heads


def sections_from_dir(root):
    catalog = section_catalog(root)
    return catalog['sections'], catalog['units']


def map_required(sections):
    """Only one correctly numbered and titled declaration can satisfy a required section."""
    result = {}
    for num, _name, kws, negs in REQUIRED_SECTIONS:
        matches = [s for s in sections if s['num'] == num]
        result[num] = matches[0] if len(matches) == 1 and title_matches(matches[0]['title'], kws, negs) else None
    return result


def rows_matching(body, id_pattern):
    out = []
    for tb in parse_tables(body):
        for cells in tb:
            if cells and re.fullmatch(id_pattern, cells[0].strip()):
                out.append(cells)
    return out


def col(cells, idx, default=""):
    return cells[idx].strip() if len(cells) > idx else default


def loc(sec, line=None):
    if not sec:
        return None
    f = sec.get("file") or ""
    return "%s:%d" % (f, line) if line else (f or None)


# ---------- 检查 ----------

def check_sections(rep, smap, multi):
    for num, name, _kws, _negs in REQUIRED_SECTIONS:
        sec = smap.get(num)
        if sec is None:
            hint = "（应放在 %s/%02d-%s.md）" % (SECTION_GROUP[num], num, name) if multi else ""
            rep.block("S1", "缺少章节 %d. %s%s" % (num, name, hint))
            continue
        body = sec["body"]
        if len(re.sub(r"[\s|:\-#]", "", body)) < 15:
            rep.block("S2", "章节 %d. %s 是空的" % (num, name), loc(sec))
        elif "不适用" in body[:40]:
            reason = body.split("不适用", 1)[1]
            if len(re.sub(r"[\s，。：:,\.]", "", reason)) < 6:
                rep.warn("S3", "章节 %d. %s 写了不适用但没给理由" % (num, name), loc(sec))
            else:
                rep.info("S4", "章节 %d. %s 标记为不适用（已说明理由）" % (num, name), loc(sec))
        if multi and sec.get("group") and sec["group"] != SECTION_GROUP[num]:
            rep.warn("S5", "章节 %d. %s 放在 %s，按约定应在 %s"
                     % (num, name, sec["group"], SECTION_GROUP[num]), loc(sec))


def without_route_parameters(line):
    """HTTP 路径中的 Flask 变量是接口契约；同一行的其他尖括号仍须检查。"""
    def clean(match):
        path = re.sub(r"<(?:[A-Za-z_][A-Za-z_0-9]*:)?[A-Za-z_][A-Za-z_0-9]*>", "{param}", match.group(2))
        return match.group(1) + path
    return re.sub(r"(\b(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+(?:\|\s*)?`?)(/[^\s`|、，；。]+)", clean, line)


_INLINE_CODE_SPAN_RE = re.compile(r"(`+)(?:(?!\1)[^\n])+\1")


def _strip_inline_code_spans(line):
    """剥离单行内的反引号行内代码段，避免将 `Option<i64>`、`<dialog id=\"...\">` 等技术标识符误报为占位符。"""
    return _INLINE_CODE_SPAN_RE.sub(" ", line)


def check_placeholders(rep, units, risk_file):
    for u in units:
        in_fence = False
        for i, ln in enumerate(u["lines"]):
            if ln.lstrip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            stripped_inline = _strip_inline_code_spans(ln)
            checked_line = without_route_parameters(stripped_inline)
            for pat, desc in PLACEHOLDER_PATTERNS:
                if re.search(pat, checked_line):
                    rep.warn("P1", "%s：%s" % (desc, ln.strip()[:60]),
                              "%s:%d" % (u["file"], i + 1))
                    break
            if re.search(r"\bTBD\b", stripped_inline) and u["file"] != risk_file:
                rep.warn("P2", "TBD 出现在风险章节之外，需同步登记：%s" % ln.strip()[:60],
                         "%s:%d" % (u["file"], i + 1))


def check_edges(rep, sec):
    if sec is None:
        return {}
    edges, seen = {}, set()
    for cells in rows_matching(sec["body"], r"E-\d{1,3}"):
        eid = col(cells, 0)
        if eid in seen:
            rep.block("E1", "边界编号重复：%s" % eid, loc(sec))
        seen.add(eid)
        expect = col(cells, 3) or col(cells, -1)
        if len(re.sub(r"[\s\-—]", "", expect)) < 4:
            rep.block("E2", "%s 没写期望行为" % eid, loc(sec))
        edges[eid] = cells
    if not edges:
        rep.block("E3", "边界章节里没有 E-XX 编号的表格行，无法与任务验收标准挂钩", loc(sec))
    elif len(edges) < 5:
        rep.warn("E4", "边界只有 %d 条，八类边界不太可能这么少，很可能漏扫了" % len(edges), loc(sec))
    nums = sorted(int(e.split("-")[1]) for e in edges)
    if nums and nums != list(range(1, len(nums) + 1)):
        rep.warn("E5", "边界编号不连续：%s" % nums, loc(sec))
    return edges


def check_tasks(rep, sec, module_ids, edges, risk_body):
    if sec is None:
        return
    where = loc(sec)
    rows = rows_matching(sec["body"], r"M\d+-T\d{1,3}")
    if not rows:
        rep.block("T0", "任务拆分章节里没有 M<数字>-T<数字> 格式的任务表", where)
        return

    tasks, by_module, referenced = {}, defaultdict(list), set()
    for cells in rows:
        tid = col(cells, 0)
        if tid in tasks:
            rep.block("T1", "任务 ID 重复：%s" % tid, where)
        if len(cells) < 8:
            rep.block("T2", "%s 任务卡字段不全（需 8 列：ID/标题/模块/依赖/输入/产出/验收标准/预估），"
                            "实际 %d 列" % (tid, len(cells)), where)
        title, dep = col(cells, 1), col(cells, 3)
        accept, est = col(cells, 6), col(cells, 7)
        tasks[tid] = {"title": title, "dep": dep, "accept": accept, "est": est}
        by_module[tid.split("-")[0]].append(tid)

        for pat, why in BANNED_TITLE_PATTERNS:
            if re.search(pat, title):
                rep.warn("T3", "%s 标题不合格（%s）：%s" % (tid, why, title), where)
                break
        if len(title) < 6:
            rep.warn("T4", "%s 标题过短，看不出产出：%s" % (tid, title), where)

        m = re.search(r"(\d+(?:\.\d+)?)\s*[dD天]", est)
        if not m:
            rep.block("T5", "%s 预估格式不对（应为 0.5d/1d/1.5d/2d）：%s" % (tid, est or "空"), where)
        else:
            v = float(m.group(1))
            if v > 2:
                rep.warn("T6", "%s 预估%sd，复核独立目标、验收边界、共同不变量及集成责任" % (tid, v), where)
            elif v not in VALID_ESTIMATES:
                rep.warn("T7", "%s 预估 %sd 不在 0.5/1/1.5/2 档位内" % (tid, v), where)

        parts = [p for p in re.split(r"[1-9][)）\.、]|；|;|<br\s*/?>|\n", accept) if len(p.strip()) > 3]
        if len(parts) < 2:
            rep.block("T8", "%s 验收标准少于 2 条" % tid, where)
        for w in VAGUE_WORDS:
            if w in accept:
                rep.warn("T9", "%s 验收标准含无法客观判定的词「%s」：%s" % (tid, w, accept[:50]), where)
                break
        for w in STUB_WORDS:
            # TODO 标记须独立于文件路径和标识符，如 todo/web.py、TODO_SECRET_KEY。
            matched = (re.search(r"(?<![A-Za-z0-9_./\\-])TODO(?![A-Za-z0-9_./\\-])", accept, re.I)
                       if w == "TODO" else w.lower() in accept.lower())
            if matched:
                rep.warn("X17", "%s 验收标准存在待核关键词「%s」：%s"
                          % (tid, w, accept[:50]), where)
                break
        if PAGE_OUTPUT_RE.search(col(cells, 5)) and "入口" not in accept:
            rep.warn("X22", "%s 产出页面或路由，但验收没写「入口：…」：按声明的menu/deepLink/embedded入口验证，"
                            "只调 navigateTo / page.goto 或改 hash 的测试证明不了" % tid, where)
        found = re.findall(r"E-\d{1,3}", accept)
        if not found:
            rep.warn("T10", "%s 验收标准没有引用任何边界编号" % tid, where)
        referenced.update(found)

    # 依赖完整性与成环
    graph = {}
    for tid, t in tasks.items():
        deps = re.findall(r"M\d+-T\d{1,3}", t["dep"])
        for d in deps:
            if d not in tasks:
                rep.block("T11", "%s 依赖了不存在的任务 %s" % (tid, d), where)
        graph[tid] = [d for d in deps if d in tasks]

    color, reported = {}, set()

    def dfs(n, path):
        color[n] = 1
        for nxt in graph.get(n, []):
            if color.get(nxt) == 1:  # 回边，真环
                cyc = path[path.index(nxt):] + [nxt] if nxt in path else [n, nxt]
                key = frozenset(cyc)
                if key not in reported:
                    reported.add(key)
                    rep.block("T12", "依赖成环：" + " → ".join(cyc), where)
            elif color.get(nxt, 0) == 0:
                dfs(nxt, path + [nxt])
        color[n] = 2  # 必须收尾，否则后续从别处走到它会被误判成环

    for tid in tasks:
        if color.get(tid, 0) == 0:
            dfs(tid, [tid])

    if not any(not graph[t] for t in tasks):
        rep.block("T13", "所有任务都有前置依赖，第一批无法开工", where)

    for mid in sorted(module_ids):
        if mid not in by_module:
            rep.block("T15", "架构章节里的模块 %s 没有任何任务" % mid, where)
    for mid in sorted(by_module):
        if module_ids and mid not in module_ids:
            rep.warn("T16", "任务表里的模块 %s 在架构章节没有定义" % mid, where)

    uncovered = sorted(set(edges) - referenced, key=lambda e: int(e.split("-")[1]))
    for eid in uncovered:
        if eid in risk_body:
            rep.info("T17", "%s 未被任务覆盖，但已在风险与未决事项中说明" % eid)
        else:
            rep.block("T18", "%s 没有被任何任务的验收标准覆盖，也没登记进风险章节" % eid, where)
    if edges:
        lost = len([e for e in uncovered if e not in risk_body])
        rate = 100 * (len(edges) - lost) / len(edges)
        rep.info("T19", "边界覆盖率 %.0f%%（%d 条边界，%d 条被任务直接覆盖）"
                 % (rate, len(edges), len(referenced & set(edges))))


def is_na(sec):
    """章节标了「不适用」。后续的内容校验一律跳过——纯后端项目的前端架构本来就该是空的，
    每次都告警一遍，真正的告警就被淹没了。判定与 check_sections 的 S3/S4 保持同一条件。"""
    return bool(sec) and "不适用" in sec["body"][:40]


def has_tree(body):
    """目录结构的三种常见写法：代码围栏、树形字符、带斜杠的路径清单（表格里列路径也算）"""
    if "```" in body or re.search(r"[├└│]", body):
        return True
    return len(re.findall(r"[\w.-]+/[\w.*-]*", body)) >= 3


def uses_typesafe(smap, root):
    """Product judgment is an explicitly registered capability; flow adjudication is separate."""
    pres = read_json(os.path.join(root, '_run', 'presentation.json'), {}) or {}
    capabilities = (pres.get('handoff') or {}).get('capabilities', [])
    return isinstance(capabilities, list) and 'productJudgment' in capabilities


def check_typesafe(rep, smap, root):
    """X19/X20：接了判断层的项目，10 节要有「语义判断契约」小节，18 节配置项要列 TYPESAFE_API_KEY。
    没接判断层的项目两条都不查——大多数项目用不到，查了只会淹没真正的告警。"""
    if not uses_typesafe(smap, root):
        return
    api = smap.get(SEC_API)
    if api and not is_na(api) and not has_heading(api["body"], "语义判断契约"):
        rep.warn("X19", "接了 TypeSafe 判断层，但 10 节缺「语义判断契约」小节（问题 ID、原语、state 字段、"
                        "instructions、criteria、阈值与低置信处理、消费方）；问题散在代码里没人核对", loc(api))
    ops = smap.get(SEC_OPS)
    if ops and "TYPESAFE_API_KEY" not in ops["body"]:
        rep.warn("X20", "接了 TypeSafe 判断层，但 18 节配置项清单没列 TYPESAFE_API_KEY（必填、缺失时的行为）", loc(ops))


def has_wiring_heading(body):
    return has_heading(body, "接线注册表")


def has_heading(body, word):
    """正文里有含 word 的二至六级标题；代码围栏里的示例标题不算。"""
    fence = None
    for line in body.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and not line[marker.end():].strip():
                fence = None
            continue
        if fence is None and re.search(r"^ {0,3}#{2,6}\s+[^\n]*" + re.escape(word), line):
            return True
    return False


def check_extras(rep, smap, root, multi):
    presentation = read_json(os.path.join(root, '_run', 'presentation.json'), {}) or {}
    handoff = presentation.get('handoff') or {}
    capabilities = handoff.get('capabilities', [])
    stack = smap.get(SEC_STACK)
    if stack and "被否" not in stack["body"] and "否决" not in stack["body"]:
        rep.warn("X1", "技术栈章节缺少「被否方案」，后续容易重复讨论已决问题", loc(stack))
    perf = smap.get(SEC_PERF)
    if perf and not re.search(r"\d", perf["body"]) and "未评估" not in perf["body"]:
        rep.warn("X2", "性能与容量假设里既没有数字也没写「未评估」", loc(perf))
    dec = smap.get(SEC_DEC)
    if dec and not parse_tables(dec["body"]):
        rep.warn("X3", "决策记录是空的，无法追溯代答过程", loc(dec))
    if multi and not os.path.exists(os.path.join(root, "README.md")):
        rep.warn("X4", "缺少 README.md，读者没有入口说明")

    # 架构与接口：这三节缺内容不阻断交付，但派活时 codex 会各自即兴发挥
    arch = smap.get(SEC_ARCH)
    if arch and not is_na(arch):
        miss = []
        if not re.search(r"错误码|错误体系|错误类型", arch["body"]):
            miss.append("错误体系")
        if not re.search(r"环境变量|env\b|process\.env", arch["body"], re.I):
            miss.append("环境变量")
        if miss:
            rep.warn("X10", "架构章节没写全项目共用约定（缺 %s）。这几条前后端必须一致，"
                            "分开写进 07/08 迟早写出两套" % "、".join(miss), loc(arch))
    if arch and not has_wiring_heading(arch["body"]):
        rep.warn("X15", "06 节缺「接线注册表」小节", loc(arch))

    fe = smap.get(SEC_FE_ARCH)
    if fe and not is_na(fe):
        if not has_tree(fe["body"]):
            rep.warn("X5", "前端架构没给目录结构，每个前端任务会各自定一套目录", loc(fe))
        gaps = [n for n, pat in (("组件库", r"组件库|UI 库|shadcn|antd|element|mui"),
                                 ("状态管理", r"状态管理|全局态|服务端态|store|state"),
                                 ("工具层", r"工具|utils|lib/"))
                if not re.search(pat, fe["body"], re.I)]
        if gaps:
            rep.warn("X11", "前端架构没写 %s，不定死的那几项每个任务会各写一套"
                     % "、".join(gaps), loc(fe))

    be = smap.get(SEC_BE_ARCH)
    if be and not is_na(be):
        if not has_tree(be["body"]):
            rep.warn("X6", "后端架构没给目录结构，每个后端任务会各自定一套目录", loc(be))
        if not re.search(r"分层|层次|调用方向|调用链", be["body"]):
            rep.warn("X7", "后端架构没写分层与调用方向，跨层调用拦不住", loc(be))
        gaps = [n for n, pat in (("数据层", r"数据层|ORM|裸 ?SQL|迁移|repo"),
                                 ("事务边界", r"事务|transaction"))
                if not re.search(pat, be["body"], re.I)]
        if gaps:
            rep.warn("X12", "后端架构没写 %s，落到代码里就是每个任务自己决定在哪开事务、"
                            "在哪拼 SQL" % "、".join(gaps), loc(be))

    api = smap.get(SEC_API)
    if api and not is_na(api):
        if "```" not in api["body"]:
            rep.warn("X8", "接口约定里没有请求/响应示例，字段级契约只能靠猜", loc(api))
        if not re.search(r"错误码|错误代码|error\s*code", api["body"], re.I):
            rep.warn("X9", "接口约定缺少错误码表", loc(api))

    # 关键词只核对测试与分发约定是否写出；真实入口仍须语义审查。
    test = smap.get(SEC_TEST)
    if test:
        body = test["body"]
        named = re.search(r"端到端|\be2e\b|冒烟", body, re.I)
        checks = []
        if 'frontend' in capabilities:
            checks.append(('浏览器与样式', r'浏览器|playwright|puppeteer|cypress'))
        if 'desktop' in capabilities:
            checks.append(('原生入口或桥接', r'原生|桌面|桥接|native|bridge'))
        if 'cli' in capabilities:
            checks.append(('真实命令与退出码', r'命令|退出码|CLI|exit.code'))
        if 'backend' in capabilities:
            checks.append(('真实请求或服务入口', r'真实请求|HTTP|接口|服务|request'))
        if 'docs' in capabilities:
            checks.append(('文档生成或链接', r'生成|链接|build|link'))
        missing = [name for name, pattern in checks if not re.search(pattern, body, re.I)]
        if not named or missing:
            rep.warn('X16', '17节需按声明能力明确端到端冒烟：' + ('、'.join(missing) or '执行入口与证据'), loc(test))
    ops = smap.get(SEC_OPS)
    if ops:
        if not re.search(r"分发形态|随包|安装包|打包形态", ops["body"]):
            rep.warn("X18", "18 节缺分发形态（分发形态 / 随包 / 安装包 / 打包形态）", loc(ops))

    # UI：register 是后面每条 UI 决策的前提，而它判错了不会以任何形式报错——
    # 界面每一项都对，做出来是另一个产品。所以这里只查「判没判」，判得对不对
    # 交给前端架构师审查员。找的是标签词而不是「后台」这种正文里本就会出现的词。
    ui = smap.get(SEC_UI)
    if ui and not is_na(ui):
        if not re.search(r"register|页面类型|设计语言", ui["body"], re.I):
            rep.warn("X13", "UI 章节没写 register 判定（后台/工作台、落地页、商详、H5 是四套"
                            "不同的设计语言）。不判就会按落地页那套做后台，且不会报错", loc(ui))
        if not re.search(r"--[\w-]+\s*:", ui["body"]):
            rep.warn("X14", "UI 章节没给可直接粘的 token（一段 CSS 变量声明）。只给色板和字体，"
                            "按钮多高、圆角几像素每个页面还是会各写一套", loc(ui))
        # X21：DENSITY 只是一个数字；不落成页边距 / 块间距 / 卡片内边距 / 容器宽度，写组件的一方就按
        # Tailwind 移动优先先验走，屏幕越宽越空（references/density.md）。brand 语域的留白是设计的一部分，不查。
        body = ui["body"]
        register = (handoff.get('design') or {}).get('register')
        if register is None:
            declared = re.search(r'(?:register|设计语言|页面类型)\s*(?:判定)?\s*[:：=]\s*(product|brand|commerce|h5)\b', body, re.I)
            register = declared[1].lower() if declared else None
        if register == 'product' and not (has_heading(body, "间距与容器契约")
                                   or has_heading(body.lower(), "spacing and container contract")):
            rep.warn("X21", "UI 章节缺「间距与容器契约」小节（DENSITY 落成页边距 / 块间距 / 卡片内边距 / 行高，"
                            "每类页面的容器宽度）。不写，写组件的一方按移动优先先验走，桌面上越宽越空", loc(ui))
        check_layout_blueprints(rep, ui, root, handoff, multi, smap=smap)


LAYOUT_ARCHETYPES = ('monitor-matrix', 'workbench-split', 'list-detail', 'editorial', 'commerce-grid', 'landing', 'form-wizard')
LAYOUT_BP_KEYS = ('archetype', 'primaryFocus', 'zones', 'metricOwnership', 'surfaceTiers')


def _collect_blueprints_from_obj(obj, prefix):
    found = []
    if not isinstance(obj, dict):
        return found
    if 'layoutBlueprint' in obj and obj['layoutBlueprint'] is not None:
        found.append((prefix + '.layoutBlueprint', obj['layoutBlueprint']))
    bps = obj.get('layoutBlueprints')
    if isinstance(bps, dict):
        for k, v in bps.items():
            if v is not None:
                found.append(('%s.layoutBlueprints.%s' % (prefix, k), v))
    pages = obj.get('pages')
    if isinstance(pages, list):
        for idx, p in enumerate(pages):
            if isinstance(p, dict) and 'layoutBlueprint' in p and p['layoutBlueprint'] is not None:
                pid = p.get('id') or p.get('pageId') or str(idx)
                found.append(('%s.pages[%s].layoutBlueprint' % (prefix, pid), p['layoutBlueprint']))
    return found


def _bp_field_empty(val):
    if val is None or isinstance(val, bool):
        return True
    if isinstance(val, str):
        return not val.strip()
    if isinstance(val, (list, dict)):
        return len(val) == 0
    return False


def _strip_code_fences(body):
    out = []
    fence = None
    for line in (body or "").splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence) and not line[marker.end():].strip():
                fence = None
            continue
        if fence is None:
            out.append(line)
    return "\n".join(out)


def _has_nonempty_entry_declarations(sec, kind):
    if not sec or is_na(sec) or not sec.get("body"):
        return False
    try:
        blocks = entry_declaration_blocks(sec["body"])
    except ValueError:
        return False
    for raw in blocks:
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if isinstance(parsed, dict) and isinstance(parsed.get(kind), list) and len(parsed[kind]) > 0:
            return True
    return False


def _has_frontend_ui_spec(ui, handoff, smap=None):
    if not ui or is_na(ui):
        return False
    ho = handoff if isinstance(handoff, dict) else {}
    caps = ho.get("capabilities")
    if isinstance(caps, (list, tuple, set)) and {"frontend", "desktop"}.intersection(caps):
        return True
    design = ho.get("design")
    if isinstance(design, dict) and (
        str(design.get("register") or "").strip() or str(design.get("style") or "").strip()
    ):
        return True
    fe = smap.get(SEC_FE_ARCH) if isinstance(smap, dict) else None
    if _has_nonempty_entry_declarations(ui, "pages") or _has_nonempty_entry_declarations(fe, "routes"):
        return True
    body = ui.get("body") or ""
    if has_heading(body, "间距与容器契约") or has_heading(body.lower(), "spacing and container contract"):
        return True
    prose = _strip_code_fences(body)
    if re.search(r"视觉画像|间距与容器契约|(?<![A-Za-z])visual\s+persona(?![A-Za-z])", prose, re.I):
        return True
    if re.search(
        r"(?:(?<![A-Za-z])register(?![A-Za-z])|设计语言|页面类型)[*`\s]*(?:判定)?[*`\s]*[:：=\-—]"
        r"|(?<![A-Za-z])register(?![A-Za-z])[^\n]{0,24}(?<![A-Za-z])(?:product|brand|commerce|h5)(?![A-Za-z])",
        prose,
        re.I,
    ):
        return True
    return False


def _is_s7_execution_phase(root, multi):
    """判定项目是否已完成 S1–S6 进入 S7 存量执行期（升级后重审缺少 layoutBlueprint 的老项目应降级为 WARN，不阻断 S7 在途派发与收口）。"""
    if not multi or not root:
        return False
    run_dir = os.path.join(root, "_run")
    if not os.path.isdir(run_dir):
        return False
    for st_name in ("stage.json", "stage-state.json"):
        st_file = os.path.join(run_dir, st_name)
        if os.path.isfile(st_file):
            st = read_json(st_file, {})
            if isinstance(st, dict):
                if st.get("next") in ("done", "S7"):
                    return True
                stages = st.get("stages")
                if isinstance(stages, dict):
                    s6 = stages.get("S6")
                    if s6 is True or (isinstance(s6, dict) and bool(s6.get("done"))):
                        return True
                completed = st.get("completed") or st.get("doneStages")
                if isinstance(completed, list) and "S6" in completed:
                    return True
    for sub_dir in ("task-bindings", "batch-records"):
        d_path = os.path.join(run_dir, sub_dir)
        if os.path.isdir(d_path):
            try:
                if any(fn.endswith(".json") for fn in os.listdir(d_path)):
                    return True
            except OSError:
                pass
    tb_legacy = os.path.join(run_dir, "task-bindings.json")
    if os.path.isfile(tb_legacy):
        tb_obj = read_json(tb_legacy, {})
        if isinstance(tb_obj, dict) and bool(tb_obj.get("tasks")):
            return True
    for rt_name, key in (("code-reviews.json", "records"), ("task-heads.json", "tasks")):
        rt_path = os.path.join(run_dir, rt_name)
        if os.path.isfile(rt_path):
            rt_obj = read_json(rt_path, {})
            if isinstance(rt_obj, dict) and bool(rt_obj.get(key)):
                return True
    return False


def _frontend_task_ids_for_x24(root, handoff, smap, multi):
    """精准识别前端/桌面视觉任务 ID 列表，防止 X24 连坐锁死纯后端任务；S3 尚未写第 19 节任务表时返回 None。"""
    ho = handoff if isinstance(handoff, dict) else {}
    task_sec = smap.get(SEC_TASKS) if isinstance(smap, dict) else None
    table_rows = (
        rows_matching(task_sec["body"], r"(?:M\d+-T\d{1,3}|R\d{1,3}-T\d{1,8})")
        if task_sec and task_sec.get("body")
        else []
    )
    ordered_ids = []
    row_by_id = {}
    for cells in table_rows:
        tid = col(cells, 0)
        if tid and tid not in row_by_id:
            ordered_ids.append(tid)
            row_by_id[tid] = cells

    contract_tasks = {}
    if multi and root:
        tc_file = os.path.join(root, "_run", "task-contracts.json")
        if os.path.isfile(tc_file):
            tc = read_json(tc_file, {})
            if isinstance(tc, dict) and isinstance(tc.get("tasks"), dict):
                for tid, spec in tc["tasks"].items():
                    if isinstance(spec, dict):
                        contract_tasks[str(tid)] = spec
                        if str(tid) not in row_by_id and str(tid) not in ordered_ids:
                            ordered_ids.append(str(tid))
        br_dir = os.path.join(root, "_run", "batch-records")
        if os.path.isdir(br_dir):
            try:
                for fn in sorted(os.listdir(br_dir)):
                    if not fn.endswith(".json"):
                        continue
                    rec = read_json(os.path.join(br_dir, fn), {})
                    if isinstance(rec, dict) and isinstance(rec.get("repairTasks"), list):
                        for rtask in rec["repairTasks"]:
                            if isinstance(rtask, dict) and str(rtask.get("id") or "").strip():
                                rtid = str(rtask["id"]).strip()
                                contract_tasks.setdefault(rtid, rtask)
                                if rtid not in ordered_ids:
                                    ordered_ids.append(rtid)
            except OSError:
                pass

    if not ordered_ids:
        return None

    ho_fe_owners = set()
    design = ho.get("design") if isinstance(ho.get("design"), dict) else {}
    for base_k in (design.get("foundationTask"), ho.get("frontendBase")):
        if isinstance(base_k, str) and base_k.strip():
            ho_fe_owners.add(base_k.strip())
    for kind in ("pages", "routes"):
        raw_entries = ho.get(kind)
        entries_iter = (
            raw_entries.values() if isinstance(raw_entries, dict)
            else (raw_entries if isinstance(raw_entries, list) else ())
        )
        for ent in entries_iter:
            if isinstance(ent, dict) and isinstance(ent.get("ownerTask"), str) and ent["ownerTask"].strip():
                ho_fe_owners.add(ent["ownerTask"].strip())
    fe_modules = (
        {str(m).strip() for m in ho.get("frontendModules", []) if str(m).strip()}
        if isinstance(ho.get("frontendModules"), list)
        else set()
    )

    fe_ids = []
    for tid in ordered_ids:
        is_fe = tid in ho_fe_owners
        spec = contract_tasks.get(tid)
        has_explicit_caps = False
        if isinstance(spec, dict):
            caps = spec.get("capabilities")
            if isinstance(caps, list) and caps:
                has_explicit_caps = True
                if {"frontend", "desktop"}.intersection(caps):
                    is_fe = True
            if (isinstance(spec.get("pages"), list) and spec["pages"]) or (
                isinstance(spec.get("routes"), list) and spec["routes"]
            ):
                is_fe = True
            if isinstance(spec.get("wiring"), list) and {"frontendRoutes", "shellBridge"}.intersection(spec["wiring"]):
                is_fe = True
            if isinstance(spec.get("sectionRefs"), list):
                for ref in spec["sectionRefs"]:
                    if isinstance(ref, dict) and (
                        ref.get("section") in (11, 12)
                        or re.search(r"(?:^|/)(?:11|12)[-_.]", str(ref.get("path") or ""))
                    ):
                        is_fe = True
                        break
        if not is_fe and not has_explicit_caps and tid in row_by_id:
            cells = row_by_id[tid]
            if col(cells, 2) in fe_modules:
                is_fe = True
            else:
                row_txt = " ".join((col(cells, 1), col(cells, 5), col(cells, 6)))
                if PAGE_OUTPUT_RE.search(row_txt) or re.search(r"(?:11|12)\s*节|(?:11-UI|12-UX)", row_txt, re.I):
                    is_fe = True
        if is_fe and tid not in fe_ids:
            fe_ids.append(tid)
    return fe_ids or None


def check_layout_blueprints(rep, ui, root, handoff, multi, smap=None):
    """X24：S3 静态门禁校验——存在前端界面规格时必须声明 layoutBlueprint，且 5 项必填字段非空、核心指标零重复分配。"""
    if not ui or is_na(ui):
        return
    where = loc(ui)
    fe_task_ids = _frontend_task_ids_for_x24(root, handoff, smap, multi)
    in_s7 = _is_s7_execution_phase(root, multi)

    def x24_block(msg):
        rep.block("X24", msg, where, task_ids=fe_task_ids)

    candidates = []
    had_parse_error = False
    if ui.get("body"):
        for m in re.finditer(r"```(layout-blueprint|json)\s*\n(.*?)```", ui["body"], re.S | re.I):
            lang, raw = m.group(1).lower(), m.group(2).strip()
            if lang == "json" and not any(tok in raw for tok in ('"layoutBlueprint"', '"layoutBlueprints"', '"metricOwnership"')):
                continue
            try:
                parsed = json.loads(raw)
            except ValueError as exc:
                if lang == "layout-blueprint" or '"layoutBlueprint"' in raw:
                    x24_block("章节 11. layoutBlueprint JSON 解析失败：%s" % exc)
                    had_parse_error = True
                continue
            if isinstance(parsed, dict):
                sub = _collect_blueprints_from_obj(parsed, "11-UI")
                if sub:
                    candidates.extend(sub)
                elif lang == "layout-blueprint" or any(k in parsed for k in LAYOUT_BP_KEYS):
                    candidates.append(("11-UI", parsed))
    design = (handoff or {}).get("design")
    if isinstance(design, dict):
        candidates.extend(_collect_blueprints_from_obj(design, "handoff.design"))
    if root:
        ledger_file = os.path.join(root, "_run", "style-ledger.json")
        if os.path.isfile(ledger_file):
            ledger = read_json(ledger_file, {})
            if isinstance(ledger, dict):
                candidates.extend(_collect_blueprints_from_obj(ledger, "style-ledger"))
    if not candidates:
        if not had_parse_error and _has_frontend_ui_spec(ui, handoff, smap):
            missing_msg = "章节 11. 存在前端界面规格但缺少 layoutBlueprint（须在 11-UI.md 的 layout-blueprint 围栏或 _run/style-ledger.json 中声明五字段非空的布局蓝图）"
            if in_s7:
                rep.warn("X24", missing_msg, where, task_ids=fe_task_ids)
            else:
                x24_block(missing_msg)
        return
    for label, bp in candidates:
        if not isinstance(bp, dict):
            x24_block("章节 11. layoutBlueprint（%s）必须为 JSON 对象" % label)
            continue
        missing = [k for k in LAYOUT_BP_KEYS if _bp_field_empty(bp.get(k))]
        if missing:
            x24_block("章节 11. layoutBlueprint（%s）缺少必填非空字段：%s" % (label, "、".join(missing)))
            continue
        arch = str(bp.get("archetype") or "").strip()
        if arch not in LAYOUT_ARCHETYPES:
            x24_block("章节 11. layoutBlueprint（%s）archetype 非法（%s），须为 %s 之一"
                      % (label, arch, "/".join(LAYOUT_ARCHETYPES)))
        mo = bp.get("metricOwnership")
        zones_obj = bp.get("zones")
        zone_names = set(str(k).strip() for k in zones_obj.keys()) if isinstance(zones_obj, dict) else set()
        if isinstance(mo, list):
            seen_m = {}
            for entry in mo:
                if not isinstance(entry, dict):
                    continue
                m_name = str(entry.get("metric") or "").strip()
                z_name = str(entry.get("zone") or "").strip()
                if not m_name or not z_name:
                    x24_block("章节 11. layoutBlueprint（%s）metricOwnership 映射项缺少 metric 或 zone" % label)
                    continue
                if m_name in seen_m and seen_m[m_name] != z_name:
                    x24_block("章节 11. layoutBlueprint（%s）核心指标「%s」被重复分配到两个首屏区块（%s、%s）"
                              % (label, m_name, seen_m[m_name], z_name))
                else:
                    seen_m[m_name] = z_name
        elif isinstance(mo, dict):
            keys = [str(k).strip() for k in mo.keys() if str(k).strip()]
            has_list_val = any(isinstance(v, list) for v in mo.values())
            is_zone_to_metrics = has_list_val and (
                (zone_names and set(keys).issubset(zone_names))
                or all(isinstance(v, list) for v in mo.values())
            )
            if is_zone_to_metrics:
                vals_in_zones = zone_names and any(
                    isinstance(v, list) and len(v) >= 2 and set(str(x).strip() for x in v).issubset(zone_names)
                    for v in mo.values()
                ) and not set(keys).intersection(zone_names)
                if vals_in_zones:
                    for m_name, z_list in mo.items():
                        zs = [str(x).strip() for x in (z_list or []) if str(x).strip()]
                        if len(set(zs)) >= 2:
                            x24_block("章节 11. layoutBlueprint（%s）核心指标「%s」被重复分配到多个首屏区块（%s）"
                                      % (label, m_name, "、".join(zs)))
                else:
                    metric_owner = {}
                    for z_name, m_list in mo.items():
                        items = m_list if isinstance(m_list, list) else [m_list]
                        if not items or all(not str(x or "").strip() for x in items):
                            continue
                        for raw_m in items:
                            m_name = str(raw_m or "").strip()
                            if not m_name:
                                continue
                            if m_name in metric_owner and metric_owner[m_name] != z_name:
                                x24_block("章节 11. layoutBlueprint（%s）核心指标「%s」被重复分配到两个首屏区块（%s、%s）"
                                          % (label, m_name, metric_owner[m_name], z_name))
                            else:
                                metric_owner[m_name] = z_name
            else:
                for m_name, z_val in mo.items():
                    if isinstance(z_val, list):
                        zs = [str(x).strip() for x in z_val if str(x).strip()]
                        if not zs:
                            x24_block("章节 11. layoutBlueprint（%s）核心指标「%s」未指定归属区块" % (label, m_name))
                        elif len(set(zs)) >= 2:
                            x24_block("章节 11. layoutBlueprint（%s）核心指标「%s」被重复分配到多个首屏区块（%s）"
                                      % (label, m_name, "、".join(zs)))
                    elif isinstance(z_val, str):
                        z_txt = z_val.strip()
                        if not z_txt:
                            x24_block("章节 11. layoutBlueprint（%s）核心指标「%s」未指定归属区块" % (label, m_name))
                        else:
                            parts = [p.strip() for p in re.split(r"[,，+/、;；]+", z_txt) if p.strip()]
                            if len(set(parts)) >= 2 and (
                                (zone_names and len(set(parts) & zone_names) >= 2)
                                or any(sep in z_txt for sep in (",", "，", "+", "、", ";", "；"))
                            ):
                                x24_block("章节 11. layoutBlueprint（%s）核心指标「%s」被重复分配到多个首屏区块（%s）"
                                          % (label, m_name, "、".join(parts)))
                    else:
                        x24_block("章节 11. layoutBlueprint（%s）核心指标「%s」归属区块类型非法" % (label, m_name))
        else:
            x24_block("章节 11. layoutBlueprint（%s）metricOwnership 必须为对象或映射数组" % label)


def check_frontend_foundation(rep, smap, data, pres, checked):
    """X23：有 UI 且多个前端/桌面任务时，建议先设设计基座任务再让其余前端任务依赖它（只提醒不拦）。"""
    ui = smap.get(SEC_UI)
    if not ui or is_na(ui):
        return
    contracts = checked.get("contracts") or {}
    fe_tasks = [t for t in data.get("tasks", [])
                if {"frontend", "desktop"}.intersection(((contracts.get(t["id"]) or {}).get("context") or {}).get("capabilities") or [])]
    if len(fe_tasks) < 2:
        return
    ho = pres.get("handoff") or {}
    design = ho.get("design") or {}
    base_id = design.get("foundationTask") or ho.get("frontendBase")
    if base_id and not any(t["id"] == base_id for t in fe_tasks):
        rep.warn("X23", "设计基座任务 %s 不在前端任务集合（%s）内" % (base_id, "、".join(t["id"] for t in fe_tasks[:6])),
                 loc(smap.get(SEC_TASKS) or ui))
        return
    by_id = {t["id"]: t for t in data.get("tasks", [])}
    if not base_id:
        fe_ids = {t["id"] for t in fe_tasks}
        roots = [t["id"] for t in fe_tasks if not (fe_ids & set(t.get("deps") or []))]
        base_id = roots[0] if len(roots) == 1 else fe_tasks[0]["id"]
    def reaches(tid, target):
        seen, stack = set(), list((by_id.get(tid) or {}).get("deps") or [])
        while stack:
            cur = stack.pop()
            if cur == target:
                return True
            if cur not in seen and cur in by_id:
                seen.add(cur)
                stack.extend(by_id[cur].get("deps") or [])
        return False
    missing = [t["id"] for t in fe_tasks if t["id"] != base_id and not reaches(t["id"], base_id)]
    if missing:
        rep.warn("X23", "前端任务 %s 未依赖设计基座任务 %s；建议先由基座落 token 与基础组件并登记 _run/style-ledger.json"
                 % ("、".join(missing[:8]), base_id), loc(smap.get(SEC_TASKS) or ui))


def detect_legacy_layout(sections):
    """认出旧的 22 节结构。指纹是 11 号章节的标题——旧结构里它是边界，新结构里是 UI。

    命中时后面十几条必备章节会全部认领失败，刷出一屏 S1。直接说清该怎么迁移，
    比让人对着「缺少章节 13. 边界问题与异常处理」反推发生了什么有用。
    """
    t11 = next((s["title"] for s in sections if s["num"] == 11), "")
    return "边界" in t11 or "异常" in t11


def extract_module_ids(smap):
    sec = smap.get(SEC_ARCH)
    return set(re.findall(r"\bM\d+\b", sec["body"])) if sec else set()


# ---------- 主流程 ----------

def review(path):
    rep = Report()
    multi = os.path.isdir(path)
    if multi:
        catalog = section_catalog(path)
        sections, units = catalog['sections'], catalog['units']
        rep.items.extend(catalog['issues'])
        root = path
        if not sections:
            rep.block("S0", "目录下没找到 NN-名称.md 形式的文档文件")
            return rep
    else:
        text = read(path)
        lines = text.split("\n")
        sections = sections_from_text(lines, os.path.basename(path))
        units = [{"file": os.path.basename(path), "lines": lines}]
        root = os.path.dirname(path)

    if detect_legacy_layout(sections):
        rep.block("S6", "这是旧的 22 节结构（11 号还是边界章节）。本版在 02-设计 组里插入了 "
                        "07-前端架构 与 08-后端架构，原 07~22 顺延为 09~24——请先把 06 之后的"
                        "文件整体重编号再跑，否则下面全是「缺少章节」，看不出真正的问题")
        return rep

    smap = map_required(sections)
    check_sections(rep, smap, multi)
    for sec in sections:
        try:
            parse_tables(sec["body"], strict=True)
        except ValueError as exc:
            rep.block("TB1", "章节 %s. %s" % (sec.get("num"), str(exc).split(": ", 1)[-1]), loc(sec))
    if multi:
        source_entry_registry(root, lambda code, text, ids, level='BLOCK', source=None:
                              rep.add(level, code, text, source, task_ids=ids))

    risk = smap.get(SEC_RISK)
    check_placeholders(rep, units, risk.get("file") if risk else None)

    edges = check_edges(rep, smap.get(SEC_EDGES))
    check_tasks(rep, smap.get(SEC_TASKS), extract_module_ids(smap), edges,
                risk["body"] if risk else "")
    check_extras(rep, smap, root, multi)
    if multi:
        check_typesafe(rep, smap, root)
        # 与生成器复用同一结构解析，最终路径和能力配置也属于审查输入。
        try:
            from build_docs import collect, extract
            _, numbered = collect(root)
            data = extract(numbered)
            pres = read_json(os.path.join(root, "_run", "presentation.json"), {})
            checked = analyze(root, data["tasks"], pres, data["edges"], data["endpoints"])
            def identity(item):
                return (item['level'], item['code'], item['msg'], item.get('where'), tuple(item.get('taskIds', [])))
            seen = {identity(item) for item in rep.items}
            for item in checked['issues']:
                if identity(item) not in seen:
                    rep.items.append(item)
                    seen.add(identity(item))
            check_frontend_foundation(rep, smap, data, pres, checked)
        except (ValueError, TypeError, KeyError) as exc:
            rep.block("H00", "任务契约配置无法读取：" + str(exc))
    return rep


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    as_json = "--json" in sys.argv
    if len(args) != 1:
        print(__doc__)
        return 2
    try:
        rep = review(args[0])
    except OSError as e:
        print("读取失败: %s" % e)
        return 2

    if as_json:
        print(json.dumps({"block": rep.count(BLOCK), "warn": rep.count(WARN),
                          "info": rep.count(INFO), "items": rep.items,
                          "sourceVersion": source_version(args[0]) if os.path.isdir(args[0]) else None},
                         ensure_ascii=False, indent=2))
        return 1 if rep.count(BLOCK) else 0

    label = {BLOCK: "阻断", WARN: "建议", INFO: "提示"}
    for lv in (BLOCK, WARN, INFO):
        group = [i for i in rep.items if i["level"] == lv]
        if not group:
            continue
        print("\n" + "=" * 64)
        print("%s（%d）" % (label[lv], len(group)))
        print("=" * 64)
        for i in sorted(group, key=lambda x: x["code"]):
            w = "  " + i["where"] if i["where"] else ""
            print("[%s]%s  %s" % (i["code"], w, i["msg"]))

    print("\n" + "-" * 64)
    if rep.count(BLOCK):
        print("未通过：%d 个阻断项必须修复，%d 个建议项" % (rep.count(BLOCK), rep.count(WARN)))
        return 1
    print("通过：无阻断项，%d 个建议项" % rep.count(WARN))
    return 0


if __name__ == "__main__":
    sys.exit(main())
