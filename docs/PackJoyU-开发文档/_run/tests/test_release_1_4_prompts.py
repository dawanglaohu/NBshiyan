"""Task applicability, exact facts, lossless references and measurable output."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_prompt_routing as routing
from test_maintenance import fixture,hc,maintenance,review,SCRIPTS
import build_docs
import read_context


class Release14PromptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):routing.PromptRoutingTests.setUpClass.__func__(cls)
    browser=routing.PromptRoutingTests.browser
    run_node=routing.PromptRoutingTests.run_node
    compiled=routing.PromptRoutingTests.compiled
    def payload(self):return routing.payload_for('M1-T1','M1-T2',deps={'M1-T2':['M1-T1']})
    def test_design_is_versioned_and_only_reaches_frontend(self):
        p=routing.payload_for('M1-T1','M1-T2');routing.set_frontend(p,'M1-T1')
        result=self.compiled(p)['tasks'];self.assertIn('fixture-spec',result['M1-T1']['implementation']);self.assertNotIn('stylekit-spec',result['M1-T2']['implementation'])
    def test_dependency_code_refs_only_reach_consumers(self):
        p=self.payload();p['pres']['handoff']['wrapupGate']=False;refs=['src/dep-%s.ts:7 — 真实注册点'%i for i in range(50)];p['data']['tasks'][0]['codeRefs']=refs
        result=self.compiled(p,progress={'M1-T1':'done'})['tasks'];text=result['M1-T2']['implementation']
        for ref in refs[:16]:self.assertIn(ref,text)
        for ref in refs[16:]:self.assertNotIn(ref,text)
        self.assertIn('（另 34 处代码位置见 $DOCS/图谱/任务/M1-T1.md）',text)
        self.assertNotIn(refs[0],result['M1-T1']['implementation'])
    def test_only_declared_wiring_is_included(self):
        p=routing.payload_for('M1-T1');p['pres']['handoff']['wiring']={'backendRoutes':['global/unrelated.ts']}
        p['handoff']['contracts']['M1-T1']['context']['wiring']={'container':['src/container.ts']}
        text=self.compiled(p)['tasks']['M1-T1']['implementation'];self.assertIn('src/container.ts',text);self.assertNotIn('global/unrelated.ts',text)
    def test_interface_identity_and_fields_are_preserved(self):
        p=routing.payload_for('M1-T1');p['handoff']['contracts']['M1-T1']['context']['interfaces']=[dict(method='GET',path='/orders/:id',params='id',ret='Order',fieldContracts=['Order.total: integer cents'])]
        text=self.compiled(p)['tasks']['M1-T1']['implementation'];self.assertIn('GET /orders/:id',text);self.assertIn('Order.total: integer cents',text)
    def test_selected_rules_have_single_full_definition(self):
        p=routing.payload_for('M1-T1');cx=p['handoff']['contracts']['M1-T1']['context'];rule=dict(id='errors',roles=['impl'],action='validate',text='保持真实错误码',source=dict(path='rules.md',block='Errors',version='v1'))
        cx['definition']['ruleIds']=['errors'];cx['rules']=[rule,dict(rule)]
        text=self.compiled(p)['tasks']['M1-T1']['implementation'];self.assertEqual(text.count('保持真实错误码'),1)
    def test_missing_selected_rule_blocks_without_full_appendix(self):
        p=routing.payload_for('M1-T1');p['handoff']['contracts']['M1-T1']['context']['definition']['ruleIds']=['missing'];p['pres']['handoff']['architecture']={'backend':'不允许全文注入'}
        r=self.compiled(p)['tasks']['M1-T1'];self.assertEqual(r['implementation'],'');self.assertTrue(r['diagnostics']['implementation'])
    def test_unselected_architecture_never_enters_prompt(self):
        p=routing.payload_for('M1-T1');p['pres']['handoff']['architecture']={'frontend':'无关前端约定','backend':'适用后端架构约定'}
        impl=self.compiled(p)['tasks']['M1-T1']['implementation']
        self.assertNotIn('无关前端约定',impl)
        self.assertIn('架构约束（backend）：适用后端架构约定',impl)
    def test_empty_confirmed_rule_selection_is_valid(self):
        self.assertTrue(self.compiled(routing.payload_for('M1-T1'))['tasks']['M1-T1']['implementation'])
    def test_old_schema_is_explicitly_blocked(self):
        p=routing.payload_for('M1-T1');p['schemaVersion']=1
        self.assertEqual(self.compiled(p)['tasks']['M1-T1']['implementation'],'')
    def test_primitive_does_not_receive_final_service_or_gif_check(self):
        p=routing.payload_for('M1-T1','M1-T2');routing.set_frontend(p,'M1-T1');cx=p['handoff']['contracts']['M1-T1']['context'];cx.update(acceptanceStage='primitive');cx['definition'].update(stage='primitive',integrationTask='M1-T2')
        text=self.compiled(p)['tasks']['M1-T1']['implementation'];self.assertNotIn('record-browser-gif@',text);self.assertIn('最终产品入口和整体证据由 M1-T2 负责',text)
    def test_cli_task_does_not_get_browser_validation(self):
        p=routing.payload_for('M1-T1');p['handoff']['contracts']['M1-T1']['context']['capabilities']=['cli']
        text=self.compiled(p)['tasks']['M1-T1']['implementation'];self.assertIn('stdout/stderr和退出码',text);self.assertNotIn('操作真实界面',text)
    def test_readonly_landed_mode_excludes_mutating_skill_calls(self):
        r=self.compiled(routing.payload_for('M1-T1'),progress={'M1-T1':'done'})['tasks']['M1-T1']['review']
        self.assertIn('已落地审计',r);self.assertNotIn('gh-stack@',r);self.assertNotIn('dsh-merging-stacked-prs@',r)
    def test_unicode_metrics_preserve_complete_text(self):
        p=routing.payload_for('M1-T1');p['data']['tasks'][0]['accept']='保留 😀 完整输入'*1500
        r=self.compiled(p)['tasks']['M1-T1'];m=r['metrics']['implementation']
        self.assertEqual(m['characters'],len(r['implementation']));self.assertEqual(sum(m['categories'].values()),len(r['implementation']));self.assertIn(p['data']['tasks'][0]['accept'],r['implementation'])
    def test_nested_headings_and_fenced_examples_keep_five_outer_sections(self):
        p=routing.payload_for('M1-T1');p['data']['tasks'][0]['accept']='1) 保留原语义\n## 错误协议\n```markdown\n## 代码示例标题\n```'
        r=self.compiled(p)['tasks']['M1-T1']
        text=r['implementation'];self.assertIn('\n#### 错误协议\n',text);self.assertIn('\n## 代码示例标题\n',text);self.assertIn('保留原语义',text)
        self.assertEqual([name for name,size in r['sections']['implementation']],['本轮任务','必须满足','必须调用','本轮动作','完成证据'])
        self.assertEqual(sum(r['metrics']['implementation']['categories'].values()),len(text))
    def test_cited_section_text_is_referenced_not_carried(self):
        p=routing.payload_for('M1-T1');cx=p['handoff']['contracts']['M1-T1']['context'];cx['sectionRefs']=[dict(path='06-architecture.md',block='errors',version='v1',content='## 错误协议\n保留原语义\n```markdown\n## 代码示例标题\n```')]
        r=self.compiled(p)['tasks']['M1-T1']
        text=r['implementation'];self.assertNotIn('保留原语义',text);self.assertNotIn('代码示例标题',text);self.assertIn('引用 06-architecture.md # errors @ v1',text)
        self.assertEqual([name for name,size in r['sections']['implementation']],['本轮任务','必须满足','必须调用','本轮动作','完成证据'])
        self.assertEqual(sum(r['metrics']['implementation']['categories'].values()),len(text))
    def test_batch_keeps_each_task_actor_and_deduplicates_shared_rule(self):
        p=routing.payload_for('M1-T1','M1-T2');rule=dict(id='shared-error',roles=['batch'],action='verify',text='统一错误协议正文',source=dict(path='rules.md',block='errors',version='v1'))
        for item in p['handoff']['contracts'].values():item['context']['rules']=[rule];item['context']['definition']['ruleIds']=['shared-error']
        text=self.browser(p)['pure0'];self.assertIn('M1-T1 | 输入：已有输入',text);self.assertIn('M1-T2 | 输入：已有输入',text);self.assertEqual(text.count('统一错误协议正文'),1)
    def test_same_skill_distinct_purpose_survives_task_and_batch(self):
        p=routing.payload_for('M1-T1');base=dict(name='diagram-generator',roles=['impl','batch'],when='复核流程',why='目的甲',input='输入甲',actions='核验',forbidden='不写代码',evidence='证据甲',dependencyCheck='核读取')
        other=dict(base,why='目的乙',input='输入乙',evidence='证据乙');p['pres']['handoff']['taskSkills']={'M1-T1':[base,other]}
        result=self.browser(p)
        for text in [result['tasks']['M1-T1']['implementation'],result['pure0']]:
            self.assertIn('目的甲',text);self.assertIn('目的乙',text);self.assertIn('证据甲',text);self.assertIn('证据乙',text)
    def test_landed_bug_cannot_write_or_submit_original_task(self):
        text=self.browser(routing.payload_for('M1-T1'),progress={'M1-T1':'done'})['tasks']['M1-T1']['bug'];actions=text.split('## 本轮动作')[1].split('## 完成证据')[0]
        self.assertIn('新的未落地修复任务',actions);self.assertNotIn('仅回填',actions);self.assertNotIn('capture-head --task M1-T1',actions)
    def test_missing_bound_task_note_blocks_review_resume_and_bug(self):
        p=routing.payload_for('M1-T1');p['contextFiles']={}
        result=self.browser(p,progress={'M1-T1':'review'})['tasks']['M1-T1']
        for role in ['review','resume','bug']:self.assertEqual(result[role],'')
    def test_unknown_custom_skill_role_is_rejected(self):
        p=routing.payload_for('M1-T1');p['pres']['handoff']['taskSkills']={'M1-T1':[dict(name='diagram-generator',roles=['oops'],when='now',why='flow',input='flow',actions='draw',forbidden='edit',evidence='diagram',dependencyCheck='read')]}
        self.assertEqual(self.compiled(p)['tasks']['M1-T1']['implementation'],'')


class Release14PromptInputTests(unittest.TestCase):
    def test_extract_matches_method_and_non_api_path(self):
        text='| 方法 | 路径 | 入参 | 返回 | 权限 |\n|---|---|---|---|---|\n| GET | /orders/:id | id | Order | user |\n| POST | /orders/:id | body | Updated | admin |\n\n| 方法 | 路径 | 字段 | 类型 |\n|---|---|---|---|\n| GET | /orders/:id | amount | integer |\n| POST | /orders/:id | state | string |\n'
        rows=build_docs.extract({10:text})['endpoints'];self.assertEqual(len(rows),2)
        self.assertIn('amount',str(rows[0]['fieldContracts']));self.assertNotIn('state',str(rows[0]['fieldContracts']));self.assertIn('state',str(rows[1]['fieldContracts']))
    def test_code_refs_are_read_only_and_never_capped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);path=root/'图谱/任务/M1-T1.md';path.parent.mkdir(parents=True)
            rows=['src/file-%s.py:2 — 实现'%i for i in range(55)];path.write_text('<!-- code:begin -->\n```text\n'+'\n'.join(rows)+'\n```\n<!-- code:end -->',encoding='utf-8');before=(path.read_bytes(),path.stat().st_mtime_ns)
            tasks=[{'id':'M1-T1'}];build_docs.read_code_refs(root,tasks)
            self.assertEqual(tasks[0]['codeRefs'],rows);self.assertEqual((path.read_bytes(),path.stat().st_mtime_ns),before)
    def test_context_reader_checks_version_and_extracts_only_named_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'task.md';path.write_text('unrelated body\n<!-- code:begin -->src/a.py:1<!-- code:end -->\n<!-- notes:begin -->facts<!-- notes:end -->\n<!-- verification:begin -->actual test<!-- verification:end -->',encoding='utf-8')
            version=hashlib.sha256(path.read_bytes()).hexdigest();result=read_context.read_blocks(path,version,['code'])
            self.assertEqual(result['blocks'],{'code':'src/a.py:1'})
            with self.assertRaises(ValueError):read_context.read_blocks(path,'stale',['code'])
    def test_file_context_changes_do_not_change_business_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=fixture(Path(tmp));before=maintenance.state(root)[1]['contracts'];note=root/'图谱/任务/M1-T1.md';note.parent.mkdir(parents=True);note.write_text('<!-- code:begin -->src/a.py:1<!-- code:end -->',encoding='utf-8')
            self.assertEqual(maintenance.state(root)[1]['contracts'],before)
    def test_all_prompt_metrics_exclude_blocked_output(self):
        routing.PromptRoutingTests.setUpClass.__func__(routing.PromptRoutingTests)
        helper=routing.PromptRoutingTests();p=routing.payload_for('M1-T1');p['runtime']['status']='stale';r=helper.compiled(p)['tasks']['M1-T1']
        self.assertIsNone(r['metrics']['implementation']['characters']);self.assertEqual(r['implementation'],'')

if __name__=='__main__':unittest.main()
