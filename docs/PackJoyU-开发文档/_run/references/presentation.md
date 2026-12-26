# Reader, task context and dispatch configuration

Maintain the authoritative inputs described here during S2–S6. Generation follows this order: filter applicable content, deduplicate its expression, then verify behavior. Browser copying and Node export use the same prompt compiler. Every prompt has five fixed sections: 本轮任务, 必须满足, 必须调用, 本轮动作 and 完成证据.

## Authoritative inputs and versions

`_run/presentation.json` and `_run/task-contracts.json` both use schemaVersion=2. Installation records the project and document roots in `_run/project-config.json`; maintenance and graph entries share that resolution. Only the explicit migration entry converts old data. Normal entries reject old formats.

```powershell
node D:/work/order/docs/spec/_run/run.js maintain_docs.py D:/work/order/docs/spec migrate --root D:/work/order --transaction schema2-order-01 --input D:/work/order/migration-input.json
```

Migration first preserves the input inventory, hashes, task identities and historical relationships, then validates the proposed result. Missing capabilities, rule sources, skill fields or entry owners return blocked. Supply the missing information and retry the same transaction. Preserve protected blocks and historical evidence. Calculate workflow and business contract versions separately; changing workflow text does not automatically change every task's business contract.

## Configuration example

The project and document roots below identify one example project. Fill the name, paths, rules and tasks from the actual project and validate them. Generation leaves no unresolved variables.

```json
{
  "schemaVersion": 2,
  "project": "订单查询",
  "lead": "查询接口与通知深链共享同一订单权限契约。",
  "highlights": {
    "tasks": [
      "M1-T2"
    ],
    "modules": [
      "M1"
    ],
    "edges": [
      "E-02"
    ]
  },
  "handoff": {
    "repo": "order",
    "projectRoot": "D:/work/order",
    "docsPath": "docs/spec",
    "mainBranch": "main",
    "branchPrefix": "task/",
    "stack": "Python API与Vue界面，运行版本按05节",
    "capabilities": [
      "backend",
      "frontend"
    ],
    "wrapupGate": true,
    "wrapupGateSkipRecords": {},
    "promptBudget": 12000,
    "vibehub": {
      "enabled": true
    },
    "calibration": {
      "enabled": true
    },
    "taskPaths": {
      "M1-T1": [
        "src/orders.py",
        "src/routes.py",
        "tests/test_orders.py"
      ],
      "M1-T2": [
        "src/views/Order.vue",
        "src/router.ts",
        "tests/order.spec.ts"
      ]
    },
    "wiring": {
      "backendRoutes": "src/routes.py",
      "frontendRoutes": "src/router.ts"
    },
    "architecture": {
      "shared": {
        "errors": "订单不存在返回HTTP 404，响应包含error.code=ORDER_NOT_FOUND。",
        "env": "config.py声明配置并验证",
        "types": "Order由10节契约定义",
        "naming": "按仓库格式规范"
      },
      "frontend": {
        "layout": "src/views放页面，src/components放组件"
      },
      "backend": {
        "layers": "routes调用service，service调用repository"
      }
    },
    "ruleRegistry": [
      {
        "id": "order-not-found",
        "roles": [
          "impl",
          "resume",
          "review",
          "bug",
          "batch"
        ],
        "action": "verify-order-response",
        "text": "订单不存在返回HTTP 404，响应包含error.code=ORDER_NOT_FOUND。",
        "capabilities": [
          "backend",
          "frontend"
        ],
        "source": {
          "path": "_run/presentation.json",
          "block": "handoff.architecture.shared.errors",
          "version": "ca6e9bdcdec20a70233795024908117b59d52997ea206c73da00a3aa265e002f"
        }
      }
    ],
    "routes": [
      {
        "id": "order-detail",
        "path": "/orders/:id",
        "ownerTask": "M1-T2",
        "entryType": "deepLink",
        "parameters": [
          "id"
        ],
        "visibility": "已登录并具有orders:read权限",
        "permissions": [
          "orders:read"
        ]
      }
    ],
    "pages": [
      {
        "id": "order-detail-page",
        "path": "/orders/:id",
        "ownerTask": "M1-T2",
        "entryType": "deepLink",
        "parameters": [
          "id"
        ],
        "visibility": "已登录并具有orders:read权限",
        "permissions": [
          "orders:read"
        ]
      }
    ],
    "taskSkills": {},
    "design": {
      "register": "product",
      "style": "ink-ledger",
      "tokens": "--bg:#F5F6F4;--ink:#0F1620;--brand:#1F3A5F;--radius:4px;",
      "components": "按钮高32px，加载态禁重复提交，错误态显示错误码",
      "spacing": "页边距24px，块间距20px，卡片内边距20px；订单工作面使用可用宽度"
    }
  },
  "blocks": [
    {
      "type": "metrics"
    },
    {
      "type": "taskdag",
      "note": "详情任务依赖查询接口，按前置落地推进。"
    },
    {
      "type": "edgematrix"
    },
    {
      "type": "handoff"
    }
  ]
}
```

The example ruleRegistry version is calculated with `handoff_contract.digest` over the value selected by source. It is not the sha256 of the file. Obtain it with `maintain_docs.py DOCS source-version --path FILE --block HEADING`; `--rule ID` or `--all` compares registered rules with their sources and prints the registered value, the current value and whether they match, exiting 1 on any mismatch. The command is read-only and never rewrites a registered value: when a source changes, check the rule text against the new content first, then update the version. For Markdown sources, block is a unique actual heading and version is the digest of that heading and its subordinate block text. For JSON sources, use a dot path such as handoff.architecture.shared.errors. Missing files/blocks or version mismatches block the consumer. `section_reference(root, 7, '路由入口表')` returns exact content, path, block, version and the read action.

`_run/task-contracts.json`:

```json
{
  "schemaVersion": 2,
  "tasks": {
    "M1-T1": {
      "capabilities": [
        "backend"
      ],
      "stage": "integration",
      "provides": [
        "orders.read"
      ],
      "requires": [],
      "outputPaths": [
        "src/orders.py"
      ],
      "wiring": [
        "backendRoutes"
      ],
      "interfaces": [
        {
          "method": "GET",
          "path": "/orders/{id}",
          "role": "provide"
        }
      ],
      "pages": [],
      "routes": [],
      "ruleIds": [
        "order-not-found"
      ],
      "sectionRefs": []
    },
    "M1-T2": {
      "capabilities": [
        "frontend"
      ],
      "stage": "integration",
      "provides": [],
      "requires": [
        {
          "task": "M1-T1",
          "capability": "orders.read"
        }
      ],
      "outputPaths": [
        "src/views/Order.vue"
      ],
      "wiring": [
        "frontendRoutes"
      ],
      "interfaces": [
        {
          "method": "GET",
          "path": "/orders/{id}",
          "role": "consume"
        }
      ],
      "pages": [
        "order-detail-page"
      ],
      "routes": [
        "order-detail"
      ],
      "ruleIds": [
        "order-not-found"
      ],
      "sectionRefs": [
        {
          "section": 12,
          "block": "订单详情失败分支"
        }
      ]
    }
  }
}
```

Section 19 makes M1-T2 depend on M1-T1. Section 10 must declare GET /orders/{id}; sections 07 and 12 must contain the example headings. Tasks involving Order must additionally select section 09's actual Order fields, constraints and state-machine subsections through sectionRefs; an entity name is not a field contract. Save the real StyleKit specification during S3 and keep design consistent with it. This example JSON is not evidence that StyleKit was called.

## Authoritative page and route declarations

07-前端架构 and 11-UI are the authoritative sources for routes and pages respectively. Each section must contain exactly one top-level `entry-declarations` JSON fence. Its root contains only `schemaVersion: 2` and the corresponding routes/pages array. That fence alone defines the complete declaration set. Other prose explains those declarations and does not maintain a second page or route inventory.

Section 07 for the complete example:

```entry-declarations
{
  "schemaVersion": 2,
  "routes": [
    {
      "id": "order-detail",
      "path": "/orders/:id",
      "entryType": "deepLink",
      "parameters": [
        "id"
      ],
      "visibility": "已登录并具有orders:read权限",
      "permissions": [
        "orders:read"
      ]
    }
  ]
}
```

Section 11 for the complete example:

```entry-declarations
{
  "schemaVersion": 2,
  "pages": [
    {
      "id": "order-detail-page",
      "path": "/orders/:id",
      "entryType": "deepLink",
      "parameters": [
        "id"
      ],
      "visibility": "已登录并具有orders:read权限",
      "permissions": [
        "orders:read"
      ]
    }
  ]
}
```

Each entry requires a stable id, path, entryType, parameters, visibility and permissions. IDs are unique within their routes/pages set. menu/deepLink requires a nonempty path, including protocol URLs for deep links; embedded explicitly uses path:null. Parameters and permissions are arrays or objects; use [] when none are required. Visibility is an explicit boolean or a nonempty string/object. Source facts do not contain ownerTask; S5 binds actual tasks in the handoff registry.

With no independent routes, section 07 still has one fence containing `{"schemaVersion":2,"routes":[]}`. With no page declarations, section 11 contains `{"schemaVersion":2,"pages":[]}`. Embedded UI can have empty routes and embedded page entries. Missing fences or IDs, duplicate IDs and invalid formats block. Titles, directories and ordinary prose never imply an empty declaration set.

The generator reconciles authoritative sections and the handoff registry by ID in both directions. Every registry field except ownerTask must equal the source value, including extension facts. New source declarations missing from the registry, orphan registry items and path/entry/parameter/visibility/permission mismatches all block. It then verifies owners, reverse task references and auxiliary dependencies. Entry facts are already injected per task; sectionRefs must not repeat the entire declaration fence. Select other necessary directory, interaction and failure blocks separately.

## Fields and applicability

| Field | Constraints and consumers |
|---|---|
| capabilities | Explicitly declare actual project and task capabilities; task values are nonempty; frontend/backend/cli/desktop/docs/types/productJudgment can be combined |
| ruleRegistry, definition.ruleIds | One id per rule, with roles, action, capability conditions and source; each task explicitly selects rules; use an empty array only after confirming there are no additional rules |
| definition.sectionRefs | Select applicable subsections only; the prompt lists path, block and version, and the read command of step 1 gives the text; missing sections or duplicate headings block |
| taskPaths, supportPaths, wiring | Merge into effective scope shared by implementation, review and concurrency conflict checks; repository-relative paths without wildcards |
| pages, routes | Stable IDs and one final owner; task references must exist, owners reference declarations, and auxiliary tasks are linked through dependencies |
| interfaces | Method and complete path jointly identify interfaces, with explicit provide/consume; GET and POST and different path prefixes remain distinct |
| stage, integrationTask | primitive names an actual integration task that depends on it; independent integration tasks accept their own real entries |
| sharedInvariants, crossTaskAcceptance | Before splitting, the original task definition explicitly declares {id,text,clauses} arrays, using [] when no shared responsibility exists; proposal.integrationResponsibilities binds each owner and participant set and verifies dependencies without a global owner |
| design | frontend or desktop consumes section 11's Visual Persona and saved register, sanitized `_run/stylekit-spec.json` skin tokens (physically stripping marketing container caps/gaps for `product` register), tokens and component states, together with `_run/style-ledger.json`'s S3 `vibehub`-calibrated concise `styleTerms` (injected by `build_style_ledger()` and `prompt_engine.js`, forbidding S7 terminology teaching or external links) and each page's mandatory cross-register compact layoutBlueprint (`X24`, `archetype` in `monitor-matrix`/`workbench-split`/`list-detail`/`editorial`/`commerce-grid`/`landing`, compatible with `form-wizard`, injected by bound task pageId); product adds the density contract |
| promptBudget | Defaults to 12000 Unicode characters; overflow reports attribution and preserves all required content |
| wrapupGate | true (default), "strict" or false. true is the graded gate: a previous batch without a closeout record is a reminder, and the next batch is blocked while the latest record is open and an S1 repair task from that batch has not landed; "strict" blocks whenever the record is missing or open; false disables only the closeout gate, retaining dependency, contract, path-conflict and binding checks |
| wrapupGateSkipRecords | Binds only a particular batch's current open record; a new record invalidates the exception |
| checkpoints | Optional. Wrap-up checkpoints `[{"id":"CP-1","tasks":["M1-T1"]}]`; their order gives the batch numbers, and once pinned a dependency change alters neither members nor IDs. Without it batches are the dependency layers. Written with `maintain_docs.py <docs> checkpoints --pin`; a repeated ID or a task named twice fails the build; a task the list does not name joins the last batch for the time being and is reported |
| stackStart | Optional. false turns stack start off; an object `{"remindDepth":3,"waive":["M1-T3"]}` sets the depth from which a reminder is shown and the tasks that get none |
| frontendBase | Optional. Names the front-end base task; it must be a task with the frontend or desktop capability, otherwise the prompts of front-end tasks return FRONTEND_BASE_INVALID |
| skillRoots | Supply actual skill roots when a specific client directory is needed; dependency checks record the SKILL.md path and content version read |

architecture stores source facts structurally and supplies applicable tasks through individual ruleRegistry entries. Remove architectureScope, archKeys, whole-architecture fallback and old taskSkills runtime branches. frontendModules remains available when authoring stage module tables; execution capabilities come from task capabilities and page/route relationships. The S3 gate does not require it; when section 11 applies it checks that handoff.capabilities contains frontend or desktop.

## Project-added skills

Built-in skills come from current stage/role registration. taskSkills adds project task requirements and cannot replace or delete applicable required calls. Use the unified record:

```json
{
  "M1-T2": [{
    "name": "diagram-generator",
    "roles": ["impl", "review"],
    "when": "核对订单详情失败分支时",
    "why": "维护通知深链的参数与权限流程",
    "input": "07路由入口表和12订单详情失败分支",
    "actions": "生成或核对Mermaid时序图；审查角色只读核对",
    "forbidden": "不改变已确认权限，不新增页面",
    "evidence": "源图与真实入口行为逐项对应",
    "dependencyCheck": "读取已安装diagram-generator的SKILL.md并核验可调用能力"
  }]
}
```

Roles are impl, review, resume, bug and batch. Preserve same-name requirements with different purposes, roles, timing or actions. Deduplicate only identical rule identity, role and action. Missing required skills return blocked. VibeHub primarily serves S1/S3 optional terminology calibration (`required: false`: after S3 fetches `stylekit` `spec.json`, `vibehub.mjs resolve --query <term> --compact` calibrates visual style traits, layout patterns and key interactions into concise term names and short definitions saved in `_run/style-ledger.json` under `styleTerms` without tutorial paragraphs or external links, degrading silently on timeout, offline or missing installation without blocking gates), while S7 tasks consume only the ledger's calibrated `styleTerms` and omit the skill card by default (silently omitted when unconfigured or enabled=false, checked only when explicitly enabled=true, and strictly forbidding terminology teaching or external VibeHub tutorial links in S7 output); calibration and similar switches record disabled with their configuration source; dsh-translate-docs remains an explicitly named user entry.

## Reader presentation

The three views are overview, task handoff board and 24-section content. Open the handoff board from the sidebar or H key. The overview's handoff component is an entry card.

| type | Display | Data |
|---|---|---|
| metrics | Tasks, modules, days, edges, coverage and risk | Current source tables |
| modulemap | Modules and dependencies | 06 |
| taskdag | Task dependencies and critical path | 19 |
| edgematrix | Edge-to-task coverage | 13, 19 |
| evolution | Decisions and versions | 22, 23 |
| schedule | Predicted window assignment | 19, scope and current admission |
| milestones | Delivery stages | 20 |
| risks | Risks and handling | 21 |
| terms | Terminology | 03 |
| endpoints | Interface reference | 10 |
| handoff | Candidate count, progress and entry | Current context and runtime projection |
| html | Explicitly needed custom content | Project presentation |

Order components by the project's critical constraints. The lead explains the actual critical path; notes explain what this project's reader must judge; highlights bind real task, module or edge IDs. Nodes, metrics and relationships come from current sources. Do not invent content for components without data.

## Batches, windows and state

Group ordinary tasks by longest predecessor chain; stable task sets identify batches. Offline window count updates predicted allocation, while the online console syncs it bidirectionally with `maxConcurrency` and splits intra-checkpoint file clashes into conflict-free waves through the shared scheduling kernel. Display ready parallel count, total ready count and planned window count separately. Show doing/review tasks in the executing area. Hard-blocked tasks and affected successors fold into the grouped diagnostic drawer with concrete reasons and no start time.

Rolling admission first checks the task's own predecessors. While the immediately preceding batch is incomplete, do not impose a whole-batch barrier. Once it is complete, apply its latest closeout gate. Recommendations, buttons, copying and export share one admission function. Offline dispatch includes contract versions and entry conditions and rechecks before execution.

Local interaction records only doing/review intent. done comes from verified MERGED facts for the bound PR; QUEUED is waiting_merge. Stale snapshots show history and block execution. After merging, `refresh-runtime --transaction ID` reads GitHub facts and produces the local projection. Other checkouts run the same entry after synchronization. Task notes, reader and windows consume one snapshot.

Authoritative closeout records reside in `_run/batch-records/`. Each schema2 JSON has an immutable id and an increasing integer round. Python and the browser both select the latest by round. verdict is open/clean/fixed; tests is pass/fail/skipped. skipped requires no mandatory checks plus explicit skip_reason/skip_source. Missing tools or environments for mandatory checks make the result blocked, never clean/fixed. Report repair totals, unlanded repairs and landed repairs separately while preserving original historical batch identity.

## Build and inspect

Generate review artifacts with `maintain_docs.py DOCS build --mode draft`; use formal after formal evidence is complete. Rebuild index.html, docs-data.js, dispatch.json and the graph from sources. Protected backfill and evidence are not disposable projections. The browser loads data through local script elements for offline viewing; state and dependencies still require revalidation before execution.

Check that browser copying and Node export produce the same five sections for the same task, preserving interfaces, paths, entries, rules and skills. Unknown fields, missing skills and mismatched sources display blocked. Over-budget output remains complete and includes attribution. Measure raw characters, full-task input tokens and peak context separately, using fixed contracts and model parameters for behavior comparisons.
