#!/usr/bin/env python3
"""Versioned workflow records, explicit migration and recoverable publication."""
import base64
import contextlib
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import socket
import sys
import tempfile
import time
import uuid

SCHEMA_VERSION = 2
BACKSLASH = chr(92)
PROJECTIONS = ('index.html', 'docs-data.js', '_run/dispatch.json', '_MOC.md',
               '_run/runtime-state.json', '_run/maintenance.js', '_run/build-manifest.json')
AUTHORITATIVE = ('_run/stage.json', '_run/presentation.json', '_run/task-contracts.json', '_run/task-bindings.json',
                 '_run/task-heads.json', '_run/task-intents.json', '_run/code-reviews.json', '_run/task-reviews.json', '_run/revalidation.json',
                 '_run/revalidation-history.json', '_run/judgments.jsonl')


class WorkflowError(ValueError):
    def __init__(self, code, subject, missing, source, retry):
        self.diagnostic = {'status': 'blocked', 'subjectId': subject, 'code': code,
                           'missing': missing, 'source': str(source), 'retry': retry}
        super().__init__(code + ': ' + json.dumps(self.diagnostic, ensure_ascii=False))


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')


def digest(value):
    """The one digest of the workflow: raw bytes as they are, any other value as compact canonical JSON."""
    raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return copy.deepcopy(default)
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (ValueError, UnicodeError) as exc:
        raise WorkflowError('INVALID_JSON', path.name, str(exc), path, 'repair input; retry same command') from exc


def require_schema(value, path):
    if not isinstance(value, dict) or value.get('schemaVersion') != SCHEMA_VERSION:
        raise WorkflowError('MIGRATION_REQUIRED', Path(path).name, 'schemaVersion=2', path,
                            'maintain_docs.py DOCS migrate --root PROJECT --transaction ID --input MIGRATION.json')
    return value


def project_config(project, docs):
    """The root binding to store: where the documentation sits inside the project, and no machine path."""
    relative = Path(os.path.relpath(str(Path(docs).resolve()), str(Path(project).resolve()))).as_posix()
    if relative.startswith('..'):
        raise WorkflowError('PROJECT_ROOT_MISMATCH', Path(docs).name, 'documentation inside the project root', docs,
                            'install_project.py DOCS --root PROJECT')
    return {'schemaVersion': SCHEMA_VERSION, 'docsRelative': relative}


def resolve_roots(docs):
    """Project and documentation roots of this checkout, derived from the directory given.

    The stored binding is relative, so a checkout that was moved, or is opened from the other
    side of a Windows/WSL pair, resolves without reinstalling. A binding written before 2.1.0
    holds two absolute paths; only their relation is read.
    """
    docs = Path(docs).resolve()
    path = docs / '_run/project-config.json'
    config = read_json(path)
    if config is None:
        raise WorkflowError('PROJECT_CONFIG_MISSING', docs.name, 'docsRelative', path,
                            'install_project.py DOCS --root PROJECT')
    require_schema(config, path)
    relative = config.get('docsRelative')
    if relative is None and isinstance(config.get('projectRoot'), str) and isinstance(config.get('docsRoot'), str):
        flavour = PureWindowsPath if re.match('^[A-Za-z]:[/' + BACKSLASH * 2 + ']', config['projectRoot']) else PurePosixPath
        try:
            relative = flavour(config['docsRoot']).relative_to(flavour(config['projectRoot'])).as_posix()
        except ValueError:
            relative = None
    if (not isinstance(relative, str) or not relative or BACKSLASH in relative or PurePosixPath(relative).is_absolute()
            or '..' in PurePosixPath(relative).parts):
        raise WorkflowError('PROJECT_CONFIG_INVALID', docs.name, 'docsRelative', path, 'install_project.py DOCS --root PROJECT')
    parts = [part for part in PurePosixPath(relative).parts if part != '.']
    actual = list(docs.parts[len(docs.parts) - len(parts):]) if parts else []
    fold = (lambda value: value.lower()) if os.name == 'nt' else (lambda value: value)
    if len(parts) >= len(docs.parts) or [fold(part) for part in actual] != [fold(part) for part in parts]:
        raise WorkflowError('PROJECT_ROOT_MISMATCH', docs.name, 'documentation at ' + relative + ' inside its project', path,
                            'install_project.py DOCS --root PROJECT')
    project = Path(*docs.parts[:len(docs.parts) - len(parts)])
    return {'schemaVersion': SCHEMA_VERSION, 'projectRoot': str(project), 'docsRoot': str(docs),
            'docsRelative': '/'.join(parts) or '.'}


def is_within(path, parent):
    try:
        Path(path).relative_to(parent)
        return True
    except ValueError:
        return False


LOCAL_CONTROL = ('task-heads.json', 'task-intents.json', 'code-reviews.json', 'runtime-state.json',
                 'runtime-refresh.json', 'control-inputs/', '*.code-review.json', 'review-inputs/', 'judgments.jsonl', 'github-facts/', 'transactions/', 'preparations/', 'tool-backups/',
                 'project-config.json', 'dispatch.json', 'build-state.json', 'build-manifest.json', 'maintenance.js',
                 'progress.js', 'review.json', 'control-archive-receipts/', 'local-config.json', 'patch-baselines/', '__pycache__/', 'task-local.json',
                 # A migration manifest records what this checkout replaced, with the bytes of its local files. Every checkout
                 # writes its own; tracked, they would conflict between a branch and its base and carry machine paths.
                 'migrations/', 'local/')


def control_ignore_changes(root):
    root = Path(root)
    updates = {}
    for path, patterns in ((root / '.gitignore', ('docs-data.js',)), (root / '_run/.gitignore', LOCAL_CONTROL)):
        old = path.read_text(encoding='utf-8-sig') if path.is_file() else ''
        lines = old.splitlines()
        added = [pattern for pattern in patterns if pattern not in lines]
        if added:
            updates[path] = (old.rstrip() + ('\n' if old.strip() else '') + '\n'.join(added) + '\n').encode('utf-8')
    return updates


def uncommitted_paths(tree):
    """Paths in a worktree whose content is not committed: tracked files that differ from HEAD, and untracked files.

    `git status --porcelain` is not this test. Git remembers the size of each file as it was checked out and reports a
    file as modified whenever the size on disk differs, without comparing content. With core.autocrlf=true (the Git for
    Windows default) a file is checked out with CRLF endings; rewriting it with LF changes its size and nothing else, and
    it is listed as modified with an empty diff. `git diff` compares content after line-ending conversion.
    """
    import subprocess
    def git(*arguments):
        result = subprocess.run(['git', '-C', str(tree), '-c', 'core.quotepath=false', *arguments],
                                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
        if result.returncode:
            raise WorkflowError('WORKTREE_QUERY_FAILED', Path(tree).name, result.stderr.strip(), tree, 'restore the worktree; retry')
        return [line for line in result.stdout.splitlines() if line.strip()]
    return git('diff', '--name-only', 'HEAD') + git('ls-files', '--others', '--exclude-standard')


def refresh_unchanged(tree, paths=None):
    """Clear phantom modifications: tracked files that `git status` lists although their content equals the index.

    Re-adding such a file stages nothing; it only updates the size and timestamps Git has cached for it. Files with a
    real difference are left alone. Returns the paths refreshed; outside a Git worktree it does nothing.
    """
    import subprocess
    def git(*arguments):
        return subprocess.run(['git', '-C', str(tree), *arguments], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
    top = git('rev-parse', '--show-toplevel')
    if top.returncode or not top.stdout.strip() or git('rev-parse', '--verify', '-q', 'HEAD').returncode:
        return []
    tree = top.stdout.strip()  # status prints paths relative to the top of the worktree; run the rest from there
    tree_resolved = os.path.normcase(os.path.realpath(tree))
    rel_paths = []
    for path in (paths or []):
        p_real = os.path.realpath(str(path))
        try:
            if os.path.commonpath([tree_resolved, os.path.normcase(p_real)]) == tree_resolved:
                rel_p = os.path.relpath(p_real, os.path.realpath(tree)).replace(chr(92), '/')
                if rel_p and rel_p != '.':
                    rel_paths.append(rel_p)
                    continue
        except ValueError:
            pass
        rel_paths.append(str(path))
    scope = ['--'] + rel_paths if rel_paths else []
    listed = git('status', '--porcelain', '-z', '--untracked-files=no', *scope)
    if listed.returncode:
        return []
    # Unstaged modifications only (" M path"); renames and staged entries are someone's deliberate work.
    reported = [entry[3:] for entry in listed.stdout.split(chr(0)) if entry[:2] == ' M']
    if not reported:
        return []
    differing = git('diff', '--name-only', '-z', '--', *reported)
    if differing.returncode:
        return []
    real = set(name for name in differing.stdout.split(chr(0)) if name)
    phantom = [name for name in reported if name not in real]
    for start in range(0, len(phantom), 100):
        git('add', '--', *phantom[start:start + 100])
    return phantom


ID_LIMIT = 101


def _validate_id(transaction_id):
    value = transaction_id or ''
    if len(value) > ID_LIMIT:
        raise ValueError('transaction ID is %d characters; the limit is %d' % (len(value), ID_LIMIT))
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', value):
        raise ValueError('transaction ID must use letters, digits, dot, underscore or dash')


def derived_id(prefix, *parts):
    """Name an internal transaction or record after caller IDs without inheriting their length."""
    return prefix + digest(list(parts))[:24]


LOCK_FILE = '_run/transactions/.lock'
LOCK_TOKEN_ENV = 'UNATTENDED_RUN_LOCK_TOKEN'
LOCK_WAIT_ENV = 'UNATTENDED_RUN_LOCK_WAIT'
LOCK_STALE_ENV = 'UNATTENDED_RUN_LOCK_STALE'
UNDO_LOG_ENV = 'UNATTENDED_RUN_UNDO_LOG'
_HELD_LOCKS = {}


def _write_bytes(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix='.' + path.name + '.', suffix='.publish', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _record_write(path, content):
    """Inside a transaction, log a file's prior bytes before it changes.

    Rollback and recovery reverse exactly these entries. The log path travels in the
    environment, so writes made by child processes of the transaction are logged too.
    Transaction journals are bookkeeping and are never logged.
    """
    target = os.environ.get(UNDO_LOG_ENV)
    if not target:
        return
    log, path = Path(os.path.realpath(target)), Path(os.path.realpath(str(path)))
    if is_within(path, log.parent):
        return
    stat = path.stat() if path.is_file() else None
    missing, parent = [], path.parent
    while not parent.exists():
        missing.append(str(parent))
        parent = parent.parent
    entry = {'path': str(path), 'before': base64.b64encode(path.read_bytes()).decode('ascii') if stat else None,
             'atimeNs': stat.st_atime_ns if stat else None, 'mtimeNs': stat.st_mtime_ns if stat else None,
             'after': hashlib.sha256(content).hexdigest(), 'createdDirs': missing}
    with open(str(log), 'ab') as stream:
        stream.write(json.dumps(entry, ensure_ascii=False).encode('utf-8') + b'\n')
        stream.flush()
        os.fsync(stream.fileno())


def _replace(path, content):
    path = Path(path)
    if path.is_file() and path.read_bytes() == content:
        return
    _record_write(path, content)
    _write_bytes(path, content)


def _put_back(path, before, entry):
    if before is None:
        path.unlink()
    else:
        _write_bytes(path, before)
        if entry.get('atimeNs') is not None and entry.get('mtimeNs') is not None:
            os.utime(str(path), ns=(entry['atimeNs'], entry['mtimeNs']))


def _undo(log, owns=None):
    """Reverse logged writes, newest first.

    A file is put back only while it still holds the bytes this transaction wrote.
    A file someone else changed afterwards is left alone and returned as a conflict.
    """
    entries, conflicts = [], []
    if log.is_file():
        for line in log.read_bytes().splitlines():
            try:
                entries.append(json.loads(line.decode('utf-8')))
            except (ValueError, UnicodeError):
                continue  # a torn last line belongs to a write that never happened
    for entry in reversed(entries):
        path = Path(entry['path'])
        if owns is not None and not owns(path):
            continue
        current = path.read_bytes() if path.is_file() else None
        before = base64.b64decode(entry['before']) if entry['before'] is not None else None
        if current != before:
            if current is None or hashlib.sha256(current).hexdigest() != entry['after']:
                conflicts.append(str(path))
                continue
            _put_back(path, before, entry)
        for name in entry.get('createdDirs', []):
            directory = Path(name)
            if directory.is_dir() and not any(directory.iterdir()):
                directory.rmdir()
    return conflicts


def _pid_alive(pid):
    if os.name == 'nt':
        # os.kill(pid, 0) terminates the process on Windows; query it instead.
        import ctypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        handle = kernel.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return ctypes.get_last_error() == 5
        try:
            code = ctypes.c_ulong()
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _lock_owner(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def _lock_stale(path, owner):
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        return False
    if owner is None:
        return age > 30  # still unreadable after this long: its writer died before finishing it
    if owner.get('host') == socket.gethostname():
        return not _pid_alive(owner.get('pid', -1))
    # Another host (for example the WSL side of the same checkout) cannot be probed by pid.
    return age > float(os.environ.get(LOCK_STALE_ENV, '3600'))


@contextlib.contextmanager
def workflow_lock(root):
    """Allow one writer per documentation root across processes.

    Yields True when this call took the lock and False when it re-entered: nested calls
    in this process, and child processes started by the holder, share the holder's lock.
    A lock whose owner process is gone is taken over.
    """
    root = Path(root).resolve()
    key, path = str(root), root / LOCK_FILE
    inherited = os.environ.get(LOCK_TOKEN_ENV)
    if _HELD_LOCKS.get(key) or (inherited and (_lock_owner(path) or {}).get('token') == inherited):
        _HELD_LOCKS[key] = _HELD_LOCKS.get(key, 0) + 1
        try:
            yield False
        finally:
            _HELD_LOCKS[key] -= 1
        return
    token = uuid.uuid4().hex
    payload = encode({'pid': os.getpid(), 'host': socket.gethostname(), 'token': token, 'acquiredAt': utc_now()})
    deadline = time.monotonic() + float(os.environ.get(LOCK_WAIT_ENV, '120'))
    path.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            owner = _lock_owner(path)
            if _lock_stale(path, owner) and _lock_owner(path) == owner:
                with contextlib.suppress(FileNotFoundError):
                    path.unlink()
                continue
            if time.monotonic() >= deadline:
                raise WorkflowError('WORKFLOW_LOCKED', root.name, owner or 'unreadable lock file', path,
                                    'wait for the other writer to finish; retry the same command')
            time.sleep(0.2)
            continue
        with os.fdopen(fd, 'wb') as stream:
            stream.write(payload)
        break
    os.environ[LOCK_TOKEN_ENV] = token
    _HELD_LOCKS[key] = 1
    try:
        yield True
    finally:
        _HELD_LOCKS[key] = 0
        if inherited is None:
            os.environ.pop(LOCK_TOKEN_ENV, None)
        else:
            os.environ[LOCK_TOKEN_ENV] = inherited
        if (_lock_owner(path) or {}).get('token') == token:
            with contextlib.suppress(OSError):
                path.unlink()


def _ownership(root, owned, extras):
    extras = {str(Path(path).resolve()) for path in (extras or [])}
    def owns(path):
        if str(path) in extras or owned is None:
            return True
        try:
            relative = Path(path).relative_to(root).as_posix()
        except ValueError:
            return False
        return any(relative == entry or (entry.endswith('/') and relative.startswith(entry)) for entry in owned)
    return owns


def recover_unfinished(root):
    """Undo journals a dead process left in the publishing state.

    Only a writer that has just taken the lock calls this, so no live transaction owns
    these journals. Returns the recovered transaction IDs.
    """
    root = Path(root).resolve()
    recovered = []
    for path in sorted((root / '_run/transactions').glob('*.json')):
        try:
            journal = json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError, UnicodeError):
            continue
        if not isinstance(journal, dict) or journal.get('status') != 'publishing':
            continue
        conflicts = []
        if journal.get('undoLog'):
            log = path.with_name(journal['undoLog'])
            conflicts = _undo(log, _ownership(root, journal.get('owned'), journal.get('extraPaths')))
            with contextlib.suppress(FileNotFoundError):
                log.unlink()
        else:
            targets = journal.get('targets') or {}
            for entry in journal.get('before') or []:
                target = _journal_path(root, entry['path'])
                current = target.read_bytes() if target.is_file() else None
                before = base64.b64decode(entry['content']) if entry.get('content') is not None else None
                if current == before:
                    continue
                if current is None or digest(current) != targets.get(entry['path']):
                    conflicts.append(entry['path'])
                    continue
                _put_back(target, before, entry)
        journal.update(status='failed', error='interrupted before completion; undone by the next writer')
        if journal.get('before') and any('content' in entry for entry in journal['before']):
            journal['before'] = _finished(journal['before'])
        if conflicts:
            journal['conflicts'] = conflicts
        _write_bytes(path, encode(journal))
        recovered.append(journal.get('id'))
    return recovered


def _journal_key(root, path):
    """A target as journals name it: relative to the documentation root, so both sides of a shared checkout agree."""
    return os.path.relpath(str(path), str(root)).replace(BACKSLASH, '/')


def _journal_path(root, key):
    return Path(os.path.normpath(os.path.join(str(root), key)))


def _finished(entries):
    """What a finished journal keeps of the previous state: which files, and their identity, not their bytes."""
    result = []
    for entry in entries:
        raw = base64.b64decode(entry['content']) if entry.get('content') is not None else None
        result.append({'path': entry['path'], 'sha256': hashlib.sha256(raw).hexdigest() if raw is not None else None,
                       'bytes': len(raw) if raw is not None else None})
    return result


def _restore(entries, root):
    for entry in entries:
        path = _journal_path(root, entry['path'])
        if entry['content'] is None:
            if path.is_file():
                path.unlink()
        else:
            _replace(path, base64.b64decode(entry['content']))
            os.utime(path, ns=(entry['atimeNs'], entry['mtimeNs']))


def atomic_publish(root, transaction_id, changes, allowed_roots=None, projection=False):
    """Publish under the root's writer lock; see _publish for the journal contract."""
    with workflow_lock(root) as taken:
        if taken:
            recover_unfinished(root)
        return _publish(root, transaction_id, changes, allowed_roots, projection)


def _publish(root, transaction_id, changes, allowed_roots=None, projection=False):
    """Validate all targets, journal original bytes, publish together, restore on failure.

    A failed transaction can be retried with the same ID and payload. A committed
    ID can only be replayed with the same payload; authoritative records use
    distinct IDs for subsequent facts.
    """
    root = Path(root).resolve()
    _validate_id(transaction_id)
    allowed = [Path(p).resolve() for p in (allowed_roots or [root])]
    normalized = {}
    for path, content in changes.items():
        path = Path(path).resolve()
        if not any(path == base or is_within(path, base) for base in allowed):
            raise WorkflowError('WRITE_SCOPE_INVALID', transaction_id, str(path), root, 'correct transaction targets')
        if not isinstance(content, bytes):
            raise TypeError('transaction content must be bytes')
        normalized[str(path)] = content
    target_hashes = {_journal_key(root, name): digest(content) for name, content in sorted(normalized.items())}
    journal_path = root / '_run/transactions' / (transaction_id + '.json')
    previous = read_json(journal_path, {})
    if previous and previous.get('targets') != target_hashes:
        raise WorkflowError('EVIDENCE_CONFLICT', transaction_id, 'transaction payload changed', journal_path,
                            'use original payload for this transaction; use a new ID for new work')
    if previous.get('status') == 'committed':
        if all(_journal_path(root, name).is_file() and digest(_journal_path(root, name).read_bytes()) == value
               for name, value in target_hashes.items()):
            return previous
        if not projection:
            raise WorkflowError('EVIDENCE_CONFLICT', transaction_id, 'committed targets changed', journal_path,
                                'new work requires a new transaction ID')
    if previous.get('status') == 'publishing':
        _restore(previous['before'], root)
    originals = []
    for name in normalized:
        path = Path(name)
        stat = path.stat() if path.exists() else None
        if path.exists() and not path.is_file():
            raise ValueError('transaction target is not a file: ' + name)
        originals.append({'path': _journal_key(root, name), 'content': base64.b64encode(path.read_bytes()).decode('ascii') if stat else None,
                          'atimeNs': stat.st_atime_ns if stat else None, 'mtimeNs': stat.st_mtime_ns if stat else None})
    # Earlier attempts are summarised; nesting whole journals made every retry carry all previous bytes.
    attempts = list(previous.get('attempts', []))
    if previous:
        attempts.append({key: previous.get(key) for key in ('status', 'error', 'startedAt') if previous.get(key) is not None})
    journal = {'schemaVersion': SCHEMA_VERSION, 'id': transaction_id, 'status': 'publishing',
               'targets': target_hashes, 'before': originals, 'startedAt': previous.get('startedAt') or utc_now(),
               'projection': projection, 'attempts': attempts}
    _replace(journal_path, encode(journal))
    try:
        for name, content in normalized.items():
            _replace(Path(name), content)
        journal.update(status='committed', before=_finished(originals))
        journal.pop('error', None)
        _replace(journal_path, encode(journal))
    except Exception as exc:
        _restore(originals, root)
        journal.update(status='failed', error=str(exc), before=_finished(originals))
        _replace(journal_path, encode(journal))
        raise
    return journal


def merge_evidence(*collections):
    """Merge immutable evidence by task, contract and record identity."""
    records, keys = [], {}
    for collection in collections:
        for record in collection:
            key = tuple(record.get(field) for field in ('taskId', 'contractHash', 'recordId'))
            if any(not isinstance(part, str) or not part for part in key):
                raise WorkflowError('EVIDENCE_ID_MISSING', str(record.get('taskId')), list(key), 'evidence input',
                                    'supply taskId, contractHash and recordId')
            if key in keys and keys[key] != record:
                raise WorkflowError('EVIDENCE_CONFLICT', key[0], list(key), 'evidence input',
                                    'resolve contradictory records before publication')
            if key not in keys:
                keys[key] = copy.deepcopy(record)
                records.append(copy.deepcopy(record))
    return records


def inventory(root):
    root = Path(root)
    paths = set(root.glob('*/[0-9][0-9]-*.md'))
    paths.update(path for path in root.glob('图谱/**/*.md'))
    paths.update(root / name for name in AUTHORITATIVE)
    paths.update((root / '_run/task-bindings').glob('*.json'))
    for folder in ('patches', 'batches', 'batch-wrapup', 'batch-records', 'github-facts', 'review-history'):
        paths.update((root / '_run' / folder).glob('**/*'))
    return {path.relative_to(root).as_posix(): digest(path.read_bytes()) for path in sorted(paths) if path.is_file()}


def protected_blocks(root):
    blocks = {}
    for path in Path(root).glob('图谱/**/*.md'):
        text = path.read_text(encoding='utf-8-sig')
        for key in ('code', 'notes', 'verification'):
            match = re.search(r'<!-- ' + key + r':begin -->(.*?)<!-- ' + key + r':end -->', text, re.S)
            if match:
                blocks[path.relative_to(root).as_posix() + '#' + key] = match.group(0)
    return blocks


def _migrate_skills(presentation, supplied, diagnostics):
    handoff = presentation.setdefault('handoff', {})
    original = handoff.get('taskSkills') or {}
    converted = {}
    required = ('name', 'roles', 'when', 'why', 'input', 'actions', 'forbidden', 'evidence', 'dependencyCheck')
    for task, entries in original.items():
        converted[task] = []
        for index, entry in enumerate(entries):
            old = {'name': entry} if isinstance(entry, str) else copy.deepcopy(entry)
            if not isinstance(old, dict) or not isinstance(old.get('name'), str):
                diagnostics.append({'taskId': task, 'field': 'taskSkills', 'index': index, 'missing': ['name']})
                continue
            current = dict(old)
            current['roles'] = old.get('roles') or (old.get('for') if isinstance(old.get('for'), list) else ['impl', 'review'])
            provided = (supplied.get(task) or [])
            if index < len(provided):
                extra = provided[index]
                for key in ('name', 'when', 'why'):
                    if old.get(key) is not None and extra.get(key, old[key]) != old[key]:
                        raise WorkflowError('MIGRATION_SEMANTIC_CHANGE', task, key, '_run/presentation.json',
                                            'preserve original skill name, when and why')
                current.update(extra)
            current.pop('for', None)
            missing = [key for key in required if key not in current or current[key] is None or current[key] == '']
            if missing:
                diagnostics.append({'taskId': task, 'field': 'taskSkills', 'index': index, 'missing': missing})
            converted[task].append(current)
    for task, entries in supplied.items():
        if task not in converted:
            converted[task] = copy.deepcopy(entries)
    handoff['taskSkills'] = converted


PLACEHOLDER = '<TODO>'  # distinctive on purpose: legacy texts may themselves begin with the word TODO


def _placeholders(value, path=''):
    """Paths of the values in a migration input that a draft left for a person to fill in."""
    if isinstance(value, str) and value.startswith(PLACEHOLDER):
        yield path or '.'
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _placeholders(item, path + '.' + str(key) if path else str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _placeholders(item, path + '[' + str(index) + ']')


def _recorded_hashes(root):
    """Contract hashes as 2.0.x computed them from the inputs as they are now; empty when the inputs predate schema 2."""
    try:
        from handoff_contract import analyze
        import build_docs
        _, sections = build_docs.collect(str(root))
        data = build_docs.extract(sections)
        _, repair_contracts = build_docs.inject_repair_tasks(data, build_docs.read_batch_records(str(root)))
        checked = analyze(root, data['tasks'], read_json(root / '_run/presentation.json', {}), data['edges'], data['endpoints'], repair_contracts)
        return {task: contract['legacyHash'] for task, contract in checked['contracts'].items()}
    except Exception:
        return {}


def migration_draft(root, project_root):
    """Migration input derived mechanically from a project's legacy data, for a person to check before migrating.

    Nothing is written. The draft carries "draft": true and a review list; migrate refuses it until the
    key is removed, and refuses any value still starting with <TODO>. Returns None when the project needs no input.
    """
    root, project = Path(root).resolve(), Path(project_root).resolve()
    presentation = read_json(root / '_run/presentation.json')
    if not isinstance(presentation, dict) or not isinstance(presentation.get('handoff'), dict):
        raise WorkflowError('MIGRATION_INPUT_MISSING', root.name, 'presentation.json with handoff', root / '_run', 'restore the project configuration')
    handoff = presentation['handoff']
    definitions = (read_json(root / '_run/task-contracts.json', {}) or {}).get('tasks') or {}
    import build_docs
    from handoff_contract import entry_declaration_blocks, source_file, source_version_of
    _, sections = build_docs.collect(str(root))
    tasks = build_docs.extract(sections)['tasks']
    review, draft = [], {}

    registry = handoff.get('ruleRegistry')
    if not isinstance(registry, list):
        registry = []
        for field, prefix in (('architecture', 'arch'), ('conventions', 'conv')):
            groups = handoff.get(field)
            for group, keys in (groups.items() if isinstance(groups, dict) else ()):
                for key, value in (keys.items() if isinstance(keys, dict) else [(None, keys)]):
                    block = 'handoff.' + field + '.' + group + ('.' + key if key else '')
                    source = source_version_of(root, {'path': '_run/presentation.json', 'block': block})
                    registry.append({
                        'id': re.sub(r'[^A-Za-z0-9_-]+', '-', prefix + '-' + group + ('-' + key if key else '')),
                        'roles': ['impl', 'resume', 'review', 'bug', 'batch'], 'action': 'follow-' + field,
                        'text': value if isinstance(value, str) else json.dumps(value, ensure_ascii=False),
                        'capabilities': [group] if group in ('frontend', 'backend') else [],
                        'source': {name: source[name] for name in ('path', 'block', 'version')}})
        if registry:
            draft.setdefault('handoff', {})['ruleRegistry'] = registry
            review.append('handoff.ruleRegistry：旧的 architecture / conventions 每个键生成了一条规则，frontend、backend 组只适用对应能力的任务；'
                          '核对每条规则的文字和适用范围。')

    frontend_modules = set(handoff.get('frontendModules') or [])

    def heading(number):
        paths = source_file(root, number)
        lines = paths[0].read_text(encoding='utf-8-sig').splitlines() if len(paths) == 1 else []
        return next((line[2:].strip() for line in lines if line.startswith('# ')), PLACEHOLDER + '：第 %s 节的标题' % number)

    def under(block, key, field='architecture'):
        return block == 'handoff.' + field + '.' + key or (block or '').startswith('handoff.' + field + '.' + key + '.')

    capabilities = set()
    for task in tasks:
        tid, definition, entry = task['id'], definitions.get(task['id']) or {}, {}
        legacy_sections = definition['sections'] if isinstance(definition.get('sections'), list) else []
        mine = definition.get('capabilities')
        if not isinstance(mine, list) or not mine:
            module = tid.split('-')[0]
            front = module in frontend_modules or 11 in legacy_sections or 12 in legacy_sections
            mine = ([] if module in frontend_modules else ['backend']) + (['frontend'] if front else [])
            entry['capabilities'] = mine
        capabilities.update(mine)
        if not isinstance(definition.get('ruleIds'), list):
            keys = definition['archKeys'] if isinstance(definition.get('archKeys'), list) else None
            selected = []
            for rule in registry:
                block = (rule.get('source') or {}).get('block') or ''
                if keys is not None and block.startswith('handoff.architecture.'):
                    wanted = any(under(block, key) for key in keys)
                else:
                    wanted = not rule.get('capabilities') or bool(set(rule['capabilities']) & set(mine))
                if wanted:
                    selected.append(rule['id'])
            entry['ruleIds'] = selected
        covered = {item.get('section') for item in definition.get('sectionRefs') or [] if isinstance(item, dict)}
        if legacy_sections and not set(legacy_sections) <= covered:
            entry['sectionRefs'] = [{'section': number, 'block': heading(number)} for number in legacy_sections]
        if entry:
            draft.setdefault('tasks', {})[tid] = entry
    if any('capabilities' in entry for entry in draft.get('tasks', {}).values()):
        review.append('tasks.*.capabilities：按 handoff.frontendModules 和任务是否引用 11、12 节推断；CLI、桌面、文档、类型类任务要手工改。')
    if any('sectionRefs' in entry for entry in draft.get('tasks', {}).values()):
        review.append('tasks.*.sectionRefs：旧契约引用整节，这里每节引用它的一级标题（整节）。改成任务真正依赖的小节，可以减少无关修改引起的重审。')
    if any('ruleIds' in entry for entry in draft.get('tasks', {}).values()):
        review.append('tasks.*.ruleIds：按规则的适用能力（有 archKeys 的按 archKeys）选出；去掉与任务无关的规则。')

    defaults = {'capabilities': sorted(capabilities), 'mainBranch': 'main', 'branchPrefix': 'task/', 'wrapupGate': True,
                'vibehub': {'enabled': False}, 'calibration': {'enabled': False}}
    added = [name for name, value in defaults.items()
             if (name not in handoff or (name == 'calibration' and type((handoff.get(name) or {}).get('enabled')) is not bool)) and value != []]
    for name in added:
        draft.setdefault('handoff', {})[name] = defaults[name]
    if added:
        review.append('handoff.' + '、'.join(added) + '：旧配置里没有，填的是与旧行为一致的默认值；按项目实际情况核对。')

    catalog = {}
    for item in read_json(Path(__file__).with_name('skill_requirements.json'), {}).get('skills', []):
        catalog.setdefault(item.get('name'), item)
    fields = ('when', 'why', 'input', 'actions', 'forbidden', 'evidence', 'dependencyCheck')
    skills, unknown = {}, set()
    for task, entries in (handoff.get('taskSkills') or {}).items():
        rows, needed = [], False
        for entry in entries if isinstance(entries, list) else []:
            old = {'name': entry} if isinstance(entry, str) else dict(entry) if isinstance(entry, dict) else {}
            known = catalog.get(old.get('name'), {})
            row = {name: known.get(name) or PLACEHOLDER for name in fields if not old.get(name)}
            if any(value == PLACEHOLDER for value in row.values()):
                unknown.add(str(old.get('name')))
            needed = needed or bool(row)
            rows.append(row)
        if needed:
            skills[task] = rows
    if skills:
        draft['taskSkills'] = skills
        review.append('taskSkills：旧配置只有技能名。随包目录里有的技能按目录补全了 7 个字段，核对它们是否符合这个任务；'
                      + ('目录里没有的技能（' + '、'.join(sorted(unknown)) + '）留了 ' + PLACEHOLDER + '，必须手工填写。' if unknown else '没有需要手工填写的技能。'))

    declared = {}
    for kind, number in (('routes', 7), ('pages', 11)):
        paths = source_file(root, number)
        try:
            declared[kind] = bool(len(paths) == 1 and entry_declaration_blocks(paths[0].read_text(encoding='utf-8-sig')))
        except ValueError:
            declared[kind] = True
    if not any(declared.values()):
        draft['entryDeclarations'] = {'routes': [], 'pages': []}
        review.append('entryDeclarations：07 节和 11 节都没有入口声明块，这里按「没有路由和页面入口」填了空数组；有入口的项目按章节内容补全。')
    elif not all(declared.values()):
        review.append('entryDeclarations：07 节与 11 节只有一节带入口声明块，草稿没有生成这一项；按 references/presentation.md 手工补全。')

    if not draft:
        return None
    return dict({'draft': True, 'review': ['逐项核对下面各条，改完后删除 "draft" 这个键再执行 migrate；"review" 可以保留。'] + review}, **draft)


def migrate_project(root, project_root, transaction_id, supplied=None):
    """Convert legacy inputs only at this explicit entry; missing semantics block."""
    root, project = Path(root).resolve(), Path(project_root).resolve()
    supplied = supplied or {}
    _validate_id(transaction_id)
    if not project.is_dir() or not root.is_dir():
        raise ValueError('project and docs roots must exist')
    if supplied.get('draft'):
        raise WorkflowError('MIGRATION_DRAFT_UNREVIEWED', root.name, supplied.get('review') or 'reviewed migration input', '--input',
                            'check every entry of the draft, remove its "draft" key, then retry migrate')
    placeholders = sorted(_placeholders(supplied))
    if placeholders:
        raise WorkflowError('MIGRATION_DRAFT_PLACEHOLDER', root.name, placeholders, '--input', 'replace every ' + PLACEHOLDER + ' value; retry migrate')
    supplied = {key: value for key, value in supplied.items() if key != 'review'}
    manifest_path = root / '_run/migrations' / (transaction_id + '.json')
    previous = read_json(manifest_path, {})
    if previous.get('status') == 'committed':
        if all((root / name).is_file() and digest((root / name).read_bytes()) == version for name, version in previous.get('outputs', {}).items()):
            _remove_replaced(root, previous)
            return previous
        raise WorkflowError('EVIDENCE_CONFLICT', transaction_id, 'committed migration inputs changed', manifest_path, 'use a new migration transaction ID')
    from workflow_state import bindings_layout
    bindings_layout(root)   # the old bindings file beside per-task files is not something to migrate from
    before = inventory(root)
    baseline = {'schemaVersion': SCHEMA_VERSION, 'id': transaction_id, 'status': 'prepared',
                'inputs': before, 'protectedBlocks': protected_blocks(root)}
    _replace(manifest_path, encode(baseline))
    presentation = read_json(root / '_run/presentation.json')
    contracts = read_json(root / '_run/task-contracts.json', {'schemaVersion': 1, 'tasks': {}})
    if not isinstance(presentation, dict):
        raise WorkflowError('MIGRATION_INPUT_MISSING', root.name, 'presentation.json', root / '_run', 'retry migrate')
    if contracts.get('schemaVersion') not in (1, SCHEMA_VERSION):
        raise WorkflowError('MIGRATION_VERSION_UNSUPPORTED', root.name, contracts.get('schemaVersion'),
                            root / '_run/task-contracts.json', 'provide supported source schema')
    diagnostics, layout = [], {}
    _migrate_skills(presentation, supplied.get('taskSkills') or {}, diagnostics)
    import build_docs
    _, sections = build_docs.collect(str(root))
    tasks = build_docs.extract(sections)['tasks']
    task_ids = {task['id'] for task in tasks}
    unknown = set(supplied.get('tasks') or {}) - task_ids
    if unknown:
        diagnostics.append({'field': 'tasks', 'missing': ['unknown task IDs: ' + ','.join(sorted(unknown))]})
    definitions = copy.deepcopy(contracts.get('tasks') or {})
    for task in task_ids:
        definition = definitions.setdefault(task, {})
        for field, value in ((supplied.get('tasks') or {}).get(task, {})).items():
            if field in definition and definition[field] != value:
                raise WorkflowError('MIGRATION_SEMANTIC_CHANGE', task, field, '_run/task-contracts.json', 'preserve existing task contract')
            definition[field] = value
        if not isinstance(definition.get('ruleIds'), list):
            diagnostics.append({'taskId': task, 'field': 'ruleIds', 'missing': ['explicit applicable rule IDs']})
        if not isinstance(definition.get('capabilities'), list) or not definition['capabilities'] or any(capability not in {'frontend', 'backend', 'cli', 'desktop', 'docs', 'types', 'productJudgment'} for capability in definition['capabilities']):
            diagnostics.append({'taskId': task, 'field': 'capabilities', 'missing': ['explicit nonempty capabilities']})
    contracts.update(schemaVersion=SCHEMA_VERSION, tasks=definitions)
    presentation['schemaVersion'] = SCHEMA_VERSION
    if 'handoff' in supplied:
        for field, value in supplied['handoff'].items():
            if field in presentation['handoff'] and presentation['handoff'][field] != value:
                raise WorkflowError('MIGRATION_SEMANTIC_CHANGE', root.name, field, '_run/presentation.json', 'preserve existing handoff configuration')
            presentation['handoff'][field] = value
    docs_path, relative_docs = presentation['handoff'].get('docsPath'), project_config(project, root)['docsRelative']
    if isinstance(docs_path, str) and (docs_path.startswith('/') or BACKSLASH in docs_path or re.match('^[A-Za-z]:', docs_path)):
        # The tracked configuration names the documentation by its place in the project, not by a path of one machine.
        tail = '/' + docs_path.replace(BACKSLASH, '/').strip('/').lower()
        if relative_docs == '.' or tail.endswith('/' + relative_docs.lower()):
            presentation['handoff']['docsPath'] = relative_docs
            layout['docsPath'] = {'from': docs_path, 'to': relative_docs}
        else:
            diagnostics.append({'field': 'handoff.docsPath', 'missing': ['this documentation root relative to the project root: ' + relative_docs]})
    skill_roots, local_roots = presentation['handoff'].get('skillRoots'), None
    machine_path = lambda item: isinstance(item, str) and (item.startswith('/') or BACKSLASH in item or bool(re.match('^[A-Za-z]:', item)))
    if isinstance(skill_roots, list) and any(machine_path(item) for item in skill_roots):
        # A root under the home directory is written with ~ and stays tracked; any other absolute root
        # exists on this machine only and moves to the untracked local configuration.
        tracked, complete = [], []
        for item in skill_roots:
            if machine_path(item):
                try:
                    item = '~/' + Path(item).resolve().relative_to(Path.home().resolve()).as_posix()
                except (ValueError, OSError):
                    complete.append(item)
                    continue
            tracked.append(item)
            complete.append(item)
        if tracked:
            presentation['handoff']['skillRoots'] = tracked
        else:
            del presentation['handoff']['skillRoots']
        local_roots = complete if complete != tracked else None
        layout['skillRoots'] = {'tracked': tracked, 'local': local_roots}
    calibration = presentation['handoff'].get('calibration')
    if not isinstance(calibration, dict) or type(calibration.get('enabled')) is not bool:
        diagnostics.append({'field': 'handoff.calibration.enabled', 'missing': ['explicit boolean calibration setting']})
    migrate_legacy_selections(presentation, definitions, supplied, diagnostics)
    if diagnostics:
        baseline.update(status='blocked', diagnostics=diagnostics)
        _replace(manifest_path, encode(baseline))
        raise WorkflowError('MIGRATION_INPUT_INCOMPLETE', root.name, diagnostics, manifest_path,
                            'complete --input values and retry same migrate --transaction ' + transaction_id)
    # Migration writes only the declared schema inputs. Historical evidence and protected blocks remain byte-for-byte.
    config = project_config(project, root)
    changes = {root / '_run/presentation.json': encode(presentation), root / '_run/task-contracts.json': encode(contracts),
               root / '_run/project-config.json': encode(config)}
    if local_roots:
        local = read_json(root / '_run/local-config.json', {}) or {}
        local['skillRoots'] = local_roots
        changes[root / '_run/local-config.json'] = encode(local)
    existing_bindings = read_json(root / '_run/task-bindings.json')
    bindings = head_records = heads_path = None
    if 'bindings' in supplied or existing_bindings is not None:
        bindings = supplied.get('bindings', existing_bindings)
        require_schema(bindings, '_run/task-bindings.json')
        if not isinstance(bindings.get('tasks'), dict):
            raise WorkflowError('MIGRATION_BINDINGS_INVALID', root.name, 'tasks object', root / '_run/task-bindings.json', 'provide explicit bindings migration input')
        from workflow_state import validate_binding, identity_hash, main_checkout_of, relative_layout
        heads_path = root / '_run/task-heads.json'
        head_records = require_schema(read_json(heads_path, {'schemaVersion': SCHEMA_VERSION, 'tasks': {}}), heads_path)
        main, unresolved, moved = main_checkout_of(project), [], {}
        for task, identity in bindings['tasks'].items():
            # Tracked identities name the worktree relative to the main checkout; absolute paths exist in memory only.
            try:
                paths = relative_layout(identity, main)
            except (ValueError, KeyError, TypeError) as exc:
                unresolved.append({'taskId': task, 'field': 'worktree', 'missing': str(exc)})
                continue
            if paths['worktree'].startswith('../../') and identity.get('setupState') == 'ready' and not Path(paths['absolute']).is_dir():
                unresolved.append({'taskId': task, 'field': 'worktree',
                                   'missing': identity['worktree'] + ' is not a worktree of this checkout; expected a path near ' + main})
                continue
            if paths['worktree'] != identity['worktree'] or 'mainWorktree' in identity:
                moved[task] = {'from': identity['worktree'], 'to': paths['worktree']}
            identity['worktree'] = paths['worktree']
            identity.pop('mainWorktree', None)
            if 'planning' in paths:
                identity['planning'] = paths['planning']
            binding = copy.deepcopy(identity)
            binding.update(worktree=paths['absolute'], mainWorktree=main)
            head = identity.pop('head', None)
            remote_head = identity.pop('remoteHead', None)
            stack_heads = identity.get('stack', {}).pop('heads', None) if isinstance(identity.get('stack'), dict) else None
            if head is not None:
                remote_head = remote_head or (head if identity['prState'] == 'created' else None)
                candidate = {'head': head, 'remoteHead': remote_head, 'contractHash': identity['contractHash'],
                             'bindingHash': identity_hash(identity), 'stackHeads': stack_heads or {}, 'purpose': 'migrated',
                             'verificationId': transaction_id, 'checkoutRole': 'task', 'checkoutRoot': paths['absolute'], 'checkoutBranch': identity['branch']}
                if task in head_records['tasks'] and head_records['tasks'][task] != candidate:
                    raise WorkflowError('EVIDENCE_CONFLICT', task, 'existing local head verification', heads_path, 'resolve head evidence before migration')
                head_records['tasks'][task] = candidate
                binding['remoteHead'] = remote_head
            elif task in head_records['tasks']:
                proof = head_records['tasks'][task]
                for field, value in {'checkoutRole': 'task', 'checkoutRoot': paths['absolute'], 'checkoutBranch': identity['branch']}.items():
                    if field not in proof:
                        proof[field] = value
                proof['bindingHash'] = identity_hash(identity)
                binding['checkoutRole'] = proof['checkoutRole']
                binding['head'] = proof['head']; binding['remoteHead'] = proof.get('remoteHead')
                if 'stack' in binding:
                    binding['stack']['heads'] = proof.get('stackHeads', {})
            validate_binding(binding, task, root / '_run/task-bindings.json')
        if unresolved:
            baseline.update(status='blocked', diagnostics=unresolved)
            _replace(manifest_path, encode(baseline))
            raise WorkflowError('MIGRATION_PATH_UNRESOLVED', root.name, unresolved, root / '_run/task-bindings.json',
                                'run migrate in the checkout that created these worktrees, or correct their paths; retry same transaction')
        if moved:
            layout['bindings'] = moved
    windows_path = root / '_run/window-bindings.json'
    windows = read_json(windows_path)
    if isinstance(windows, dict) and isinstance(windows.get('windows'), dict):
        # Window worktrees and planning directories are stored like task worktrees: relative to the main checkout.
        from workflow_state import main_checkout_of, relative_layout
        main, relocated, unresolved = main_checkout_of(project), {}, []
        for window, binding in windows['windows'].items():
            for field in ('worktree', 'planning'):
                value = binding.get(field) if isinstance(binding, dict) else None
                if isinstance(value, str) and value:
                    try:
                        relative = relative_layout({'worktree': value}, main)['worktree']
                    except ValueError as exc:
                        unresolved.append({'window': window, 'field': field, 'missing': str(exc)})
                        continue
                    if relative != value:
                        relocated[window + '.' + field] = {'from': value, 'to': relative}
                        binding[field] = relative
        if unresolved:
            baseline.update(status='blocked', diagnostics=unresolved)
            _replace(manifest_path, encode(baseline))
            raise WorkflowError('MIGRATION_PATH_UNRESOLVED', root.name, unresolved, windows_path,
                                'run migrate in the checkout that created these worktrees, or correct their paths; retry same transaction')
        if relocated:
            changes[windows_path] = encode(windows)
            layout['windows'] = relocated
    changes.update(control_ignore_changes(root))
    changes.update(migrate_entry_declarations(root, supplied.get('entryDeclarations')))
    changes.update(migrate_batch_records(root, supplied.get('batchRecords') or {}))
    changes.update(migrate_revisions(root))
    stage_path = root / '_run/stage.json'
    if stage_path.exists():
        stage_record = read_json(stage_path)
        if stage_record.get('schemaVersion') not in (1, SCHEMA_VERSION):
            raise WorkflowError('MIGRATION_VERSION_UNSUPPORTED', 'stage', 'schemaVersion 1 or 2', stage_path, 'provide supported stage history')
        stage_record['schemaVersion'] = SCHEMA_VERSION
        changes[stage_path] = encode(stage_record)
    current = validate_migration(root, changes, tasks, presentation)
    # Records made under the 2.0.x contract hash stay valid. Wherever a stored hash equals what 2.0.x computes from
    # the inputs as they are now, it becomes the current hash. Code reviews are immutable: they are mapped, not rewritten.
    recorded = _recorded_hashes(root)
    pairs = {task: {'from': recorded[task], 'to': contract['hash']} for task, contract in current.items()
             if recorded.get(task) and recorded[task] != contract['hash']}
    reviews_path, remapped = root / '_run/task-reviews.json', []
    reviews = read_json(reviews_path)
    if isinstance(reviews, dict):
        for task, record in reviews.items():
            if isinstance(record, dict) and task in pairs and record.get('contractHash') == pairs[task]['from']:
                record['contractHash'] = pairs[task]['to']
                remapped.append(task)
        if remapped:
            changes[reviews_path] = encode(reviews)
    if bindings is not None:
        for task, identity in bindings['tasks'].items():
            if task in pairs and identity.get('contractHash') == pairs[task]['from']:
                identity['contractHash'] = pairs[task]['to']
                proof = head_records['tasks'].get(task)
                if proof and proof.get('contractHash') == pairs[task]['from']:
                    proof['contractHash'] = pairs[task]['to']
        # One file per task from here on. The old shared file is removed once everything else is published.
        from workflow_state import split_bindings
        split, report = split_bindings(root, project, bindings, head_records)
        changes.update(split)
        layout['taskBindings'] = report
        if head_records['tasks']:
            changes[heads_path] = encode(head_records)
    if pairs:
        from handoff_contract import HASH_MIGRATIONS
        mapping = read_json(root / HASH_MIGRATIONS, {'schemaVersion': SCHEMA_VERSION, 'tasks': {}})
        for task, pair in sorted(pairs.items()):
            entries = mapping['tasks'].setdefault(task, [])
            if pair not in entries:
                entries.append(pair)
        changes[root / HASH_MIGRATIONS] = encode(mapping)
        layout['contractHashes'] = {'mapped': sorted(pairs), 'reviewsUpdated': sorted(remapped)}
    baseline['layout'] = layout
    baseline['backups'] = {path.relative_to(root).as_posix(): base64.b64encode(path.read_bytes()).decode('ascii') for path in changes if path.is_file()}
    replaced = root / '_run/task-bindings.json'
    if bindings is not None and replaced.is_file():
        baseline['removed'] = {'_run/task-bindings.json': {'sha256': digest(replaced.read_bytes()), 'base64': base64.b64encode(replaced.read_bytes()).decode('ascii')}}
    baseline['outputs'] = {path.relative_to(root).as_posix(): digest(content) for path, content in changes.items()}
    baseline.update(status='committed', taskIds=sorted(task_ids),
                    preservedInputs={name: value for name, value in before.items()
                                     if name not in ('_run/presentation.json', '_run/task-contracts.json', '_run/task-bindings.json',
                                                     '_run/task-reviews.json')})
    changes[manifest_path] = encode(baseline)
    atomic_publish(root, derived_id('migrate-', transaction_id), changes)
    _remove_replaced(root, baseline)
    return baseline


def _remove_replaced(root, manifest):
    """Remove the files a committed migration replaced with others, if they are still the bytes it recorded.

    Publishing cannot delete, so this is the last step. A process that dies between the two leaves the old bindings
    file beside the per-task files, which every reader refuses; repeating the same migrate finishes here.
    """
    for name, record in (manifest.get('removed') or {}).items():
        path = Path(root) / name
        if path.is_file() and digest(path.read_bytes()) == record.get('sha256'):
            path.unlink()

def mutate_transaction(root, transaction_id, operation, owned=None, extra_paths=None):
    """Run a generator transaction and, on any failure, undo the writes it logged.

    Only writes made through _replace or handoff_contract.write_text, by this process or
    its children, are logged. owned and extra_paths limit which logged writes are undone;
    None undoes all of them. Files the transaction did not write are never touched, and a
    logged file that someone else changed afterwards is kept and listed under conflicts.
    Interruption (Ctrl-C, exit) is undone like any other failure; a killed process is
    undone by the next writer through recover_unfinished.
    """
    root = Path(root).resolve()
    _validate_id(transaction_id)
    if os.environ.get(UNDO_LOG_ENV):
        return operation()  # nested: the outer transaction owns the undo log
    journal_path = root / '_run/transactions' / (transaction_id + '.json')
    log = journal_path.with_name(transaction_id + '.undo.jsonl')
    extras = [str(Path(path).resolve()) for path in (extra_paths or [])]
    with workflow_lock(root) as taken:
        if taken:
            recover_unfinished(root)
        record = {'schemaVersion': SCHEMA_VERSION, 'id': transaction_id, 'status': 'publishing',
                  'undoLog': log.name, 'owned': list(owned) if owned is not None else None,
                  'extraPaths': extras, 'startedAt': utc_now()}
        with contextlib.suppress(FileNotFoundError):
            log.unlink()
        _write_bytes(journal_path, encode(record))
        os.environ[UNDO_LOG_ENV] = str(log)
        finished = False
        try:
            result = operation()
            finished = True
            return result
        finally:
            os.environ.pop(UNDO_LOG_ENV, None)
            if finished:
                record.update(status='committed')
            else:
                error = sys.exc_info()[1]
                conflicts = _undo(log, _ownership(root, owned, extras))
                record.update(status='failed', error=str(error) or type(error).__name__)
                if conflicts:
                    record['conflicts'] = conflicts
            with contextlib.suppress(FileNotFoundError):
                log.unlink()
            _write_bytes(journal_path, encode(record))


def prune_transactions(root, keep=200, days=30):
    """Delete finished journals that are both older than `days` and outside the newest `keep`. Returns the count."""
    folder = Path(root) / '_run/transactions'
    journals = sorted((path for path in folder.glob('*.json')), key=lambda path: path.stat().st_mtime, reverse=True)
    limit, removed = time.time() - days * 86400, 0
    for path in journals[keep:]:
        if path.stat().st_mtime >= limit:
            continue
        try:
            status = json.loads(path.read_text(encoding='utf-8-sig')).get('status')
        except (OSError, ValueError, UnicodeError):
            continue
        if status in ('committed', 'failed'):
            path.unlink()
            removed += 1
    return removed


def compact_transactions(root):
    """Strip the previous-state bytes from finished journals written before 2.1.0. Returns (files, bytes saved)."""
    files = saved = 0
    for path in sorted((Path(root) / '_run/transactions').glob('*.json')):
        try:
            journal = json.loads(path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError, UnicodeError):
            continue
        if not isinstance(journal, dict) or journal.get('status') not in ('committed', 'failed'):
            continue
        heavy = any(isinstance(entry, dict) and 'content' in entry for entry in journal.get('before') or [])
        nested = any(isinstance(item, dict) and ('before' in item or 'targets' in item) for item in journal.get('attempts') or [])
        if not heavy and not nested:
            continue
        size = path.stat().st_size
        if heavy:
            journal['before'] = _finished(journal['before'])
        journal['attempts'] = [{key: item.get(key) for key in ('status', 'error', 'startedAt') if item.get(key) is not None}
                               for item in journal.get('attempts') or [] if isinstance(item, dict)]
        _write_bytes(path, encode(journal))
        files, saved = files + 1, saved + size - path.stat().st_size
    return files, saved


def migrate_revisions(root):
    """Rewrite only explicitly identifiable legacy revision metadata, retaining all prior fields."""
    changes = {}
    for path in sorted((root / '_run/patches').glob('*.json')):
        if path.name.endswith('.evidence.json'):
            continue
        record = read_json(path)
        if not isinstance(record, dict) or ('baseline' not in record and 'baselineHashes' not in record):
            continue
        if record.get('schemaVersion') != SCHEMA_VERSION:
            record['schemaVersion'] = SCHEMA_VERSION
            changes[path] = encode(record)
    path = root / '_run/revalidation.json'
    records = read_json(path, {})
    converted = copy.deepcopy(records)
    for task, entry in converted.items():
        if 'patch' in entry and 'patches' not in entry:
            source = root / '_run/patches' / (entry['patch'] + '.json')
            revision = read_json(source)
            if not revision or not revision.get('sourceVersion'):
                raise WorkflowError('MIGRATION_INPUT_INCOMPLETE', task, 'revision sourceVersion', source,
                                    'complete recorded revision identity; retry migrate')
            entry['patches'] = [{'patch': entry['patch'], 'sourceVersion': revision['sourceVersion'],
                                 'changedFields': entry.get('changedFields', [])}]
    if converted != records:
        changes[path] = encode(converted)
    return changes


def migrate_batch_records(root, supplied):
    """Archive legacy Markdown unchanged and publish immutable normalized records."""
    import build_docs
    changes, identities, rounds = {}, set(), set()
    for path in sorted((root / '_run/batches').glob('*.md')):
        text = path.read_text(encoding='utf-8-sig')
        front = re.match(r'^---\s*\n(.*?)\n---', text, re.S)
        if not front:
            raise WorkflowError('BATCH_MIGRATION_INPUT_INVALID', path.stem, 'frontmatter', path, 'provide complete batch input; retry migrate')
        raw = {}
        for line in front.group(1).splitlines():
            match = re.match(r'^([A-Za-z_][\w-]*)\s*:\s*(.*)$', line)
            if match:
                raw[match[1]] = match[2].strip().strip('\"\'')
        metadata = supplied.get(path.name) or supplied.get(path.stem) or {}
        merged = {**raw, **metadata}
        missing = [name for name in ('id', 'round', 'required_checks') if name not in merged]
        if missing:
            raise WorkflowError('BATCH_MIGRATION_INPUT_INCOMPLETE', path.stem, missing, path,
                                'supply batchRecords entry in migration input; retry same migrate transaction')
        identity = merged['id']
        _validate_id(identity)
        try:
            batch = int(raw['batch'])
            round_number = int(merged['round'])
        except (KeyError, TypeError, ValueError) as exc:
            raise WorkflowError('BATCH_MIGRATION_INPUT_INVALID', path.stem, 'integer batch/round', path, 'correct migration metadata') from exc
        if batch < 1 or round_number < 1 or isinstance(merged['round'], bool):
            raise WorkflowError('BATCH_MIGRATION_INPUT_INVALID', path.stem, 'positive integer batch/round', path, 'correct migration metadata')
        tasks = sorted({item for item in re.split(r'[,，、\s]+', raw.get('tasks', '')) if item})
        if not tasks or raw.get('verdict') not in ('open', 'clean', 'fixed') or raw.get('tests') not in ('pass', 'fail', 'skipped'):
            raise WorkflowError('BATCH_MIGRATION_INPUT_INVALID', path.stem, 'task set and explicit verdict/tests enums', path, 'correct source evidence')
        required = merged['required_checks']
        if isinstance(required, str) and required.isdigit():
            required = int(required)
        if isinstance(required, bool) or not isinstance(required, (int, list)) or (isinstance(required, int) and required < 0):
            raise WorkflowError('BATCH_MIGRATION_INPUT_INVALID', path.stem, 'required_checks integer/list', path, 'correct migration metadata')
        if raw['tests'] == 'skipped' and (required or not merged.get('skip_reason') or not merged.get('skip_source')):
            raise WorkflowError('BATCH_REQUIRED_CHECKS_MISSING', path.stem, 'skipped requires zero mandatory checks and reason/source', path,
                                'supply actual verification evidence; retry migrate')
        if raw['tests'] == 'fail' and raw['verdict'] in ('clean', 'fixed'):
            raise WorkflowError('BATCH_VERDICT_CONFLICT', path.stem, 'failed tests cannot close batch', path, 'resolve contradictory evidence')
        key = (tuple(tasks), round_number)
        if identity in identities or key in rounds:
            raise WorkflowError('EVIDENCE_CONFLICT', identity, 'duplicate batch record ID or round', path, 'resolve duplicate migration identities')
        identities.add(identity)
        rounds.add(key)
        normalized_repair_text = migrate_repair_text(text, metadata.get('repairTasks') or [], path)
        try:
            repairs = build_docs.parse_repair_tasks(normalized_repair_text, identity, batch)
        except ValueError as exc:
            raise WorkflowError('REPAIR_MIGRATION_INPUT_INCOMPLETE', identity, str(exc), path, 'provide batchRecords.repairTasks declarations; retry migrate') from exc
        if repairs and raw['verdict'] != 'open':
            raise WorkflowError('BATCH_VERDICT_CONFLICT', identity, 'unresolved repair tasks require open verdict', path, 'resolve conflicting evidence')
        record = {'schemaVersion': SCHEMA_VERSION, 'id': identity, 'round': round_number, 'batch': batch,
                  'tasks': tasks, 'date': raw.get('date', ''), 'verdict': raw['verdict'], 'tests': raw['tests'],
                  'pr': raw.get('pr', ''), 'note': raw.get('note', ''), 'required_checks': required,
                  'skip_reason': merged.get('skip_reason', ''), 'skip_source': merged.get('skip_source', ''),
                  'repairTasks': repairs, 'sourcePath': path.relative_to(root).as_posix(), 'sourceHash': digest(path.read_bytes()),
                  'sourceFrontmatter': raw}
        if raw.get('repair_schema'):
            if raw['repair_schema'] != '1':
                raise WorkflowError('BATCH_REPAIR_SCHEMA_INVALID', identity, raw['repair_schema'], path, 'use supported repair schema')
            record['repairSchema'] = 1
        build_docs.validate_batch_record(record, path)
        destination = root / '_run/batch-records' / (identity + '.json')
        if destination.exists() and read_json(destination) != record:
            raise WorkflowError('EVIDENCE_CONFLICT', identity, 'existing immutable batch record', destination, 'resolve contradictory evidence')
        changes[destination] = encode(record)
    return changes


def validate_migration(root, changes, tasks, presentation):
    """Validate the proposed whole data set in isolation before publishing any input."""
    from handoff_contract import analyze
    import build_docs
    with tempfile.TemporaryDirectory(prefix='workflow-migration-') as temp:
        staged = Path(temp) / 'docs'
        shutil.copytree(root, staged, ignore=shutil.ignore_patterns('tool-backups', 'transactions', '__pycache__'))
        for path, content in changes.items():
            target = staged / path.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        _, sections = build_docs.collect(str(staged))
        data = build_docs.extract(sections)
        if {task['id'] for task in data['tasks']} != {task['id'] for task in tasks}:
            raise WorkflowError('MIGRATION_TASK_SET_CHANGED', root.name, 'original task identities', staged, 'correct migration inputs')
        # The staged copy is outside the Git checkout. Verify merged repairs against the
        # source checkout's GitHub snapshot, whose bindings include checkout identity.
        records = build_docs.read_batch_records(str(staged), verified_root=root)
        _, repair_contracts = build_docs.inject_repair_tasks(data, records)
        checked = analyze(staged, data['tasks'], presentation, data['edges'], data['endpoints'], repair_contracts)
        blockers = [item for item in checked['issues'] if item['level'] == 'BLOCK']
        if blockers:
            raise WorkflowError('MIGRATION_VALIDATION_FAILED', root.name, blockers, root, 'complete migration input; retry same transaction')
        before_blocks, after_blocks = protected_blocks(root), protected_blocks(staged)
        if before_blocks != after_blocks:
            raise WorkflowError('MIGRATION_PROTECTED_BLOCK_CHANGED', root.name, 'code/notes/verification', staged, 'preserve protected input blocks')
        return checked['contracts']


def migrate_legacy_selections(presentation, definitions, supplied, diagnostics):
    handoff = presentation.get('handoff') or {}
    rules = {item.get('id'): item for item in handoff.get('ruleRegistry', []) if isinstance(item, dict)}
    for task, definition in definitions.items():
        if 'sections' in definition:
            original = definition['sections']
            refs = definition.get('sectionRefs')
            selected_sections = {item.get('section') for item in refs or [] if isinstance(item, dict)}
            if not isinstance(original, list) or not set(original) <= selected_sections:
                diagnostics.append({'taskId': task, 'field': 'sectionRefs', 'missing': ['explicit blocks covering legacy sections', original]})
            else:
                del definition['sections']
        selected = [rules[identity] for identity in definition.get('ruleIds', []) if identity in rules]
        blocks = {rule.get('source', {}).get('block') for rule in selected
                  if rule.get('source', {}).get('path') == '_run/presentation.json'}
        if 'archKeys' in definition:
            old_keys = definition['archKeys']
            uncovered = [key for key in old_keys if not any(block == 'handoff.architecture.' + key or (block or '').startswith('handoff.architecture.' + key + '.') for block in blocks)] if isinstance(old_keys, list) else ['archKeys must be an array']
            if uncovered:
                diagnostics.append({'taskId': task, 'field': 'ruleIds', 'missing': ['legacy architecture keys', uncovered]})
            else:
                del definition['archKeys']
        for field in ('architecture', 'conventions'):
            if handoff.get(field) and not any(block == 'handoff.' + field or (block or '').startswith('handoff.' + field + '.') for block in blocks):
                diagnostics.append({'taskId': task, 'field': 'ruleIds', 'missing': ['explicit legacy ' + field + ' applicability mapping']})


def migrate_repair_text(text, declarations, source):
    """Normalize an in-memory copy; the historical Markdown remains unchanged."""
    if not isinstance(declarations, list):
        raise WorkflowError('REPAIR_MIGRATION_INPUT_INVALID', str(source), 'repairTasks declaration array', source, 'correct migration input')
    by_key = {}
    for item in declarations:
        if not isinstance(item, dict) or not item.get('stableKey') or item['stableKey'] in by_key:
            raise WorkflowError('REPAIR_MIGRATION_INPUT_INVALID', str(source), 'unique stableKey', source, 'correct migration input')
        by_key[item['stableKey']] = item
    fields = {'capabilities': 'capabilities', 'stage': 'stage', 'ruleIds': 'rule-ids', 'integrationTask': 'integration-task', 'wiring': 'wiring'}
    seen = set()
    def convert(match):
        body = match.group(1)
        parsed = {}
        for line in body.splitlines():
            pair = re.match(r'^([a-z][a-z-]*):\s*(.*)$', line.strip(), re.I)
            if pair:
                parsed[pair.group(1).lower()] = pair.group(2).strip()
        stable = parsed.get('stable-key')
        extra = by_key.get(stable, {})
        if stable:
            seen.add(stable)
        for canonical, serialized in fields.items():
            if canonical not in extra:
                continue
            value = extra[canonical]
            rendered = ','.join(value) if isinstance(value, list) and value else 'none' if isinstance(value, list) else str(value)
            if serialized in parsed and parsed[serialized] != rendered:
                raise WorkflowError('MIGRATION_SEMANTIC_CHANGE', stable, serialized, source, 'preserve existing repair declaration')
            if serialized not in parsed:
                body += '\n' + serialized + ': ' + rendered
        return '```task\n' + body + '\n```'
    result = re.sub(r'```task\s*\n(.*?)\n```', convert, text, flags=re.S | re.I)
    if set(by_key) - seen:
        raise WorkflowError('REPAIR_MIGRATION_REFERENCE_INVALID', str(source), sorted(set(by_key) - seen), source, 'use recorded stable keys')
    return result


def migrate_entry_declarations(root, supplied):
    from handoff_contract import source_file, entry_declaration_blocks, valid_entry_facts
    changes = {}
    if supplied is not None and (not isinstance(supplied, dict) or set(supplied) != {'routes', 'pages'}):
        raise WorkflowError('MIGRATION_ENTRY_DECLARATIONS_INVALID', root.name, 'explicit routes/pages arrays', 'migration input', 'complete entryDeclarations')
    for kind, number in (('routes', 7), ('pages', 11)):
        sources = source_file(root, number)
        if len(sources) != 1:
            raise WorkflowError('MIGRATION_ENTRY_SOURCE_INVALID', kind, 'unique numbered source chapter', root, 'correct chapter identity before migration')
        path = sources[0]
        raw = path.read_bytes()
        try:
            blocks = entry_declaration_blocks(raw.decode('utf-8-sig'))
        except ValueError as exc:
            raise WorkflowError('MIGRATION_ENTRY_SOURCE_INVALID', kind, str(exc), path, 'repair the existing declaration block') from exc
        if len(blocks) > 1:
            raise WorkflowError('MIGRATION_ENTRY_SOURCE_INVALID', kind, 'one declaration block', path, 'resolve duplicate source declarations')
        entries = supplied.get(kind) if supplied is not None else None
        if entries is None:
            if not blocks:
                raise WorkflowError('MIGRATION_ENTRY_DECLARATIONS_REQUIRED', kind, 'entryDeclarations.' + kind + ' explicit array', path,
                                    'confirm the source entry set in migration input; retry the same migration')
            continue
        if not isinstance(entries, list):
            raise WorkflowError('MIGRATION_ENTRY_DECLARATIONS_INVALID', kind, 'explicit array', 'migration input', 'provide declared source entries')
        for item in entries:
            missing = valid_entry_facts(item)
            if isinstance(item, dict) and 'ownerTask' in item:
                missing.append('ownerTask belongs to handoff ledger, not the source declaration')
            if missing:
                raise WorkflowError('MIGRATION_ENTRY_DECLARATIONS_INVALID', kind, missing, 'migration input', 'complete source declaration facts')
        expected = {'schemaVersion': SCHEMA_VERSION, kind: entries}
        if blocks:
            try:
                current = json.loads(blocks[0])
            except ValueError as exc:
                raise WorkflowError('MIGRATION_ENTRY_SOURCE_INVALID', kind, str(exc), path, 'repair the existing declaration block') from exc
            if current != expected:
                raise WorkflowError('EVIDENCE_CONFLICT', kind, 'source declaration differs from supplied migration facts', path, 'resolve the explicit source conflict before migration')
        else:
            changes[path] = raw + b'\n\n```entry-declarations\n' + encode(expected) + b'```\n'
    return changes
