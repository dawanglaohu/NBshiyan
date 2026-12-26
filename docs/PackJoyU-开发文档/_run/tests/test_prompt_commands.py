"""Commands that prompts spell out, run as written on real fixtures; builds under interruption and contention.

Text-containment assertions cannot tell whether a command works. The implementation prompt once
prescribed a transaction ID that exceeded the internal limit, and the S1 prompt's first command
needed a file that S1 writes later: both failed when followed literally while every test passed.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
if (SCRIPTS / 'scripts').is_dir():
    SCRIPTS /= 'scripts'
sys.path.insert(0, str(SCRIPTS))
import build_docs
import handoff_contract as hc
import maintain_docs
import workflow_data
import workflow_state
from test_maintenance import fixture
from test_workflow_prompts import fixture as prompt_fixture, run as compile_expression

ENVIRONMENT = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONDONTWRITEBYTECODE='1')


def command_shell():
    """The shell an agent types prompt commands into: sh on POSIX, Git Bash on Windows."""
    if os.name == 'posix':
        return ['sh', '-c']
    git = shutil.which('git')
    for root in (Path(git).resolve().parents[1:3] if git else ()):
        if (root / 'bin/bash.exe').is_file():
            return [str(root / 'bin/bash.exe'), '-c']
    return None


def docs_assignment(prompt):
    """The one place a task prompt names its documentation root: DOCS="...". Its commands say $DOCS."""
    found = re.search(r'文档根：(DOCS="[^"\n]+")', prompt)
    if not found:
        raise AssertionError('the prompt does not name its documentation root: ' + prompt[:400])
    return found.group(1)


def run_as_written(shell, command, cwd, setup=None):
    """Run one prompt command verbatim, after the assignment its prompt gives for $DOCS when it has one.

    The launcher's interpreter is pinned to this test's Python through the environment; DOCS is never inherited.
    """
    if not command.startswith('node '):
        raise AssertionError('prompt command does not start through the launcher: ' + command)
    environment = dict(ENVIRONMENT, UNATTENDED_RUN_PYTHON=sys.executable)
    environment.pop('DOCS', None)
    return subprocess.run(shell + [command if setup is None else setup + '\n' + command], cwd=str(cwd), env=environment,
                          capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=300)


def quiet(function, *arguments, **options):
    with contextlib.redirect_stdout(io.StringIO()):
        return function(*arguments, **options)


def git(directory, *arguments):
    return subprocess.run(['git', '-C', str(directory), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *arguments],
                          capture_output=True, text=True, encoding='utf-8', check=True).stdout.strip()


class PromptCommandTests(unittest.TestCase):
    """A prepared task in a real Git worktree; the commands come out of the compiled prompts."""

    def setUp(self):
        self.shell = command_shell()
        if not self.shell or not shutil.which('node'):
            self.skipTest('needs a POSIX shell (Git Bash on Windows) and node')
        self.temp = tempfile.TemporaryDirectory(prefix='prompt-commands-')
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name).resolve() / 'proj'
        self.project.mkdir()
        self.docs = fixture(self.project)
        quiet(maintain_docs.build, self.docs)
        git(self.project, 'init')
        git(self.project, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        # Git for Windows 的默认：检出时把 LF 转成 CRLF。任务工作树里的文件因此与安装器按 LF 写入的内容「大小不同」。
        git(self.project, 'config', 'core.autocrlf', 'true')
        git(self.project, 'remote', 'add', 'origin', 'https://github.com/owner/repo.git')
        git(self.project, 'add', '--all')
        git(self.project, 'commit', '-m', 'baseline')
        self.worktree = self.project / 'task-worktree'
        # 任务没有预先登记：prepare-task 按项目约定推出仓库、分支和主干，这里只指定工作树的位置。
        quiet(workflow_state.prepare_task, self.docs, 'M1-T1', 'prepare-one', {'worktree': 'task-worktree'})
        quiet(maintain_docs.build, self.docs)
        self.task_docs = self.worktree / self.docs.relative_to(self.project)
        self.addCleanup(subprocess.run, ['git', '-C', str(self.project), 'worktree', 'remove', '--force', str(self.worktree)],
                        capture_output=True)

    def implement(self):
        (self.worktree / 'src').mkdir(exist_ok=True)
        (self.worktree / 'src/task-1.ts').write_text('module.exports.echo = value => value;\n', encoding='utf-8')
        git(self.worktree, 'add', '--all')
        git(self.worktree, 'commit', '-m', 'implement echo')
        return git(self.worktree, 'rev-parse', 'HEAD')

    def test_capture_head_commands_from_the_implementation_prompt_run(self):
        prompt = hc.read_json(self.docs / '_run/dispatch.json')['tasks']['M1-T1']['implementation']
        match = re.search(r'node "[^"]+/_run/run\.js" maintain_docs\.py "[^"]+" capture-head --task M1-T1 --transaction "[^"]+"', prompt)
        self.assertIsNotNone(match, prompt)
        capture = match.group(0)
        self.assertIn('execution-check --task M1-T1 --action submit', prompt)
        setup = docs_assignment(prompt)
        self.assertEqual(Path(setup[len('DOCS="'):-1]), self.task_docs)
        head = self.implement()
        result = run_as_written(self.shell, capture, self.worktree, setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(hc.read_json(self.task_docs / '_run/task-heads.json')['tasks']['M1-T1']['head'], head)
        self.assertEqual(workflow_state.read_runtime(self.task_docs)['status'], 'current')
        entry = capture[:capture.index(' capture-head')]
        result = run_as_written(self.shell, entry + ' execution-check --task M1-T1 --action submit', self.worktree, setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # 推送后的那次采集：提示词写明以 cap-pushed-<任务>- 加同样取得的 12 位 HEAD 为新事务 ID。
        self.assertIn('cap-pushed-M1-T1-', prompt)
        pushed = re.sub(r'--transaction "cap-M1-T1-', '--transaction "cap-pushed-M1-T1-', capture)
        self.assertNotEqual(pushed, capture)
        result = run_as_written(self.shell, pushed, self.worktree, setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_archive_command_from_the_review_prompt_runs(self):
        self.implement()
        quiet(workflow_state.capture_head, self.task_docs, 'M1-T1', 'tested-head')
        hc.write_json(self.task_docs / '_run/task-intents.json', {'schemaVersion': 2, 'tasks': {'M1-T1': 'review'}})
        quiet(workflow_state.refresh_runtime, self.task_docs, 'review-intent')
        payload = json.loads(build_docs.js_payload((self.docs / 'docs-data.js').read_text(encoding='utf-8'), 'window.DOCS = '))
        payload['runtime'] = workflow_state.read_runtime(self.task_docs)
        self.assertEqual(payload['runtime']['tasks']['M1-T1']['status'], 'review')
        compiled = compile_expression(payload, "compileTask(DT.tasks.filter(function(t){return t.id==='M1-T1';})[0],'review')")
        self.assertEqual(compiled['status'], 'ready', compiled['diagnostics'])
        self.assertIn('next --task M1-T1 --after review', compiled['text'])
        later = compile_expression(payload, "laterText(DT.tasks.filter(function(t){return t.id==='M1-T1';})[0],'review')")
        match = re.search(r'node "[^"]+/_run/run\.js" maintain_docs\.py "[^"]+" archive-control --task M1-T1 --destination "[^"]+" --transaction "[^"]+"',
                          later)
        self.assertIsNotNone(match, later)
        setup = docs_assignment(compiled['text'])
        result = run_as_written(self.shell, match.group(0), self.worktree, setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(list((self.docs / '_run/control-archive/M1-T1').glob('*.json'))), 1)
        # 省略 --destination：归档到主检出里同一相对位置的文档根，不用在命令里写本机路径。
        shorter = re.sub(r' --destination "[^"]+"', '', match.group(0)).replace(match.group(0).rsplit('--transaction ', 1)[1], '"archive-default"')
        result = run_as_written(self.shell, shorter, self.worktree, setup)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.docs / '_run/control-archive/M1-T1/archive-default.json').is_file())


CRLF, LF = bytes([13, 10]), bytes([10])


class InstalledProjectWorktreeTests(unittest.TestCase):
    """A project whose tools are committed, as real projects are, checked out with core.autocrlf=true."""

    def setUp(self):
        import install_project
        self.temp = tempfile.TemporaryDirectory(prefix='installed-worktree-')
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name).resolve() / 'proj'
        self.project.mkdir()
        self.docs = fixture(self.project)
        quiet(install_project.install, self.docs, self.project)
        quiet(maintain_docs.build, self.docs)
        git(self.project, 'init')
        git(self.project, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        git(self.project, 'config', 'core.autocrlf', 'true')
        git(self.project, 'remote', 'add', 'origin', 'https://github.com/owner/repo.git')
        git(self.project, 'add', '--all')
        git(self.project, 'commit', '-m', 'baseline')
        quiet(workflow_state.prepare_task, self.docs, 'M1-T1', 'prepare-one', {'worktree': 'task-worktree'})
        self.worktree = self.project / 'task-worktree'
        self.task_docs = self.worktree / self.docs.relative_to(self.project)
        self.addCleanup(subprocess.run, ['git', '-C', str(self.project), 'worktree', 'remove', '--force', str(self.worktree)], capture_output=True)

    def status(self):
        listed = subprocess.run(['git', '-C', str(self.worktree), '-c', 'core.quotepath=false', 'status', '--porcelain', '--untracked-files=all'],
                                capture_output=True, text=True, encoding='utf-8', check=True).stdout
        return [line[3:] for line in listed.splitlines()]

    def test_committing_only_the_task_paths_is_enough_for_capture_head(self):
        """prepare-task 在新工作树里重装工具。检出是 CRLF、写入是 LF 时，git status 把几十个内容没变的文件列为已修改；
        只提交自己路径的会话原先因此卡在 WORKTREE_DIRTY。"""
        bindings = self.docs.relative_to(self.project).as_posix() + '/_run/task-bindings/M1-T1.json'
        self.assertIn(CRLF, (self.task_docs / 'README.md').read_bytes())
        # 主检出里没有任何入库文件被 prepare-task 改动；任务自己的绑定文件只出现在任务工作树里。
        self.assertEqual(git(self.project, 'status', '--porcelain', '--untracked-files=no').strip(), '')
        self.assertFalse((self.docs / '_run/task-bindings').exists())
        self.assertNotIn(CRLF, (self.task_docs / '_run/stage.py').read_bytes())
        self.assertEqual(self.status(), [bindings])
        (self.worktree / 'src').mkdir(exist_ok=True)
        (self.worktree / 'src/task-1.ts').write_text('module.exports.echo = value => value;' + chr(10), encoding='utf-8')
        git(self.worktree, 'add', '--', 'src/task-1.ts', bindings)
        git(self.worktree, 'commit', '-m', 'implement echo; record the prepared binding')
        runtime = quiet(workflow_state.capture_head, self.task_docs, 'M1-T1', 'only-task-paths')
        self.assertEqual(runtime['status'], 'current')
        (self.worktree / 'src/extra.ts').write_text('left behind', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'WORKTREE_DIRTY.*uncommitted: src/extra.ts'):
            quiet(workflow_state.capture_head, self.task_docs, 'M1-T1', 'with-an-untracked-file')

    def test_a_tool_rewritten_with_other_line_endings_is_not_uncommitted_content(self):
        import workflow_data
        bindings = self.docs.relative_to(self.project).as_posix() + '/_run/task-bindings/M1-T1.json'
        tool = self.task_docs / '_run/stage.py'
        tool.write_bytes(tool.read_bytes().replace(LF, CRLF))
        self.assertEqual(workflow_data.uncommitted_paths(self.worktree), [bindings])


    def drift(self):
        """漂移检查每次回复结束都由 Stop hook 执行。原先每个生成器文件起两个 git 进程，共约 36 个。"""
        import subprocess as real
        calls = []
        original = real.run
        def counting(command, *arguments, **options):
            if command[:1] == ['git']:
                calls.append(command)
            return original(command, *arguments, **options)
        with patch.object(hc.subprocess, 'run', side_effect=counting):
            reasons = hc.runtime_drift(self.docs)
        return reasons, len(calls)

    def test_reports_real_changes_only_and_asks_git_a_fixed_number_of_times(self):
        reasons, calls = self.drift()
        self.assertEqual(reasons, [])
        self.assertLessEqual(calls, 4)
        tool = self.docs / '_run/review.py'
        original = tool.read_bytes()
        tool.write_bytes(original.replace(LF, CRLF))           # other line endings, same content: not a change
        reasons, _ = self.drift()
        self.assertEqual([reason for reason in reasons if '未提交改动' in reason], [])
        tool.write_bytes(original + b'# local patch' + LF)
        reasons, calls = self.drift()
        self.assertEqual(len([reason for reason in reasons if '未提交改动：review.py；' in reason]), 1)
        self.assertEqual(len([reason for reason in reasons if 'tool-version.json 不一致：review.py' in reason]), 1)
        self.assertLessEqual(calls, 4)
        tool.write_bytes(original)
        git(self.project, 'rm', '-q', '--cached', '--', self.docs.relative_to(self.project).as_posix() + '/_run/stage.py')
        reasons, _ = self.drift()
        self.assertTrue(any('未提交改动：stage.py（未跟踪）' in reason for reason in reasons), reasons)


class EmittedTransactionIdTests(unittest.TestCase):
    """Every --transaction value a compiled prompt prints must be accepted once the shell has expanded it."""

    @staticmethod
    def expanded_ids(text):
        ids = []
        for quoted, bare in re.findall(r'--transaction (?:"([^"]+)"|([A-Za-z0-9._<>-]+))', text):
            value = (quoted or bare).replace('$(git rev-parse --short=12 HEAD)', 'a' * 12).replace('$(git rev-parse HEAD)', 'a' * 40)
            ids.append(value)
        return ids

    def test_prompts_for_every_role_and_state_emit_valid_ids(self):
        if not shutil.which('node'):
            self.skipTest('needs node')
        texts = []
        def collect(data, expression):
            result = compile_expression(data, expression)
            self.assertEqual(result['status'], 'ready', result['diagnostics'])
            texts.append(result['text'])
        waiting = prompt_fixture()
        for role in ('impl', 'review', 'resume', 'bug'):
            collect(waiting, "compileTask(DT.tasks[0],'" + role + "')")
        for rounds in (0, 1):
            reviewing = prompt_fixture()
            reviewing['runtime']['tasks']['M1-T1'].update(status='review', reviewRound=rounds)
            collect(reviewing, "compileTask(DT.tasks[0],'review')")
        landed = prompt_fixture()
        landed['runtime']['tasks']['M1-T1'].update(status='done', githubState='MERGED', mergeCommit='b' * 40)
        collect(landed, "compileTask(DT.tasks[0],'review')")
        collect(landed, 'compileBatch(0)')
        ids = [value for text in texts for value in self.expanded_ids(text)]
        self.assertGreaterEqual(len(ids), 4, ids)
        for value in ids:
            self.assertNotIn('$(', value)
            if '<' not in value:
                workflow_data._validate_id(value)
            self.assertLessEqual(len(value), 64, value)


class StageOnePromptTests(unittest.TestCase):
    """S1 starts in a directory that does not exist yet; the prompt's own commands must get it going."""

    def test_s1_prompt_commands_run_on_an_empty_project(self):
        shell = command_shell()
        if not shell:
            self.skipTest('needs a POSIX shell (Git Bash on Windows)')
        if SCRIPTS.name != 'scripts':
            self.skipTest('the S1 start prompt is printed from the skill source, not from a project _run/')
        with tempfile.TemporaryDirectory(prefix='s1-') as temp:
            project = Path(temp).resolve() / '新项目 demo'
            project.mkdir()
            docs = project / 'docs/新项目-开发文档'
            prompt = subprocess.run([sys.executable, '-B', str(SCRIPTS / 'stage.py'), str(docs), '--prompt', 'S1', '--root', str(project)],
                                    capture_output=True, text=True, encoding='utf-8', env=ENVIRONMENT, timeout=120)
            self.assertEqual(prompt.returncode, 0, prompt.stdout + prompt.stderr)
            commands = re.findall(r'`(node "[^`]+)`', prompt.stdout)
            self.assertGreaterEqual(len(commands), 3, prompt.stdout)
            self.assertIn('install_project.py', commands[0])
            installed = run_as_written(shell, commands[0], project)
            self.assertEqual(installed.returncode, 0, installed.stdout + installed.stderr)
            for name in ('stage.py', 'maintain_docs.py', 'build_vault.py', 'project-config.json'):
                self.assertTrue((docs / '_run' / name).is_file(), name)
            report = run_as_written(shell, commands[1], project)
            self.assertEqual(report.returncode, 0, report.stdout + report.stderr)
            self.assertIn('S1', report.stdout)
            # 关卡此时该拦下：还没写任何 S1 产物。它要给出缺项，而不是因为工具或配置缺失而崩。
            gate = run_as_written(shell, commands[2], project)
            self.assertEqual(gate.returncode, 1, gate.stdout + gate.stderr)
            self.assertIn('context.md', gate.stdout + gate.stderr)


class BuildUnderFailureTests(unittest.TestCase):
    """The real build, with its child processes, killed half-way and run twice at once."""

    def setUp(self):
        if not shutil.which('node'):
            self.skipTest('needs node')
        self.temp = tempfile.TemporaryDirectory(prefix='build-injection-')
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name).resolve() / 'proj'
        self.project.mkdir()
        self.docs = fixture(self.project)

    def leftovers(self):
        found = [path.name for path in (self.docs / '_run/transactions').iterdir()
                 if path.name == '.lock' or path.name.endswith('.undo.jsonl')]
        return found + [path.name for path in self.project.rglob('*.publish')]

    def test_build_killed_after_the_vault_step_is_undone_by_the_next_writer(self):
        code = ('import os, sys\nfrom pathlib import Path\nsys.path.insert(0, %r)\nimport maintain_docs\n'
                'maintain_docs.review.review = lambda *arguments: os._exit(9)\n'
                "maintain_docs.build(Path(%r), transaction_id='killed-build')\n" % (str(SCRIPTS), str(self.docs)))
        killed = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True, encoding='utf-8',
                                errors='replace', env=ENVIRONMENT, timeout=300)
        self.assertEqual(killed.returncode, 9, killed.stdout + killed.stderr)
        note = self.docs / '图谱/任务/M1-T1.md'
        self.assertTrue(note.is_file(), '知识库子进程已经写出笔记，构建在这之后被杀')
        self.assertIn('.lock', self.leftovers())
        journal = self.docs / '_run/transactions/killed-build.json'
        self.assertEqual(hc.read_json(journal)['status'], 'publishing')
        with workflow_data.workflow_lock(self.docs) as taken:
            self.assertTrue(taken, '持有者进程已不存在，锁可以接管')
            self.assertEqual(workflow_data.recover_unfinished(self.docs), ['killed-build'])
        self.assertFalse(note.exists())
        self.assertFalse((self.project / 'AGENTS.md').exists())
        self.assertEqual(hc.read_json(journal)['status'], 'failed')
        self.assertEqual(self.leftovers(), [])
        quiet(maintain_docs.build, self.docs)
        self.assertEqual(hc.stale_reasons(self.docs), [])
        self.assertTrue(note.is_file())

    def test_two_builds_at_once_both_finish_with_consistent_output(self):
        # Output goes to files: an undrained pipe would block the lock holder while the other writer waits for it.
        logs = [Path(self.temp.name) / ('parallel-' + name + '.log') for name in ('a', 'b')]
        streams = [log.open('wb') for log in logs]
        writers = [subprocess.Popen([sys.executable, '-B', str(SCRIPTS / 'maintain_docs.py'), str(self.docs), 'build',
                                     '--transaction', 'parallel-' + name], stdout=stream, stderr=subprocess.STDOUT,
                                    env=ENVIRONMENT) for name, stream in zip(('a', 'b'), streams)]
        for writer, stream, log in zip(writers, streams, logs):
            writer.wait(timeout=540)
            stream.close()
            self.assertEqual(writer.returncode, 0, log.read_bytes().decode('utf-8', 'replace'))
        for name in ('a', 'b'):
            self.assertEqual(hc.read_json(self.docs / '_run/transactions' / ('parallel-' + name + '.json'))['status'], 'committed')
        self.assertEqual(hc.stale_reasons(self.docs), [])
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(quiet(subprocess.run, [sys.executable, '-B', str(SCRIPTS.parents[1] / 'obsidian-vault/scripts/build_vault.py')
                                                if not (SCRIPTS / 'build_vault.py').is_file() else str(SCRIPTS / 'build_vault.py'),
                                                str(self.docs), '--check', '--artifacts-only'],
                               capture_output=True, env=ENVIRONMENT, timeout=300).returncode, 0)


if __name__ == '__main__':
    unittest.main()
