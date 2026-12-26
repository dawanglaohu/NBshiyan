"""Versioned maintenance: explicit migration, review history, runtime projections and ownership."""
import argparse
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
if (SCRIPTS / 'scripts').is_dir():
    SCRIPTS /= 'scripts'
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import handoff_contract as hc
import build_docs
import maintain_docs as maintenance
import review
import workflow_data
import workflow_state
from test_maintenance import fixture, runtime_fixture, update_definitions


def git(base, *args):
    return subprocess.run(['git', '-C', str(base), '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args],
                          check=True, capture_output=True, text=True, encoding='utf-8')


class RevalidationAndDriftTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='skill-1-2-')
        self.base = Path(self.temp.name) / 'proj'
        self.base.mkdir()
        self.doc = fixture(self.base)
        self.addCleanup(self.temp.cleanup)
        update_definitions(self.doc, {f'M1-T{i}': {'sectionRefs': [{'section': 1, 'block': '概述与目标'}]} for i in range(1, 4)})

    def run_build(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return maintenance.build(self.doc)

    def state(self):
        return maintenance.state(self.doc)[1]

    def verify_task(self, task='M1-T1', patch_id=None):
        item = {'scope': 'task-contract', 'tasks': {task: {'contractHash': self.state()['contracts'][task]['hash'],
                'verdict': 'pass', 'evidence': ['Fixture contract clauses, inputs and test phases checked (19节 M1-T1).']}}}
        path = self.doc / '_run/real-evidence.json'
        hc.write_json(path, item)
        with contextlib.redirect_stdout(io.StringIO()):
            return maintenance.verify(self.doc, argparse.Namespace(task=task, evidence=str(path), patch=patch_id))

    def land(self, *ids):
        runtime_fixture(self.doc, {task: 'done' for task in ids})
        self.run_build()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(build_docs.mark_landed(str(self.doc), list(ids)), 0)

    def begin(self, revision='P1', task='M1-T1'):
        with contextlib.redirect_stdout(io.StringIO()):
            maintenance.begin(self.doc, argparse.Namespace(task=task, patch=revision, pr='42', reason='修正已确认条款'))

    def sync(self, revision='P1'):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = maintenance.sync(self.doc, argparse.Namespace(patch=revision))
        return code, out.getvalue()

    def section_file(self, number):
        return hc.source_file(self.doc, number)[0]

    def payload(self):
        text = (self.doc / 'docs-data.js').read_text(encoding='utf-8')
        return json.loads(text[len('window.DOCS = '):].strip().rstrip(';'))

    def tool(self, *args):
        return subprocess.run([sys.executable, '-B', str(self.doc / '_run/maintain_docs.py'), str(self.doc), *args],
                              capture_output=True, text=True, encoding='utf-8', timeout=120)

    def status_json(self, *args):
        result = self.tool('status', *args)
        self.assertIn(result.returncode, (0, 1), result.stdout + result.stderr)
        return result.returncode, json.loads(result.stdout), result.stderr

    def test_sync_records_patch_history_with_changed_fields_and_reports_landed_tasks(self):
        self.run_build(); self.verify_task('M1-T1'); self.verify_task('M1-T2'); self.land('M1-T1', 'M1-T2')
        self.begin('P1')
        source = self.section_file(19)
        # 标题属于展示字段，改它不动契约；这里改 M1-T1 自己的验收文字。
        rows = source.read_text(encoding='utf-8').split('\n')
        rows = [row.replace('2) 非空输入原样返回', '2) 非空输入逐字节原样返回') if row.startswith('| M1-T1 |') else row for row in rows]
        source.write_text('\n'.join(rows), encoding='utf-8')
        code, out = self.sync('P1')
        self.assertEqual(code, 0, out)
        needs = hc.read_json(self.doc / '_run/revalidation.json')
        self.assertEqual(sorted(needs), ['M1-T1'])
        self.assertEqual(needs['M1-T1']['patches'][0]['changedFields'], ['task'])
        self.assertEqual(needs['M1-T1']['previousStatus'], 'done')
        self.begin('P2', 'M1-T2')
        shared = self.section_file(1)
        shared.write_text(shared.read_text(encoding='utf-8') + '\n补充已声明共享约束。\n', encoding='utf-8')
        code, out = self.sync('P2')
        self.assertEqual(code, 0, out)
        needs = hc.read_json(self.doc / '_run/revalidation.json')
        self.assertEqual(sorted(needs), ['M1-T1', 'M1-T2'])
        self.assertEqual([entry['patch'] for entry in needs['M1-T1']['patches']], ['P1', 'P2'])
        self.assertIn('sections:' + shared.relative_to(self.doc).as_posix() + '#概述与目标', needs['M1-T2']['patches'][-1]['changedFields'])
        self.assertIn('"needsReview": ["M1-T1", "M1-T2"]', (self.doc / '_run/maintenance.js').read_text(encoding='utf-8'))

    def test_confirm_revalidation_clears_only_current_pass_and_preserves_history(self):
        self.run_build(); self.land('M1-T1', 'M1-T2'); self.begin()
        shared = self.section_file(1)
        shared.write_text(shared.read_text(encoding='utf-8') + '\n追加约束。\n', encoding='utf-8')
        self.sync()
        self.verify_task('M1-T1', 'P1')
        self.assertEqual(set(hc.read_json(self.doc / '_run/revalidation.json')), {'M1-T1', 'M1-T2'})
        # This is a unit fixture for the authoritative code-review record, not live code/GitHub acceptance.
        runtime = runtime_fixture(self.doc, {'M1-T1': 'done', 'M1-T2': 'done'}, main_reviews=['M1-T1'])
        evidence = {'recordId': 'code-pass-1', 'taskId': 'M1-T1', 'contractHash': self.state()['contracts']['M1-T1']['hash'],
                    'head': runtime['tasks']['M1-T1']['reviewHead'], 'githubHead': runtime['tasks']['M1-T1']['githubHead'],
                    'mergeCommit': runtime['tasks']['M1-T1']['mergeCommit'], 'round': 1, 'verdict': 'pass', 'reworkItems': [], 'evidence': ['fixture code verification, tests/test_fixture.py:1 exit 0']}
        hc.write_json(self.doc / '_run/code-reviews.json', {'schemaVersion': 2, 'records': [evidence]})
        runtime_fixture(self.doc, {'M1-T1': 'done', 'M1-T2': 'done'}, main_reviews=['M1-T1'])
        with contextlib.redirect_stdout(io.StringIO()):
            maintenance.confirm_revalidation(self.doc, argparse.Namespace(task='M1-T1', record='code-pass-1', transaction='revalidation-1'))
        self.assertEqual(set(hc.read_json(self.doc / '_run/revalidation.json')), {'M1-T2'})
        history = hc.read_json(self.doc / '_run/revalidation-history.json')['records']
        self.assertEqual(history[0]['codeReviewId'], 'code-pass-1')
        self.assertEqual(history[0]['revisions'][0]['patch'], 'P1')

    def test_recheck_state_does_not_revoke_verified_dependency_landing(self):
        source = self.section_file(19)
        source.write_text(source.read_text(encoding='utf-8').replace('| M1-T2 | 校验第2组字符串长度 | M1 | 无 |', '| M1-T2 | 校验第2组字符串长度 | M1 | M1-T1 |'), encoding='utf-8')
        presentation = hc.read_json(self.doc / '_run/presentation.json')
        presentation['handoff']['wrapupGate'] = False
        hc.write_json(self.doc / '_run/presentation.json', presentation)
        self.run_build(); runtime_fixture(self.doc, {'M1-T1': 'done', 'M1-T2': 'todo'}); self.run_build(); self.begin()
        shared = self.section_file(1)
        shared.write_text(shared.read_text(encoding='utf-8') + '\n追加约束。\n', encoding='utf-8')
        self.sync()
        payload = self.payload()
        maintenance_marker = json.loads((self.doc / '_run/maintenance.js').read_text(encoding='utf-8').split('=', 1)[1].strip().rstrip(';'))
        script = "const fs=require('fs'),vm=require('vm');let x=JSON.parse(fs.readFileSync(0,'utf8')),c={D:x.payload,DT:x.payload.data,PR:x.payload.pres,window:{MAINTENANCE:x.maintenance},localStorage:{getItem:()=>null},esc:String};vm.createContext(c);vm.runInContext(x.core,c);console.log(JSON.stringify({first:c.stOf('M1-T1'),landed:c.isLanded('M1-T1'),waiting:c.waitingOn(c.taskById('M1-T2')),mode:c.modeFor(c.taskById('M1-T1'),'review')}));"
        result = subprocess.run(['node', '-e', script], input=json.dumps({'payload': payload, 'maintenance': maintenance_marker,
            'core': build_docs.prompt_compiler_core(payload['progress'], maintenance_marker)}), text=True, encoding='utf-8', capture_output=True, check=True)
        state = json.loads(result.stdout)
        self.assertEqual(state, {'first': 'recheck', 'landed': True, 'waiting': [], 'mode': '已落地复验'})

    def test_revision_schema_upgrade_requires_explicit_migration(self):
        self.run_build(); self.begin()
        path = self.doc / '_run/patches/P1.json'
        original = hc.read_json(path); original.pop('schemaVersion')
        hc.write_json(path, original)
        with self.assertRaisesRegex(ValueError, 'MIGRATION_REQUIRED'):
            self.sync()
        workflow_data.migrate_project(self.doc, self.base, 'revision-migration')
        converted = hc.read_json(path)
        self.assertEqual(converted['schemaVersion'], 2)
        self.assertEqual({key: value for key, value in converted.items() if key != 'schemaVersion'}, original)
        self.assertEqual(self.sync()[0], 0)

    def test_contract_hash_ignores_compiler_fingerprint(self):
        checked = self.state()
        self.assertNotIn('compiler', checked['contracts']['M1-T1']['context'])
        with patch.object(hc, 'compiler_hash', return_value='another-generator'):
            again = self.state()
            self.assertEqual(again['contracts']['M1-T1']['hash'], checked['contracts']['M1-T1']['hash'])
            self.assertNotEqual(again['sourceVersion'], checked['sourceVersion'])

    def test_compiler_change_keeps_reviews_but_marks_stale(self):
        import install_project
        with contextlib.redirect_stdout(io.StringIO()):
            install_project.install(self.doc, root=self.base)
        self.assertEqual(self.tool('build').returncode, 0)
        self.verify_task()
        self.assertEqual(self.tool('build').returncode, 0)
        _, before, _ = self.status_json()
        self.assertTrue(before['tasks']['M1-T1']['ready'])
        generator = self.doc / '_run/build_docs.py'
        generator.write_text(generator.read_text(encoding='utf-8') + '\n# changed workflow text\n', encoding='utf-8')
        _, changed, _ = self.status_json()
        self.assertIn('生成器版本已变更', changed['stale'])
        self.assertTrue(changed['tasks']['M1-T1']['ready'])
        self.assertTrue(any('tool-version.json 不一致：build_docs.py' in line for line in changed['runtimeDrift']))
        self.assertEqual(self.tool('build').returncode, 0)
        self.assertEqual(self.status_json()[1]['stale'], [])

    def test_build_and_migration_do_not_relabel_unproven_legacy_review_pass(self):
        self.run_build(); self.verify_task()
        path = self.doc / '_run/task-reviews.json'
        records = hc.read_json(path)
        records['M1-T1']['contractHash'] = 'historical-contract-formula'
        hc.write_json(path, records)
        before = path.read_bytes()
        self.run_build()
        self.assertEqual(path.read_bytes(), before)
        workflow_data.migrate_project(self.doc, self.base, 'legacy-review')
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(hc.readiness(self.doc, self.state())['M1-T1']['ready'])

    def test_uncommitted_generator_change_is_reported_until_committed(self):
        import install_project
        with contextlib.redirect_stdout(io.StringIO()):
            install_project.install(self.doc, self.base)
        git(self.base, 'init'); git(self.base, 'symbolic-ref', 'HEAD', 'refs/heads/main')
        self.assertEqual(self.tool('build').returncode, 0)
        self.assertTrue(any('未提交' in line for line in self.status_json()[1]['runtimeDrift']))
        git(self.base, 'add', '-A'); git(self.base, 'commit', '-q', '-m', 'baseline')
        self.assertFalse(any('未提交' in line for line in self.status_json()[1]['runtimeDrift']))
        generator = self.doc / '_run/build_docs.py'
        generator.write_text(generator.read_text(encoding='utf-8') + '\n# changed\n', encoding='utf-8')
        code, state, error = self.status_json()
        self.assertEqual(code, 1)
        self.assertIn('未提交', error)
        git(self.base, 'add', '-A'); git(self.base, 'commit', '-q', '-m', 'record change')
        self.assertFalse(any('未提交' in line for line in self.status_json()[1]['runtimeDrift']))
        self.assertTrue(any('tool-version.json 不一致' in line for line in self.status_json()[1]['runtimeDrift']))

    def test_a_change_of_runtime_state_leaves_every_task_note_as_it_was(self):
        """笔记入库，运行时状态不入库：任务进入审查、落地都不改笔记，所以任何检出里构建之后笔记仍是提交时的样子。"""
        self.run_build()
        folder = self.doc / '图谱/任务'
        notes = {path.name: path.read_bytes() for path in sorted(folder.glob('*.md'))}
        self.assertEqual(sorted(notes), ['M1-T1.md', 'M1-T2.md', 'M1-T3.md'])
        for text in notes.values():
            self.assertNotRegex(text.decode('utf-8'), r'(?m)^(status|runtime_source):')
        for states in ({'M1-T1': 'review'}, {'M1-T1': 'done', 'M1-T2': 'doing'}):
            runtime_fixture(self.doc, states)
            self.run_build()
            self.assertEqual({path.name: path.read_bytes() for path in sorted(folder.glob('*.md'))}, notes, states)
        self.assertEqual(self.payload()['progress']['M1-T1'], 'done')

    def test_merged_projection_writes_lf_and_ignores_forged_progress_file(self):
        self.run_build(); self.land('M1-T1')
        note = (self.doc / '图谱/任务/M1-T1.md').read_bytes()
        self.assertNotIn(b'\r\n', note)
        self.assertNotRegex(note.decode('utf-8'), r'(?m)^(status|runtime_source):')
        self.assertEqual(self.payload()['progress']['M1-T1'], 'done')
        (self.doc / '_run/progress.js').write_text('window.PROGRESS = {"M1-T3":"done"};\n', encoding='utf-8')
        self.assertNotIn('M1-T3', build_docs.progress_state(str(self.doc)))
        self.land('M1-T2')
        self.assertEqual(build_docs.progress_state(str(self.doc)), {'M1-T1': 'done', 'M1-T2': 'done'})

    def test_no_text_write_without_explicit_newline(self):
        source = (SCRIPTS / 'build_docs.py').read_text(encoding='utf-8-sig')
        import re
        for match in re.finditer(r'open\(([^)]*)\)', source):
            arguments = match.group(1)
            if '"w"' in arguments or "'w'" in arguments:
                self.assertIn('newline', arguments)

    def test_workspace_reports_bound_owner_and_blocks_cleanup_without_clearance(self):
        git(self.base, 'init')
        runtime_fixture(self.doc, {'M1-T1': 'done', 'M1-T2': 'doing'})
        import workflow_state
        bindings = workflow_state.stored_bindings(self.doc)
        paths = [self.base.parent / 'regression-m1-t1', self.base.parent / 'regression-m1-t2']
        for task, path in zip(('M1-T1', 'M1-T2'), paths):
            path.mkdir()
            bindings['tasks'][task]['worktree'] = '../' + path.name
            bindings['tasks'][task]['planning'] = '../.codex-plans/' + path.name
        workflow_state.write_bindings(self.doc, bindings)
        # Changed ownership must be reverified before cleanup; no guessed directory produces deletion text.
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(maintenance.workspace(self.doc, None), 1)
        report = json.loads(output.getvalue())
        self.assertEqual(report['runtimeStatus'], 'stale')
        self.assertEqual({owner['owner'] for owner in report['owners']}, {'M1-T1', 'M1-T2'})
        self.assertTrue(all(owner['cleanup'] == 'blocked' for owner in report['owners']))
        self.assertNotIn('rm -rf', output.getvalue())
        self.assertTrue(all(path.exists() for path in paths))

    def test_install_renders_handoff_manual_idempotently_and_survives_vault_rebuild(self):
        import install_project
        self.run_build()
        (self.base / 'AGENTS.md').write_text('# Project\n\nUser authored instructions.\n', encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):
            install_project.install(self.doc, self.base)
        first = {name: (self.base / name).read_bytes() for name in ('AGENTS.md', 'CLAUDE.md')}
        for value in first.values():
            text = value.decode('utf-8')
            self.assertIn('<!-- handoff:begin -->', text)
            self.assertNotIn('<docs>', text)
            self.assertNotIn('<repo>', text)
            # 区块是指针：指向已安装的完整手册，自己不带手册正文。
            self.assertIn('_run/handoff-manual.md', text)
            self.assertNotIn('refresh-runtime', text)
        self.assertIn('refresh-runtime', (self.doc / '_run/handoff-manual.md').read_text(encoding='utf-8'))
        with contextlib.redirect_stdout(io.StringIO()):
            install_project.install(self.doc, self.base)
        self.assertEqual(first, {name: (self.base / name).read_bytes() for name in first})
        self.assertEqual(self.tool('build').returncode, 0)
        after = (self.base / 'AGENTS.md').read_text(encoding='utf-8')
        self.assertIn('<!-- vault:begin -->', after)
        self.assertIn('<!-- handoff:begin -->', after)
        self.assertIn('User authored instructions.', after)


if __name__ == '__main__':
    unittest.main()
