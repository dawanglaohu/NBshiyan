"""Browser/export behavior against the shipped single workflow compiler."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import hashlib
from unittest import mock
import unittest

RUN=Path(__file__).resolve().parents[1]
if (RUN/'scripts').is_dir():RUN/='scripts'
sys.path.insert(0,str(RUN))
import build_docs

BROWSER=r"""
(async function(){
const fs=require('fs'),vm=require('vm');const i=JSON.parse(fs.readFileSync(0,'utf8'));let listener,copied=[],writes=0,keys=[];
const c={D:i.payload,DT:i.payload.data,PR:i.payload.pres,window:{MAINTENANCE:i.maintenance},
localStorage:{getItem:k=>k.endsWith('/progress')?JSON.stringify(i.local||{}):null,setItem:k=>{keys.push(k);if(k.endsWith('/progress'))writes++;}},esc:String,
document:{addEventListener:(e,f)=>{if(e==='click')listener=f;},querySelector:()=>null},card:{hidden:true,dataset:{},querySelector:()=>null},navigator:{clipboard:{writeText:async text=>{copied.push(text);}}},setTimeout:()=>0,clearTimeout:()=>{},refreshHand:()=>{}};
vm.createContext(c,{codeGeneration:{strings:false,wasm:false}});vm.runInContext(i.core,c);vm.runInContext(i.click,c);
for(const action of i.actions||[]){const button={disabled:false,textContent:action.kind,dataset:{kind:action.kind,task:action.id,batch:action.batch},classList:{remove:()=>{},add:()=>{}}};listener({target:{closest:s=>s==='.cp'?button:null},stopPropagation:()=>{}});await Promise.resolve();}
const tasks={};for(const t of i.payload.data.tasks){tasks[t.id]={review:c.promptFor('review',t.id),resume:c.promptFor('resume',t.id),bug:c.promptFor('bug',t.id),implementation:c.promptFor('impl',t.id),locked:c.implLocked(t.id),state:c.stOf(t.id),fileState:c.fileSt(t.id),compiled:{contractHash:i.payload.handoff.contracts[t.id].hash,implementation:c.buildImpl(t),review:c.buildReview(t),resume:c.buildResume(t),bug:c.buildBug(t),sections:{implementation:c.sectionLengths(c.implSections(t)),review:c.sectionLengths(c.promptSections(c.buildReview(t)))}}};}
process.stdout.write(JSON.stringify({tasks,copied,writes,local:c.PG,keys,batch0:c.promptFor('batch','0'),batch1:c.promptFor('batch','1'),pure0:c.batchPrompt(0)}));
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
SEMANTIC_PENDING={'ready':False,'blockers':[],'reasons':['pending'],'semanticVerdict':'pending','implementationEligible':True}


def payload_for(*ids,deps=None,readiness=None):
    deps=deps or {};readiness=readiness or {}
    tasks=[dict(id=tid,title='路由回归',module='M1',deps=list(deps.get(tid,[])),input='已有输入',output='确定结果',accept='1) 保留验收依据',est=1,edges=['E-01']) for tid in ids]
    catalog=json.loads((RUN/'skill_requirements.json').read_text(encoding='utf-8'))['skills']
    definitions={tid:dict(capabilities=['backend'],stage='integration',ruleIds=[],pages=[],routes=[],interfaces=[],provides=[],requires=[]) for tid in ids}
    contracts={tid:dict(hash='hash-'+tid,context=dict(definition=definitions[tid],capabilities=['backend'],acceptanceStage='integration',rules=[],pages=[],routes=[],interfaces=[],sectionRefs=[],wiring={})) for tid in ids}
    return dict(schemaVersion=2,docsRelative='docs',project='路由测试',groups=[],sourceVersion='fixture-source',data=dict(tasks=tasks,modules=[dict(id='M1',role='后端',deps=[])],edges=[dict(id='E-01',scene='保留历史',trigger='复验',expect='不改既有记录',module='M1')]),pres=dict(handoff=dict(docsPath='D:/fixture/docs',projectRoot='D:/fixture',repo='fixture/routing',mainBranch='main',branchPrefix='task/',wrapupGate=True,calibration={'enabled':False},vibehub=dict(enabled=False),taskSkills={})),handoff=dict(contracts=contracts,readiness={tid:copy.deepcopy(readiness.get(tid,SEMANTIC_PENDING)) for tid in ids},effectivePaths={tid:['src/'+tid+'.ts'] for tid in ids}),runtime=dict(status='current',sourceVersion='fixture-runtime',tasks={tid:dict(status='todo',githubState='uncreated',dispatchable=True,binding=dict(head='a'*40,mainWorktree='D:/fixture',taskId=tid,repository='fixture/routing',worktree='D:/fixture/'+tid,branch='task/'+tid,prState='uncreated',setupState='ready',contractHash='hash-'+tid)) for tid in ids}),skillCatalog=catalog,skillAvailability={item['name']:dict(status='available',path='D:/fixture/skills/'+item['name']+'/SKILL.md',version='fixture-skill') for item in catalog},contextFiles={'图谱/任务/'+tid+'.md':dict(path='D:/fixture/'+tid+'/docs/图谱/任务/'+tid+'.md',version='fixture-note') for tid in ids},batchRecords={})


def chain():
    p=payload_for('M1-T1','M1-T2','M1-T3','M1-T4',deps={'M1-T2':['M1-T1'],'M1-T3':['M1-T1'],'M1-T4':['M1-T2']})
    p['pres']['handoff']['wrapupGate']=False
    return p


def set_frontend(payload,*ids,register='product'):
    for tid in ids:
        cx=payload['handoff']['contracts'][tid]['context'];cx['capabilities']=['frontend'];cx['definition']['capabilities']=['frontend']
    payload['pres']['handoff']['design']=dict(register=register,style='catalog-slug',spacing='已确认间距')
    payload['contextFiles']['_run/stylekit-spec.json']=dict(path='D:/fixture/docs/_run/stylekit-spec.json',version='fixture-spec')


class PromptRoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html=build_docs.HTML
        cls.core=build_docs.prompt_compiler_core({}, {'pendingTasks':[],'needsReview':[]})
        start=cls.html.index('document.addEventListener("click", function(ev){')
        cls.click=cls.html[start:cls.html.index('document.addEventListener("keydown"',start)]
        cls.compiler_core=staticmethod(build_docs.prompt_compiler_core)

    def run_node(self,command,data):
        result=subprocess.run(command,input=json.dumps(data,ensure_ascii=False),text=True,encoding='utf-8',capture_output=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)
        return json.loads(result.stdout)

    def browser(self,payload,progress=None,maintenance=None,actions=None,local=None):
        payload=copy.deepcopy(payload)
        for tid,status in (progress or {}).items():
            row=payload['runtime']['tasks'][tid];row['status']=status;row['githubState']='MERGED' if status=='done' else 'uncreated';row['dispatchable']=status=='todo'
            if status=='done':row.update(reviewHead='b'*40,githubHead='a'*40,mergeCommit='c'*40)
        maint=maintenance or {'pendingTasks':[],'needsReview':[]}
        core=self.compiler_core({},maint)
        return self.run_node(['node','-e',BROWSER],dict(payload=payload,core=core,click=self.click,maintenance=maint,actions=actions or [],local=local or {}))

    def compiled(self,payload,progress=None,maintenance=None):
        payload=copy.deepcopy(payload)
        for tid,status in (progress or {}).items():
            row=payload['runtime']['tasks'][tid];row['status']=status;row['githubState']='MERGED' if status=='done' else 'uncreated';row['dispatchable']=status=='todo'
            if status=='done':row.update(reviewHead='b'*40,githubHead='a'*40,mergeCommit='c'*40)
        return self.run_node(['node',str(RUN/'compile_prompts.js')],dict(payload=payload,maintenance=maintenance or {'pendingTasks':[],'needsReview':[]}))

    def test_export_uses_shipped_engine_and_data_only(self):
        p=payload_for('M1-T1')
        expected=self.compiled(p)['tasks']['M1-T1']['implementation']
        actual=self.run_node(['node',str(RUN/'compile_prompts.js')],dict(payload=p,maintenance={'pendingTasks':[],'needsReview':[]},core='throw new Error("caller core must never execute")'))
        self.assertEqual(expected,actual['tasks']['M1-T1']['implementation'])

    def test_note_version_and_refs_share_one_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);note=root/'图谱/任务/M1-T1.md';note.parent.mkdir(parents=True)
            content='<!-- code:begin -->\nsrc/order.ts:7 — 查询\n<!-- code:end -->\n'.encode('utf-8')
            note.write_bytes(content);task={'id':'M1-T1'}
            original=Path.read_bytes;reads=[]
            def snapshot(path):
                reads.append(path)
                return original(path)
            with mock.patch.object(Path,'read_bytes',snapshot):
                versions=build_docs.read_code_refs(root,[task])
            self.assertEqual(reads,[note])
            self.assertEqual(task['codeRefs'],['src/order.ts:7 — 查询'])
            self.assertEqual(versions['M1-T1']['version'],hashlib.sha256(content).hexdigest())

    def test_browser_and_export_share_current_mode_and_text(self):
        p=chain();browser=self.browser(p)['tasks'];export=self.compiled(p)['tasks']
        for tid in browser:
            for role in ('implementation','review','resume','bug'):
                self.assertEqual(browser[tid]['compiled'][role],export[tid][role])
    def test_copy_implementation_records_intent_after_success(self):
        result=self.browser(chain(),actions=[dict(kind='impl',id='M1-T1')])
        self.assertEqual(result['local'],{'M1-T1':'doing'});self.assertEqual(result['writes'],1)
    def test_missing_required_skill_does_not_copy_or_change_intent(self):
        p=chain();p['skillAvailability'].pop('gh-stack')
        result=self.browser(p,actions=[dict(kind='impl',id='M1-T1')])
        self.assertEqual(result['copied'],[]);self.assertEqual(result['writes'],0);self.assertTrue(result['tasks']['M1-T1']['locked'])
    def test_review_of_todo_is_contract_pre_review(self):
        r=self.browser(chain())['tasks']['M1-T1']['review']
        self.assertIn('契约预审',r);actions=r.split('## 本轮动作')[1].split('## 完成证据')[0]
        self.assertNotIn('普通push',actions);self.assertNotIn('清理前',actions);self.assertNotIn('dsh-merging-stacked-prs',r);self.assertNotIn('record-review --input',r);self.assertIn('export-evidence --task M1-T1',r)
    def test_first_code_review_uses_current_work(self):
        text=self.browser(chain(),progress={'M1-T1':'review'})['tasks']['M1-T1']['review']
        self.assertIn('首次代码审查',text);self.assertIn('base/head',text)
    def test_rework_review_consumes_recorded_round(self):
        p=chain();p['runtime']['tasks']['M1-T1'].update(status='review',reviewRound=1,reworkItems=['修复并发写入'])
        self.assertIn('返工复核',self.browser(p)['tasks']['M1-T1']['review'])
    def test_verified_landed_audit_and_revalidation_are_distinct(self):
        p=chain();audit=self.browser(p,progress={'M1-T1':'done'})['tasks']['M1-T1']['review']
        recheck=self.browser(p,progress={'M1-T1':'done'},maintenance={'pendingTasks':[],'needsReview':['M1-T1']})['tasks']['M1-T1']['review']
        self.assertIn('已落地审计',audit);self.assertIn('已落地复验',recheck)
    def test_forged_local_done_does_not_unlock_dependent(self):
        result=self.browser(chain(),local={'M1-T1':'done'})
        self.assertEqual(result['tasks']['M1-T1']['state'],'todo');self.assertTrue(result['tasks']['M1-T2']['locked'])
    def test_pending_semantic_review_does_not_block_implementation(self):
        self.assertFalse(self.browser(chain())['tasks']['M1-T1']['locked'])
    def test_revise_blocks_implementation(self):
        p=chain();p['handoff']['readiness']['M1-T1']['blockers']=['当前契约revise']
        self.assertTrue(self.browser(p)['tasks']['M1-T1']['locked'])
    def test_current_head_resume_keeps_worktree_and_branch(self):
        text=self.browser(chain(),progress={'M1-T1':'doing'})['tasks']['M1-T1']['resume']
        self.assertIn('D:/fixture/M1-T1',text);self.assertIn('task/M1-T1',text);self.assertIn('uncreated',text)
    def test_stale_execution_is_not_copied(self):
        p=chain();p['runtime']['status']='stale';p['runtime']['tasks']['M1-T1']['status']='doing'
        result=self.browser(p,actions=[dict(kind='resume',id='M1-T1')]);self.assertEqual(result['copied'],[])
    def test_frontend_is_task_capability_not_module_label(self):
        p=chain();set_frontend(p,'M1-T1')
        result=self.compiled(p)['tasks'];self.assertIn('stylekit',result['M1-T1']['implementation']);self.assertNotIn('stylekit',result['M1-T3']['implementation'])
    def test_implementation_backfill_stays_in_bound_task_worktree(self):
        text=self.compiled(payload_for('M1-T1'))['tasks']['M1-T1']['implementation']
        # 文档根只写一次，是任务工作树里的那个；回填路径经 $DOCS 指向它，不指向主检出。
        self.assertIn('文档根：DOCS="D:/fixture/M1-T1/docs"',text);self.assertEqual(text.count('D:/fixture/M1-T1/docs'),1)
        actions=text.split('## 本轮动作')[1].split('## 完成证据')[0]
        self.assertIn('仅回填 $DOCS/图谱/任务/M1-T1.md 的',actions);self.assertNotIn('D:/fixture/docs',actions)
    def test_metrics_are_four_categories_with_exact_total(self):
        value=self.compiled(payload_for('M1-T1'))['tasks']['M1-T1']['metrics']['implementation']
        self.assertEqual(sum(value['categories'].values()),value['characters']);self.assertIn('projectArchitectureVisual',value['categories'])

if __name__=='__main__':unittest.main()
