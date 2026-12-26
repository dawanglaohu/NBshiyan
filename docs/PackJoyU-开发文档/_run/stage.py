#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分阶段运行器：文档生成分 S1–S6 六个阶段，一阶段一个会话。

只做三件事：判每个阶段的关卡（只读，不改任何文档）、把通过的阶段记进 _run/stage.json、
打印下一阶段的启动提示词。提示词模板内嵌在本文件里，装进项目 _run/ 之后不依赖技能目录。

用法:
    python stage.py <文档目录>                报告六阶段状态、下一阶段还缺什么，并打印下一阶段提示词
    python stage.py <文档目录> --done S<n>    先跑 S<n> 的关卡：过了才写 stage.json 并打印下一阶段提示词；
                                            不过就列出缺什么，退出码 1，stage.json 不动
    python stage.py <文档目录> --prompt S1 --root <项目根>  打印尚未安装项目的启动提示词
    python stage.py <文档目录> --prompt S<n>  只打印 S<n> 的启动提示词
    python stage.py <文档目录> --collab S<n> [--promote] [--route group=agent:model:effort] [--timeout SEC]
                                            通过 Rust unattended-bridge 执行 S1–S6 多 Agent 协同与草稿箱防越界校验
    python stage.py <文档目录> --promote S<3|4>  在预检通过后将草稿箱章节原子晋升入正式文档树
    python stage.py <文档目录> --anchor       编译并输出 S2-anchor.md（<= 1,800 tokens）
    python stage.py <文档目录> --sanitize-spec [--register <语域>]  对 _run/stylekit-spec.json 按语域执行营销容器参数物理剥离

<文档目录> 不存在时只允许 --prompt S1。

退出码: 0 通过或已打印；1 关卡未过；2 用法错误。
stage.json: {"schemaVersion": 2, "stages": {"S1": {"done": "<ISO>", "sourceVersion": "<指纹>"}}, "next": "S2"}
"""
import re
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

SCHEMA_VERSION = 2
STAGES = ('S1', 'S2', 'S3', 'S4', 'S5', 'S6')
TITLES = {'S1': '需求裁决', 'S2': '架构与契约', 'S3': 'UI/UX', 'S4': '质量与运维',
          'S5': '任务拆分与契约', 'S6': '审查、编排、知识库、交付'}
# 每个阶段拥有的章节号。review.py 报在这些章节上的缺章节/空节/不适用无理由/放错目录/占位符才算本阶段的事；
# 报在别的章节上的（多半是还没写的后面章节）在本阶段属正常，忽略。
OWNED = {'S1': (1, 2, 3, 4, 5), 'S2': (6, 7, 8, 9, 10), 'S3': (11, 12),
         'S4': (13, 14, 15, 16, 17, 18), 'S5': (19, 20, 21, 22, 23, 24), 'S6': ()}
COMMON_CODES = ('S1', 'S2', 'S3', 'S5', 'TB1', 'SECTION_DUPLICATE', 'SECTION_TITLE_MISMATCH', 'SECTION_HEADING_MISMATCH', 'SECTION_NUMBER_INVALID', 'ENTRY_SOURCE_SECTION_INVALID', 'ENTRY_SOURCE_FORMAT_INVALID', 'ENTRY_SOURCE_FACT_INVALID', 'ENTRY_SOURCE_ID_DUPLICATE', 'ENTRY_REGISTRY_MISSING', 'ENTRY_SOURCE_MISSING', 'ENTRY_SOURCE_FACT_MISMATCH')
# 各阶段额外要清零的 review 代码（review.py 里多数只是 WARN，在拥有它的阶段升为关卡）
STAGE_CODES = {'S1': ('X1',),
               'S2': ('X5', 'X6', 'X7', 'X8', 'X9', 'X10', 'X11', 'X12', 'X15', 'X19'),
               'S3': ('X13', 'X14', 'X21', 'X24'),
               'S4': ('X2', 'X16', 'X18', 'X20', 'E1', 'E2', 'E3', 'E5'),
               'S5': (), 'S6': ()}
SHARED_KEYS = ('errors', 'env', 'types', 'naming')
DESIGN_KEYS = ('register', 'style', 'tokens', 'components', 'spacing')
from handoff_contract import WIRING_KEYS, parse_tables, path_valid, wiring_registry
MIN_BYTES = 200
HANDOFF_BEGIN = '<!-- handoff:begin -->'
EDGE_LINE = re.compile(r'^\s*\|?\s*(E-\d{1,3})\b')
USER_WORDS = '逐字读取本会话提供的项目原始需求，写入_run/context.md；原始需求尚未提供时记录ORIGINAL_REQUIREMENT_REQUIRED并停止需求裁决。'
# 11 节不得出现的字样（目视确认 / 真页 / 真屏）：方向由代理用户裁决，S3 不设让用户回来看图的闸门。
# 写成 \u 转义是为了让本文件在任何终端编码下都能原样匹配。
FORBIDDEN_11 = ('\u76ee\u89c6\u786e\u8ba4', '\u771f\u9875', '\u771f\u5c4f')
PREVIEW_DIR = '_preview'

# ---------- 提示词模板：占位符 <docs> / <skill> / <root> 由 render_prompt 填 ----------

LINE2 = '读取unattended-run的SKILL.md与references/stages.md的{s}段；必需技能缺失时记录blocked，补齐后重试同一阶段。'
LINE3 = ('本会话只做 {s}：开工先 `node "<docs>/_run/run.js" stage.py "<docs>"`，'
         '做完 `node "<docs>/_run/run.js" stage.py "<docs>" --done {s}`，然后停止会话。')

PROMPTS = {
    'S1': '\n'.join([
        '/unattended-run S1 <docs>',
        LINE2.format(s='S1'),
        '本会话只做 S1：开工先建目录并安装工具 `node "<skill>/scripts/run.js" install_project.py "<docs>" --root "<root>"`'
        '（装完 `<docs>/_run/stage.py` 才存在），再 `node "<docs>/_run/run.js" stage.py "<docs>"` 看报告；'
        '做完 `node "<docs>/_run/run.js" stage.py "<docs>" --done S1`，然后停止会话。',
        '只读输入：本会话用户提供的项目原始需求。逐字固化进 `_run/context.md`，一个字不改。',
        '产出：`_run/context.md`、`_run/candidates.md`、`_run/decisions.md`、`_run/edges.md`、01–05 节；'
        '不写 06 节之后的任何文件，不提前切模块。',
        '原文保存动作：',
        USER_WORDS,
    ]),
    'S2': '\n'.join([
        '/unattended-run S2 <docs>',
        LINE2.format(s='S2'),
        LINE3.format(s='S2'),
        '只读输入：`_run/context.md`、`_run/decisions.md`、01/02/05 节全文、03/04 节的标题行；'
        '引用其中的取值一律打开文件读，不凭记忆复述。',
        '产出：06–10 节；`_run/presentation.json` 的 `handoff.architecture`（`shared` 四键 errors/env/types/naming 齐，'
        '07/08 非「不适用」时 `frontend`/`backend` 非空）与 `handoff.wiring`（接线注册表，至少一键；'
        '接了 TypeSafe 判断层的项目登记 `judgments` = 问题与阈值常量文件，10 节末尾写「语义判断契约」小节，读 references/typesafe.md）；'
        '架构师交回的 OPEN_CHOICES / CONFLICTS 经代理用户裁决后追加进 `decisions.md`、`edges.md`。',
        '`ruleRegistry` 每条规则的 `source.version` 用 `node "<docs>/_run/run.js" maintain_docs.py "<docs>" source-version --path <文件> --block <标题>` 取得，'
        '登记完用 `source-version --all` 核对；不要手工计算。',
        '无界面项目：07 节写「不适用 + 一句理由」时，仍须保留空的 ```entry-declarations 围栏（`{"schemaVersion": 2, "routes": []}`）。',
        '不写 11 节之后的任何文件，不拆任务。',
    ]),
    'S3': '\n'.join([
        '/unattended-run S3 <docs>',
        LINE2.format(s='S3'),
        LINE3.format(s='S3'),
        '只读输入：`_run/context.md`（观感相关的原话逐字取）、`_run/decisions.md`、01 节、06 节模块表、07 节、'
        '10 节接口总表、`_run/edges.md`。',
        '先从 01 节目标用户、领域场景与情绪/品牌气质提取结构化「视觉画像（Visual Persona）」（register + 视觉调性关键词 + 明暗色彩情绪 + 核心页 archetype）写入 11 节；'
        '再执行 S3 `stylekit -> vibehub` 流水线：'
        '① 用 `stylekit`（`fetch-style.py --search`）筛选 2–5 个契合画像的真实候选 slug 交 `typesafe_ask.py` 的 `design` 裁决锁定后，'
        '`fetch-style.py "<slug>" --json` 落盘 `_run/stylekit-spec.json`（`register=product` 时立即运行 `node "<docs>/_run/run.js" stage.py "<docs>" --sanitize-spec` 物理剥离营销站容器宽与大间距参数）；'
        '② 用 `vibehub.mjs resolve --query <术语> --compact` 将项目视觉风格特征、布局模式与关键交互校准为规范 UI/前端术语（仅提取简练术语名与简短定义，缺失/超时/离线时静默降级不阻断 S3）；'
        '③ 将校准后的简练视觉术语摘要写入 `_run/style-ledger.json` 的 `"styleTerms"`（`[{"term": "...", "definition": "..."}]`，严禁写入科普段落或外部教学链接）。',
        '产出：11–12 节（11 节含视觉画像、product 语域的「间距与容器契约」小节，以及每页跨语域五字段非空 `layout-blueprint` 围栏［`archetype`/`primaryFocus`/`zones`/`metricOwnership`/`surfaceTiers`，archetype 取 monitor-matrix/workbench-split/list-detail/editorial/commerce-grid/landing，兼容 form-wizard］，见技能 references/density.md；'
        'stylekit 仅提供皮肤 Token，布局服从 density.md 与 layoutBlueprint）；'
        '`_run/stylekit-spec.json`（product 已净化）与 `_run/style-ledger.json`（含 `styleTerms` / `layoutBlueprints`）；'
        '`handoff.design`（register/style/tokens/components/spacing 五键齐）；`handoff.capabilities` 含 frontend 或 desktop。'
        '无界面项目：11/12 节写「不适用 + 一句理由」（11 节仍须保留空的 ```entry-declarations 围栏 `{"schemaVersion": 2, "pages": []}`）后直接 `--done S3`。',
        '本阶段禁止生成任何 HTML/页面文件：不建 `_preview/`、不做变体、不写 PRODUCT.md；'
        '11 节不得出现「目视确认」「真页」「真屏」——方向由代理用户裁决，不设让用户回来看图的闸门。',
        '不写 13 节之后的任何文件。',
    ]),
    'S4': '\n'.join([
        '/unattended-run S4 <docs>',
        LINE2.format(s='S4'),
        LINE3.format(s='S4'),
        '只读输入：`_run/edges.md`、`_run/decisions.md`、04/05 节全文、06 节模块表、09 节实体与状态机、'
        '10 节接口总表与错误码表、07/08 节的目录树小节。',
        '产出：13–18 节。13 节的 E-XX 与 `edges.md` 一一对应（编号照抄不重排）；15 节要么有数字要么写「未评估」；'
        '17 节含端到端冒烟；18 节含「分发形态」小节；接了 TypeSafe 判断层的项目 17 节含判断用例集、18 节配置项列 TYPESAFE_API_KEY；'
        '写完后可执行 `maintain_docs.py <docs> constraints`（可加 `--draft --transaction S4-constraints`）扫描 09、10、12–18 节规范性语句并记录去向（只提醒不阻断）。',
        '不写 19 节之后的任何文件。',
    ]),
    'S5': '\n'.join([
        '/unattended-run S5 <docs>',
        LINE2.format(s='S5'),
        LINE3.format(s='S5'),
        '只读输入：06/09/10/13节与`_run/edges.md`；按明确小节读取07/08/11/12的目录树、路由入口表、页面清单、参数、可见条件、交互及失败分支；每项记录路径、区块、版本与承担要求的任务；'
        '`_run/decisions.md`（22 节照抄，低置信行进 21 节）。',
        '产出：19–24 节；`handoff.taskPaths`（每个任务都有）、`taskSkills`（按需）、`_run/task-contracts.json`；'
        '若项目含 `frontend` 或 `desktop` 能力，在 19 节单列首个前端原语基座任务（落 token 文件与基础组件，完成后登记 `_run/style-ledger.json`；'
        '可用 `handoff.design.foundationTask` 显式指定），其余前端任务默认依赖该基座任务；'
        '编写 `sectionRefs` 时优先用 `maintain_docs.py <docs> outline` 与 `suggest-refs --task <任务ID>` 将引用精确到具体小节标题而非整节，核对后再写入；'
        '任务定稿后执行 `maintain_docs.py <docs> checkpoints --pin --transaction S5-checkpoints` 固定收口检查点（`handoff.checkpoints`）；'
        '再执行 `maintain_docs.py <docs> constraints`：给 09、10、12–18 节里还没有去向的规范性语句各定一个去向（任务验收、规则、全项目不变量，或不适用并写理由），写进 `_run/constraint-ledger.json`；'
        '`node "<docs>/_run/run.js" review.py "<docs>"`跑到0阻断；关键词仅提示待核位置，逐项定位生产行为与实际验收；'
        'H12/H13逐条核对注册点、提供方及前置；判断层任务声明 `wiring: ["judgments"]`，一个问题只归一个任务。',
        '不跑 build、不建知识库、不写审查记录。',
    ]),
    'S6': '\n'.join([
        '/unattended-run S6 <docs>',
        LINE2.format(s='S6'),
        LINE3.format(s='S6'),
        '只读输入：`_run/decisions.md`、19 节任务表、`_run/review.json`（build 之后）；'
        '三位审查员按 references/review-process.md 各读自己的范围。',
        '产出：审查记录（`_run/review-log.md`、`task-reviews.json`：`export-evidence` 一次导出全部任务的模板，逐任务填证据，'
        '`verify --tasks <全部任务ID> --evidence <模板>` 一次登记）、`presentation.json` 的 blocks 编排、'
        '`maintain_docs.py build` 的阅读器与派发包、知识库（`图谱/`、`_MOC.md`）、`README.md`、'
        '`install_project.py --root` 渲染进项目根 AGENTS.md/CLAUDE.md 的 handoff 段。',
        '`--done S6` 通过后按 SKILL.md 第 9 步交付；交付里「怎么开工」之前先报六阶段全 done。',
    ]),
}


# ---------- 小工具 ----------

def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def load_pres(docs):
    from handoff_contract import read_json, with_local_config
    pres = read_json(Path(docs) / '_run/presentation.json', {})
    return with_local_config(docs, pres) if isinstance(pres, dict) else {}


def handoff(pres):
    ho = pres.get('handoff')
    return ho if isinstance(ho, dict) else {}


def section_path(docs, num):
    from handoff_contract import source_file
    found = source_file(str(docs), num)
    return found[0] if found else None


def section_body(docs, num):
    p = section_path(docs, num)
    return p.read_text(encoding='utf-8-sig').strip() if p else None


def is_na(body):
    """与 review.py 的 S3/S4 同一条件：开头 40 字内出现「不适用」。"""
    return bool(body) and '不适用' in body[:40]


def rel(docs, path):
    try:
        return Path(path).relative_to(docs).as_posix()
    except ValueError:
        return Path(path).as_posix()


def table_rows(text):
    """markdown 表格的数据行（去掉分隔行）；转义的竖线不算分列。"""
    return [row for table in parse_tables(text) for row in table]


def edge_ids(text):
    """首列（或行首）是 E-XX 的行，按出现顺序。"""
    return [m.group(1) for m in (EDGE_LINE.match(ln) for ln in text.splitlines()) if m]


def edge_num(eid):
    return int(eid.split('-')[1])


def task_ids(docs):
    import build_docs
    _, by_num = build_docs.collect(str(docs))
    return [t['id'] for t in build_docs.extract(by_num)['tasks']]


def project_root(docs):
    from maintain_docs import project_root as _root
    return _root(Path(docs))


def review_items(docs):
    import review
    return review.review(str(docs)).items


def item_section(item):
    m = re.search(r'章节 (\d{1,2})\.', item.get('msg') or '')
    if m:
        return int(m.group(1))
    m = re.search(r'(?:^|/)(\d{1,2})[-_.][^/]*\.md', item.get('where') or '')
    return int(m.group(1)) if m else None


def fmt_item(item):
    where = item.get('where')
    return '[%s] %s%s' % (item.get('code'), where + '  ' if where else '', item.get('msg'))


def review_failures(items, stage):
    owned, codes = OWNED[stage], COMMON_CODES + STAGE_CODES[stage]
    out = []
    for it in items:
        code = it.get('code')
        if code in ('S0', 'S6'):
            out.append(fmt_item(it))
        elif code in codes and item_section(it) in owned:
            out.append(fmt_item(it))
    return out


# ---------- 关卡：全部只读 ----------

def gate_s1(docs, items):
    problems = []
    run = docs / '_run'
    for name in ('context.md', 'candidates.md', 'decisions.md', 'edges.md'):
        p = run / name
        if not p.is_file():
            problems.append('缺 _run/' + name)
        elif name == 'context.md' and p.stat().st_size <= MIN_BYTES:
            problems.append('_run/context.md 只有 %d 字节（要 > %d）：原话要逐字固化，不是一句摘要'
                            % (p.stat().st_size, MIN_BYTES))
    for name in ('stage.py', 'maintain_docs.py', 'tool-version.json'):
        if not (run / name).is_file():
            problems.append('缺 _run/' + name + '：先跑 install_project.py <docs> --root <项目根> 安装工具')
    for num in OWNED['S1']:
        p = section_path(docs, num)
        if p is not None and p.stat().st_size <= MIN_BYTES:
            problems.append('%s 只有 %d 字节（要 > %d）' % (rel(docs, p), p.stat().st_size, MIN_BYTES))
    problems += review_failures(items, 'S1')
    dec = run / 'decisions.md'
    if dec.is_file():
        rows = table_rows(dec.read_text(encoding='utf-8-sig'))
        data = [r for r in rows if r and re.fullmatch(r'\d{1,3}', r[0])]
        if not data:
            problems.append('_run/decisions.md 没有序号开头的决策行（8 列：# | 问题 | 评审 | 选定 | 理由 | 边界编号 | 隐含假设 | 置信）')
        bad = [r[0] for r in data if len(r) != 8]
        if bad:
            problems.append('_run/decisions.md 有 %d 行不是 8 列（单元格里的竖线写成 \\|）：# %s'
                            % (len(bad), '、'.join(bad[:10]) + ('…' if len(bad) > 10 else '')))
    edg = run / 'edges.md'
    if edg.is_file():
        ids = edge_ids(edg.read_text(encoding='utf-8-sig'))
        if not ids:
            problems.append('_run/edges.md 没有首列为 E-XX 的表格行')
        else:
            nums = [edge_num(i) for i in ids]
            if len(set(nums)) != len(nums):
                problems.append('_run/edges.md 编号重复：' + '、'.join(sorted({i for i in ids if ids.count(i) > 1})))
            if sorted(set(nums)) != list(range(1, len(set(nums)) + 1)):
                problems.append('_run/edges.md 编号不是从 E-01 连续：共 %d 条，最大 E-%02d' % (len(set(nums)), max(nums)))
    return problems


def gate_s2(docs, items):
    problems = review_failures(items, 'S2')
    ho = handoff(load_pres(docs))
    arch = ho.get('architecture')
    arch = arch if isinstance(arch, dict) else {}
    shared = arch.get('shared')
    if not isinstance(shared, dict):
        problems.append('presentation.json 缺 handoff.architecture.shared（对象，四键 errors/env/types/naming）')
    else:
        miss = [k for k in SHARED_KEYS if not shared.get(k)]
        if miss:
            problems.append('handoff.architecture.shared 缺 ' + '/'.join(miss))
    for num, key in ((7, 'frontend'), (8, 'backend')):
        body = section_body(docs, num)
        if body is not None and not is_na(body) and not arch.get(key):
            problems.append('%02d 节不是「不适用」，但 handoff.architecture.%s 为空：这类任务的提示词不会带目录与分层约束'
                            % (num, key))
    wiring = ho.get('wiring')
    if not (isinstance(wiring, dict) and any(v for v in wiring.values())):
        problems.append('presentation.json 缺 handoff.wiring（接线注册表，至少一键：' + '/'.join(WIRING_KEYS) + '）')
    else:
        try:
            registry = wiring_registry(ho)
            for key, paths in registry.items():
                if key not in WIRING_KEYS:
                    problems.append('[H14] wiring 未知类别 ' + key)
                for path in paths:
                    if not path_valid(path):
                        problems.append('[H03] handoff.wiring.' + key + ' 范围须为无通配符的仓库相对路径：' + path)
        except ValueError as exc:
            problems.append(str(exc))
    return problems


def gate_s3(docs, items):
    problems = review_failures(items, 'S3')
    body = section_body(docs, 11)
    if body is not None and not is_na(body):
        ho = handoff(load_pres(docs))
        design = ho.get('design')
        if not isinstance(design, dict):
            problems.append('presentation.json 缺 handoff.design（对象，五键 register/style/tokens/components/spacing）')
        else:
            if design.get('register') not in ('product', 'brand', 'commerce', 'h5'):
                problems.append('DESIGN_REGISTER_INVALID：handoff.design.register必须为product/brand/commerce/h5；subtype使用独立字段')
            miss = [k for k in DESIGN_KEYS if not design.get(k)]
            if miss:
                problems.append('handoff.design 缺 ' + '/'.join(miss))
        # Design reaches a task through the task's frontend or desktop capability; module lists do not decide it.
        declared = ho.get('capabilities') if isinstance(ho.get('capabilities'), list) else []
        if not {'frontend', 'desktop'}.intersection(declared):
            problems.append('DESIGN_WITHOUT_UI_CAPABILITY：11 节写了界面，handoff.capabilities 却没有 frontend 或 desktop，'
                            '设计不会发给任何任务。声明界面能力，或把 11、12 节写成不适用')
    if body:
        for word in FORBIDDEN_11:
            if word in body:
                problems.append('11 节出现「%s」：方向由代理用户裁决，不设目视确认闸门（doc-structure.md 的 S3 专节）' % word)
    for base in preview_roots(docs):
        if (base / PREVIEW_DIR).exists():
            problems.append('PREVIEW_DIR_PRESENT：文档根下存在 %s。S3 只出取值、不出预览页；本关卡不会移除任何目录，'
                            '确认来源后由有权限的人把它移出文档根，再重试 --done S3' % (base / PREVIEW_DIR).as_posix())
    return problems


def preview_roots(docs):
    """只查文档根。项目根里的同名目录可能是用户自己的，不归本关卡管。"""
    return [Path(docs).resolve()]


def gate_s4(docs, items):
    problems = review_failures(items, 'S4')
    body13 = section_body(docs, 13)
    edges_file = docs / '_run/edges.md'
    if body13 is not None and edges_file.is_file():
        doc_ids = set(edge_ids(body13))
        run_ids = set(edge_ids(edges_file.read_text(encoding='utf-8-sig')))
        if doc_ids != run_ids:
            only_doc = sorted(doc_ids - run_ids, key=edge_num)
            only_run = sorted(run_ids - doc_ids, key=edge_num)
            bits = []
            if only_doc:
                bits.append('只在 13 节：' + '、'.join(only_doc[:10]) + ('…' if len(only_doc) > 10 else ''))
            if only_run:
                bits.append('只在 edges.md：' + '、'.join(only_run[:10]) + ('…' if len(only_run) > 10 else ''))
            problems.append('13 节的 E-XX（%d 条）与 _run/edges.md（%d 条）不一致；%s'
                            % (len(doc_ids), len(run_ids), '；'.join(bits)))
    # X18 与 review.py 共用分发形态判定，避免两套关键词互相冲突。
    return problems


def gate_s5(docs, items):
    problems = [fmt_item(it) for it in items if it.get('level') == 'BLOCK']
    counts = {code: sum(it.get('code') == code and it.get('level') == 'WARN' for it in items)
              for code in ('H12', 'H13')}
    print('接线提示（不阻断）：H12 %d 条，H13 %d 条；review.py 查看明细' % (counts['H12'], counts['H13']))
    tasks = task_ids(docs)
    if not tasks:
        problems.append('TASK_SET_EMPTY：S5任务集合必须非空')
    tp = handoff(load_pres(docs)).get('taskPaths')
    if not isinstance(tp, dict):
        problems.append('presentation.json 缺 handoff.taskPaths（任务 ID → 路径数组）')
    else:
        missing = [t for t in tasks if not tp.get(t)]
        if missing:
            problems.append('handoff.taskPaths 缺任务：' + '、'.join(missing[:12])
                            + ('…共 %d 个' % len(missing) if len(missing) > 12 else ''))
    return problems


def gate_s6(docs, items):
    from handoff_contract import read_json, source_version, stale_reasons
    problems = [fmt_item(item) for item in items if item.get('level') == 'BLOCK']
    manifest = read_json(docs / '_run/build-manifest.json', {}) or {}
    if not manifest:
        problems.append('缺 _run/build-manifest.json：先跑 node "<docs>/_run/run.js" maintain_docs.py "<docs>" build'
                        .replace('<docs>', docs.as_posix()))
    else:
        if manifest.get('deliveryMode') != 'formal':
            problems.append('DELIVERY_NOT_FORMAL：S6正式完成要求formal构建；draft保留独立状态')
        if manifest.get('sourceVersion') != source_version(docs):
            problems.append('_run/build-manifest.json 的 sourceVersion 不是当前源：改过文档或配置后没重跑 build')
        problems += ['产物过期：' + r for r in stale_reasons(docs) if r.startswith('产物')]
    from maintain_docs import state as task_state
    from handoff_contract import readiness
    try:
        data, analysis = task_state(docs)
        tasks = [t['id'] for t in data['tasks']]
        if not tasks:
            problems.append('TASK_SET_EMPTY：S6任务集合必须非空')
        checks = readiness(docs, analysis, items)
        for task_id, check in checks.items():
            if not check['ready']:
                problems.append('CONTRACT_REVIEW_REQUIRED：' + task_id + ' 当前契约缺pass证据；' + '; '.join(check['reasons']))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        tasks = task_ids(docs)
        problems.append('CONTRACT_CONTEXT_BLOCKED：' + str(exc))
    notes_dir = docs / '图谱' / '任务'
    issue_notes = {}
    if (docs / '04-执行' / '遗留issue-20261024.md').is_file():
        from packjoyu_ledger import load_issue_ledger, validate_issue_note
        issue_notes = {issue['id']: issue for issue in load_issue_ledger(docs)}
        for issue_id in issue_notes:
            if not (notes_dir / (issue_id + '.md')).is_file():
                problems.append('ISSUE_NOTE_MISSING：' + issue_id)
    found = {}
    for path in sorted(notes_dir.glob('*.md')):
        body = path.read_text(encoding='utf-8-sig')
        if path.stem in issue_notes:
            problems.extend(validate_issue_note(issue_notes[path.stem], body))
            continue
        match = re.search(r'^id:\s*[\"\']?((?:M\d+-T\d{1,3}|R\d{1,3}-T\d{1,8}))[\"\']?\s*$', body, re.M)
        if not match:
            problems.append('TASK_NOTE_ID_INVALID：' + path.as_posix())
            continue
        task_id = match[1]
        if task_id in found:
            problems.append('TASK_NOTE_DUPLICATE：' + task_id)
        found[task_id] = path
        for block in ('code', 'notes', 'verification'):
            if not re.search(r'<!-- ' + block + r':begin -->.*?<!-- ' + block + r':end -->', body, re.S):
                problems.append('TASK_NOTE_BLOCK_MISSING：' + task_id + '/' + block)
    for task_id in sorted(set(tasks) - set(found)):
        problems.append('TASK_NOTE_MISSING：' + task_id)
    for task_id in sorted(set(found) - set(tasks)):
        problems.append('TASK_NOTE_ORPHAN：' + task_id + '；源里已没有这个任务，归档它的笔记：node "'
                        + (docs / '_run/run.js').as_posix() + '" build_vault.py "' + docs.as_posix() + '" --archive-orphans')
    root = project_root(docs)
    agents = root / 'AGENTS.md'
    if not agents.is_file() or HANDOFF_BEGIN not in agents.read_text(encoding='utf-8-sig'):
        problems.append('项目根 %s 的 AGENTS.md 没有 handoff 标记段：跑 install_project.py "%s" --root "%s"'
                        % (root.as_posix(), docs.as_posix(), root.as_posix()))
    return problems


GATES = {'S1': gate_s1, 'S2': gate_s2, 'S3': gate_s3, 'S4': gate_s4, 'S5': gate_s5, 'S6': gate_s6}


def gate(docs, stage):
    docs = Path(docs)
    try:
        from skill_registry import phase_skills
        phase = phase_skills(stage, handoff(load_pres(docs)))
        items = review_items(docs)
        problems = [json.dumps(item, ensure_ascii=False) for item in phase['diagnostics']]
        return problems + GATES[stage](docs, items)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return ['关卡无法执行：' + str(exc)]


# ---------- 状态与提示词 ----------

def next_stage(state):
    for s in STAGES:
        if s not in state['stages']:
            return s
    return 'done'


def load_state(docs):
    from handoff_contract import read_json
    from workflow_data import WorkflowError
    path = Path(docs) / '_run/stage.json'
    state = read_json(path, None)
    if state is None:
        return {'schemaVersion': SCHEMA_VERSION, 'stages': {}, 'next': 'S1'}
    if not isinstance(state, dict) or state.get('schemaVersion') != SCHEMA_VERSION:
        raise WorkflowError('STAGE_MIGRATION_REQUIRED', 'stages', 'schemaVersion=2', path,
                            'maintain_docs.py DOCS migrate --root PROJECT --transaction ID --input FILE')
    if not isinstance(state.get('stages'), dict) or set(state['stages']) - set(STAGES):
        raise WorkflowError('STAGE_RECORD_INVALID', 'stages', 'known stage map', path, 'repair stage input; retry same entry')
    for name, record in state['stages'].items():
        if not isinstance(record, dict) or not record.get('done') or not record.get('sourceVersion'):
            raise WorkflowError('STAGE_RECORD_INVALID', name, 'done/sourceVersion', path, 'restore valid historical stage record')
    state['next'] = next_stage(state)
    return state


def render_prompt(stage, docs, root=None):
    from skill_registry import phase_skills
    docs = Path(docs).resolve()
    text = PROMPTS[stage].replace('<docs>', docs.as_posix())
    diagnostics = []
    if stage == 'S1':
        from handoff_contract import VERSION
        from skill_registry import release_sources
        skill = release_sources(HERE, VERSION)
        if skill is None:
            diagnostics.append({'status': 'blocked', 'subjectId': stage, 'code': 'SKILL_SOURCE_MISSING',
                                'missing': 'unattended-run/SKILL.md', 'source': HERE.parent.as_posix(),
                                'retry': 'install unattended-run; rerun its stage.py --prompt S1'})
        if root is not None:
            root = Path(root).resolve()
        elif (docs / '_run/project-config.json').is_file():
            root = project_root(docs)
        else:
            diagnostics.append({'status': 'blocked', 'subjectId': stage, 'code': 'PROJECT_ROOT_REQUIRED',
                                'missing': 'explicit --root PROJECT', 'source': docs.as_posix(),
                                'retry': 'stage.py "' + docs.as_posix() + '" --prompt S1 --root PROJECT'})
        if diagnostics:
            text = '/unattended-run S1 ' + docs.as_posix() + '\n先补齐下列启动依赖，再执行同一阶段入口。'
        else:
            text = text.replace('<skill>', skill.as_posix()).replace('<root>', root.as_posix())
    phase = phase_skills(stage, handoff(load_pres(docs)))
    lines = [text, '', '本阶段技能需求：']
    for requirement in phase['requirements']:
        found = phase['availability'].get(requirement['name'], {})
        lines.append(json.dumps({'name': requirement['name'], 'roles': requirement['roles'],
            'required': bool(requirement.get('required', True)),
            'trigger': requirement['condition'], 'when': requirement['when'], 'input': requirement['input'],
            'why': requirement['why'], 'actions': requirement['actions'], 'forbidden': requirement['forbidden'],
            'evidence': requirement['evidence'], 'dependencyCheck': found}, ensure_ascii=False))
    for item in phase['disabled']:
        lines.append(json.dumps(item, ensure_ascii=False))
    diagnostics += phase['diagnostics']
    if diagnostics:
        lines += ['阶段状态：blocked。依赖补齐后重试本阶段；停止依赖缺失项的动作。']
        lines += [json.dumps(item, ensure_ascii=False) for item in diagnostics]
    else:
        lines.append('技能发现状态：pass；实际调用与产物证据在本阶段完成时核验。')
    return '\n'.join(lines)


def print_prompt(stage, docs, lead):
    print()
    print(lead)
    print('-' * 40)
    print(render_prompt(stage, docs))


def report(docs):
    from handoff_contract import source_version
    state = load_state(docs)
    current = source_version(docs)
    print('文档生成阶段：' + docs.as_posix())
    changed = []
    for s in STAGES:
        rec = state['stages'].get(s)
        if rec:
            drift = rec.get('sourceVersion') != current
            if drift:
                changed.append(s)
            print('  %s %s：done %s%s' % (s, TITLES[s], rec.get('done', ''), '（该阶段之后源已变化）' if drift else ''))
        else:
            print('  %s %s：pending%s' % (s, TITLES[s], '  ← 下一步' if s == state['next'] else ''))
    if changed:
        print('提示：%s 之后源已变化；如改了它们的产出，请对该阶段重新 --done（已记录的状态不撤销）。' % '、'.join(changed))
    if state['next'] == 'done':
        problems = gate(docs, 'S6')
        if problems:
            print('历史六阶段完成记录保留；当前交付健康：blocked。')
            for problem in problems:
                print('  - ' + problem)
            return 1
        print('历史六阶段全部完成；当前交付健康：pass。')
        return 0
    problems = gate(docs, state['next'])
    if problems:
        print('关卡 %s 现在还缺（%d 项）：' % (state['next'], len(problems)))
        for p in problems:
            print('  - ' + p)
    else:
        print('关卡 %s 已满足，可直接 --done %s。' % (state['next'], state['next']))
    print_prompt(state['next'], docs, '下一阶段提示词（原样发给新会话）：')
    return 0


def done(docs, stage):
    from handoff_contract import source_version, write_json
    state = load_state(docs)
    earlier = [s for s in STAGES[:STAGES.index(stage)] if s not in state['stages']]
    if earlier:
        print('%s 之前还有阶段没有 --done：%s；先完成它们（stage.json 未改）。' % (stage, '、'.join(earlier)))
        return 1
    problems = gate(docs, stage)
    if problems:
        print('%s 关卡未过（%d 项），stage.json 未改：' % (stage, len(problems)))
        for p in problems:
            print('  - ' + p)
        return 1
    state['stages'][stage] = {'done': now_iso(), 'sourceVersion': source_version(docs)}
    if stage == 'S2':
        try:
            import stage_collab
            stage_collab.compile_s2_anchor(docs)
        except Exception:
            pass
    if stage == 'S3':
        from handoff_contract import sanitize_stylekit_spec_file
        reg = str(((handoff(load_pres(docs)).get('design') or {}).get('register') or '')).strip()
        if reg == 'product' and (docs / '_run/stylekit-spec.json').is_file():
            sanitize_stylekit_spec_file(docs / '_run/stylekit-spec.json', register='product', write_back=True)
    if stage == 'S6':
        state['deliveryHealth'] = {'status': 'pass', 'sourceVersion': source_version(docs), 'checkedAt': now_iso()}
    state['next'] = next_stage(state)
    write_json(docs / '_run/stage.json', state)
    print('%s 关卡通过，已记入 _run/stage.json；下一阶段：%s' % (stage, state['next']))
    if state['next'] == 'done':
        print('六阶段全部完成。按 SKILL.md 第 9 步交付；交付里「怎么开工」之前先报这一行。')
    else:
        print_prompt(state['next'], docs, '下一阶段提示词（原样报给用户，然后结束本会话）：')
    return 0


def main(argv=None):
    try:
        sys.stdout.reconfigure(errors='replace')
    except (AttributeError, ValueError):
        pass
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0].startswith('-'):
        print(__doc__)
        return 2
    docs, rest = Path(args[0]), args[1:]
    if rest and rest[0] == '--room':
        if not docs.is_dir():
            print('文档目录不存在：%s' % docs)
            return 2
        docs = docs.resolve()
        if len(rest) < 3:
            print('用法：stage.py DOCS --room <S1|S2|S5|S6> <--plan|--confirm|--start|--stop|--status> [选项]')
            return 2
        r_stage = rest[1].upper()
        action = None
        room_id = None
        questions = []
        selects = []
        rounds = None
        max_chars = 1200
        save_pref = False
        interactive = False
        stop_reason = '已由用户手动停止讨论房间'
        idx = 2
        while idx < len(rest):
            tok = rest[idx]
            if tok in ('--plan', '--confirm', '--start', '--stop', '--status'):
                action = tok[2:]
                idx += 1
            elif tok == '--room-id' and idx + 1 < len(rest):
                room_id = rest[idx + 1]
                idx += 2
            elif tok == '--question' and idx + 1 < len(rest):
                questions.append(rest[idx + 1])
                idx += 2
            elif tok == '--select' and idx + 1 < len(rest):
                selects.append(rest[idx + 1])
                idx += 2
            elif tok == '--rounds' and idx + 1 < len(rest):
                rounds = int(rest[idx + 1])
                idx += 2
            elif tok == '--max-chars' and idx + 1 < len(rest):
                max_chars = int(rest[idx + 1])
                idx += 2
            elif tok == '--reason' and idx + 1 < len(rest):
                stop_reason = rest[idx + 1]
                idx += 2
            elif tok == '--save-pref':
                save_pref = True
                idx += 1
            elif tok == '--interactive':
                interactive = True
                idx += 1
            else:
                print('未知讨论房参数：' + tok)
                return 2
        import stage_collab
        try:
            if action == 'plan':
                out = stage_collab.plan_discussion_room(
                    docs, r_stage, questions=questions or None, rounds=rounds, max_chars=max_chars, room_id=room_id
                )
            elif action == 'confirm':
                if not room_id:
                    print('--confirm 需要指定 --room-id <ID>')
                    return 2
                out = stage_collab.confirm_room_selection(
                    docs,
                    room_id,
                    role_selections=selects,
                    source='cli-interactive' if interactive else 'cli-confirm',
                    save_preference=save_pref,
                    interactive=interactive,
                )
            elif action == 'start':
                if not room_id:
                    print('--start 需要指定 --room-id <ID>')
                    return 2
                out = stage_collab.run_discussion_room(docs, room_id)
            elif action == 'stop':
                if not room_id:
                    print('--stop 需要指定 --room-id <ID>')
                    return 2
                out = stage_collab.stop_discussion_room(docs, room_id, reason=stop_reason)
            elif action == 'status':
                out = stage_collab.list_discussion_rooms(docs, room_id=room_id)
            else:
                print('必须指定 --plan / --confirm / --start / --stop / --status 之一')
                return 2
            print(json.dumps(out, ensure_ascii=False))
            return 0
        except (ValueError, OSError, KeyError, TypeError) as exc:
            diagnostic = getattr(exc, 'diagnostic', {'status': 'blocked', 'subjectId': room_id or r_stage,
                'code': 'ROOM_ACTION_BLOCKED', 'missing': str(exc), 'source': docs.as_posix(),
                'retry': 'confirm model selection via live doctor and retry'})
            print(json.dumps(diagnostic, ensure_ascii=False))
            return 1

    if rest and rest[0] in ('--collab', '--promote', '--anchor', '--sanitize-spec'):
        if not docs.is_dir():
            print('文档目录不存在：%s（不存在的目录只允许 --prompt S1）' % docs)
            return 2
        docs = docs.resolve()
        if rest[0] == '--sanitize-spec':
            from handoff_contract import sanitize_stylekit_spec_file
            reg = str(((handoff(load_pres(docs)).get('design') or {}).get('register') or 'product')).strip() or 'product'
            if len(rest) == 3 and rest[1] == '--register':
                reg = rest[2].strip()
            elif len(rest) != 1:
                print(__doc__)
                return 2
            spec_path = docs / '_run/stylekit-spec.json'
            if not spec_path.is_file():
                print(json.dumps({'status': 'blocked', 'code': 'STYLEKIT_SPEC_MISSING', 'source': spec_path.as_posix()}, ensure_ascii=False))
                return 1
            sanitized = sanitize_stylekit_spec_file(spec_path, register=reg, write_back=True)
            if sanitized is None:
                print(json.dumps({'status': 'blocked', 'code': 'STYLEKIT_SPEC_INVALID_JSON', 'source': spec_path.as_posix()}, ensure_ascii=False))
                return 1
            print(json.dumps({
                'status': 'ok',
                'path': spec_path.as_posix(),
                'register': reg,
                'sanitizedForRegister': sanitized.get('_sanitizedForRegister'),
                'strippedCount': len(sanitized.get('_strippedContainerRules') or []),
                'strippedContainerRules': sanitized.get('_strippedContainerRules') or [],
            }, ensure_ascii=False))
            return 0
        import stage_collab
        try:
            if rest[0] == '--anchor':
                if len(rest) != 1:
                    print(__doc__)
                    return 2
                meta = stage_collab.compile_s2_anchor(docs)
                print(json.dumps(meta, ensure_ascii=False))
                return 0
            if rest[0] == '--promote':
                if len(rest) != 2 or rest[1].upper() not in ('S3', 'S4'):
                    print(__doc__)
                    return 2
                rec = stage_collab.promote_stage_drafts(docs, rest[1].upper())
                print(json.dumps(rec, ensure_ascii=False))
                return 0
            # --collab S<1..6> [--promote] [--route ...] [--timeout N]
            if len(rest) < 2 or rest[1].upper() not in STAGES:
                print('阶段只能是 S1–S6：' + (rest[1] if len(rest) >= 2 else ''))
                return 2
            c_stage = rest[1].upper()
            promote_flag = False
            routes = []
            timeout_sec = None
            idx = 2
            while idx < len(rest):
                tok = rest[idx]
                if tok == '--promote':
                    promote_flag = True
                    idx += 1
                elif tok == '--route' and idx + 1 < len(rest):
                    routes.append(rest[idx + 1])
                    idx += 2
                elif tok == '--timeout' and idx + 1 < len(rest):
                    timeout_sec = int(rest[idx + 1])
                    idx += 2
                else:
                    print(__doc__)
                    return 2
            res = stage_collab.run_stage_collab(
                docs,
                c_stage,
                promote=promote_flag,
                route_overrides=stage_collab.parse_route_overrides(routes),
                timeout_sec=timeout_sec,
            )
            print(json.dumps(res, ensure_ascii=False))
            return 0
        except (ValueError, OSError, KeyError, TypeError) as exc:
            diagnostic = getattr(exc, 'diagnostic', {'status': 'blocked', 'subjectId': 'stages',
                'code': 'STAGE_COLLAB_BLOCKED', 'missing': str(exc), 'source': docs.as_posix(),
                'retry': 'resolve diagnostic and rerun stage.py --collab'})
            print(json.dumps(diagnostic, ensure_ascii=False))
            return 1

    mode, stage, root = 'report', None, None
    if len(rest) == 4 and rest[0] == '--prompt' and rest[1].upper() == 'S1' and rest[2] == '--root':
        root = Path(rest[3]).resolve()
        rest = rest[:2]
    if len(rest) == 2 and rest[0] in ('--done', '--prompt'):
        mode, stage = rest[0][2:], rest[1].upper()
    elif rest:
        print(__doc__)
        return 2
    if stage is not None and stage not in STAGES:
        print('阶段只能是 S1–S6：' + rest[1])
        return 2
    if not docs.is_dir():
        if mode == 'prompt' and stage == 'S1':
            print(render_prompt('S1', docs, root=root))
            return 0
        print('文档目录不存在：%s（不存在的目录只允许 --prompt S1）' % docs)
        return 2
    docs = docs.resolve()
    if mode == 'prompt':
        print(render_prompt(stage, docs, root=root))
        return 0
    try:
        if mode == 'done':
            return done(docs, stage)
        return report(docs)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        diagnostic = getattr(exc, 'diagnostic', {'status': 'blocked', 'subjectId': 'stages',
            'code': 'STAGE_INPUT_INVALID', 'missing': str(exc), 'source': docs.as_posix(),
            'retry': 'correct input; rerun stage.py with the same arguments'})
        print(json.dumps(diagnostic, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())
