"""1.8.0 回归：页面入口与死接线、vibehub 接入。

起因是 renwudiaoduqi：任务列表页与落地清单页注册了路由却没有界面入口，停止按钮的 onStop 在生产装配处
没人传，验收只写「逐条 navigateTo() 断言渲染」，e2e 用 page.goto 直达、只断言控件可见。1.8.0 让前端任务的
提示词要求点击可达的入口证据、审查把「接线实效」列为阻断，批次收口与查全项目 bug 多查入口与死接线；
review.py X22 提醒产出页面却没写入口的任务。vibehub（外部术语技能）进前端任务的实施与审查提示词，
没装就跳过，后端任务与 handoff.vibehub=false 的项目一条不带。"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_maintenance import hc, review
import install_project
import test_prompt_routing as routing

VB_CMD = '/scripts/vibehub.mjs" resolve --query <术语> --compact'


class EntryAndVibehubPromptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):routing.PromptRoutingTests.setUpClass.__func__(cls)
    browser=routing.PromptRoutingTests.browser
    run_node=routing.PromptRoutingTests.run_node
    def payload(self):
        p=routing.payload_for('M1-T1');routing.set_frontend(p,'M1-T1');p['pres']['handoff']['vibehub']={'enabled':True};return p
    def test_enabled_vibehub_has_real_source_and_evidence(self):
        text=self.browser(self.payload())['tasks']['M1-T1']['implementation'];self.assertIn('vibehub@',text);self.assertIn('vibehub.mjs resolve --query <术语> --compact',text);self.assertIn('校准后的术语名与简短定义',text)
    def test_deeplink_keeps_declared_entry_and_permissions(self):
        p=self.payload();cx=p['handoff']['contracts']['M1-T1']['context'];cx['routes']=[dict(id='route-order',ownerTask='M1-T1',entryType='notification-deeplink',path='app://orders/:id',parameters=['id'],visibility='notification',permissions=['owner'])]
        text=self.browser(p)['tasks']['M1-T1']['implementation'];self.assertIn('notification-deeplink',text);self.assertIn('app://orders/:id',text);self.assertIn('owner',text);self.assertNotIn('必须从首页',text)
    def test_frontend_review_keeps_readonly_style_and_real_gif(self):
        text=self.browser(self.payload(),progress={'M1-T1':'review'})['tasks']['M1-T1']['review'];self.assertIn('stylekit@',text);self.assertIn('record-browser-gif@',text)
    def test_backend_does_not_get_frontend_rules(self):
        text=self.browser(routing.payload_for('M1-T1'))['tasks']['M1-T1']['implementation'];self.assertNotIn('vibehub@',text);self.assertNotIn('操作真实界面',text)
    def test_disabled_is_explicit_and_missing_enabled_dependency_blocks(self):
        p=self.payload();p['pres']['handoff']['vibehub']['enabled']=False;self.assertNotIn('vibehub',self.browser(p)['tasks']['M1-T1']['implementation'])
        p2=self.payload();p2['pres']['handoff'].pop('vibehub',None);self.assertNotIn('vibehub',self.browser(p2)['tasks']['M1-T1']['implementation'])
        p=self.payload();p['skillAvailability'].pop('vibehub');result=self.browser(p,actions=[dict(kind='impl',id='M1-T1')]);self.assertEqual(result['copied'],[])
    def test_batch_retains_vibehub_for_frontend(self):
        self.assertIn('vibehub@',self.browser(self.payload())['pure0']);self.assertNotIn('vibehub@',self.browser(routing.payload_for('M1-T1'))['pure0'])



ROW = '| {id} | {title} | M1 | 无 | 已有路由表 | {output} | {accept} | 1d |'
HEAD = '| ID | 标题 | 模块 | 依赖 | 输入 | 产出 | 验收标准 | 预估 |\n|---|---|---|---|---|---|---|---|\n'


class X22Tests(unittest.TestCase):
    def x22(self, *rows):
        rep = review.Report()
        review.check_tasks(rep, {'file': '19-模块任务拆分.md', 'body': HEAD + '\n'.join(rows)}, {'M1'}, set(), '')
        return [i for i in rep.items if i['code'] == 'X22']

    def test_page_output_without_entry_warns(self):
        found = self.x22(ROW.format(id='M1-T1', title='挂载任务列表页面', output='`pages/tasks-page.tsx`',
                                    accept='1) navigateTo 后渲染容器（E-01） 2) 缺参走未知路径（E-02）'))
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['level'], 'WARN')
        self.assertIn('M1-T1', found[0]['msg'])

    def test_entry_in_acceptance_or_non_page_output_is_quiet(self):
        self.assertEqual(self.x22(
            ROW.format(id='M1-T1', title='挂载任务列表页面', output='`pages/tasks-page.tsx`',
                       accept='1) 入口：甲板顶栏「任务列表」按钮 → #/tasks（E-01） 2) 点击后渲染列表（E-02）'),
            ROW.format(id='M1-T2', title='实现派发接口服务', output='`service/dispatch.ts`',
                       accept='1) 被谁调用：POST /runs（E-01） 2) 幂等（E-02）')), [])


class VersionTests(unittest.TestCase):
    def test_version_is_1_8_0(self):
        self.assertEqual(hc.VERSION, '3.11.3')
        self.assertIn('test_release_1_8_entry.py', install_project.TESTS)


if __name__ == '__main__':
    unittest.main()