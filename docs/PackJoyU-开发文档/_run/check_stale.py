#!/usr/bin/env python3
"""Read current document, tool and runtime state using recorded project roots.

Command line (documentation roots as arguments, or none inside an installed _run):
prints findings and exits 1 when something needs attention, 2 when a root is blocked.

Stop hook (--hook): reads the Claude Code hook input from stdin and always exits 0.
Exit code 2 would forbid Claude to stop, and plain stdout never reaches the model, so
findings the model can act on go out as additionalContext and the rest as a
systemMessage for the user. Nothing is printed while stop_hook_active is set, which
keeps a state the model cannot repair from prolonging the session.
"""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import sys

from handoff_contract import read_json, runtime_drift, stale_reasons
from workflow_data import WorkflowError, resolve_roots
from workflow_state import read_runtime

HOOK_PATTERNS = ('_run/project-config.json', '*/_run/project-config.json', '*/*/_run/project-config.json')


def stale_docs(directory):
    return stale_reasons(directory)


def workspace_report(root):
    import maintain_docs
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        result = maintain_docs.workspace(Path(root).resolve(), None)
    value = json.loads(buffer.getvalue())
    value['result'] = 'pass' if result == 0 else 'blocked'
    return value


def roots_to_check(paths):
    if paths:
        candidates = [Path(path).resolve() for path in paths]
    elif Path(__file__).resolve().parent.name == '_run':
        candidates = [Path(__file__).resolve().parent.parent]
    else:
        candidates = sorted({path.parent.parent.resolve() for path in Path.cwd().glob('**/_run/project-config.json')})
    return [Path(resolve_roots(path)['docsRoot']) for path in candidates]


def inspect(root):
    """Findings for one documentation root as (kind, text) pairs; kinds are stale, drift, runtime, workspace, stage."""
    findings = []
    reasons, drift = stale_reasons(root), runtime_drift(root)
    runtime = read_runtime(root)
    prefix = 'node "' + (root / '_run/run.js').as_posix() + '" maintain_docs.py "' + root.as_posix() + '"'
    if reasons:
        findings.append(('stale', '[文档维护] ' + str(root) + '：' + '；'.join(reasons[:4]) + '\n  重新生成：' + prefix + ' build'))
    for line in drift:
        findings.append(('drift', '[生成器] ' + str(root) + '：' + line))
    if runtime['status'] != 'current':
        findings.append(('runtime', '[运行状态] ' + str(root) + '：' + json.dumps(runtime.get('diagnostic'), ensure_ascii=False)
                         + '\n  显式核验：' + prefix + ' refresh-runtime --transaction ID'))
    try:
        occupancy = workspace_report(root)
    except (ValueError, OSError) as exc:
        findings.append(('workspace', '[工作区] blocked：' + str(exc)))
    else:
        occupied = [item for item in occupancy['owners'] if item['status'] != 'done']
        if occupied:
            findings.append(('workspace-info', '[工作区] ' + str(root) + '：' + str(len(occupied)) + ' 个已绑定占用位置；' + prefix + ' workspace'))
    stage = read_json(root / '_run/stage.json', {}) or {}
    if stage.get('next') and stage['next'] != 'done':
        findings.append(('stage', '[文档生成] ' + str(root) + '：当前 ' + str(stage['next'])))
    return findings


def hook(stream):
    """Stop-hook entry: one JSON object on stdout at most, exit code 0 always."""
    try:
        event = json.loads(stream.read().decode('utf-8', 'replace') or '{}')
    except ValueError:
        event = {}
    if not isinstance(event, dict):
        event = {}
    if event.get('stop_hook_active'):
        return 0
    base = Path(os.environ.get('CLAUDE_PROJECT_DIR') or event.get('cwd') or os.getcwd())
    candidates = sorted({path.parent.parent.resolve() for pattern in HOOK_PATTERNS for path in base.glob(pattern)})
    for_model, for_user = [], []
    for candidate in candidates:
        try:
            root = Path(resolve_roots(candidate)['docsRoot'])
            findings = inspect(root)
            delivered = (read_json(root / '_run/stage.json', {}) or {}).get('next') == 'done'
        except (WorkflowError, ValueError, OSError) as exc:
            for_user.append('[文档维护] blocked：' + str(exc))
            continue
        for kind, text in findings:
            # Rebuilding and committing tools are due only after delivery; while S1–S6 are being written
            # the stage line says enough and the model is not sent back to work.
            if delivered and kind in ('stale', 'drift'):
                for_model.append(text)
            elif kind != 'stale':
                for_user.append(text)
    output = {}
    if for_model:
        output['hookSpecificOutput'] = {'hookEventName': 'Stop', 'additionalContext': '\n'.join(for_model)[:9000]}
    if for_user:
        output['systemMessage'] = '\n'.join(for_user)[:9000]
    if output:
        # ASCII-only JSON survives whatever encoding the console pipe uses.
        print(json.dumps(output, ensure_ascii=True))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('docs', nargs='*', help='文档根；安装副本省略时使用自身已记录的文档根')
    parser.add_argument('--hook', action='store_true', help='作为 Claude Code Stop hook 运行：读 stdin，以 JSON 输出，退出码恒为 0')
    args = parser.parse_args(argv)
    if args.hook:
        return hook(sys.stdin.buffer)
    result = 0
    for root in roots_to_check(args.docs):
        for kind, text in inspect(root):
            print(text)
            if kind in ('stale', 'drift', 'runtime', 'workspace'):
                result = 1
    return result


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (WorkflowError, ValueError, OSError) as exc:
        if '--hook' in sys.argv[1:]:
            sys.exit(0)
        print('[文档维护] blocked：' + str(exc), file=sys.stderr)
        sys.exit(2)
