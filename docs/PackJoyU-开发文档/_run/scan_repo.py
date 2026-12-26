#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""存量仓库扫描器：从已有代码反推模块划分，给知识库打底

用法:
    python scan_repo.py <项目根>                    # 扫描并生成文档骨架
    python scan_repo.py <项目根> --dry-run          # 只把模块表打到屏幕上，一个字不写
    python scan_repo.py <项目根> --out <文档目录>    # 指定文档目录（默认 docs/<项目名>-开发文档）
    python scan_repo.py <项目根> --top 12           # 最多切几个模块（默认 15）
    python scan_repo.py <项目根> --min-refs 2       # 判定模块依赖所需的最少引用次数

做什么:
    build_vault.py 的输入是 24 节文档里的三张表。全新项目由 unattended-run 写出来，
    但存量仓库没有这份文档——从零手写模块表是这条路上最劝退的一步。

    本脚本把这一步降成「审一张草稿」：

      1. 认源码根（src / lib / app / packages / cmd / 仓库根）
      2. 按源码根下的一级目录切模块，M1、M2… 依文件数排序
      3. 解析 import / use / require，反推模块之间的依赖
      4. 写出文档骨架，其中 06 节的模块表已经填好 ID、代码目录、依赖
      5. 把「模块 → 代码目录」落到 _run/code_map.json，
         build_vault.py 会拿它作为模块笔记「代码位置」的初始内容

    职责一栏留 TODO——那需要读代码才知道，脚本不猜，由模型或人补。

★ 这是草稿，不是结论 ★
    目录结构和真实的职责边界经常对不上（一个 utils/ 里塞三个模块是常态）。
    依赖那一列尤其要审：跨语言的 import 解析靠的是路径与名字匹配，会有误报。
    合并、拆分、改名都随意——**唯一的硬要求是模块划分必须和真实目录对得上**，
    否则笔记里回填的每一条代码位置都会错位。

退出码:
    0  正常
    2  用法/读取错误
"""

import json
import os
import re
import sys

CODE_EXT = {
    ".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".go", ".rs", ".java",
    ".kt", ".kts", ".rb", ".php", ".cs", ".swift", ".c", ".h", ".cc", ".cpp",
    ".hpp", ".m", ".mm", ".scala", ".vue", ".svelte", ".ex", ".exs", ".dart",
    ".sh", ".sql", ".lua", ".pl", ".r", ".jl", ".zig", ".clj",
}

LANG = {
    ".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript",
    ".cjs": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".go": "Go",
    ".rs": "Rust", ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin", ".rb": "Ruby",
    ".php": "PHP", ".cs": "C#", ".swift": "Swift", ".c": "C", ".h": "C",
    ".cc": "C++", ".cpp": "C++", ".hpp": "C++", ".m": "Objective-C",
    ".mm": "Objective-C", ".scala": "Scala", ".vue": "Vue", ".svelte": "Svelte",
    ".ex": "Elixir", ".exs": "Elixir", ".dart": "Dart", ".sh": "Shell",
    ".sql": "SQL", ".lua": "Lua", ".zig": "Zig", ".clj": "Clojure",
}

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "bower_components", "vendor",
    "dist", "out", "target", "obj", ".next", ".nuxt", ".output",
    "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox",
    "venv", ".venv", "env", ".env.d", "site-packages", "coverage", ".coverage",
    ".idea", ".vscode", ".gradle", ".cargo", "Pods", ".terraform",
    ".obsidian", "_run", "图谱",
}
# bin/build only skip at the repository root; subdirectories like src/build/ are valid source modules (P2-12).
ROOT_ONLY_SKIP = {"bin", "build"}

# 源码根候选：谁底下的代码文件多就认谁
ROOT_HINTS = ["src", "lib", "app", "packages", "apps", "internal", "cmd",
              "source", "server", "backend", "core"]

# 一级目录里这些不当模块，它们是工程设施不是业务模块
NON_MODULE = {"test", "tests", "spec", "specs", "__tests__", "e2e", "fixtures",
              "docs", "doc", "examples", "example", "scripts", "script",
              "assets", "static", "public", "types", "typings", "@types"}

ENTRY_HINT = ["index", "main", "mod", "app", "service", "handler", "router",
              "routes", "api", "server", "client", "__init__", "lib"]

IMPORT_RES = [
    re.compile(r"""(?:^|\s)import\s+.*?from\s+['"]([^'"]+)['"]""", re.M),   # ts/js
    re.compile(r"""(?:^|\s)import\s+['"]([^'"]+)['"]""", re.M),            # ts/js 副作用导入
    re.compile(r"""require\(\s*['"]([^'"]+)['"]\s*\)"""),                  # cjs
    re.compile(r"""(?:^|\s)from\s+([\w.]+)\s+import\s""", re.M),           # python
    re.compile(r"""(?:^|\s)import\s+([\w.]+)\s*$""", re.M),                # python/java
    re.compile(r"""(?:^|\s)use\s+((?:crate|super|self)(?:::\w+)+)""", re.M),  # rust
    re.compile(r"""["`]([\w./-]+/[\w./-]+)["`]"""),                        # go 引号路径
]


# ---------- 基础工具 ----------

def read(p):
    try:
        with open(p, encoding="utf-8", errors="ignore") as f:
            return f.read()
    except OSError:
        return ""


def write(p, text):
    d = os.path.dirname(p)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def rel(root, p):
    """相对路径。跨盘（Windows 上 D: 的仓库、C: 的文档目录）算不出相对路径，
    退回绝对路径——这里只是为了打印和记录，不值得为它中断"""
    try:
        return os.path.relpath(p, root).replace("\\", "/")
    except ValueError:
        return os.path.abspath(p).replace("\\", "/")


def walk_code(base, root):
    """base 下所有代码文件的相对路径（相对 root），跳过构建产物与依赖目录"""
    out = []
    root_abs = os.path.abspath(root)
    for dirpath, dirnames, filenames in os.walk(base):
        at_root = os.path.abspath(dirpath) == root_abs
        dirnames[:] = [d for d in dirnames
                       if d not in SKIP_DIRS and not (at_root and d in ROOT_ONLY_SKIP) and not d.startswith(".")]
        for fn in filenames:
            if os.path.splitext(fn)[1].lower() in CODE_EXT:
                out.append(rel(root, os.path.join(dirpath, fn)))
    return out


# ---------- 认源码根 ----------

def source_roots(root):
    """返回 ([源码根相对路径, …], 说明)。

    只认一个根会把前后端分离的仓库切掉一半——backend/ 赢了，frontend/ 就整个
    消失。所以：先挑出文件最多的那个当主根，如果它没覆盖到大半个仓库，
    其余占比可观的一级目录也一并当根。认不出来就用仓库根。"""
    total = len(walk_code(root, root))
    if not total:
        return [""], "仓库里没有代码文件"

    tops = {}
    for name in sorted(os.listdir(root)):
        p = os.path.join(root, name)
        if not os.path.isdir(p) or name in SKIP_DIRS or name in ROOT_ONLY_SKIP or name.startswith("."):
            continue
        if name.lower() in NON_MODULE:
            continue
        n = len(walk_code(p, root))
        if n:
            tops[name] = n

    hinted = {k: v for k, v in tops.items() if k in ROOT_HINTS}
    if not hinted:
        return [""], "没找到明显的源码根，按仓库根目录切分"

    main = max(hinted, key=lambda k: hinted[k])
    if hinted[main] < max(3, total * 0.3):
        return [""], "没有哪个目录明显是源码根，按仓库根目录切分"

    roots = [main]
    # 主根没覆盖到绝大部分仓库，说明还有别的源码树。
    # 门槛定在 0.8 而不是 0.7：一个把五分之一仓库留在外面的源码根，
    # 留在外面的往往正好是整个前端。
    if hinted[main] < total * 0.8:
        for k, v in sorted(tops.items(), key=lambda x: -x[1]):
            if k != main and v >= max(3, total * 0.1):
                roots.append(k)

    if len(roots) == 1:
        note = "%s/ 下有 %d 个代码文件，占全仓 %d%%" % (
            main, hinted[main], round(100 * hinted[main] / total))
    else:
        note = "多源码树：" + "、".join(
            "%s/（%d 个文件）" % (r, tops[r]) for r in roots)
    return roots, note


# ---------- 切模块 ----------

def carve(root, src_rels, top):
    """各源码根下的一级目录 → 模块。返回 [{dir, files, langs, entries}]"""
    groups = {}
    root_abs = os.path.abspath(root)
    for src_rel in src_rels:
        base = os.path.join(root, src_rel) if src_rel else root
        if not os.path.isdir(base):
            continue
        at_root = os.path.abspath(base) == root_abs
        loose = []
        for name in sorted(os.listdir(base)):
            p = os.path.join(base, name)
            if name in SKIP_DIRS or (at_root and name in ROOT_ONLY_SKIP) or name.startswith("."):
                continue
            if os.path.isdir(p):
                if name.lower() in NON_MODULE:
                    continue
                files = walk_code(p, root)
                if files:
                    groups[(src_rel + "/" + name) if src_rel else name] = files
            elif os.path.splitext(name)[1].lower() in CODE_EXT:
                loose.append(rel(root, p))

        # 源码根下散着的文件也是一块地方，别丢——只有一个也要，那多半就是入口
        if loose:
            groups[(src_rel + "/") if src_rel else "./"] = loose

    groups = split_big(root, groups)

    items = [{"dir": d, "files": fs} for d, fs in groups.items()]
    items.sort(key=lambda x: (-len(x["files"]), x["dir"]))

    if len(items) > top:
        tail = items[top:]
        items = items[:top]
        items.append({"dir": "（其余 %d 个目录）" % len(tail), "overflow": tail,
                      "files": [f for t in tail for f in t["files"]]})

    for it in items:
        cnt = {}
        for f in it["files"]:
            l = LANG.get(os.path.splitext(f)[1].lower())
            if l:
                cnt[l] = cnt.get(l, 0) + 1
        it["langs"] = [k for k, _ in sorted(cnt.items(), key=lambda x: -x[1])][:2]
        it["entries"] = entries_of(it["files"])
    return items


def split_big(root, groups, passes=2):
    """一个模块塞几千个文件，笔记就没有使用价值了——往下再切一层。

    只切明显过大的：绝对量超过 LARGE_ABS，或者占了全仓三分之一以上且量也不小。
    最多切 passes 层就停：一层往往还不够（internal/ 切完还剩 internal/service/），
    但无限切下去出来的是文件夹树，不是模块划分。"""
    LARGE_ABS, BIG_SHARE, BIG_MIN = 150, 0.35, 80
    total = sum(len(v) for v in groups.values()) or 1

    for _ in range(passes):
        out, changed = {}, False
        for d, files in groups.items():
            share = len(files) / total
            if not (len(files) > LARGE_ABS
                    or (share > BIG_SHARE and len(files) > BIG_MIN)):
                out[d] = files
                continue
            base = os.path.join(root, d.rstrip("/"))
            if not os.path.isdir(base):
                out[d] = files
                continue
            at_root = os.path.abspath(base) == os.path.abspath(root)
            subs, loose = {}, []
            for name in sorted(os.listdir(base)):
                p = os.path.join(base, name)
                if name in SKIP_DIRS or (at_root and name in ROOT_ONLY_SKIP) or name.startswith("."):
                    continue
                if os.path.isdir(p) and name.lower() not in NON_MODULE:
                    fs = walk_code(p, root)
                    if fs:
                        subs[d.rstrip("/") + "/" + name] = fs
                elif os.path.splitext(name)[1].lower() in CODE_EXT:
                    loose.append(rel(root, p))
            if len(subs) < 2:          # 切不出东西，留着
                out[d] = files
                continue
            out.update(subs)
            if loose:
                out[d.rstrip("/") + "/"] = loose
            changed = True
        groups = out
        if not changed:
            break
    return groups


def entries_of(files):
    """挑几个像入口的文件，给回填「代码位置」当种子"""
    scored = []
    for f in files:
        stem = os.path.splitext(os.path.basename(f))[0].lower()
        depth = f.count("/")
        hit = next((i for i, h in enumerate(ENTRY_HINT) if stem == h), None)
        if hit is None:
            hit = next((len(ENTRY_HINT) + i for i, h in enumerate(ENTRY_HINT)
                        if h in stem), None)
        if hit is not None:
            scored.append((depth, hit, f))
    scored.sort()
    return [f for _, _, f in scored[:4]]


# ---------- 反推依赖 ----------

def imports_of(root, path):
    """一个文件里所有 import 目标的原始字符串"""
    text = read(os.path.join(root, path))
    if not text:
        return []
    out = []
    for rx in IMPORT_RES:
        out += rx.findall(text)
    return out


def resolve(target, from_file, mods_by_dir, src_rels):
    """import 目标 → 模块目录。认不出来返回 None"""
    t = target.strip()
    if not t or t.startswith("http"):
        return None

    # 相对路径：真解析
    if t.startswith("."):
        base = os.path.dirname(from_file)
        p = os.path.normpath(os.path.join(base, t)).replace("\\", "/")
        return longest_prefix(p, mods_by_dir)

    prefixes = [(r + "/") if r else "" for r in (src_rels or [""])]

    # 别名：@/x、~/x 一律挂到源码根下
    m = re.match(r"^[@~]/(.+)$", t)
    if m:
        for pre in prefixes:
            hit = longest_prefix(pre + m.group(1), mods_by_dir)
            if hit:
                return hit
        return None

    # rust 的 crate::x、python 的 a.b.c、go 的 repo/internal/x
    t2 = t.replace("::", "/").replace(".", "/")
    t2 = re.sub(r"^(crate|self|super)/", "", t2)
    for pre in prefixes:
        hit = longest_prefix(pre + t2, mods_by_dir)
        if hit:
            return hit
    hit = longest_prefix(t2, mods_by_dir)
    if hit:
        return hit

    # 兜底：按名字段匹配模块目录名。会有误报，所以调用方要求 ≥min-refs 次才采信
    segs = [s for s in re.split(r"[/.:-]", t) if s]
    for d in mods_by_dir:
        name = d.rstrip("/").split("/")[-1]
        if name and name in segs and len(name) > 2:
            return d
    return None


def longest_prefix(path, mods_by_dir):
    """路径落在哪个模块目录里，取最长匹配"""
    path = path.strip("/")
    best = None
    for d in mods_by_dir:
        dd = d.rstrip("/")
        if dd in ("", "."):
            continue
        if path == dd or path.startswith(dd + "/"):
            if best is None or len(dd) > len(best):
                best = d
    return best


def resolve_file(target, from_file, file_set, src_rels=None):
    """Resolve an import target string to a concrete file path in file_set, or None."""
    t = target.strip()
    if not t or t.startswith("http"):
        return None
    exts = ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py", ".go", ".rs", ".java", ".vue", ".svelte")
    def match_candidate(cand):
        cand = cand.strip("/")
        if not cand:
            return None
        for ext in exts:
            if (cand + ext) in file_set:
                return cand + ext
        for idx in ("index.ts", "index.tsx", "index.js", "index.jsx", "__init__.py", "mod.rs"):
            probe = cand + "/" + idx
            if probe in file_set:
                return probe
        return None

    if t.startswith("."):
        base = os.path.dirname(from_file)
        norm = os.path.normpath(os.path.join(base, t)).replace("\\", "/")
        return match_candidate(norm)

    prefixes = [(r + "/") if r else "" for r in (src_rels or [""])]
    m = re.match(r"^[@~]/(.+)$", t)
    if m:
        for pre in prefixes:
            hit = match_candidate(pre + m.group(1))
            if hit:
                return hit
        return None

    t2 = t.replace("::", "/").replace(".", "/")
    t2 = re.sub(r"^(crate|self|super)/", "", t2)
    for pre in prefixes:
        hit = match_candidate(pre + t2)
        if hit:
            return hit
    return match_candidate(t2)


def build_file_graph(root, files=None, src_rels=None, max_files=2000):
    """Build file-level import and reverse-import graph for downstream code neighbourhood queries."""
    if src_rels is None:
        src_rels, _ = source_roots(root)
    if files is None:
        files = walk_code(root, root)
    ordered = sorted(set(files))[:max_files]
    file_set = set(ordered)
    nodes = {f: {"imports": [], "importedBy": []} for f in ordered}
    for f in ordered:
        imps = set()
        for t in imports_of(root, f):
            hit = resolve_file(t, f, file_set, src_rels)
            if hit and hit != f:
                imps.add(hit)
        nodes[f]["imports"] = sorted(imps)
    for f in ordered:
        for dep in nodes[f]["imports"]:
            nodes[dep]["importedBy"].append(f)
    for f in ordered:
        nodes[f]["importedBy"] = sorted(set(nodes[f]["importedBy"]))
    return {"schemaVersion": 2, "files": nodes}


def code_neighbourhood(graph, target_paths, limit=12):
    """Return target files inside target_paths plus external files they import or are imported by."""
    nodes = (graph or {}).get("files") or {}
    if not nodes or not target_paths:
        return {"targets": [], "imports": [], "importedBy": []}
    norm_paths = [str(p).strip().rstrip("/") for p in target_paths if str(p).strip()]
    targets = set()
    for f in nodes:
        for p in norm_paths:
            if f == p or f.startswith(p + "/"):
                targets.add(f)
                break
    imps, by = set(), set()
    for f in targets:
        node = nodes.get(f) or {}
        for x in node.get("imports") or []:
            if x not in targets:
                imps.add(x)
        for x in node.get("importedBy") or []:
            if x not in targets:
                by.add(x)
    return {"targets": sorted(targets)[:limit], "imports": sorted(imps)[:limit], "importedBy": sorted(by)[:limit]}


def infer_deps(root, mods, src_rels, min_refs, budget=400):
    """每个模块引用了谁。budget 是每模块最多读几个文件，大仓不至于跑到天荒地老"""
    by_dir = {m["dir"]: m["id"] for m in mods}
    for m in mods:
        cnt = {}
        for f in m["files"][:budget]:
            for t in imports_of(root, f):
                d = resolve(t, f, by_dir, src_rels)
                if d and by_dir[d] != m["id"]:
                    cnt[by_dir[d]] = cnt.get(by_dir[d], 0) + 1
        m["deps"] = sorted([k for k, v in cnt.items() if v >= min_refs],
                           key=lambda x: int(x[1:]))
        m["dep_refs"] = cnt
    return mods


# ---------- 输出 ----------

def module_table(mods):
    L = ["| 模块 | 职责 | 依赖 | 代码目录 | 规模 |",
         "|---|---|---|---|---|"]
    for m in mods:
        L.append("| %s | %s | %s | `%s` | %d 文件 · %s |" % (
            m["id"],
            m.get("role") or "TODO：一句话说清它负责什么",
            "、".join(m["deps"]) or "—",
            m["dir"],
            len(m["files"]),
            "/".join(m["langs"]) or "—"))
    return "\n".join(L)


def code_map(mods):
    """模块 → 代码位置初始条目，交给 build_vault.py 填进模块笔记"""
    out = {}
    for m in mods:
        if m.get("overflow"):
            out[m["id"]] = ["- `%s` — %s" % (t["dir"], "子目录") for t in m["overflow"][:8]]
            continue
        lines = ["- `%s/` — 模块根目录（%d 个代码文件）" % (m["dir"].rstrip("/"), len(m["files"]))]
        for e in m["entries"]:
            lines.append("- `%s` — TODO：这个文件在模块里担什么角色" % e)
        out[m["id"]] = lines
    return out


SEC_06 = """# 06　系统架构与模块划分

> 本表由 `scan_repo.py` 从真实目录结构反推，**是草稿**。
> 职责一栏必须由读过代码的人或模型补上；依赖一栏要逐条审，跨语言的
> import 解析会有误报。改完这张表再跑 `build_vault.py`。
>
> 唯一的硬要求：**模块划分要和真实目录对得上**。目录合并了、拆分了，
> 这张表也要跟着改，否则笔记里回填的代码位置会全部错位。

{table}

## 源码根

{srcnote}

## 数据流

_（可选。用 `diagram-generator` 画一张跨模块的数据流图放这里。）_
"""

SEC_13 = """# 13　边界问题与异常处理

> 存量仓库的边界要从代码里捞：错误分支、重试、超时、空值兜底、并发保护、
> 权限判定、幂等、降级——每找到一处真实存在（或**应该存在却没有**）的边界，
> 就在这里记一条。没有任务表时，「模块」一栏是它的归属。
>
> 已经有实现的，把验证情况写进 `图谱/边界/E-XX.md` 的「验证记录」。

| 编号 | 场景 | 触发条件 | 期望行为 | 模块 |
|---|---|---|---|---|
| E-01 | TODO | TODO | TODO | M1 |
"""

SEC_19 = """# 19　模块任务拆分

> **存量仓库可以先留空。** 空表时 `build_vault.py` 走存量模式：
> 只生成模块笔记与边界笔记，不会因为缺任务表而报错。
>
> 后续要动这个项目时，把每一项改造/重构/新功能按同样格式加进来，
> 它们就会变成任务笔记，接上和全新项目一样的派活与回填流程。

| 任务 | 标题 | 模块 | 依赖 | 输入 | 产出 | 验收标准 | 预估 |
|---|---|---|---|---|---|---|---|
"""

SEC_01 = """# 01　项目目标

> TODO：这个项目解决什么问题、给谁用、成功长什么样。
> 存量仓库的这一节最容易写成「代码有什么就写什么」——要写的是**目标**，
> 不是功能清单。

## 明确不做什么

_（写清边界，比写清做什么更能省掉后面的争论。）_
"""

SEC_05 = """# 05　技术栈

> TODO：语言、框架、存储、部署方式，以及**当初否掉过什么、为什么**。
> 存量仓库里被否掉的方案往往只活在某个人的记忆里，趁还有人记得赶紧写下来。

| 层 | 选型 | 为什么 | 否掉了什么 |
|---|---|---|---|
| | | | |
"""

SEC_22 = """# 22　决策记录

> TODO：一条决策一行。存量项目最值钱的知识都在这一节——
> 「为什么这里不用缓存」「为什么这张表要冗余一列」。

| 编号 | 决策 | 背景 | 取舍 |
|---|---|---|---|
| | | | |
"""

SKELETON = [
    ("00-概览/01-项目目标.md", SEC_01),
    ("01-约束/05-技术栈.md", SEC_05),
    ("02-设计/06-系统架构与模块划分.md", None),   # 动态生成
    ("03-质量/13-边界问题与异常处理.md", SEC_13),
    ("04-执行/19-模块任务拆分.md", SEC_19),
    ("05-附录/22-决策记录.md", SEC_22),
]


# ---------- 主流程 ----------

def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    def opt(name, default=None):
        if name in sys.argv:
            i = sys.argv.index(name)
            if i + 1 < len(sys.argv):
                v = sys.argv[i + 1]
                if v in args:
                    args.remove(v)
                return v
        return default

    out_dir = opt("--out")
    graph_out = opt("--graph")
    top = int(opt("--top", "15"))
    min_refs = int(opt("--min-refs", "2"))
    dry = "--dry-run" in sys.argv

    if len(args) != 1:
        print(__doc__)
        return 2
    root = os.path.abspath(args[0])
    if not os.path.isdir(root):
        print("需要传一个项目根目录：" + args[0])
        return 2

    project = os.path.basename(root)
    src_rels, srcnote = source_roots(root)
    if graph_out is not None:
        graph = build_file_graph(root, src_rels=src_rels)
        write(os.path.abspath(graph_out), json.dumps(graph, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps({"status": "ok", "files": len(graph["files"]), "graph": os.path.abspath(graph_out)}, ensure_ascii=False))
        return 0
    mods = carve(root, src_rels, top)
    if not mods:
        print("没在 %s 下找到任何代码文件。确认路径对不对，"
              "或者这个仓库的目录名全在跳过名单里。" % root)
        return 2

    for i, m in enumerate(mods, 1):
        m["id"] = "M%d" % i
    mods = infer_deps(root, mods, src_rels, min_refs)

    print("扫描 %s" % project)
    print("  源码根：%s" % ("、".join((r + "/") if r else "（仓库根）"
                                  for r in src_rels)))
    print("  %s" % srcnote)
    print("  切出 %d 个模块，共 %d 个代码文件\n"
          % (len(mods), sum(len(m["files"]) for m in mods)))
    print(module_table(mods))

    weak = [(m["id"], k, v) for m in mods for k, v in m.get("dep_refs", {}).items()
            if v < min_refs]
    if weak:
        print("\n  引用次数不足 %d 次、没写进依赖列的（可能是漏报）：" % min_refs)
        for a, b, v in sorted(weak)[:10]:
            print("    %s → %s（%d 次）" % (a, b, v))

    # 切不动的大块头：目录底下没有可切的子目录，只能按职责人工拆
    huge = [m for m in mods if len(m["files"]) > 150 and not m.get("overflow")]
    if huge:
        print("\n  这些模块太大，而且目录结构上切不动了：")
        for m in huge:
            print("    %s `%s`（%d 个文件）" % (m["id"], m["dir"], len(m["files"])))
        print("    一个模块几百上千个文件，它的笔记没人查得动。"
              "按职责把这几行拆成多个模块，代码目录一栏写多个路径即可——"
              "模块不必和目录一一对应，但必须能对得上。")

    if dry:
        print("\n--dry-run：什么都没写。去掉这个参数就会生成文档骨架。")
        return 0

    doc = os.path.abspath(out_dir) if out_dir else os.path.join(
        root, "docs", "%s-开发文档" % project)

    from pathlib import Path
    existing = []
    mapping = Path(doc) / '_run/code_map.json'
    if mapping.exists():
        existing.append(str(mapping))
    for source in Path(doc).glob('*/*.md'):
        if source.parent.name in ('_run', '图谱'):
            continue
        if re.match(r'^06[-_.\s]', source.name) and re.search(r'^\s*\|\s*M\d+\s*\|', read(str(source)), re.M):
            existing.append(str(source))
    if existing:
        print(json.dumps({'status': 'blocked', 'subjectId': project, 'code': 'ALREADY_INITIALIZED',
                          'missing': 'uninitialized module source', 'source': sorted(existing),
                          'retry': 'update the existing source table; run build_vault.py'}, ensure_ascii=False))
        return 2

    from build_vault import workflow_tools
    try:
        data, _ = workflow_tools(Path(doc))
        changes, made, skipped = {}, [], []
        for relp, tmpl in SKELETON:
            p = Path(doc) / relp
            if p.exists():
                skipped.append(relp)
                continue
            if tmpl is None:
                tmpl = SEC_06.format(table=module_table(mods), srcnote=srcnote)
            changes[p] = tmpl.encode('utf-8')
            made.append(relp)
        changes[Path(doc) / '_run/project-config.json'] = data.encode(data.project_config(root, doc))
        changes[Path(doc) / '_run/code_map.json'] = data.encode(code_map(mods))
        changes[Path(doc) / '_run/vault-config.json'] = data.encode({'schemaVersion': 2, 'mode': 'brownfield'})
        transaction = 'vault-init-' + data.digest({str(p): data.digest(v) for p, v in changes.items()})[:24]
        data.atomic_publish(Path(doc), transaction, changes)
    except (OSError, ValueError) as exc:
        diagnostic = getattr(exc, 'diagnostic', {'status': 'blocked', 'subjectId': project,
            'code': 'INITIALIZATION_FAILED', 'missing': str(exc), 'source': doc,
            'retry': 'correct dependency; repeat scan_repo.py with the same source'})
        print(json.dumps(diagnostic, ensure_ascii=False))
        return 2

    doc_rel = rel(root, doc)
    print("\n文档骨架已生成：%s" % doc_rel)
    for f in made:
        print("  + " + f)
    for f in skipped:
        print("  · %s（已存在，没动）" % f)
    print("  + _run/code_map.json（模块 → 代码位置，build_vault.py 会用）")
    print("""
接下来三步：
  1. 读代码，把 06 节表里的「职责」填掉，审一遍「依赖」列
  2. 从代码里捞边界，填 13 节；19 节可以先空着
  3. python <skill>/scripts/build_vault.py "%s" """.rstrip() % doc_rel)
    return 0


if __name__ == "__main__":
    sys.exit(main())
