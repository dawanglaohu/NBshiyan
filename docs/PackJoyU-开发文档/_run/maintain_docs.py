#!/usr/bin/env python3
"""文档交付后维护：保存补丁基线、局部同步、逐任务复核、继续原 PR。
本脚本不写需求/架构正文，不提交 Git，不自动声称完成语义或代码审查。
"""
import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import copy
from datetime import datetime, timezone
from pathlib import Path

import build_docs
import review
from handoff_contract import (analyze, assess_split, compiler_hash, digest, evidence_located, input_hashes, manifest,
                              readiness, read_json, runtime_drift, source_version,
                              stale_reasons, write_json, write_text)
from workflow_data import (SCHEMA_VERSION, WorkflowError, atomic_publish, encode, migrate_project,
                           resolve_roots, require_schema, merge_evidence, mutate_transaction, is_within, derived_id, _validate_id)
from workflow_state import (read_runtime, refresh_runtime, verify_execution_binding, prepare_task, record_code_review, read_code_reviews,
                            capture_heads, archive_control, restore_control, rebuild_runtime, resolve_bindings, update_contract_hashes, bind_pr)


def now():
    return datetime.now(timezone.utc).isoformat()


def git_info(root):
    info = {}
    for key, cmd in [('branch', ['branch', '--show-current']), ('head', ['rev-parse', 'HEAD'])]:
        result = subprocess.run(['git', '-C', str(root), *cmd], capture_output=True, text=True, encoding='utf-8')
        info[key] = result.stdout.strip() if result.returncode == 0 else None
    return info


def state(root):
    _, sections = build_docs.collect(str(root))
    data = build_docs.extract(sections)
    records = build_docs.read_batch_records(str(root))
    pres = read_json(root / '_run/presentation.json', {})
    repairs, repair_contracts = build_docs.inject_repair_tasks(data, records, (pres or {}).get('handoff') or {})
    checked = analyze(root, data['tasks'], pres, data['edges'], data['endpoints'], repair_contracts)
    return data, checked


def patch_path(root, patch_id):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}', patch_id or ''):
        raise ValueError('补丁 ID 仅允许字母、数字、点、下划线和短横线，最多 80 字符')
    return root / '_run/patches' / (patch_id + '.json')


def check_branch(root, patch):
    branch = git_info(root)['branch']
    if patch.get('branch') and branch != patch['branch']:
        raise ValueError('请返回原补丁分支 ' + patch['branch'] + '；当前为 ' + str(branch))


def marker(root):
    pending = set()
    for p in (root / '_run/patches').glob('*.json'):
        record = read_json(p, {})
        if record.get('status') in ('prepared', 'syncing', 'failed'):
            pending.update(record.get('affected', [record.get('task')]))
    build_state = read_json(root / '_run/build-state.json', {})
    if build_state.get('status') == 'building':
        pending.update(build_state.get('tasks', []))
    needs = read_json(root / '_run/revalidation.json', {})
    value = {'pendingTasks': sorted(t for t in pending if t), 'needsReview': sorted(needs)}
    write_text(root / '_run/maintenance.js', 'window.MAINTENANCE = ' + json.dumps(value, ensure_ascii=False) + ';\n')


def evidence_template(root, analysis, ids, name='evidence-template.json'):
    """Explicit export; filled evidence remains at its original path and version."""
    template = {'schemaVersion': SCHEMA_VERSION, 'scope': 'task-contract', 'tasks': {
        tid: {'contractHash': analysis['contracts'][tid]['hash'], 'verdict': 'pending', 'evidence': []}
        for tid in ids if tid in analysis['contracts']}}
    path = root / '_run' / name
    if not is_within(path.resolve(), (root / '_run').resolve()):
        raise ValueError('证据模板必须位于文档_run内')
    existing = read_json(path)
    if existing:
        old_hashes = {task: item.get('contractHash') for task, item in existing.get('tasks', {}).items()}
        new_hashes = {task: item['contractHash'] for task, item in template['tasks'].items()}
        if old_hashes == new_hashes:
            return str(path)
        template['supersedes'] = name
        template['changes'] = {task: {'before': old_hashes.get(task), 'after': new_hashes.get(task)}
                               for task in sorted(set(old_hashes) | set(new_hashes))
                               if old_hashes.get(task) != new_hashes.get(task)}
        path = path.with_name(path.stem + '.' + digest(new_hashes)[:12] + path.suffix)
        if path.exists():
            stored = read_json(path)
            if {task: item.get('contractHash') for task, item in stored.get('tasks', {}).items()} != new_hashes:
                raise WorkflowError('EVIDENCE_CONFLICT', ','.join(ids), 'template version', path, 'resolve conflicting template')
            return str(path)
    atomic_publish(root, 'evidence-' + digest({'path': str(path), 'tasks': template['tasks']})[:24], {path: encode(template)})
    return str(path)


def export_evidence(root, args):
    _, checked = state(root)
    ids = [args.task] if args.task else sorted(checked['contracts'])
    if any(task not in checked['contracts'] for task in ids):
        raise ValueError('未知任务')
    print(evidence_template(root, checked, ids, args.output or ((args.task + '.evidence-template.json') if args.task else 'evidence-template.json')))
    return 0


def compact(root, args):
    """Shrink records written before 2.1.0. Nothing runs unless asked for by name.

    --transactions rewrites finished journals of this checkout: local files, not tracked.
    --patches and --archives rewrite tracked evidence, so they need an explicit transaction ID. Each
    rewritten file records the sha256 of its previous bytes; those bytes remain in Git history.
    """
    from workflow_data import compact_transactions, prune_transactions, _validate_id
    if not (args.transactions or args.patches or args.archives):
        raise ValueError('compact：指定 --transactions、--patches 或 --archives')
    result = {'status': 'pass'}
    if args.transactions:
        files, saved = compact_transactions(root)
        result['transactions'] = {'compacted': files, 'bytesSaved': saved, 'pruned': prune_transactions(root)}
    changes, rows = {}, []
    if args.patches or args.archives:
        if not args.transaction:
            raise ValueError('compact：改写入库的补丁记录或归档需要 --transaction ID')
        _validate_id(args.transaction)
    if args.patches:
        for path in sorted((root / '_run/patches').glob('*.json')):
            record = read_json(path)
            heavy = [key for key in ('baseline', 'baselineDispatch', 'sourceContents') if isinstance(record, dict) and key in record]
            if not heavy or record.get('status') not in ('verified', 'landed', 'closed', 'abandoned'):
                continue
            slim = {key: value for key, value in record.items() if key not in heavy}
            slim.update(baselineHashes={task: contract['hash'] for task, contract in record['baseline']['contracts'].items()},
                        baselineSourceVersion=record['baseline'].get('sourceVersion'),
                        baselineDispatchHash=digest(record['baselineDispatch']) if record.get('baselineDispatch') else None,
                        compactedFrom=digest(path.read_bytes()))
            changes[path] = (json.dumps(slim, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')
    if args.archives:
        for path in sorted((root / '_run/control-archive').glob('*/*.json')):
            archive = read_json(path)
            files = archive.get('files') if isinstance(archive, dict) else None
            if not isinstance(files, dict) or not any(name.startswith('_run/transactions/') for name in files):
                continue
            slim = dict(archive, files={name: item for name, item in files.items() if not name.startswith('_run/transactions/')},
                        compactedFrom=digest(path.read_bytes()))
            changes[path] = (json.dumps(slim, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')
    for path, content in changes.items():
        rows.append({'path': path.relative_to(root).as_posix(), 'bytesBefore': path.stat().st_size, 'bytesAfter': len(content)})
    if changes:
        atomic_publish(root, derived_id('compact-', args.transaction), changes)
    if args.patches or args.archives:
        result['rewritten'] = rows
        result['bytesSaved'] = sum(row['bytesBefore'] - row['bytesAfter'] for row in rows)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def rule_source_version(root, args):
    """Read-only. Print the current version of a cited source, or compare registered rules with their sources."""
    from handoff_contract import source_version_of
    if args.path or args.block:
        if not (args.path and args.block) or args.rule or args.all:
            raise ValueError('source-version：--path 与 --block 成对使用，不与 --rule、--all 同用')
        print(json.dumps(source_version_of(root, {'path': args.path, 'block': args.block}), ensure_ascii=False))
        return 0
    if not args.rule and not args.all:
        raise ValueError('source-version：指定 --path 与 --block、--rule ID 或 --all')
    presentation = read_json(root / '_run/presentation.json', {})
    registry = (presentation.get('handoff') or {}).get('ruleRegistry') or [] if isinstance(presentation, dict) else []
    if not isinstance(registry, list):
        raise ValueError('handoff.ruleRegistry必须为数组')
    rules = [rule for rule in registry if isinstance(rule, dict)]
    if args.rule:
        known = {rule.get('id') for rule in rules}
        unknown = [name for name in args.rule if name not in known]
        if unknown:
            raise ValueError('ruleRegistry 里没有这些规则：' + '、'.join(unknown))
        rules = [rule for rule in rules if rule.get('id') in args.rule]
    stale = False
    for rule in rules:
        source = rule.get('source') if isinstance(rule.get('source'), dict) else {}
        row = {'rule': rule.get('id'), 'path': source.get('path'), 'block': source.get('block'), 'registered': source.get('version')}
        try:
            current = source_version_of(root, source)
        except ValueError as exc:
            row.update(version=None, match=False, error=str(exc))
        else:
            row.update({key: value for key, value in current.items() if key not in ('path', 'block')})
            row['match'] = current['version'] == source.get('version')
        stale = stale or not row['match']
        print(json.dumps(row, ensure_ascii=False))
    return 1 if stale else 0


BUILD_OUTPUTS = ['index.html', 'docs-data.js', 'open-console.cmd', 'open-console.command', 'open-console.sh', '_MOC.md', '图谱/', '.obsidian/',
                 '_run/build-state.json', '_run/review.json', '_run/maintenance.js', '_run/build-manifest.json',
                 '_run/dispatch.json', '_run/progress.js', '_run/.gitignore', '_run/vault-manifest.json', '_run/runtime-state.json', '_run/runtime-refresh.json']


def _build(root, selected=None, delivery_mode='formal'):
    expected = source_version(root)
    resolve_roots(root)
    data, analysis = state(root)
    write_json(root / '_run/build-state.json', {'status': 'building', 'sourceVersion': expected,
               'tasks': sorted(selected or analysis['contracts'])})
    marker(root)
    installed = Path(__file__).resolve().parent.name == '_run'
    vault = root / '_run/build_vault.py' if installed else Path(__file__).resolve().parents[2] / 'obsidian-vault/scripts/build_vault.py'
    if not vault.is_file():
        raise WorkflowError('VAULT_TOOL_MISSING', root.name, 'build_vault.py', vault, 'install complete runtime; retry build')
    def execute(command):
        result = subprocess.run(command, text=True, encoding='utf-8', capture_output=True, timeout=600)
        if result.returncode:
            raise ValueError('同步失败：' + result.stdout + '\n' + result.stderr)
        print(result.stdout.strip())
    vault_command = [sys.executable, '-B', str(vault), str(root)]
    execute(vault_command + ['--check-source'])
    execute(vault_command + (['--tasks', ','.join(sorted(selected))] if selected else []))
    execute(vault_command + ['--check', '--artifacts-only'])
    report = review.review(str(root))
    write_json(root / '_run/review.json', {'sourceVersion': source_version(root),
        'block': report.count(review.BLOCK), 'warn': report.count(review.WARN),
        'info': report.count(review.INFO), 'items': report.items})
    if source_version(root) != expected:
        raise WorkflowError('SOURCE_CHANGED_DURING_BUILD', root.name, 'consistent source version', root, 'retry same build transaction')
    # The compiler receives the state of the committed build; an exception restores the prior projection.
    write_json(root / '_run/build-state.json', {'status': 'complete', 'sourceVersion': expected})
    marker(root)
    execute([sys.executable, '-B', str(Path(__file__).with_name('build_docs.py')), str(root)])
    if source_version(root) != expected:
        raise WorkflowError('SOURCE_CHANGED_DURING_BUILD', root.name, 'consistent source version', root, 'retry same build transaction')
    products = ['index.html', 'docs-data.js', '_run/dispatch.json', '_run/review.json', '_run/task-reviews.json', '_MOC.md']
    delivery = manifest(root, products)
    delivery['deliveryMode'] = delivery_mode
    write_json(root / '_run/build-manifest.json', delivery)
    for line in runtime_drift(root):
        print('[生成器] ' + line)
    try:
        import constraint_ledger
        pres = read_json(root / '_run/presentation.json', {})
        rules = (pres.get('handoff') or {}).get('ruleRegistry') or [] if isinstance(pres, dict) else []
        ledger_report = constraint_ledger.report(root, data['tasks'], rules)
        if ledger_report['unassigned']:
            print('[约束台账] 未分配 %d 句（执行 maintain_docs.py <docs> constraints 查看，不阻断构建）' % len(ledger_report['unassigned']))
    except Exception:
        pass
    from workflow_data import prune_transactions
    prune_transactions(root)
    return report


def build(root, selected=None, delivery_mode='formal', transaction_id=None):
    if delivery_mode not in ('formal', 'draft'):
        raise ValueError('delivery mode must be formal or draft')
    transaction_id = transaction_id or ('build-' + digest({'source': source_version(root), 'compiler': compiler_hash(),
                                                         'tasks': sorted(selected or []), 'mode': delivery_mode})[:24])
    project = Path(resolve_roots(root)['projectRoot'])
    return mutate_transaction(root, transaction_id, lambda: _build(root, selected, delivery_mode), owned=BUILD_OUTPUTS,
                              extra_paths=[project / 'AGENTS.md', project / 'CLAUDE.md'])


def source_contents(root):
    return {name: (root / name).read_text(encoding='utf-8-sig') for name in input_hashes(root)}


def baseline_path(root, patch):
    return root / '_run/patch-baselines' / (patch + '.json')


def patch_baseline(root, record):
    """The full baseline of a patch: this machine's snapshot, or the copy embedded in a record written before 2.1.0."""
    local = read_json(baseline_path(root, record['id']))
    if local and local.get('baseline', {}).get('sourceVersion') == record.get('baselineSourceVersion', local['baseline'].get('sourceVersion')):
        return local
    if record.get('baseline'):
        return {'baseline': record['baseline'], 'baselineDispatch': record.get('baselineDispatch'),
                'sourceContents': record.get('sourceContents', {})}
    raise WorkflowError('PATCH_BASELINE_MISSING', record['id'], 'baseline snapshot taken by begin on this machine',
                        baseline_path(root, record['id']), 'finish the patch in the checkout where it began, or begin a new patch')


def begin(root, args):
    path = patch_path(root, args.patch)
    old = read_json(path)
    if old:
        check_branch(root, old)
        if old.get('task') != args.task or old.get('pr') != args.pr:
            raise ValueError('补丁 ID 已被另一个任务或 PR 使用')
        print('沿用已存在补丁，状态：' + old['status'])
        return 0
    data, current = state(root)
    if args.task not in current['contracts']:
        raise ValueError('未知任务 ' + args.task)
    # 不替用户改正文；先留当前版本，使后续 diff 可恢复并追溯。
    dispatch = read_json(root / '_run/dispatch.json')
    # The tracked record names the baseline by hashes. The baseline itself (every contract context, the whole
    # dispatch package, every source text) is needed until sync has computed the changes, and stays on this machine.
    record = {'schemaVersion': SCHEMA_VERSION, 'id': args.patch, 'task': args.task, 'pr': args.pr, **git_info(root),
              'reason': args.reason, 'created': now(), 'status': 'prepared', 'compilerVersion': compiler_hash(),
              'baselineHashes': {task: contract['hash'] for task, contract in current['contracts'].items()},
              'baselineSourceVersion': current['sourceVersion'], 'baselineDispatchHash': digest(dispatch) if dispatch else None,
              'sourceInputs': input_hashes(root), 'affected': [args.task], 'verifiedTasks': []}
    write_json(baseline_path(root, args.patch), {'schemaVersion': SCHEMA_VERSION, 'id': args.patch, 'baseline': current,
                                                 'baselineDispatch': dispatch, 'sourceContents': source_contents(root)})
    write_json(path, record)
    marker(root)
    print('补丁基线已保存：' + str(path))
    print('现在在原分支修正对应源条款和任务配置，然后运行 sync --patch ' + args.patch)
    return 0


def changed_fields(old, new):
    """两份契约上下文逐字段比对；sections 再细到文件，报「哪个共享章节变了」而不只是「sections 变了」。"""
    old_ctx = (old or {}).get('context') or {}
    new_ctx = (new or {}).get('context') or {}
    fields = []
    for key in sorted(set(old_ctx) | set(new_ctx)):
        if key == 'compiler':
            continue
        if old_ctx.get(key) == new_ctx.get(key):
            continue
        if key == 'sections':
            a, b = old_ctx.get(key) or {}, new_ctx.get(key) or {}
            files = sorted(name for name in set(a) | set(b) if a.get(name) != b.get(name))
            fields.append('sections:' + ','.join(files))
        else:
            fields.append(key)
    if (old or {}).get('hash') != (new or {}).get('hash') and not fields:
        fields.append('providers')
    return fields


def describe_fields(fields):
    if not fields:
        return '上游契约变化'
    if len(fields) == 1 and fields[0].startswith('sections:'):
        return '仅共享章节 ' + fields[0][len('sections:'):].replace(',', '、') + ' 变化'
    names = {'providers': '前置任务契约变化', 'task': '19 节任务行', 'edges': '13 节边界行', 'effectivePaths': '有效范围',
             'definition': 'task-contracts.json 条目', 'architecture': '架构约定', 'design': '视觉方向',
             'handoff': 'handoff 配置', 'skills': '点名技能', 'wiring': '接线注册点'}
    return '、'.join('共享章节 ' + f[len('sections:'):].replace(',', '、') if f.startswith('sections:') else names.get(f, f)
                    for f in fields)


def _sync(root, args):
    path = patch_path(root, args.patch)
    record = read_json(path)
    if not record:
        raise ValueError('补丁不存在；改源之前先 begin 保存基线')
    check_branch(root, record)
    _, current = state(root)
    if record.get('schemaVersion') != SCHEMA_VERSION:
        raise WorkflowError('MIGRATION_REQUIRED', args.patch, 'schemaVersion=2', path, 'migrate then retry sync')
    snapshot = patch_baseline(root, record)
    before = snapshot['baseline']['contracts']
    after = current['contracts']
    split_path = root / '_run/split-reviews' / (args.patch + '.json')
    split_review = read_json(split_path)
    added = set(after) - set(before)
    replacing = record['task'] not in after and len(added) > 1
    if replacing or split_review is not None:
        if not split_review or not split_review.get('assessment', {}).get('splitAuthorized'):
            raise WorkflowError('SPLIT_REVIEW_REQUIRED', record['task'], 'authorized semantic split and coverage/cost record', split_path,
                                'assess-split --patch ' + args.patch + ' --input JSON --transaction ID; retry sync')
        if split_review['originalContractHash'] != before[record['task']]['hash']:
            raise WorkflowError('SPLIT_SOURCE_CHANGED', record['task'], 'reviewed baseline contract', split_path, 'repeat assess-split on current baseline')
        for task, expected_hash in split_review['childContextHashes'].items():
            if task not in after or digest(after[task]['context']) != expected_hash:
                raise WorkflowError('SPLIT_CANDIDATE_CHANGED', task, 'reviewed child context', split_path, 'repeat assess-split; retry sync')
    # A baseline taken before 2.1.0 carries hashes of the earlier algorithm; compare those with their current equivalent.
    same_algorithm = any('legacyHash' in contract for contract in before.values())
    current_hash = 'hash' if same_algorithm else 'legacyHash'
    affected = sorted(tid for tid in set(before) | set(after)
                      if before.get(tid, {}).get('hash') != after.get(tid, {}).get(current_hash))
    # 当前任务始终保留续接记录；依赖供应者改变会由契约哈希传播到消费者。
    affected = sorted(set(affected) | {record['task']})
    # 已完成的同版本同步可复用；不要重复让已落地成果回到待复验。
    if (record.get('sourceVersion') == current['sourceVersion']
            and record.get('status') in ('synced', 'verified') and not stale_reasons(root)):
        print('该补丁已同步到当前版本，继续原 PR，无需重复构建。')
        return 0
    record.update(status='syncing', affected=affected, sourceVersion=current['sourceVersion'])
    current_contents = source_contents(root)
    prior_contents = snapshot.get('sourceContents', {})
    record['sourceChanges'] = {name: {'before': prior_contents.get(name), 'after': current_contents.get(name)}
        for name in sorted(set(prior_contents) | set(current_contents))
        if prior_contents.get(name) != current_contents.get(name)}
    record['changes'] = {tid: {'before': before.get(tid), 'after': after.get(tid)} for tid in affected}
    write_json(path, record)
    marker(root)
    needs = read_json(root / '_run/revalidation.json', {})
    progress = build_docs.progress_state(str(root))
    flagged = {}
    for tid in affected:
        if tid in after and progress.get(tid) in ('done', 'doing', 'review'):
            fields = changed_fields(before.get(tid), after.get(tid))
            entry = needs.get(tid) or {}
            history = list(entry.get('patches') or [])
            if 'patch' in entry and 'patches' not in entry:
                raise WorkflowError('MIGRATION_REQUIRED', tid, 'versioned revision history', root / '_run/revalidation.json', 'migrate then retry sync')
            history.append({'patch': args.patch, 'sourceVersion': current['sourceVersion'], 'changedFields': fields})
            needs[tid] = {'contractHash': after[tid]['hash'], 'patches': history,
                          'previousStatus': entry.get('previousStatus', progress[tid])}
            if progress[tid] == 'done':
                flagged[tid] = fields
    write_json(root / '_run/revalidation.json', needs)
    update_contract_hashes(root, {task: after[task]['hash'] for task in affected if task in after})
    snapshot = read_json(root / '_run/runtime-state.json')
    if snapshot and snapshot.get('factRecord', {}).get('path'):
        rebuild_runtime(root, Path(snapshot['factRecord']['path']).stem)
    record.update(status='synced')
    write_json(path, record)
    try:
        report = build(root, set(affected) & set(after))
    except Exception as exc:
        record.update(status='failed', error=str(exc))
        write_json(path, record)
        marker(root)
        raise
    record.update(status='synced', synced=now())
    record.pop('error', None)
    write_json(path, record)
    marker(root)
    dispatch = read_json(root / '_run/dispatch.json', {}).get('tasks', {})
    lines = ['# 文档补丁 ' + args.patch, '', '任务：' + record['task'],
             '原分支：' + str(record.get('branch')), '原 PR：' + str(record.get('pr')),
             '依据：' + record['reason'], '', '## 差异与复验范围', '']
    for tid in affected:
        old = before.get(tid, {}).get('context', {})
        new = after.get(tid, {}).get('context', {})
        fields = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
        lines.append('- ' + tid + '：' + ('、'.join(fields) if fields else '上游契约变化或本次审查目标'))
    for name, change in record.get('sourceChanges', {}).items():
        delta = '\n'.join(difflib.unified_diff((change['before'] or '').splitlines(),
                         (change['after'] or '').splitlines(), fromfile='before/' + name, tofile='after/' + name, lineterm=''))
        lines += ['', '### ' + name, '', '````diff', delta, '````']
    lines += ['', '新旧任务契约在同名 JSON 的 changes、源条款在 sourceChanges。只复验变化及其影响，不重新初始化分支。', '',
              '## 原任务续做', '', dispatch.get(record['task'], {}).get('resume', '任务已移除，保留 PR 历史并裁定收尾。')]
    write_text(path.with_suffix('.md'), '\n'.join(lines) + '\n')
    print('已同步，待真实复核：' + ', '.join(affected))
    print('显式导出证据：export-evidence --task ' + record['task'])
    print('原 PR：' + str(record.get('pr')) + '；不重新派发整任务。')
    if flagged:
        print('已落地任务被标为待复验（交接台显示「已落地·待复验」，不锁下游）：')
        for tid, fields in sorted(flagged.items()):
            print('  ' + tid + '：' + describe_fields(fields))
        print('  复验：交接台点该行「审查」得到复验提示词；核对后 verify --task <ID> --evidence <JSON>，'
              '再 python "' + (root / '_run/build_docs.py').as_posix() + '" "' + root.as_posix() + '" --landed <ID> 清除标记。')
    # 旧项目的无关契约缺口不阻止当前补丁提交，但不能把该任务错误当作通过。
    target_blocks = [i for i in report.items if i['level'] == 'BLOCK' and
                     (not i.get('taskIds') or record['task'] in i.get('taskIds', []))]
    return 1 if target_blocks else 0


def _verify(root, args):
    tasks = [args.task] if args.task else [t.strip() for t in (getattr(args, 'tasks', '') or '').split(',')]
    if not tasks or any(not t for t in tasks) or len(tasks) != len(set(tasks)):
        raise ValueError('须提供不重复的任务 ID')
    if args.patch and len(tasks) != 1:
        raise ValueError('补丁复核只接受单个任务')
    _, checked = state(root)
    unknown = [t for t in tasks if t not in checked['contracts']]
    if unknown:
        raise ValueError('未知任务 ' + '、'.join(unknown))
    report = review.review(str(root))
    blockers = [i for i in report.items if i['level'] == 'BLOCK' and
                (not i.get('taskIds') or any(t in i.get('taskIds', []) for t in tasks))]
    if blockers:
        raise ValueError('任务尚有阻断：' + '; '.join(i['msg'] for i in blockers))
    submitted = read_json(Path(args.evidence), {})
    items = {}
    for task in tasks:
        item = (submitted.get('tasks') or {}).get(task, {})
        if submitted.get('scope') != 'task-contract' or item.get('contractHash') != checked['contracts'][task]['hash']:
            raise ValueError(task + '：证据的范围或任务契约版本不匹配；先读取 status 的当前版本')
        evidence = item.get('evidence')
        verdict = item.get('verdict')
        if (verdict not in ('pending', 'pass', 'revise') or not isinstance(evidence, list)
                or (verdict in ('pass', 'revise') and not evidence)
                or not all(isinstance(x, str) and x.strip() and x.strip().lower() not in ('todo', 'none', 'pending') for x in evidence)):
            raise ValueError(task + '：结论必须为pending/pass/revise；pass和revise必须提供真实证据')
        if verdict in ('pass', 'revise') and not all(evidence_located(x) for x in evidence):
            raise ValueError(task + '：每条证据要指到可核对的位置：文件（可带 :行号）、章节或条目编号、命令加退出码、URL 之一')
        items[task] = item
    # 全部前置验证完成后才写复核记录，错误参数不得留下半份通过。
    record, path = None, None
    if args.patch:
        path = patch_path(root, args.patch)
        record = read_json(path)
        if not record or record['status'] not in ('synced', 'verified'):
            raise ValueError('先完成该补丁 sync，再登记复核')
        check_branch(root, record)
        if record.get('sourceVersion') != checked['sourceVersion']:
            raise ValueError('补丁之后源又变了；先 sync 当前版本')
        passed = {task for task, item in items.items() if item['verdict'] == 'pass'}
        record['verifiedTasks'] = sorted((set(record.get('verifiedTasks', [])) - set(tasks)) | passed)
        record['status'] = 'verified' if record['task'] in record['verifiedTasks'] else 'synced'
    records = read_json(root / '_run/task-reviews.json', {})
    old_records = dict(records)
    reviewed = now()
    for task, item in items.items():
        if task in old_records:
            previous = old_records[task]
            old_id = previous.get('recordId') or digest({'taskId': task, 'record': previous})
            old_history = {'taskId': task, 'recordId': old_id, **previous}
            old_path = root / '_run/review-history' / (task + '.' + old_id + '.json')
            if old_path.exists():
                merge_evidence([read_json(old_path)], [old_history])
            else:
                write_json(old_path, old_history)
        records[task] = {**item, 'scope': 'task-contract', 'reviewed': reviewed, 'compiler': compiler_hash()}
        record_id = digest({'taskId': task, 'contractHash': item['contractHash'], 'verdict': item['verdict'], 'evidence': item['evidence']})
        history_path = root / '_run/review-history' / (task + '.' + record_id + '.json')
        historical = {'taskId': task, 'contractHash': item['contractHash'], 'recordId': record_id, **records[task]}
        existing = read_json(history_path)
        if existing:
            historical['reviewed'] = existing['reviewed']
            merge_evidence([existing], [historical])
            records[task]['reviewed'] = existing['reviewed']
        else:
            write_json(history_path, historical)
    write_json(root / '_run/task-reviews.json', records)
    # 文档契约复核不冒充代码通过；revalidation 由代码验收后的 --landed 消除。
    try:
        build(root, set(tasks))
    except Exception:
        write_json(root / '_run/task-reviews.json', old_records)
        raise
    if record:
        write_json(path, record)
    marker(root)
    print('已登记任务契约结论：' + '、'.join(task + '=' + item['verdict'] for task, item in items.items()))
    return 0


def sync(root, args):
    project = Path(resolve_roots(root)['projectRoot'])
    return mutate_transaction(root, 'sync-' + args.patch, lambda: _sync(root, args),
        owned=BUILD_OUTPUTS + ['_run/patches/' + args.patch + '.json', '_run/patches/' + args.patch + '.md', '_run/revalidation.json', '_run/task-bindings/', '_run/task-local.json'],
        extra_paths=[project / 'AGENTS.md', project / 'CLAUDE.md'])


def verify(root, args):
    submitted = read_json(Path(args.evidence), {})
    project = Path(resolve_roots(root)['projectRoot'])
    return mutate_transaction(root, 'verify-' + digest(submitted)[:24], lambda: _verify(root, args),
        owned=BUILD_OUTPUTS + ['_run/task-reviews.json', '_run/review-history/', '_run/patches/'],
        extra_paths=[project / 'AGENTS.md', project / 'CLAUDE.md'])


def status(root, args):
    data, checked = state(root)
    report = review.review(str(root))
    checks = readiness(root, checked, report.items)
    if args.task and args.task not in checks:
        raise ValueError('未知任务 ' + args.task)
    ids = [args.task] if args.task else sorted(checks)
    result = {'sourceVersion': checked['sourceVersion'], 'stale': stale_reasons(root),
              'runtimeDrift': runtime_drift(root),
              'tasks': {tid: checks[tid] for tid in ids}}
    result['runtime'] = read_runtime(root, ids)
    result['evidenceExport'] = 'export-evidence' + (' --task ' + args.task if args.task else '')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    for line in result['runtimeDrift']:
        print('[生成器] ' + line, file=sys.stderr)
    return 0 if all(checks[t]['ready'] for t in ids) and not result['stale'] and not result['runtimeDrift'] else 1


def _section_rows(root, only=None):
    """[(section number, file, [(heading line, heading, own text)])] for the sections of the specification."""
    import read_context
    from handoff_contract import section_catalog
    rows = []
    for item in section_catalog(root)['sections']:
        if only is None or item['num'] == only:
            rows.append((item['num'], item['file'], read_context.segments((root / item['file']).read_text(encoding='utf-8-sig'))))
    return rows


def outline(root, args):
    """Read-only. The headings of each section with the size of their own text and the tasks that cite them: what a
    task definition can name in sectionRefs as {"section": N, "block": heading}."""
    contracts = state(root)[1]['contracts']
    cited = {}
    for task, contract in contracts.items():
        for reference in contract['context'].get('sectionRefs', []):
            cited.setdefault((reference['path'], reference['block']), []).append(task)
    report = [{'section': number, 'path': path, 'blocks': [{'block': title, 'characters': len(text), 'citedBy': sorted(cited.get((path, title), []))}
                                                           for _, title, text in parts]}
              for number, path, parts in _section_rows(root, args.section)]
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


def suggest_refs(root, args):
    """Read-only. Sub-sections whose text names something the task's contract names: the task, its module, its boundaries,
    its interface paths, its files, the capabilities it provides or requires. A starting point for sectionRefs; a person
    or the S5 session decides what is cited."""
    data, checked = state(root)
    contract = checked['contracts'].get(args.task)
    task = next((item for item in data['tasks'] if item['id'] == args.task), None)
    if contract is None or task is None:
        raise ValueError('TASK_UNKNOWN: ' + args.task)
    context = contract['context']
    definition = context.get('definition') or {}
    paths = [path for path in context.get('effectivePaths') or [] if not path.endswith('/')]
    names = ([args.task, task.get('module')] + list(task.get('edges') or [])
             + [item.get('path') for item in context.get('interfaces') or [] if item.get('path') and item.get('path') != '/']
             + paths + [path.rsplit('/', 1)[-1] for path in paths if '.' in path.rsplit('/', 1)[-1]]
             + list(definition.get('provides') or []) + [item.get('capability') for item in definition.get('requires') or [] if isinstance(item, dict)])
    names = [name for name in dict.fromkeys(names) if name]
    current = {(reference['path'], reference['block']) for reference in context.get('sectionRefs', [])}
    found = []
    for number, path, parts in _section_rows(root):
        sub_hits = []
        head_hit = None
        for idx, (_, title, text) in enumerate(parts):
            hits = [name for name in names if re.search(r'(?<![A-Za-z0-9_-])' + re.escape(name) + r'(?![A-Za-z0-9_-])', title + '\n' + text)]
            if hits:
                row = {'section': number, 'block': title, 'characters': len(text), 'names': hits, 'cited': (path, title) in current}
                if idx == 0 and len(parts) > 1:
                    head_hit = row
                else:
                    sub_hits.append(row)
        found.extend(sub_hits if sub_hits else ([head_hit] if head_hit else []))
    print(json.dumps({'task': args.task, 'names': names, 'suggested': found,
                      'sectionRefs': [{'section': row['section'], 'block': row['block']} for row in found]}, ensure_ascii=False, indent=1))
    return 0


def constraints(root, args):
    """Report the normative sentences of sections 09, 10 and 12-18 and where the ledger sends each; with --draft add the
    missing ones to the ledger, without a destination. A reminder: nothing here blocks a build or a stage."""
    import constraint_ledger
    data, _ = state(root)
    tasks = [task for task in data['tasks'] if not task.get('repair')]
    rules = ((read_json(root / '_run/presentation.json', {}) or {}).get('handoff') or {}).get('ruleRegistry') or []
    if args.draft:
        if not args.transaction:
            raise ValueError('constraints --draft 需要 --transaction ID')
        _validate_id(args.transaction)
        ledger, added = constraint_ledger.draft(root, tasks, rules)
        if added:
            atomic_publish(root, args.transaction, {root / constraint_ledger.LEDGER: encode(ledger)})
        print(json.dumps({'status': 'drafted' if added else 'unchanged', 'ledger': constraint_ledger.LEDGER, 'added': added,
                          'next': '给每条写 disposition（acceptance/rule/invariant/not-applicable）与 target 或 reason'}, ensure_ascii=False, indent=1))
        return 0
    print(json.dumps(constraint_ledger.report(root, tasks, rules), ensure_ascii=False, indent=1))
    return 0


def checkpoints(root, args):
    """Show the wrap-up units in effect and where each wrap-up record belongs; with --pin write them into presentation.json.

    Pinned units keep their IDs and members when dependencies change. A project that already has wrap-up records is
    pinned by its dependency layers, so batch numbers and repair-task IDs stay what they are; a project without
    records gets the default units. Tasks the pinned list does not name are added as one more unit.
    """
    _, sections = build_docs.collect(str(root))
    tasks = [task for task in build_docs.extract(sections)['tasks'] if not task.get('repair')]
    records = build_docs.read_batch_records(str(root))
    path = root / '_run/presentation.json'
    presentation = require_schema(read_json(path, {}), path)
    handoff = presentation.get('handoff') or {}

    def view(setting):
        groups, names = build_docs.task_groups(tasks, setting)
        units = [{'id': name, 'batch': number + 1, 'tasks': [task['id'] for task in tasks if groups.get(task['id']) == number]} for number, name in enumerate(names)]
        homes = {name: build_docs.record_home(record, groups, names) for name, record in records.items()}
        return units, homes

    pinned = bool(handoff.get('checkpoints'))
    units, homes = view(handoff)
    listed = {task for item in (handoff.get('checkpoints') or []) for task in item.get('tasks', [])}
    report = {'status': 'ok', 'pinned': pinned, 'checkpoints': units,
              'records': [{'record': name, 'checkpoint': None if home is None else units[home]['id'], 'tasks': records[name]['tasks']} for name, home in sorted(homes.items())],
              'unmatchedRecords': sorted(name for name, home in homes.items() if home is None),
              'unassignedTasks': [task['id'] for task in tasks if task['id'] not in listed] if pinned else []}
    if not args.pin:
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0
    if not args.transaction:
        raise ValueError('checkpoints --pin 需要 --transaction ID')
    _validate_id(args.transaction)
    if pinned and (args.layers or args.chunks):
        raise ValueError('CHECKPOINTS_ALREADY_PINNED：检查点已经固定。要改分组，直接编辑 presentation.json 的 handoff.checkpoints；不带 --layers/--chunks 再执行一次只补上未写入的任务')
    if pinned:
        wanted = [dict(item) for item in handoff['checkpoints']]
        if report['unassignedTasks']:
            wanted.append({'id': units[-1]['id'], 'tasks': report['unassignedTasks']})
    elif args.layers or (records and not args.chunks):
        wanted = build_docs.layer_checkpoints(tasks)
    else:
        wanted = build_docs.default_checkpoints(tasks)
    # A record keeps its batch number: repair-task IDs and their source batch are written with it.
    after_units, after = view({'checkpoints': wanted})
    moved = sorted(name for name, home in homes.items() if home is not None and after.get(name) != home)
    if moved:
        raise ValueError('CHECKPOINT_PIN_CONFLICT：这样固定后，收口记录 %s 不再属于原来的批次。已有收口记录的项目用 --layers 固定' % '、'.join(moved))
    if handoff.get('checkpoints') == wanted:
        print(json.dumps(dict(report, status='unchanged'), ensure_ascii=False, indent=1))
        return 0
    presentation.setdefault('handoff', {})['checkpoints'] = wanted
    atomic_publish(root, args.transaction, {path: encode(presentation)})
    print(json.dumps({'status': 'pinned', 'checkpoints': after_units, 'next': 'build'}, ensure_ascii=False, indent=1))
    return 0


def workspace(root, args):
    """Report declared task/window ownership; cleanup requires current verified clearance."""
    project = project_root(root)
    listed = subprocess.run(['git', '-C', str(project), 'worktree', 'list', '--porcelain'],
                            capture_output=True, text=True, encoding='utf-8')
    if listed.returncode:
        raise WorkflowError('WORKTREE_QUERY_FAILED', project.name, listed.stderr.strip(), project, 'workspace')
    active = {path_key(line[len('worktree '):].strip()) for line in listed.stdout.splitlines() if line.startswith('worktree ')}
    runtime = read_runtime(root)
    # Stored paths are relative to the main checkout; read_identities resolves them and keeps the stored form beside them.
    from workflow_state import main_checkout, read_identities
    bindings = read_identities(root)
    main = main_checkout(root)

    def resolved(path):
        return os.path.normpath(os.path.join(main, path))
    windows_path = root / '_run/window-bindings.json'
    windows = read_json(windows_path, {'schemaVersion': SCHEMA_VERSION, 'windows': {}})
    require_schema(windows, windows_path)
    owners = []
    for task, binding in bindings['tasks'].items():
        entry = runtime.get('tasks', {}).get(task, {})
        for kind, field in (('task-worktree', 'worktree'), ('task-planning', 'planning')):
            if binding.get(field):
                owners.append({'owner': task, 'kind': kind, 'path': binding.get(field + 'Relative', binding[field]),
                               'status': entry.get('status', 'unknown'), 'registered': path_key(binding[field]) in active})
    for window, binding in windows.get('windows', {}).items():
        tasks = binding.get('tasks')
        if not isinstance(tasks, list) or not tasks:
            raise WorkflowError('WINDOW_BINDING_INCOMPLETE', window, 'task sequence', windows_path, 'complete window binding; workspace')
        statuses = [runtime.get('tasks', {}).get(task, {}).get('status', 'unknown') for task in tasks]
        for kind, field in (('window-worktree', 'worktree'), ('window-planning', 'planning')):
            if binding.get(field) and (os.path.isabs(binding[field]) or re.match('^[A-Za-z]:', binding[field]) or chr(92) in binding[field]):
                raise WorkflowError('PATH_MIGRATION_REQUIRED', window, field + ' relative to the main checkout', windows_path,
                                    'node DOCS/_run/run.js maintain_docs.py DOCS migrate --root PROJECT --transaction ID')
            if binding.get(field):
                owners.append({'owner': window, 'tasks': tasks, 'kind': kind, 'path': binding[field],
                               'status': 'done' if all(status == 'done' for status in statuses) else 'occupied',
                               'registered': path_key(resolved(binding[field])) in active})
    for owner in owners:
        owner['cleanup'] = 'blocked'
        owner['reason'] = ('RUNTIME_STALE' if runtime['status'] != 'current' else
                           'OWNER_ACTIVE' if owner['status'] != 'done' else 'CLEANUP_CLEARANCE_REQUIRED')
    print(json.dumps({'projectRoot': str(project), 'runtimeStatus': runtime['status'], 'owners': owners,
                      'cleanupRequirements': ['verified main checkout', 'released processes', 'MERGED task facts',
                                              'zero open dependencies', 'completed window sequence for window ownership']},
                     ensure_ascii=False, indent=2))
    return 0 if runtime['status'] == 'current' else 1


def path_key(p):
    """比较用的路径键：WSL 在 git worktree list 里留下的 /mnt/d/x 与 Windows 的 D:/x 是同一个目录。"""
    s = str(p).replace('\\', '/')
    m = re.match(r'^/mnt/([a-zA-Z])/(.*)$', s)
    if m:
        s = m.group(1).upper() + ':/' + m.group(2)
    try:
        s = Path(s).resolve().as_posix()
    except OSError:
        pass
    return s.rstrip('/').lower()


def project_root(root):
    return Path(resolve_roots(root)['projectRoot'])


def migrate(root, args):
    if args.draft_input:
        from workflow_data import migration_draft
        target = Path(args.draft_input)
        if target.exists():
            raise ValueError('migrate：' + str(target) + ' 已存在；换一个文件名，草稿不覆盖已有文件')
        draft = migration_draft(root, args.root)
        if draft is None:
            print(json.dumps({'status': 'pass', 'draft': None, 'next': 'migrate --root PROJECT --transaction ID（这个项目不需要迁移输入）'}, ensure_ascii=False, indent=2))
            return 0
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(draft, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({'status': 'draft', 'draft': str(target), 'review': draft['review'],
                          'next': '核对草稿并删除 "draft" 键后：migrate --root PROJECT --transaction ID --input ' + str(target)}, ensure_ascii=False, indent=2))
        return 0
    if not args.transaction:
        raise ValueError('migrate：需要 --transaction ID')
    result = migrate_project(root, args.root, args.transaction, read_json(Path(args.input), {}) if args.input else {})
    # The manifest keeps the bytes of every replaced file; the console gets what changed and what to run next.
    summary = {key: result[key] for key in ('status', 'id', 'layout', 'taskIds') if key in result}
    summary['outputs'] = sorted(result.get('outputs', {}))
    summary['manifest'] = '_run/migrations/' + args.transaction + '.json'
    summary['next'] = ['build', 'refresh-runtime --transaction ID（有任务绑定时）', '提交迁移改动的入库文件（含删除 _run/task-bindings.json）；在途的任务工作树各自重装工具并执行同一条 migrate',
                       '在途分支与主干合并或 rebase 时绑定文件冲突：resolve-bindings']
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def refresh(root, args):
    for archive_path in getattr(args, 'archive', None) or []:
        restore_control(root, archive_path, args.transaction)
    print(json.dumps(refresh_runtime(root, args.transaction), ensure_ascii=False, indent=2))
    return 0


def confirm_revalidation(root, args):
    _validate_id(args.transaction)
    _, analysis = state(root)
    contract = analysis['contracts'].get(args.task)
    runtime = read_runtime(root, [args.task])
    current = runtime['tasks'][args.task]
    records = read_code_reviews(root)['records']
    evidence = next((record for record in records if record['recordId'] == args.record), None)
    needs_path = root / '_run/revalidation.json'
    needs = read_json(needs_path, {})
    entry = needs.get(args.task)
    if not contract or runtime['status'] != 'current' or current.get('githubState') != 'MERGED':
        raise WorkflowError('REVALIDATION_RUNTIME_BLOCKED', args.task, 'current contract and MERGED facts', root / '_run/runtime-state.json', 'refresh-runtime; retry confirm-revalidation')
    if (not evidence or evidence['taskId'] != args.task or evidence['contractHash'] != contract['hash']
            or not current.get('reviewHead') or evidence['head'] != current.get('reviewHead')
            or evidence.get('githubHead') != current.get('githubHead') or evidence.get('mergeCommit') != current.get('mergeCommit')
            or evidence['verdict'] != 'pass'):
        raise WorkflowError('REVALIDATION_EVIDENCE_MISMATCH', args.task, 'current task/contract/head pass record', root / '_run/code-reviews.json', 'record current code review; retry confirm-revalidation')
    history_path = root / '_run/revalidation-history.json'
    history = require_schema(read_json(history_path, {'schemaVersion': SCHEMA_VERSION, 'records': []}), history_path)
    previous = next((record for record in history['records'] if record['recordId'] == args.transaction), None)
    if previous:
        if previous['taskId'] != args.task or previous['codeReviewId'] != args.record:
            raise WorkflowError('EVIDENCE_CONFLICT', args.transaction, 'revalidation identity', history_path, 'use original transaction inputs')
        print(json.dumps(previous, ensure_ascii=False, indent=2))
        return 0
    if not entry or entry.get('contractHash') != contract['hash']:
        raise WorkflowError('REVALIDATION_MARKER_MISMATCH', args.task, 'current pending revision marker', needs_path, 'sync current revision; retry confirm-revalidation')
    record = {'recordId': args.transaction, 'taskId': args.task, 'contractHash': contract['hash'],
              'reviewHead': current['reviewHead'], 'githubHead': current['githubHead'], 'mergeCommit': current['mergeCommit'], 'codeReviewId': args.record,
              'revisions': copy.deepcopy(entry.get('patches', [])), 'verifiedAt': now(), 'evidence': evidence['evidence']}
    history['records'].append(record)
    del needs[args.task]
    def publish():
        write_json(history_path, history)
        write_json(needs_path, needs)
        marker(root)
        build(root, {args.task})
        print(json.dumps(record, ensure_ascii=False, indent=2))
        return 0
    project = project_root(root)
    return mutate_transaction(root, derived_id('revalidate-', args.transaction), publish,
        owned=BUILD_OUTPUTS + ['_run/revalidation.json', '_run/revalidation-history.json'],
        extra_paths=[project / 'AGENTS.md', project / 'CLAUDE.md'])


def assess_split_cli(root, args):
    _validate_id(args.transaction)
    revision = read_json(patch_path(root, args.patch))
    if not revision or revision.get('schemaVersion') != SCHEMA_VERSION:
        raise WorkflowError('REVISION_BASELINE_MISSING', args.patch, 'current revision baseline', root / '_run/patches', 'begin before changing task definitions')
    check_branch(root, revision)
    submitted = read_json(Path(args.input))
    required = ('childTaskIds', 'proposal', 'originalPrompts', 'candidatePrompts')
    if not isinstance(submitted, dict) or any(field not in submitted for field in required):
        raise WorkflowError('SPLIT_INPUT_MISSING', revision['task'], required, args.input, 'complete split input')
    _, current = state(root)
    child_ids = submitted['childTaskIds']
    if not isinstance(child_ids, list) or len(child_ids) < 2 or len(set(child_ids)) != len(child_ids):
        raise WorkflowError('SPLIT_CHILDREN_INVALID', revision['task'], 'two or more unique child tasks', args.input, 'provide candidate task IDs')
    children = {}
    for task in child_ids:
        if task not in current['contracts']:
            raise WorkflowError('SPLIT_CHILD_MISSING', task, 'candidate source contract', args.input, 'provide candidate task definition')
        children[task] = current['contracts'][task]['context']
    runtime = read_runtime(root, [revision['task']])
    if runtime['status'] != 'current' or not runtime['tasks'][revision['task']].get('binding'):
        raise WorkflowError('SPLIT_RUNTIME_UNVERIFIED', revision['task'], 'verified source task lifecycle', root / '_run/runtime-state.json', 'refresh-runtime; retry assess-split')
    snapshot = patch_baseline(root, revision)
    original = snapshot['baseline']['contracts'][revision['task']]
    expected_generator = compiler_hash()
    if submitted['originalPrompts'].get('generatorVersion') != expected_generator or submitted['candidatePrompts'].get('generatorVersion') != expected_generator:
        raise WorkflowError('SPLIT_GENERATOR_MISMATCH', revision['task'], expected_generator, args.input, 'generate both bundles with current compiler')
    baseline_dispatch = snapshot.get('baselineDispatch')
    candidate_dispatch = read_json(root / '_run/dispatch.json')
    if (revision.get('compilerVersion') != expected_generator or not baseline_dispatch
            or baseline_dispatch.get('sourceVersion') != snapshot['baseline']['sourceVersion']):
        raise WorkflowError('SPLIT_BASELINE_DISPATCH_REQUIRED', revision['task'], 'same-compiler original dispatch captured before candidate edits',
                            patch_path(root, args.patch), 'generate original draft before begin and assess under that compiler version')
    if not candidate_dispatch or candidate_dispatch.get('sourceVersion') != current['sourceVersion']:
        raise WorkflowError('SPLIT_CANDIDATE_DISPATCH_REQUIRED', revision['task'], 'current generated candidate dispatch',
                            root / '_run/dispatch.json', 'build --mode draft then retry assess-split')
    for provided, actual, ids in ((submitted['originalPrompts'], baseline_dispatch, [revision['task']]),
                                  (submitted['candidatePrompts'], candidate_dispatch, child_ids)):
        measured = {task['id']: task for task in provided.get('tasks', [])}
        if set(measured) != set(ids):
            raise WorkflowError('SPLIT_PROMPT_TASKS_MISMATCH', revision['task'], ids, args.input, 'supply exact original/candidate task set')
        for task in ids:
            exported = actual.get('tasks', {}).get(task)
            if not exported or any(measured[task].get(role) != exported.get(role) for role in ('implementation', 'review')):
                raise WorkflowError('SPLIT_PROMPTS_CHANGED', task, 'exact current-compiler dispatch text', args.input, 'copy measured text from bound dispatch')
    result = assess_split(original['context'], children, submitted['proposal'], submitted['originalPrompts'],
                          submitted['candidatePrompts'], runtime['tasks'][revision['task']]['status'] == 'done')
    record = {'schemaVersion': SCHEMA_VERSION, 'revisionId': args.patch, 'recordId': args.transaction,
              'originalContractHash': original['hash'], 'childContextHashes': {task: digest(context) for task, context in children.items()},
              'inputHash': digest(submitted), 'assessment': result}
    path = root / '_run/split-reviews' / (args.patch + '.json')
    history = root / '_run/split-review-history' / (args.transaction + '.json')
    if history.exists() and read_json(history) != record:
        raise WorkflowError('EVIDENCE_CONFLICT', args.transaction, 'split review record changed', history, 'use new review record ID')
    atomic_publish(root, derived_id('split-review-', args.transaction), {path: encode(record), history: encode(record)})
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0 if result['splitAuthorized'] else 1


def archive(root, args):
    destination = args.destination
    if destination is None:
        # The authority copy lives in the main checkout, at the same place inside the project as these documents.
        from workflow_state import main_checkout
        destination = Path(main_checkout(root)) / resolve_roots(root)['docsRelative']
    print(json.dumps(archive_control(root, args.task, destination, args.transaction), ensure_ascii=False, indent=2))
    return 0


def capture(root, args):
    tasks = [args.task] if args.task else [task.strip() for task in args.tasks.split(',') if task.strip()]
    print(json.dumps(capture_heads(root, tasks, args.transaction), ensure_ascii=False, indent=2))
    return 0


def assemble_review(root, args):
    """The review record of a task's current contract and captured head. The reviewer gives the verdict, the evidence and the
    rework items; the identity (record ID, contract, head, round, and for a landed task its GitHub head and merge commit)
    is what the tools hold."""
    if not args.task or not args.verdict or not args.evidence:
        raise ValueError('record-review：给 --input 文件，或给 --task、--verdict 和至少一个 --evidence')
    from workflow_state import _inputs
    bindings, _ = _inputs(root)
    binding = bindings['tasks'].get(args.task)
    if not binding or not binding.get('head'):
        raise WorkflowError('CODE_REVIEW_HEAD_MISSING', args.task, 'captured head of the reviewed checkout', root / '_run/task-heads.json',
                            'capture-head --task %s --transaction ID; retry record-review' % args.task)
    stored = read_code_reviews(root)['records']
    number = max((item['round'] for item in stored if item['taskId'] == args.task and item['contractHash'] == binding['contractHash']), default=0) + 1
    name = '%s-review-round-%d' % (args.task, number)
    if any(item['recordId'] == name for item in stored):
        name += '-' + binding['contractHash'][:8]      # an earlier contract of this task already used the plain name
    record = {'recordId': name, 'taskId': args.task, 'contractHash': binding['contractHash'], 'head': binding['head'], 'round': number,
              'verdict': args.verdict, 'reworkItems': list(args.rework_item or []), 'evidence': list(args.evidence)}
    entry = read_runtime(root, [args.task]).get('tasks', {}).get(args.task) or {}
    if entry.get('githubState') == 'MERGED':
        record.update(githubHead=binding.get('remoteHead'), mergeCommit=entry.get('mergeCommit'))
    return record


def record_review(root, args):
    if args.input:
        if not args.transaction:
            raise ValueError('record-review --input 需要 --transaction ID')
        record, transaction = read_json(Path(args.input)), args.transaction
    else:
        record = assemble_review(root, args)
        transaction = args.transaction or record['recordId']
    result = record_code_review(root, record, transaction)
    if not args.input:
        result = dict(result, round=record['round'], head=record['head'], contractHash=record['contractHash'])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def _git_text(tree, *arguments):
    done = subprocess.run(['git', '-C', str(tree), *arguments], capture_output=True, text=True, encoding='utf-8', errors='replace')
    return done.stdout.strip() if done.returncode == 0 else None


def finish(root, args):
    """Read-only. What the tools already know about a finished round of a task, printed as the skeleton of its
    verification record: head, diff against the base the task was prepared on, pull request, contract, cited blocks.
    The session checks it, copies it into the verification block and adds the checks it ran and its judgment."""
    import read_context
    from workflow_data import uncommitted_paths
    from workflow_state import _inputs
    bindings, _ = _inputs(root)
    binding = bindings['tasks'].get(args.task)
    if not binding:
        raise WorkflowError('TASK_BINDING_MISSING', args.task, 'binding of a prepared task', root / '_run/task-bindings', 'prepare-task --task %s --transaction ID' % args.task)
    tree = project_root(root)
    head = _git_text(tree, 'rev-parse', 'HEAD')
    base = binding.get('baseHead') or _git_text(tree, 'merge-base', 'HEAD', 'origin/' + str(binding.get('baseBranch')))
    dirty = [str(path) for path in uncommitted_paths(tree)]
    entry = read_runtime(root, [args.task]).get('tasks', {}).get(args.task) or {}
    lines = ['VERIFICATION（finish 采集；核对后写入 verification 区块，再补上实际检查与判断）',
             '- HEAD：%s%s' % (head, '' if binding.get('head') == head else '；capture-head 记录的是 %s，先对当前 HEAD 执行 capture-head' % (binding.get('head') or '无'))]
    if binding.get('remoteHead') and binding.get('remoteHead') != head:
        lines.append('- 远端 head：%s（与本地不同：推送后再 capture-head）' % binding['remoteHead'])
    if dirty:
        lines.append('- 未提交改动 %d 处（capture-head 之前要提交）：%s' % (len(dirty), '、'.join(dirty[:8]) + ('…' if len(dirty) > 8 else '')))
    if base and head:
        files = (_git_text(tree, '-c', 'core.quotepath=false', 'diff', '--name-only', base + '..' + head) or '').split('\n')
        files = [name for name in files if name]
        lines.append('- DIFF：%s..%s，%s' % (base[:12], head[:12], _git_text(tree, 'diff', '--shortstat', base + '..' + head) or '没有改动'))
        lines.extend('    ' + name for name in files[:30])
        if len(files) > 30:
            lines.append('    … 共 %d 个文件' % len(files))
    lines.append('- PR：%s%s' % (entry.get('githubState') or binding.get('prState'), '（#%s）' % binding['pr'] if binding.get('pr') else ''))
    lines.append('- CONTRACT：%s' % binding.get('contractHash'))
    try:
        cited = read_context.task_blocks(root, [(args.task, None)])['blocks']
        lines.append('- CONTEXT：' + ('' if cited else '本任务没有引用区块'))
        lines.extend('    ' + read_context.label(block, False) for block in cited)
    except ValueError as exc:
        lines.append('- CONTEXT：读取失败（%s）；按提示词第 1 步重新读取' % exc)
    lines += ['- CHECKS：<实际命令、核验的 head、退出码与 pass/fail/blocked>', '- NEXT：<下一状态与未完成条目>']
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace', newline='\n')
    sys.stdout.write('\n'.join(lines) + '\n')
    return 0


def next_steps(root, args):
    """Print the steps that follow a judgment, as the prompt compiler wrote them: after a review passed (merge check, merge,
    refresh, archive, clean up) or after a bug was fixed (rules, backfill, commit, capture, push). The prompts do not carry
    them. When this documentation root has no compiled steps for the task's current contract, it is built first."""
    def compiled():
        current = state(root)[1]['contracts'].get(args.task)
        if current is None:
            raise ValueError('未知任务 ' + args.task)
        entry = ((read_json(root / '_run/dispatch.json', {}) or {}).get('tasks') or {}).get(args.task) or {}
        return (entry.get('later') or {}).get(args.after) if entry.get('contractHash') == current['hash'] else None
    text = compiled()
    if not text:
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):
            build(root)
        text = compiled()
    if not text:
        raise WorkflowError('NEXT_STEPS_UNAVAILABLE', args.task, '%s 之后的步骤：任务要有已准备的工作树；已落地的任务没有修复步骤' % args.after,
                            root / '_run/dispatch.json', 'prepare-task 或 refresh-runtime 之后重试 next')
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace', newline='\n')
    sys.stdout.write(text + '\n')
    return 0


def prepare(root, args):
    plan = {'parent': {'pr': args.parent_pr} if args.parent_pr else None, 'worktree': args.worktree, 'branch': args.branch,
            'baseBranch': args.base_branch, 'repository': args.repository}
    print(json.dumps(prepare_task(root, args.task, args.transaction, plan), ensure_ascii=False, indent=2))
    return 0


def execution_check(root, args):
    print(json.dumps(verify_execution_binding(root, args.task, args.action, args.through), ensure_ascii=False, indent=2))
    return 0


def bind_pr_command(root, args):
    print(json.dumps(bind_pr(root, args.task, create=args.create), ensure_ascii=False, indent=2))
    return 0


def resolve_bindings_command(root, args):
    print(json.dumps(resolve_bindings(root), ensure_ascii=False, indent=2))
    return 0


def unexpected(exc, command):
    """One line for an error that is not a workflow diagnostic: its type, its message, and where it was raised.

    A KeyError used to be reported as the bare key and an OSError as the operating system's sentence, with
    nothing to say which step failed. UNATTENDED_RUN_DEBUG=1 prints the whole traceback as well.
    """
    import traceback
    frames = traceback.extract_tb(exc.__traceback__)
    inside = [frame for frame in frames if Path(frame.filename).parent == Path(__file__).resolve().parent] or frames
    where = '%s:%d %s' % (Path(inside[-1].filename).name, inside[-1].lineno, inside[-1].name) if inside else '?'
    if os.environ.get('UNATTENDED_RUN_DEBUG'):
        traceback.print_exception(type(exc), exc, exc.__traceback__, file=sys.stderr)
    return 'UNEXPECTED_ERROR: %s 内部错误 %s: %s（位置 %s）；这不是可按提示重试的诊断，带上这一行反馈；设置 UNATTENDED_RUN_DEBUG=1 重跑可看完整回溯' % (
        command, type(exc).__name__, exc, where)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('docs', type=Path)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('build', help='构建并检查已有源')
    p.add_argument('--mode', choices=('formal', 'draft'), default='formal')
    p.add_argument('--transaction')
    p = sub.add_parser('export-evidence', help='显式导出当前契约证据模板，保留已填版本')
    p.add_argument('--task'); p.add_argument('--output')
    p = sub.add_parser('migrate', help='显式迁移统一数据格式')
    p.add_argument('--root', required=True, type=Path); p.add_argument('--transaction')
    p.add_argument('--input', help='明确迁移输入JSON')
    p.add_argument('--draft-input', help='只生成草稿：按旧数据机械推出迁移输入写到这个文件，供人核对；不迁移')
    p = sub.add_parser('refresh-runtime', help='读取绑定GitHub对象并发布状态快照')
    p.add_argument('--transaction', required=True); p.add_argument('--archive', type=Path, nargs='+', help='先导入这些控制归档（可多个）再刷新')
    p = sub.add_parser('archive-control', help='清理任务工作树前将控制证据持久保存到已核验主检出')
    p.add_argument('--task', required=True); p.add_argument('--destination', type=Path, help='主检出的文档根；省略时取 git worktree list 的主检出里同一相对位置'); p.add_argument('--transaction', required=True)
    p = sub.add_parser('confirm-revalidation', help='核验当前已落地任务代码pass证据后完成本次复验')
    p.add_argument('--task', required=True); p.add_argument('--record', required=True); p.add_argument('--transaction', required=True)
    p = sub.add_parser('assess-split', help='评估已保存基线到候选子任务的语义、覆盖与六项成本')
    p.add_argument('--patch', required=True); p.add_argument('--input', required=True); p.add_argument('--transaction', required=True)
    p = sub.add_parser('capture-head', help='代码、回填与静态身份提交后采集本地及远端head，写本机控制记录')
    capture_group = p.add_mutually_exclusive_group(required=True)
    capture_group.add_argument('--task'); capture_group.add_argument('--tasks', help='逗号分隔的任务 ID；全部采集完再刷新一次')
    p.add_argument('--transaction', required=True)
    p = sub.add_parser('record-review', help='追加绑定当前任务契约与head的代码审查记录：给 --task/--verdict/--evidence，身份由工具填写；或给 --input 文件')
    p.add_argument('--input', help='完整的审查记录 JSON；与 --task 二选一'); p.add_argument('--transaction', help='省略时用记录 ID')
    p.add_argument('--task'); p.add_argument('--verdict', choices=('pass', 'rework', 'doc-issue'))
    p.add_argument('--evidence', action='append', help='可定位的依据：文件:行号、章节或 ID、带退出码的命令、URL；可重复')
    p.add_argument('--rework-item', action='append', help='返工条目；可重复')
    p = sub.add_parser('finish', help='只读：打印任务本轮验证记录的骨架（head、diff 统计、PR 状态、契约、CONTEXT 清单）')
    p.add_argument('--task', required=True)
    p = sub.add_parser('next', help='打印提示词不再携带的后段步骤：审查通过后的合并、刷新、归档与清理，或修复缺陷后的回填、提交与推送')
    p.add_argument('--task', required=True); p.add_argument('--after', required=True, choices=('review', 'fix'))
    p = sub.add_parser('prepare-task', help='在主检出执行：创建任务工作树，并在其中写入该任务的绑定文件')
    p.add_argument('--task', required=True); p.add_argument('--transaction', required=True)
    p.add_argument('--parent-pr', type=int, help='本任务接在这个开放 PR 之上；省略时从主干分支起')
    p.add_argument('--worktree', help='工作树路径，相对主检出根；省略时为 ../<repo>-<任务ID小写>')
    p.add_argument('--branch', help='任务分支；省略时为 分支前缀 + 任务ID'); p.add_argument('--base-branch', help='主干分支；省略时取交接配置')
    p.add_argument('--repository', help='owner/repo；省略时取主检出 origin')
    p = sub.add_parser('execution-check', help='派发、提交、合并前核对当前工作树绑定')
    p.add_argument('--task', required=True); p.add_argument('--action', choices=('dispatch', 'submit', 'merge'), required=True)
    p.add_argument('--through', type=int, help='只与 --action merge 一起用：部分合并到栈里的这个 PR 为止')
    p = sub.add_parser('bind-pr', help='在任务工作树执行：把任务已推送分支的开放 PR 写进绑定文件（0 个报 PR_UNCREATED，--create 才创建；多个报 PR_AMBIGUOUS；PR head 须等于本地 HEAD）')
    p.add_argument('--task', required=True); p.add_argument('--create', action='store_true', help='没有开放 PR 时用 gh pr create 创建')
    sub.add_parser('resolve-bindings', help='合并或 rebase 时只解决任务绑定文件的冲突：每个文件取其任务分支的版本；可重复执行')
    p = sub.add_parser('begin')
    p.add_argument('--task', required=True); p.add_argument('--patch', required=True)
    p.add_argument('--pr'); p.add_argument('--reason', required=True)
    p = sub.add_parser('sync'); p.add_argument('--patch', required=True)
    p = sub.add_parser('verify'); task_group = p.add_mutually_exclusive_group(required=True)
    task_group.add_argument('--task'); task_group.add_argument('--tasks', help='逗号分隔的任务 ID；一次验证全部证据并同步一次')
    p.add_argument('--evidence', required=True); p.add_argument('--patch')
    p = sub.add_parser('status'); p.add_argument('--task')
    p = sub.add_parser('compact', help='显式压缩 2.1.0 之前留下的记录；不指定类别不做任何事')
    p.add_argument('--transactions', action='store_true', help='本机的已完成事务日志（不入库）')
    p.add_argument('--patches', action='store_true', help='已完成的补丁记录（入库文件，需要 --transaction）')
    p.add_argument('--archives', action='store_true', help='控制归档里的事务日志（入库文件，需要 --transaction）')
    p.add_argument('--transaction')
    p = sub.add_parser('source-version', help='只读：取得规则来源的当前版本，或核对已登记规则与来源是否一致')
    p.add_argument('--path', help='相对文档根的来源文件'); p.add_argument('--block', help='Markdown 标题，或 JSON 的点路径')
    p.add_argument('--rule', action='append', help='已登记的规则 ID，可重复'); p.add_argument('--all', action='store_true', help='全部已登记规则')
    sub.add_parser('workspace', help='只读显示任务、窗口和planning的绑定占用与清理条件')
    p = sub.add_parser('outline', help='只读：各节的小节标题、字数和引用它的任务，供任务定义的 sectionRefs 引用到小节')
    p.add_argument('--section', type=int, help='只看这一节')
    p = sub.add_parser('suggest-refs', help='只读：列出正文里出现了该任务契约中名字的小节，作为 sectionRefs 的起点')
    p.add_argument('--task', required=True)
    p = sub.add_parser('constraints', help='只读报告：09、10、12–18 节的规范性语句与约束台账给它们的去向；--draft 把未登记的写进台账')
    p.add_argument('--draft', action='store_true', help='把未登记的句子写进 _run/constraint-ledger.json，去向留空')
    p.add_argument('--transaction', help='--draft 的事务 ID')
    p = sub.add_parser('checkpoints', help='显示当前生效的收口检查点与各收口记录的归属；--pin 把它们写进 presentation.json')
    p.add_argument('--pin', action='store_true', help='固定检查点：已有收口记录时按依赖层，否则按默认切块；已固定时只补上未写入的任务')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--layers', action='store_true', help='按依赖层固定（与 3.1.0 之前的批次相同）')
    mode.add_argument('--chunks', action='store_true', help='按默认切块固定：依赖顺序，满 4 个任务或 3 人天就切')
    p.add_argument('--transaction', help='--pin 的事务 ID')
    args = parser.parse_args()
    root = args.docs.resolve()
    if not root.is_dir():
        parser.error('文档目录不存在')
    try:
        if args.command not in ('migrate', 'resolve-bindings', 'source-version', 'compact'):
            # Bindings in the layout of an earlier release, or in both layouts at once, stop every other command here,
            # with the command that fixes it, instead of surfacing later as a stale runtime.
            from workflow_state import require_current_bindings
            require_current_bindings(root)
        if args.command == 'build':
            report = build(root, delivery_mode=args.mode, transaction_id=args.transaction)
            return 1 if report.count(review.BLOCK) else 0
        entry = {'compact': compact, 'suggest-refs': suggest_refs, 'next': next_steps, 'source-version': rule_source_version, 'export-evidence': export_evidence, 'refresh-runtime': refresh, 'execution-check': execution_check, 'prepare-task': prepare, 'record-review': record_review, 'assess-split': assess_split_cli, 'confirm-revalidation': confirm_revalidation, 'capture-head': capture, 'archive-control': archive, 'resolve-bindings': resolve_bindings_command, 'bind-pr': bind_pr_command}.get(args.command)
        return (entry or globals()[args.command])(root, args)
    except ValueError as exc:
        # Diagnostics the caller can act on (WorkflowError is a ValueError) are printed as they are.
        print('维护未完成：' + str(exc), file=sys.stderr)
        return 2
    except (OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print('维护未完成：' + unexpected(exc, args.command), file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
