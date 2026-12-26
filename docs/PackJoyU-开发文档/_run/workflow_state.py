#!/usr/bin/env python3
"""Explicit GitHub fact refresh and read-only task runtime projection."""
import copy
import os
from pathlib import Path
import re
import subprocess

from github_stack import binding_host, gh_run, host_arguments, pull_url, redact_remote, remote_matches
from workflow_data import (SCHEMA_VERSION, WorkflowError, atomic_publish, digest, encode,
                           read_json, require_schema, resolve_roots, utc_now, _validate_id, derived_id, uncommitted_paths)


def _listed(paths, limit=5):
    return ', '.join(paths[:limit]) + (' (+%d more)' % (len(paths) - limit) if len(paths) > limit else '')

SNAPSHOT = '_run/runtime-state.json'
BINDINGS = '_run/task-bindings'              # one tracked file per task, created and changed only on that task's branch
LEGACY_BINDINGS = '_run/task-bindings.json'  # the single shared file of releases before 2.2.0
LOCAL = '_run/task-local.json'               # this checkout's plans and the tasks it prepared; ignored by Git
HEADS = '_run/task-heads.json'
INTENTS = '_run/task-intents.json'
CODE_REVIEWS = '_run/code-reviews.json'
REFRESH_STATUS = '_run/runtime-refresh.json'


_MAIN_CHECKOUTS = {}


def main_checkout(root):
    """The main checkout of the repository these documents live in.

    When the project root is the top of a Git working tree, that is the first entry of
    `git worktree list`, whichever worktree the documents are in. Outside Git, or when the
    project is a plain directory inside some other repository, it is the project root.
    """
    return main_checkout_of(resolve_roots(root)['projectRoot'])


def main_checkout_of(project):
    """main_checkout for a project root given directly, before a root binding exists."""
    project = str(Path(project).resolve())
    key = (project, (Path(project) / '.git').exists())
    if key not in _MAIN_CHECKOUTS:
        main = project
        def git(*arguments):
            try:
                result = subprocess.run(['git', '-C', project, *arguments], capture_output=True, text=True, encoding='utf-8', timeout=30)
            except (OSError, subprocess.SubprocessError):
                return None
            return result.stdout if result.returncode == 0 else None
        top = git('rev-parse', '--show-toplevel')
        if top and Path(top.strip()).resolve() == Path(project).resolve():
            listed = git('worktree', 'list', '--porcelain') or ''
            first = next((line[len('worktree '):] for line in listed.splitlines() if line.startswith('worktree ')), None)
            if first and Path(first).is_dir():
                main = str(Path(first).resolve())
        _MAIN_CHECKOUTS[key] = main
    return _MAIN_CHECKOUTS[key]


def _relative_between(target, base):
    """POSIX relative path from base to target for two absolute paths written in the same notation."""
    import ntpath
    import posixpath
    flavour = ntpath if re.match('^[A-Za-z]:', target) else posixpath
    return flavour.relpath(target, base).replace(chr(92), '/')


def _shared_notation(path):
    """A path as both sides of a Windows/WSL pair can compare it: X:/rest for drive paths and for /mnt/x/rest."""
    value = path.replace(chr(92), '/')
    mounted = re.match('^/mnt/([A-Za-z])(/.*)?$', value)
    return mounted.group(1).upper() + ':' + (mounted.group(2) or '/') if mounted else value


def relative_layout(identity, main):
    """The 2.1.0 paths of an identity written by an earlier release.

    Returns the worktree (and planning directory, if any) relative to the main checkout, plus the
    absolute worktree on this machine. A recorded mainWorktree is the base when there is one, since
    both paths were then written on the same machine. Raises ValueError when a path cannot be related.
    """
    import ntpath
    import os
    import posixpath
    recorded = identity.get('mainWorktree')
    base = recorded if isinstance(recorded, str) and _absolute_notation(recorded) else main

    def relative(path):
        if not (path.startswith('/') or re.match('^[A-Za-z]:', path)):
            return posixpath.normpath(path.replace(chr(92), '/'))
        target, origin = _shared_notation(path), _shared_notation(base)
        drives = [bool(re.match('^[A-Za-z]:', value)) for value in (target, origin)]
        if drives[0] != drives[1] or (drives[0] and target[0].lower() != origin[0].lower()):
            raise ValueError(path + ' cannot be related to the main checkout ' + base)
        return (ntpath if drives[0] else posixpath).relpath(target, origin).replace(chr(92), '/')

    result = {'worktree': relative(identity['worktree'])}
    result['absolute'] = os.path.normpath(os.path.join(main, result['worktree']))
    if isinstance(identity.get('planning'), str):
        result['planning'] = relative(identity['planning'])
    return result


def stored_identity(identity):
    """A task identity as it is tracked: the worktree relative to the main checkout and no machine path.

    Accepts the resolved in-memory form, the stored form itself, and the absolute form found in
    control archives written before 2.1.0.
    """
    value = {key: entry for key, entry in identity.items() if key not in ('worktreeRelative', 'planningRelative', 'mainWorktree')}
    if 'planningRelative' in identity:
        value['planning'] = identity['planningRelative']
    if 'worktreeRelative' in identity:
        value['worktree'] = identity['worktreeRelative']
    elif isinstance(identity.get('mainWorktree'), str) and isinstance(identity.get('worktree'), str) and _absolute_notation(identity['worktree']):
        value['worktree'] = _relative_between(identity['worktree'], identity['mainWorktree'])
    return value


def _earlier_identity_hash(identity):
    """The binding hash as releases before 2.1.0 computed it: the identity as written, default JSON separators."""
    import hashlib
    import json
    value = {key: entry for key, entry in identity.items() if key not in ('contractHash', 'reworkSource')}
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()


def _comparable(identity):
    """What makes two records name the same task binding. Before 2.2.0 the tracked identity also carried the stack."""
    return {key: value for key, value in stored_identity(identity).items() if key not in ('contractHash', 'reworkSource', 'stack')}


def same_identity(current, archived):
    """Whether an archived identity names the current one.

    An archive written before 2.2.0 may carry a stack, which is no longer part of the identity. One written
    before 2.1.0 holds absolute paths: with a recorded mainWorktree they convert exactly, otherwise the other
    fields and the worktree directory name decide.
    """
    ours, theirs = _comparable(current), _comparable(archived)
    if ours == theirs:
        return True
    paths = ('worktree', 'mainWorktree', 'planning')
    if ({key: value for key, value in ours.items() if key not in paths} != {key: value for key, value in theirs.items() if key not in paths}
            or not isinstance(archived.get('worktree'), str) or not _absolute_notation(archived['worktree'])):
        return False
    name = lambda path: path.replace(chr(92), '/').rstrip('/').rsplit('/', 1)[-1]
    return name(archived['worktree']) == name(current['worktree'])


def stored_identities(value):
    return dict(value, tasks={task: stored_identity(identity) for task, identity in value['tasks'].items()})


def _absolute_notation(path):
    return path.startswith('/') or chr(92) in path or bool(re.match('^[A-Za-z]:', path))


def identity_hash(identity):
    return digest({key: value for key, value in stored_identity(identity).items() if key not in ('contractHash', 'reworkSource')})


def git_inputs(value):
    return {task: {key: entry for key, entry in binding.items() if key not in ('contractHash', 'reworkSource')}
            for task, binding in value['tasks'].items()}


def validate_binding(binding, task, source):
    if not isinstance(binding, dict):
        raise WorkflowError('TASK_BINDING_MISSING', task, 'binding object', source, 'record task binding; refresh-runtime')
    required = ['taskId', 'repository', 'worktree', 'branch', 'prState', 'setupState', 'contractHash']
    missing = [key for key in required if not isinstance(binding.get(key), str) or not binding[key].strip()]
    if missing or binding.get('taskId') != task:
        raise WorkflowError('TASK_BINDING_INVALID', task, missing or ['taskId mismatch'], source, 'correct binding; refresh-runtime')
    if not re.fullmatch(r'[^/\s]+/[^/\s]+', binding['repository']):
        raise WorkflowError('TASK_REPOSITORY_INVALID', task, 'owner/repository', source, 'correct binding; refresh-runtime')
    if 'host' in binding and (not isinstance(binding['host'], str) or not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?', binding['host'])):
        raise WorkflowError('TASK_REPOSITORY_INVALID', task, 'host name without scheme, port or path', source, 'correct binding; refresh-runtime')
    if not Path(binding['worktree']).is_absolute():
        raise WorkflowError('WORKTREE_IDENTITY_INVALID', task, 'absolute worktree path', source, 'correct binding; refresh-runtime')
    if binding.get('setupState') not in ('planned', 'ready'):
        raise WorkflowError('TASK_SETUP_INVALID', task, 'planned or ready setupState', source, 'complete binding; prepare-task')
    if binding['setupState'] == 'planned':
        for field in ('mainWorktree', 'baseBranch'):
            if not isinstance(binding.get(field), str) or not binding[field]:
                missing.append(field)
        if binding['prState'] != 'uncreated':
            missing.append('planned setup requires uncreated PR')
    if binding['prState'] not in ('uncreated', 'created'):
        raise WorkflowError('PR_STATE_INVALID', task, 'uncreated or created', source, 'correct binding; refresh-runtime')
    if binding['prState'] == 'created':
        if not isinstance(binding.get('pr'), int) or isinstance(binding.get('pr'), bool) or binding['pr'] < 1:
            missing.append('positive PR number')
        # Without head evidence in this checkout the task is projected from GitHub alone (landed) or stays blocked.
        if not binding.get('proofState') and (not isinstance(binding.get('head'), str) or not re.fullmatch(r'[0-9a-f]{40,64}', binding['head'])):
            missing.append('head commit OID')
    elif binding.get('pr') is not None:
        missing.append('uncreated PR must not carry a PR number')
    parent = binding.get('parent')
    if parent is not None and (not isinstance(parent, dict) or type(parent.get('pr')) is not int or parent['pr'] < 1):
        missing.append('parent as {"pr": positive pull request number}')
    stack = binding.get('stack')
    if stack is not None:
        if not isinstance(stack, dict) or not isinstance(stack.get('number'), int) or isinstance(stack.get('number'), bool) or stack['number'] < 1:
            missing.append('verified official stack number')
        elif not isinstance(stack.get('members'), list) or not stack['members'] or any(type(n) is not int or n < 1 for n in stack['members']):
            missing.append('verified stack member PR numbers')
        elif len(stack['members']) != len(set(stack['members'])):
            missing.append('unique ordered stack members')
        elif binding['prState'] == 'created' and binding.get('pr') not in stack['members']:
            missing.append('bound PR in stack members')
        if isinstance(stack, dict):
            if not isinstance(stack.get('baseBranch'), str) or not stack['baseBranch']:
                missing.append('official stack baseBranch')
            heads = stack.get('heads')
            if binding['setupState'] == 'ready' and binding.get('checkoutRole') != 'main' and (not isinstance(heads, dict) or set(heads) != {str(number) for number in (stack.get('members') if isinstance(stack.get('members'), list) else [])}
                    or any(not isinstance(head, str) or not re.fullmatch(r'[0-9a-f]{40,64}', head) for head in (heads or {}).values())):
                missing.append('exact reviewed heads for all stack members')
    if missing:
        raise WorkflowError('TASK_BINDING_INCOMPLETE', task, missing, source, 'complete binding; refresh-runtime')
    return binding


def binding_path(root, task):
    return Path(root) / BINDINGS / (task + '.json')


def read_local(root):
    """This checkout's own task records, ignored by Git.

    `plans` holds optional choices for tasks not prepared yet (worktree, branch, base branch, repository, parent);
    `prepared` holds the identities of tasks prepared from this checkout, until their binding files arrive by merge.
    """
    path = Path(root) / LOCAL
    value = require_schema(read_json(path, {'schemaVersion': SCHEMA_VERSION, 'plans': {}, 'prepared': {}}), path)
    for key in ('plans', 'prepared'):
        if not isinstance(value.setdefault(key, {}), dict):
            raise WorkflowError('TASK_LOCAL_INVALID', Path(root).name, key + ' object', path, 'correct the local task record')
    return value


def bindings_layout(root):
    """'current', 'legacy' or 'empty'.

    The old shared file next to per-task files is an interrupted migration, or a merge that brought the old file
    back. Reading either one would be a guess, so that state is an error.
    """
    root = Path(root)
    legacy, folder = root / LEGACY_BINDINGS, root / BINDINGS
    files = sorted(folder.glob('*.json')) if folder.is_dir() else []
    if legacy.exists() and files:
        raise WorkflowError('BINDINGS_HALF_MIGRATED', root.name,
                            'either ' + LEGACY_BINDINGS + ' (before 2.2.0) or files under ' + BINDINGS + '/ (2.2.0), not both', legacy,
                            'in a merge or rebase: node DOCS/_run/run.js maintain_docs.py DOCS resolve-bindings; after an interrupted migrate: '
                            'repeat it with its original --transaction; otherwise remove the old file that came back and keep the per-task files')
    return 'legacy' if legacy.exists() else 'current' if files else 'empty'


def require_current_bindings(root):
    """The layout of a documentation root's bindings, refusing the single file of releases before 2.2.0."""
    root = Path(root)
    layout = bindings_layout(root)
    if layout == 'legacy':
        raise WorkflowError('BINDINGS_MIGRATION_REQUIRED', root.name, 'one binding file per task under ' + BINDINGS + '/', root / LEGACY_BINDINGS,
                            'node DOCS/_run/run.js maintain_docs.py DOCS migrate --root PROJECT --transaction ID')
    return layout


def _tracked(root):
    """The tracked identities of a documentation root exactly as stored, by task."""
    root = Path(root)
    layout = require_current_bindings(root)
    tasks = {}
    for path in (sorted((root / BINDINGS).glob('*.json')) if layout == 'current' else []):
        value = require_schema(read_json(path), path)
        if value.get('taskId') != path.stem:
            raise WorkflowError('TASK_BINDING_INVALID', path.stem, 'taskId equal to the file name', path, 'correct the task identity')
        tasks[path.stem] = {key: entry for key, entry in value.items() if key != 'schemaVersion'}
    return tasks


def _check_stored(task, identity, source):
    if not isinstance(identity, dict):
        raise WorkflowError('TASK_BINDING_INVALID', task, 'identity object', source, 'correct task identity')
    if 'head' in identity or 'remoteHead' in identity:
        raise WorkflowError('HEAD_MIGRATION_REQUIRED', task, 'static identity separated from local head verification', source,
                            'migrate --root PROJECT --transaction ID; then capture-head')
    if 'stack' in identity:
        raise WorkflowError('BINDINGS_MIGRATION_REQUIRED', task, 'no stack in the task identity; stacks are read from GitHub', source,
                            'node DOCS/_run/run.js maintain_docs.py DOCS migrate --root PROJECT --transaction ID')
    required = ('taskId', 'repository', 'worktree', 'branch', 'contractHash', 'prState', 'setupState')
    if any(not isinstance(identity.get(key), str) or not identity[key] for key in required) or identity['taskId'] != task:
        raise WorkflowError('TASK_BINDING_INCOMPLETE', task, list(required), source, 'complete static task identity')
    if ('mainWorktree' in identity or _absolute_notation(identity['worktree'])
            or (isinstance(identity.get('planning'), str) and _absolute_notation(identity['planning']))):
        raise WorkflowError('PATH_MIGRATION_REQUIRED', task, 'worktree and planning relative to the main checkout, and no mainWorktree', source,
                            'node DOCS/_run/run.js maintain_docs.py DOCS migrate --root PROJECT --transaction ID')
    if identity['setupState'] != 'ready':
        # A binding file is born when prepare-task creates the worktree. Plans for tasks not prepared yet are local.
        raise WorkflowError('TASK_BINDING_INVALID', task, 'setupState ready; a task that is not prepared has no binding file', source,
                            'prepare-task --task ' + task + ' --transaction ID')
    if identity['prState'] not in ('uncreated', 'created'):
        raise WorkflowError('TASK_BINDING_INVALID', task, 'explicit PR state', source, 'correct static task identity')
    if identity['prState'] == 'created' and (type(identity.get('pr')) is not int or identity['pr'] < 1):
        raise WorkflowError('TASK_BINDING_INCOMPLETE', task, 'positive bound PR number', source, 'record created PR identity')


def _resolve(identity, main):
    """Add the paths the code works with. The tracked identity is relative; absolute paths exist in memory only."""
    import os
    identity['worktreeRelative'] = identity['worktree']
    identity['worktree'] = os.path.normpath(os.path.join(main, identity['worktree']))
    if isinstance(identity.get('planning'), str):
        identity['planningRelative'] = identity['planning']
        identity['planning'] = os.path.normpath(os.path.join(main, identity['planning']))
    identity['mainWorktree'] = main
    return identity


def read_identities(root):
    """Every task identity this checkout knows: the tracked binding files, and the tasks prepared from here whose
    files have not arrived yet. A tracked file replaces the local record of the same task."""
    root = Path(root)
    tracked = _tracked(root)
    prepared = read_local(root)['prepared']
    tasks = {}
    for task in sorted(set(tracked) | set(prepared)):
        identity = tracked[task] if task in tracked else prepared[task]
        _check_stored(task, identity, binding_path(root, task) if task in tracked else root / LOCAL)
        tasks[task] = copy.deepcopy(identity)
    main = main_checkout(root)
    for identity in tasks.values():
        _resolve(identity, main)
    return {'schemaVersion': SCHEMA_VERSION, 'tasks': tasks}


def stored_bindings(root):
    """The identities of read_identities in their stored form, as one value."""
    return stored_identities(read_identities(root))


def write_bindings(root, value):
    """Replace the tracked binding files of a documentation root with the given identities (stored or resolved form).

    For tools and fixtures that hold the whole set. The workflow itself writes one file: prepare-task creates it,
    and the task's branch changes it.
    """
    from workflow_data import _replace
    root = Path(root)
    tasks = {task: stored_identity(identity) for task, identity in value['tasks'].items()}
    folder = root / BINDINGS
    for path in (sorted(folder.glob('*.json')) if folder.is_dir() else []):
        if path.stem not in tasks:
            path.unlink()
    for task, identity in tasks.items():
        _replace(binding_path(root, task), encode(dict({'schemaVersion': SCHEMA_VERSION}, **identity)))


def update_contract_hashes(root, hashes):
    """Record new contract hashes in the binding files this checkout holds and in its local record."""
    from workflow_data import _replace
    root = Path(root)
    changed = []
    for task in sorted(_tracked(root)):
        if task in hashes:
            path = binding_path(root, task)
            stored = read_json(path)
            if stored.get('contractHash') != hashes[task]:
                stored['contractHash'] = hashes[task]
                _replace(path, encode(stored))
                changed.append(task)
    local = read_local(root)
    local_changed = [task for task, identity in local['prepared'].items() if task in hashes and identity.get('contractHash') != hashes[task]]
    for task in local_changed:
        local['prepared'][task]['contractHash'] = hashes[task]
    if local_changed:
        _replace(root / LOCAL, encode(local))
    return sorted(set(changed) | set(local_changed))


def _inputs(root):
    root = Path(root)
    identities = read_identities(root)
    value = copy.deepcopy(identities)
    proofs = require_schema(read_json(root / HEADS, {'schemaVersion': SCHEMA_VERSION, 'tasks': {}}), root / HEADS)
    if not isinstance(proofs.get('tasks'), dict):
        raise WorkflowError('LOCAL_HEAD_INVALID', root.name, 'tasks object', root / HEADS, 'capture-head')
    for task, binding in value['tasks'].items():
        proof = proofs['tasks'].get(task)
        if proof and proof.get('bindingHash') == identity_hash(identities['tasks'][task]):
            binding['head'] = proof['head']
            binding['remoteHead'] = proof.get('remoteHead')
            binding['headPurpose'] = proof.get('purpose')
            if proof.get('checkoutRole') not in ('task', 'main') or not proof.get('checkoutRoot') or not proof.get('checkoutBranch'):
                raise WorkflowError('LOCAL_HEAD_SCHEMA_INVALID', task, 'explicit checkoutRole/checkoutRoot/checkoutBranch', root / HEADS, 'migrate or capture-head with current schema')
            binding['checkoutRole'] = proof['checkoutRole']
            binding['executionRoot'] = proof['checkoutRoot']
            binding['executionBranch'] = proof['checkoutBranch']
            # The official stack the PR was in when its head was captured: number, base, ordered members and their heads.
            if proof.get('stack'):
                binding['stack'] = copy.deepcopy(proof['stack'])
        else:
            # This checkout holds no head evidence for the task, or evidence captured for an earlier identity. That
            # concerns this task alone: a landed task is projected from GitHub, anything else is blocked until
            # capture-head runs here. The other tasks are not affected.
            binding['proofState'] = 'stale' if proof else 'missing'
        validate_binding(binding, task, binding_path(root, task))
    intents = read_json(root / INTENTS, {'schemaVersion': SCHEMA_VERSION, 'tasks': {}})
    require_schema(intents, root / INTENTS)
    for task, intent in intents.get('tasks', {}).items():
        if intent not in ('doing', 'review'):
            raise WorkflowError('TASK_INTENT_INVALID', task, 'doing or review', root / INTENTS, 'record local intent; refresh-runtime')
        if task not in value['tasks']:
            raise WorkflowError('TASK_INTENT_UNBOUND', task, 'task binding', root / INTENTS, 'record task binding; refresh-runtime')
    return value, intents


PR_FIELDS = 'number state headRefOid headRefName baseRefName url mergeCommit{oid} mergeQueueEntry{id}'
# mergeable changes while GitHub recomputes it, so it is read live for the merge check and never stored as a fact.
PR_LIVE_FIELDS = PR_FIELDS + ' mergeable isDraft'


def _graphql(binding, query, subject):
    """One read-only GraphQL request. Returns the parsed response whenever GitHub answered with data."""
    import json
    owner, name = binding['repository'].split('/', 1)
    run = gh_run(['api', 'graphql'] + host_arguments(binding) + ['-f', 'query=' + query, '-f', 'owner=' + owner, '-f', 'name=' + name])
    try:
        result = json.loads(run.stdout) if (run.stdout or '').strip() else None
    except ValueError:
        result = None
    if not isinstance(result, dict) or not isinstance((result.get('data') or {}).get('repository'), dict):
        reason = (result or {}).get('errors') if isinstance(result, dict) and result.get('errors') else (run.stderr or '').strip() or 'empty response from gh'
        raise WorkflowError('GITHUB_QUERY_FAILED', subject, reason, binding['repository'], 'refresh-runtime with same transaction ID')
    return result


def query_github(binding):
    """Read a bound PR and its queue membership; this function never mutates GitHub."""
    query = 'query($owner:String!,$name:String!){repository(owner:$owner,name:$name){pullRequest(number:%d){%s}}}' % (binding['pr'], PR_LIVE_FIELDS)
    result = _graphql(binding, query, binding['taskId'])
    if result.get('errors'):
        raise WorkflowError('GITHUB_QUERY_FAILED', binding['taskId'], result['errors'],
                            binding['repository'] + '#' + str(binding['pr']), 'refresh-runtime with same transaction ID')
    return result['data']['repository'].get('pullRequest')


def query_github_batch(bindings):
    """Read every bound PR with one request per repository.

    Returns (raw, unavailable): PR objects by task, and a diagnostic for each PR GitHub answered
    it could not resolve. Such a PR blocks only its own task. A request that fails as a whole
    raises GITHUB_QUERY_FAILED, as a single query does.
    """
    groups = {}
    for binding in bindings:
        groups.setdefault((binding_host(binding), binding['repository']), []).append(binding)
    raw, unavailable = {}, {}
    for members in groups.values():
        numbers = sorted({binding['pr'] for binding in members})
        query = ('query($owner:String!,$name:String!){repository(owner:$owner,name:$name){'
                 + ' '.join('p%d: pullRequest(number:%d){%s}' % (number, number, PR_FIELDS) for number in numbers) + '}}')
        result = _graphql(members[0], query, ','.join(binding['taskId'] for binding in members))
        failed = {}
        for error in result.get('errors') or []:
            path = error.get('path') if isinstance(error, dict) else None
            if isinstance(path, list) and len(path) >= 2 and path[0] == 'repository':
                failed.setdefault(path[1], error.get('message') or error.get('type') or 'unresolved')
            else:
                raise WorkflowError('GITHUB_QUERY_FAILED', members[0]['taskId'], result['errors'], members[0]['repository'],
                                    'refresh-runtime with same transaction ID')
        for binding in members:
            alias = 'p%d' % binding['pr']
            value = result['data']['repository'].get(alias)
            if isinstance(value, dict) and alias not in failed:
                raw[binding['taskId']] = value
            else:
                unavailable[binding['taskId']] = {
                    'status': 'blocked', 'subjectId': binding['taskId'], 'code': 'GITHUB_FACT_UNAVAILABLE',
                    'missing': failed.get(alias) or 'pull request not returned',
                    'source': binding['repository'] + '#' + str(binding['pr']),
                    'retry': 'restore the bound PR or correct the binding; refresh-runtime with a new transaction ID'}
    return raw, unavailable


def verify_fact(binding, raw, verified_at):
    task = binding['taskId']
    source = binding['repository'] + '#' + str(binding['pr'])
    missing = []
    if not isinstance(raw, dict):
        raise WorkflowError('GITHUB_FACT_MISSING', task, 'PR response', source, 'refresh-runtime')
    if raw.get('number') != binding['pr']:
        missing.append('PR number identity')
    proofless = binding.get('proofState')
    if not proofless and raw.get('headRefOid') != binding.get('remoteHead', binding.get('head')):
        missing.append('bound head OID')
    if raw.get('headRefName') != binding['branch']:
        missing.append('bound branch')
    if raw.get('url') != pull_url(binding):
        missing.append('repository URL identity')
    state = raw.get('state')
    if binding.get('checkoutRole') == 'main' and state != 'MERGED':
        missing.append('main checkout requires verified MERGED lifecycle')
    if state not in ('OPEN', 'CLOSED', 'MERGED'):
        missing.append('OPEN/CLOSED/MERGED state')
    commit = raw.get('mergeCommit')
    commit_oid = commit.get('oid') if isinstance(commit, dict) else None
    if state == 'MERGED' and (not isinstance(commit_oid, str) or not re.fullmatch(r'[0-9a-f]{40,64}', commit_oid)):
        missing.append('mergeCommit OID')
    if missing:
        raise WorkflowError('GITHUB_BINDING_MISMATCH', task, missing, source, 'correct bound object; refresh-runtime')
    if proofless and state != 'MERGED':
        raise _proofless(binding)
    queue = raw.get('mergeQueueEntry') is not None
    github_state = ('MERGED' if state == 'MERGED' else 'CLOSED_UNMERGED' if state == 'CLOSED'
                    else 'waiting_merge' if queue else 'PR_OPEN')
    return {'taskId': task, 'repository': binding['repository'], 'pr': binding['pr'], 'head': raw['headRefOid'],
            'mergeCommit': commit_oid, 'verifiedAt': verified_at, 'githubState': github_state,
            'bindingHash': identity_hash(binding), 'raw': copy.deepcopy(raw)}


def _proofless(binding):
    """The diagnostic of a task that is not landed and has no current head evidence in this checkout."""
    return WorkflowError('LOCAL_HEAD_STALE' if binding.get('proofState') == 'stale' else 'LOCAL_HEAD_MISSING', binding['taskId'],
                         'head verification captured in this checkout for the current task identity', HEADS,
                         'capture-head --task ' + binding['taskId'] + ' --transaction ID')


def _project(bindings, intents, facts, verified_at, reviews, unavailable=None):
    unavailable = unavailable or {}
    tasks = {}
    for task, binding in bindings['tasks'].items():
        if binding['prState'] == 'uncreated':
            entry = {'status': intents['tasks'].get(task, 'todo'), 'githubState': 'uncreated',
                     'verifiedAt': verified_at, 'mergeCommit': None, 'head': binding.get('head'), 'pr': None}
        elif task in unavailable:
            # GitHub could not resolve this PR. Its lifecycle is unknown: keep the local intent, block the task.
            entry = {'status': intents['tasks'].get(task, 'review'), 'githubState': 'unknown',
                     'verifiedAt': verified_at, 'mergeCommit': None, 'head': binding.get('head'), 'pr': binding.get('pr')}
        else:
            fact = facts[task]
            state = ('done' if fact['githubState'] == 'MERGED' else 'waiting_merge' if fact['githubState'] == 'waiting_merge'
                     else intents['tasks'].get(task, 'review'))
            entry = {key: copy.deepcopy(fact[key]) for key in ('githubState', 'verifiedAt', 'mergeCommit', 'head', 'pr')}
            entry['status'] = state
            entry['githubHead'] = fact['head']
            if state != 'done':
                entry['head'] = binding['head']
        entry['reviewHead'] = binding.get('head') if binding.get('checkoutRole') == 'main' else None
        entry['githubHead'] = entry.get('githubHead', entry.get('head') if binding['prState'] == 'created' else None)
        entry.update(binding=copy.deepcopy(binding), dispatchable=entry['status'] == 'todo' and binding['setupState'] == 'ready', diagnostic=None)
        if binding['setupState'] == 'planned':
            entry['diagnostic'] = {'status': 'blocked', 'subjectId': task, 'code': 'TASK_PREPARATION_REQUIRED',
                                   'missing': 'ready worktree binding', 'source': BINDINGS,
                                   'retry': 'prepare-task --task ' + task + ' --transaction ID'}
        if task in unavailable:
            entry.update(dispatchable=False, diagnostic=copy.deepcopy(unavailable[task]))
        relevant = [record for record in reviews['records'] if record['taskId'] == task and record['contractHash'] == binding['contractHash'] and record['head'] == binding.get('head')]
        current_review = max(relevant, key=lambda record: record['round']) if relevant else None
        rework_source = next((record for record in reviews['records'] if record['recordId'] == binding.get('reworkSource')), None)
        if binding.get('reworkSource') and (not rework_source or rework_source['taskId'] != task or rework_source['contractHash'] != binding['contractHash'] or rework_source['verdict'] != 'rework'):
            raise WorkflowError('REWORK_SOURCE_INVALID', task, 'bound rework record with matching task/contract', CODE_REVIEWS, 'correct reworkSource; refresh-runtime')
        active_review = current_review or rework_source
        entry['reviewRound'] = active_review['round'] if active_review else 0
        entry['reviewRecordId'] = active_review['recordId'] if active_review else None
        entry['reviewVerdict'] = current_review['verdict'] if current_review else None
        entry['reworkItems'] = copy.deepcopy(active_review['reworkItems']) if active_review and active_review['verdict'] == 'rework' else []
        tasks[task] = entry
    result = {'schemaVersion': SCHEMA_VERSION, 'status': 'current', 'verifiedAt': verified_at,
              'sourceVersion': digest({'bindings': bindings, 'intents': intents, 'codeReviews': reviews}), 'tasks': tasks}
    if unavailable:
        result['unavailable'] = sorted(unavailable)
    return result


def refresh_runtime(root, transaction_id, query=None):
    """Query, verify and persist facts, then publish a projection from those facts."""
    root = Path(root).resolve()
    _validate_id(transaction_id)
    resolve_roots(root)
    try:
        bindings, intents = _inputs(root)
        verified_at = utc_now()
        created = [binding for binding in bindings['tasks'].values() if binding['prState'] == 'created']
        if query is not None:
            raw, unavailable = {binding['taskId']: query(binding) for binding in created}, {}
        else:
            raw, unavailable = query_github_batch(created) if created else ({}, {})
        facts = {}
        for binding in bindings['tasks'].values():
            if binding['prState'] == 'uncreated' and binding.get('proofState'):
                unavailable[binding['taskId']] = _proofless(binding).diagnostic
        for binding in created:
            task = binding['taskId']
            if task in unavailable:
                continue
            try:
                facts[task] = verify_fact(binding, raw.get(task), verified_at)
            except WorkflowError as exc:
                # The PR exists but is not the bound object (head, branch, number, URL or lifecycle differs), nothing
                # came back for it, or it is in flight without head evidence here. That is this task's problem; the
                # others keep their facts.
                if exc.diagnostic.get('code') not in ('GITHUB_BINDING_MISMATCH', 'GITHUB_FACT_MISSING', 'LOCAL_HEAD_MISSING', 'LOCAL_HEAD_STALE'):
                    raise
                unavailable[task] = exc.diagnostic
        fact_record = {'schemaVersion': SCHEMA_VERSION, 'recordId': transaction_id, 'verifiedAt': verified_at,
                       'bindings': bindings, 'intents': intents, 'facts': facts}
        if unavailable:
            fact_record['unavailable'] = unavailable
        record_path = root / '_run/github-facts' / (transaction_id + '.json')
        existing = read_json(record_path)
        if existing:
            # A retry reuses the already verified fact set rather than appending contradictory evidence.
            if existing.get('bindings') != bindings or existing.get('intents') != intents:
                raise WorkflowError('EVIDENCE_CONFLICT', transaction_id, 'bound inputs changed', record_path,
                                    'new refresh requires a new transaction ID')
            comparable = lambda items: {task: {key: value for key, value in fact.items() if key != 'verifiedAt'}
                                        for task, fact in items.items()}
            if comparable(existing['facts']) != comparable(facts) or set(existing.get('unavailable') or {}) != set(unavailable):
                raise WorkflowError('EVIDENCE_CONFLICT', transaction_id, 'GitHub fact changed', record_path,
                                    'new fact requires a new transaction ID')
            fact_record = existing
        else:
            atomic_publish(root, derived_id('facts-', transaction_id), {record_path: encode(fact_record)})
        return rebuild_runtime(root, transaction_id)
    except Exception as exc:
        diagnostic = exc.diagnostic if isinstance(exc, WorkflowError) else {
            'status': 'blocked', 'subjectId': root.name, 'code': 'RUNTIME_REFRESH_FAILED', 'missing': str(exc),
            'source': str(root / BINDINGS), 'retry': 'refresh-runtime --transaction ' + transaction_id}
        # Refresh status is separate from the last complete snapshot; failed queries never replace its facts.
        from workflow_data import _replace
        _replace(root / REFRESH_STATUS, encode({'schemaVersion': SCHEMA_VERSION, 'status': 'stale',
                 'transactionId': transaction_id, 'diagnostic': diagnostic}))
        raise


def rebuild_runtime(root, transaction_id):
    """Rebuild only from recorded facts, never from note status or cached UI intent."""
    root = Path(root).resolve()
    _validate_id(transaction_id)
    fact_path = root / '_run/github-facts' / (transaction_id + '.json')
    record = require_schema(read_json(fact_path), fact_path)
    bindings, intents = _inputs(root)
    if git_inputs(record['bindings']) != git_inputs(bindings) or record.get('intents') != intents:
        raise WorkflowError('RUNTIME_INPUT_CHANGED', root.name, 'current bindings/intents', fact_path, 'refresh-runtime with new transaction ID')
    unavailable = record.get('unavailable') or {}
    for task, binding in bindings['tasks'].items():
        if binding['prState'] == 'created' and task not in unavailable:
            fact = record.get('facts', {}).get(task)
            if not fact or fact != verify_fact(binding, fact['raw'], record['verifiedAt']):
                raise WorkflowError('GITHUB_FACT_INVALID', task, 'recorded verified fact', fact_path, 'refresh-runtime')
    result = _project(bindings, intents, record['facts'], record['verifiedAt'], read_code_reviews(root), unavailable)
    result['factRecord'] = {'path': fact_path.relative_to(root).as_posix(), 'sha256': digest(fact_path.read_bytes())}
    projection_attempt = digest({'snapshot': read_json(root / SNAPSHOT), 'refresh': read_json(root / REFRESH_STATUS)})[:12]
    atomic_publish(root, derived_id('runtime-', transaction_id, projection_attempt), {
        root / SNAPSHOT: encode(result), root / REFRESH_STATUS: encode({'schemaVersion': SCHEMA_VERSION,
        'status': 'current', 'transactionId': transaction_id, 'sourceVersion': result['sourceVersion']})}, projection=True)
    return result


def read_runtime(root, task_ids=None):
    root = Path(root).resolve()
    snapshot = read_json(root / SNAPSHOT)
    diagnostic = None
    if snapshot is None:
        diagnostic = {'status': 'blocked', 'subjectId': root.name, 'code': 'RUNTIME_SNAPSHOT_MISSING',
                      'missing': SNAPSHOT, 'source': str(root / SNAPSHOT), 'retry': 'refresh-runtime --transaction ID'}
        snapshot = {'schemaVersion': SCHEMA_VERSION, 'status': 'blocked', 'sourceVersion': None,
                    'verifiedAt': None, 'tasks': {}}
    else:
        try:
            require_schema(snapshot, root / SNAPSHOT)
            resolve_roots(root)
            bindings, intents = _inputs(root)
            if snapshot.get('sourceVersion') != digest({'bindings': bindings, 'intents': intents, 'codeReviews': read_code_reviews(root)}):
                raise WorkflowError('RUNTIME_SOURCE_STALE', root.name, 'current bound sourceVersion', root / SNAPSHOT,
                                    'refresh-runtime --transaction ID')
            fact_ref = snapshot.get('factRecord') or {}
            fact_path = root / fact_ref.get('path', '_run/missing-fact')
            if not fact_path.is_file() or digest(fact_path.read_bytes()) != fact_ref.get('sha256'):
                raise WorkflowError('RUNTIME_FACT_STALE', root.name, 'recorded GitHub facts', fact_path, 'refresh-runtime --transaction ID')
            fact_record = require_schema(read_json(fact_path), fact_path)
            unavailable = fact_record.get('unavailable') or {}
            for task_id, binding in bindings['tasks'].items():
                if binding['prState'] == 'created' and task_id not in unavailable:
                    fact = fact_record['facts'].get(task_id)
                    if not fact or verify_fact(binding, fact['raw'], fact_record['verifiedAt']) != fact:
                        raise WorkflowError('GITHUB_FACT_INVALID', task_id, 'verified immutable fact', fact_path, 'refresh-runtime')
            expected = _project(bindings, intents, fact_record['facts'], fact_record['verifiedAt'], read_code_reviews(root), unavailable)
            expected['factRecord'] = fact_ref
            if snapshot != expected:
                snapshot = expected
                raise WorkflowError('RUNTIME_PROJECTION_CHANGED', root.name, 'snapshot must match recorded facts', root / SNAPSHOT,
                                    'rebuild runtime from recorded facts')
            refresh = read_json(root / REFRESH_STATUS, {})
            if refresh.get('status') != 'current':
                diagnostic = refresh.get('diagnostic') or {'status': 'blocked', 'subjectId': root.name,
                    'code': 'RUNTIME_REFRESH_REQUIRED', 'missing': REFRESH_STATUS, 'source': str(root / REFRESH_STATUS),
                    'retry': 'refresh-runtime --transaction ID'}
        except WorkflowError as exc:
            diagnostic = exc.diagnostic
        if diagnostic:
            snapshot['status'] = 'stale'
    if task_ids is not None:
        snapshot['tasks'] = {task: snapshot.get('tasks', {}).get(task, {'status': 'todo', 'githubState': 'uncreated',
                            'binding': None, 'dispatchable': False, 'diagnostic': diagnostic or {
                            'status': 'blocked', 'subjectId': task, 'code': 'TASK_PREPARATION_REQUIRED', 'missing': 'binding file of a prepared task',
                            'source': str(binding_path(root, task)), 'retry': 'prepare-task --task ' + task + ' --transaction ID'}}) for task in task_ids}
    if diagnostic:
        snapshot['diagnostic'] = diagnostic
        for task in snapshot['tasks'].values():
            task['dispatchable'] = False
            task['diagnostic'] = diagnostic
    _fill_landed_binding_heads(snapshot)
    return snapshot


def _fill_landed_binding_heads(snapshot):
    """A landed task's binding file never records a head, yet its review and bug prompts need one: they run on the
    main checkout, so the landed head is the merge commit. Filled in what read_runtime returns, never in the stored
    snapshot, so a snapshot written by an earlier release still matches its recorded facts."""
    for entry in (snapshot.get('tasks') or {}).values():
        binding = entry.get('binding') if isinstance(entry, dict) else None
        if entry.get('status') != 'done' or not isinstance(binding, dict) or binding.get('head'):
            continue
        landed = entry.get('reviewHead') or entry.get('mergeCommit') or entry.get('head')
        if isinstance(landed, str) and re.fullmatch(r'[0-9a-f]{40,64}', landed):
            binding['head'] = landed


def _parent_check(binding, head, source):
    """A task without a PR that was prepared on an open pull request: that pull request must still be at the head
    the task was built on, and the task's commits must still descend from it."""
    number = binding['parent']['pr']
    raw = query_github(dict(binding, pr=number))
    state = raw.get('state') if isinstance(raw, dict) else None
    if state not in ('OPEN', 'CLOSED', 'MERGED') or raw.get('number') != number or raw.get('url') != pull_url(binding, number):
        raise WorkflowError('PARENT_PR_INVALID', binding['taskId'], number, pull_url(binding, number), 'correct the parent pull request of the task')
    if state == 'CLOSED':
        raise WorkflowError('STACK_PARENT_CLOSED', binding['taskId'], number, pull_url(binding, number),
                            'the pull request this task builds on was closed without merging; decide where the task continues')
    if state == 'OPEN':
        if raw.get('headRefOid') != binding.get('baseHead'):
            raise WorkflowError('STACK_PARENT_CHANGED', binding['taskId'], binding.get('baseHead'), source,
                                'rebase onto the new head of the parent pull request, record that head as baseHead in the task binding, commit; capture-head')
        ancestor = subprocess.run(['git', '-C', binding['worktree'], 'merge-base', '--is-ancestor', binding['baseHead'], head],
                                  capture_output=True, text=True, encoding='utf-8')
        if ancestor.returncode:
            raise WorkflowError('STACK_PARENT_ANCESTRY_MISMATCH', binding['taskId'], binding['baseHead'], binding['worktree'],
                                'restore the declared parent chain; retest and capture-head')
    return {'pr': number, 'state': state, 'head': raw.get('headRefOid'), 'verifiedAt': utc_now()}


def verify_execution_binding(root, task, action, through=None):
    """Run immediately before dispatch, submit or merge in the bound worktree.

    through names the pull request a partial stack merge stops at; it is an argument of this check, not stored.
    """
    if action not in ('dispatch', 'submit', 'merge'):
        raise ValueError('action must be dispatch, submit or merge')
    root = Path(root).resolve()
    runtime = read_runtime(root, [task])
    entry = runtime['tasks'][task]
    if runtime['status'] != 'current' or not entry.get('binding'):
        raise WorkflowError('RUNTIME_EXECUTION_BLOCKED', task, runtime.get('diagnostic') or entry['diagnostic'],
                            root / SNAPSHOT, 'refresh-runtime then retry ' + action)
    if entry.get('githubState') == 'unknown' or entry.get('diagnostic'):
        raise WorkflowError('RUNTIME_EXECUTION_BLOCKED', task, entry['diagnostic'], root / SNAPSHOT,
                            ((entry.get('diagnostic') or {}).get('retry') or 'refresh-runtime') + '; then retry ' + action)
    binding = entry['binding']
    if through is not None and action != 'merge':
        raise ValueError('--through belongs to --action merge')
    def git(*args):
        result = subprocess.run(['git', '-C', binding['worktree'], *args], capture_output=True,
                                text=True, encoding='utf-8', timeout=30)
        if result.returncode:
            raise WorkflowError('WORKTREE_QUERY_FAILED', task, result.stderr.strip(), binding['worktree'], 'restore worktree; retry ' + action)
        return result.stdout.strip()
    actual = {'worktree': str(Path(git('rev-parse', '--show-toplevel')).resolve()),
              'branch': git('branch', '--show-current'), 'remote': redact_remote(git('remote', 'get-url', 'origin'))}
    if actual['worktree'] != str(Path(binding['worktree']).resolve()) or actual['branch'] != binding['branch'] or not remote_matches(actual['remote'], binding):
        raise WorkflowError('WORKTREE_BINDING_MISMATCH', task, actual, binding['worktree'], 'restore original binding; retry ' + action)
    if binding.get('head') and git('rev-parse', 'HEAD') != binding['head']:
        raise WorkflowError('LOCAL_HEAD_MISMATCH', task, binding['head'], binding['worktree'], 'bind and verify final head; refresh-runtime')
    pending = uncommitted_paths(binding['worktree']) if action in ('submit', 'merge') else []
    if pending:
        raise WorkflowError('WORKTREE_DIRTY', task, 'committed code, backfill and static identity; uncommitted: ' + _listed(pending),
                            binding['worktree'], 'commit all authorized changes; capture-head; retry')
    assert_control_untracked(root)
    if binding['prState'] == 'created':
        live = verify_fact(binding, query_github(binding), utc_now())
        if action == 'merge' and binding['head'] != binding.get('remoteHead'):
            raise WorkflowError('REMOTE_HEAD_NOT_PUBLISHED', task, binding['head'], root / HEADS, 'publish checked commit; capture-head; retry merge')
        if action == 'submit' and binding['head'] != binding.get('remoteHead'):
            ancestor = subprocess.run(['git', '-C', binding['worktree'], 'merge-base', '--is-ancestor', binding['remoteHead'], binding['head']], capture_output=True, text=True, encoding='utf-8')
            if ancestor.returncode:
                raise WorkflowError('REMOTE_HEAD_DIVERGED', task, binding['remoteHead'], binding['worktree'], 'fetch and reconcile the remote head; retest and capture-head')
        if live['githubState'] != entry['githubState']:
            raise WorkflowError('GITHUB_STATE_CHANGED', task, live['githubState'], root / SNAPSHOT, 'refresh-runtime then retry ' + action)
        if live['githubState'] in ('MERGED', 'CLOSED_UNMERGED', 'waiting_merge'):
            raise WorkflowError('LIFECYCLE_ACTION_BLOCKED', task, live['githubState'], root / SNAPSHOT, 'select the current lifecycle action')
        if action == 'merge' and live['raw'].get('isDraft'):
            raise WorkflowError('PR_DRAFT', task, 'pull request marked ready for review', binding['repository'] + '#' + str(binding['pr']),
                                'finish the review, mark the pull request ready (gh pr ready), then retry merge')
        mergeable = live['raw'].get('mergeable')
        if action == 'merge' and mergeable == 'CONFLICTING':
            raise WorkflowError('MERGE_CONFLICT', task, 'GitHub reports conflicts with the base branch', binding['repository'] + '#' + str(binding['pr']),
                                'rebase onto the base branch and resolve the conflicts; push; capture-head; retry merge')
    else:
        mergeable = None
    stack_check = parent_check = None
    if action in ('submit', 'merge') and binding['prState'] == 'created':
        # The stack is not part of the tracked identity. What GitHub has now is compared with what capture-head saw.
        from github_stack import discover_stack, stack_identity, verify_stack
        live = discover_stack(binding)
        current = stack_identity(live, task) if live is not None else None
        captured = binding.get('stack')
        outline = lambda value: None if value is None else {key: value[key] for key in ('number', 'baseBranch', 'members')}
        if outline(current) != outline(captured):
            raise WorkflowError('STACK_MEMBERS_CHANGED', task, {'captured': outline(captured), 'current': outline(current)},
                                'repos/' + binding['repository'] + '/stacks',
                                'review the changed stack; capture-head --task ' + task + ' --transaction ID; retry ' + action)
        if captured is not None:
            if through is not None:
                binding['stack']['mergeThrough'] = through
            stack_check = verify_stack(binding, action, query_github, lambda requested, number, missing_ok: live)
        elif through is not None:
            raise WorkflowError('MERGE_PREFIX_INVALID', task, through, binding['repository'] + '#' + str(binding['pr']),
                                'this pull request is not in a stack; merge it on its own, without --through')
    elif action == 'submit' and binding.get('parent'):
        parent_check = _parent_check(binding, binding['head'], binding_path(root, task))
    if action == 'merge' and binding['prState'] != 'created':
        raise WorkflowError('PR_UNCREATED', task, 'created PR binding', binding_path(root, task), 'create and bind PR before merge')
    # A pull request is a verified scope only once it is bound. Before the binding, submit checks the worktree alone.
    result = {'status': 'pass', 'taskId': task, 'action': action, 'binding': binding, 'prState': binding['prState'],
              'stackVerification': stack_check,
              'verifiedScopes': ['local-worktree'] + (['bound-pr'] if binding['prState'] == 'created' else []) + (['official-stack'] if stack_check else [])}
    if parent_check:
        result['parentVerification'] = parent_check
    if action == 'merge' and mergeable is not None:
        # UNKNOWN means GitHub has not finished computing it; that does not block, and the caller can see it here.
        result['mergeable'] = mergeable
    return result


def query_branch_prs(binding, branch, base=None):
    """The open pull requests whose head is `branch`; this function never mutates GitHub."""
    import json
    arguments = 'headRefName:%s,states:[OPEN],first:20' % json.dumps(branch)
    if base:
        arguments += ',baseRefName:%s' % json.dumps(base)
    query = ('query($owner:String!,$name:String!){repository(owner:$owner,name:$name){pullRequests(%s){nodes{'
             'number state headRefOid headRefName baseRefName url isDraft}}}}' % arguments)
    result = _graphql(binding, query, binding['taskId'])
    if result.get('errors'):
        raise WorkflowError('GITHUB_QUERY_FAILED', binding['taskId'], result['errors'], binding['repository'], 'retry')
    nodes = ((result['data']['repository'].get('pullRequests') or {}).get('nodes')) or []
    return [node for node in nodes if isinstance(node, dict)]


def _task_title(root, task):
    try:
        import maintain_docs
        data, _ = maintain_docs.state(root)
        return next((item.get('title') for item in data['tasks'] if item['id'] == task), None)
    except Exception:
        return None


def bind_pr(root, task, create=False):
    """Bind the open pull request of a task's published branch into the task's binding file.

    Run in the task's worktree, after the work is committed and pushed. One open pull request for the branch whose head
    is the local HEAD is bound as it is; none is created only with `create`; several are never guessed between. The
    binding file is changed and left uncommitted: it travels with the next commit, which capture-head then records.
    """
    root = Path(root).resolve()
    tracked = _tracked(root).get(task)
    if tracked is None:
        raise WorkflowError('TASK_BINDING_MISSING', task, 'tracked binding file in this checkout', binding_path(root, task),
                            'run bind-pr in the documentation root of the task worktree; prepare-task creates the binding')
    identity = read_identities(root)['tasks'][task]
    if identity['prState'] == 'created':
        return {'status': 'already_bound', 'taskId': task, 'pr': identity['pr'], 'url': pull_url(identity), 'created': False}
    tree = identity['worktree']
    git = _tree_git(task, tree)

    if (str(Path(git('rev-parse', '--show-toplevel')).resolve()) != str(Path(tree).resolve()) or git('branch', '--show-current') != identity['branch']
            or not remote_matches(git('remote', 'get-url', 'origin'), identity)):
        raise WorkflowError('WORKTREE_BINDING_MISMATCH', task, 'bound worktree, branch and repository', binding_path(root, task), 'run bind-pr in the bound worktree')
    pending = uncommitted_paths(tree)
    if pending:
        raise WorkflowError('WORKTREE_DIRTY', task, 'committed code, backfill and static identity; uncommitted: ' + _listed(pending), tree,
                            'commit all authorized changes; push; retry bind-pr')
    head = git('rev-parse', 'HEAD')
    published = _published_head(git, identity['branch'])
    if published != head:
        raise WorkflowError('BRANCH_NOT_PUBLISHED', task, {'local': head, 'remote': published}, identity['branch'],
                            'git push origin ' + identity['branch'] + '; retry bind-pr')
    stacked = bool(identity.get('parent'))
    found = query_branch_prs(identity, identity['branch'], None if stacked else identity['baseBranch'])
    created = False
    if not found:
        if not create:
            raise WorkflowError('PR_UNCREATED', task, 'open pull request for branch ' + identity['branch'], binding_path(root, task),
                                'bind-pr --task %s --create' % task)
        if stacked:
            raise WorkflowError('PR_CREATE_UNSUPPORTED', task, 'a task on a parent pull request is submitted with gh stack submit --auto',
                                binding_path(root, task), 'gh stack submit --auto; then bind-pr --task ' + task)
        title = _task_title(root, task)
        host = binding_host(identity)
        repo = identity['repository'] if host == 'github.com' else host + '/' + identity['repository']
        done = gh_run(['pr', 'create', '--repo', repo, '--base', identity['baseBranch'], '--head', identity['branch'],
                       '--title', task + (': ' + title if title else ''),
                       '--body', '任务 %s%s\n\n契约哈希：%s\n基线：%s\n\n由 bind-pr 为已推送的任务分支创建；合并前仍需代码审查 pass 与 GitHub 状态核验。'
                                 % (task, '：' + title if title else '', identity['contractHash'], identity.get('baseHead') or identity['baseBranch'])])
        found = query_branch_prs(identity, identity['branch'], identity['baseBranch'])
        if done.returncode and not found:
            raise WorkflowError('PR_CREATE_FAILED', task, (done.stderr or done.stdout or '').strip(), identity['repository'],
                                'resolve the error; retry bind-pr --create')
        created = not done.returncode
    if len(found) != 1:
        raise WorkflowError('PR_AMBIGUOUS', task, sorted(node.get('number') for node in found), identity['repository'],
                            'close the extra open pull requests of branch %s; retry bind-pr' % identity['branch'])
    node = found[0]
    number = node.get('number')
    if type(number) is not int or number < 1 or node.get('headRefName') != identity['branch'] or node.get('url') != pull_url(identity, number):
        raise WorkflowError('GITHUB_BINDING_MISMATCH', task, 'pull request number, branch and repository URL identity', identity['repository'], 'retry bind-pr')
    if node.get('headRefOid') != head:
        raise WorkflowError('PR_HEAD_MISMATCH', task, {'pr': number, 'prHead': node.get('headRefOid'), 'localHead': head}, pull_url(identity, number),
                            'push the checked HEAD or reconcile the pull request head; retry bind-pr')
    bound = dict(tracked, pr=number, prState='created')
    atomic_publish(root, derived_id('bind-pr-', task, number, head), {binding_path(root, task): encode(dict({'schemaVersion': SCHEMA_VERSION}, **bound))},
                   allowed_roots=[root])
    return {'status': 'bound', 'taskId': task, 'pr': number, 'url': pull_url(identity, number), 'created': created, 'head': head,
            'binding': binding_path(root, task).relative_to(Path(tree).resolve()).as_posix(),
            'next': ['commit the binding file', 'push', 'capture-head --task %s --transaction cap-bound-%s-<12 characters of HEAD>' % (task, task)]}


PR_HEAD_POLL = (30, 2)      # seconds to wait for GitHub to report a pushed head, and the pause between reads


def _tree_git(task, tree, timeout=60):
    def git(*arguments, timeout=timeout):
        done = subprocess.run(['git', '-C', tree, *arguments], capture_output=True, text=True, encoding='utf-8', timeout=timeout,
                              env=dict(os.environ, GIT_TERMINAL_PROMPT='0'))
        if done.returncode:
            raise WorkflowError('WORKTREE_QUERY_FAILED', task, (done.stderr or done.stdout).strip(), tree, 'resolve; retry')
        return done.stdout.strip()
    return git


def _published_head(git, branch):
    """The head GitHub has for a branch, read from the URL a push would go to."""
    found = git('ls-remote', git('remote', 'get-url', '--push', 'origin'), 'refs/heads/' + branch, timeout=90).split()
    return found[0] if found else None


def _publish_head(root, identity, task):
    """Push the task branch when GitHub does not have its HEAD, wait until the bound pull request reports that head, and
    capture it. Returns the published head."""
    import time
    tree, branch = identity['worktree'], identity['branch']
    git = _tree_git(task, tree)
    head = git('rev-parse', 'HEAD')
    try:
        if _published_head(git, branch) != head:
            git('push', 'origin', 'HEAD:refs/heads/' + branch, timeout=120)
        waited = 0
        while query_github(identity).get('headRefOid') != head:
            if waited >= PR_HEAD_POLL[0]:
                raise WorkflowError('REMOTE_HEAD_UNVERIFIED', task, {'pr': identity['pr'], 'head': head}, pull_url(identity), 'wait for GitHub; capture-head')
            time.sleep(PR_HEAD_POLL[1])
            waited += PR_HEAD_POLL[1]
    except WorkflowError as exc:
        if exc.diagnostic['code'] == 'REMOTE_HEAD_UNVERIFIED':
            raise
        raise WorkflowError('REMOTE_HEAD_UNVERIFIED', task, {'head': head, 'error': exc.diagnostic.get('missing')}, branch,
                            'git push origin ' + branch + '; capture-head') from exc
    capture_heads(root, [task], 'cap-bound-%s-%s' % (task, head[:12]))
    return head


def bind_and_publish_pr(root, task, create=True):
    """What the bridge does for a finished task whose pull request is not bound: publish the branch, bind the pull request
    (creating it when GitHub has none), commit the binding file, push it and capture the head the reviewer will see.
    A task whose pull request is already bound only has its head published and captured."""
    root = Path(root).resolve()
    identity = read_identities(root)['tasks'].get(task)
    if not identity:
        raise WorkflowError('TASK_BINDING_MISSING', task, 'task binding', binding_path(root, task), 'prepare-task before bind-pr')
    if identity['prState'] == 'created':
        return {'status': 'head_published', 'taskId': task, 'pr': identity['pr'], 'head': _publish_head(root, identity, task)}
    tree, branch = identity['worktree'], identity['branch']
    git = _tree_git(task, tree)
    head = git('rev-parse', 'HEAD')
    if _published_head(git, branch) != head:
        try:
            git('push', 'origin', 'HEAD:refs/heads/' + branch, timeout=120)
        except WorkflowError as exc:
            raise WorkflowError('REMOTE_HEAD_UNVERIFIED', task, {'head': head, 'push': exc.diagnostic.get('missing')}, branch,
                                'git push origin ' + branch + '; capture-head') from exc
    bound = bind_pr(root, task, create=create)
    number = bound['pr']
    try:
        relative = binding_path(root, task).relative_to(Path(tree).resolve()).as_posix()
        git('add', '--', relative)
        git('commit', '-m', 'chore(%s): bind PR identity' % task, '--', relative)
        _publish_head(root, dict(identity, pr=number, prState='created'), task)
    except (WorkflowError, subprocess.SubprocessError, OSError) as exc:
        raise WorkflowError('PR_UNBOUND', task, {'pr': number, 'error': exc.diagnostic if isinstance(exc, WorkflowError) else str(exc)},
                            binding_path(root, task), 'commit the binding file, push, capture-head') from exc
    return dict(bound, status='bound_published', head=git('rev-parse', 'HEAD'))


def preparation_control_changes(root, task_docs, task, target_identities):
    """Carry what this checkout has verified about other tasks into a new checkout.

    Head evidence goes along where the new checkout holds the same identity; review records and intents go along
    for the tasks it knows. A task without matching evidence here is simply not carried: the new checkout projects
    landed tasks from GitHub and asks for capture-head on whatever it has to act on.
    """
    empty = {'schemaVersion': SCHEMA_VERSION, 'tasks': {}}
    source_heads = require_schema(read_json(Path(root) / HEADS, empty), Path(root) / HEADS)
    source_intents = require_schema(read_json(Path(root) / INTENTS, empty), Path(root) / INTENTS)
    heads = {'schemaVersion': SCHEMA_VERSION, 'tasks': {}}
    for other, identity in target_identities.items():
        proof = source_heads.get('tasks', {}).get(other)
        if other != task and proof and proof.get('bindingHash') == identity_hash(identity):
            heads['tasks'][other] = copy.deepcopy(proof)
    known = set(target_identities) | {task}
    reviews = read_code_reviews(root, stored=True)
    reviews['records'] = [record for record in reviews['records'] if record['taskId'] in known]
    intents = {'schemaVersion': SCHEMA_VERSION, 'tasks': {
        other: intent for other, intent in source_intents.get('tasks', {}).items() if other in known}}
    return {Path(task_docs) / HEADS: encode(heads), Path(task_docs) / CODE_REVIEWS: encode(reviews),
            Path(task_docs) / INTENTS: encode(intents)}


_CACHED_WINDOWS_USER_SID = None


def ensure_windows_worktree_user_acl(target_dir, main_dir=None):
    """On Windows non-system volumes (e.g. `D:\\`), newly created worktree directories often inherit only
    `Authenticated Users: Modify` (`writeOwner=false`) without an explicit `FullControl` allow ACE for the
    current user SID, causing confined Windows sandboxes (such as `dsh --profile acp`) to fail provisioning
    and spawn `acl-recovery-*` sibling folders. Idempotently grant explicit `(OI)(CI)F` to the current user SID
    ONLY on `target_dir` (and its `.git/worktrees/<name>` metadata dir if present), never touching parent/sibling dirs."""
    import os
    global _CACHED_WINDOWS_USER_SID
    if os.name != 'nt':
        return False
    target_p = Path(target_dir).resolve()
    if not target_p.is_dir():
        return False
    if _CACHED_WINDOWS_USER_SID is None:
        sid = ''
        try:
            proc = subprocess.run(
                ['whoami', '/user', '/fo', 'csv', '/nh'],
                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=5,
            )
            if proc.returncode == 0:
                m = re.search(r'(S-1-5-[0-9-]+)', proc.stdout)
                if m:
                    sid = m.group(1)
        except Exception:
            sid = ''
        _CACHED_WINDOWS_USER_SID = sid
    if not _CACHED_WINDOWS_USER_SID:
        return False
    grant_arg = '*%s:(OI)(CI)F' % _CACHED_WINDOWS_USER_SID
    dirs_to_grant = [target_p]
    if main_dir is not None:
        wt_git_meta = Path(main_dir).resolve() / '.git/worktrees' / target_p.name
        if wt_git_meta.is_dir():
            dirs_to_grant.append(wt_git_meta)
    ok = False
    for d in dirs_to_grant:
        try:
            r = subprocess.run(
                ['icacls', str(d), '/grant', grant_arg, '/Q'],
                capture_output=True, timeout=10,
            )
            if r.returncode == 0:
                ok = True
        except Exception:
            pass
    return ok


def _tree_state(tree):
    """Size and modification time of every file under a worktree: enough to tell whether anyone wrote there since.

    Hashing the content answered the same question by reading the whole worktree, two or three times per preparation.
    """
    import os
    state = {}
    for folder, _, names in os.walk(str(tree)):
        for name in names:
            path = os.path.join(folder, name)
            try:
                status = os.stat(path)
            except OSError:
                continue
            state[os.path.relpath(path, str(tree))] = (status.st_size, status.st_mtime_ns)
    return state


def _repo_slug_for_dir(main_dir):
    slug = re.sub(r'[^A-Za-z0-9._-]', '-', Path(main_dir).resolve().name).strip('-')
    return slug or 'my-project'


def diagnose_repository_remote(main_dir):
    """Inspect whether `main_dir` has a hosted GitHub `origin` remote ready for S7 worktree/PR lifecycle.

    Returns `None` when `origin` resolves cleanly to `github.com`, or a structured diagnostic dict with
    actionable setup commands (`gh repo create ... --private --source . --remote origin --push`) otherwise.
    """
    from github_stack import parse_remote
    main = Path(main_dir).resolve()
    slug = _repo_slug_for_dir(main)
    create_cmd = 'gh repo create %s --private --source . --remote origin --push' % slug
    origin_proc = subprocess.run(
        ['git', '-C', str(main), 'remote', 'get-url', 'origin'],
        capture_output=True, text=True, encoding='utf-8', timeout=30,
    )
    origin_url = origin_proc.stdout.strip() if origin_proc.returncode == 0 else ''
    if origin_proc.returncode != 0 or not origin_url:
        return {
            'code': 'LOCAL_REPO_NO_GITHUB_REMOTE',
            'hasOrigin': False,
            'originUrl': '',
            'host': None,
            'suggestedCommand': create_cmd,
            'message': '当前仓库未配置 origin 远端（S7 准备任务工作树、核验 PR 与合并均依赖 GitHub 远端）。可在项目根目录一键创建并绑定私有仓库：' + create_cmd,
        }
    parsed = parse_remote(origin_url)
    if not parsed:
        set_url_cmd = 'git remote set-url origin https://github.com/<OWNER>/%s.git' % slug
        return {
            'code': 'LOCAL_REPO_NO_GITHUB_REMOTE',
            'hasOrigin': True,
            'originUrl': origin_url,
            'host': None,
            'suggestedCommand': set_url_cmd,
            'createCommand': create_cmd,
            'message': '当前 origin (%s) 是本地路径而非托管仓库地址，S7 无法查询或合并 PR。请将 origin 指向 GitHub 托管仓库（%s），或删除本地 origin 后执行：%s' % (origin_url, set_url_cmd, create_cmd),
        }
    host, repository = parsed
    if host != 'github.com':
        return {
            'code': 'NON_GITHUB_REMOTE',
            'hasOrigin': True,
            'originUrl': origin_url,
            'host': host,
            'repository': repository,
            'suggestedCommand': 'git remote set-url origin https://github.com/%s.git' % repository,
            'message': '当前 origin 指向 %s (%s)，gh CLI 默认查询与自动合并仅面向 GitHub 托管远端。' % (host, repository),
        }
    return None


def planned_identity(root, task, plan=None):
    """The identity a task is prepared with, in stored form.

    The project's conventions give every field: the repository of the main checkout's origin, the branch and base
    branch of the handoff settings, a sibling directory named after the repository and the task, and the current
    contract. This checkout's local plan for the task overrides them, and explicit arguments override the plan.
    """
    import os
    root = Path(root)
    main = main_checkout(root)
    chosen = dict(read_local(root)['plans'].get(task) or {})
    chosen.update({key: value for key, value in (plan or {}).items() if value is not None})
    unknown = sorted(set(chosen) - {'repository', 'host', 'worktree', 'branch', 'baseBranch', 'planning', 'parent'})
    if unknown:
        raise WorkflowError('TASK_PLAN_INVALID', task, unknown, root / LOCAL, 'a plan holds repository, host, worktree, branch, baseBranch, planning and parent only')
    import maintain_docs
    contract = maintain_docs.state(root)[1]['contracts'].get(task)
    if not contract:
        raise WorkflowError('TASK_UNKNOWN', task, 'a task of the current documents', root, 'use a task ID from the task table')
    if not chosen.get('repository'):
        from github_stack import parse_remote
        origin = subprocess.run(['git', '-C', main, 'remote', 'get-url', 'origin'], capture_output=True, text=True, encoding='utf-8', timeout=30)
        parsed = parse_remote(origin.stdout.strip()) if origin.returncode == 0 else None
        if not parsed:
            diag = diagnose_repository_remote(main) or {}
            guidance = (
                (diag.get('message') or '纯本地仓库尚未绑定 GitHub origin 远端')
                + '；或显式指定已绑定远端的仓库：prepare-task --task ' + task + ' --repository OWNER/REPO --transaction ID'
            )
            raise WorkflowError('TASK_REPOSITORY_UNKNOWN', task, 'an origin remote of the main checkout that names a hosted repository', main, guidance)
        chosen['repository'] = parsed[1]
        if parsed[0] != 'github.com':
            chosen.setdefault('host', parsed[0])
    handoff = (read_json(root / '_run/presentation.json', {}) or {}).get('handoff') or {}
    worktree = chosen.get('worktree') or '../' + (handoff.get('repo') or chosen['repository'].split('/')[1]) + '-' + task.lower()
    if _absolute_notation(worktree):
        worktree = Path(os.path.relpath(worktree, main)).as_posix()
    identity = {'taskId': task, 'repository': chosen['repository'], 'worktree': worktree,
                'branch': chosen.get('branch') or (handoff.get('branchPrefix') or 'task/') + task,
                'baseBranch': chosen.get('baseBranch') or handoff.get('mainBranch') or 'main',
                'contractHash': contract['hash'], 'setupState': 'planned', 'prState': 'uncreated'}
    for key in ('host', 'planning', 'parent'):
        if chosen.get(key) is not None:
            identity[key] = chosen[key]
    return identity


def prepare_task(root, task, transaction_id, plan=None):
    """Create the task's worktree and its binding file.

    The binding file is written in the new worktree only, to be committed on the task's branch; it reaches the base
    branch with the task's pull request. The main checkout records the prepared identity in its local task record
    and changes no tracked file. A task that is already prepared only resumes its own preparation.
    """
    root = Path(root).resolve()
    _validate_id(transaction_id)
    _validate_id(task)
    roots = resolve_roots(root)
    values = read_identities(root)
    preparation_path = root / '_run/preparations' / (transaction_id + '.json')
    previous = read_json(preparation_path)
    def git(worktree, *args, allow_missing=False):
        result = subprocess.run(['git', '-C', str(worktree), *args], capture_output=True, text=True, encoding='utf-8', timeout=60)
        if result.returncode and not (allow_missing and result.returncode == 1):
            raise WorkflowError('WORKTREE_PREPARATION_FAILED', task, result.stderr.strip(), worktree, 'prepare-task --task ' + task + ' --transaction ' + transaction_id)
        return result
    binding = values['tasks'].get(task)
    if binding is not None:
        identity = ('taskId', 'repository', 'worktree', 'branch', 'mainWorktree', 'baseBranch')
        if not previous or previous.get('taskId') != task or any(previous.get('binding', {}).get(field) != binding.get(field) for field in identity):
            raise WorkflowError('PREPARATION_IDENTITY_MISMATCH', task, 'original preparation transaction', preparation_path,
                                'this task is already prepared; continue in its worktree, or resume the original prepare-task transaction')
        top = git(binding['worktree'], 'rev-parse', '--show-toplevel').stdout.strip()
        branch = git(binding['worktree'], 'branch', '--show-current').stdout.strip()
        remote = git(binding['worktree'], 'remote', 'get-url', 'origin').stdout.strip()
        if str(Path(top).resolve()) != str(Path(binding['worktree']).resolve()) or branch != binding['branch'] or not remote_matches(remote, binding):
            raise WorkflowError('WORKTREE_BINDING_MISMATCH', task, 'recorded worktree and branch', binding['worktree'], 'restore original worktree binding')
        return capture_head(root, task, derived_id('prepare-', transaction_id, binding, git(binding['worktree'], 'rev-parse', 'HEAD').stdout.strip()), bootstrap=True)
    binding = _resolve(planned_identity(root, task, plan), main_checkout(root))
    validate_binding(binding, task, root / LOCAL)
    main = Path(binding['mainWorktree']).resolve()
    target = Path(binding['worktree']).resolve()
    if main != Path(roots['projectRoot']):
        raise WorkflowError('MAIN_WORKTREE_MISMATCH', task, roots['projectRoot'], main, 'run prepare-task from the documentation root of the main checkout')
    top = Path(git(main, 'rev-parse', '--show-toplevel').stdout.strip()).resolve()
    branch = git(main, 'branch', '--show-current').stdout.strip()
    origin_probe = subprocess.run(['git', '-C', str(main), 'remote', 'get-url', 'origin'], capture_output=True, text=True, encoding='utf-8', timeout=30)
    if origin_probe.returncode != 0 or not origin_probe.stdout.strip():
        diag = diagnose_repository_remote(main) or {}
        raise WorkflowError(
            'TASK_REPOSITORY_UNKNOWN',
            task,
            'an origin remote matching ' + str(binding.get('repository')),
            main,
            diag.get('message') or ('gh repo create ' + _repo_slug_for_dir(main) + ' --private --source . --remote origin --push'),
        )
    remote = origin_probe.stdout.strip()
    if top != main or branch != binding['baseBranch'] or not remote_matches(remote, binding):
        raise WorkflowError('MAIN_WORKTREE_MISMATCH', task, 'repository/root/base branch identity', main, 'restore declared main checkout')
    if target.exists():
        raise WorkflowError('WORKTREE_TARGET_OCCUPIED', task, str(target), root / LOCAL, 'resolve occupied target before prepare-task')
    if git(main, 'show-ref', '--verify', '--quiet', 'refs/heads/' + binding['branch'], allow_missing=True).returncode == 0:
        raise WorkflowError('TASK_BRANCH_OCCUPIED', task, binding['branch'], main, 'recover the existing task ownership; do not create a second branch')
    base_head = git(main, 'rev-parse', 'HEAD').stdout.strip()
    if not binding.get('parent'):
        # P0-2: Verify main checkout HEAD is not stale behind already-merged tasks recorded in runtime-state.json!
        rt_snap = read_json(root / SNAPSHOT, {}) or {}
        rt_tasks = rt_snap.get('tasks') if isinstance(rt_snap, dict) else None
        if isinstance(rt_tasks, dict):
            stale_merged = []
            for m_tid, m_ent in rt_tasks.items():
                if not isinstance(m_ent, dict) or m_ent.get('githubState') != 'MERGED':
                    continue
                mc = m_ent.get('mergeCommit')
                if isinstance(mc, str) and re.fullmatch(r'[0-9a-f]{40,64}', mc):
                    anc = subprocess.run(
                        ['git', '-C', str(main), 'merge-base', '--is-ancestor', mc, base_head],
                        capture_output=True, text=True, encoding='utf-8', timeout=15,
                    )
                    if anc.returncode != 0:
                        stale_merged.append((m_tid, mc))
            if stale_merged:
                pull_env = dict(__import__('os').environ, GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='never')
                try:
                    subprocess.run(
                        ['git', '-C', str(main), '-c', 'http.lowSpeedLimit=100', '-c', 'http.lowSpeedTime=5', 'pull', '--ff-only', 'origin', binding['baseBranch']],
                        stdin=subprocess.DEVNULL, capture_output=True, env=pull_env, timeout=20,
                    )
                except Exception:
                    pass
                base_head = git(main, 'rev-parse', 'HEAD').stdout.strip()
                still_behind = [
                    m_tid for m_tid, mc in stale_merged
                    if subprocess.run(['git', '-C', str(main), 'merge-base', '--is-ancestor', mc, base_head], capture_output=True, timeout=15).returncode != 0
                ]
                if still_behind:
                    raise WorkflowError(
                        'MAIN_CHECKOUT_BEHIND_MERGED',
                        task,
                        still_behind,
                        main,
                        'git -C "' + str(main) + '" pull --ff-only origin ' + binding['baseBranch'] + '; then retry prepare-task',
                    )
    parent_verification = None
    if binding.get('parent'):
        # The task continues an open pull request: its worktree starts at that pull request's head. A single open
        # pull request is enough; GitHub creates the stack object when the second layer is submitted.
        number = binding['parent']['pr']
        raw = query_github(dict(binding, pr=number))
        if (not isinstance(raw, dict) or raw.get('number') != number or raw.get('url') != pull_url(binding, number) or not raw.get('headRefName')
                or not isinstance(raw.get('headRefOid'), str) or not re.fullmatch(r'[0-9a-f]{40,64}', raw['headRefOid'])):
            raise WorkflowError('PARENT_PR_INVALID', task, number, pull_url(binding, number), 'name an existing pull request of this repository as parent')
        if raw.get('state') != 'OPEN':
            raise WorkflowError('PARENT_PR_NOT_OPEN', task, {'pr': number, 'state': raw.get('state')}, pull_url(binding, number),
                                'a landed parent needs no parent: prepare the task from the base branch; otherwise name the open pull request it builds on')
        base_head = raw['headRefOid']
        available = subprocess.run(['git', '-C', str(main), 'cat-file', '-e', base_head + '^{commit}'], capture_output=True, text=True, encoding='utf-8')
        if available.returncode:
            git(main, 'fetch', '--no-tags', 'origin', raw['headRefName'])
            git(main, 'cat-file', '-e', base_head + '^{commit}')
        parent_verification = {'pr': number, 'head': base_head, 'branch': raw['headRefName'], 'state': raw['state'], 'verifiedAt': utc_now()}
    prepared = {**binding, 'setupState': 'ready', 'baseHead': base_head}
    comparable = lambda value: {key: entry for key, entry in (value or {}).items() if key != 'contractHash'}
    if previous and (previous.get('taskId') != task or comparable(previous.get('plannedBinding')) != comparable(binding)):
        raise WorkflowError('PREPARATION_IDENTITY_MISMATCH', task, 'same planned binding', preparation_path, 'use original preparation inputs')
    from workflow_data import _replace
    record = {'schemaVersion': SCHEMA_VERSION, 'recordId': transaction_id, 'taskId': task,
              'status': 'creating', 'plannedBinding': binding, 'binding': prepared, 'baseHead': base_head,
              'setupMode': 'open-chain' if parent_verification else 'new-task', 'parentVerification': parent_verification}
    _replace(preparation_path, encode(record))
    created = False
    owned_state = None
    binding_committed = False
    try:
        git(main, 'worktree', 'add', '-b', binding['branch'], str(target), base_head)
        created = True
        ensure_windows_worktree_user_acl(target, main)
        owned_state = _tree_state(target)
        record['status'] = 'created'
        _replace(preparation_path, encode(record))
        try:
            docs_relative = root.relative_to(main)
        except ValueError as exc:
            raise WorkflowError('DOCS_OUTSIDE_REPOSITORY', task, str(root), main, 'commit the task documentation inside the repository before preparation') from exc
        task_docs = target / docs_relative
        if not task_docs.is_dir():
            raise WorkflowError('TASK_DOCS_NOT_COMMITTED', task, str(docs_relative), target, 'commit current contract documentation on the declared base; retry preparation')
        import maintain_docs
        _, task_analysis = maintain_docs.state(task_docs)
        actual_contract = task_analysis['contracts'].get(task)
        if not actual_contract or actual_contract['hash'] != binding['contractHash']:
            raise WorkflowError('TASK_CONTRACT_NOT_COMMITTED', task, binding['contractHash'], task_docs, 'commit the current task contract on the declared base before preparing its worktree')
        import install_project
        install_project.install(task_docs, target, worktree_only=True)
        owned_state = _tree_state(target)
        target_identities = _tracked(task_docs)
        if task in target_identities:
            raise WorkflowError('TASK_BINDING_EXISTS', task, 'no binding for this task on the declared base', binding_path(task_docs, task),
                                'a task that already has a binding continues in its own worktree and pull request')
        from workflow_data import control_ignore_changes
        local = read_local(root)
        local['prepared'][task] = stored_identity(prepared)
        local['plans'].pop(task, None)
        changes = {binding_path(task_docs, task): encode(dict({'schemaVersion': SCHEMA_VERSION}, **stored_identity(prepared))),
                   root / LOCAL: encode(local)}
        changes.update(preparation_control_changes(root, task_docs, task, target_identities))
        changes.update(control_ignore_changes(root))
        atomic_publish(root, derived_id('prepare-binding-', transaction_id), changes, allowed_roots=[root, task_docs])
        record['taskDocs'] = str(task_docs)

        binding_committed = True
        record['status'] = 'ready'
        _replace(preparation_path, encode(record))
        atomic_publish(root, derived_id('prepare-task-record-', transaction_id), {task_docs / '_run/preparations' / (transaction_id + '.json'): encode(record)}, allowed_roots=[root, task_docs])
        capture_head(task_docs, task, derived_id('prepare-', transaction_id, 'task', base_head), bootstrap=True)
    except Exception as exc:
        record.update(status='failed', error=str(exc))
        if created and not binding_committed:
            try:
                actual_state = _tree_state(target)
                if actual_state != owned_state:
                    raise WorkflowError('PREPARATION_ROLLBACK_CONFLICT', task, 'worktree changed after owned setup writes', target, 'preserve unexpected work; reconcile preparation before retry')
                git(main, 'worktree', 'remove', '--force', str(target))
                # The branch was created here and nothing was committed on it. `branch -d` refuses a branch that starts at
                # a pull request head not merged into the base, and the leftover branch then blocks the retry.
                if git(main, 'rev-parse', 'refs/heads/' + binding['branch']).stdout.strip() != base_head:
                    raise WorkflowError('PREPARATION_ROLLBACK_CONFLICT', task, 'branch moved after it was created', binding['branch'], 'preserve unexpected commits; reconcile preparation before retry')
                git(main, 'branch', '-D', binding['branch'])
                record['restored'] = True
            except WorkflowError as restore_error:
                record.update(status='rollback_failed', restoreError=restore_error.diagnostic)
        _replace(preparation_path, encode(record))
        raise
    return capture_head(root, task, derived_id('prepare-', transaction_id, prepared, base_head), bootstrap=True)


def read_code_reviews(root, stored=False):
    """Validated code-review records. Hashes recorded before 2.1.0 are returned as their migrated equivalents;
    stored=True returns the records exactly as written, for appending to the file."""
    path = Path(root) / CODE_REVIEWS
    value = require_schema(read_json(path, {'schemaVersion': SCHEMA_VERSION, 'records': []}), path)
    if not isinstance(value.get('records'), list):
        raise WorkflowError('CODE_REVIEW_INVALID', str(root), 'records array', path, 'repair authoritative review records')
    ids, keys = set(), set()
    for record in value['records']:
        if not isinstance(record, dict):
            raise WorkflowError('CODE_REVIEW_INVALID', str(root), 'record object', path, 'correct authoritative review input')
        required = ('recordId', 'taskId', 'contractHash', 'head', 'round', 'verdict', 'reworkItems', 'evidence')
        missing = [field for field in required if field not in record]
        if missing:
            raise WorkflowError('CODE_REVIEW_INCOMPLETE', record.get('taskId', 'unknown'), missing, path, 'complete review record')
        if any(not isinstance(record[field], str) or not record[field] for field in ('recordId', 'taskId', 'contractHash', 'head')):
            raise WorkflowError('CODE_REVIEW_INVALID', record.get('taskId', 'unknown'), 'nonempty record/task/contract/head identity', path, 'complete review record')
        if type(record['round']) is not int or record['round'] < 1 or record['verdict'] not in ('pass', 'rework', 'doc-issue'):
            raise WorkflowError('CODE_REVIEW_INVALID', record['taskId'], 'positive round and pass/rework/doc-issue verdict', path, 'correct review record')
        if (not isinstance(record['reworkItems'], list) or not isinstance(record['evidence'], list) or not record['evidence']
                or not all(isinstance(item, str) and item.strip() for item in record['reworkItems'] + record['evidence'])):
            raise WorkflowError('CODE_REVIEW_INCOMPLETE', record['taskId'], 'reworkItems array and evidence', path, 'complete review record')
        if record['verdict'] == 'rework' and not record['reworkItems']:
            raise WorkflowError('CODE_REVIEW_INCOMPLETE', record['taskId'], 'rework items', path, 'complete review record')
        if record['verdict'] == 'pass' and record['reworkItems']:
            raise WorkflowError('CODE_REVIEW_INVALID', record['taskId'], 'pass requires no unresolved rework items', path, 'resolve review contradiction')
        key = tuple(record[field] for field in ('taskId', 'contractHash', 'head', 'round'))
        if record['recordId'] in ids or key in keys:
            raise WorkflowError('EVIDENCE_CONFLICT', record['taskId'], 'duplicate review identity', path, 'resolve duplicate authoritative record')
        ids.add(record['recordId'])
        keys.add(key)
    if not stored:
        from handoff_contract import hash_equivalents
        equivalents = hash_equivalents(root)
        for record in value['records']:
            record['contractHash'] = equivalents.get(record['taskId'], {}).get(record['contractHash'], record['contractHash'])
    return value


def record_code_review(root, record, transaction_id):
    root = Path(root).resolve()
    _validate_id(transaction_id)
    records = read_code_reviews(root)
    if not isinstance(record, dict):
        raise WorkflowError('CODE_REVIEW_INVALID', root.name, 'review record object', root / CODE_REVIEWS, 'provide explicit review JSON')
    for old in records['records']:
        same_key = all(old.get(field) == record.get(field) for field in ('taskId', 'contractHash', 'head', 'round'))
        if old.get('recordId') == record.get('recordId') or same_key:
            if old != record:
                raise WorkflowError('EVIDENCE_CONFLICT', str(record.get('taskId')), 'same review identity, different evidence', root / CODE_REVIEWS, 'resolve contradictory evidence')
            return {'status': 'pass', 'recordId': record['recordId'], 'next': 'refresh-runtime --transaction ID'}
    # A new record is judged on its own content first; stored records above are replayed as they are.
    from handoff_contract import evidence_located
    doc_issue = record.get('verdict') == 'doc-issue'
    upstream = re.compile(r'(?:01-约束|02-设计|03-质量|04-执行)[/\\]+[\w-]')
    if doc_issue and not any(upstream.search(str(record.get(field) or ''))
                             for field in ('evidence', 'findings', 'summary', 'description', 'reworkItems')):
        raise WorkflowError('DOC_ISSUE_INVALID_SCOPE', str(record.get('taskId')), '至少引用一处上游规范或设计文档路径',
                            root / CODE_REVIEWS, 'doc-issue 仅用于上游规范/设计文档矛盾；任务笔记或本任务代码问题请按性质改判 rework（确需修改）或 pass（仅措辞/非阻断建议）')
    if not all(evidence_located(item) or (doc_issue and isinstance(item, str) and upstream.search(item))
               for item in record.get('evidence') or []):
        raise WorkflowError('CODE_REVIEW_EVIDENCE_UNLOCATED', str(record.get('taskId')), 'file:line, section or ID, command with exit code, or URL in every evidence entry',
                            root / CODE_REVIEWS, 'point each evidence entry at something checkable; retry record-review')
    bindings, _ = _inputs(root)
    task = record.get('taskId')
    binding = bindings['tasks'].get(task)
    if not binding or record.get('head') != binding.get('head') or record.get('contractHash') != binding.get('contractHash'):
        raise WorkflowError('CODE_REVIEW_BINDING_MISMATCH', str(task), 'current task contract and head', root / BINDINGS, 'bind reviewed task/head/contract')
    if binding['setupState'] != 'ready' or not binding.get('head'):
        raise WorkflowError('CODE_REVIEW_HEAD_MISSING', task, 'committed ready worktree head', root / BINDINGS, 'commit implementation; bind exact head; refresh-runtime')
    assert_control_untracked(root)
    runtime = read_runtime(root, [task])
    if runtime['status'] != 'current':
        raise WorkflowError('CODE_REVIEW_RUNTIME_UNVERIFIED', task, 'current captured head and GitHub state', root / SNAPSHOT, 'capture-head; retry record-review')
    landed = runtime['status'] == 'current' and runtime['tasks'][task].get('githubState') == 'MERGED'
    if landed:
        if binding.get('checkoutRole') != 'main' or record.get('githubHead') != binding.get('remoteHead') or record.get('mergeCommit') != runtime['tasks'][task].get('mergeCommit'):
            raise WorkflowError('LANDED_REVIEW_EVIDENCE_MISMATCH', task, 'main reviewHead plus githubHead/mergeCommit facts', root / HEADS, 'capture-head in main; record exact landed evidence')
    elif binding['prState'] == 'created' and binding['head'] != binding.get('remoteHead'):
        raise WorkflowError('CODE_REVIEW_REMOTE_HEAD_MISMATCH', task, 'reviewed head published on bound PR', root / HEADS, 'publish checked head; capture-head; retry record-review')
    verify_local_head(binding)
    import maintain_docs
    _, analysis = maintain_docs.state(root)
    contract = analysis['contracts'].get(task)
    if not contract or contract['hash'] != record['contractHash']:
        raise WorkflowError('CODE_REVIEW_CONTRACT_STALE', task, 'current analyzed contract hash', root / '_run/task-contracts.json', 'review current contract')
    previous = [item for item in records['records'] if item['taskId'] == task and item['contractHash'] == record['contractHash']]
    expected_round = max((item['round'] for item in previous), default=0) + 1
    if record.get('round') != expected_round:
        raise WorkflowError('CODE_REVIEW_ROUND_INVALID', task, expected_round, root / CODE_REVIEWS, 'use next review round')
    candidate = {'schemaVersion': SCHEMA_VERSION, 'records': read_code_reviews(root, stored=True)['records'] + [copy.deepcopy(record)]}
    # Validate candidate with exactly the same reader contract without writing to the project.
    import tempfile
    with tempfile.TemporaryDirectory(prefix='review-record-') as temp:
        path = Path(temp) / CODE_REVIEWS
        path.parent.mkdir(parents=True)
        path.write_bytes(encode(candidate))
        read_code_reviews(temp)
    atomic_publish(root, derived_id('code-review-', transaction_id), {root / CODE_REVIEWS: encode(candidate)})
    return {'status': 'pass', 'recordId': record['recordId'], 'next': 'refresh-runtime --transaction ID'}


def verify_local_head(binding):
    task = binding['taskId']
    def value(*args):
        result = subprocess.run(['git', '-C', binding['executionRoot'], *args], capture_output=True, text=True, encoding='utf-8', timeout=30)
        if result.returncode:
            raise WorkflowError('WORKTREE_QUERY_FAILED', task, result.stderr.strip(), binding['executionRoot'], 'restore reviewed worktree')
        return result.stdout.strip()
    if (str(Path(value('rev-parse', '--show-toplevel')).resolve()) != str(Path(binding['executionRoot']).resolve())
            or value('branch', '--show-current') != binding['executionBranch']
            or not remote_matches(value('remote', 'get-url', 'origin'), binding)
            or value('rev-parse', 'HEAD') != binding['head']):
        raise WorkflowError('REVIEW_CHECKOUT_MISMATCH', task, 'recorded repository/worktree/branch/head', binding['worktree'], 'checkout exact reviewed head')
    pending = uncommitted_paths(binding['executionRoot'])
    if pending:
        raise WorkflowError('REVIEW_CHECKOUT_DIRTY', task, 'committed review tree; uncommitted: ' + _listed(pending), binding['worktree'],
                            'commit authorized task changes before review')


def assert_control_untracked(root):
    root = Path(root).resolve()
    project = Path(resolve_roots(root)['projectRoot'])
    control = [root / HEADS, root / CODE_REVIEWS, root / 'docs-data.js', root / '_run/dispatch.json', root / '_run/runtime-state.json']
    relative = [str(path.relative_to(project)).replace('\\', '/') for path in control]
    result = subprocess.run(['git', '-C', str(project), '-c', 'core.quotepath=false', 'ls-files', '--', *relative], capture_output=True, text=True, encoding='utf-8', timeout=30)
    if result.returncode:
        raise WorkflowError('WORKTREE_QUERY_FAILED', root.name, result.stderr.strip(), project, 'restore Git project identity')
    tracked = [line for line in result.stdout.splitlines() if line]
    if tracked:
        raise WorkflowError('LOCAL_CONTROL_TRACKED', root.name, tracked, project,
                            'remove these derived/control files from the Git index with git rm --cached, retain local files, commit static sources, then capture-head')


def _capture(root, roots, task, identity, transaction_id, bootstrap, previous):
    """The head evidence of one task as this checkout sees it now."""
    if not identity or identity['setupState'] != 'ready':
        raise WorkflowError('TASK_PREPARATION_REQUIRED', task, 'ready static task identity', binding_path(root, task), 'prepare-task before capture-head')
    remote, remote_head = None, None
    if identity['prState'] == 'created':
        remote = query_github(identity)
        if (not isinstance(remote, dict) or remote.get('number') != identity['pr'] or remote.get('headRefName') != identity['branch']
                or remote.get('url') != pull_url(identity)
                or not isinstance(remote.get('headRefOid'), str) or not re.fullmatch(r'[0-9a-f]{40,64}', remote['headRefOid'])):
            raise WorkflowError('GITHUB_BINDING_MISMATCH', task, 'bound PR identity and head', binding_path(root, task), 'restore PR identity; retry capture-head')
        remote_head = remote['headRefOid']
    landed = bool(remote and remote.get('state') == 'MERGED')
    checkout_role = 'main' if landed else 'task'
    checkout_root = roots['projectRoot'] if landed else identity['worktree']
    checkout_branch = identity.get('baseBranch') if landed else identity['branch']
    if landed and (not identity.get('mainWorktree') or Path(identity['mainWorktree']).resolve() != Path(checkout_root)):
        raise WorkflowError('LANDED_REVIEW_REQUIRES_MAIN', task, identity.get('mainWorktree'), root, 'run capture-head from the declared main documentation root')
    def git(*arguments):
        result = subprocess.run(['git', '-C', checkout_root, *arguments], capture_output=True, text=True, encoding='utf-8', timeout=30)
        if result.returncode:
            raise WorkflowError('WORKTREE_QUERY_FAILED', task, result.stderr.strip(), checkout_root, 'restore review checkout; retry capture-head')
        return result.stdout.strip()
    if (str(Path(git('rev-parse', '--show-toplevel')).resolve()) != str(Path(checkout_root).resolve())
            or git('branch', '--show-current') != checkout_branch
            or not remote_matches(git('remote', 'get-url', 'origin'), identity)):
        raise WorkflowError('WORKTREE_BINDING_MISMATCH', task, 'lifecycle-selected repository/checkout/branch', binding_path(root, task), 'restore the selected checkout')
    pending = [] if bootstrap else uncommitted_paths(checkout_root)
    if pending:
        raise WorkflowError('WORKTREE_DIRTY', task, 'committed code/backfill/static identity; uncommitted: ' + _listed(pending), checkout_root,
                            'commit authorized changes before capture-head')
    head = git('rev-parse', 'HEAD')
    if remote:
        verify_fact(dict(identity, head=head, remoteHead=remote_head), remote, utc_now())
    if landed:
        import maintain_docs
        _, current = maintain_docs.state(root)
        if current['contracts'].get(task, {}).get('hash') != identity['contractHash']:
            raise WorkflowError('CONTRACT_BINDING_STALE', task, 'current contract in committed static identity', binding_path(root, task),
                                'sync the document revision, commit its static identity, then capture-head')
    stack = None
    if landed:
        stack = (previous or {}).get('stack')
    elif identity['prState'] == 'created':
        # Which official stack the pull request is in is read from GitHub each time; the binding file does not say.
        from github_stack import discover_stack, stack_identity
        raw = discover_stack(identity)
        stack = stack_identity(raw, task) if raw is not None else None
    elif identity.get('parent'):
        _parent_check(identity, head, binding_path(root, task))
    return {'head': head, 'remoteHead': remote_head, 'contractHash': identity['contractHash'],
            'bindingHash': identity_hash(identity), 'stack': stack, 'purpose': 'bootstrap' if bootstrap else 'committed',
            'verificationId': transaction_id, 'checkoutRole': checkout_role, 'checkoutRoot': checkout_root, 'checkoutBranch': checkout_branch}


def capture_heads(root, tasks, transaction_id, bootstrap=False):
    """Capture the committed head of each named task, then refresh the runtime once."""
    root = Path(root).resolve()
    _validate_id(transaction_id)
    if not tasks or len(set(tasks)) != len(tasks):
        raise ValueError('capture-head needs distinct task IDs')
    identities = read_identities(root)
    roots = resolve_roots(root)
    records = require_schema(read_json(root / HEADS, {'schemaVersion': SCHEMA_VERSION, 'tasks': {}}), root / HEADS)
    assert_control_untracked(root)
    changed = False
    for task in tasks:
        existing = records['tasks'].get(task)
        proof = _capture(root, roots, task, identities['tasks'].get(task), transaction_id, bootstrap, existing)
        if bootstrap and existing and existing.get('purpose') == 'committed' and all(existing.get(field) == proof[field] for field in ('head', 'remoteHead', 'bindingHash', 'contractHash', 'stack')):
            proof = existing
        if existing != proof:
            records['tasks'][task] = proof
            changed = True
    if changed:
        atomic_publish(root, derived_id('capture-', transaction_id), {root / HEADS: encode(records)})
    return refresh_runtime(root, derived_id('capture-', transaction_id, records))


def capture_head(root, task, transaction_id, bootstrap=False):
    return capture_heads(root, [task], transaction_id, bootstrap)


def archive_control(root, task, destination, transaction_id):
    """Persist immutable task control evidence in the verified main checkout before cleanup."""
    import base64
    root, destination = Path(root).resolve(), Path(destination).resolve()
    _validate_id(transaction_id); _validate_id(task)
    source_roots, target_roots = resolve_roots(root), resolve_roots(destination)
    identities = read_identities(root)
    identity = identities['tasks'].get(task)
    if not identity or not identity.get('mainWorktree') or Path(identity['mainWorktree']).resolve() != Path(target_roots['projectRoot']):
        raise WorkflowError('ARCHIVE_DESTINATION_MISMATCH', task, 'declared mainWorktree docs root', destination, 'use the main checkout documentation root')
    if Path(source_roots['projectRoot']) == Path(target_roots['projectRoot']):
        raise WorkflowError('ARCHIVE_SOURCE_IS_MAIN', task, 'task checkout as source and main checkout as destination', root, 'archive from the bound task checkout')
    branch = subprocess.run(['git', '-C', target_roots['projectRoot'], 'branch', '--show-current'], capture_output=True, text=True, encoding='utf-8')
    if branch.returncode or branch.stdout.strip() != identity['baseBranch']:
        raise WorkflowError('ARCHIVE_MAIN_BRANCH_MISMATCH', task, identity['baseBranch'], destination, 'return the verified main checkout to its declared branch')
    files = [root / HEADS, root / CODE_REVIEWS, root / INTENTS, root / '_run/judgments.jsonl']
    # Journals are bookkeeping of this checkout and were never read back from an archive.
    for directory in ('github-facts', 'review-history', 'split-review-history', 'control-inputs'):
        files.extend((root / '_run' / directory).glob('*.json'))
    contents = {path.relative_to(root).as_posix(): {'sha256': digest(path.read_bytes()), 'base64': base64.b64encode(path.read_bytes()).decode('ascii')}
                for path in sorted(set(files)) if path.is_file()}
    if HEADS not in contents:
        raise WorkflowError('ARCHIVE_HEAD_EVIDENCE_MISSING', task, HEADS, root, 'capture committed head before archiving')
    archive = {'schemaVersion': SCHEMA_VERSION, 'recordId': transaction_id, 'taskId': task, 'identity': stored_identity(identity),
               'sourceWorktree': identity.get('worktreeRelative'), 'docsRelative': source_roots['docsRelative'], 'files': contents}
    archive_path = destination / '_run/control-archive' / task / (transaction_id + '.json')
    if archive_path.exists() and read_json(archive_path) != archive:
        raise WorkflowError('EVIDENCE_CONFLICT', transaction_id, 'immutable control archive', archive_path, 'use original archive payload or a new record ID')
    data = encode(archive)
    receipt = {'schemaVersion': SCHEMA_VERSION, 'taskId': task, 'recordId': transaction_id,
               'archive': str(archive_path), 'sha256': digest(data), 'publication': 'local-main-checkout'}
    atomic_publish(destination, derived_id('archive-', task, transaction_id),
                   {archive_path: data, root / '_run/control-archive-receipts' / (transaction_id + '.json'): encode(receipt)},
                   allowed_roots=[root, destination])
    return {'status': 'pass', **receipt, 'next': 'retain or commit the main-checkout archive before removing the task worktree'}


def restore_control(root, archive_path, transaction_id):
    """Import explicitly selected archived authority, then the caller refreshes live GitHub facts."""
    import base64
    root, archive_path = Path(root).resolve(), Path(archive_path).resolve()
    archive = require_schema(read_json(archive_path), archive_path)
    task = archive.get('taskId')
    identity = read_identities(root)['tasks'].get(task)
    if not identity or not isinstance(archive.get('identity'), dict) or not same_identity(identity, archive['identity']):
        raise WorkflowError('ARCHIVE_IDENTITY_MISMATCH', str(task), 'current committed task identity', archive_path, 'sync the matching static task identity before refresh')
    restored = {}
    for name, item in archive.get('files', {}).items():
        try:
            raw = base64.b64decode(item['base64'], validate=True)
        except (ValueError, KeyError) as exc:
            raise WorkflowError('ARCHIVE_CONTENT_INVALID', str(task), name, archive_path, 'use intact archive evidence') from exc
        if digest(raw) != item.get('sha256'):
            raise WorkflowError('ARCHIVE_CONTENT_INVALID', str(task), name, archive_path, 'use intact archive evidence')
        restored[name] = raw
    if HEADS not in restored:
        raise WorkflowError('ARCHIVE_HEAD_EVIDENCE_MISSING', str(task), HEADS, archive_path, 'select an archive with current head proof')
    head_source = require_schema(json_value(restored[HEADS]), archive_path)
    proof = head_source.get('tasks', {}).get(task)
    if proof and proof.get('bindingHash') != identity_hash(identity) and proof.get('bindingHash') == _earlier_identity_hash(archive['identity']):
        # Evidence archived before 2.1.0 is bound to the archived identity as that release hashed it. The archive is
        # left as it is; the imported copy is bound to the same identity in its current form.
        from handoff_contract import hash_equivalents
        proof = dict(proof, bindingHash=identity_hash(identity))
        if proof.get('contractHash'):
            proof['contractHash'] = hash_equivalents(root).get(task, {}).get(proof['contractHash'], proof['contractHash'])
    elif proof and proof.get('bindingHash') != identity_hash(identity) and proof.get('bindingHash') == identity_hash(archive['identity']):
        # Evidence archived by 2.1.x is bound to an identity that still carried the stack.
        proof = dict(proof, bindingHash=identity_hash(identity))
    if proof:
        proof = current_proof(proof, archive['identity'])
    if not proof or proof.get('bindingHash') != identity_hash(identity):
        raise WorkflowError('ARCHIVE_HEAD_IDENTITY_MISMATCH', str(task), 'matching head verification', archive_path, 'select the current identity archive')
    heads = require_schema(read_json(root / HEADS, {'schemaVersion': SCHEMA_VERSION, 'tasks': {}}), root / HEADS)
    heads['tasks'][task] = proof
    changes = {root / HEADS: encode(heads)}
    if CODE_REVIEWS in restored:
        incoming = require_schema(json_value(restored[CODE_REVIEWS]), archive_path).get('records', [])
        reviews = read_code_reviews(root, stored=True)
        for record in incoming:
            if record.get('taskId') != task:
                continue
            matches = [old for old in reviews['records'] if old['recordId'] == record.get('recordId') or all(old.get(key) == record.get(key) for key in ('taskId', 'contractHash', 'head', 'round'))]
            if matches and any(old != record for old in matches):
                raise WorkflowError('EVIDENCE_CONFLICT', str(task), record.get('recordId'), archive_path, 'resolve conflicting code-review evidence')
            if not matches:
                reviews['records'].append(record)
        changes[root / CODE_REVIEWS] = encode(reviews)
    if INTENTS in restored:
        incoming_intents = require_schema(json_value(restored[INTENTS]), archive_path).get('tasks', {})
        intent = incoming_intents.get(task)
        if intent is not None:
            if intent not in ('doing', 'review'):
                raise WorkflowError('ARCHIVE_INTENT_INVALID', str(task), intent, archive_path, 'use valid task intent evidence')
            intents = require_schema(read_json(root / INTENTS, {'schemaVersion': SCHEMA_VERSION, 'tasks': {}}), root / INTENTS)
            intents['tasks'][task] = intent
            changes[root / INTENTS] = encode(intents)
    atomic_publish(root, derived_id('restore-', transaction_id, task), changes)
    return {'status': 'pass', 'taskId': task, 'archive': str(archive_path)}


def current_proof(proof, identity):
    """Head evidence in its current shape. Before 2.2.0 the member heads of a stack were kept beside an identity that
    named the stack; now the evidence itself says which stack it saw, or that there was none."""
    if 'stackHeads' not in proof:
        return proof
    value = {key: entry for key, entry in proof.items() if key != 'stackHeads'}
    stack, heads = (identity or {}).get('stack'), proof['stackHeads']
    members = stack.get('members') if isinstance(stack, dict) else None
    value.setdefault('stack', {'number': stack['number'], 'baseBranch': stack.get('baseBranch'), 'members': members, 'heads': heads}
                     if members and isinstance(heads, dict) and set(heads) == {str(number) for number in members} else None)
    return value


def split_bindings(root, project, bindings, head_records):
    """The changes that take the single bindings file of earlier releases to one file per task.

    bindings is the old file's content with relative paths; head_records is this checkout's head evidence and is
    updated in place. Returns the files to write and a report. Which entries become tracked files follows from who
    owns them: a binding file belongs to its task's branch.

    - An entry with a pull request came from that task's branch, here or by merge: a tracked file.
    - An entry without one whose branch is the branch checked out here is this checkout's own task: a tracked file.
    - Other entries without a pull request are copies: the main checkout keeps them as local records of what it
      prepared; a task checkout drops them, and gets the real file when that task's branch arrives.
    - Planned entries become local plans. A plan that named a stack to join names its top pull request as parent.
    """
    root, project = Path(root), Path(project)
    main = main_checkout_of(project)
    in_main = Path(main).resolve() == project.resolve()
    branch = subprocess.run(['git', '-C', str(project), 'branch', '--show-current'], capture_output=True, text=True, encoding='utf-8')
    current_branch = branch.stdout.strip() if branch.returncode == 0 else ''
    local = read_local(root)
    changes, report = {}, {'tracked': [], 'localPrepared': [], 'localPlans': [], 'notCarried': [], 'stacks': {}}
    for task, source in sorted(bindings['tasks'].items()):
        identity = copy.deepcopy(source)
        before = identity_hash(identity)
        stack = identity.pop('stack', None)
        if isinstance(stack, dict):
            report['stacks'][task] = {key: stack[key] for key in ('number', 'members', 'mergeThrough') if key in stack}
        proof = head_records['tasks'].get(task)
        if proof is not None:
            proof = current_proof(proof, source)
            if proof.get('bindingHash') == before:
                proof['bindingHash'] = identity_hash(identity)
            head_records['tasks'][task] = proof
        if identity.get('setupState') == 'planned':
            if isinstance(stack, dict) and stack.get('members'):
                identity['parent'] = {'pr': stack['members'][-1]}
            local['plans'][task] = {key: identity[key] for key in ('repository', 'host', 'worktree', 'branch', 'baseBranch', 'planning', 'parent') if key in identity}
            report['localPlans'].append(task)
        elif identity.get('prState') == 'created' or identity.get('branch') == current_branch:
            changes[binding_path(root, task)] = encode(dict({'schemaVersion': SCHEMA_VERSION}, **identity))
            report['tracked'].append(task)
        elif in_main:
            local['prepared'][task] = identity
            report['localPrepared'].append(task)
        else:
            report['notCarried'].append(task)
    if report['localPlans'] or report['localPrepared']:
        changes[root / LOCAL] = encode(local)
    return changes, {key: value for key, value in report.items() if value}


def resolve_bindings(root):
    """Settle merge or rebase conflicts in the task binding files, and in nothing else.

    A binding file belongs to its task's branch, so that branch's version is kept: in a rebase of the task branch
    the replayed commits, in a merge into the task branch the checked-out side, in a merge of the task branch the
    incoming side. A file neither side owns keeps the version of the branch being built upon. The old shared file
    is removed when per-task files exist. Running it again, or with nothing to settle, changes nothing. Other
    conflicted paths are left exactly as they are, and the merge or rebase is not continued.
    """
    import json
    root = Path(root).resolve()
    project = Path(resolve_roots(root)['projectRoot'])
    def git(*arguments, text=True):
        result = subprocess.run(['git', '-C', str(top), '-c', 'core.quotepath=false', *arguments], capture_output=True,
                                **({'text': True, 'encoding': 'utf-8'} if text else {}), timeout=60)
        if result.returncode:
            raise WorkflowError('WORKTREE_QUERY_FAILED', root.name, (result.stderr if text else result.stderr.decode('utf-8', 'replace')).strip(), top, 'restore the Git checkout; retry resolve-bindings')
        return result.stdout
    top = project
    top = Path(git('rev-parse', '--show-toplevel').strip()).resolve()
    prefix = root.relative_to(top).as_posix()
    folder, legacy = prefix + '/' + BINDINGS + '/', prefix + '/' + LEGACY_BINDINGS
    stages = {}
    for entry in git('ls-files', '-u', '-z', '--', folder, legacy).split(chr(0)):
        if entry:
            meta, path = entry.split(chr(9), 1)
            stages.setdefault(path, {})[int(meta.split()[2])] = meta.split()[1]
    git_dir = Path(git('rev-parse', '--absolute-git-dir').strip())
    rebase = next((git_dir / name for name in ('rebase-merge', 'rebase-apply') if (git_dir / name).is_dir()), None)
    incoming = set()
    if rebase is not None:
        name = (rebase / 'head-name').read_text(encoding='utf-8').strip() if (rebase / 'head-name').is_file() else ''
        working = name[len('refs/heads/'):] if name.startswith('refs/heads/') else name
        operation, working_stage, other_stage = 'rebase', 3, 2     # in a rebase the commits being replayed are stage 3
    else:
        working = git('branch', '--show-current').strip()
        operation, working_stage, other_stage = ('merge' if (git_dir / 'MERGE_HEAD').is_file() else 'cherry-pick' if (git_dir / 'CHERRY_PICK_HEAD').is_file() else 'none'), 2, 3
        if operation == 'merge':
            for line in git('for-each-ref', '--points-at', 'MERGE_HEAD', '--format=%(refname)', 'refs/heads', 'refs/remotes').splitlines():
                parts = line.split('/')
                incoming.add('/'.join(parts[2:] if parts[1] == 'heads' else parts[3:]))
    per_task_files = bool(git('ls-files', '--', folder).strip()) or any(path.startswith(folder) for path in stages)
    resolved, skipped = [], []
    for path in sorted(stages):
        blobs = stages[path]
        if path == legacy:
            if per_task_files:
                git('rm', '-f', '-q', '--', path)
                resolved.append({'path': path, 'action': 'removed', 'reason': 'the per-task binding files replace it'})
            else:
                skipped.append({'path': path, 'reason': 'both sides still use the single file; migrate each side, then merge'})
            continue
        versions = {}
        for stage in (2, 3):
            if stage in blobs:
                try:
                    versions[stage] = json.loads(git('cat-file', 'blob', blobs[stage], text=False).decode('utf-8-sig'))
                except (ValueError, UnicodeError):
                    versions[stage] = None
        owners = {value.get('branch') for value in versions.values() if isinstance(value, dict)}
        if len(owners) != 1:
            skipped.append({'path': path, 'reason': 'the two versions do not name one task branch'})
            continue
        owner = owners.pop()
        if owner == working:
            keep, why = working_stage, 'this is the branch of the task'
        elif owner in incoming:
            keep, why = other_stage, 'the incoming branch is the branch of the task'
        elif operation == 'merge' and isinstance(versions.get(2), dict) and versions[2].get('baseBranch') == working:
            keep, why = 2, 'neither side is the branch of the task; the base branch keeps its version'
        else:
            keep, why = other_stage, 'neither side is the branch of the task; the version being built upon is kept'
        if keep in blobs:
            (top / path).parent.mkdir(parents=True, exist_ok=True)
            (top / path).write_bytes(git('cat-file', 'blob', blobs[keep], text=False))
            git('add', '--', path)
            resolved.append({'path': path, 'action': 'kept ' + ('the replayed commit' if operation == 'rebase' and keep == 3 else 'the upstream side' if operation == 'rebase' else 'this branch' if keep == 2 else 'the incoming side'), 'taskBranch': owner, 'reason': why})
        else:
            git('rm', '-f', '-q', '--', path)
            resolved.append({'path': path, 'action': 'removed', 'taskBranch': owner, 'reason': why + '; that side has no such file'})
    remaining = [line for line in git('diff', '--name-only', '--diff-filter=U').splitlines() if line]
    return {'status': 'pass', 'operation': operation, 'branch': working, 'resolved': resolved, 'skipped': skipped,
            'otherConflicts': remaining,
            'next': ('resolve the other conflicts, then ' if remaining else '') + ('git rebase --continue' if operation == 'rebase' else 'git commit' if operation == 'merge' else 'nothing to do' if not resolved else 'continue the operation')}


def json_value(raw):
    import json
    try:
        return json.loads(raw.decode('utf-8-sig'))
    except (ValueError, UnicodeError) as exc:
        raise WorkflowError('ARCHIVE_JSON_INVALID', 'archive', str(exc), 'archive content', 'use valid archived JSON') from exc
