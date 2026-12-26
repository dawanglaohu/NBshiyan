#!/usr/bin/env python3
"""Read the official stacks REST contract used by github/gh-stack v0.1.0."""
import json
import os
import re
import subprocess
import time

from workflow_data import WorkflowError, utc_now

SOURCE = 'https://github.com/github/gh-stack/blob/v0.1.0/internal/github/github.go'
SOURCE_BLOB = '2bd577ca0e06a8fd34d9118e7caab0235c2e2a0b'


RETRY_DELAYS = (2, 4, 8)
# Wording gh and the Go network stack actually print. The bare "EOF" comes as: Get "https://api.github.com/...": EOF
TRANSIENT = re.compile(r'HTTP 5\d\d|timeout|timed out|deadline exceeded|connection (?:reset|refused)|forcibly closed|broken pipe|\bEOF\b'
                       r'|TLS handshake|no such host|server misbehaving|network is unreachable|dial tcp|wsarecv|wsasend|stream error|GOAWAY'
                       r'|temporarily unavailable|rate limit|submitted too quickly', re.I)


def parse_remote(remote):
    """Normalise a Git remote to (host, 'owner/repo'), or None when it is not a hosted repository URL.

    Accepts scp-like SSH (git@host:owner/repo) and ssh://, https://, http://, git:// URLs.
    Credentials, the port and a trailing .git are dropped.
    """
    value = (remote or '').strip()
    match = re.fullmatch(r'[A-Za-z][A-Za-z0-9+.-]*://(?:[^@/]+@)?([^/:@]+)(?::\d+)?/(.+)', value)
    if not match:
        match = re.fullmatch(r'(?:[^@/:]+@)?([^/:@]+):(?!/)(.+)', value)
    if not match:
        return None
    host, path = match.group(1).lower(), match.group(2).strip('/')
    if path.lower().endswith('.git'):
        path = path[:-4]
    return (host, path) if re.fullmatch(r'[^/\s]+/[^/\s]+', path) else None


def redact_remote(remote):
    """A remote URL without embedded credentials, safe for diagnostics and records."""
    return re.sub(r'(://)[^@/]+@', r'\1', (remote or '').strip())


def binding_host(binding):
    return (binding.get('host') or 'github.com').lower()


def remote_matches(remote, binding):
    """Whether a checkout's origin is the bound repository; host and path compare case-insensitively."""
    parsed = parse_remote(remote)
    return parsed is not None and (parsed[0], parsed[1].lower()) == (binding_host(binding), binding['repository'].lower())


def pull_url(binding, number=None):
    return 'https://' + binding_host(binding) + '/' + binding['repository'] + '/pull/' + str(binding['pr'] if number is None else number)


def host_arguments(binding):
    host = binding_host(binding)
    return [] if host == 'github.com' else ['--hostname', host]


def gh_run(arguments, cwd=None):
    """Run gh, pausing 2, 4 and 8 seconds before retrying network errors, 5xx responses and rate limiting.

    Client errors and unresolved objects are returned at once. A missing executable or a
    final timeout is returned as a failed process whose stderr states the reason.
    """
    command = ['gh', *arguments]
    for delay in RETRY_DELAYS + (None,):
        try:
            result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, encoding='utf-8', timeout=60)
        except FileNotFoundError as exc:
            # Also raised for a working directory that does not exist; say which of the two it was.
            missing = str(cwd) if cwd is not None and not os.path.isdir(str(cwd)) else None
            return subprocess.CompletedProcess(command, 127, '', 'working directory does not exist: ' + missing if missing
                                               else 'gh executable not found on PATH')
        except OSError as exc:
            return subprocess.CompletedProcess(command, 126, '', 'could not start gh: ' + str(exc))
        except subprocess.TimeoutExpired:
            result = subprocess.CompletedProcess(command, 124, '', 'gh timed out after 60 seconds')
        if result.returncode == 0 or delay is None or not TRANSIENT.search(result.stderr or ''):
            return result
        time.sleep(delay)


def _get(binding, endpoint, missing_ok=False):
    """One GET against the REST API through gh; the decoded JSON body, or None for a 404 when that is allowed."""
    # The endpoint names the repository, so no checkout is needed. A task being prepared has no worktree yet.
    result = gh_run(['api'] + host_arguments(binding) + ['--method', 'GET', '--include', endpoint])
    status = re.match(r'^HTTP/\S+\s+(\d{3})\b', result.stdout or '')
    if not status:
        if result.returncode:
            # gh itself failed (not installed, not logged in, no network): there is no HTTP response to interpret.
            raise WorkflowError('GH_COMMAND_FAILED', binding['taskId'], (result.stderr or '').strip() or 'gh exited %d without output' % result.returncode,
                                endpoint, 'restore the GitHub CLI, its login and network access; retry execution-check')
        raise WorkflowError('STACK_HTTP_RESPONSE_INVALID', binding['taskId'], 'HTTP status line from gh api --include', endpoint, 'repeat official stack query')
    code = int(status.group(1))
    if code == 404 and missing_ok:
        return None
    if code != 200 or result.returncode:
        raise WorkflowError('OFFICIAL_STACK_QUERY_FAILED', binding['taskId'], 'HTTP ' + str(code) + ': ' + result.stderr.strip(), endpoint,
                            'restore GitHub access and stack identity; retry execution-check')
    parts = re.split(r'\r?\n\r?\n', result.stdout, maxsplit=1)
    if len(parts) != 2:
        raise WorkflowError('STACK_HTTP_RESPONSE_INVALID', binding['taskId'], 'JSON body after response headers', endpoint, 'repeat official stack query')
    try:
        return json.loads(parts[1])
    except ValueError as exc:
        raise WorkflowError('STACK_RESPONSE_INVALID', binding['taskId'], str(exc), endpoint, 'repeat official stack query') from exc


def query_stack_number(binding, number, missing_ok=False):
    return _get(binding, 'repos/' + binding['repository'] + '/stacks/' + str(number), missing_ok)


STACK_PAGE = 100
STACK_PAGES = 30


def discover_stack(binding):
    """The open official stack that contains the bound pull request, as GitHub returns it, or None.

    GitHub has no endpoint for "the stack of this pull request" (repos/…/pulls/N/stack answers 404). The stacks of
    the repository are listed instead: newest first, open and closed alike, with their members and member heads.
    A single pull request has no stack; GitHub creates one when a second layer is submitted.
    """
    source = 'repos/' + binding['repository'] + '/stacks'
    for page in range(1, STACK_PAGES + 1):
        stacks = _get(binding, source + '?per_page=%d&page=%d' % (STACK_PAGE, page), True)
        if stacks is None:
            return None     # the repository, or this host, has no stacks
        if not isinstance(stacks, list):
            raise WorkflowError('STACK_RESPONSE_INVALID', binding['taskId'], 'list of stacks', source, 'repeat official stack query')
        for stack in stacks:
            members = stack.get('pull_requests') if isinstance(stack, dict) else None
            if isinstance(stack, dict) and stack.get('open') is True and isinstance(members, list) and any(isinstance(item, dict) and item.get('number') == binding['pr'] for item in members):
                return stack
        if len(stacks) < STACK_PAGE:
            return None
    raise WorkflowError('STACK_DISCOVERY_INCOMPLETE', binding['taskId'], 'an open stack within the newest %d stacks' % (STACK_PAGE * STACK_PAGES), source,
                        'close stacks that are finished; retry')


def stack_identity(raw, task):
    """What head evidence records of a stack: its number, base branch, ordered members and each member's head."""
    members = raw.get('pull_requests') if isinstance(raw, dict) else None
    base = raw.get('base') if isinstance(raw, dict) else None
    if (not isinstance(members, list) or not members or type(raw.get('number')) is not int or not isinstance(base, dict) or not base.get('ref')
            or any(not isinstance(item, dict) or type(item.get('number')) is not int or not isinstance(item.get('head'), dict)
                   or not isinstance(item['head'].get('sha'), str) for item in members)):
        raise WorkflowError('STACK_RESPONSE_INVALID', task, ['number', 'base.ref', 'pull_requests[].number', 'pull_requests[].head.sha'],
                            'stacks', 'repeat official stack query')
    return {'number': raw['number'], 'baseBranch': base['ref'], 'members': [item['number'] for item in members],
            'heads': {str(item['number']): item['head']['sha'] for item in members}}


def verify_stack(binding, action, pr_query, stack_query=None):
    """Verify repository-scoped stack identity, ordered members, all heads and PR chain."""
    stack = binding['stack']
    source = 'repos/' + binding['repository'] + '/stacks/' + str(stack['number'])
    query = stack_query or query_stack_number
    raw = query(binding, stack['number'], False)
    required = ('number', 'base', 'open', 'pull_requests')
    if not isinstance(raw, dict) or any(key not in raw for key in required):
        raise WorkflowError('STACK_RESPONSE_INVALID', binding['taskId'], list(required), source, 'repeat official stack query')
    if type(raw['number']) is not int or raw['number'] != stack['number'] or type(raw['open']) is not bool:
        raise WorkflowError('STACK_IDENTITY_MISMATCH', binding['taskId'], stack['number'], source, 'bind the current official stack')
    if not isinstance(raw['base'], dict) or raw['base'].get('ref') != stack.get('baseBranch'):
        raise WorkflowError('STACK_BASE_MISMATCH', binding['taskId'], stack.get('baseBranch'), source, 'verify and bind official stack base')
    heads = stack.get('heads')
    if not isinstance(heads, dict) or set(heads) != {str(number) for number in stack['members']}:
        raise WorkflowError('STACK_HEADS_MISSING', binding['taskId'], stack['members'], '_run/task-heads.json', 'capture-head; retry execution-check')
    entries = raw['pull_requests']
    if not isinstance(entries, list) or any(not isinstance(item, dict) for item in entries):
        raise WorkflowError('STACK_MEMBERS_INVALID', binding['taskId'], 'ordered pull_requests objects', source, 'repeat official stack query')
    if [item.get('number') for item in entries] != stack['members']:
        raise WorkflowError('STACK_MEMBERS_CHANGED', binding['taskId'], stack['members'], source, 'review changed official membership/order before rebinding')
    if not raw['open']:
        raise WorkflowError('STACK_CLOSED', binding['taskId'], 'open official stack', source, 'select the current lifecycle action')
    through = stack.get('mergeThrough')
    if through is not None:
        if type(through) is not int or through not in stack['members']:
            raise WorkflowError('MERGE_PREFIX_INVALID', binding['taskId'], through, source, 'name a member of this stack with --through; members: ' + ', '.join(map(str, stack['members'])))
        # gh stack merge takes a stack number or a PR number. Stacks, pull requests and issues draw their numbers from one
        # sequence, so the two never coincide: the whole stack is named by the stack number, a strict prefix by its top PR.
    affected = stack['members'][:stack['members'].index(through) + 1] if through is not None and action == 'merge' else stack['members']
    expected_base, checked = stack['baseBranch'], []
    for entry in entries:
        number = entry['number']
        if (type(number) is not int or entry.get('state') not in ('open', 'closed') or type(entry.get('draft')) is not bool
                or 'merged_at' not in entry or (entry['merged_at'] is not None and not isinstance(entry['merged_at'], str))
                or not isinstance(entry.get('head'), dict) or not entry['head'].get('ref')):
            raise WorkflowError('STACK_MEMBER_INVALID', binding['taskId'], number, source, 'repeat official stack query')
        head = entry['head'].get('sha')
        if not isinstance(head, str) or not re.fullmatch(r'[0-9a-f]{40,64}', head) or head != heads[str(number)]:
            raise WorkflowError('STACK_HEAD_CHANGED', binding['taskId'], {'pr': number, 'expected': heads[str(number)], 'actual': head}, source,
                                'review changed head before rebinding')
        member_binding = dict(binding, pr=number, head=head, branch=entry['head']['ref'])
        actual = pr_query(member_binding)
        if (not isinstance(actual, dict) or actual.get('number') != number or actual.get('headRefOid') != head
                or actual.get('headRefName') != entry['head']['ref']
                or actual.get('url') != pull_url(binding, number)
                or actual.get('state') not in ('OPEN', 'CLOSED', 'MERGED')):
            raise WorkflowError('STACK_PR_MISMATCH', binding['taskId'], number, source, 'refresh exact member PR facts')
        merged = bool(entry['merged_at'])
        if merged != (actual['state'] == 'MERGED'):
            raise WorkflowError('STACK_MEMBER_STATE_CHANGED', binding['taskId'], number, source, 'refresh stack and PR facts together')
        if not merged:
            if actual.get('baseRefName') != expected_base:
                raise WorkflowError('STACK_ORDER_MISMATCH', binding['taskId'], {'pr': number, 'expectedBase': expected_base}, source,
                                    'synchronize the official chain and reverify')
            expected_base = entry['head']['ref']
        if number in affected:
            if actual['state'] == 'CLOSED':
                raise WorkflowError('STACK_MEMBER_CLOSED', binding['taskId'], number, source, 'resolve the closed unmerged member')
            if actual.get('mergeQueueEntry') is not None:
                raise WorkflowError('STACK_MEMBER_QUEUED', binding['taskId'], number, source, 'wait for verified merge queue completion')
            if action == 'merge' and entry['draft']:
                raise WorkflowError('STACK_MEMBER_DRAFT', binding['taskId'], number, source, 'complete the member review and readiness')
            if action == 'merge' and actual.get('mergeable') == 'CONFLICTING':
                raise WorkflowError('STACK_MEMBER_CONFLICTING', binding['taskId'], number, source,
                                    'rebase that layer onto its base and resolve the conflicts; restack the layers above it; capture-head; retry merge')
        if number == binding.get('pr') and (head != (binding.get('remoteHead', binding['head']) if action == 'submit' else binding['head']) or entry['head']['ref'] != binding['branch']):
            raise WorkflowError('STACK_TASK_BINDING_MISMATCH', binding['taskId'], number, source, 'restore the exact task stack binding')
        checked.append({'pr': number, 'head': head, 'branch': entry['head']['ref'], 'state': actual['state'], 'base': actual.get('baseRefName')})
    whole = through is None or through == stack['members'][-1]
    return {'status': 'pass', 'number': stack['number'], 'members': stack['members'], 'baseBranch': stack['baseBranch'],
            'checked': checked, 'mergeThrough': through,
            'mergeTarget': {'kind': 'stack' if whole else 'pr', 'number': stack['number'] if whole else through}, 'verifiedAt': utc_now(), 'source': source, 'schemaSource': SOURCE, 'schemaBlob': SOURCE_BLOB}
