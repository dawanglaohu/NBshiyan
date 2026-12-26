#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.9.14 回归套件：任务工作树不再重写入库的 AGENTS.md / CLAUDE.md；桥接托管的审查不自行合并。
1) 链接工作树且分支为 `task/*` 时，`build` 跳过已入库的 AGENTS.md 与 CLAUDE.md 的生成块，不再因主干任务数变化造成
   `WORKTREE_DIRTY` 和 head 漂移；主检出、批次收口工作树（`wrapup/*`）和未入库的入口文件照旧生成；
2) 桥接托管派发的审查提示词（首次代码审查、返工复核）改写合并句：审查员只执行 record-review，严禁自行执行
   `gh pr merge` / `gh stack merge`，不再让它去 `next --after review` 取合并步骤；控制台复制的提示词（非托管）保持原样；
3) 托管版提示词仍在长度上限内，其余模式的提示词与托管与否无关。
"""
import json
import re
import shutil
import subprocess
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import hc, SCRIPTS
import test_release_2_3_prompts as prompts
import test_release_3_2 as fixtures
from test_workflow_prompts import ENGINE
import bridge
import install_project
import maintain_docs
import workflow_data

NAMES = ('AGENTS.md', 'CLAUDE.md')
REVIEW_MODES = ('首次代码审查', '返工复核')
HOSTED_RULE = '严禁自行执行 gh pr merge、gh stack merge'
OLD_MERGE_SENTENCE = '结论为pass且已授权合并时，执行'


def compile_text(data, expression, hosted):
    code = ("const fs=require('fs'),vm=require('vm');const i=JSON.parse(fs.readFileSync(0,'utf8'));"
            "const c={D:i.payload,DT:i.payload.data,PR:i.payload.pres,EXTRA:i.extra,window:{},localStorage:{getItem:()=>null,setItem:()=>{}},esc:String};"
            "vm.createContext(c);vm.runInContext(fs.readFileSync(i.engine,'utf8'),c);console.log(JSON.stringify(vm.runInContext(i.expression,c)));")
    request = {'payload': data, 'engine': str(ENGINE), 'expression': expression}
    if hosted:
        request['extra'] = {'hosted': True}
    result = subprocess.run(['node', '-e', code], input=json.dumps(request, ensure_ascii=False), text=True, encoding='utf-8', capture_output=True)
    if result.returncode:
        raise AssertionError(result.stderr)
    out = json.loads(result.stdout)
    if out['status'] != 'ready':
        raise AssertionError(json.dumps(out['diagnostics'], ensure_ascii=False))
    return out['text']


@unittest.skipUnless(shutil.which('node'), 'needs node')
class Release3914HostedReviewPromptTests(unittest.TestCase):
    def test_the_hosted_review_prompt_forbids_merging_and_drops_the_merge_instruction(self):
        for mode, state, expression, _ in prompts.MODES:
            if mode not in REVIEW_MODES:
                continue
            data = prompts.in_state(prompts.cited(), **state)
            with self.subTest(mode=mode):
                hosted = prompts.section(compile_text(data, expression, True))['本轮动作']
                self.assertIn(HOSTED_RULE, hosted)
                self.assertIn('record-review', hosted)
                self.assertIn('桥接', hosted)
                self.assertNotIn(OLD_MERGE_SENTENCE, hosted)
                self.assertNotIn('按打印的步骤做合并检查、合并', hosted)
                # The `next --after review` command is named once, inside the prohibition, never as a step to run.
                self.assertEqual(hosted.count('--after review'), 1, hosted)
                self.assertRegex(hosted, r'也不要执行 node [^\n]*next --task M1-T1 --after review 里的合并')

    def test_the_console_copy_keeps_the_manual_merge_instruction(self):
        for mode, state, expression, _ in prompts.MODES:
            if mode not in REVIEW_MODES:
                continue
            data = prompts.in_state(prompts.cited(), **state)
            with self.subTest(mode=mode):
                manual = prompts.section(compile_text(data, expression, False))['本轮动作']
                self.assertIn(OLD_MERGE_SENTENCE, manual)
                self.assertIn('--after review', manual)
                self.assertNotIn(HOSTED_RULE, manual)

    def test_other_modes_do_not_depend_on_who_runs_them(self):
        for mode, state, expression, _ in prompts.MODES:
            if mode in REVIEW_MODES:
                continue
            data = prompts.in_state(prompts.cited(), **state)
            with self.subTest(mode=mode, status=state.get('status')):
                self.assertEqual(compile_text(data, expression, True), compile_text(data, expression, False))

    def test_the_hosted_prompt_stays_under_its_ceiling(self):
        for mode, state, expression, _ in prompts.MODES:
            if mode in REVIEW_MODES:
                with self.subTest(mode=mode):
                    self.assertLessEqual(len(compile_text(prompts.in_state(prompts.cited(), **state), expression, True)), prompts.LIMITS['review'])


class Release3914EntryFileAndBridgeTests(unittest.TestCase):
    setUp = fixtures.AssembledEvidenceTests.setUp

    def stale(self, tree):
        """Commit an entry-file block with an old task count, as a branch cut before the base branch grew."""
        for name in NAMES:
            path = tree / name
            text = path.read_bytes().decode('utf-8')
            old = re.sub(r'(规模：\d+ 个模块 · )\d+( 个任务)', r'\g<1>1\g<2>', text)
            self.assertNotEqual(old, text, name + ' has no scale line')
            path.write_bytes(old.encode('utf-8'))
        fixtures.run_git(tree, 'add', *NAMES)
        fixtures.run_git(tree, 'commit', '-m', 'entry files with a stale task count')
        return {name: (tree / name).read_bytes() for name in NAMES}

    def dirty_entries(self, tree):
        return sorted(Path(p).name for p in workflow_data.uncommitted_paths(tree) if Path(p).name in NAMES)

    def test_a_task_worktree_keeps_the_tracked_entry_files_it_was_cut_with(self):
        committed = self.stale(self.worktree)
        fixtures.quiet(maintain_docs.build, self.task_docs)
        self.assertEqual({name: (self.worktree / name).read_bytes() for name in NAMES}, committed)
        self.assertEqual(self.dirty_entries(self.worktree), [])

    def test_the_main_checkout_still_regenerates_them(self):
        committed = self.stale(self.project)
        fixtures.quiet(maintain_docs.build, self.docs)
        self.assertNotEqual({name: (self.project / name).read_bytes() for name in NAMES}, committed)
        self.assertEqual(self.dirty_entries(self.project), sorted(NAMES))

    def test_a_wrapup_worktree_still_regenerates_them(self):
        wrapup = self.project.parent / 'wrapup-tree'
        fixtures.run_git(self.project, 'worktree', 'add', '-b', 'wrapup/batch-9-round-1', str(wrapup))
        self.addCleanup(subprocess.run, ['git', '-C', str(self.project), 'worktree', 'remove', '--force', str(wrapup)], capture_output=True)
        wrap_docs = wrapup / self.docs.relative_to(self.project)
        fixtures.quiet(install_project.install, wrap_docs, wrapup, worktree_only=True)
        committed = self.stale(wrapup)
        fixtures.quiet(maintain_docs.build, wrap_docs)
        self.assertNotEqual({name: (wrapup / name).read_bytes() for name in NAMES}, committed)
        self.assertEqual(self.dirty_entries(wrapup), sorted(NAMES))

    def test_entry_files_that_are_not_tracked_in_a_task_worktree_are_still_generated(self):
        fixtures.run_git(self.worktree, 'rm', '-q', *NAMES)
        fixtures.run_git(self.worktree, 'commit', '-m', 'drop the entry files')
        self.assertFalse(any((self.worktree / name).exists() for name in NAMES))
        fixtures.quiet(maintain_docs.build, self.task_docs)
        for name in NAMES:
            self.assertIn('<!-- vault:begin -->', (self.worktree / name).read_text(encoding='utf-8'))

    def test_the_bridge_compiles_dispatch_prompts_as_hosted(self):
        calls = []
        original = bridge._eval_prompt_engine

        def spy(payload, maint, snippet, manual_intents=None, extra=None):
            calls.append((snippet, extra))
            return original(payload, maint, snippet, manual_intents, extra=extra)

        bridge._eval_prompt_engine = spy
        self.addCleanup(setattr, bridge, '_eval_prompt_engine', original)
        for role in ('resume', 'review'):
            bridge._kernel_prepare_and_compile(self.docs, 'M1-T1', role)
        compiles = [extra for snippet, extra in calls if 'compileTask(' in snippet]
        self.assertTrue(compiles)
        self.assertTrue(all(extra == {'hosted': True} for extra in compiles), compiles)


class Release3914VersionTests(unittest.TestCase):
    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_9_14.py', install_project.TESTS)
        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        self.assertIn('version: "3.11.3"', (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig'))
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.9.14（2026-12-12）', zh_hist)
        for token in ('AGENTS.md', 'task/*', 'gh pr merge', '桥接托管'):
            self.assertIn(token, zh_hist)
        self.assertIn('version = "3.11.3"', (skill_root / 'native/bridge/Cargo.toml').read_text(encoding='utf-8'))
        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            self.assertIn('version: "3.11.3"', (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig'))
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.9.14 (2026-12-12)', en_hist)
            for token in ('AGENTS.md', 'task/*', 'gh pr merge', 'bridge-hosted'):
                self.assertIn(token, en_hist)
        for vault in (repo_root / 'obsidian-vault/SKILL.md', repo_root / '_install/claude/obsidian-vault/SKILL.md'):
            if vault.is_file():
                self.assertIn('version: "3.11.3"', vault.read_text(encoding='utf-8-sig'))


if __name__ == '__main__':
    unittest.main()
