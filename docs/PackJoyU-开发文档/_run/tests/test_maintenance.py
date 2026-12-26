"""维护闭环的行为回归：失败不落通过、局部补丁保留无关成果、生产者消费者一致。"""
import argparse
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

# 同一份测试既能住在技能的 tests/（脚本在 ../scripts/），也能被安装进 <docs>/_run/tests/（脚本在 ../）
SCRIPTS = Path(__file__).resolve().parents[1]
if (SCRIPTS / 'scripts').is_dir():
    SCRIPTS = SCRIPTS / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import handoff_contract as hc
import build_docs
import maintain_docs as maintenance
import review


def release_sources():
    """Find the complete matching skill package for checks of references outside the project runtime."""
    if SCRIPTS.name == 'scripts':
        return SCRIPTS.parent
    for agent in ('.agents', '.codex', '.claude'):
        root = Path.home() / agent / 'skills' / 'unattended-run'
        skill = root / 'SKILL.md'
        if skill.is_file() and ('version: "' + hc.VERSION + '"') in skill.read_text(encoding='utf-8-sig'):
            return root
    raise FileNotFoundError('unattended-run ' + hc.VERSION + ' release references are required')


def legacy_fixture(base):
    doc = base / 'docs' / '契约回归'
    from skill_registry import load_catalog
    skill_root = base / '.fixture-skills'
    for name in {item['name'] for item in load_catalog()}:
        source = skill_root / name / 'SKILL.md'
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text('# ' + name + '\nFixture skill for dependency discovery.\n', encoding='utf-8')
    for n, title, _, _ in review.REQUIRED_SECTIONS:
        p = doc / review.SECTION_GROUP[n] / (f'{n:02d}-' + title + '.md')
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('# ' + title + '\n\n本节约束字符串处理的输入、输出与错误分支。所有输入均须显式校验并返回可观察结果。\n', encoding='utf-8')
    (doc/'README.md').write_text('# 回归项目\n按任务契约实施与验收。\n', encoding='utf-8')
    (doc/'02-设计/06-系统架构与模块划分.md').write_text('# 系统架构与模块划分\n\n| ID | 职责 | 依赖 |\n|---|---|---|\n| M1 | 字符串处理 | 无 |\n', encoding='utf-8')
    edges = '| ID | 场景 | 触发 | 期望 | 模块 |\n|---|---|---|---|---|\n'
    for i in range(1,17):
        edges += f'| E-{i:02d} | 空输入{i} | 长度为零 | 返回空字符串 | M1 |\n'
    (doc/'03-质量/13-边界问题与异常处理.md').write_text('# 边界问题与异常处理\n\n'+edges, encoding='utf-8')
    rows = '| ID | 标题 | 模块 | 依赖 | 输入 | 产出 | 验收标准 | 预估 |\n|---|---|---|---|---|---|---|---|\n'
    for i in range(1,4):
        refs = '、'.join(f'E-{j:02d}' for j in range(1,17) if (j-1)%3 == i-1)
        rows += f'| M1-T{i} | 校验第{i}组字符串长度 | M1 | 无 | 固定字符串 | `src/task-{i}.ts` | 1) 空输入返回空字符串（{refs}） 2) 非空输入原样返回 | 1d |\n'
    (doc/'04-执行/19-模块任务拆分.md').write_text('# 模块任务拆分\n\n'+rows,encoding='utf-8')
    (doc/'_run').mkdir()
    hc.write_json(doc/'_run/presentation.json', {'project':'契约回归','handoff':{
        'repo':'regression','stack':'TypeScript','docsPath':'docs/契约回归','skillRoots':[str(skill_root.resolve())],
        'taskPaths':{f'M1-T{i}':[f'src/task-{i}.ts'] for i in range(1,4)}}})
    vault = SCRIPTS/'build_vault.py'
    if not vault.exists():
        vault = SCRIPTS.parents[1]/'obsidian-vault/scripts/build_vault.py'
    shutil.copyfile(vault, doc/'_run/build_vault.py')
    if SCRIPTS.name == '_run':
        # 已安装布局：知识库脚本从被测文档根自己的 _run 取运行模块，夹具要带上同一套。
        for name in hc.read_json(SCRIPTS/'tool-version.json')['files']:
            if '/' not in name and name.endswith(('.py', '.js', '.json', '.css')) and not (doc/'_run'/name).exists():
                shutil.copyfile(SCRIPTS/name, doc/'_run'/name)
    return doc


def fixture(base):
    """Current schema fixture; legacy_fixture is reserved for explicit migration tests."""
    doc = legacy_fixture(base)
    presentation = hc.read_json(doc / '_run/presentation.json')
    presentation['schemaVersion'] = 2
    for number, kind in ((7, 'routes'), (11, 'pages')):
        section = hc.source_file(doc, number)[0]
        section.write_text(section.read_text(encoding='utf-8') + '\n```entry-declarations\n' + json.dumps({'schemaVersion': 2, kind: []}, ensure_ascii=False) + '\n```\n', encoding='utf-8')
    presentation['handoff'].update(capabilities=['types'], mainBranch='main', branchPrefix='task/', wrapupGate=True, vibehub={'enabled': False}, calibration={'enabled': False},
                                   taskSkills={}, ruleRegistry=[])
    hc.write_json(doc / '_run/presentation.json', presentation)
    hc.write_json(doc / '_run/task-contracts.json', {'schemaVersion': 2, 'tasks': {
        f'M1-T{index}': {'capabilities': ['types'], 'ruleIds': [], 'stage': 'integration'} for index in range(1, 4)}})
    hc.write_json(doc / '_run/project-config.json', {'schemaVersion': 2,
                  'projectRoot': str(Path(base).resolve()), 'docsRoot': str(doc.resolve())})
    from workflow_data import control_ignore_changes
    for path, content in control_ignore_changes(doc).items():
        path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(content)
    return doc


def update_definitions(doc, updates):
    current = hc.read_json(doc / '_run/task-contracts.json')
    for task, fields in updates.items():
        current['tasks'].setdefault(task, {'capabilities': ['types'], 'ruleIds': [], 'stage': 'integration'}).update(fields)
    hc.write_json(doc / '_run/task-contracts.json', current)


def runtime_fixture(doc, states, main_reviews=()):
    """Recorded GitHub query fixtures for projection tests; no live GitHub proof is claimed."""
    import uuid
    import workflow_state
    analysis = maintenance.state(doc)[1]
    bindings = workflow_state.stored_bindings(doc)
    intents = hc.read_json(doc / '_run/task-intents.json', {'schemaVersion': 2, 'tasks': {}})
    prior = workflow_state.read_runtime(doc)
    all_states = {task: value['status'] for task, value in prior.get('tasks', {}).items()}
    all_states.update(states)
    for index, (task, status) in enumerate(sorted(all_states.items()), 1):
        binding = {'taskId': task, 'repository': 'fixture/repo', 'worktree': '.', 'branch': 'task/' + task,
                   'setupState': 'ready', 'contractHash': analysis['contracts'][task]['hash'],
                   'prState': 'created' if status in ('done', 'review', 'waiting_merge') else 'uncreated',
                   'head': str(index) * 40}
        if binding['prState'] == 'created':
            binding['pr'] = 40 + index
        bindings['tasks'][task] = binding
        if status in ('doing', 'review'):
            intents['tasks'][task] = status
        else:
            intents['tasks'].pop(task, None)
    from workflow_data import digest
    proofs = {'schemaVersion': 2, 'tasks': {}}
    for task, identity in bindings['tasks'].items():
        head = identity.pop('head')
        review_root = str(doc.parents[1])
        if task in main_reviews:
            identity['baseBranch'] = 'main'
        proofs['tasks'][task] = {'head': 'c' * 40 if task in main_reviews else head, 'remoteHead': head if identity['prState'] == 'created' else None, 'contractHash': identity['contractHash'],
            'bindingHash': workflow_state.identity_hash(identity), 'purpose': 'fixture', 'verificationId': 'fixture', 'stack': None,
            'checkoutRole': 'main' if task in main_reviews else 'task', 'checkoutRoot': review_root, 'checkoutBranch': 'main' if task in main_reviews else identity['branch']}
    workflow_state.write_bindings(doc, bindings)
    hc.write_json(doc / '_run/task-heads.json', proofs)
    hc.write_json(doc / '_run/task-intents.json', intents)
    def query(binding):
        status = all_states[binding['taskId']]
        return {'number': binding['pr'], 'state': 'MERGED' if status == 'done' else 'OPEN',
                'headRefOid': binding['remoteHead'], 'headRefName': binding['branch'],
                'mergeCommit': {'oid': 'f' * 40} if status == 'done' else None,
                'mergeQueueEntry': {'id': 'fixture-queue-entry'} if status == 'waiting_merge' else None,
                'url': 'https://github.com/fixture/repo/pull/' + str(binding['pr'])}
    return workflow_state.refresh_runtime(doc, 'fixture-' + uuid.uuid4().hex, query=query)


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='skill-contract-')
        self.doc = fixture(Path(self.temp.name))
        self.addCleanup(self.temp.cleanup)

    def run_build(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return maintenance.build(self.doc)

    def state(self):
        return maintenance.state(self.doc)[1]

    def verify_task(self, task='M1-T1', patch_id=None):
        item={'scope':'task-contract','tasks':{task:{'contractHash':self.state()['contracts'][task]['hash'],
              'verdict':'pass','evidence':['19 节任务条款与输入/范围/测试阶段已逐项核对；回归样例。']}}}
        path=self.doc/'_run/real-evidence.json';hc.write_json(path,item)
        with contextlib.redirect_stdout(io.StringIO()):
            return maintenance.verify(self.doc,argparse.Namespace(task=task,evidence=str(path),patch=patch_id))

    def begin(self):
        with contextlib.redirect_stdout(io.StringIO()):
            maintenance.begin(self.doc,argparse.Namespace(task='M1-T1',patch='P1',pr='42',reason='保留既定行为，修正任务标题'))

    def test_real_structure_and_normal_task_pass(self):
        self.assertEqual(self.run_build().count(review.BLOCK),0)
        self.assertFalse(hc.readiness(self.doc,self.state())['M1-T1']['ready'])
        self.assertEqual(self.verify_task(),0)
        self.assertTrue(hc.readiness(self.doc,self.state())['M1-T1']['ready'])
        self.assertEqual(hc.stale_reasons(self.doc),[])

    def test_invalid_evidence_never_writes_pass(self):
        self.run_build()
        path=self.doc/'_run/fake.json';hc.write_json(path,{'scope':'task-contract','tasks':{'M1-T1':{
          'contractHash':'wrong-version','verdict':'pass','evidence':['claim']}}})
        with self.assertRaises(ValueError):
            maintenance.verify(self.doc,argparse.Namespace(task='M1-T1',evidence=str(path),patch=None))
        self.assertFalse((self.doc/'_run/task-reviews.json').exists())

    def test_evidence_without_a_locator_never_writes_pass(self):
        """契约哈希对得上，但证据只是一句「已核对」：指不到文件、章节、条目或命令结果，不登记。"""
        self.run_build()
        current=self.state()['contracts']['M1-T1']['hash']
        path=self.doc/'_run/vague.json'
        for vague in ('已核对', 'checked', 'looks good to me'):
            hc.write_json(path,{'scope':'task-contract','tasks':{'M1-T1':{'contractHash':current,'verdict':'pass','evidence':[vague]}}})
            with self.assertRaisesRegex(ValueError,'每条证据要指到可核对的位置'):
                maintenance.verify(self.doc,argparse.Namespace(task='M1-T1',evidence=str(path),patch=None))
        self.assertFalse((self.doc/'_run/task-reviews.json').exists())
        for located in ('src/orders.ts:42 返回 404', '13 节 E-01 与 19 节 M1-T1 验收逐条对应', 'npm test 退出码 0', 'https://example.test/run/1'):
            self.assertTrue(hc.evidence_located(located), located)

    def test_batch_verify_checks_every_task_before_writing_and_builds_once(self):
        self.run_build()
        contracts=self.state()['contracts']
        items={tid:{'contractHash':contracts[tid]['hash'],'verdict':'pass',
                    'evidence':['19 节任务条款与当前契约已核对。']} for tid in ('M1-T1','M1-T2')}
        path=self.doc/'_run/batch-evidence.json'
        items['M1-T2']['contractHash']='wrong-version'
        hc.write_json(path,{'scope':'task-contract','tasks':items})
        args=argparse.Namespace(task=None,tasks='M1-T1,M1-T2',evidence=str(path),patch=None)
        with self.assertRaises(ValueError):
            maintenance.verify(self.doc,args)
        self.assertFalse((self.doc/'_run/task-reviews.json').exists())
        items['M1-T2']['contractHash']=contracts['M1-T2']['hash']
        hc.write_json(path,{'scope':'task-contract','tasks':items})
        with patch.object(maintenance,'build',wraps=maintenance.build) as build_once:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(maintenance.verify(self.doc,args),0)
            build_once.assert_called_once_with(self.doc,{'M1-T1','M1-T2'})
        ready=hc.readiness(self.doc,self.state())
        self.assertTrue(ready['M1-T1']['ready'])
        self.assertTrue(ready['M1-T2']['ready'])
        self.assertFalse(ready['M1-T3']['ready'])
        self.assertEqual(hc.stale_reasons(self.doc),[])

    def test_unknown_patch_does_not_write_pass(self):
        self.run_build()
        with self.assertRaises(ValueError):self.verify_task(patch_id='missing')
        self.assertFalse((self.doc/'_run/task-reviews.json').exists())

    def test_local_patch_preserves_other_tasks_and_pr(self):
        self.run_build();self.verify_task('M1-T2');self.begin()
        other=self.doc/'图谱/任务/M1-T2.md'
        text=other.read_text(encoding='utf-8').replace('<!-- notes:begin -->','<!-- notes:begin -->\n保留人工沉淀')
        other.write_text(text,encoding='utf-8');before=(other.read_bytes(),other.stat().st_mtime_ns)
        html_time=(self.doc/'index.html').stat().st_mtime_ns
        src=self.doc/'04-执行/19-模块任务拆分.md'
        src.write_text(src.read_text(encoding='utf-8').replace('校验第1组字符串长度','校验第一组字符串长度'),encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(maintenance.sync(self.doc,argparse.Namespace(patch='P1')),0)
        rec=hc.read_json(self.doc/'_run/patches/P1.json')
        self.assertEqual(rec['affected'],['M1-T1']);self.assertEqual(rec['pr'],'42')
        self.assertIn('04-执行/19-模块任务拆分.md',rec['sourceChanges'])
        self.assertIn('校验第1组字符串长度',rec['sourceChanges']['04-执行/19-模块任务拆分.md']['before'])
        self.assertIn('校验第一组字符串长度',rec['sourceChanges']['04-执行/19-模块任务拆分.md']['after'])
        self.assertEqual((other.read_bytes(),other.stat().st_mtime_ns),before)
        self.assertEqual((self.doc/'index.html').stat().st_mtime_ns,html_time)
        self.assertTrue(hc.readiness(self.doc,self.state())['M1-T2']['ready'])
        self.assertEqual(self.verify_task(patch_id='P1'),0)
        self.assertEqual(hc.read_json(self.doc/'_run/patches/P1.json')['status'],'verified')
        self.assertIn('原 PR：42',(self.doc/'_run/patches/P1.md').read_text(encoding='utf-8'))

    def test_noop_build_preserves_generated_bytes_and_mtime(self):
        self.run_build()
        names=['index.html','docs-data.js','_run/dispatch.json','_MOC.md','图谱/任务/M1-T2.md']
        before={n:((self.doc/n).read_bytes(),(self.doc/n).stat().st_mtime_ns) for n in names}
        self.run_build()
        self.assertEqual(before,{n:((self.doc/n).read_bytes(),(self.doc/n).stat().st_mtime_ns) for n in names})

    def test_paths_and_missing_provider_are_blocked(self):
        pres=hc.read_json(self.doc/'_run/presentation.json');pres['handoff']['taskPaths']['M1-T1']=[]
        hc.write_json(self.doc/'_run/presentation.json',pres)
        spec={'schemaVersion':2,'tasks':{'M1-T1':{'requires':[{'task':'M1-T3','capability':'storage'}],
              'outputPaths':['src/new.ts']},'M1-T3':{'provides':['storage']}}}
        update_definitions(self.doc, spec['tasks'])
        codes={x['code'] for x in self.state()['issues']}
        self.assertTrue({'H04','H05','H08'} <= codes)

    def test_future_consumer_not_a_dependency_and_shared_paths_consistent(self):
        src=self.doc/'04-执行/19-模块任务拆分.md'
        src.write_text(src.read_text(encoding='utf-8').replace('`src/task-1.ts`','`src/task-1.ts`，后由 M1-T3 消费'),encoding='utf-8')
        update_definitions(self.doc, {'M1-T1':{'supportPaths':['src/shared.ts']},'M1-T2':{'supportPaths':['src/shared.ts']}})
        checked=self.state();self.assertFalse(any(i['code']=='H05' for i in checked['issues']))
        runtime_fixture(self.doc, {'M1-T1':'todo', 'M1-T2':'todo', 'M1-T3':'todo'})
        self.run_build()
        payload=hc.read_json(self.doc/'_run/dispatch.json')
        self.assertIn('src/shared.ts',payload['tasks']['M1-T1']['implementation'])
        self.assertIn('src/shared.ts',payload['tasks']['M1-T1']['review'])
        self.assertEqual(checked['effectivePaths']['M1-T1'][-1],'src/task-1.ts')

    def test_glob_scope_rejected_instead_of_silently_ignored(self):
        pres=hc.read_json(self.doc/'_run/presentation.json');pres['handoff']['taskPaths']['M1-T1']=['packages/*/src/']
        hc.write_json(self.doc/'_run/presentation.json',pres)
        self.assertTrue(any(i['code']=='H03' for i in self.state()['issues']))

    def test_fingerprint_includes_edge_path_and_architecture_not_mtime(self):
        original=self.state()['contracts']['M1-T1']['hash']
        edge=self.doc/'03-质量/13-边界问题与异常处理.md'
        edge.write_text(edge.read_text(encoding='utf-8').replace('返回空字符串','返回明确空结果',1),encoding='utf-8')
        new=self.state()['contracts']['M1-T1']['hash'];self.assertNotEqual(new,original)
        other=self.state()['contracts']['M1-T2']['hash']
        edge.touch();self.assertEqual(self.state()['contracts']['M1-T2']['hash'],other)
        pres=hc.read_json(self.doc/'_run/presentation.json');pres['handoff']['taskPaths']['M1-T1'].append('test/task-1.test.ts')
        hc.write_json(self.doc/'_run/presentation.json',pres);self.assertNotEqual(self.state()['contracts']['M1-T1']['hash'],new)
        new=self.state()['contracts']['M1-T1']['hash']
        pres['handoff']['ruleRegistry']=[{'id':'type-layer','roles':['impl','review'],'action':'validate','text':'输入处理只能调用字符串层', 'capabilities':['types'],
            'source':{'path':'_run/presentation.json','block':'handoff.stack','version':hc.digest(pres['handoff']['stack'])}}]
        hc.write_json(self.doc/'_run/presentation.json',pres)
        update_definitions(self.doc, {'M1-T1':{'ruleIds':['type-layer']}})
        self.assertNotEqual(self.state()['contracts']['M1-T1']['hash'],new)

    def test_missing_or_deleted_source_and_products_detected(self):
        self.run_build()
        (self.doc/'01-约束/05-技术栈.md').unlink();(self.doc/'_run/dispatch.json').unlink()
        reasons=hc.stale_reasons(self.doc)
        self.assertTrue(any('源已变更或删除' in s for s in reasons))
        self.assertTrue(any('dispatch.json' in s for s in reasons))

    def test_failed_sync_recovers_same_patch_without_restarting(self):
        self.run_build();self.begin()
        with patch.object(maintenance,'build',side_effect=ValueError('simulated interrupted build')):
            with self.assertRaises(ValueError):maintenance.sync(self.doc,argparse.Namespace(patch='P1'))
        self.assertEqual(hc.read_json(self.doc/'_run/patches/P1.json')['status'],'prepared')
        self.assertEqual(hc.read_json(self.doc/'_run/transactions/sync-P1.json')['status'],'failed')
        with contextlib.redirect_stdout(io.StringIO()):maintenance.sync(self.doc,argparse.Namespace(patch='P1'))
        self.assertEqual(hc.read_json(self.doc/'_run/patches/P1.json')['status'],'synced')

    def test_existing_patch_cannot_be_reused_for_another_pr(self):
        self.begin()
        with self.assertRaises(ValueError):
            maintenance.begin(self.doc,argparse.Namespace(task='M1-T1',patch='P1',pr='99',reason='different'))
        with self.assertRaises(ValueError):maintenance.patch_path(self.doc,'../outside')

    def test_primitive_needs_integration_owner_and_capabilities_unique(self):
        update_definitions(self.doc, {'M1-T1':{'stage':'primitive','provides':['shared']},'M1-T2':{'provides':['shared']}})
        codes={i['code'] for i in self.state()['issues']}
        self.assertTrue({'H02','H09'} <= codes)

    def test_browser_core_export_and_review_override(self):
        runtime_fixture(self.doc, {'M1-T1':'review'})
        self.run_build()
        src=(self.doc/'docs-data.js').read_text(encoding='utf-8')
        payload=json.loads(src[len('window.DOCS = '):].strip().rstrip(';'))
        # 已编译的提示词只存在 dispatch.json 里；阅读器用同一份数据和同一个引擎自己编译，两边逐字相同。
        dispatch=hc.read_json(self.doc/'_run/dispatch.json')['tasks']
        self.assertNotIn('dispatch',payload);self.assertNotIn('dispatchBatches',payload)
        self.assertIn('首次代码审查',dispatch['M1-T1']['review'])
        self.assertNotIn('gh stack init',dispatch['M1-T1']['resume'])
        core=build_docs.HTML[build_docs.HTML.index('var HO = PR.handoff || {};'):build_docs.HTML.index('C.metrics = function(){')]
        code="""const vm=require('node:vm'),fs=require('node:fs');const x=JSON.parse(fs.readFileSync(0,'utf8'));
const c={D:x.payload,DT:x.payload.data,PR:x.payload.pres,window:{PROGRESS:{'M1-T1':'review'},MAINTENANCE:{pendingTasks:[],needsReview:[]}},localStorage:{getItem:()=>JSON.stringify({'M1-T1':'done'})},esc:String};
vm.createContext(c);vm.runInContext(x.core,c);console.log(JSON.stringify({state:c.stOf('M1-T1'),locked:c.implLocked('M1-T1'),review:c.buildReview(c.taskById('M1-T1'))}));"""
        run=subprocess.run(['node','-e',code],input=json.dumps({'payload':payload,'core':core}),text=True,encoding='utf-8',capture_output=True,check=True)
        result=json.loads(run.stdout)
        self.assertEqual(result['state'],'review');self.assertTrue(result['locked'])
        self.assertEqual(result['review'],dispatch['M1-T1']['review'])


    def test_pending_patch_prevents_landing_without_mutating_note(self):
        self.run_build();self.verify_task();self.begin()
        note=self.doc/'图谱/任务/M1-T1.md';before=note.read_bytes()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(build_docs.mark_landed(str(self.doc),['M1-T1']),1)
        self.assertEqual(note.read_bytes(),before)

    def test_verified_local_patch_can_land_and_clear_revalidation(self):
        self.run_build();self.verify_task()
        runtime_fixture(self.doc, {'M1-T1':'done'})
        self.run_build()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(build_docs.mark_landed(str(self.doc),['M1-T1']),0)
        self.begin()
        src=self.doc/'04-执行/19-模块任务拆分.md'
        src.write_text(src.read_text(encoding='utf-8').replace('校验第1组字符串长度','校验第一组字符串长度'),encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):maintenance.sync(self.doc,argparse.Namespace(patch='P1'))
        self.assertIn('M1-T1',hc.read_json(self.doc/'_run/revalidation.json'))
        self.verify_task(patch_id='P1')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(build_docs.mark_landed(str(self.doc),['M1-T1']),0)
        self.assertIn('M1-T1',hc.read_json(self.doc/'_run/revalidation.json'))
        # 笔记入库，运行时状态不入库：落地不改笔记。
        self.assertNotRegex((self.doc/'图谱/任务/M1-T1.md').read_text(encoding='utf-8'),r'(?m)^(status|runtime_source):')

    def test_installer_preserves_source_and_backs_up_old_runtime(self):
        import install_project
        original={str(p):p.read_bytes() for p in self.doc.glob('*/*.md') if p.parent.name!='_run'}
        old=self.doc/'_run/review.py';old.write_text('# previous tool',encoding='utf-8')
        with contextlib.redirect_stdout(io.StringIO()):
            changed=install_project.install(self.doc)
        self.assertIn('review.py',changed)
        self.assertTrue(list((self.doc/'_run/tool-backups').glob('*/review.py')))
        self.assertEqual(original,{str(p):p.read_bytes() for p in self.doc.glob('*/*.md') if p.parent.name!='_run'})
        run=subprocess.run([sys.executable,'-B',str(self.doc/'_run/maintain_docs.py'),str(self.doc),'build'],
                           capture_output=True,text=True,encoding='utf-8',timeout=180)
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        self.assertEqual(hc.stale_reasons(self.doc),[])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(install_project.install(self.doc),[])

    def test_deleted_provider_blocks_input_not_unrelated_task(self):
        data,_=maintenance.state(self.doc)
        data['tasks'][0]['input']='M9-T99 的已完成产出'
        checked=hc.analyze(self.doc,data['tasks'],hc.read_json(self.doc/'_run/presentation.json'),data['edges'])
        self.assertTrue(any(i['code']=='H05' and i['taskIds']==['M1-T1'] for i in checked['issues']))
        self.assertFalse(any('M1-T2' in i.get('taskIds',[]) for i in checked['issues']))

    def contracts_with_consumer(self, edit=None, presentation=None):
        """M1-T2 以 M1-T1 为前置；edit 改任务表，presentation 改项目配置。"""
        data,_=maintenance.state(self.doc);pres=hc.read_json(self.doc/'_run/presentation.json')
        data['tasks'][1]['deps']=['M1-T1'];data['tasks'][1]['input']='M1-T1 产出'
        if edit:edit(data['tasks'])
        if presentation:presentation(pres)
        return hc.analyze(self.doc,data['tasks'],pres,data['edges'])['contracts']

    def test_provider_change_propagates_but_unrelated_task_does_not(self):
        """上游改验收文字而对外面不变：只有它自己的契约变。2.0.x 的算法会让整棵子树一起变。"""
        before=self.contracts_with_consumer()
        self.assertEqual(before['M1-T2']['suppliers'],['M1-T1'])
        after=self.contracts_with_consumer(lambda tasks:tasks[0].update(accept=tasks[0]['accept']+' 增加已确认的输出约束'))
        self.assertNotEqual(before['M1-T1']['hash'],after['M1-T1']['hash'])
        self.assertEqual(before['M1-T2']['hash'],after['M1-T2']['hash'])
        self.assertNotEqual(before['M1-T2']['legacyHash'],after['M1-T2']['legacyHash'])
        self.assertEqual(before['M1-T3']['hash'],after['M1-T3']['hash'])

    def test_supplier_surface_change_reaches_direct_consumers_only(self):
        before=self.contracts_with_consumer()
        update_definitions(self.doc,{'M1-T1':{'provides':['string-length']}})
        after=self.contracts_with_consumer()
        self.assertNotEqual(before['M1-T1']['hash'],after['M1-T1']['hash'])
        self.assertNotEqual(before['M1-T2']['hash'],after['M1-T2']['hash'])
        self.assertEqual(before['M1-T3']['hash'],after['M1-T3']['hash'])

    def test_presentation_only_changes_keep_every_contract_hash(self):
        before=self.contracts_with_consumer()
        def retitle(tasks):
            tasks[0].update(title=tasks[0]['title']+'（改名）',est=tasks[0]['est']+0.5)
        def rename(pres):
            pres.update(project='改了名的项目');pres['handoff'].update(stack='TypeScript + Redis',mainBranch='trunk')
        after=self.contracts_with_consumer(retitle,rename)
        for task in before:
            self.assertEqual(before[task]['hash'],after[task]['hash'],task)
            self.assertNotEqual(before[task]['packageHash'],after[task]['packageHash'],task)

    def test_review_recorded_with_the_old_hash_requires_migration_then_stays_valid(self):
        self.run_build()
        contracts=self.state()['contracts']
        legacy,current=contracts['M1-T1']['legacyHash'],contracts['M1-T1']['hash']
        self.assertNotEqual(legacy,current)
        hc.write_json(self.doc/'_run/task-reviews.json',{'M1-T1':{'contractHash':legacy,'verdict':'pass','evidence':['19 节 M1-T1 逐条核对']}})
        with self.assertRaisesRegex(ValueError,'HASH_MIGRATION_REQUIRED'):
            hc.readiness(self.doc,self.state())
        hc.write_json(self.doc/'_run/task-reviews.json',{'M1-T1':{'contractHash':current,'verdict':'pass','evidence':['19 节 M1-T1 逐条核对']}})
        self.assertTrue(hc.readiness(self.doc,self.state())['M1-T1']['ready'])

    def test_tracked_patch_record_names_its_baseline_by_hashes(self):
        """补丁记录原先内嵌整份派发包和全部源文档原文，逐个补丁提交进仓库。完整基线现在只留在本机。"""
        self.run_build();self.begin()
        record=hc.read_json(self.doc/'_run/patches/P1.json')
        for key in ('baseline','baselineDispatch','sourceContents'):self.assertNotIn(key,record)
        self.assertEqual(sorted(record['baselineHashes']),['M1-T1','M1-T2','M1-T3'])
        self.assertLess((self.doc/'_run/patches/P1.json').stat().st_size,4000)
        local=self.doc/'_run/patch-baselines/P1.json'
        self.assertIn('baselineDispatch',hc.read_json(local))
        import workflow_data
        self.assertIn('patch-baselines/',workflow_data.LOCAL_CONTROL)
        local.unlink()
        with self.assertRaisesRegex(ValueError,'PATCH_BASELINE_MISSING'):
            maintenance.patch_baseline(self.doc,record)

    def test_compact_rewrites_old_records_only_when_named(self):
        self.run_build()
        analysis=self.state()
        old={'schemaVersion':2,'id':'OLD','task':'M1-T1','status':'verified','baseline':analysis,
             'baselineDispatch':hc.read_json(self.doc/'_run/dispatch.json'),'sourceContents':{'a.md':'x'*4000},'affected':['M1-T1']}
        path=self.doc/'_run/patches/OLD.json';hc.write_json(path,old)
        before=path.read_bytes()
        archive=self.doc/'_run/control-archive/M1-T1/a1.json'
        hc.write_json(archive,{'schemaVersion':2,'recordId':'a1','taskId':'M1-T1','files':{
            '_run/task-heads.json':{'sha256':'h','base64':'e30='},'_run/transactions/x.json':{'sha256':'t','base64':'eA=='*500}}})
        def run(**options):
            args=argparse.Namespace(transactions=False,patches=False,archives=False,transaction=None);args.__dict__.update(options)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                maintenance.compact(self.doc,args)
            return json.loads(out.getvalue())
        with self.assertRaisesRegex(ValueError,'--transaction'):run(patches=True)
        self.assertEqual(path.read_bytes(),before)
        self.assertIn('transactions',run(transactions=True))
        self.assertEqual(path.read_bytes(),before)
        result=run(patches=True,archives=True,transaction='compact-1')
        self.assertEqual(sorted(row['path'] for row in result['rewritten']),['_run/control-archive/M1-T1/a1.json','_run/patches/OLD.json'])
        self.assertGreater(result['bytesSaved'],4000)
        slim=hc.read_json(path)
        self.assertEqual(slim['compactedFrom'],hc.digest(before))
        self.assertNotIn('sourceContents',slim)
        self.assertEqual(sorted(hc.read_json(archive)['files']),['_run/task-heads.json'])

    def test_project_written_by_2_0_migrates_and_keeps_its_valid_records(self):
        """2.0.x 留下的项目：旧算法的契约哈希、绑定里的绝对路径和 mainWorktree、绝对的 docsPath。
        不迁移时读取返回迁移命令；迁移后记录仍然有效，入库文件里没有本机路径。"""
        import workflow_data, workflow_state
        self.run_build();self.verify_task('M1-T1')
        runtime_fixture(self.doc,{'M1-T1':'review'})
        project=self.doc.parents[1]
        presentation=hc.read_json(self.doc/'_run/presentation.json')
        relative_docs=presentation['handoff']['docsPath']
        presentation['handoff']['docsPath']=str(self.doc)
        hc.write_json(self.doc/'_run/presentation.json',presentation)
        legacy={task:contract['legacyHash'] for task,contract in self.state()['contracts'].items()}
        reviews=hc.read_json(self.doc/'_run/task-reviews.json');reviews['M1-T1']['contractHash']=legacy['M1-T1']
        hc.write_json(self.doc/'_run/task-reviews.json',reviews)
        bindings=workflow_state.stored_bindings(self.doc)
        for task,identity in bindings['tasks'].items():
            identity.update(worktree=str(project),mainWorktree=str(project),contractHash=legacy[task])
        shutil.rmtree(self.doc/'_run/task-bindings')
        hc.write_json(self.doc/'_run/task-bindings.json',bindings)
        heads=hc.read_json(self.doc/'_run/task-heads.json')
        for task,proof in heads['tasks'].items():
            proof.update(contractHash=legacy[task],bindingHash='computed-by-2.0',stackHeads={});del proof['stack']
        hc.write_json(self.doc/'_run/task-heads.json',heads)
        code_review={'schemaVersion':2,'records':[{'recordId':'r1','taskId':'M1-T1','contractHash':legacy['M1-T1'],'head':heads['tasks']['M1-T1']['head'],
            'round':1,'verdict':'pass','reworkItems':[],'evidence':['tests/test_fixture.py:1 exit 0']}]}
        hc.write_json(self.doc/'_run/code-reviews.json',code_review)
        stored_review=(self.doc/'_run/code-reviews.json').read_bytes()

        with self.assertRaisesRegex(ValueError,'HASH_MIGRATION_REQUIRED'):
            hc.readiness(self.doc,self.state())
        with self.assertRaisesRegex(ValueError,'BINDINGS_MIGRATION_REQUIRED'):
            workflow_state.read_identities(self.doc)

        result=workflow_data.migrate_project(self.doc,project,'to-2-1')
        current=self.state()['contracts']['M1-T1']['hash']
        self.assertNotEqual(current,legacy['M1-T1'])
        self.assertEqual(result['layout']['docsPath'],{'from':str(self.doc),'to':relative_docs})
        self.assertEqual(result['layout']['bindings']['M1-T1'],{'from':str(project),'to':'.'})
        self.assertEqual(result['layout']['contractHashes'],{'mapped':['M1-T1','M1-T2','M1-T3'],'reviewsUpdated':['M1-T1']})
        self.assertFalse((self.doc/'_run/task-bindings.json').exists())
        self.assertEqual(result['layout']['taskBindings']['tracked'],['M1-T1'])
        # 发布不能删除文件，删除旧文件是迁移的最后一步。进程死在两步之间会留下新旧并存；用同一个事务重跑补做删除。
        import base64
        (self.doc/'_run/task-bindings.json').write_bytes(base64.b64decode(result['removed']['_run/task-bindings.json']['base64']))
        with self.assertRaisesRegex(ValueError,'BINDINGS_HALF_MIGRATED'):
            workflow_state.read_identities(self.doc)
        with self.assertRaisesRegex(ValueError,'BINDINGS_HALF_MIGRATED'):
            workflow_data.migrate_project(self.doc,project,'another-transaction')
        self.assertEqual(workflow_data.migrate_project(self.doc,project,'to-2-1')['status'],'committed')
        self.assertFalse((self.doc/'_run/task-bindings.json').exists())
        stored=hc.read_json(self.doc/'_run/task-bindings/M1-T1.json')
        self.assertEqual((stored['worktree'],stored['contractHash'],'mainWorktree' in stored),('.',current,False))
        for name in ('_run/task-bindings/M1-T1.json','_run/contract-hash-migrations.json'):
            self.assertNotIn(project.name,(self.doc/name).read_text(encoding='utf-8'),name)
        tracked=hc.read_json(self.doc/'_run/presentation.json')['handoff']
        self.assertEqual(tracked['docsPath'],relative_docs)
        self.assertFalse([root for root in tracked.get('skillRoots',[]) if hc.absolute_notation(root)])
        import stage
        usable=stage.handoff(stage.load_pres(self.doc))['skillRoots']
        self.assertTrue(any(Path(root).expanduser().is_dir() for root in usable),usable)
        self.assertTrue(hc.readiness(self.doc,self.state())['M1-T1']['ready'])
        self.assertEqual((self.doc/'_run/code-reviews.json').read_bytes(),stored_review)
        self.assertEqual(workflow_state.read_code_reviews(self.doc)['records'][0]['contractHash'],current)
        resolved,_=workflow_state._inputs(self.doc)
        self.assertEqual((resolved['tasks']['M1-T1']['worktree'],resolved['tasks']['M1-T1']['contractHash']),(str(project.resolve()),current))
        self.assertEqual(workflow_data.migrate_project(self.doc,project,'to-2-1')['status'],'committed')
        target=Path(self.temp.name)/'draft.json'
        with contextlib.redirect_stdout(io.StringIO()) as out:
            maintenance.migrate(self.doc,argparse.Namespace(root=project,transaction=None,input=None,draft_input=str(target)))
        self.assertIsNone(json.loads(out.getvalue())['draft'])
        self.assertFalse(target.exists())

    def test_patch_begun_before_2_1_compares_with_the_old_algorithm(self):
        """旧补丁记录内嵌的基线是旧算法的哈希。直接和新哈希比，每个任务都会被判成变了。"""
        self.run_build();self.begin()
        path=self.doc/'_run/patches/P1.json'
        record=hc.read_json(path)
        snapshot=hc.read_json(self.doc/'_run/patch-baselines/P1.json')
        old=snapshot['baseline']
        for contract in old['contracts'].values():
            contract['hash']=contract.pop('legacyHash');contract.pop('packageHash');contract.pop('suppliers')
        for key in ('baselineHashes','baselineSourceVersion','baselineDispatchHash'):record.pop(key)
        record.update(baseline=old,baselineDispatch=snapshot['baselineDispatch'],sourceContents=snapshot['sourceContents'])
        hc.write_json(path,record);(self.doc/'_run/patch-baselines/P1.json').unlink()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(maintenance.sync(self.doc,argparse.Namespace(patch='P1')),0)
        self.assertEqual(hc.read_json(path)['affected'],['M1-T1'])

    def test_invalid_contract_types_rejected_without_traceback(self):
        hc.write_json(self.doc/'_run/task-contracts.json',{'tasks':{'M1-T1':{'requires':7}}})
        with self.assertRaises(ValueError):self.state()
        report=review.review(str(self.doc))
        self.assertTrue(any(i['code']=='H00' for i in report.items))


    def test_review_record_changed_outside_sync_invalidates_outputs(self):
        self.run_build();self.verify_task()
        records=hc.read_json(self.doc/'_run/task-reviews.json')
        records['M1-T1']['verdict']='revise'
        hc.write_json(self.doc/'_run/task-reviews.json',records)
        self.assertTrue(any('task-reviews.json' in s for s in hc.stale_reasons(self.doc)))
        self.assertFalse(hc.readiness(self.doc,self.state())['M1-T1']['ready'])


    def test_real_git_branch_mismatch_does_not_update_patch(self):
        base=self.doc.parents[1]
        subprocess.run(['git','init',str(base)],check=True,capture_output=True)
        subprocess.run(['git','-C',str(base),'symbolic-ref','HEAD','refs/heads/task/M1-T1'],check=True,capture_output=True)
        self.begin()
        baseline=(self.doc/'_run/patches/P1.json').read_bytes()
        subprocess.run(['git','-C',str(base),'switch','--orphan','task/other'],check=True,capture_output=True)
        with self.assertRaises(ValueError):maintenance.sync(self.doc,argparse.Namespace(patch='P1'))
        self.assertEqual((self.doc/'_run/patches/P1.json').read_bytes(),baseline)

    def test_first_review_is_contract_only_without_code_pr(self):
        runtime_fixture(self.doc, {'M1-T1':'todo'})
        self.run_build()
        src=(self.doc/'docs-data.js').read_text(encoding='utf-8')
        payload=json.loads(src[len('window.DOCS = '):].strip().rstrip(';'))
        core=build_docs.HTML[build_docs.HTML.index('var HO = PR.handoff || {};'):build_docs.HTML.index('C.metrics = function(){')]
        js="""const vm=require('node:vm'),fs=require('node:fs');const x=JSON.parse(fs.readFileSync(0,'utf8'));
const c={D:x.payload,DT:x.payload.data,PR:x.payload.pres,window:{PROGRESS:{}},localStorage:{getItem:()=>null},esc:String};
vm.createContext(c);vm.runInContext(x.core,c);console.log(JSON.stringify({prompt:c.promptFor('review','M1-T1'),implementation:c.promptFor('impl','M1-T1')}));"""
        run=subprocess.run(['node','-e',js],input=json.dumps({'payload':payload,'core':core}),text=True,encoding='utf-8',capture_output=True,check=True)
        actual=json.loads(run.stdout)
        self.assertIn('契约预审',actual['prompt'])
        self.assertNotIn('gh stack submit',actual['prompt'])
        # 1.2.0：契约待语义复核不再锁「实施」——无前置的任务未复核也能派，复核在审查阶段登记
        self.assertIn('首次实施',actual['implementation'])


if __name__ == '__main__':unittest.main()
