"""Knowledge-vault initialization, relationship and artifact regressions."""
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

BASE = Path(__file__).resolve().parents[1]
SCRIPTS = BASE if BASE.name == '_run' else BASE / 'scripts'
SCRIPT = SCRIPTS / 'build_vault.py'
SCAN = SCRIPTS / 'scan_repo.py'

class VaultIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='vault-integrity-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.doc = self.root / 'custom' / 'knowledge'
        self.sections = self.doc / 'source'
        self.sections.mkdir(parents=True)
        (self.sections / '06-架构.md').write_text('# 06 架构\n| 模块 | 职责 | 依赖 |\n|---|---|---|\n| M1 | Orders | — |\n', encoding='utf-8')
        (self.sections / '13-边界.md').write_text('# 13 边界\n| 编号 | 场景 | 触发条件 | 期望行为 | 模块 |\n|---|---|---|---|---|\n| E-01 | Invalid | Empty | Reject | M1 |\n', encoding='utf-8')
        (self.sections / '19-任务.md').write_text('# 19 任务\n| 任务 | 标题 | 模块 | 依赖 | 输入 | 产出 | 验收标准 | 预估 |\n|---|---|---|---|---|---|---|---|\n| M1-T1 | Validate | M1 | — | text | src/main.py | Reject E-01 | 1d |\n', encoding='utf-8')
        (self.doc / '_run').mkdir()
        if BASE.name == '_run':
            manifest = json.loads((BASE / 'tool-version.json').read_text(encoding='utf-8'))
            for name in manifest['files']:
                if '/' not in name and name.endswith(('.py', '.js', '.json', '.css')):
                    shutil.copyfile(BASE / name, self.doc / '_run' / name)
        (self.doc / '_run/code_map.json').write_text(json.dumps({'M1': ['- `src/old.py:1` — Initial']}), encoding='utf-8')

    def run_build(self, *flags):
        return subprocess.run([sys.executable, str(SCRIPT), str(self.doc), '--root', str(self.root), *flags], capture_output=True, text=True, encoding='utf-8', env=dict(__import__('os').environ, PYTHONIOENCODING='utf-8'))

    def test_first_build_validates_sources_then_artifacts(self):
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.doc / '_MOC.md').is_file())
        self.assertIn('source_version:', (self.doc / '图谱/任务/M1-T1.md').read_text(encoding='utf-8'))

    def test_root_guidance_names_the_index_and_no_longer_asks_to_read_it_before_any_work(self):
        self.assertEqual(self.run_build().returncode, 0)
        for name in ('AGENTS.md', 'CLAUDE.md'):
            text = (self.root / name).read_text(encoding='utf-8')
            block = text[text.index('<!-- vault:begin -->'):text.index('<!-- vault:end -->')]
            self.assertIn('/_MOC.md', block)
            self.assertNotIn('动手写任何代码之前', block)

    def test_task_notes_carry_no_runtime_state_and_drop_the_fields_older_tools_wrote(self):
        self.assertEqual(self.run_build().returncode, 0)
        note = self.doc / '图谱/任务/M1-T1.md'
        text = note.read_text(encoding='utf-8')
        self.assertNotRegex(text, r'(?m)^(status|runtime_source):')
        # 3.1.0 之前的工具在笔记头部写运行时状态，状态变化时追加一段历史：字段在重建时去掉，历史区块原样留着。
        old = text.replace('type: task', 'runtime_source: _run/runtime-state.json#tasks.M1-T1\ntype: task\nstatus: review', 1)
        old += '\n<!-- status_history:begin -->\nPrevious local status: todo\n<!-- status_history:end -->\n'
        note.write_text(old, encoding='utf-8')
        self.assertEqual(self.run_build().returncode, 0)
        rebuilt = note.read_text(encoding='utf-8')
        self.assertNotRegex(rebuilt, r'(?m)^(status|runtime_source):')
        self.assertIn('Previous local status: todo', rebuilt)
        self.assertEqual(self.run_build().returncode, 0)
        self.assertEqual(note.read_text(encoding='utf-8'), rebuilt)

    def test_initial_artifacts_pass_without_claiming_backfill(self):
        self.assertEqual(self.run_build().returncode, 0)
        checked = self.run_build('--check', '--artifacts-only')
        self.assertEqual(checked.returncode, 0, checked.stdout)
        self.assertNotEqual(self.run_build('--check').returncode, 0)

    def test_check_rejects_unversioned_generated_body_changes(self):
        self.assertEqual(self.run_build().returncode, 0)
        p = self.doc / '图谱/任务/M1-T1.md'
        p.write_text(p.read_text(encoding='utf-8').replace('Reject [[E-01]]', 'Accept everything'), encoding='utf-8')
        result = self.run_build('--check', '--artifacts-only')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('VERSION_MISMATCH', result.stdout)
        rebuilt = self.run_build()
        self.assertEqual(rebuilt.returncode, 0, rebuilt.stdout)
        self.assertNotIn('Accept everything', p.read_text(encoding='utf-8'))

    def test_check_reports_missing_notes_without_creating_them(self):
        result = self.run_build('--check')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('NOT_GENERATED', result.stdout)
        self.assertFalse((self.doc / '图谱').exists())

    def test_invalid_edge_owner_prevents_generation(self):
        p = self.sections / '13-边界.md'
        p.write_text(p.read_text(encoding='utf-8').replace('| M1 |', '| M99 |'), encoding='utf-8')
        result = self.run_build()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('M99', result.stdout)
        self.assertFalse((self.doc / '图谱').exists())

    def test_rebuild_preserves_all_protected_blocks_and_history(self):
        self.assertEqual(self.run_build().returncode, 0)
        p = self.doc / '图谱/任务/M1-T1.md'
        text = p.read_text(encoding='utf-8')
        text = text.replace('type: task', 'type: task\nhistory:\n  - reviewed: 2026-11-10', 1)
        text = re.sub(r'<!-- code:begin -->.*?<!-- code:end -->', '<!-- code:begin -->\n\n  exact code  \n\n<!-- code:end -->', text, flags=re.S)
        text = re.sub(r'<!-- verification:begin -->.*?<!-- verification:end -->', '<!-- verification:begin -->\n  test proof  \n<!-- verification:end -->', text, flags=re.S)
        text += '\n<!-- history:begin -->\n first record\n<!-- history:end -->\n'
        p.write_text(text, encoding='utf-8')
        before = re.findall(r'<!-- (\w+):begin -->(.*?)<!-- \1:end -->', text, flags=re.S)
        self.assertEqual(self.run_build().returncode, 0)
        after = p.read_text(encoding='utf-8')
        for name, body in before:
            self.assertIn('<!-- ' + name + ':begin -->' + body + '<!-- ' + name + ':end -->', after)
        self.assertIn('history:\n  - reviewed: 2026-11-10', after)

    def test_moc_uses_backfilled_module_code_not_initial_seed(self):
        self.assertEqual(self.run_build('--mode', 'brownfield').returncode, 0)
        p = self.doc / '图谱/模块/M1.md'
        p.write_text(p.read_text(encoding='utf-8').replace('src/old.py:1', 'src/current.py:20'), encoding='utf-8')
        self.assertEqual(self.run_build('--mode', 'brownfield').returncode, 0)
        text = (self.doc / '_MOC.md').read_text(encoding='utf-8')
        self.assertIn('src/current.py:20', text)
        self.assertNotIn('src/old.py:1', text)

    def test_selected_build_preserves_other_task_crlf_bytes_and_mtime(self):
        source = self.sections / '19-任务.md'
        source.write_text(source.read_text(encoding='utf-8') + '| M1-T2 | Other | M1 | — | text | src/other.py | Reject E-01 | 1d |\n', encoding='utf-8')
        self.assertEqual(self.run_build().returncode, 0)
        other = self.doc / '图谱/任务/M1-T2.md'
        text = other.read_text(encoding='utf-8').replace('<!-- notes:begin -->', '<!-- notes:begin -->\nPreserve manual notes')
        other.write_bytes(text.replace('\n', '\r\n').encode('utf-8'))
        before = (other.read_bytes(), other.stat().st_mtime_ns)
        result = self.run_build('--tasks', 'M1-T1')
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual((other.read_bytes(), other.stat().st_mtime_ns), before)

    def test_check_distinguishes_stale_source_from_unfilled(self):
        self.assertEqual(self.run_build().returncode, 0)
        p = self.sections / '06-架构.md'
        p.write_text(p.read_text(encoding='utf-8').replace('Orders', 'Order validation'), encoding='utf-8')
        result = self.run_build('--check')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('VERSION_MISMATCH', result.stdout)
        self.assertIn('NOT_BACKFILLED', result.stdout)

    def test_repair_tasks_share_note_index_and_protected_block_owner(self):
        folder = BASE if BASE.name == '_run' else BASE.parent / 'unattended-run/scripts'
        sys.path.insert(0, str(folder))
        import build_docs
        record = self.doc / '_run/batches/batch-1-round-1.md'
        record.parent.mkdir(parents=True)
        record.write_text("""---
 schemaVersion: 2
 id: batch-1-round-1
 round: 1
 batch: 1
 tasks: M1-T1
 date: 2026-11-10
 verdict: open
 tests: pass
 required_checks: ["unit"]
 pr: uncreated
 note: protocol fixture only
 ---

```task
stable-key: repair-empty-input
title: Repair empty input
module: M1
source-tasks: M1-T1
depends-on: M1-T1
input: Reproduction
output: src/fix.py
acceptance: Return empty result for E-01
edges: E-01
paths: src/fix.py
estimate: 0.5d
severity: S2
jev: none
capabilities: types
stage: integration
rule-ids: none
```
""".replace('\n ', '\n'), encoding='utf-8')
        records = build_docs.import_batch_records(self.doc)
        repair = next(iter(records.values()))['repairTasks'][0]
        result = self.run_build()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        note = self.doc / '图谱/任务' / (repair['id'] + '.md')
        self.assertTrue(note.is_file())
        self.assertIn('task_count: 2', (self.doc / '图谱/模块/M1.md').read_text(encoding='utf-8'))
        moc = (self.doc / '_MOC.md').read_text(encoding='utf-8')
        self.assertIn('[[%s]]' % repair['id'], moc)
        self.assertIn('## 批次修复任务', moc)
        body = note.read_text(encoding='utf-8')
        self.assertIn('stable_key: repair-empty-input', body)
        self.assertIn('source_batch: 1', body)
        self.assertIn('severity: S2', body)
        self.assertIn('<!-- verification:begin -->', body)
        body = body.replace('<!-- verification:begin -->', '<!-- verification:begin -->\nExact verification proof')
        body += '\n<!-- history:begin -->\nFirst repair record\n<!-- history:end -->\n'
        note.write_text(body, encoding='utf-8')
        result = self.run_build('--tasks', repair['id'])
        self.assertEqual(result.returncode, 0, result.stdout)
        updated = note.read_text(encoding='utf-8')
        self.assertIn('Exact verification proof', updated)
        self.assertIn('First repair record', updated)
        self.assertEqual(self.run_build('--check', '--artifacts-only').returncode, 0)

    def test_repeat_scan_rejects_existing_mapping_and_preserves_bytes(self):
        (self.root / 'src').mkdir()
        (self.root / 'src/main.py').write_text('print(1)\n', encoding='utf-8')
        before = {str(p.relative_to(self.doc)): p.read_bytes() for p in self.doc.rglob('*') if p.is_file()}
        result = subprocess.run([sys.executable, str(SCAN), str(self.root), '--out', str(self.doc)], capture_output=True, text=True, encoding='utf-8', env=dict(__import__('os').environ, PYTHONIOENCODING='utf-8'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ALREADY_INITIALIZED', result.stdout)
        self.assertEqual(before, {str(p.relative_to(self.doc)): p.read_bytes() for p in self.doc.rglob('*') if p.is_file()})

class IncrementalVaultTests(unittest.TestCase):
    """存量库加任务、回填里的双方括号、失去源的笔记：三种增量情况各走一遍真实入口。"""

    def setUp(self):
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        self.subprocess, self.sys = subprocess, sys
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'legacy'
        self.doc = self.root / 'docs/legacy-开发文档'
        for name in ('02-设计', '03-质量', '04-执行'):
            (self.doc / name).mkdir(parents=True)
        (self.doc / '02-设计/06-系统架构与模块划分.md').write_text(
            '# 系统架构与模块划分' + '\n' + '\n' + '| 模块 | 职责 | 依赖 |' + '\n' + '|---|---|---|' + '\n' + '| M1 | 订单查询 | — |' + '\n', encoding='utf-8')
        (self.doc / '03-质量/13-边界问题与异常处理.md').write_text(
            '# 边界问题与异常处理' + '\n' + '\n' + '| 编号 | 场景 | 触发 | 期望 | 模块 |' + '\n' + '|---|---|---|---|---|' + '\n'
            + '| E-01 | 订单不存在 | 查询未知 ID | 返回 404 | M1 |' + '\n', encoding='utf-8')
        self.script = SCRIPT
        if BASE.name == '_run':
            # 已安装布局下脚本用被测文档根自己的 _run 运行模块，夹具要带上同一套。
            (self.doc / '_run').mkdir()
            manifest = json.loads((BASE / 'tool-version.json').read_text(encoding='utf-8'))
            for name in manifest['files']:
                if '/' not in name and name.endswith(('.py', '.js', '.json', '.css')):
                    shutil.copyfile(BASE / name, self.doc / '_run' / name)

    def task_table(self, task_id):
        (self.doc / '04-执行/19-模块任务拆分.md').write_text(
            '# 模块任务拆分' + '\n' + '\n' + '| 任务 | 标题 | 模块 | 前置 | 输入 | 产出 | 验收 | 工期 |' + '\n' + '|---|---|---|---|---|---|---|---|' + '\n'
            + '| ' + task_id + ' | 新增导出接口 | M1 | — | 10 节 | `src/export.py` | 1) 导出成功；2) 空结果返回空文件 | 1d |' + '\n', encoding='utf-8')

    def run_vault(self, *arguments):
        import json
        result = self.subprocess.run([self.sys.executable, '-B', str(self.script), str(self.doc), *arguments],
                                     capture_output=True, text=True, encoding='utf-8')
        lines = [json.loads(line) for line in result.stdout.splitlines() if line.strip().startswith('{')]
        return result.returncode, lines

    def test_existing_repository_vault_stays_brownfield_after_first_task(self):
        import json
        code, lines = self.run_vault('--root', str(self.root))
        self.assertEqual((code, lines[-1]['mode']), (0, 'brownfield'))
        self.assertEqual(json.loads((self.doc / '_run/vault-config.json').read_text(encoding='utf-8'))['mode'], 'brownfield')
        self.task_table('M1-T1')
        code, lines = self.run_vault()
        self.assertEqual((code, lines[-1]['status'], lines[-1]['mode']), (0, 'pass', 'brownfield'))
        code, lines = self.run_vault('--mode', 'greenfield')
        self.assertEqual((code, lines[0]['missing']), (1, 'task acceptance owner'))

    def test_double_brackets_in_backfill_and_code_are_not_links(self):
        self.run_vault('--root', str(self.root))
        self.task_table('M1-T1')
        self.assertEqual(self.run_vault()[0], 0)
        note = self.doc / '图谱/任务/M1-T1.md'
        text = note.read_text(encoding='utf-8')
        start = text.index('<!-- verification:begin -->') + len('<!-- verification:begin -->')
        end = text.index('<!-- verification:end -->')
        note.write_text(text[:start] + '\n' + '- `if [[ -f out.csv ]]; then wc -l out.csv; fi` 输出 12 行' + '\n' + '- 矩阵 [[1, 0], [0, 1]]' + '\n' + text[end:], encoding='utf-8')
        code, lines = self.run_vault()
        self.assertEqual((code, lines[-1]['status']), (0, 'pass'))
        self.assertEqual(self.run_vault('--check', '--artifacts-only')[0], 0)

    def test_note_of_removed_task_is_reported_then_archived_unchanged(self):
        self.run_vault('--root', str(self.root))
        self.task_table('M1-T1')
        self.run_vault()
        old = self.doc / '图谱/任务/M1-T1.md'
        text = old.read_text(encoding='utf-8')
        marker = '<!-- notes:begin -->'
        old.write_text(text.replace(marker, marker + '\n' + '手写的实施沉淀' + '\n', 1), encoding='utf-8')
        kept = old.read_bytes()
        self.task_table('M1-T2')
        code, lines = self.run_vault()
        self.assertEqual((code, lines[-1]['orphans']), (0, ['M1-T1']))
        self.assertTrue(old.is_file())
        code, lines = self.run_vault('--archive-orphans')
        self.assertEqual((code, lines[-1]['archived']), (0, ['图谱/任务/M1-T1.md']))
        self.assertFalse(old.exists())
        self.assertEqual((self.doc / '图谱/归档/任务/M1-T1.md').read_bytes(), kept)
        code, lines = self.run_vault()
        self.assertEqual((code, lines[-1]['orphans']), (0, []))

    def test_section_nodes_and_task_neighbourhood_links_from_contracts(self):
        self.run_vault('--root', str(self.root))
        (self.doc / '02-设计/10-接口约定.md').write_text('# 接口约定\n\n## 创建\n\n创建订单。\n\n## 查询\n\n查询订单。\n', encoding='utf-8')
        (self.doc / '04-执行/19-模块任务拆分.md').write_text(
            '# 模块任务拆分\n\n| 任务 | 标题 | 模块 | 前置 | 输入 | 产出 | 验收 | 工期 |\n|---|---|---|---|---|---|---|---|\n'
            '| M1-T1 | 创建订单 | M1 | — | 创建接口 | src/shared.py | 1) 返回 201（E-01） 2) 校验输入 | 1d |\n'
            '| M1-T2 | 查询订单 | M1 | M1-T1 | 订单数据 | src/shared.py | 1) 返回 200（E-01） 2) 权限检查 | 1d |\n',
            encoding='utf-8')
        (self.doc / '_run/presentation.json').write_text(json.dumps({
            'schemaVersion': 2, 'project': 'legacy',
            'handoff': {
                'repo': 'owner/repo', 'docsPath': 'docs/legacy-开发文档', 'mainBranch': 'main', 'branchPrefix': 'task/',
                'taskPaths': {'M1-T1': ['src/shared.py'], 'M1-T2': ['src/shared.py']},
                'architecture': {'shared': {'errors': 'e', 'env': 'v', 'types': 't', 'naming': 'n'}, 'backend': 'b'},
                'wiring': {'backendRoutes': ['src/routes.py']}
            }
        }, ensure_ascii=False), encoding='utf-8')
        (self.doc / '_run/task-contracts.json').write_text(json.dumps({
            'schemaVersion': 2,
            'tasks': {
                'M1-T1': {'sectionRefs': [{'section': 10, 'block': '创建'}], 'provides': ['order-id'], 'requires': [], 'ruleIds': [], 'capabilities': ['backend'], 'stage': 'primitive', 'integrationTask': 'M1-T2'},
                'M1-T2': {'sectionRefs': [{'section': 10, 'block': '查询'}], 'provides': [], 'requires': [{'task': 'M1-T1', 'capability': 'order-id'}], 'ruleIds': [], 'capabilities': ['backend'], 'stage': 'integration'}
            }
        }, ensure_ascii=False), encoding='utf-8')
        code, lines = self.run_vault()
        self.assertEqual((code, lines[-1]['status']), (0, 'pass'), lines)
        sec_create = self.doc / '图谱/小节/S10-创建.md'
        sec_query = self.doc / '图谱/小节/S10-查询.md'
        self.assertTrue(sec_create.is_file() and sec_query.is_file())
        self.assertIn('[[M1-T1]]', sec_create.read_text(encoding='utf-8'))
        t1_text = (self.doc / '图谱/任务/M1-T1.md').read_text(encoding='utf-8')
        t2_text = (self.doc / '图谱/任务/M1-T2.md').read_text(encoding='utf-8')
        self.assertIn('## 引用的小节与邻域', t1_text)
        self.assertIn('[[S10-创建]]', t1_text)
        self.assertIn('供给 order-id → [[M1-T2]]', t1_text)
        self.assertIn('同改文件：[[M1-T2]]', t1_text)
        self.assertIn('需求 order-id ← [[M1-T1]]', t2_text)
        self.assertIn('[[S10-创建]]', (self.doc / '_MOC.md').read_text(encoding='utf-8'))
        # 取消引用后，小节节点成为孤儿并可归档。
        (self.doc / '_run/task-contracts.json').write_text(json.dumps({
            'schemaVersion': 2,
            'tasks': {
                'M1-T1': {'sectionRefs': [{'section': 10, 'block': '创建'}], 'provides': ['order-id'], 'requires': [], 'ruleIds': [], 'capabilities': ['backend'], 'stage': 'primitive', 'integrationTask': 'M1-T2'},
                'M1-T2': {'sectionRefs': [], 'provides': [], 'requires': [{'task': 'M1-T1', 'capability': 'order-id'}], 'ruleIds': [], 'capabilities': ['backend'], 'stage': 'integration'}
            }
        }, ensure_ascii=False), encoding='utf-8')
        code, lines = self.run_vault()
        self.assertEqual((code, lines[-1]['orphans']), (0, ['S10-查询']))
        code, lines = self.run_vault('--archive-orphans')
        self.assertEqual((code, lines[-1]['archived']), (0, ['图谱/小节/S10-查询.md']))
        self.assertTrue((self.doc / '图谱/归档/小节/S10-查询.md').is_file())

    def test_style_ledger_nodes_and_component_orphan_archival(self):
        self.run_vault('--root', str(self.root))
        (self.doc / '04-执行/19-模块任务拆分.md').write_text(
            '# 模块任务拆分\n\n| 任务 | 标题 | 模块 | 前置 | 输入 | 产出 | 验收 | 工期 |\n|---|---|---|---|---|---|---|---|\n'
            '| M1-T1 | 样式基座 | M1 | — | UI 规范 | `src/tokens.css` | 1) 落库 2) 校验通过 | 1d |\n'
            '| M1-T2 | 复用组件页面 | M1 | M1-T1 | Button | `src/page.tsx` | 1) 渲染正常 2) 报错处理 | 1d |\n',
            encoding='utf-8')
        (self.doc / '_run/style-ledger.json').write_text(json.dumps({
            'schemaVersion': 2,
            'foundationTask': 'M1-T1',
            'tokens': [{'name': '--accent', 'value': '#3a4e7a', 'category': 'color', 'source': 'src/tokens.css'}],
            'components': [{'name': 'Button', 'path': 'src/Button.tsx', 'states': ['default', 'disabled'], 'owner': 'M1-T1', 'usedBy': ['M1-T2']}],
            'forbidden': ['禁止硬编码颜色'],
            'waivers': [{'rule': 'color', 'value': '#ffffff', 'page': 'dash', 'reason': '卡片白底'}]
        }, ensure_ascii=False), encoding='utf-8')
        code, lines = self.run_vault('--artifacts-only')
        self.assertEqual((code, lines[-1]['status']), (0, 'pass'), lines)
        tok = self.doc / '图谱/样式/design-tokens.md'
        btn = self.doc / '图谱/组件/Button.md'
        self.assertTrue(tok.is_file() and btn.is_file())
        self.assertIn('[[M1-T1]]', tok.read_text(encoding='utf-8'))
        self.assertIn('[[M1-T2]]', btn.read_text(encoding='utf-8'))
        t1 = (self.doc / '图谱/任务/M1-T1.md').read_text(encoding='utf-8')
        self.assertIn('## 样式与组件', t1)
        self.assertIn('[[Button]]', t1)
        self.assertIn('[[design-tokens]]', (self.doc / '_MOC.md').read_text(encoding='utf-8'))
        (self.doc / '_run/style-ledger.json').write_text(json.dumps({
            'schemaVersion': 2, 'foundationTask': 'M1-T1',
            'tokens': [{'name': '--accent', 'value': '#3a4e7a', 'category': 'color', 'source': 'src/tokens.css'}],
            'components': []
        }, ensure_ascii=False), encoding='utf-8')
        code, lines = self.run_vault('--artifacts-only')
        self.assertEqual((code, lines[-1]['orphans']), (0, ['Button']))

    def test_p2_12_scan_repo_nested_build_and_code_graph_neighbourhood(self):
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        import scan_repo
        (self.root / 'build').mkdir()
        (self.root / 'build/bundle.js').write_text("export const x = 1;\n", encoding='utf-8')
        (self.root / 'bin').mkdir()
        (self.root / 'bin/cli.js').write_text("export const b = 1;\n", encoding='utf-8')
        (self.root / 'src/build').mkdir(parents=True)
        (self.root / 'src/build/manifest.ts').write_text("export const TAG = '1';\n", encoding='utf-8')
        (self.root / 'src/bin').mkdir(parents=True)
        (self.root / 'src/bin/entry.ts').write_text("import { TAG } from '../build/manifest';\n", encoding='utf-8')
        files = scan_repo.walk_code(str(self.root), str(self.root))
        self.assertIn('src/build/manifest.ts', files)
        self.assertIn('src/bin/entry.ts', files)
        self.assertNotIn('build/bundle.js', files)
        self.assertNotIn('bin/cli.js', files)
        graph = scan_repo.build_file_graph(str(self.root))
        self.assertIn('src/build/manifest.ts', graph['files']['src/bin/entry.ts']['imports'])
        self.assertIn('src/bin/entry.ts', graph['files']['src/build/manifest.ts']['importedBy'])
        nb = scan_repo.code_neighbourhood(graph, ['src/bin/entry.ts'])
        self.assertEqual(nb['imports'], ['src/build/manifest.ts'])
        self.run_vault('--root', str(self.root))
        self.task_table('M1-T1')
        (self.doc / '_run/presentation.json').write_text(json.dumps({
            'schemaVersion': 2, 'project': 'legacy',
            'handoff': {
                'repo': 'owner/repo', 'docsPath': 'docs/legacy-开发文档', 'mainBranch': 'main', 'branchPrefix': 'task/',
                'taskPaths': {'M1-T1': ['src/bin/entry.ts']},
                'architecture': {'shared': {'errors': 'e', 'env': 'v', 'types': 't', 'naming': 'n'}, 'backend': 'b'},
                'wiring': {'backendRoutes': ['src/bin/entry.ts']}
            }
        }, ensure_ascii=False), encoding='utf-8')
        (self.doc / '_run/code_graph.json').write_text(json.dumps(graph, ensure_ascii=False), encoding='utf-8')
        (self.doc / '_run/task-contracts.json').write_text(json.dumps({
            'schemaVersion': 2,
            'tasks': {'M1-T1': {'sectionRefs': [], 'provides': [], 'requires': [], 'ruleIds': [],
                                'capabilities': ['backend'], 'stage': 'integration'}}
        }, ensure_ascii=False), encoding='utf-8')
        code, lines = self.run_vault('--artifacts-only')
        self.assertEqual((code, lines[-1]['status']), (0, 'pass'), lines)
        self.assertIn('代码邻域（导入）：`src/build/manifest.ts`', (self.doc / '图谱/任务/M1-T1.md').read_text(encoding='utf-8'))

    def test_modules_and_tasks_above_99_are_indexed(self):
        self.run_vault('--root', str(self.root))
        (self.doc / '02-设计/06-系统架构与模块划分.md').write_text(
            '# 系统架构与模块划分\n\n| ID | 职责 | 依赖 |\n|---|---|---|\n| M100 | 三位模块 | — |\n', encoding='utf-8')
        (self.doc / '03-质量/13-边界问题与异常处理.md').write_text(
            '# 边界\n\n| ID | 场景 | 触发 | 期望 | 模块 |\n|---|---|---|---|---|\n| E-01 | 越界 | 超时 | 报错 | M100 |\n', encoding='utf-8')
        (self.doc / '04-执行/19-模块任务拆分.md').write_text(
            '# 任务\n\n| 任务 | 标题 | 模块 | 前置 | 输入 | 产出 | 验收 | 工期 |\n|---|---|---|---|---|---|---|---|\n'
            '| M100-T1 | 高位模块处理 | M100 | — | 文档 | src/m100.py | 1) 完成（E-01） 2) 校验通过 | 1d |\n', encoding='utf-8')
        code, lines = self.run_vault('--artifacts-only')
        self.assertEqual((code, lines[-1]['status']), (0, 'pass'), lines)
        self.assertTrue((self.doc / '图谱/模块/M100.md').is_file())
        self.assertTrue((self.doc / '图谱/任务/M100-T1.md').is_file())


if __name__ == '__main__':
    unittest.main()