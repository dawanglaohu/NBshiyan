#!/usr/bin/env python3
"""Install a validated runtime as one recoverable transaction with explicit project roots."""
import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from handoff_contract import VERSION, read_json
from workflow_data import (SCHEMA_VERSION, WorkflowError, atomic_publish, digest, encode, resolve_roots, is_within, control_ignore_changes,
                           project_config, refresh_unchanged)

RUNTIME = ('build_docs.py', 'packjoyu_ledger.py', 'review.py', 'check_stale.py', 'handoff_contract.py',
           'maintain_docs.py', 'compile_prompts.js', 'install_project.py', 'stage.py', 'typesafe_ask.py',
           'density_probe.js', 'style_probe.js', 'reader.css', 'reader.js', 'console.js',
           'workflow_data.py', 'workflow_state.py', 'prompt_engine.js', 'skill_requirements.json', 'skill_registry.py', 'read_context.py', 'github_stack.py', 'run.js', 'constraint_ledger.py', 'bridge.py', 'stage_collab.py', 'review_reply.py')
TESTS = ('test_maintenance.py', 'test_prompt_routing.py', 'test_release_1_2.py', 'test_release_1_3.py',
         'test_release_1_3_tools.py', 'test_stage.py', 'test_release_1_4_contract.py',
         'test_release_1_4_prompts.py', 'test_release_1_4_gate.py', 'test_release_1_5_typesafe.py',
         'test_release_1_6_adjudication.py', 'test_release_1_6_1_tests.py', 'test_release_1_7_density.py',
         'test_release_1_8_entry.py', 'test_release_1_9_stylekit.py', 'test_workflow_data_runtime.py',
         'test_workflow_prompts.py', 'test_unified_contract.py', 'test_judgment_protocol.py', 'test_release_3_4.py', 'test_release_3_6.py', 'test_release_3_7.py', 'test_release_3_8.py', 'test_release_3_9.py', 'test_release_3_9_1.py', 'test_release_3_9_2.py', 'test_release_3_9_3.py', 'test_release_3_9_4.py', 'test_release_3_9_5.py', 'test_release_3_9_6.py', 'test_release_3_9_7.py', 'test_release_3_9_8.py', 'test_release_3_9_9.py', 'test_release_3_9_10.py', 'test_release_3_9_11.py', 'test_release_3_9_12.py', 'test_release_3_9_13.py', 'test_release_3_9_14.py', 'test_release_3_10_0.py', 'test_release_3_10_1.py', 'test_release_3_10_2.py', 'test_release_3_11_0.py', 'test_release_3_11_1.py', 'test_release_3_11_2.py', 'test_release_3_11_3.py')
MANUAL = 'handoff-manual.md'
# What the project's AGENTS.md and CLAUDE.md carry: where the manual is and when to read which section. Every session loads those
# two files whole, so the manual itself stays in <docs>/_run/ and is read when a situation calls for it.
POINTER = 'handoff-pointer.md'
HANDOFF_BEGIN, HANDOFF_END = '<!-- handoff:begin -->', '<!-- handoff:end -->'


def manual_source(source):
    if source.name not in ('scripts', '_run'):
        raise WorkflowError('INSTALL_LAYOUT_INVALID', str(source), 'scripts or _run layout', source, 'use declared skill runtime entry')
    path = source / MANUAL if source.name == '_run' else source.parent / 'references' / MANUAL
    if not path.is_file():
        raise WorkflowError('INSTALL_SOURCE_MISSING', MANUAL, MANUAL, source, 'restore complete source package; retry install')
    return path


def pointer_source(source):
    path = source / POINTER if source.name == '_run' else source.parent / 'references' / POINTER
    if not path.is_file():
        raise WorkflowError('INSTALL_SOURCE_MISSING', POINTER, POINTER, source, 'restore complete source package; retry install')
    return path


def render_manual(template, root, docs):
    pres = read_json(docs / '_run/presentation.json', {}) or {}
    handoff = pres.get('handoff') or {}
    if not isinstance(handoff.get('repo'), str) or not handoff['repo'].strip():
        raise WorkflowError('INSTALL_CONFIG_MISSING', docs.name, 'handoff.repo', docs / '_run/presentation.json',
                            'set repository identity; retry install')
    try:
        docs_path = docs.relative_to(root).as_posix()
    except ValueError:
        docs_path = docs.as_posix()
    values = {'<repo>': handoff['repo'].strip(), '<docs>': docs_path}
    text = template.replace('\r\n', '\n')
    for key, value in values.items():
        text = text.replace(key, value)
    return text.strip() + '\n'


def upsert_handoff(path, block, header):
    if path.exists():
        old = path.read_text(encoding='utf-8-sig')
        begin_count, end_count = old.count(HANDOFF_BEGIN), old.count(HANDOFF_END)
        if begin_count != end_count or begin_count > 1:
            raise WorkflowError('HANDOFF_MARKER_INVALID', path.name, 'single complete handoff block', path, 'repair markers; retry install')
        if begin_count:
            if old.index(HANDOFF_BEGIN) > old.index(HANDOFF_END):
                raise WorkflowError('HANDOFF_MARKER_INVALID', path.name, 'ordered handoff markers', path, 'repair markers; retry install')
            return re.sub(re.escape(HANDOFF_BEGIN) + r'.*?' + re.escape(HANDOFF_END), lambda _: block, old, flags=re.S)
        return old.rstrip() + '\n\n' + block + '\n'
    return header + '\n\n' + block + '\n'


def manual_changes(source, root, docs):
    manual_source(source)                      # the manual must be installable: the pointer sends readers to it
    template = pointer_source(source)
    block = HANDOFF_BEGIN + '\n' + render_manual(template.read_text(encoding='utf-8-sig'), root, docs) + HANDOFF_END
    project = (read_json(docs / '_run/presentation.json', {}) or {}).get('project') or docs.name
    return {root / name: upsert_handoff(root / name, block, '# ' + project).encode('utf-8')
            for name in ('AGENTS.md', 'CLAUDE.md')}


def install_manual(source, root, docs):
    changes = manual_changes(source, root, docs)
    changed = [path.name for path, content in changes.items() if not path.exists() or path.read_bytes() != content]
    atomic_publish(docs, 'install-manual-' + digest({str(path): digest(value) for path, value in changes.items()})[:24],
                   changes, allowed_roots=[root, docs])
    return changed


def _ensure_worktree_local_ignore(project, docs, rel_under_run):
    import subprocess
    run_gi = docs / '_run/.gitignore'
    if run_gi.is_file():
        lines = [ln.strip() for ln in run_gi.read_text(encoding='utf-8-sig', errors='replace').splitlines()]
        if rel_under_run in lines:
            return
    proc = subprocess.run(
        ['git', '-C', str(project), 'rev-parse', '--git-path', 'info/exclude'],
        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return
    exc_p = Path(proc.stdout.strip())
    if not exc_p.is_absolute():
        exc_p = (project / exc_p).resolve()
    try:
        docs_rel = docs.relative_to(project).as_posix()
    except ValueError:
        return
    pat = ('' if docs_rel == '.' else docs_rel + '/') + '_run/' + rel_under_run
    exc_p.parent.mkdir(parents=True, exist_ok=True)
    old = exc_p.read_text(encoding='utf-8', errors='replace') if exc_p.is_file() else ''
    if pat not in [ln.strip() for ln in old.splitlines()]:
        exc_p.write_text((old.rstrip() + ('\n' if old.strip() else '') + pat + '\n'), encoding='utf-8')


def install(docs, root=None, worktree_only=False):
    docs = Path(docs).resolve()
    if not docs.is_dir():
        if root is None:
            raise ValueError('文档目录不存在')
        docs.mkdir(parents=True)
    project = Path(root).resolve() if root is not None else Path(resolve_roots(docs)['projectRoot'])
    if not project.is_dir():
        raise ValueError('明确的项目根不存在')
    target = docs / '_run'
    if not is_within(target.resolve(), docs):
        raise ValueError('_run 必须位于指定文档目录内')
    # P0-1: In linked task/wrapup worktrees that already track `_run/` tools on their branch HEAD,
    # NEVER overwrite tracked `_run/*`, `AGENTS.md`, or `CLAUDE.md` with uncommitted tool upgrades or `tool-backups/`.
    # Only normalize pure CRLF->LF phantom checkouts (identical content) and write gitignored `_run/project-config.json`.
    if worktree_only and (target / 'maintain_docs.py').is_file() and (target / 'run.js').is_file():
        import subprocess
        ac_proc = subprocess.run(
            ['git', '-C', str(project), 'config', '--get', 'core.autocrlf'],
            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10,
        )
        crlf_normalized = []
        if ac_proc.returncode == 0 and ac_proc.stdout.strip().lower() == 'true':
            for rel_t in list(RUNTIME) + ['build_vault.py', 'scan_repo.py', MANUAL, POINTER, 'references/presentation.md'] + ['tests/' + t for t in TESTS]:
                p = target / rel_t
                if p.is_file():
                    raw_b = p.read_bytes()
                    if b'\r\n' in raw_b:
                        p.write_bytes(raw_b.replace(b'\r\n', b'\n'))
                        crlf_normalized.append(p)
        _ensure_worktree_local_ignore(project, docs, 'project-config.json')
        _ensure_worktree_local_ignore(project, docs, 'tool-backups/')
        cfg_bytes = encode(project_config(project, docs))
        cfg_path = target / 'project-config.json'
        if not cfg_path.is_file() or cfg_path.read_bytes() != cfg_bytes:
            pub_id = 'install-wtcfg-' + digest({'project': str(project), 'docs': str(docs)})[:24]
            atomic_publish(docs, pub_id, {cfg_path: cfg_bytes}, allowed_roots=[docs, project])
        (target / 'control-inputs').mkdir(parents=True, exist_ok=True)
        refresh_unchanged(project, crlf_normalized or None)
        return []
    source = Path(__file__).resolve().parent
    # A source checkout and an installed runtime are two explicit package layouts.
    vault = source / 'build_vault.py' if source.name == '_run' else source.parents[1] / 'obsidian-vault/scripts/build_vault.py'
    sources = {name: source / name for name in RUNTIME}
    sources.update({'build_vault.py': vault, 'scan_repo.py': vault.with_name('scan_repo.py'), MANUAL: manual_source(source), POINTER: pointer_source(source)})
    reference_root = source / 'references' if source.name == '_run' else source.parent / 'references'
    sources['references/presentation.md'] = reference_root / 'presentation.md'
    tests_dir = source / 'tests' if source.name == '_run' else source.parent / 'tests'
    for name in TESTS:
        sources['tests/' + name] = tests_dir / name
    vault_test = source / 'tests/test_vault_integrity.py' if source.name == '_run' else vault.parent.parent / 'tests/test_vault_integrity.py'
    sources['tests/test_vault_integrity.py'] = vault_test
    for path in sorted(tests_dir.glob('test_*.py')):
        sources['tests/' + path.name] = path
    contents = {}
    for name, path in sources.items():
        if not path.is_file():
            raise WorkflowError('INSTALL_SOURCE_MISSING', name, str(path), source, 'restore complete source package; retry install')
        dest = target / name
        if not is_within(dest.resolve(), docs):
            raise ValueError('安装目标指向文档目录外：' + str(dest))
        content = path.read_bytes().replace(b'\r\n', b'\n')
        if name.endswith('.py'):
            compile(content, str(path), 'exec')
        elif name.endswith('.json'):
            json.loads(content.decode('utf-8-sig'))
        contents[name] = content
    file_hashes = {name: digest(content) for name, content in contents.items()}
    # S1 installs the tools before presentation.json exists; the manual needs handoff.repo and is rendered by a later install.
    presentation = read_json(docs / '_run/presentation.json', {}) or {}
    repo = (presentation.get('handoff') or {}).get('repo') if isinstance(presentation, dict) else None
    deferred = not (isinstance(repo, str) and repo.strip())
    manuals = {} if deferred else manual_changes(source, project, docs)
    changes = {target / name: content for name, content in contents.items()}
    changed = [name for name, content in contents.items()
               if not (target / name).is_file() or (target / name).read_bytes() != content]
    changes[target / 'project-config.json'] = encode(project_config(project, docs))
    changes[target / 'tool-version.json'] = encode({'schemaVersion': SCHEMA_VERSION, 'version': VERSION,
                                                   'flowVersion': digest(file_hashes), 'files': file_hashes})
    touched = [path.name for path, content in manuals.items() if not path.exists() or path.read_bytes() != content]
    changes.update(manuals)
    changes.update(control_ignore_changes(docs))
    # What is being replaced is part of the identity of an installation. The same release written over files that have
    # drifted since (conflict markers after a merge, a local edit) is new work, not a replay of the earlier journal.
    drifted = {str(path): digest(path.read_bytes()) for path, content in changes.items() if path.is_file() and path.read_bytes() != content}
    publication_id = 'install-' + digest({'files': file_hashes, 'project': str(project), 'docs': str(docs),
                                          'manuals': {path.name: digest(content) for path, content in manuals.items()},
                                          'replaced': drifted})[:24]
    backup = target / 'tool-backups' / publication_id
    for name in changed:
        old = target / name
        if old.is_file():
            changes[backup / name] = old.read_bytes()
    (target / 'control-inputs').mkdir(parents=True, exist_ok=True)
    # Existing unchanged installation is a read/validate operation. New publication records backup and all outputs together.
    actual_changes = {path: content for path, content in changes.items() if not path.is_file() or path.read_bytes() != content}
    if actual_changes:
        atomic_publish(docs, publication_id, changes, allowed_roots=[docs, project])
    # The tools are written with LF. In a checkout made with core.autocrlf=true the same files were checked out with CRLF,
    # and Git would now list every one of them as modified although no content changed.
    refreshed = refresh_unchanged(project, [path for path in changes if path.is_file() and not is_within(path, backup)])
    print('工具已安装：' + str(target))
    print('更新：' + (', '.join(changed) or '无，已是当前版本'))
    print('根绑定：' + str(project) + ' → ' + str(docs))
    if refreshed:
        print('索引已刷新：%d 个文件只是换行符与检出时不同，内容没有变化' % len(refreshed))
    print('交接手册：' + ('推后；presentation.json 写入 handoff.repo 之后重跑本命令渲染' if deferred
                     else ', '.join(touched) if touched else '当前版本'))
    if any(is_within(path, backup) for path in changes):
        print('旧工具备份：' + str(backup))
    print('执行 migrate 完成旧格式转换，再执行 build 或 sync。')
    print('如需从离线 index.html 一键唤醒在线交接台，可执行一次：node "' + str(target / 'run.js') + '" bridge.py "' + str(docs) + '" register-protocol')
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('docs', type=Path)
    parser.add_argument('--root', type=Path, help='明确项目根；后续安装可读取已保存的根绑定')
    args = parser.parse_args()
    try:
        install(args.docs, args.root)
    except (ValueError, OSError, SyntaxError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
