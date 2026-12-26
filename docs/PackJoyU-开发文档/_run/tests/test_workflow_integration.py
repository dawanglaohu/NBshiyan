"""Real local Git and installed CLI integration; no remote writes or model calls."""
import argparse
import contextlib
import io
import json
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
if (SCRIPTS / 'scripts').is_dir():
    SCRIPTS /= 'scripts'
sys.path.insert(0, str(SCRIPTS))
import handoff_contract as hc
import install_project
import maintain_docs
from test_maintenance import legacy_fixture


def snapshot(root):
    return {path.relative_to(root).as_posix(): (path.is_dir(), None if path.is_dir() else path.read_bytes(), path.stat().st_mtime_ns)
            for path in root.rglob('*')}


class WorkflowIntegrationTests(unittest.TestCase):
    def run_cli(self, *arguments, allowed=(0,)):
        result = subprocess.run([sys.executable, '-B', *map(str, arguments)], capture_output=True, text=True,
                                encoding='utf-8', timeout=120, env=dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONDONTWRITEBYTECODE='1'))
        self.assertIn(result.returncode, allowed, result.stdout + '\n' + result.stderr)
        return result

    def test_standard_and_custom_installed_workflow(self):
        for custom in (False, True):
            with self.subTest(layout='custom' if custom else 'standard'), tempfile.TemporaryDirectory(prefix='workflow-e2e-') as temp:
                project = Path(temp)
                docs = legacy_fixture(project)
                if custom:
                    target = project / 'design-space/specification'
                    target.parent.mkdir()
                    shutil.move(str(docs), str(target))
                    docs = target
                    hc.write_json(docs / '_run/project-config.json', {'schemaVersion': 2, 'projectRoot': str(project), 'docsRoot': str(docs)})
                with contextlib.redirect_stdout(io.StringIO()):
                    install_project.install(docs, project)
                roots = hc.read_json(docs / '_run/project-config.json')
                self.assertEqual(roots, {'schemaVersion': 2, 'docsRelative': docs.relative_to(project).as_posix()})
                resolved = install_project.resolve_roots(docs)
                self.assertEqual((resolved['docsRoot'], resolved['projectRoot']), (str(docs.resolve()), str(project.resolve())))
                installed = docs / '_run'
                for name in ('workflow_data.py', 'workflow_state.py', 'prompt_engine.js', 'skill_registry.py', 'scan_repo.py'):
                    self.assertTrue((installed / name).is_file())
                migration = project / 'migration-input.json'
                hc.write_json(migration, {'tasks': {f'M1-T{index}': {'capabilities': ['types'], 'ruleIds': [], 'stage': 'integration'} for index in range(1, 4)},
                    'entryDeclarations': {'routes': [], 'pages': []},
                    'handoff': {'capabilities': ['types'], 'mainBranch': 'main', 'branchPrefix': 'task/',
                                'wrapupGate': True, 'vibehub': {'enabled': False}, 'calibration': {'enabled': False}, 'ruleRegistry': []}})
                self.run_cli(installed / 'maintain_docs.py', docs, 'migrate', '--root', project, '--transaction', 'explicit-migration', '--input', migration)
                self.assertEqual(hc.read_json(installed / 'task-contracts.json')['schemaVersion'], 2)
                self.run_cli(installed / 'build_vault.py', docs, '--check-source')
                self.run_cli(installed / 'maintain_docs.py', docs, 'build', '--mode', 'draft', '--transaction', 'first-build')
                self.assertEqual(hc.read_json(installed / 'build-manifest.json')['deliveryMode'], 'draft')
                self.assertTrue((docs / '图谱/任务/M1-T1.md').is_file())
                note = docs / '图谱/任务/M1-T1.md'
                version = hashlib.sha256(note.read_bytes()).hexdigest()
                self.run_cli(installed / 'read_context.py', note, '--version', version, '--blocks', 'code', 'notes', 'verification')
                self.run_cli(installed / 'read_context.py', note, '--version', '0' * 64, '--blocks', 'code', allowed=(1,))
                before = snapshot(docs)
                self.run_cli(installed / 'maintain_docs.py', docs, 'status', '--task', 'M1-T1', allowed=(0, 1))
                self.assertEqual(snapshot(docs), before)
                for command in (["git", "init", str(project)],
                                ["git", "-C", str(project), "symbolic-ref", "HEAD", "refs/heads/main"],
                                ["git", "-C", str(project), "remote", "add", "origin", "https://github.com/fixture/workflow.git"],
                                ["git", "-C", str(project), "add", "--all"],
                                ["git", "-C", str(project), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-m", "initial fixture"]):
                    subprocess.run(command, capture_output=True, check=True)
                contracts = maintain_docs.state(docs)[1]['contracts']
                self.run_cli(installed / 'maintain_docs.py', docs, 'prepare-task', '--task', 'M1-T1', '--transaction', 'prepare-one', '--worktree', 'task-worktree')
                self.assertFalse((installed / 'task-bindings').exists())     # the main checkout gets no tracked binding file
                self.assertEqual(hc.read_json(installed / 'task-local.json')['prepared']['M1-T1']['branch'], 'task/M1-T1')
                runtime = hc.read_json(installed / 'runtime-state.json')
                self.assertTrue(runtime['tasks']['M1-T1']['dispatchable'])
                self.run_cli(installed / 'maintain_docs.py', docs, 'execution-check', '--task', 'M1-T1', '--action', 'dispatch')
                self.run_cli(installed / 'maintain_docs.py', docs, 'build', '--mode', 'formal', '--transaction', 'ready-build')
                dispatch = hc.read_json(installed / 'dispatch.json')
                task = dispatch['tasks']['M1-T1']
                self.assertEqual(task['contractHash'], contracts['M1-T1']['hash'])
                self.assertEqual(len([line for line in task['implementation'].splitlines() if line.startswith('## ')]), 5)
                # Work only in the prepared task checkout; commit identity/backfill before capturing a head.
                main_docs = docs
                worktree = project / 'task-worktree'
                docs = worktree / main_docs.relative_to(project)
                installed = docs / '_run'
                self.assertEqual(install_project.resolve_roots(docs)['projectRoot'], str(worktree.resolve()))
                self.assertNotIn('head', hc.read_json(installed / 'task-bindings/M1-T1.json'))
                implementation = worktree / 'src/task-1.ts'
                implementation.parent.mkdir(exist_ok=True)
                implementation.write_text('module.exports.echo = value => value;\n', encoding='utf-8')
                note_path = docs / '图谱/任务/M1-T1.md'
                note_text = note_path.read_text(encoding='utf-8')
                import re
                for block, value in {'code': '- `src/task-1.ts:1` — echo implementation', 'notes': 'Return the supplied string unchanged.',
                                     'verification': 'Node assertions cover empty and nonempty strings; exit 0.'}.items():
                    note_text = re.sub(r'<!-- ' + block + r':begin -->.*?<!-- ' + block + r':end -->',
                                      '<!-- ' + block + ':begin -->\n' + value + '\n<!-- ' + block + ':end -->', note_text, flags=re.S)
                note_path.write_text(note_text, encoding='utf-8')
                hc.write_json(installed / 'task-intents.json', {'schemaVersion': 2, 'tasks': {'M1-T1': 'review'}})
                self.run_cli(installed / 'maintain_docs.py', docs, 'refresh-runtime', '--transaction', 'implementation-ready')
                self.run_cli(installed / 'maintain_docs.py', docs, 'export-evidence', '--task', 'M1-T1')
                path = installed / 'M1-T1.evidence-template.json'
                evidence = hc.read_json(path)
                evidence['tasks']['M1-T1'].update(verdict='pass', evidence=['Fixture source clauses, paths and test phases checked (19节 M1-T1).'])
                hc.write_json(path, evidence)
                original = path.read_bytes()
                self.run_cli(installed / 'maintain_docs.py', docs, 'verify', '--task', 'M1-T1', '--evidence', path)
                for command in (["git", "-C", str(worktree), "add", "--all"],
                                ["git", "-C", str(worktree), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-m", "implement echo with identity and backfill"]):
                    subprocess.run(command, capture_output=True, check=True)
                head = subprocess.run(['git', '-C', str(worktree), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
                judgment_log = installed / 'judgments.jsonl'
                judgment_log.write_text(json.dumps({'fixture': True, 'purpose': 'ignored append-only control log after commit; no model invoked'}) + '\n', encoding='utf-8')
                self.assertEqual(subprocess.run(['git', '-C', str(worktree), 'status', '--porcelain'], capture_output=True, text=True, check=True).stdout.strip(), '')
                probe = subprocess.run(['node', '-e', "const a=require('node:assert/strict'),m=require(process.argv[1]);a.equal(m.echo(''),'');a.equal(m.echo('abc'),'abc');", str(implementation)],
                                       cwd=str(worktree), capture_output=True, text=True)
                self.assertEqual(probe.returncode, 0, probe.stderr)
                self.run_cli(installed / 'maintain_docs.py', docs, 'capture-head', '--task', 'M1-T1', '--transaction', 'tested-head')
                self.run_cli(installed / 'maintain_docs.py', docs, 'execution-check', '--task', 'M1-T1', '--action', 'submit')
                review_input = installed / 'control-inputs/review.json'
                hc.write_json(review_input, {'recordId': 'local-review-1', 'taskId': 'M1-T1', 'contractHash': contracts['M1-T1']['hash'],
                    'head': head, 'round': 1, 'verdict': 'pass', 'reworkItems': [], 'evidence': ['Node assertions passed at committed head ' + head + ', exit 0']})
                self.run_cli(installed / 'maintain_docs.py', docs, 'record-review', '--input', review_input, '--transaction', 'record-local-review')
                self.run_cli(installed / 'maintain_docs.py', docs, 'refresh-runtime', '--transaction', 'review-recorded')
                self.assertEqual(hc.read_json(installed / 'runtime-state.json')['tasks']['M1-T1']['reviewRound'], 1)
                self.assertEqual(hc.read_json(installed / 'task-heads.json')['tasks']['M1-T1']['head'], head)
                self.assertNotIn('head', hc.read_json(installed / 'task-bindings/M1-T1.json'))
                actual_head = subprocess.run(['git', '-C', str(worktree), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
                status = subprocess.run(['git', '-C', str(worktree), 'status', '--porcelain'], capture_output=True, text=True, check=True).stdout.strip()
                self.assertEqual(actual_head, head)
                self.assertEqual(status, '')
                before = snapshot(docs)
                self.run_cli(installed / 'maintain_docs.py', docs, 'status', '--task', 'M1-T1', allowed=(0, 1))
                self.assertEqual(snapshot(docs), before)
                self.assertEqual(path.read_bytes(), original)
                archive_result = self.run_cli(installed / 'maintain_docs.py', docs, 'archive-control', '--task', 'M1-T1',
                                             '--destination', main_docs, '--transaction', 'task-control-final')
                archive = json.loads(archive_result.stdout)
                self.assertTrue(Path(archive['archive']).is_file())
                import base64
                archived = hc.read_json(Path(archive['archive']))
                self.assertEqual(base64.b64decode(archived['files']['_run/judgments.jsonl']['base64']), judgment_log.read_bytes())
                self.assertEqual(base64.b64decode(archived['files']['_run/control-inputs/review.json']['base64']), review_input.read_bytes())
                self.run_cli(main_docs / '_run/maintain_docs.py', main_docs, 'refresh-runtime', '--archive', archive['archive'], '--transaction', 'restore-task-control')
                self.assertEqual(hc.read_json(main_docs / '_run/runtime-state.json')['tasks']['M1-T1']['head'], head)
                self.assertEqual(hc.read_json(main_docs / '_run/runtime-state.json')['tasks']['M1-T1']['status'], 'review')
                self.assertEqual(subprocess.run(['git', '-C', str(worktree), 'status', '--porcelain'], capture_output=True, text=True, check=True).stdout.strip(), '')
                versions = hc.read_json(installed / 'tool-version.json')
                for name, expected in versions['files'].items():
                    self.assertEqual(hc.hashlib.sha256((installed / name).read_bytes().replace(b'\r\n', b'\n')).hexdigest(), expected)


if __name__ == '__main__':
    unittest.main()
