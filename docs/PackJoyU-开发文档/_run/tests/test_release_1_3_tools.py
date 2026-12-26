"""1.3.x 工具脚本配套的回归：workspace 列出批次收口遗留目录、版本号升到 1.3.1、
脚本与测试不用 Python 3.9+ 才有的写法（项目 _run/tests 在 WSL 用 3.8.10 跑）、
build 子进程超时是 600 秒。"""
import contextlib
from unittest.mock import patch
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

SCRIPTS = Path(__file__).resolve().parents[1]
if (SCRIPTS / 'scripts').is_dir():
    SCRIPTS = SCRIPTS / 'scripts'
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import handoff_contract as hc
import build_docs
import maintain_docs as maintenance
from test_maintenance import fixture, runtime_fixture


def git(base, *args):
    return subprocess.run(['git', '-C', str(base), '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args],
                          check=True, capture_output=True, text=True, encoding='utf-8')


class Release13ToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='skill-1-3-')
        self.base = Path(self.temp.name) / 'proj'
        self.base.mkdir()
        self.doc = fixture(self.base)
        self.addCleanup(self.temp.cleanup)

    def run_build(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return maintenance.build(self.doc)

    # ---- 批次收口遗留目录 ----
    def test_workspace_lists_batch_leftovers(self):
        git(self.base, 'init')
        git(self.base, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        self.run_build()
        parent = self.base.parent
        inactive = parent / 'regression-batch-1'
        planning = parent / '.codex-plans/regression-batch-1'
        inactive.mkdir(); planning.mkdir(parents=True)
        git(self.base, 'add', '-A'); git(self.base, 'commit', '-q', '-m', 'baseline')
        active = parent / 'regression-batch-2'
        git(self.base, 'worktree', 'add', '-b', 'batch/2', str(active), 'HEAD')
        runtime_fixture(self.doc, {'M1-T1': 'done', 'M1-T2': 'review'})
        # 窗口的工作树和 planning 目录与任务的一样，写相对主检出根的路径。
        hc.write_json(self.doc / '_run/window-bindings.json', {'schemaVersion': 2, 'windows': {
            'batch-1': {'tasks': ['M1-T1'], 'worktree': '../regression-batch-1', 'planning': '../.codex-plans/regression-batch-1'},
            'batch-2': {'tasks': ['M1-T2'], 'worktree': '../regression-batch-2'}}})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(maintenance.workspace(self.doc, None), 0)
        report = json.loads(buf.getvalue())
        windows = [entry for entry in report['owners'] if entry['kind'].startswith('window-')]
        self.assertEqual({entry['path'] for entry in windows}, {'../regression-batch-1', '../.codex-plans/regression-batch-1', '../regression-batch-2'})
        active_entry = next(entry for entry in windows if entry['path'] == '../regression-batch-2')
        self.assertEqual(active_entry['status'], 'occupied')
        self.assertTrue(active_entry['registered'])
        self.assertEqual(active_entry['cleanup'], 'blocked')
        self.assertNotIn('rm -rf', buf.getvalue())
        self.assertTrue(inactive.exists() and planning.exists() and active.exists())

    # ---- 版本号 ----
    def test_version_is_1_3_1(self):
        import install_project
        self.assertEqual(hc.VERSION, '3.11.3')
        with contextlib.redirect_stdout(io.StringIO()):
            install_project.install(self.doc, root=self.base)
        self.assertEqual(hc.read_json(self.doc / '_run/tool-version.json')['version'], '3.11.3')

    def test_handoff_manual_does_not_write_local_checkout_path(self):
        import install_project
        rendered = install_project.render_manual('主检出：<主检出>；文档：<docs>', self.base, self.doc)
        self.assertIn('<主检出>', rendered)
        self.assertNotIn(self.base.as_posix(), rendered)

    def test_install_runs_before_presentation_exists(self):
        """S1 提示词的第一条命令就是安装，这时还没有 presentation.json：工具照装，手册等 handoff.repo 写好后再渲染。"""
        import install_project
        project = Path(self.temp.name) / 'fresh'
        project.mkdir()
        docs = project / 'docs/新项目-开发文档'
        with contextlib.redirect_stdout(io.StringIO()) as out:
            install_project.install(docs, root=project)
        self.assertIn('推后', out.getvalue())
        self.assertTrue((docs / '_run/stage.py').is_file())
        self.assertEqual(hc.read_json(docs / '_run/project-config.json'), {'schemaVersion': 2, 'docsRelative': 'docs/新项目-开发文档'})
        self.assertFalse((project / 'AGENTS.md').exists())
        hc.write_json(docs / '_run/presentation.json', {'schemaVersion': 2, 'handoff': {'repo': 'fresh'}})
        with contextlib.redirect_stdout(io.StringIO()):
            install_project.install(docs)
        self.assertIn(install_project.HANDOFF_BEGIN, (project / 'AGENTS.md').read_text(encoding='utf-8'))

    def test_default_skill_roots_include_the_claude_directory(self):
        """文档阶段跑在 Claude Code 里；只把技能装进 ~/.claude/skills 的机器不应在默认配置下缺技能。"""
        import skill_registry
        home = Path(self.temp.name) / 'home'
        for name in {item['name'] for item in skill_registry.load_catalog()}:
            (home / '.claude/skills' / name).mkdir(parents=True)
            (home / '.claude/skills' / name / 'SKILL.md').write_text('name: ' + name, encoding='utf-8')
        from unittest.mock import patch
        with patch.dict(os.environ, {'HOME': str(home), 'USERPROFILE': str(home)}):
            phase = skill_registry.phase_skills('S1', {'capabilities': ['backend']})
        self.assertEqual((phase['status'], phase['diagnostics']), ('pass', []))

    def test_machine_specific_skill_roots_come_from_the_local_file(self):
        import stage
        self.assertEqual(stage.handoff(stage.load_pres(self.doc)).get('skillRoots'), hc.read_json(self.doc / '_run/presentation.json')['handoff'].get('skillRoots'))
        hc.write_json(self.doc / '_run/local-config.json', {'skillRoots': ['~/only-on-this-machine']})
        self.assertEqual(stage.handoff(stage.load_pres(self.doc))['skillRoots'], ['~/only-on-this-machine'])
        self.assertNotIn('only-on-this-machine', (self.doc / '_run/presentation.json').read_text(encoding='utf-8'))
        import workflow_data
        self.assertIn('local-config.json', workflow_data.LOCAL_CONTROL)

    def test_absolute_docs_path_stops_the_build_with_the_migration_command(self):
        presentation = hc.read_json(self.doc / '_run/presentation.json')
        presentation['handoff']['docsPath'] = str(self.doc)
        hc.write_json(self.doc / '_run/presentation.json', presentation)
        result = subprocess.run([sys.executable, '-B', str(SCRIPTS / 'build_docs.py'), str(self.doc)], capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=300)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('DOCS_PATH_ABSOLUTE', result.stdout)
        self.assertTrue(hc.absolute_notation(str(self.doc)))
        self.assertFalse(hc.absolute_notation('docs/spec'))

    def test_unexpected_error_names_its_type_and_place(self):
        """入口原先把 KeyError 报成一个光秃秃的键名、把 OSError 报成系统的一句话，看不出是哪一步。"""
        import maintain_docs
        def failing(root, args):
            return {}['handoff']
        with patch.object(maintain_docs, 'workspace', failing), patch.object(sys, 'argv', ['maintain_docs.py', str(self.doc), 'workspace']), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(maintain_docs.main(), 2)
        line = err.getvalue().strip()
        self.assertRegex(line, r"UNEXPECTED_ERROR: workspace 内部错误 KeyError: 'handoff'（位置 maintain_docs\.py:\d+ main）")
        self.assertEqual(len(line.splitlines()), 1)
        def diagnostic(root, args):
            raise ValueError('SOME_CODE: 可按提示处理的诊断')
        with patch.object(maintain_docs, 'workspace', diagnostic), patch.object(sys, 'argv', ['maintain_docs.py', str(self.doc), 'workspace']), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(maintain_docs.main(), 2)
        self.assertEqual(err.getvalue().strip(), '维护未完成：SOME_CODE: 可按提示处理的诊断')

    # ---- SKILL.md 头部 ----
    def test_skill_frontmatter_is_valid_yaml(self):
        """1.5.0–1.7.1 的英文 SKILL.md 在 description 里写了「in code): call」，YAML 把 ': ' 当键值分隔，
        整段头部解析失败：Claude Code 只剩正文标题当描述，version、argument-hint 与 Stop hook 都读不到。
        装进项目 _run/tests 的副本旁边没有 SKILL.md，跳过。"""
        skill = SCRIPTS.parent / 'SKILL.md'
        if SCRIPTS.name != 'scripts' or not skill.is_file():
            self.skipTest('项目 _run/ 里没有 SKILL.md')
        text = skill.read_text(encoding='utf-8-sig').replace('\r\n', '\n')
        match = re.match(r'---\n(.*?)\n---\n', text, re.S)
        self.assertIsNotNone(match, 'SKILL.md 缺 YAML 头部')
        head = match.group(1)
        for line in head.split('\n'):
            m = re.match(r'\s*([A-Za-z][A-Za-z-]*):\s+(.*)$', line)
            if not m or m.group(2)[:1] in ('"', "'", '|', '>', '[', '{'):
                continue
            self.assertNotIn(': ', m.group(2), m.group(1) + ' 是没加引号的值，不能含「冒号加空格」')
            self.assertNotIn(' #', m.group(2), m.group(1) + ' 是没加引号的值，「空格加 #」会被当成注释')
        try:
            import yaml
        except ImportError:
            return
        meta = yaml.safe_load(head)
        self.assertEqual(meta['name'], 'unattended-run')
        self.assertEqual(meta['version'], hc.VERSION)
        self.assertIsInstance(meta['description'], str)
        self.assertIn('Stop', meta.get('hooks') or {})

    # ---- Stop hook：启动命令与 check_stale.py 的 hook 协议 ----
    def stop_hook(self):
        skill = SCRIPTS.parent / 'SKILL.md'
        if SCRIPTS.name != 'scripts' or not skill.is_file():
            self.skipTest('项目 _run/ 里没有 SKILL.md')
        if not shutil.which('node'):
            self.skipTest('没有 node')
        text = skill.read_text(encoding='utf-8-sig').replace('\r\n', '\n')
        head = re.match(r'---\n(.*?)\n---\n', text, re.S).group(1)
        values = [line.split(':', 1)[1].strip() for line in head.split('\n') if line.lstrip().startswith('command:')]
        self.assertEqual(len(values), 1, 'Stop hook 只登记一条命令')
        self.assertEqual(values[0][:1], '"', 'command 用 YAML 双引号标量，内层只转义双引号')
        command = json.loads(values[0])
        match = re.fullmatch(r'node -e "([^"]+)"', command)
        self.assertIsNotNone(match, command)
        try:
            import yaml
        except ImportError:
            return command, match.group(1)
        self.assertEqual(yaml.safe_load(head)['hooks']['Stop'][0]['hooks'][0]['command'], command)
        return command, match.group(1)

    def hook_sandbox(self):
        """目录名带空格与中文。HOME 与 USERPROFILE 指向沙箱，命令找不到本机真实安装的技能。"""
        base = Path(self.temp.name) / '钩子 hook'
        home, project = base / 'home', base / 'project'
        project.mkdir(parents=True)
        (project / 'marker.txt').write_text('cwd', encoding='utf-8')
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith('CLAUDE_')}
        env.update(HOME=str(home), USERPROFILE=str(home))
        env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + env.get('PATH', '')
        return base, home, project, env

    @staticmethod
    def hook_stub(skill, label, status=0):
        script = skill / 'scripts/check_stale.py'
        script.parent.mkdir(parents=True)
        script.write_text("import os, sys\nprint(%r, os.path.isfile('marker.txt'), sys.argv[1:])\nsys.exit(%d)\n" % (label, status),
                          encoding='utf-8')

    def test_stop_hook_command_has_no_machine_path(self):
        """头部曾写死 C:/Users/admin/.claude/skills/...，换用户或换机器后脚本不存在。命令串会原样交给
        sh、Git Bash 或 PowerShell，所以内层代码不能含这些 shell 在双引号里会改写的字符。"""
        command, code = self.stop_hook()
        self.assertIsNone(re.search(r'[A-Za-z]:[/\\]|/Users/|/home/|/mnt/', command), '命令里不能写绝对路径')
        self.assertEqual([char for char in '$`\\%!' if char in code], [])

    def test_stop_hook_resolves_skill_root_in_precedence_order(self):
        """顺序：客户端给出的 CLAUDE_SKILL_DIR、个人根（CLAUDE_CONFIG_DIR 或 ~/.claude）、项目 .claude、~/.agents。
        脚本以 --hook 启动并继承当前目录。一处都没装时以 1 退出，不能是 2（Stop hook 的 2 表示不许停）。"""
        _, code = self.stop_hook()
        base, home, project, env = self.hook_sandbox()

        def run(cwd=project, **variables):
            result = subprocess.run(['node', '-e', code], cwd=str(cwd), timeout=120, capture_output=True,
                                    text=True, errors='replace',
                                    env=dict(env, **{key: str(value) for key, value in variables.items()}))
            return result.returncode, result.stdout.strip(), result.stderr

        status, out, err = run()
        self.assertEqual((status, out), (1, ''))
        self.assertIn('check_stale.py', err)
        self.hook_stub(home / '.agents/skills/unattended-run', 'agents')
        self.assertEqual(run()[:2], (0, "agents True ['--hook']"))
        self.hook_stub(project / '.claude/skills/unattended-run', 'project')
        self.assertEqual(run()[:2], (0, "project True ['--hook']"))
        elsewhere = base / 'elsewhere'
        elsewhere.mkdir()
        self.assertEqual(run(cwd=elsewhere, CLAUDE_PROJECT_DIR=project)[:2], (0, "project False ['--hook']"))
        self.hook_stub(home / '.claude/skills/unattended-run', 'personal')
        self.assertEqual(run()[:2], (0, "personal True ['--hook']"))
        config = base / 'config'
        self.assertEqual(run(CLAUDE_CONFIG_DIR=config)[:2], (0, "project True ['--hook']"))
        self.hook_stub(config / 'skills/unattended-run', 'config')
        self.assertEqual(run(CLAUDE_CONFIG_DIR=config)[:2], (0, "config True ['--hook']"))
        declared = base / 'declared'
        self.assertEqual(run(CLAUDE_SKILL_DIR=declared)[:2], (0, "personal True ['--hook']"))
        self.hook_stub(declared, 'declared')
        self.assertEqual(run(CLAUDE_SKILL_DIR=declared, CLAUDE_CONFIG_DIR=config)[:2], (0, "declared True ['--hook']"))

    def test_stop_hook_never_exits_two_when_the_script_fails(self):
        _, code = self.stop_hook()
        base, home, project, env = self.hook_sandbox()
        self.hook_stub(home / '.claude/skills/unattended-run', 'broken', status=2)
        result = subprocess.run(['node', '-e', code], cwd=str(project), env=env, timeout=120, capture_output=True,
                                text=True, errors='replace')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('broken', result.stdout)

    def test_stop_hook_command_runs_in_hook_shells(self):
        """整条命令串交给真实 shell 执行：POSIX 用 sh，Windows 用 Git Bash 与 PowerShell。
        命令自己挑解释器：只有 python3 的系统和只有 python 的 Windows 都要能启动。"""
        command, _ = self.stop_hook()
        base, home, project, env = self.hook_sandbox()
        self.hook_stub(home / '.claude/skills/unattended-run', 'personal')
        shells = []
        if os.name == 'posix':
            shells.append(['sh', '-c', command])
        else:
            git = shutil.which('git')
            for root in (Path(git).resolve().parents[1:3] if git else ()):
                if (root / 'bin/bash.exe').is_file():
                    shells.append([str(root / 'bin/bash.exe'), '-c', command])
                    break
            powershell = shutil.which('powershell')
            if powershell:
                shells.append([powershell, '-NoProfile', '-NonInteractive', '-Command', command + '; exit $LASTEXITCODE'])
        if not shells:
            self.skipTest('没有可用的 hook shell')
        for shell in shells:
            result = subprocess.run(shell, cwd=str(project), env=env, timeout=120, capture_output=True,
                                    text=True, errors='replace')
            self.assertEqual((result.returncode, result.stdout.strip()), (0, "personal True ['--hook']"),
                             shell[0] + ': ' + result.stderr)

    def delivered_project(self):
        git(self.base, 'init')
        self.run_build()
        hc.write_json(self.doc / '_run/stage.json', {'schemaVersion': 2, 'next': 'done', 'stages': {
            name: {'done': '2026-01-01T00:00:00+00:00', 'sourceVersion': 'recorded'} for name in ('S1', 'S2', 'S3', 'S4', 'S5', 'S6')}})

    def run_hook(self, event, cwd=None):
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith('CLAUDE_')}
        result = subprocess.run([sys.executable, str(SCRIPTS / 'check_stale.py'), '--hook'], cwd=str(cwd or self.base), env=env,
                                input=json.dumps(event).encode('utf-8'), capture_output=True, timeout=300)
        self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', 'replace'))
        text = result.stdout.decode('ascii').strip()
        return json.loads(text) if text else None

    def test_hook_reports_stale_delivery_to_the_model_as_json(self):
        """Stop hook 的纯文本 stdout 到不了模型，退出码 2 表示不许停：过期提示走 additionalContext，退出码恒为 0。"""
        self.delivered_project()
        section = next((self.doc / '04-执行').glob('19-*.md'))
        section.write_text(section.read_text(encoding='utf-8') + '\n补充说明。\n', encoding='utf-8')
        output = self.run_hook({'cwd': str(self.base), 'stop_hook_active': False})
        self.assertEqual(output['hookSpecificOutput']['hookEventName'], 'Stop')
        self.assertIn('源已变更', output['hookSpecificOutput']['additionalContext'])
        self.assertIn(' build', output['hookSpecificOutput']['additionalContext'])
        self.assertIsNone(self.run_hook({'cwd': str(self.base), 'stop_hook_active': True}))

    def test_hook_only_names_the_stage_while_documents_are_being_written(self):
        git(self.base, 'init')
        hc.write_json(self.doc / '_run/stage.json', {'schemaVersion': 2, 'next': 'S2', 'stages': {
            'S1': {'done': '2026-01-01T00:00:00+00:00', 'sourceVersion': 'recorded'}}})
        output = self.run_hook({'cwd': str(self.base)})
        self.assertNotIn('hookSpecificOutput', output)
        self.assertIn('S2', output['systemMessage'])

    def test_hook_stays_quiet_and_exits_zero_for_a_blocked_root(self):
        (self.doc / '_run/project-config.json').write_text('{not json', encoding='utf-8')
        output = self.run_hook({'cwd': str(self.base)})
        self.assertNotIn('hookSpecificOutput', output)
        self.assertIn('blocked', output['systemMessage'])

    def test_hook_searches_two_levels_below_the_project_and_no_deeper(self):
        """不带参数的 check_stale.py 曾递归整个当前目录：在放着历史夹具的工作区里，每次停下都去检查别人的项目。"""
        solo = Path(self.temp.name) / 'solo'
        deep = solo / 'archive/2026/fixtures/docs/_run/project-config.json'
        deep.parent.mkdir(parents=True)
        deep.write_text('{not json', encoding='utf-8')
        self.assertIsNone(self.run_hook({'cwd': str(solo)}, cwd=solo))
        near = solo / 'docs/spec/_run/project-config.json'
        near.parent.mkdir(parents=True)
        near.write_text('{not json', encoding='utf-8')
        output = self.run_hook({'cwd': str(solo)}, cwd=solo)
        self.assertEqual(output['systemMessage'].count('[文档维护] blocked'), 1)

    def test_english_documents_have_no_untranslated_placeholders(self):
        """英文包里留过 <分支>、<文档根> 这类中文占位符。中文源本来就用中文占位符，不在检查之列；
        history.md 引用历史名称、proxy-user.md 内嵌中文提示词，按原样保留。"""
        skill = SCRIPTS.parent
        if SCRIPTS.name != 'scripts' or not (skill / 'SKILL.md').is_file():
            self.skipTest('项目 _run/ 里没有技能文档')
        body = (skill / 'SKILL.md').read_text(encoding='utf-8-sig')
        if len(re.findall('[一-鿿]', body)) * 20 > len(body):
            self.skipTest('这份是中文源')
        leftovers = []
        for root in (skill, skill.parent / 'obsidian-vault'):
            for path in [root / 'SKILL.md'] + sorted((root / 'references').glob('*.md')):
                if not path.is_file() or path.name in ('history.md', 'proxy-user.md'):
                    continue
                text = path.read_text(encoding='utf-8-sig')
                leftovers += [root.name + '/' + path.name + ': ' + found for found in re.findall('<[^<>\n]*[一-鿿][^<>\n]*>', text)]
        self.assertEqual(leftovers, [])

    # ---- run.js：命令的统一入口 ----
    def launcher(self, *arguments, stdin=None, **environment):
        if not shutil.which('node'):
            self.skipTest('没有 node')
        folder = Path(self.temp.name) / '启动器 dir'
        if not folder.is_dir():
            folder.mkdir()
            shutil.copyfile(SCRIPTS / 'run.js', folder / 'run.js')
            (folder / 'echo.py').write_text(
                "import sys\nprint(sys.executable)\nprint(sys.argv[1:])\nprint(sys.stdin.read().strip())\nsys.exit(int(sys.argv[1]))\n", encoding='utf-8')
        env = {key: value for key, value in os.environ.items() if key != 'UNATTENDED_RUN_PYTHON'}
        env.update(PYTHONIOENCODING='utf-8', **environment)
        result = subprocess.run(['node', str(folder / 'run.js'), *arguments], input=stdin, capture_output=True, text=True,
                                encoding='utf-8', errors='replace', env=env, timeout=120)
        return result.returncode, result.stdout.splitlines(), result.stderr.strip()

    def test_launcher_passes_arguments_input_and_exit_status_through(self):
        """提示词里的命令在只有 python3 的系统和只有 python 的系统上是同一行字；解释器由启动器在本机找。"""
        code, out, _ = self.launcher('echo.py', '7', '带 空格', '--flag=中文', stdin='from stdin')
        self.assertEqual(code, 7)
        self.assertEqual(out[1:], ["['7', '带 空格', '--flag=中文']", 'from stdin'])
        self.assertEqual(self.launcher('echo.py', '0', stdin='')[0], 0)

    def test_launcher_uses_the_pinned_interpreter(self):
        code, out, _ = self.launcher('echo.py', '0', stdin='', UNATTENDED_RUN_PYTHON=sys.executable)
        self.assertEqual((code, os.path.normcase(os.path.realpath(out[0]))), (0, os.path.normcase(os.path.realpath(sys.executable))))
        code, out, error = self.launcher('echo.py', '0', stdin='', UNATTENDED_RUN_PYTHON='no-such-python-here')
        self.assertEqual((code, out), (2, []))
        self.assertIn('UNATTENDED_RUN_PYTHON', error)

    def test_launcher_starts_only_scripts_beside_it(self):
        for argument in ('../echo.py', 'sub/echo.py', 'echo.txt', 'missing.py'):
            code, out, error = self.launcher(argument)
            self.assertEqual((code, out), (2, []), argument)
            self.assertIn('unattended-run:', error)
        self.assertEqual(self.launcher()[0], 2)

    def test_launcher_runs_python_without_writing_compiled_files(self):
        """工具装在项目的 _run/ 里。解释器在那里写 __pycache__ 的话，git 把它列为未跟踪，capture-head 报 WORKTREE_DIRTY。"""
        if not shutil.which('node'):
            self.skipTest('没有 node')
        folder = Path(self.temp.name) / 'bytecode'
        folder.mkdir()
        shutil.copyfile(SCRIPTS / 'run.js', folder / 'run.js')
        (folder / 'helper.py').write_text('VALUE = 1' + chr(10), encoding='utf-8')
        (folder / 'child.py').write_text('import helper' + chr(10), encoding='utf-8')
        (folder / 'main.py').write_text(chr(10).join([
            'import os, subprocess, sys', 'import helper',
            'subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "child.py")], check=True)',
            'print(sys.dont_write_bytecode, os.environ.get("PYTHONDONTWRITEBYTECODE"))']) + chr(10), encoding='utf-8')
        environment = {key: value for key, value in os.environ.items() if key not in ('PYTHONDONTWRITEBYTECODE', 'UNATTENDED_RUN_PYTHON')}
        result = subprocess.run(['node', str(folder / 'run.js'), 'main.py'], capture_output=True, text=True, encoding='utf-8', env=environment, timeout=120)
        self.assertEqual((result.returncode, result.stdout.split()), (0, ['True', '1']), result.stderr)
        self.assertFalse((folder / '__pycache__').exists())

    def test_compiled_files_are_ignored_in_the_project_tools(self):
        import workflow_data
        self.assertIn('__pycache__/', workflow_data.LOCAL_CONTROL)
        changes = workflow_data.control_ignore_changes(self.doc)
        ignore = self.doc / '_run/.gitignore'
        content = changes[ignore].decode('utf-8') if ignore in changes else ignore.read_text(encoding='utf-8')
        self.assertIn('__pycache__/', content.split())

    def test_reinstalling_over_a_drifted_tool_restores_it(self):
        """合并留下冲突标记、或有人改过的工具文件，用同一版本重装就该恢复。安装事务的 ID 原先只由发布内容决定，
        这种重装被当成「同一事务换了内容」拒绝。"""
        import install_project
        target = self.doc / '_run'
        with contextlib.redirect_stdout(io.StringIO()):
            install_project.install(self.doc, self.base)
        tool = target / 'stage.py'
        good = tool.read_bytes()
        for damage in (b'<<<<<<< HEAD' + bytes([10]) + good, good + b'# local edit' + bytes([10])):
            tool.write_bytes(damage)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                install_project.install(self.doc, self.base)
            self.assertEqual(tool.read_bytes(), good)
            self.assertIn('stage.py', out.getvalue())
        backups = sorted(path.read_bytes() for path in (target / 'tool-backups').glob('*/stage.py'))
        self.assertEqual(len([content for content in backups if content != good]), 2)

    def test_launcher_is_installed_with_the_tools(self):
        import install_project
        project = Path(self.temp.name) / 'launcher-install'
        project.mkdir()
        docs = project / 'docs/spec'
        with contextlib.redirect_stdout(io.StringIO()):
            install_project.install(docs, root=project)
        self.assertEqual((docs / '_run/run.js').read_bytes(), (SCRIPTS / 'run.js').read_bytes())
        self.assertIn('run.js', hc.read_json(docs / '_run/tool-version.json')['files'])

    # ---- build 子进程超时 ----
    def test_build_subprocess_timeout_is_600(self):
        """build_vault 在大项目上要 70 到 120 秒；60 秒会让 verify 与 --landed 每次中途回滚
        （项目 renwudiaoduqi 提交 60b269a 已验证），收进技能后重装才不会冲掉。"""
        source = (SCRIPTS / 'maintain_docs.py').read_text(encoding='utf-8-sig')
        import ast
        function = next(node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name == '_build')
        calls = [node for node in ast.walk(function) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'run']
        self.assertTrue(calls)
        self.assertTrue(all(any(item.arg == 'timeout' and isinstance(item.value, ast.Constant) and item.value.value == 600 for item in call.keywords) for call in calls))

    def test_prompt_compile_limit_scales_and_retries_once(self):
        """node 编译曾写死 30 秒：机器一忙，两个任务的夹具也会超时，整次 build 回滚。"""
        from unittest.mock import patch
        self.assertEqual(build_docs.compile_timeout(2), 60.0)
        self.assertEqual(build_docs.compile_timeout(97), 224.0)
        with patch.dict(os.environ, {'UNATTENDED_RUN_COMPILE_TIMEOUT': '5'}):
            self.assertEqual(build_docs.compile_timeout(97), 5.0)
        with patch.dict(os.environ, {'UNATTENDED_RUN_COMPILE_TIMEOUT': 'soon'}):
            with self.assertRaisesRegex(ValueError, 'UNATTENDED_RUN_COMPILE_TIMEOUT'):
                build_docs.compile_timeout(1)
        done = subprocess.CompletedProcess(['node'], 0, stdout='{}', stderr='')
        payload = {'data': {'tasks': [{}] * 40}}
        with patch.object(build_docs.subprocess, 'run', side_effect=[subprocess.TimeoutExpired('node', 110), done]) as run:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertIs(build_docs.compile_prompts(payload, {}), done)
        self.assertEqual([call.kwargs['timeout'] for call in run.call_args_list], [110.0, 220.0])
        self.assertEqual(json.loads(run.call_args_list[1].kwargs['input'])['limits'], {'loadMs': 55000, 'compileMs': 165000})
        self.assertIn('PROMPT_COMPILE_TIMEOUT', out.getvalue())
        slow = subprocess.CompletedProcess(['node'], 1, stdout='', stderr="code: 'ERR_SCRIPT_EXECUTION_TIMEOUT'")
        with patch.object(build_docs.subprocess, 'run', side_effect=[slow, subprocess.TimeoutExpired('node', 220)]):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertIsNone(build_docs.compile_prompts(payload, {}))
        broken = subprocess.CompletedProcess(['node'], 1, stdout='', stderr='SyntaxError')
        with patch.object(build_docs.subprocess, 'run', side_effect=[broken]) as run:
            self.assertIs(build_docs.compile_prompts(payload, {}), broken)
        self.assertEqual(run.call_count, 1)

    # ---- Python 3.8 兼容 ----
    def test_no_python39_only_idioms(self):
        banned = re.compile(r'\.(removesuffix|removeprefix|is_relative_to)\(')
        files = sorted(SCRIPTS.glob('*.py')) + sorted(Path(__file__).resolve().parent.glob('*.py'))
        self.assertTrue(files)
        hits = []
        for path in files:
            for no, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
                if banned.search(line):
                    hits.append(path.name + ':' + str(no) + ': ' + line.strip())
        self.assertEqual(hits, [], '\n'.join(hits))


if __name__ == '__main__':
    unittest.main()
