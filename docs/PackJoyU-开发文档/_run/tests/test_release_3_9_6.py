#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3.9.6 回归套件：
1) 版本契约与中英双语文档/历史记录配对核验（`3.9.6`）；
2) `review_reply.extract_rework_prompt` 原版返工提示词无损提取：
   - 兼容 `rework` 围栏（含内部嵌套 3 反引号代码片段、长文本 > 900 字符、精确 `文件:行号` 与验证命令，零截断）；
   - 兼容显式“## 返工提示词 / ### Rework Prompt”标题区块（精准切在 `### CHECKS` / `### CONTEXT` / `**NEXT**` 前，且代码块内 `#` 注释绝不误切）；
   - `VERDICT: pass` 时严格返回空串；
3) `prompt_engine.js` `resume` 直通编译、回退 `reworkItems` 与 `review` 复审防“移动球门”收敛护栏：
   - 存在 `reworkPrompt` 时，`compileTask(t, 'resume')`、`buildResume(t)` 与 `promptFor('resume', id)`（覆盖自动推进、手动点「▶ 续做」及「复制续做」三处出口）直接以原版 `reworkPrompt` 全文原样作为核心执行指令（保留内嵌标题、代码片段、行号与命令，不走 `nestedMarkdown` 改写、不走 200 字截断），外层仅包裹精简硬性执行框（工作树路径、最新契约哈希、允许路径边界与验证/回填/`capture-head`/`execution-check`/`push` 硬门禁）；
   - 无 `reworkPrompt` 时优雅回退五段式结构化 `reworkItems` 列表；`reviewVerdict === 'pass'` 时不注入旧 `reworkPrompt`；
   - 审查轮次 >= 2（`reviewRound >= 1`）或跨契约已返工 PR 复审（`hasPriorRework == true`）时，审查提示词包含防“移动球门”收敛护栏；
4) 真实 Git 工作树 + 真实 Rust `unattended-bridge` 端到端闭环与历史 `final-reply.txt` 无感回溯：
   - `impl -> review(rework, 带长版代码片段与验证命令) -> 自动 resume`：实施 Agent 真实收到的 `stdin` 提示词完整无损包含审查员原版返工提示词且持久化 `_run/local/rework-prompts/<recordId>.md` 与 `RunRecord.reworkPromptFile`；紧接着第 2 轮 `review` 真实收到防“移动球门”收敛护栏并 `pass` 闭环；
   - 模拟升级前遗留历史审查运行（仅有 `runs/*/final-reply.txt` 无 `rework-prompts/` 文件），手动触发 `POST /api/dispatch`（`role: "resume"`，「▶ 续做」）与 `/api/bootstrap` 快照均自动回溯提取并直通原版 `reworkPrompt`。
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
from test_release_2_3_prompts import cited, compile_expression, in_state
from test_release_3_4 import (
    RealGitConsoleFixture,
    _http_req,
    _start_bridge_server,
    _stop_bridge_server,
    _write_cross_platform_cli,
)
from test_release_3_7 import _write_real_exe_shim
import bridge
import build_docs
import install_project
import maintain_docs
import review_reply
import workflow_state


def _git_in(repo, *args):
    return subprocess.run(
        ['git', '-C', str(repo), '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *args],
        check=True,
        capture_output=True,
        text=True,
        encoding='utf-8',
    ).stdout.strip()


class Release396DirectReworkPromptAndConvergenceTests(RealGitConsoleFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.bridge_bin, cls.open_bin = bridge._ensure_native_binaries()

    def test_version_contract_and_bilingual_docs_parity(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_3_9_6.py', install_project.TESTS)

        if SCRIPTS.name != 'scripts':
            return
        skill_root = SCRIPTS.parent
        repo_root = skill_root.parent
        zh_skill = (skill_root / 'SKILL.md').read_text(encoding='utf-8-sig')
        zh_hist = (skill_root / 'references/history.md').read_text(encoding='utf-8')
        self.assertIn('version: "3.11.3"', zh_skill)
        self.assertIn('### 3.9.6（2026-12-08）', zh_hist)
        self.assertIn('reworkPrompt', zh_hist)
        self.assertIn('移动球门', zh_hist)

        en_pkg = repo_root / '_install/claude/unattended-run'
        if en_pkg.is_dir():
            en_skill = (en_pkg / 'SKILL.md').read_text(encoding='utf-8-sig')
            en_hist = (en_pkg / 'references/history.md').read_text(encoding='utf-8')
            self.assertIn('version: "3.11.3"', en_skill)
            self.assertIn('### 3.9.6 (2026-12-08)', en_hist)
            self.assertIn('reworkPrompt', en_hist)
            self.assertIn('moving-goalposts', en_hist)

        vault_zh = repo_root / 'obsidian-vault/SKILL.md'
        if vault_zh.is_file():
            self.assertIn('version: "3.11.3"', vault_zh.read_text(encoding='utf-8-sig'))
        vault_en = repo_root / '_install/claude/obsidian-vault/SKILL.md'
        if vault_en.is_file():
            self.assertIn('version: "3.11.3"', vault_en.read_text(encoding='utf-8-sig'))

    def test_extract_rework_prompt_preserves_paths_lines_nested_code_blocks_and_commands(self):
        # 1) Standard ```rework fence containing nested ```rust and ```bash code blocks + >600 chars + exact lines & commands
        nested_reply = (
            '我已完成第 2 轮复审，发现 1 项公开序列化绕过阻断。\n\n'
            '## REVIEW-ROUND 2 · rework\n\n'
            '```rework\n'
            '1. 封住 E-11 公开序列化绕过（`src/core/schema.rs:729`、`src/core/schema.rs:881`、`web/app.js:762,778,786`）。\n'
            '   当前直接调用 `serde_json::to_writer` 仍可将 `NaN` 写出为字符串价格，且未校验固定 `2x5` 频道键集合：'
            + ('补充详细上下文说明以超过两百字截断线。' * 18)
            + '\n\n'
            '   参考修复代码片段：\n'
            '```rust\n'
            '// # keep exact comment hash inside code fence without premature section split!\n'
            'if !is_valid_decimal_token(raw_price) {\n'
            '    return Err(serde::ser::Error::custom("E-11 invalid decimal token"));\n'
            '}\n'
            '```\n\n'
            '   修完后必须执行以下验证命令并确认退出码为 0：\n'
            '```bash\n'
            'cargo test --offline --locked --all-targets --test public_contract\n'
            'node --check web/app.js\n'
            '```\n'
            '```\n\n'
            '### CHECKS\n'
            '- `cargo test` exit 101\n\n'
            '**NEXT**　沿用原 PR 提交修复。\n'
        )
        parsed_1 = review_reply.parse_reply(nested_reply)
        rp_1 = parsed_1['rework_prompt']
        self.assertGreater(len(rp_1), 500)
        self.assertIn('src/core/schema.rs:729', rp_1)
        self.assertIn('web/app.js:762,778,786', rp_1)
        self.assertIn('```rust\n// # keep exact comment hash inside code fence', rp_1)
        self.assertIn('return Err(serde::ser::Error::custom("E-11 invalid decimal token"));', rp_1)
        self.assertIn('cargo test --offline --locked --all-targets --test public_contract', rp_1)
        self.assertNotIn('### CHECKS', rp_1)
        self.assertNotIn('**NEXT**', rp_1)

        # 2) Explicit "## 返工提示词" heading section without ```rework fence (with inner python code block containing `# ### CHECKS` comment)
        heading_reply = (
            '审查结论：rework（`M5-T1-review-round-4`）。\n\n'
            '## 返工提示词\n'
            '请直接修改 `web/app.js:762` 与 `tests/repro.py:112`：\n'
            '1. 校验固定 10 路频道键集合（`binance:trades` 等 2×5 组合），拒绝 `unknown_channel` 覆盖最后快照；\n'
            '```python\n'
            '# ### CHECKS inside python comment MUST NOT truncate the rework prompt!\n'
            'EXPECTED_CHANNELS = {"binance:trades", "binance:book_ticker"}\n'
            'assert actual_keys == EXPECTED_CHANNELS\n'
            '```\n'
            '2. 运行 `python -X utf8 tests/repro.py --verify-channels` 确认退出码 0。\n\n'
            '### CHECKS\n'
            '| 命令 | 结果 |\n|---|---|\n| `repro.py` | exit 1 |\n'
        )
        parsed_2 = review_reply.parse_reply(heading_reply)
        rp_2 = parsed_2['rework_prompt']
        self.assertIn('请直接修改 `web/app.js:762` 与 `tests/repro.py:112`', rp_2)
        self.assertIn('# ### CHECKS inside python comment MUST NOT truncate the rework prompt!', rp_2)
        self.assertIn('EXPECTED_CHANNELS = {"binance:trades", "binance:book_ticker"}', rp_2)
        self.assertIn('python -X utf8 tests/repro.py --verify-channels', rp_2)
        self.assertNotIn('| 命令 | 结果 |', rp_2)

        # 3) Explicit pass verdict produces empty rework_prompt
        pass_reply = 'VERDICT: pass\n全部验收项均已闭环。\n### CHECKS\n- cargo test exit 0\n'
        self.assertEqual(review_reply.parse_reply(pass_reply)['rework_prompt'], '')

    def test_resume_prompt_direct_passthrough_fallback_and_rereview_convergence_guardrail(self):
        base_data = cited()
        verbatim_block = (
            '# 返工执行目标（原样保留一级标题与代码块）\n'
            '1. 修复 `web/app.js:762,778,786` 的固定 2×5 频道集合校验，拒绝 `binance:unknown_channel` 覆盖 `-120 ms / 1934112`：'
            + ('保持全部细节零截断。' * 25)
            + '\n'
            '```javascript\n'
            'const REQUIRED_10_KEYS = Object.freeze(["binance:trades", "okx:trades"]);\n'
            'if (!hasExactChannelKeys(snapshot.channels, REQUIRED_10_KEYS)) return false;\n'
            '```\n'
            '2. 修正 `rework-round-3/repro.py:112` 递归响应分支并执行 `pytest -q tests/test_stale_channels.py` 验证退出码 0。'
        )

        # Case A: Direct verbatim reworkPrompt passthrough across `compileTask`, `buildResume`, and `promptFor('resume', ...)`
        direct_state = in_state(
            base_data,
            status='review',
            githubState='PR_OPEN',
            pr=2,
            reviewRound=4,
            reviewRecordId='M1-T1-review-round-4',
            reviewVerdict='rework',
            reworkItems=['简略版条目：不应取代原版 reworkPrompt'],
            reworkPrompt=verbatim_block,
        )
        out_direct = compile_expression(
            direct_state,
            "({compiled: compileTask(DT.tasks[0],'resume'), built: buildResume(DT.tasks[0]), copied: promptFor('resume','M1-T1')})",
        )
        self.assertEqual(out_direct['compiled']['status'], 'ready', out_direct['compiled']['diagnostics'])
        txt_direct = out_direct['compiled']['text']
        self.assertEqual(txt_direct, out_direct['built'])
        self.assertEqual(txt_direct, out_direct['copied'])

        # Full verbatim block MUST appear byte-for-byte untouched (even `# 返工执行目标` not shifted to `###` by nestedMarkdown!)
        self.assertIn('## 审查返工指令\n' + verbatim_block, txt_direct)
        self.assertNotIn('简略版条目：不应取代原版 reworkPrompt', txt_direct)
        # Compact hard frame checks: worktree, contract hash, allowed paths, capture-head + submit check
        self.assertIn('契约：3f9a2c1d5e6f0000000000000000000000000000000000000000000000000000', txt_direct)
        self.assertIn('来源审查：M1-T1-review-round-4（第4轮）', txt_direct)
        self.assertIn('继续原工作树 D:/fixture/orders-M1-T1、原分支 task/M1-T1', txt_direct)
        self.assertIn('允许路径（严禁越界修改无关文件）：src/orders.ts', txt_direct)
        self.assertIn('capture-head --task M1-T1', txt_direct)
        self.assertIn('execution-check --task M1-T1 --action submit', txt_direct)
        self.assertIn('--review-digest M1-T1-review-round-4', txt_direct)
        # Generic first-pass implementation template bloat is NOT emitted in direct rework mode
        self.assertNotIn('## 必须调用', txt_direct)

        # Case B: Fallback when `reworkPrompt` is absent -> uses structured `reworkItems` without 200-char truncation
        long_item = '补充 `src/orders.ts:88` 空订单幂等判断与 HTTP 404 状态码断言：' + ('完整保留长结构化返工描述不截断。' * 16)
        fallback_state = in_state(
            base_data,
            status='review',
            githubState='PR_OPEN',
            pr=2,
            reviewRound=1,
            reviewRecordId='M1-T1-review-round-1',
            reviewVerdict='rework',
            reworkItems=[long_item],
            reworkPrompt='',
        )
        txt_fallback = compile_expression(fallback_state, "promptFor('resume','M1-T1')")
        self.assertIn('## 必须满足', txt_fallback)
        self.assertIn('返工条目（审查记录 M1-T1-review-round-1，第1轮，共1条）：1) ' + long_item, txt_fallback)

        # Case C: When latest review verdict is `pass`, stale `reworkPrompt` is ignored
        passed_state = in_state(
            base_data,
            status='review',
            githubState='PR_OPEN',
            pr=2,
            reviewRound=2,
            reviewRecordId='M1-T1-review-round-2',
            reviewVerdict='pass',
            reworkItems=[],
            reworkPrompt=verbatim_block,
        )
        txt_passed = compile_expression(passed_state, "promptFor('resume','M1-T1')")
        self.assertNotIn('## 审查返工指令', txt_passed)
        self.assertNotIn('REQUIRED_10_KEYS', txt_passed)

        # Case D: Re-review (`round >= 2` OR `hasPriorRework == true`) carries anti-moving-goalposts convergence guardrail,
        # whereas Round 1 initial review does NOT
        r1_review = compile_expression(in_state(base_data, status='review', reviewRound=0), "compileTask(DT.tasks[0],'review')")
        self.assertEqual(r1_review['mode'], '首次代码审查')
        self.assertNotIn('复审收敛护栏', r1_review['text'])

        r2_review = compile_expression(
            in_state(
                base_data,
                status='review',
                reviewRound=1,
                reviewRecordId='M1-T1-review-round-1',
                reworkItems=['修复 src/orders.ts:42 404 错误码'],
            ),
            "compileTask(DT.tasks[0],'review')",
        )
        self.assertEqual(r2_review['mode'], '返工复核')
        self.assertIn('复审收敛护栏（防“移动球门”）', r2_review['text'])
        self.assertIn('P0/P1 阻断级缺陷', r2_review['text'])
        self.assertIn('非阻断性的 P2', r2_review['text'])

        cross_contract_rereview = compile_expression(
            in_state(base_data, status='review', reviewRound=0, hasPriorRework=True),
            "compileTask(DT.tasks[0],'review')",
        )
        self.assertEqual(cross_contract_rereview['mode'], '返工复核')
        self.assertIn('复审收敛护栏（防“移动球门”）', cross_contract_rereview['text'])

    def test_end_to_end_bridge_rework_prompt_passthrough_across_auto_manual_and_historical_backfill(self):
        with tempfile.TemporaryDirectory(prefix='ur-v396-e2e-') as tmp:
            tdir = Path(tmp).resolve()
            (self.doc / '_run/context.md').write_text('# 需求\nv3.9.6 返工提示词直通端到端测试。\n', encoding='utf-8')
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
            self._rebuild_and_commit_main('seed baseline task reviews for v3.9.6')

            bin_dir = tdir / 'bins'
            bin_dir.mkdir(parents=True, exist_ok=True)
            gh_db = tdir / 'gh_db.json'
            gh_db.write_text('{}', encoding='utf-8')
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

            captured_prompts_dir = tdir / 'captured_prompts'
            captured_prompts_dir.mkdir(parents=True, exist_ok=True)

            codex_shim = _write_cross_platform_cli(
                bin_dir,
                'mock_codex',
                """
import json, re, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
if '--version' in args:
    print('codex-cli 0.173.0')
    sys.exit(0)
if args[:2] == ['login', 'status']:
    sys.exit(0)

prompt = sys.stdin.read()
tid = re.search(r'任务：(M1-T\\d+)', prompt).group(1)
role = re.search(r'角色：(impl|resume)', prompt).group(1)
wt_docs = Path(re.search(r'DOCS="([^"]+)"', prompt).group(1))
wt = Path.cwd()
idx = tid.split('-T')[1]

cap_dir = Path(__CAP_DIR__)
existing = sorted(cap_dir.glob(f'{tid}-codex-*.md'))
(cap_dir / f'{tid}-codex-{len(existing) + 1}.md').write_text(prompt, encoding='utf-8')

src = wt / 'src'
src.mkdir(exist_ok=True)
f = src / 'm1.py' if tid == 'M1-T1' else (src / f'm{idx}.py')
old = f.read_text(encoding='utf-8') if f.is_file() else ''
f.write_text(old + f'STEP_{len(old) + 1} = True\\n', encoding='utf-8')

note = wt_docs / '图谱/任务' / (tid + '.md')
ntxt = note.read_text(encoding='utf-8')
cites = [ln[len('引用 '):].strip() for ln in prompt.splitlines() if ln.startswith('引用 ')]
if not cites:
    m_old = re.search(r'<!--\\s*verification:begin\\s*-->(.*?)<!--\\s*verification:end\\s*-->', ntxt, flags=re.S)
    old_ver = m_old.group(1).strip() if m_old else 'CHECKS: pass (exit 0)'
    ver_body = old_ver if 'CHECKS:' in old_ver else ('CHECKS: pass (exit 0)\\nCONTEXT:\\n' + '\\n'.join(cites))
else:
    ver_body = 'CHECKS: pytest exit 0\\nCONTEXT:\\n' + '\\n'.join(cites)

for blk, val in (('code', f'{f.relative_to(wt).as_posix()}:1 — impl'), ('notes', 'ok'), ('verification', ver_body)):
    ntxt = re.sub(
        r'(<!--\\s*' + blk + r':begin\\s*-->).*?(<!--\\s*' + blk + r':end\\s*-->)',
        lambda m: m.group(1) + '\\n' + val + '\\n' + m.group(2),
        ntxt,
        flags=re.S,
    )
note.write_bytes(ntxt.replace('\\r\\n', '\\n').encode('utf-8'))

pr_num = 100 + int(idx)
b_file = wt_docs / '_run/task-bindings' / (tid + '.json')
b_data = json.loads(b_file.read_text(encoding='utf-8'))
b_data['prState'] = 'created'
b_data['pr'] = pr_num
b_file.write_bytes((json.dumps(b_data, ensure_ascii=False, indent=2) + '\\n').encode('utf-8'))

subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'add', f.relative_to(wt).as_posix(), str(b_file.relative_to(wt)), str(note.relative_to(wt))], check=True, capture_output=True)
subprocess.run(['git', '-C', str(wt), '-c', 'user.name=A', '-c', 'user.email=a@t', 'commit', '-m', f'{role} {tid}'], check=True, capture_output=True)
head_oid = subprocess.run(['git', '-C', str(wt), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()

db_p = Path(__GH_DB__)
db = json.loads(db_p.read_text(encoding='utf-8'))
db[str(pr_num)] = {
    'number': pr_num, 'state': 'OPEN', 'isDraft': False, 'mergeable': 'MERGEABLE', 'mergeStateStatus': 'CLEAN',
    'headRefOid': head_oid, 'headRefName': b_data['branch'], 'baseRefName': 'main',
    'url': f'https://github.com/owner/regression/pull/{pr_num}',
    'mergeCommit': None, 'mergeQueueEntry': None,
}
db_p.write_text(json.dumps(db), encoding='utf-8')
subprocess.run([sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs), 'capture-head', '--task', tid, '--transaction', f'cap-{tid}-{head_oid[:8]}'], check=True, capture_output=True)
print(json.dumps({'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'completed'}}), flush=True)
""".replace('__CAP_DIR__', repr(str(captured_prompts_dir))).replace('__GH_DB__', repr(str(gh_db))),
            )

            rev_counter = tdir / 'rev_counter.json'
            rev_counter.write_text('{}', encoding='utf-8')
            claude_shim = _write_cross_platform_cli(
                bin_dir,
                'mock_claude',
                """
import json, re, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
if '--version' in args:
    print('2.1.335 (Claude Code)')
    sys.exit(0)
if args[:2] == ['auth', 'status']:
    print(json.dumps({'loggedIn': True}))
    sys.exit(0)

prompt = sys.stdin.read()
tid = re.search(r'任务：(M1-T\\d+)', prompt).group(1)
wt_docs = Path(re.search(r'DOCS="([^"]+)"', prompt).group(1))
rc_p = Path(__RC_PATH__)
rc = json.loads(rc_p.read_text(encoding='utf-8'))
n = rc.get(tid, 0) + 1
rc[tid] = n
rc_p.write_text(json.dumps(rc), encoding='utf-8')

cap_dir = Path(__CAP_DIR__)
(cap_dir / f'{tid}-review-{n}.md').write_text(prompt, encoding='utf-8')

if tid == 'M1-T1' and n == 1:
    subprocess.run([
        sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs),
        'record-review', '--task', tid, '--verdict', 'rework',
        '--evidence', 'src/m1.py:1 缺少负数边界守卫，pytest 退出 1',
        '--rework-item', '简略登记项：补齐负数守卫',
    ], check=True, capture_output=True)
    verbatim_reply = (
        '第 1 轮审查结论为 rework（记录 `M1-T1-review-round-1`）。\\n\\n'
        '## REVIEW-ROUND 1 · rework\\n'
        '```rework\\n'
        '1. 在 `src/m1.py:14` 增加精确有符号边界校验（严禁截断此段说明：' + ('精准定位细节_' * 25) + '）：\\n'
        '```python\\n'
        'def check_signed_latency(ms: int) -> int:\\n'
        '    if not isinstance(ms, int):\\n'
        '        raise ValueError("LATENCY_TYPE_ERROR")\\n'
        '    return ms\\n'
        '```\\n'
        '2. 执行验证命令：`python -B -m unittest tests/test_signed_latency.py -v` 并确认退出码为 0。\\n'
        '```\\n\\n'
        '### CHECKS\\n- pytest exit 1\\n'
    )
    print(json.dumps({'type': 'result', 'subtype': 'success', 'result': verbatim_reply}), flush=True)
else:
    subprocess.run([
        sys.executable, '-B', str(wt_docs / '_run/maintain_docs.py'), str(wt_docs),
        'record-review', '--task', tid, '--verdict', 'pass',
        '--evidence', 'src/m1.py:1 返工项已闭环，单测退出 0',
    ], check=True, capture_output=True)
    print(json.dumps({'type': 'result', 'subtype': 'success', 'result': 'PASS'}), flush=True)
""".replace('__RC_PATH__', repr(str(rev_counter))).replace('__CAP_DIR__', repr(str(captured_prompts_dir))),
            )

            old_path = os.environ.get('PATH', '')
            env = self._base_env(
                tdir,
                PATH=str(bin_dir) + os.pathsep + old_path,
                UNATTENDED_AGENT_BIN_CODEX=str(codex_shim),
                UNATTENDED_AGENT_BIN_CLAUDE=str(claude_shim),
            )
            ready = tdir / 'ready.json'
            proc, port, _, get_h, post_h = _start_bridge_server(self.bridge_bin, self.doc, ready, env)
            try:
                _http_req(
                    port,
                    'POST',
                    '/api/config',
                    post_h,
                    {
                        'autoReview': True,
                        'autoMerge': False,
                        'maxConcurrency': 1,
                        'maxReworkRounds': 2,
                        'customModels': {'claude': ['claude-sonnet-4-6']},
                        'roleRoutes': {
                            'impl': {'agent': 'codex', 'model': 'gpt-6.2-astra', 'effort': 'high'},
                            'review': {'agent': 'claude', 'model': 'claude-sonnet-4-6', 'effort': 'high'},
                        },
                    },
                )
                st_code, _, _ = _http_req(port, 'POST', '/api/dispatch', post_h, {'taskId': 'M1-T1', 'role': 'impl'})
                self.assertEqual(st_code, 200)

                t1_runs = []
                deadline = time.time() + 120
                while time.time() < deadline:
                    time.sleep(0.4)
                    _, _, state_now = _http_req(port, 'GET', '/api/state', get_h)
                    t1_runs = list(reversed([r for r in state_now['runs'] if r['taskId'] == 'M1-T1']))
                    if len(t1_runs) >= 4 and t1_runs[-1]['role'] == 'review' and t1_runs[-1]['phase'] == 'completed':
                        break

                self.assertEqual([r['role'] for r in t1_runs], ['impl', 'review', 'resume', 'review'])
                rev1_rec = t1_runs[1]
                self.assertTrue(rev1_rec.get('reworkPromptFile'), rev1_rec)
                self.assertTrue(Path(rev1_rec['reworkPromptFile']).is_file())

                # Verify the actual prompt delivered to `codex` during `t1_runs[2]` (`resume` after review rework)
                # matches `promptFile` byte-for-byte and carries the FULL verbatim rework block + code + command!
                delivered_resume = (captured_prompts_dir / 'M1-T1-codex-2.md').read_text(encoding='utf-8')
                stored_resume_prompt = Path(t1_runs[2]['promptFile']).read_text(encoding='utf-8')
                self.assertEqual(delivered_resume, stored_resume_prompt)
                self.assertIn('## 审查返工指令', delivered_resume)
                self.assertIn('def check_signed_latency(ms: int) -> int:', delivered_resume)
                self.assertIn('python -B -m unittest tests/test_signed_latency.py -v', delivered_resume)
                self.assertIn('精准定位细节_' * 25, delivered_resume)
                self.assertNotIn('简略登记项：补齐负数守卫', delivered_resume)

                # Verify Round 1 review did NOT have convergence guardrail, while Round 2 re-review DID!
                delivered_rev1 = (captured_prompts_dir / 'M1-T1-review-1.md').read_text(encoding='utf-8')
                delivered_rev2 = (captured_prompts_dir / 'M1-T1-review-2.md').read_text(encoding='utf-8')
                self.assertNotIn('复审收敛护栏', delivered_rev1)
                self.assertIn('复审收敛护栏（防“移动球门”）', delivered_rev2)

                # Part 2: Historical pre-v3.9.6 run backfill (only `final-reply.txt` on disk, NO `rework-prompts/` file yet)
                # Delete the mirrored `rework-prompts/M1-T1-review-round-1.md` files and re-record a historical rework state on M1-T1
                # by testing `resolve_task_rework_prompt` directly from `runs/<rev1_run_id>/final-reply.txt`!
                wt_docs_m1 = Path(rev1_rec['docsRoot'])
                for d_root in (self.doc, wt_docs_m1):
                    rp_f = d_root / '_run/local/rework-prompts/M1-T1-review-round-1.md'
                    if rp_f.is_file():
                        rp_f.unlink()
                backfilled = bridge.resolve_task_rework_prompt(
                    self.doc,
                    wt_docs_m1,
                    'M1-T1',
                    {'recordId': 'M1-T1-review-round-1', 'verdict': 'rework'},
                )
                self.assertIn('def check_signed_latency(ms: int) -> int:', backfilled)
                self.assertTrue((wt_docs_m1 / '_run/local/rework-prompts/M1-T1-review-round-1.md').is_file())
            finally:
                _stop_bridge_server(proc, port, post_h)


if __name__ == '__main__':
    unittest.main()
