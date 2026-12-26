#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.9.12 回归套件：审查提示词的「基线归责与 doc-issue 收口铁律」。
1) 首次代码审查与返工复核的「本轮动作」带同一段规则：只对本任务有效路径和本任务 diff 新增的问题负责；基线已有、不在本任务改动面内的违规
   记为非阻断备注，不得据此判 doc-issue 或 rework；doc-issue 只留给本任务改动面内无法靠契约同步解决的真实矛盾；
2) 实施、续做、查 bug、契约预审、已落地审计与复验不带这段；
3) 带上这段后，审查提示词仍在长度上限内，提示词快照已更新。
"""
import shutil
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import hc, SCRIPTS
import install_project
import test_release_2_3_prompts as prompts

RULE_HEAD = '基线归责与doc-issue收口铁律'
REVIEW_MODES = ('首次代码审查', '返工复核')


def actions_of(state, expression):
    return prompts.section(prompts.compiled(prompts.in_state(prompts.cited(), **state), expression))['本轮动作']


@unittest.skipUnless(shutil.which('node'), 'needs node')
class Release3912BaselineRuleTests(unittest.TestCase):
    def test_both_code_review_modes_carry_the_same_rule(self):
        rules = {}
        for mode, state, expression, _ in prompts.MODES:
            if mode not in REVIEW_MODES:
                continue
            body = actions_of(state, expression)
            with self.subTest(mode=mode):
                self.assertIn(RULE_HEAD, body)
                at = body.index(RULE_HEAD)
                rules[mode] = body[at:body.index('才允许判doc-issue。', at) + len('才允许判doc-issue。')]
        self.assertEqual(len(rules), 2)
        self.assertEqual(rules['首次代码审查'], rules['返工复核'])
        rule = rules['首次代码审查']
        for token in ('本任务有效路径', '本任务diff新增的问题', 'diff --name-only', 'git show', '不在本任务允许修改的路径内', '#[cfg(test)]测试辅助代码',
                      '严禁据此判doc-issue或rework阻断本任务合并', '基线遗留非阻断备注', '批次收口统一处理', '即判pass放行',
                      'begin/sync/verify', '真实需求或红线矛盾'):
            self.assertIn(token, rule)

    def test_the_other_modes_do_not_carry_it(self):
        for mode, state, expression, _ in prompts.MODES:
            if mode in REVIEW_MODES:
                continue
            with self.subTest(mode=mode, status=state.get('status')):
                self.assertNotIn(RULE_HEAD, actions_of(state, expression))

    def test_the_review_prompt_stays_under_its_ceiling_with_the_rule(self):
        for mode, state, expression, _ in prompts.MODES:
            if mode not in REVIEW_MODES:
                continue
            text = prompts.compiled(prompts.in_state(prompts.cited(), **state), expression)
            with self.subTest(mode=mode):
                self.assertIn(RULE_HEAD, text)
                self.assertLessEqual(len(text), prompts.LIMITS['review'])


class Release3912VersionTests(unittest.TestCase):
    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_9_12.py', install_project.TESTS)
        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        self.assertIn('version: "3.11.3"', (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig'))
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('### 3.9.12（2026-12-12）', zh_hist)
        for token in ('基线遗留非阻断备注', 'doc-issue', 'baselineRule'):
            self.assertIn(token, zh_hist)
        self.assertIn('version = "3.11.3"', (skill_root / 'native/bridge/Cargo.toml').read_text(encoding='utf-8'))
        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            self.assertIn('version: "3.11.3"', (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig'))
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('### 3.9.12 (2026-12-12)', en_hist)
            for token in ('baseline leftover', 'doc-issue', 'baselineRule'):
                self.assertIn(token, en_hist)
        for vault in (repo_root / 'obsidian-vault/SKILL.md', repo_root / '_install/claude/obsidian-vault/SKILL.md'):
            if vault.is_file():
                self.assertIn('version: "3.11.3"', vault.read_text(encoding='utf-8-sig'))
        snapshot = skill_root / 'tests/prompt_snapshot.txt'
        self.assertIn(RULE_HEAD, snapshot.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
