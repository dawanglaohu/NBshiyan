"""Behavior tests for the single workflow compiler and dispatch admission."""
import copy
import json
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts' if (ROOT / 'scripts').is_dir() else ROOT
ENGINE = SCRIPTS / 'prompt_engine.js'

def fixture():
    tasks = [dict(id='M1-T1', title='查询订单', module='M1', deps=[], input='订单ID', output='订单查询结果', accept='返回真实订单与明确的不存在错误', edges=['E-01'], est=1)]
    definition = dict(capabilities=['backend'], stage='integration', ruleIds=['errors'], provides=['order-query'], requires=[], pages=[], routes=[], interfaces=[{'method':'GET','path':'/orders/:id'}])
    context = dict(capabilities=['backend'], acceptanceStage='integration', pages=[], routes=[], interfaces=[{'method':'GET','path':'/orders/:id','params':'id','ret':'Order','auth':'signed-in'}], rules=[dict(id='errors',roles=['impl','review','resume','bug','batch'],action='validate',text='错误码采用ORDER_MISSING',source={'path':'01-约束/06-架构.md','block':'errors','version':'v1'})], sectionRefs=[], wiring={'backendRoutes':['src/routes.ts']})
    context['definition']=definition
    catalog=json.loads((SCRIPTS/'skill_requirements.json').read_text(encoding='utf-8'))['skills']
    available={item['name']:{'status':'available','path':'D:/fixture/skills/'+item['name']+'/SKILL.md','version':'fixture-v1'} for item in catalog}
    return dict(schemaVersion=2,docsRelative='docs',project='订单',sourceVersion='v1',data=dict(tasks=tasks,modules=[dict(id='M1',role='后端')],edges=[dict(id='E-01',scene='订单不存在',trigger='未知ID',expect='返回404',module='M1')]),pres=dict(handoff=dict(repo='orders',docsPath='docs/orders',projectRoot='D:/fixture/orders',mainBranch='main',branchPrefix='task/',wrapupGate=True,calibration={'enabled':False},vibehub={'enabled':False},taskSkills={})),handoff=dict(contracts={'M1-T1':dict(hash='c1',definition=definition,context=context)},readiness={'M1-T1':dict(ready=False,blockers=[],reasons=['pending'])},effectivePaths={'M1-T1':['src/orders.ts']}),runtime=dict(status='current',sourceVersion='v1',tasks={'M1-T1':dict(status='todo',githubState='uncreated',dispatchable=True,binding={'head':'a'*40,'mainWorktree':'D:/fixture/orders','branch':'task/M1-T1','worktree':'D:/fixture/orders-M1-T1','repo':'orders'})}),skillCatalog=catalog,skillAvailability=available,batchRecords={},contextFiles={'图谱/任务/M1-T1.md':{'path':'D:/fixture/orders-M1-T1/docs/图谱/任务/M1-T1.md','version':'fixture-note'}})

def run(data, expression):
    code = "const fs=require('fs'),vm=require('vm');const i=JSON.parse(fs.readFileSync(0,'utf8'));const c={D:i.payload,DT:i.payload.data,PR:i.payload.pres,window:{},localStorage:{getItem:()=>null,setItem:()=>{}},esc:String};vm.createContext(c);vm.runInContext(fs.readFileSync(i.engine,'utf8'),c);console.log(JSON.stringify(vm.runInContext(i.expression,c)));"
    result=subprocess.run(['node','-e',code],input=json.dumps({'payload':data,'engine':str(ENGINE),'expression':expression},ensure_ascii=False),text=True,encoding='utf-8',capture_output=True)
    if result.returncode: raise AssertionError(result.stderr)
    return json.loads(result.stdout)

class WorkflowPromptTests(unittest.TestCase):
    def test_five_sections_preserve_task_without_repeat(self):
        data=fixture(); text=run(data,'buildImpl(DT.tasks[0])')
        self.assertEqual([line for line in text.splitlines() if line.startswith('## ')],['## 本轮任务','## 必须满足','## 必须调用','## 本轮动作','## 完成证据'])
        self.assertEqual(text.count(data['data']['tasks'][0]['accept']),1)
        self.assertIn('GET /orders/:id',text)
        self.assertIn('ORDER_MISSING',text)
    def test_source_interface_extra_facts_survive_task_and_batch_prompts(self):
        import sys
        sys.path.insert(0,str(SCRIPTS))
        import build_docs
        source='| Method | Path | Params | Response | Auth | Errors | Events | Rate limit |\n|---|---|---|---|---|---|---|---|\n| GET | /orders/:id | id | Order | signed-in | ORDER_REVOKED | order.read | 30/minute |'
        data=fixture();data['handoff']['contracts']['M1-T1']['context']['interfaces']=build_docs.extract({10:source})['endpoints']
        for role in ('impl','review','resume','bug'):
            result=run(data,"compileTask(DT.tasks[0],"+json.dumps(role)+")")
            self.assertEqual(result['status'],'ready',result['diagnostics'])
            for fact in ('ORDER_REVOKED','order.read','30/minute'):self.assertIn(fact,result['text'])
        row=data['runtime']['tasks']['M1-T1'];row.update(status='done',githubState='MERGED')
        result=run(data,'compileBatch(0)')
        self.assertEqual(result['status'],'ready',result['diagnostics'])
        for fact in ('ORDER_REVOKED','order.read','30/minute'):self.assertIn(fact,result['text'])

    def test_unresolved_pr_blocks_review_and_resume_prompts(self):
        data=fixture();row=data['runtime']['tasks']['M1-T1'];row.update(status='review',githubState='unknown',dispatchable=False,
            diagnostic={'status':'blocked','subjectId':'M1-T1','code':'GITHUB_FACT_UNAVAILABLE','missing':'Could not resolve to a PullRequest','source':'orders#42'})
        for role in ('review','resume','bug'):
            result=run(data,"compileTask(DT.tasks[0],"+json.dumps(role)+")")
            self.assertEqual(result['status'],'blocked',role)
            self.assertIn('GITHUB_FACT_UNAVAILABLE',[item['code'] for item in result['diagnostics']])
    def test_mismatched_binding_blocks_review_prompts_with_its_own_code(self):
        data=fixture();row=data['runtime']['tasks']['M1-T1'];row.update(status='review',githubState='unknown',dispatchable=False,
            diagnostic={'status':'blocked','subjectId':'M1-T1','code':'GITHUB_BINDING_MISMATCH','missing':['bound head OID'],'source':'orders#42'})
        result=run(data,"compileTask(DT.tasks[0],'review')")
        self.assertEqual(result['status'],'blocked')
        self.assertIn('GITHUB_BINDING_MISMATCH',[item['code'] for item in result['diagnostics']])
    def test_browser_progress_is_scoped_to_the_checkout(self):
        """本地进度键原先只含项目名：同一项目的各个工作树从磁盘打开时共用一个 localStorage，互相串。"""
        keys=[run(fixture(),"[PKEY,LKEY,BKEY]") for _ in range(2)]
        self.assertEqual(keys[0],keys[1])
        other=fixture();other['pres']['handoff']['docsPath']='D:/work/orders-m1-t2/docs/orders'
        moved=run(other,"[PKEY,LKEY,BKEY]")
        self.assertNotEqual(moved,keys[0])
        self.assertIn('@D:/work/orders-m1-t2/docs/orders/',moved[0])
        self.assertTrue(all(key.startswith('unattended-run/') for key in moved))
    def test_pending_contract_can_dispatch_but_revise_cannot(self):
        data=fixture(); self.assertTrue(run(data,"admission('M1-T1').allowed"))
        data['handoff']['readiness']['M1-T1']['blockers']=['revise']
        self.assertFalse(run(data,"admission('M1-T1').allowed"))
    def test_local_click_cannot_mark_done(self):
        self.assertEqual(run(fixture(),"setSt('M1-T1','done');stOf('M1-T1')"),'todo')
    def test_stale_runtime_blocks_execution(self):
        data=fixture();data['runtime']['status']='stale'
        self.assertFalse(run(data,"admission('M1-T1').allowed"))
    def test_missing_capabilities_blocks_generation(self):
        data=fixture();data['handoff']['contracts']['M1-T1']['context']['capabilities']=[]
        self.assertEqual(run(data,"compileTask(DT.tasks[0],'impl').status"),'blocked')
    def test_resume_before_pr_uses_original_binding(self):
        data=fixture();data['runtime']['tasks']['M1-T1']['status']='doing'
        text=run(data,'buildResume(DT.tasks[0])')
        self.assertIn('D:/fixture/orders-M1-T1',text)
        self.assertIn('uncreated',text)
        self.assertNotIn('gh stack init',text)
    def test_active_path_conflict_blocks_all_dispatch_entries(self):
        data=fixture();second=copy.deepcopy(data['data']['tasks'][0]);second['id']='M1-T2';data['data']['tasks'].append(second)
        data['handoff']['contracts']['M1-T2']=copy.deepcopy(data['handoff']['contracts']['M1-T1'])
        data['handoff']['readiness']['M1-T2']={'ready':True,'blockers':[]};data['handoff']['effectivePaths']['M1-T2']=['src/orders.ts']
        data['runtime']['tasks']['M1-T2']=dict(status='doing',githubState='uncreated',dispatchable=False,binding={})
        result=run(data,"({locked:implLocked('M1-T1'),copy:promptFor('impl','M1-T1'),recommended:dispatchable().map(t=>t.id)})")
        self.assertTrue(result['locked']);self.assertEqual(result['copy'],'');self.assertNotIn('M1-T1',result['recommended'])
    def test_blocked_prediction_has_no_start(self):
        data=fixture();data['runtime']['status']='stale';plan=run(data,'planLanes(2)')
        self.assertEqual(plan['placed'],[]);self.assertEqual(plan['blocked'][0]['id'],'M1-T1');self.assertIsNone(plan['blocked'][0]['start'])
    def test_missing_skill_blocks_every_dispatch_entry(self):
        data=fixture();data['skillAvailability'].pop('gh-stack')
        result=run(data,"({result:compileTask(DT.tasks[0],'impl').status,allowed:admission('M1-T1').allowed,copy:promptFor('impl','M1-T1'),ids:dispatchable().map(t=>t.id)})")
        self.assertEqual(result,{'result':'blocked','allowed':False,'copy':'','ids':[]})
    def test_stale_resume_is_not_copyable(self):
        data=fixture();data['runtime']['status']='stale';data['runtime']['tasks']['M1-T1']['status']='doing'
        self.assertEqual(run(data,"promptFor('resume','M1-T1')"),'')
    def test_frontend_missing_spec_is_blocked(self):
        data=fixture();data['handoff']['contracts']['M1-T1']['context']['capabilities']=['frontend']
        self.assertEqual(run(data,"compileTask(DT.tasks[0],'impl').status"),'blocked')
    def test_landed_audit_does_not_submit_or_merge(self):
        data=fixture();data['runtime']['tasks']['M1-T1'].update(status='done',githubState='MERGED')
        text=run(data,"buildReview(DT.tasks[0])")
        self.assertIn('已落地审计',text)
        actions=text.split('## 本轮动作')[1].split('## 完成证据')[0]
        self.assertNotIn('普通push',actions);self.assertNotIn('授权合并后',actions)
    def test_round_selection_numeric(self):
        data=fixture();data['batchRecords']={'r2':dict(tasks=['M1-T1'],round=2,verdict='open',tests='fail'),'r10':dict(tasks=['M1-T1'],round=10,verdict='clean',tests='pass')}
        self.assertEqual(run(data,'batchRecord(0).round'),10)

if __name__=='__main__': unittest.main()
