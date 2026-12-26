#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.9.5 回归套件：
1) 版本契约与中英双语文档/历史记录配对核验（`3.9.5`）；
2) 审查中途在工作树 `begin/sync/verify` 合法修订契约全链与边界加固：
   - 未通过新契约 `verify` 核签（`task-reviews.json` 仍停留在旧契约 `pass`）时，严格拒绝采信工作树新 `contractHash`（防旧契约历史核签冒充）；
   - 通过 `verify` 核签并在新契约下执行 `record-review`（`round=1`）后，`review-handoff` 与 `verify-completion` 一次核验通过，且绝不误触发 `[reply-extract]` 二次写入；
   - 下一轮 `resume` 自动投影新契约编译提示词（携带新 `contractHash`、新增允许路径如 `Cargo.lock` 及新契约返工条目），完成后通过 `impl_verified`（不报 `CONTRACT_HASH_MISMATCH`）；
   - 后续在同一新契约下的复审（`7.review`）严格恢复 `round > 1` 门禁（未写 `round=2` 前报 `CODE_REVIEW_RECORD_MISSING`，写出 `round=2` `pass` 后通过）；
3) 桥接服务启动对账：历史 `CODE_REVIEW_RECORD_MISSING` 审查运行在启动时按新跨契约逻辑自动重判为 `completed (rework)`，点击「▶ 自动推进」直接派发 `resume` 而不重复重审；
4) 前端 `console.js` `.run-log` 日志框增量追加与滚动位置保持：
   - 收到 `run_log` / `pollOpenLogs` 增量日志及同相位 `run_updated` 心跳时原地追加文本节点并更新 `.rsum`，零整卡/整表 `innerHTML` 重建；
   - 用户手动上滑（`scrollHeight - scrollTop - clientHeight > 24`）时，跨连续新日志与全量 `refreshHand()` 重渲染均严格保持原 `scrollTop`（不跳 `0`、不强拉到底）；
   - 用户处于吸底态（`<= 24`）时，新日志与重渲染自动平滑跟底。
"""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import hc, SCRIPTS
from test_release_3_4 import (
    RealGitConsoleFixture,
    _http_req,
    _start_bridge_server,
    _stop_bridge_server,
    _write_cross_platform_cli,
)
from test_release_3_7 import _write_real_exe_shim
from test_release_3_8 import _eval_console_vm
import test_prompt_routing as routing
import bridge
import install_project
import maintain_docs
import workflow_state


def _git_in(repo, *args):
    return subprocess.run(
        ['git', '-C', str(repo), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *args],
        check=True,
        capture_output=True,
        text=True,
        encoding='utf-8',
    ).stdout.strip()


def _fill_task_note_blocks(note_path, head_oid, cited_line):
    txt = note_path.read_text(encoding='utf-8')
    replacements = {
        'code': 'src/core/schema.rs:12 — 核心信封契约实现（commit %s）' % head_oid[:12],
        'notes': '按契约完成信封序列化与十进制校验。',
        'verification': 'CHECKS: cargo test 退出 0 (head=%s)\nCONTEXT:\n%s' % (head_oid[:12], cited_line),
    }
    for blk, body in replacements.items():
        b_tag = '<!-- %s:begin -->' % blk
        e_tag = '<!-- %s:end -->' % blk
        i0 = txt.index(b_tag) + len(b_tag)
        i1 = txt.index(e_tag)
        txt = txt[:i0] + '\n' + body + '\n' + txt[i1:]
    note_path.write_text(txt, encoding='utf-8')


class Release395CrossContractRevisionAndLogScrollTests(RealGitConsoleFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_9_5.py', install_project.TESTS)

        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        zh_skill = (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig')
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('version: "3.11.3"', zh_skill)
        self.assertIn('### 3.9.5（2026-12-08）', zh_hist)
        self.assertIn('dispatchContractHash', zh_hist)
        self.assertIn('appendRunLogChunk', zh_hist)

        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            en_skill = (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig')
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('version: "3.11.3"', en_skill)
            self.assertIn('### 3.9.5 (2026-12-08)', en_hist)
            self.assertIn('dispatchContractHash', en_hist)
            self.assertIn('appendRunLogChunk', en_hist)

        vault_zh = repo_root / 'obsidian-vault/SKILL.md'
        if vault_zh.is_file():
            self.assertIn('version: "3.11.3"', vault_zh.read_text(encoding='utf-8-sig'))
        vault_en = repo_root / '_install/claude/obsidian-vault/SKILL.md'
        if vault_en.is_file():
            self.assertIn('version: "3.11.3"', vault_en.read_text(encoding='utf-8-sig'))

    def _setup_pr_worktree_with_fake_gh(self, tdir):
        """Create M1-T1 bound worktree on PR #101 with a real executable `gh` shim on PATH (works on Windows & gh-less WSL)."""
        (self.doc / '_run/context.md').write_text('# 需求\nv3.9.5 跨契约修订与核验回归测试。\n', encoding='utf-8')
        (self.doc / '_run/decisions.md').write_text('# 决策\n| ID | 结论 |\n|---|---|\n| D1 | 确认 |\n', encoding='utf-8')
        _, st_info = maintain_docs.state(self.doc)
        hc.write_json(
            self.doc / '_run/task-reviews.json',
            {
                tid: {
                    'contractHash': st_info['contracts'][tid]['hash'],
                    'verdict': 'pass',
                    'evidence': ['04-执行/19-模块任务拆分.md:1 契约核对通过'],
                    'scope': 'task-contract',
                    'reviewed': '2026-12-08T00:00:00Z',
                    'compiler': hc.compiler_hash(),
                }
                for tid in sorted(st_info['contracts'])
            },
        )
        self._rebuild_and_commit_main('seed baseline task reviews')
        base_head = self._git('rev-parse', 'HEAD')
        hash_v1 = st_info['contracts']['M1-T1']['hash']

        wt1 = self.base_dir / 'wt-m1-t1'
        self._git('worktree', 'add', '-b', 'task/M1-T1', str(wt1), 'main')
        docs_rel = self.doc.relative_to(self.project)
        wt_docs = wt1 / docs_rel
        install_project.install(wt_docs, root=wt1)
        from workflow_data import refresh_unchanged
        refresh_unchanged(wt1)

        (wt_docs / '_run/task-bindings').mkdir(parents=True, exist_ok=True)
        binding_v1 = {
            'schemaVersion': 2,
            'taskId': 'M1-T1',
            'repository': 'owner/regression',
            'worktree': '../wt-m1-t1',
            'branch': 'task/M1-T1',
            'baseBranch': 'main',
            'baseHead': base_head,
            'contractHash': hash_v1,
            'setupState': 'ready',
            'prState': 'created',
            'pr': 101,
        }
        hc.write_json(wt_docs / '_run/task-bindings/M1-T1.json', binding_v1)
        # Also record planned pointer in main checkout `task-local.json` (just like `prepare_task` does without dirtying main tracked files)
        hc.write_json(
            self.doc / '_run/task-local.json',
            {'schemaVersion': 2, 'prepared': {'M1-T1': dict(binding_v1)}},
        )

        # Write initial implementation commit in `wt1`
        src_dir = wt1 / 'src'
        src_dir.mkdir(parents=True, exist_ok=True)
        (src_dir / 'm1.py').write_text('VALUE = 1\n', encoding='utf-8')
        refs = st_info['contracts']['M1-T1']['context'].get('sectionRefs') or []
        cited_lines = '\n'.join(
            '%s # %s @ %s' % (r['path'], r['block'], str(r['version'])[:8]) for r in refs
        ) or '04-执行/19-模块任务拆分.md:1'
        _fill_task_note_blocks(wt_docs / '图谱/任务/M1-T1.md', base_head, cited_lines)
        _git_in(wt1, 'add', 'src/m1.py', str((wt_docs / '_run/task-bindings/M1-T1.json').relative_to(wt1)), str((wt_docs / '图谱/任务/M1-T1.md').relative_to(wt1)))
        _git_in(wt1, 'commit', '-m', 'feat(M1-T1): initial implementation')
        head_1 = _git_in(wt1, 'rev-parse', 'HEAD')

        bin_dir = tdir / 'bins'
        bin_dir.mkdir(parents=True, exist_ok=True)
        gh_db = tdir / 'gh_db.json'

        def set_pr_remote_head(oid):
            gh_db.write_text(
                json.dumps(
                    {
                        '101': {
                            'number': 101,
                            'state': 'OPEN',
                            'isDraft': False,
                            'mergeable': 'MERGEABLE',
                            'mergeStateStatus': 'CLEAN',
                            'headRefName': 'task/M1-T1',
                            'headRefOid': oid,
                            'baseRefName': 'main',
                            'url': 'https://github.com/owner/regression/pull/101',
                            'mergeCommit': None,
                            'mergeQueueEntry': None,
                        }
                    }
                ),
                encoding='utf-8',
            )

        set_pr_remote_head(head_1)
        _write_real_exe_shim(
            bin_dir,
            'gh',
            """
import json, sys
from pathlib import Path
db = json.loads(Path(%r).read_text(encoding='utf-8'))
args = sys.argv[1:]
if args[:2] == ['api', 'graphql']:
    q = [args[i + 1] for i, a in enumerate(args) if a == '-f' and args[i + 1].startswith('query=')][0]
    res = {}
    for piece in q.split('pullRequest(number:')[1:]:
        num = piece.split(')')[0].strip()
        res[num] = db.get(num)
    if ': pullRequest(' in q:
        print(json.dumps({'data': {'repository': {'p' + k: v for k, v in res.items()}}}))
    else:
        print(json.dumps({'data': {'repository': {'pullRequest': list(res.values())[0] if res else None}}}))
    sys.exit(0)
if args[:1] == ['api']:
    print('HTTP/2.0 200 OK\\nContent-Type: application/json\\n\\n[]')
    sys.exit(0)
sys.exit(1)
""" % str(gh_db),
        )
        return wt1, wt_docs, bin_dir, hash_v1, head_1, cited_lines, set_pr_remote_head

    def test_in_worktree_contract_revision_review_round_one_handoff_resume_and_subsequent_round_gate(self):
        with tempfile.TemporaryDirectory(prefix='ur-v395-chain-') as tmp:
            tdir = Path(tmp).resolve()
            wt1, wt_docs, bin_dir, hash_v1, head_1, cited_lines, set_pr_remote_head = self._setup_pr_worktree_with_fake_gh(tdir)
            old_path = os.environ.get('PATH', '')
            os.environ['PATH'] = str(bin_dir) + os.pathsep + old_path
            try:
                # 1) Capture head_1 in worktree & record Round 1 rework under original contract `hash_v1`
                workflow_state.capture_heads(wt_docs, ['M1-T1'], 'cap-t1-h1')
                hc.write_json(self.doc / '_run/local/manual-intents.json', {'M1-T1': 'review'})
                workflow_state.refresh_runtime(self.doc, 'rt-main-h1')
                with contextlib.redirect_stdout(io.StringIO()):
                    maintain_docs.record_review(
                        wt_docs,
                        argparse.Namespace(
                            input=None,
                            transaction=None,
                            task='M1-T1',
                            verdict='rework',
                            evidence=['src/m1.py:1 缺少 Cargo.lock 支持路径登记且边界未闭合'],
                            rework_item=[
                                '1. 修正数值序列化边界。',
                                '2. 将 Cargo.lock 登记进 M1-T1 supportPaths 并于同一 PR 复审。',
                            ],
                        ),
                    )

                # Developer runs `4.resume`, pushes `head_2` (still under `hash_v1`), and Bridge prepares `5.review`
                (wt1 / 'src/m1.py').write_text('VALUE = 2\n', encoding='utf-8')
                _git_in(wt1, 'add', 'src/m1.py')
                _git_in(wt1, 'commit', '-m', 'fix(M1-T1): address item 1')
                head_2 = _git_in(wt1, 'rev-parse', 'HEAD')
                set_pr_remote_head(head_2)
                workflow_state.capture_heads(wt_docs, ['M1-T1'], 'cap-t1-h2')

                prep_rev2 = bridge._kernel_prepare_and_compile(self.doc, 'M1-T1', 'review')
                self.assertEqual(prep_rev2['status'], 'ready', prep_rev2)
                self.assertEqual(prep_rev2['dispatchContractHash'], hash_v1)
                self.assertEqual(prep_rev2['reviewBaselineRound'], 1)

                # 2) Boundary check: during `5.review`, if `task-contracts.json` & `task-bindings/M1-T1.json` in `wt_docs`
                #    are modified to a new contract hash BEFORE `maintain_docs.verify` signs off that exact new hash in `task-reviews.json`
                #    (leaving `task-reviews.json` with `verdict="pass"` for OLD `hash_v1`), `_resolve_in_flight_worktree_contract` MUST reject it!
                with contextlib.redirect_stdout(io.StringIO()):
                    maintain_docs.begin(
                        wt_docs,
                        argparse.Namespace(patch='M1-T1-R1', task='M1-T1', pr='101', reason='登记 Cargo.lock 支持路径'),
                    )
                tc_obj = hc.read_json(wt_docs / '_run/task-contracts.json')
                sp_list = list(tc_obj['tasks']['M1-T1'].get('supportPaths') or [])
                self.assertNotIn('Cargo.lock', sp_list)
                tc_obj['tasks']['M1-T1']['supportPaths'] = ['Cargo.lock'] + sp_list
                hc.write_json(wt_docs / '_run/task-contracts.json', tc_obj)
                with contextlib.redirect_stdout(io.StringIO()):
                    maintain_docs.sync(wt_docs, argparse.Namespace(patch='M1-T1-R1'))

                _, wt_checked_after_sync = maintain_docs.state(wt_docs)
                hash_v2 = wt_checked_after_sync['contracts']['M1-T1']['hash']
                self.assertNotEqual(hash_v2, hash_v1)

                # Before `verify`, `task-reviews.json` does NOT have `verdict == "pass"` for `hash_v2` -> MUST NOT adopt `hash_v2`!
                self.assertIsNone(bridge._resolve_in_flight_worktree_contract(self.doc, wt_docs, 'M1-T1', hash_v1))
                self.assertEqual(bridge._task_docs(self.doc, 'M1-T1')[5], hash_v1)

                # Now complete authorized `verify` for `M1-T1-R1` in `wt_docs`, commit, push `head_3`, and `capture-head`!
                ev_file = tdir / 'patch-ev.json'
                hc.write_json(
                    ev_file,
                    {
                        'scope': 'task-contract',
                        'tasks': {
                            'M1-T1': {
                                'contractHash': hash_v2,
                                'verdict': 'pass',
                                'evidence': ['_run/task-contracts.json:1 登记 Cargo.lock 支持路径且无跨任务冲突'],
                            }
                        },
                    },
                )
                with contextlib.redirect_stdout(io.StringIO()):
                    maintain_docs.verify(
                        wt_docs,
                        argparse.Namespace(task='M1-T1', tasks=None, evidence=str(ev_file), patch='M1-T1-R1'),
                    )
                from workflow_data import refresh_unchanged
                refresh_unchanged(wt1)
                _git_in(
                    wt1,
                    'add',
                    str((wt_docs / '_run/task-contracts.json').relative_to(wt1)),
                    str((wt_docs / '_run/task-bindings/M1-T1.json').relative_to(wt1)),
                    str((wt_docs / '_run/task-reviews.json').relative_to(wt1)),
                    str((wt_docs / '_run/patches').relative_to(wt1)),
                    str((wt_docs / '_run/revalidation.json').relative_to(wt1)),
                    str((wt_docs / '_run/review-history').relative_to(wt1)),
                    str((wt_docs / 'index.html').relative_to(wt1)),
                )
                for opt_sh in ('open-console.cmd', 'open-console.command', 'open-console.sh'):
                    if (wt_docs / opt_sh).is_file():
                        _git_in(wt1, 'add', str((wt_docs / opt_sh).relative_to(wt1)))
                _git_in(wt1, 'commit', '-m', 'docs(M1-T1): register Cargo.lock support path')
                head_3 = _git_in(wt1, 'rev-parse', 'HEAD')
                set_pr_remote_head(head_3)
                workflow_state.capture_heads(wt_docs, ['M1-T1'], 'cap-t1-h3')

                # Reviewer records `rework` under revised contract `hash_v2` -> tool assigns `round = 1` (`M1-T1-review-round-1-<hash8>`)
                with contextlib.redirect_stdout(io.StringIO()):
                    maintain_docs.record_review(
                        wt_docs,
                        argparse.Namespace(
                            input=None,
                            transaction=None,
                            task='M1-T1',
                            verdict='rework',
                            evidence=['src/m1.py:1 公开序列化仍需补齐 NaN 拦截，测试退出 101'],
                            rework_item=['封住公开序列化 NaN 绕过并补外部回归测试。'],
                        ),
                    )
                stored_after_rev2 = workflow_state.read_code_reviews(wt_docs)['records']
                self.assertEqual(len(stored_after_rev2), 2)
                self.assertEqual(stored_after_rev2[-1]['contractHash'], hash_v2)
                self.assertEqual(stored_after_rev2[-1]['round'], 1)

                # Reviewer also emits a `### REVIEW-ROUND 2` + ```rework``` fence in `final-reply.txt`
                reply_txt = tdir / 'final-reply-rev2.txt'
                reply_txt.write_text(
                    '第 2 轮复核结论为 rework（src/m1.py:1）。\n\n### REVIEW-ROUND 2\n```rework\n1. 封住公开序列化 NaN 绕过并补外部回归测试。\n```\n',
                    encoding='utf-8',
                )

                # 3) `review-handoff` with `min_round=1, dispatch_contract_hash=hash_v1` MUST recognize `round=1` under `hash_v2`
                #    as `action == "recorded"` and NEVER duplicate-ingest `[reply-extract]`!
                handoff_out = bridge._kernel_review_handoff(
                    self.doc,
                    'M1-T1',
                    'run-rev-2',
                    reply_file=str(reply_txt),
                    min_round=1,
                    dispatch_contract_hash=hash_v1,
                )
                self.assertEqual(handoff_out['action'], 'recorded', handoff_out)
                self.assertEqual(handoff_out['verdict'], 'rework')
                self.assertEqual(len(workflow_state.read_code_reviews(wt_docs)['records']), 2)

                # `verify-completion` with `min_round=1, dispatch_contract_hash=hash_v1` MUST pass on the first shot!
                ver_rev2 = bridge._kernel_verify_completion(
                    self.doc,
                    'M1-T1',
                    'review',
                    min_round=1,
                    dispatch_contract_hash=hash_v1,
                )
                self.assertTrue(ver_rev2['verified'], ver_rev2)
                self.assertEqual(ver_rev2['reviewVerdict'], 'rework')

                # 4) Even after rebuilding `docs-data.js` on the main checkout (`maintain_docs.build(self.doc)`),
                #    next `6.resume` MUST still align `binding.contractHash` to revised `hash_v2` (never short-circuiting back to
                #    unmerged main `task-bindings/M1-T1.json`'s `hash_v1`), include `Cargo.lock` in allowed paths,
                #    inject the verbatim new rework prompt (`## 审查返工指令`) rather than round-1's stale rework items,
                #    and pass `impl_verified` without `CONTRACT_HASH_MISMATCH`!
                maintain_docs.build(self.doc, delivery_mode='draft')
                prep_res3 = bridge._kernel_prepare_and_compile(self.doc, 'M1-T1', 'resume')
                self.assertEqual(prep_res3['status'], 'ready', prep_res3)
                self.assertEqual(prep_res3['dispatchContractHash'], hash_v2)
                self.assertIn(hash_v2, prep_res3['prompt'])
                self.assertIn('Cargo.lock', prep_res3['prompt'])
                self.assertIn('## 审查返工指令', prep_res3['prompt'])
                self.assertIn('封住公开序列化 NaN 绕过', prep_res3['prompt'])
                self.assertNotIn('将 Cargo.lock 登记进 M1-T1 supportPaths', prep_res3['prompt'])

                (wt1 / 'src/m1.py').write_text('VALUE = 3\n', encoding='utf-8')
                (wt1 / 'Cargo.lock').write_text('# lockfile v3\n', encoding='utf-8')
                _fill_task_note_blocks(wt_docs / '图谱/任务/M1-T1.md', head_3, cited_lines)
                _git_in(wt1, 'add', 'src/m1.py', 'Cargo.lock', str((wt_docs / '图谱/任务/M1-T1.md').relative_to(wt1)))
                _git_in(wt1, 'commit', '-m', 'fix(M1-T1): close NaN serialization bypass')
                head_4 = _git_in(wt1, 'rev-parse', 'HEAD')
                set_pr_remote_head(head_4)
                workflow_state.capture_heads(wt_docs, ['M1-T1'], 'cap-t1-h4')

                ver_res3 = bridge._kernel_verify_completion(self.doc, 'M1-T1', 'resume', baseline_head=head_3)
                self.assertTrue(ver_res3['verified'], ver_res3)
                self.assertEqual(ver_res3['status'], 'impl_verified')

                # 5) Subsequent `7.review` under the SAME revised contract (`dispatchContractHash == hash_v2`)
                #    MUST report `reviewBaselineRound == 1` and strictly enforce `round > 1`!
                prep_rev3 = bridge._kernel_prepare_and_compile(self.doc, 'M1-T1', 'review')
                self.assertEqual(prep_rev3['status'], 'ready', prep_rev3)
                self.assertEqual(prep_rev3['dispatchContractHash'], hash_v2)
                self.assertEqual(prep_rev3['reviewBaselineRound'], 1)

                before_r2 = bridge._kernel_verify_completion(
                    self.doc,
                    'M1-T1',
                    'review',
                    min_round=1,
                    dispatch_contract_hash=hash_v2,
                )
                self.assertFalse(before_r2['verified'], before_r2)
                self.assertIn('CODE_REVIEW_RECORD_MISSING', before_r2['missing'])

                with contextlib.redirect_stdout(io.StringIO()):
                    maintain_docs.record_review(
                        wt_docs,
                        argparse.Namespace(
                            input=None,
                            transaction=None,
                            task='M1-T1',
                            verdict='pass',
                            evidence=['src/m1.py:1 全部公开序列化边界与 Cargo.lock 校验通过，cargo test 退出 0'],
                            rework_item=[],
                        ),
                    )
                after_r2 = bridge._kernel_verify_completion(
                    self.doc,
                    'M1-T1',
                    'review',
                    min_round=1,
                    dispatch_contract_hash=hash_v2,
                )
                self.assertTrue(after_r2['verified'], after_r2)
                self.assertEqual(after_r2['reviewVerdict'], 'pass')
            finally:
                os.environ['PATH'] = old_path

    def test_daemon_startup_reconciles_historical_false_missing_review_and_autopilot_resumes_directly(self):
        with tempfile.TemporaryDirectory(prefix='ur-v395-reconcile-') as tmp:
            tdir = Path(tmp).resolve()
            wt1, wt_docs, bin_dir, hash_v1, _head_1, _cited_lines, set_pr_remote_head = self._setup_pr_worktree_with_fake_gh(tdir)
            old_path = os.environ.get('PATH', '')
            os.environ['PATH'] = str(bin_dir) + os.pathsep + old_path
            try:
                # Revise contract in worktree to `hash_v2` and write authoritative `round=1, verdict="rework"` review record
                with contextlib.redirect_stdout(io.StringIO()):
                    maintain_docs.begin(
                        wt_docs,
                        argparse.Namespace(patch='M1-T1-R1', task='M1-T1', pr='101', reason='同步支持路径'),
                    )
                tc_obj = hc.read_json(wt_docs / '_run/task-contracts.json')
                tc_obj['tasks']['M1-T1']['supportPaths'] = ['Cargo.lock'] + list(tc_obj['tasks']['M1-T1'].get('supportPaths') or [])
                hc.write_json(wt_docs / '_run/task-contracts.json', tc_obj)
                with contextlib.redirect_stdout(io.StringIO()):
                    maintain_docs.sync(wt_docs, argparse.Namespace(patch='M1-T1-R1'))
                _, wt_checked = maintain_docs.state(wt_docs)
                hash_v2 = wt_checked['contracts']['M1-T1']['hash']
                ev_file = tdir / 'ev.json'
                hc.write_json(
                    ev_file,
                    {
                        'scope': 'task-contract',
                        'tasks': {'M1-T1': {'contractHash': hash_v2, 'verdict': 'pass', 'evidence': ['_run/task-contracts.json:1 ok']}},
                    },
                )
                with contextlib.redirect_stdout(io.StringIO()):
                    maintain_docs.verify(wt_docs, argparse.Namespace(task='M1-T1', tasks=None, evidence=str(ev_file), patch='M1-T1-R1'))
                from workflow_data import refresh_unchanged
                refresh_unchanged(wt1)
                _git_in(
                    wt1,
                    'add',
                    str((wt_docs / '_run/task-contracts.json').relative_to(wt1)),
                    str((wt_docs / '_run/task-bindings/M1-T1.json').relative_to(wt1)),
                    str((wt_docs / '_run/task-reviews.json').relative_to(wt1)),
                    str((wt_docs / '_run/patches').relative_to(wt1)),
                    str((wt_docs / '_run/revalidation.json').relative_to(wt1)),
                    str((wt_docs / '_run/review-history').relative_to(wt1)),
                    str((wt_docs / 'index.html').relative_to(wt1)),
                )
                for opt_sh in ('open-console.cmd', 'open-console.command', 'open-console.sh'):
                    if (wt_docs / opt_sh).is_file():
                        _git_in(wt1, 'add', str((wt_docs / opt_sh).relative_to(wt1)))
                _git_in(wt1, 'commit', '-m', 'docs(M1-T1): revise contract in worktree')
                head_rev = _git_in(wt1, 'rev-parse', 'HEAD')
                set_pr_remote_head(head_rev)
                workflow_state.capture_heads(wt_docs, ['M1-T1'], 'cap-rev')
                with contextlib.redirect_stdout(io.StringIO()):
                    maintain_docs.record_review(
                        wt_docs,
                        argparse.Namespace(
                            input=None,
                            transaction=None,
                            task='M1-T1',
                            verdict='rework',
                            evidence=['src/m1.py:1 需补测试，退出 101'],
                            rework_item=['补充公开序列化回归测试。'],
                        ),
                    )
                hc.write_json(self.doc / '_run/local/manual-intents.json', {'M1-T1': 'review'})
                workflow_state.refresh_runtime(self.doc, 'rt-before-boot')

                # Seed a pre-v3.9.5 `meta.json` (WITHOUT `dispatchContractHash`, stuck in `needs_attention: CODE_REVIEW_RECORD_MISSING`,
                # with `prompt.md` carrying `契约：<hash_v1>` and `reviewBaselineRound: 1`)
                run_dir = self.doc / '_run/local/runs/run-500-M1-T1-review'
                run_dir.mkdir(parents=True, exist_ok=True)
                p_file = run_dir / 'prompt.md'
                l_file = run_dir / 'output.log'
                p_file.write_text(
                    '## 本轮任务\n项目：test；任务：M1-T1\n角色：review；模式：返工复核；状态：review；契约：%s\n' % hash_v1,
                    encoding='utf-8',
                )
                l_file.write_text('[log] finished review\n', encoding='utf-8')
                hc.write_json(
                    run_dir / 'meta.json',
                    {
                        'runId': 'run-500-M1-T1-review',
                        'taskId': 'M1-T1',
                        'role': 'review',
                        'adapter': 'native',
                        'agent': 'codex',
                        'model': 'gpt-6.2-sol',
                        'effort': 'high',
                        'accessTier': 'workspace-write',
                        'phase': 'needs_attention',
                        'startedAt': 500,
                        'finishedAt': 510,
                        'lastActivityAt': 509,
                        'exitCode': 0,
                        'summaryLine': '进程结束但硬证据未齐: CODE_REVIEW_RECORD_MISSING',
                        'promptFile': str(p_file),
                        'logFile': str(l_file),
                        'commandPreview': ['codex', 'exec', '-'],
                        'takeover': {'adapter': 'native', 'worktree': str(wt1)},
                        'oracle': {'verified': False, 'status': 'review_missing', 'missing': ['CODE_REVIEW_RECORD_MISSING']},
                        'reviewBaselineRound': 1,
                        'autoMode': True,
                    },
                )

                fake_codex = _write_cross_platform_cli(
                    bin_dir,
                    'codex',
                    """
import json, sys
args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if args[:2] == ['login', 'status']:
    print('Logged in using ChatGPT')
    sys.exit(0)
_ = sys.stdin.read()
print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'done'}}), flush=True)
sys.exit(1)
""",
                )
                env = self._base_env(
                    tdir,
                    UNATTENDED_AGENT_BIN_CODEX=str(fake_codex),
                    PATH=str(bin_dir) + os.pathsep + old_path,
                )
                ready = tdir / 'ready.json'
                proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, self.doc, ready, env)
                try:
                    _, _, st_boot = _http_req(port, 'GET', '/api/state', get_h)
                    rec_500 = next(r for r in st_boot['runs'] if r['runId'] == 'run-500-M1-T1-review')
                    # Startup reconciliation automatically turned `run-500-M1-T1-review` green (`completed`, `rework`)!
                    self.assertEqual(rec_500['phase'], 'completed', rec_500)
                    self.assertEqual(rec_500['oracle']['reviewVerdict'], 'rework', rec_500)

                    # Clicking "Start Auto-Pilot" dispatches `resume` directly for M1-T1 (NOT `review`!)
                    _http_req(
                        port,
                        'POST',
                        '/api/config',
                        post_h,
                        {
                            'autoReview': True,
                            'roleRoutes': {
                                'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                                'review': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                            },
                        },
                    )
                    st_ap, _, ap_resp = _http_req(port, 'POST', '/api/autopilot/start', post_h, {'maxConcurrency': 1, 'batchIndex': 0, 'pauseOnBatchComplete': True})
                    self.assertEqual(st_ap, 200, ap_resp)

                    next_run = None
                    deadline = time.time() + 15
                    while time.time() < deadline:
                        _, _, s_now = _http_req(port, 'GET', '/api/state', get_h)
                        cand = next(
                            (r for r in s_now['runs'] if r['taskId'] == 'M1-T1' and r['runId'] != 'run-500-M1-T1-review'),
                            None,
                        )
                        if cand and cand['phase'] not in ('preparing', 'running', 'verifying'):
                            next_run = cand
                            break
                        time.sleep(0.15)
                    self.assertIsNotNone(next_run, 'Autopilot must dispatch follow-up resume for reconciled review:rework')
                    self.assertEqual(next_run['role'], 'resume', next_run)
                    res_prompt = Path(next_run['promptFile']).read_text(encoding='utf-8')
                    self.assertIn(hash_v2, res_prompt)
                    self.assertIn('补充公开序列化回归测试', res_prompt)
                finally:
                    _stop_bridge_server(proc, port, post_h)
            finally:
                os.environ['PATH'] = old_path

    def test_console_run_log_incremental_append_and_scroll_preservation_on_sse_and_redraw(self):
        payload = routing.payload_for('M1-T1', 'M1-T2')
        payload['runtime']['tasks']['M1-T1'] = {
            'status': 'doing',
            'githubState': 'PR_OPEN',
            'pr': 101,
            'dispatchable': False,
            'binding': {'worktree': 'D:/wt/m1-t1', 'branch': 'task/M1-T1', 'pr': 101},
        }
        vm_out = _eval_console_vm(
            payload,
            """
(function(){
  // Equip FAKE_BOX / FAKE_DOC with a realistic DOM element model for `<pre class="run-log" id="rlog-...">` and `[data-run-strip]`
  var innerHtmlSetCount = 0;
  var elementsById = {};
  var stripsByRunId = {};
  var rawHtml = "";

  function unescHtml(s){
    return String(s || "")
      .replace(/&lt;/g, "<")
      .replace(/&gt;/g, ">")
      .replace(/&quot;/g, '"')
      .replace(/&#39;/g, "'")
      .replace(/&amp;/g, "&");
  }

  function makePreEl(id, initialText){
    var el = {
      id: id,
      tagName: "PRE",
      clientHeight: 200,
      scrollTop: 0,
      appendCount: 0,
      _text: initialText || ""
    };
    Object.defineProperty(el, "textContent", {
      get: function(){ return el._text; },
      set: function(v){
        el._text = String(v == null ? "" : v);
      }
    });
    Object.defineProperty(el, "scrollHeight", {
      get: function(){
        var lines = el._text ? el._text.split("\\n").length : 1;
        return Math.max(200, lines * 20);
      }
    });
    el.appendChild = function(node){
      el.appendCount += 1;
      el._text += (node && node.nodeValue) ? node.nodeValue : "";
    };
    return el;
  }

  Object.defineProperty(FAKE_BOX, "innerHTML", {
    get: function(){ return rawHtml; },
    set: function(h){
      innerHtmlSetCount += 1;
      rawHtml = String(h || "");
      elementsById = {};
      stripsByRunId = {};
      var preRe = /<pre class="run-log" id="(rlog-[^"]+)"[^>]*>([\\s\\S]*?)<\\/pre>/g;
      var m;
      while((m = preRe.exec(rawHtml)) !== null){
        elementsById[m[1]] = makePreEl(m[1], unescHtml(m[2]));
      }
      var stripRe = /data-run-strip="([^"]+)"[\\s\\S]*?<span class="rsum" title="([^"]*)">([\\s\\S]*?)<\\/span>/g;
      var sm;
      while((sm = stripRe.exec(rawHtml)) !== null){
        var rsumNode = {textContent: unescHtml(sm[3]), title: unescHtml(sm[2])};
        stripsByRunId[sm[1]] = {
          querySelector: function(sel){
            if(sel === ".rsum") return this._rsum;
            return null;
          },
          _rsum: rsumNode
        };
      }
    }
  });

  FAKE_DOC.createTextNode = function(txt){ return {nodeValue: String(txt || "")}; };
  FAKE_DOC.getElementById = function(id){
    if(id === "handbox") return FAKE_BOX;
    return elementsById[id] || null;
  };
  FAKE_DOC.querySelector = function(sel){
    var m = /^\\[data-run-strip="([^"]+)"\\]$/.exec(sel);
    if(m) return stripsByRunId[m[1]] || null;
    return null;
  };

  bridgeFetch = function(path, method, bodyObj, cb){
    PENDING_RESOLVERS.push({path: path, method: method, body: bodyObj, cb: cb || function(){}});
  };

  // Boot online bridge console
  bridgeInit();
  // Resolve `/api/bootstrap`
  var bootCb = PENDING_RESOLVERS.shift();
  var initLines = [];
  for(var i = 1; i <= 40; i++) initLines.push("line-" + i);
  BRIDGE.openLogs["r-live-1"] = {open: true, text: "", offset: 0, scrollTop: 0, pinnedBottom: true};
  bootCb.cb(null, {
    csrfToken: "tok-395",
    config: {
      preset: "semi_merge",
      maxConcurrency: 2,
      scheduleMode: "checkpoint_first",
      roleRoutes: {impl: {agent: "codex", model: "gpt-6.2-astra", effort: "high"}}
    },
    discovery: {
      agents: [{
        id: "codex", displayName: "Codex", installed: true, authenticated: true,
        defaultModel: "gpt-6.2-astra",
        models: [{id: "gpt-6.2-astra", label: "gpt-6.2-astra", supportsEffort: true, effortLevels: ["high"]}],
        effortLevels: ["high"], defaultEffort: "high"
      }]
    },
    autopilot: {active: false},
    runs: [{
      runId: "r-live-1", taskId: "M1-T1", role: "impl", adapter: "native",
      agent: "codex", model: "gpt-6.2-astra", effort: "high",
      phase: "running", startedAt: 100, summaryLine: "running step 1"
    }],
    snapshot: null
  });

  // 1) Initial chunk arrives while pinned at bottom -> auto-follows bottom
  var pre0 = FAKE_DOC.getElementById("rlog-r-live-1");
  appendRunLogChunk("r-live-1", initLines.join("\\n") + "\\n", 400);
  var pinnedBottomAfterFirst = (pre0.scrollTop === pre0.scrollHeight);
  var rebuildsBeforeHeartbeat = innerHtmlSetCount;

  // 2) Same-phase `run_updated` SSE + `run_log` SSE arrives while pinned -> NO innerHTML rebuild, `.rsum` patched in place, incremental `appendChild` follows bottom!
  LAST_ES.onmessage({data: JSON.stringify({
    type: "run_updated",
    data: {
      runId: "r-live-1", taskId: "M1-T1", role: "impl", adapter: "native",
      agent: "codex", model: "gpt-6.2-astra", effort: "high",
      phase: "running", startedAt: 100, summaryLine: "running step 2"
    }
  })});
  // Drain pollOpenLogs request queued by run_updated with empty delta
  while(PENDING_RESOLVERS.length){ PENDING_RESOLVERS.shift().cb(null, {text: "", nextOffset: 400}); }

  LAST_ES.onmessage({data: JSON.stringify({
    type: "run_log",
    data: {runId: "r-live-1", text: "line-41\\nline-42\\n", nextOffset: 420}
  })});
  var noRebuildOnHeartbeat = (innerHtmlSetCount === rebuildsBeforeHeartbeat) && (FAKE_DOC.getElementById("rlog-r-live-1") === pre0);
  var rsumPatchedInPlace = stripsByRunId["r-live-1"]._rsum.textContent === "running step 2";
  var usedIncrementalAppend = pre0.appendCount >= 1;
  var followedBottomWhenPinned = (pre0.scrollTop === pre0.scrollHeight);

  // 3) User manually scrolls UP to inspect history (`scrollTop = 180`, distance from bottom > 24)!
  pre0.scrollTop = 180;
  FAKE_DOC.emit("scroll", {target: pre0});

  // Multiple `run_log` SSE chunks + `pollOpenLogs` chunks arrive while user is scrolled up
  LAST_ES.onmessage({data: JSON.stringify({
    type: "run_log",
    data: {runId: "r-live-1", text: "line-43\\nline-44\\nline-45\\n", nextOffset: 450}
  })});
  pollOpenLogs();
  while(PENDING_RESOLVERS.length){
    PENDING_RESOLVERS.shift().cb(null, {text: "line-46\\nline-47\\nline-48\\n", nextOffset: 480});
  }
  var topAfterStreamingWhileScrolledUp = pre0.scrollTop;

  // Now trigger a full card/table re-render (`autopilot_updated` -> `refreshHand()` rebuilds `FAKE_BOX.innerHTML`)!
  LAST_ES.onmessage({data: JSON.stringify({
    type: "autopilot_updated",
    data: {active: true, dispatchedCount: 1}
  })});
  var preAfterRedraw = FAKE_DOC.getElementById("rlog-r-live-1");
  var rebuiltOccurred = (preAfterRedraw !== pre0);
  var topAfterFullRedraw = preAfterRedraw.scrollTop;

  // 4) User scrolls back to bottom (`scrollHeight - scrollTop - clientHeight <= 24`) -> resumes auto-follow!
  preAfterRedraw.scrollTop = preAfterRedraw.scrollHeight - preAfterRedraw.clientHeight - 10;
  FAKE_DOC.emit("scroll", {target: preAfterRedraw});
  LAST_ES.onmessage({data: JSON.stringify({
    type: "run_log",
    data: {runId: "r-live-1", text: "line-49\\nline-50\\n", nextOffset: 510}
  })});
  var resumedFollowAtBottom = (preAfterRedraw.scrollTop === preAfterRedraw.scrollHeight);

  return {
    pinnedBottomAfterFirst: pinnedBottomAfterFirst,
    noRebuildOnHeartbeat: noRebuildOnHeartbeat,
    rsumPatchedInPlace: rsumPatchedInPlace,
    usedIncrementalAppend: usedIncrementalAppend,
    followedBottomWhenPinned: followedBottomWhenPinned,
    topAfterStreamingWhileScrolledUp: topAfterStreamingWhileScrolledUp,
    rebuiltOccurred: rebuiltOccurred,
    topAfterFullRedraw: topAfterFullRedraw,
    resumedFollowAtBottom: resumedFollowAtBottom
  };
})()
""",
        )
        res = vm_out['result']
        self.assertTrue(res['pinnedBottomAfterFirst'], res)
        self.assertTrue(res['noRebuildOnHeartbeat'], res)
        self.assertTrue(res['rsumPatchedInPlace'], res)
        self.assertTrue(res['usedIncrementalAppend'], res)
        self.assertTrue(res['followedBottomWhenPinned'], res)
        self.assertEqual(res['topAfterStreamingWhileScrolledUp'], 180, res)
        self.assertTrue(res['rebuiltOccurred'], res)
        self.assertEqual(res['topAfterFullRedraw'], 180, res)
        self.assertTrue(res['resumedFollowAtBottom'], res)


if __name__ == '__main__':
    unittest.main()
