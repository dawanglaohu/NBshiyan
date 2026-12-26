"""Unified contract and current delivery gates: deterministic regression scenarios."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
if not SCRIPTS.is_dir():
    SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import handoff_contract as hc
import review
import stage
import skill_registry


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='contract-v2-')
        self.addCleanup(self.temp.cleanup)
        self.doc = Path(self.temp.name)
        self.tasks = [{'id': 'M1-T1', 'module': 'M1', 'title': '读取订单', 'input': '订单标识',
                       'output': 'GET /orders/{id}', 'accept': '返回订单；不存在返回404', 'deps': [], 'edges': []},
                      {'id': 'M1-T2', 'module': 'M1', 'title': '显示订单', 'input': 'GET /orders/{id}',
                       'output': '订单视图', 'accept': '加载并显示；错误可重试', 'deps': ['M1-T1'], 'edges': []}]
        self.pres = {'handoff': {'taskPaths': {'M1-T1': ['src/orders.py'], 'M1-T2': ['src/views/Orders.vue']}}}
        self.defs = {t['id']: {'capabilities': ['backend' if t['id'] == 'M1-T1' else 'frontend'], 'ruleIds': [], 'sectionRefs': []}
                     for t in self.tasks}
        self.save()
        self.write_entries('routes', [])
        self.write_entries('pages', [])

    def write_entries(self, kind, items):
        number, title = (7, '前端架构') if kind == 'routes' else (11, 'UI')
        value = {'schemaVersion': 2, kind: items}
        hc.write_text(self.doc / ('%02d-%s.md' % (number, title)), '# ' + title + '\n\n```entry-declarations\n' + json.dumps(value, ensure_ascii=False) + '\n```\n')

    def save(self):
        hc.write_json(self.doc / '_run/task-contracts.json', {'schemaVersion': 2, 'tasks': self.defs})

    def analyze(self, endpoints=None):
        self.save()
        return hc.analyze(self.doc, self.tasks, self.pres, endpoints=endpoints)

    def test_explicit_current_schema_and_capabilities_required(self):
        self.defs['M1-T2'].pop('capabilities')
        result = self.analyze()
        self.assertTrue(any(i['code'] == 'CAPABILITY_REQUIRED' and i['taskIds'] == ['M1-T2'] for i in result['issues']))

    def test_rule_selection_must_be_explicit(self):
        self.defs['M1-T1'].pop('ruleIds')
        self.assertTrue(any(i['code'] == 'RULE_SELECTION_REQUIRED' for i in self.analyze()['issues']))

    def test_source_version_tracks_normalized_repair_contracts(self):
        baseline = hc.source_version(self.doc)
        hc.write_json(self.doc / '_run/batch-records/batch1.json', {'schemaVersion': 2, 'id': 'batch1',
            'round': 1, 'repairTasks': [{'id': 'R1-T1', 'input': 'current failing request'}]})
        self.assertNotEqual(hc.source_version(self.doc), baseline)

    def test_old_markdown_batch_is_historical_only(self):
        baseline = hc.source_version(self.doc)
        hc.write_text(self.doc / '_run/batches/old.md', '```task\nold task\n```')
        self.assertEqual(hc.source_version(self.doc), baseline)

    def test_missing_rule_source_is_a_blocker(self):
        self.pres['handoff']['ruleRegistry'] = [{'id': 'r', 'roles': ['impl'], 'action': 'implement',
            'text': 'preserve errors', 'capabilities': [], 'source': {'path': 'missing.md', 'block': 'rules', 'version': 'v'}}]
        self.defs['M1-T1']['ruleIds'] = ['r']
        self.assertTrue(any(i['code'] == 'RULE_SOURCE_INVALID' for i in self.analyze()['issues']))

    def test_method_and_full_path_are_the_interface_identity(self):
        eps = [{'method': 'GET', 'path': '/orders/{id}', 'params': 'id', 'ret': 'Order'},
               {'method': 'POST', 'path': '/orders/{id}', 'params': 'update', 'ret': 'Updated'},
               {'method': 'GET', 'path': '/orders/{id}/history', 'ret': 'History'}]
        result = self.analyze(eps)
        selected = result['contracts']['M1-T2']['context']['interfaces']
        self.assertEqual([(e['method'], e['path']) for e in selected], [('GET', '/orders/{id}')])
        self.assertEqual(selected[0]['ret'], 'Order')

    def test_acceptance_never_creates_endpoint_provider(self):
        self.tasks[0]['output'] = '数据类型'
        self.tasks[0]['accept'] = '调用 POST /orders/{id} 成功'
        self.tasks[1]['deps'] = []
        self.tasks[1]['input'] = 'POST /orders/{id}'
        result = self.analyze([{'method': 'POST', 'path': '/orders/{id}'}])
        self.assertFalse(any(i['code'] == 'H13' for i in result['issues']))

    def declare_route(self):
        self.pres['handoff']['routes'] = [{'id': 'order-detail', 'path': '/orders/:id', 'ownerTask': 'M1-T2',
            'entryType': 'deepLink', 'parameters': ['id'], 'visibility': 'signed-in', 'permissions': ['orders:read']}]
        self.defs['M1-T2']['routes'] = ['order-detail']
        self.write_entries('routes', [{key: value for key, value in self.pres['handoff']['routes'][0].items() if key != 'ownerTask'}])

    def test_route_declared_in_section_seven_cannot_disappear_from_registry(self):
        self.write_entries('routes', [{'id': 'new-route', 'path': '/new-route', 'entryType': 'menu',
            'parameters': [], 'visibility': 'always', 'permissions': []}])
        self.assertEqual(self.pres['handoff'].get('routes', []), [])
        self.assertTrue(any(item['code'] == 'ENTRY_REGISTRY_MISSING' for item in self.analyze()['issues']))

    def test_page_declared_in_section_eleven_cannot_disappear_from_registry(self):
        self.write_entries('pages', [{'id': 'settings-panel', 'path': None, 'entryType': 'embedded',
            'parameters': [], 'visibility': 'settings-open', 'permissions': ['settings:read']}])
        self.assertTrue(any(item['code'] == 'ENTRY_REGISTRY_MISSING' for item in self.analyze()['issues']))

    def test_missing_duplicate_and_absent_source_declarations_block(self):
        entry = {'id': 'a', 'path': '/a', 'entryType': 'menu', 'parameters': [], 'visibility': True, 'permissions': []}
        self.write_entries('routes', [{key: value for key, value in entry.items() if key != 'id'}])
        self.assertTrue(any(item['code'] == 'ENTRY_SOURCE_FACT_INVALID' for item in self.analyze()['issues']))
        self.write_entries('routes', [entry, dict(entry)])
        self.assertTrue(any(item['code'] == 'ENTRY_SOURCE_ID_DUPLICATE' for item in self.analyze()['issues']))
        hc.write_text(self.doc / '07-前端架构.md', '# 前端架构\n目录和页面说明。')
        self.assertTrue(any(item['code'] == 'ENTRY_SOURCE_FORMAT_INVALID' for item in self.analyze()['issues']))

    def test_registry_orphan_and_fact_changes_block_both_directions(self):
        self.declare_route()
        self.write_entries('routes', [])
        self.assertTrue(any(item['code'] == 'ENTRY_SOURCE_MISSING' for item in self.analyze()['issues']))
        for field, value in (('path', '/different'), ('entryType', 'menu'), ('parameters', ['different']),
                             ('visibility', False), ('permissions', ['different:read'])):
            self.declare_route()
            self.pres['handoff']['routes'][0][field] = value
            with self.subTest(field=field):
                issues = [item for item in self.analyze()['issues'] if item['code'] == 'ENTRY_SOURCE_FACT_MISMATCH']
                self.assertTrue(issues)
                self.assertIn(field, issues[0]['msg'])

    def test_embedded_page_with_no_route_and_explicit_hidden_condition_is_valid(self):
        entry = {'id': 'settings-panel', 'path': None, 'entryType': 'embedded', 'parameters': [],
                 'visibility': False, 'permissions': []}
        self.pres['handoff']['pages'] = [dict(entry, ownerTask='M1-T2')]
        self.defs['M1-T2']['pages'] = ['settings-panel']
        self.write_entries('pages', [entry])
        checked = self.analyze()
        self.assertEqual([item for item in checked['issues'] if item['level'] == 'BLOCK'], [])
        selected = checked['contracts']['M1-T2']['context']['pages'][0]
        self.assertEqual(selected['path'], None)
        self.assertEqual(selected['declarationSource']['block'], 'entry-declarations/pages/settings-panel')

    def test_protocol_deep_link_preserves_its_declared_path(self):
        self.declare_route()
        self.pres['handoff']['routes'][0]['path'] = 'orders://detail/{id}'
        facts = {key: value for key, value in self.pres['handoff']['routes'][0].items() if key != 'ownerTask'}
        self.write_entries('routes', [facts])
        self.assertEqual([item for item in self.analyze()['issues'] if item['level'] == 'BLOCK'], [])

    def test_nested_fence_example_does_not_create_second_declaration(self):
        path = self.doc / '07-前端架构.md'
        example = '\n````markdown\n```entry-declarations\n{"schemaVersion":2,"routes":[{"id":"example"}]}\n```\n````\n'
        hc.write_text(path, path.read_text(encoding='utf-8') + example)
        self.assertEqual([item for item in self.analyze()['issues'] if item['level'] == 'BLOCK'], [])

    def test_deep_link_retains_declared_entry_contract(self):
        self.declare_route()
        result = self.analyze()
        route = result['contracts']['M1-T2']['context']['routes'][0]
        self.assertEqual(route['entryType'], 'deepLink')
        self.assertEqual(route['parameters'], ['id'])
        self.assertEqual(route['permissions'], ['orders:read'])
        self.assertIn('frontend', result['contracts']['M1-T2']['context']['capabilities'])
        self.assertFalse([i for i in result['issues'] if i['level'] == 'BLOCK'])

    def test_new_route_without_owner_is_blocked(self):
        self.declare_route()
        self.pres['handoff']['routes'][0].pop('ownerTask')
        result = self.analyze()
        self.assertTrue(any(i['code'] == 'ENTRY_OWNER_INVALID' for i in result['issues']))

    def test_duplicate_and_dangling_route_ids_are_blocked(self):
        self.declare_route()
        self.pres['handoff']['routes'].append(dict(self.pres['handoff']['routes'][0]))
        self.defs['M1-T1']['routes'] = ['missing']
        codes = {i['code'] for i in self.analyze()['issues']}
        self.assertIn('ENTRY_ID_DUPLICATE', codes)
        self.assertIn('ENTRY_REFERENCE_INVALID', codes)

    def test_route_owner_must_reference_its_declared_entry(self):
        self.declare_route()
        self.defs['M1-T2']['routes'] = []
        self.assertTrue(any(i['code'] == 'ENTRY_UNCOVERED' for i in self.analyze()['issues']))

    def test_auxiliary_entry_task_requires_final_integration_owner(self):
        self.declare_route()
        self.defs['M1-T1'].update({'routes': ['order-detail'], 'stage': 'primitive', 'integrationTask': 'M1-T2'})
        result = self.analyze()
        self.assertFalse([i for i in result['issues'] if i['level'] == 'BLOCK'])
        self.tasks[1]['deps'] = []
        self.assertTrue(any(i['code'] == 'ENTRY_DEPENDENCY_MISSING' for i in self.analyze()['issues']))

    def test_pending_remains_dispatchable_but_revise_blocks(self):
        checked = self.analyze()
        pending = hc.readiness(self.doc, checked)['M1-T1']
        self.assertEqual(pending['semanticVerdict'], 'pending')
        self.assertTrue(pending['implementationEligible'])
        self.assertFalse(pending['ready'])
        hc.write_json(self.doc / '_run/task-reviews.json', {'M1-T1': {
            'contractHash': checked['contracts']['M1-T1']['hash'], 'verdict': 'revise', 'evidence': ['missing permission check']}})
        revised = hc.readiness(self.doc, checked)['M1-T1']
        self.assertFalse(revised['implementationEligible'])
        self.assertTrue(revised['blockers'])

    def test_malformed_pass_evidence_cannot_grant_ready(self):
        checked = self.analyze()
        hc.write_json(self.doc / '_run/task-reviews.json', {'M1-T1': {
            'contractHash': checked['contracts']['M1-T1']['hash'], 'verdict': 'pass', 'evidence': 'claimed'}})
        result = hc.readiness(self.doc, checked)['M1-T1']
        self.assertFalse(result['ready'])
        self.assertTrue(result['blockers'])

    def test_unselected_conventions_do_not_revoke_task_contract(self):
        self.pres['handoff']['conventions'] = 'unselected convention'
        before = self.analyze()['contracts']
        self.pres['handoff']['conventions'] = 'edited but still unselected'
        after = self.analyze()['contracts']
        self.assertEqual({key: value['hash'] for key, value in before.items()}, {key: value['hash'] for key, value in after.items()})

    def test_selected_json_source_changes_projection_without_revoking_unchanged_block(self):
        self.defs['M1-T1']['ruleIds'] = ['selected']
        rule_file = self.doc / '_run/rules.json'
        hc.write_json(rule_file, {'selected': 'validate order', 'other': 'old'})
        self.pres['handoff']['ruleRegistry'] = [{'id': 'selected', 'roles': ['impl'], 'action': 'validate',
            'text': 'validate order', 'capabilities': ['backend'], 'source': {'path': '_run/rules.json', 'block': 'selected', 'version': hc.digest('validate order')}}]
        hc.write_json(self.doc / '_run/presentation.json', self.pres)
        self.save()
        before = self.analyze()
        hc.write_json(rule_file, {'selected': 'validate order', 'other': 'new'})
        after = self.analyze()
        self.assertNotEqual(before['sourceVersion'], after['sourceVersion'])
        self.assertEqual(before['contracts']['M1-T1']['hash'], after['contracts']['M1-T1']['hash'])
        hc.write_json(rule_file, {'selected': 'changed rule', 'other': 'new'})
        with self.assertRaisesRegex(ValueError, 'SOURCE_VERSION_MISMATCH'):
            hc.source_version(self.doc)
        self.pres['handoff']['ruleRegistry'][0]['text'] = 'changed rule'
        self.pres['handoff']['ruleRegistry'][0]['source']['version'] = hc.digest('changed rule')
        hc.write_json(self.doc / '_run/presentation.json', self.pres)
        current = self.analyze()
        self.assertNotEqual(after['contracts']['M1-T1']['hash'], current['contracts']['M1-T1']['hash'])

    def test_repair_selected_rule_source_is_also_fingerprinted(self):
        hc.write_json(self.doc / '_run/rules.json', {'selected': 'repair rule'})
        self.pres['handoff']['ruleRegistry'] = [{'id': 'repair-rule', 'roles': ['impl'], 'action': 'repair',
            'text': 'repair rule', 'capabilities': ['backend'], 'source': {'path': '_run/rules.json', 'block': 'selected', 'version': hc.digest('repair rule')}}]
        hc.write_json(self.doc / '_run/presentation.json', self.pres)
        hc.write_json(self.doc / '_run/batch-records/repair.json', {'schemaVersion': 2, 'id': 'repair', 'round': 1,
            'repairTasks': [{'id': 'R1-T1', 'ruleIds': ['repair-rule']}]})
        self.assertIn('_run/rules.json', hc.input_hashes(self.doc))

    def test_rule_registry_selects_only_explicit_rules(self):
        hc.write_json(self.doc / '_run/rules.json', {'errors': '错误规则'})
        source = {'path': '_run/rules.json', 'block': 'errors', 'version': hc.digest('错误规则')}
        self.pres['handoff']['ruleRegistry'] = [
            {'id': 'http-error', 'roles': ['impl'], 'action': 'implement', 'text': '返回400', 'capabilities': ['backend'], 'source': source},
            {'id': 'ui-error', 'roles': ['impl'], 'action': 'implement', 'text': '显示错误', 'capabilities': ['frontend'], 'source': source}]
        self.defs['M1-T1']['ruleIds'] = ['http-error']
        ctx = self.analyze()['contracts']['M1-T1']['context']
        self.assertEqual([r['id'] for r in ctx['rules']], ['http-error'])


class SectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='sections-v2-')
        self.addCleanup(self.temp.cleanup)
        self.doc = Path(self.temp.name)

    def write(self, name, text):
        (self.doc / name).write_text(text, encoding='utf-8')

    def test_misnumbered_title_does_not_get_claimed_by_semantic_match(self):
        self.write('20-模块任务拆分.md', '# 模块任务拆分\n任务表。')
        sections, _ = review.sections_from_dir(str(self.doc))
        self.assertIsNone(review.map_required(sections)[19])
        self.assertTrue(any(i['code'] == 'SECTION_TITLE_MISMATCH' for i in hc.section_catalog(self.doc)['issues']))

    def test_duplicate_section_fails_in_all_consumers(self):
        self.write('19-模块任务拆分.md', '# 模块任务拆分\n任务表。')
        self.write('19-任务分解.md', '# 任务分解\n另一任务表。')
        self.assertTrue(any(i['code'] == 'SECTION_DUPLICATE' for i in hc.section_catalog(self.doc)['issues']))
        with self.assertRaises(ValueError):
            hc.source_file(self.doc, 19)

    def test_specific_subsection_has_version_and_exact_content(self):
        self.write('07-前端架构.md', '# 前端架构\n\n## 路由入口表\n参数id；失败403。\n\n## 组件\n不相关内容。')
        ref = hc.section_reference(self.doc, 7, '路由入口表')
        self.assertIn('参数id', ref['content'])
        self.assertNotIn('不相关', ref['content'])
        self.assertEqual(ref['version'], hc.digest(ref['content']))
        self.assertEqual(ref['action'], 'read')

    def test_empty_s5_task_set_blocks(self):
        with patch.object(stage, 'task_ids', return_value=[]), patch.object(stage, 'load_pres', return_value={'handoff': {'taskPaths': {}}}):
            self.assertTrue(stage.gate_s5(self.doc, []))

    def test_s6_structural_errors_are_current_blockers(self):
        with patch.object(stage, 'task_ids', return_value=[]), patch.object(stage, 'project_root', return_value=self.doc):
            errors = stage.gate_s6(self.doc, [{'level': 'BLOCK', 'code': 'H04', 'msg': 'missing path'}])
        self.assertTrue(any('missing path' in e for e in errors))

    def test_legacy_stage_requires_explicit_migration_and_preserves_bytes(self):
        path = self.doc / '_run/stage.json'
        hc.write_json(path, {'schemaVersion': 1, 'stages': {'S1': {'done': 'yesterday', 'sourceVersion': 'old'}}})
        before = path.read_bytes()
        with self.assertRaises(ValueError):
            stage.load_state(self.doc)
        self.assertEqual(path.read_bytes(), before)

    def test_new_stage_starts_at_schema_two_without_writing(self):
        state = stage.load_state(self.doc)
        self.assertEqual(state['schemaVersion'], 2)
        self.assertEqual(state['next'], 'S1')
        self.assertFalse((self.doc / '_run/stage.json').exists())

    def test_historical_completion_does_not_claim_current_pass(self):
        hc.write_json(self.doc / '_run/stage.json', {'schemaVersion': 2, 'stages': {s: {'done': 'yesterday', 'sourceVersion': 'old'} for s in stage.STAGES}})
        with patch.object(stage, 'gate', return_value=['current contract not reviewed']), contextlib.redirect_stdout(io.StringIO()) as out:
            code = stage.report(self.doc)
        self.assertEqual(code, 1)
        self.assertIn('blocked', out.getvalue())
        self.assertEqual(len(hc.read_json(self.doc / '_run/stage.json')['stages']), 6)


class GranularityTests(unittest.TestCase):
    def context(self, task_id='M1-T1'):
        return {'task': {'id': task_id, 'input': 'order id', 'output': 'order',
                         'accept': 'return order; missing id returns 404'},
                'effectivePaths': ['src/order.py'], 'edges': [{'id': 'E-01', 'expect': '404'}],
                'definition': {'provides': ['order.read'], 'requires': [], 'integrationEvidence': ['real HTTP'],
                               'sharedInvariants': [], 'crossTaskAcceptance': []},
                'wiring': {'backendRoutes': ['src/routes.py']}, 'skills': [{'name': 'check-work'}]}

    def test_missing_semantic_inputs_is_insufficient_data(self):
        result = hc.granularity_diagnostic(self.context(), {'diagnostic': 'split'})
        self.assertEqual(result['diagnostic'], 'insufficient_data')
        self.assertFalse(result['splitAuthorized'])

    def test_split_coverage_requires_original_input_and_output_owners(self):
        original, child = self.context(), self.context('M1-T2')
        result = hc.validate_split_coverage(original, {'M1-T2': child}, [])
        missing = {item['sourceId'] for item in result['issues']}
        self.assertIn('inputs:0', missing)
        self.assertIn('outputs:0', missing)
        clauses = hc.task_clauses(original)
        mapping = [{'sourceId': c['id'], 'ownerTask': 'M1-T2', 'targetId': c['id']} for c in clauses]
        self.assertEqual(hc.validate_split_coverage(original, {'M1-T2': child}, mapping)['status'], 'pass')
        child['task']['input'] = 'different input'
        self.assertEqual(hc.validate_split_coverage(original, {'M1-T2': child}, mapping)['status'], 'fail')

    def test_split_cannot_drop_interface_fields_or_route_permission(self):
        original, child = self.context(), self.context('M1-T2')
        original['interfaces'] = [{'method': 'GET', 'path': '/orders', 'ret': {'id': 'string'}}]
        original['routes'] = [{'id': 'orders', 'ownerTask': 'M1-T1', 'entryType': 'menu', 'permissions': ['orders:read']}]
        import copy
        child['interfaces'] = copy.deepcopy(original['interfaces'])
        child['routes'] = [dict(original['routes'][0], ownerTask='M1-T2')]
        mapping = [{'sourceId': c['id'], 'ownerTask': 'M1-T2', 'targetId': c['id']} for c in hc.task_clauses(original)]
        self.assertEqual(hc.validate_split_coverage(original, {'M1-T2': child}, mapping)['status'], 'pass')
        child['interfaces'][0]['ret'] = {}
        child['routes'][0]['permissions'] = []
        self.assertEqual(hc.validate_split_coverage(original, {'M1-T2': child}, mapping)['status'], 'fail')

    def test_split_cost_is_computed_from_same_generator_and_explicit_actions(self):
        old = {'generatorVersion': 'g1', 'tasks': [{'id': 'M1-T1', 'implementation': 'abc', 'review': 'de',
              'dependencies': [], 'actions': [{'id': 'p1', 'kind': 'pr'}, {'id': 'r1', 'kind': 'review'}, {'id': 'b1', 'kind': 'backfill'}]}]}
        new = {'generatorVersion': 'g1', 'tasks': [{'id': 'M1-T2', 'implementation': 'aa', 'review': 'b',
              'dependencies': [], 'actions': [{'id': 'p2', 'kind': 'pr'}, {'id': 'r2', 'kind': 'review'}, {'id': 'b2', 'kind': 'backfill'}]},
              {'id': 'M1-T3', 'implementation': 'bb', 'review': 'cc', 'dependencies': ['M1-T2'],
               'actions': [{'id': 'p3', 'kind': 'pr'}, {'id': 'r3', 'kind': 'review'}, {'id': 'b3', 'kind': 'backfill'}]}]}
        result = hc.split_cost_comparison(old, new)
        self.assertEqual(result['candidate']['longestImplementation'], 2)
        self.assertEqual(result['candidate']['implementationAndFirstReview'], 7)
        self.assertEqual(result['added'], {'dependencies': 1, 'prs': 1, 'reviewRounds': 1, 'backfills': 1})
        new['generatorVersion'] = 'g2'
        with self.assertRaises(ValueError):
            hc.split_cost_comparison(old, new)

    def test_split_authorization_binds_candidate_ids_and_final_owner(self):
        original = self.context()
        children = {'M1-T2': self.context('M1-T2'), 'M1-T3': self.context('M1-T3')}
        children['M1-T2']['acceptanceStage'] = 'primitive'
        children['M1-T2']['definition']['integrationTask'] = 'M1-T3'
        children['M1-T3']['acceptanceStage'] = 'integration'
        children['M1-T3']['task']['deps'] = ['M1-T2']
        proposal = {'semantic': {'diagnostic': 'split', 'independentObjectives': ['data primitive', 'HTTP integration'],
            'acceptanceBoundaries': ['value behavior', 'HTTP behavior'], 'sharedInvariants': [],
            'evidence': ['Independent acceptance and final registration verified']},
            'integrationResponsibilities': [],
            'coverage': [{'sourceId': c['id'], 'ownerTask': 'M1-T2', 'targetId': c['id']} for c in hc.task_clauses(original)]}
        def prompts(ids):
            return {'generatorVersion': 'g1', 'tasks': [{'id': tid, 'implementation': 'implementation', 'review': 'review',
                    'dependencies': [], 'actions': [{'id': tid + kind, 'kind': kind} for kind in ('pr', 'review', 'backfill')]} for tid in ids]}
        old, new = prompts(['M1-T1']), prompts(list(children))
        self.assertTrue(hc.assess_split(original, children, proposal, old, new, False)['splitAuthorized'])
        self.assertFalse(hc.assess_split(original, children, proposal, old, new, True)['splitAuthorized'])
        children['M1-T3']['task']['deps'] = []
        self.assertFalse(hc.assess_split(original, children, proposal, old, new, False)['splitAuthorized'])
        new['tasks'][1]['id'] = 'M9-T9'
        with self.assertRaises(ValueError):
            hc.assess_split(original, children, proposal, old, new, False)

    def independent_split_fixture(self):
        original = self.context()
        children = {'M1-T2': self.context('M1-T2'), 'M1-T3': self.context('M1-T3')}
        for child in children.values():
            child['acceptanceStage'] = 'integration'
            child['task']['deps'] = []
        proposal = {'semantic': {'diagnostic': 'split', 'independentObjectives': ['read order', 'report missing order'],
            'acceptanceBoundaries': ['successful request', 'unknown ID'], 'sharedInvariants': [],
            'evidence': ['Two independently deployable accepted outcomes']}, 'integrationResponsibilities': [],
            'coverage': [{'sourceId': c['id'], 'ownerTask': 'M1-T2' if c['id'] != 'acceptance:1' else 'M1-T3', 'targetId': c['id']} for c in hc.task_clauses(original)]}
        def prompts(ids):
            return {'generatorVersion': 'g1', 'tasks': [{'id': tid, 'implementation': 'implementation', 'review': 'review',
                'dependencies': [], 'actions': [{'id': tid + kind, 'kind': kind} for kind in ('pr', 'review', 'backfill')]} for tid in ids]}
        return original, children, proposal, prompts(['M1-T1']), prompts(list(children))

    def test_two_independent_integration_outcomes_need_no_artificial_dependency(self):
        original, children, proposal, before, after = self.independent_split_fixture()
        result = hc.assess_split(original, children, proposal, before, after, False)
        self.assertTrue(result['splitAuthorized'], result)
        self.assertEqual(result['costs']['added']['dependencies'], 0)

    def test_shared_invariant_requires_exact_owner_and_participant_dependencies(self):
        original, children, proposal, before, after = self.independent_split_fixture()
        invariant = {'id': 'order-shape', 'text': 'Order fields agree across both outcomes', 'clauses': ['acceptance:0', 'acceptance:1']}
        original['definition']['sharedInvariants'] = [invariant]
        proposal['semantic']['sharedInvariants'] = [invariant['text']]
        self.assertFalse(hc.assess_split(original, children, proposal, before, after, False)['splitAuthorized'])
        children['M1-T3']['definition']['sharedInvariants'] = [invariant]
        proposal['integrationResponsibilities'] = [{'kind': 'sharedInvariants', 'id': 'order-shape',
            'ownerTask': 'M1-T3', 'participants': ['M1-T2', 'M1-T3']}]
        self.assertFalse(hc.assess_split(original, children, proposal, before, after, False)['splitAuthorized'])
        children['M1-T3']['task']['deps'] = ['M1-T2']
        self.assertTrue(hc.assess_split(original, children, proposal, before, after, False)['splitAuthorized'])
        proposal['integrationResponsibilities'][0]['participants'] = ['M1-T3']
        self.assertFalse(hc.assess_split(original, children, proposal, before, after, False)['splitAuthorized'])

    def test_cross_task_acceptance_and_dangling_primitive_block(self):
        original, children, proposal, before, after = self.independent_split_fixture()
        shared = {'id': 'round-trip', 'text': 'Both outcomes preserve one response envelope', 'clauses': ['acceptance:0', 'acceptance:1']}
        original['definition']['crossTaskAcceptance'] = [shared]
        self.assertFalse(hc.assess_split(original, children, proposal, before, after, False)['splitAuthorized'])
        original['definition']['crossTaskAcceptance'] = []
        children['M1-T2']['acceptanceStage'] = 'primitive'
        children['M1-T2']['definition']['integrationTask'] = 'M9-T9'
        self.assertFalse(hc.assess_split(original, children, proposal, before, after, False)['splitAuthorized'])

    def test_keywords_and_duration_do_not_force_semantic_split(self):
        sec = {'file': '19-模块任务拆分.md', 'body': '| M1-T1 | 完成后端整体 | M1 | 无 | id | order | 1) 返回order 2) 返回404 | 3d |'}
        report = review.Report()
        review.check_tasks(report, sec, {'M1'}, {}, '')
        self.assertFalse(any(i['level'] == 'BLOCK' and i['code'] in ('T3', 'T6', 'T14') for i in report.items))


class StageSkillTests(unittest.TestCase):
    def test_non_frontend_capability_union_disables_stylekit(self):
        with patch.object(skill_registry, 'discover_skills', return_value={}):
            result = skill_registry.phase_skills('S3', {'capabilities': ['backend', 'cli', 'types']})
        self.assertNotIn('stylekit', [r['name'] for r in result['requirements']])
        self.assertTrue(any(x['name'] == 'stylekit' and x['status'] == 'disabled' for x in result['disabled']))

    def test_missing_s3_capability_does_not_invent_backend(self):
        with patch.object(skill_registry, 'discover_skills', return_value={}):
            result = skill_registry.phase_skills('S3', {})
        self.assertEqual(result['status'], 'blocked')
        self.assertTrue(any(x['code'] == 'PROJECT_CAPABILITIES_REQUIRED' for x in result['diagnostics']))

    def test_done_gate_cannot_bypass_missing_phase_skill(self):
        diagnostic = {'status': 'blocked', 'subjectId': 'S2', 'code': 'SKILL_DEPENDENCY_MISSING',
                      'missing': 'diagram-generator', 'source': 'skillRoots', 'retry': 'same stage'}
        with tempfile.TemporaryDirectory() as temp, patch.object(stage, 'review_items', return_value=[]), patch.dict(stage.GATES, {'S2': lambda docs, items: []}), patch.object(skill_registry, 'phase_skills', return_value={'diagnostics': [diagnostic]}):
            result = stage.gate(Path(temp), 'S2')
        self.assertTrue(any('SKILL_DEPENDENCY_MISSING' in x for x in result))

    def test_s3_unknown_register_cannot_bypass_product_requirements(self):
        design = {'register': 'product_workbench', 'style': 'ink-ledger', 'tokens': '--ink:#111;',
                  'components': 'button height 32px', 'spacing': '24px'}
        with tempfile.TemporaryDirectory() as temp, patch.object(stage, 'section_body', return_value='# UI\nDeclared interface.'), patch.object(stage, 'load_pres', return_value={'handoff': {'design': design, 'frontendModules': ['M1']}}), patch.object(stage, 'preview_roots', return_value=[]):
            errors = stage.gate_s3(Path(temp), [])
        self.assertTrue(any('DESIGN_REGISTER_INVALID' in error for error in errors))

    def test_stage_prompt_lists_current_phase_requirement_contract(self):
        requirement = {'name': 'phase-skill', 'roles': ['impl'], 'condition': 'always', 'when': 'writing',
                       'input': 'task', 'why': 'documentation', 'actions': 'write', 'forbidden': 'delete', 'evidence': 'report', 'required': True}
        with tempfile.TemporaryDirectory() as temp, patch.object(skill_registry, 'phase_skills', return_value={
            'stage': 'S5', 'status': 'pass', 'requirements': [requirement], 'availability': {'phase-skill': {
                'status': 'available', 'path': 'C:/skills/phase-skill/SKILL.md', 'version': 'v1'}}, 'disabled': [], 'diagnostics': []}):
            text = stage.render_prompt('S5', Path(temp))
        for value in ('phase-skill', 'writing', 'C:/skills/phase-skill/SKILL.md', 'v1', 'report'):
            self.assertIn(value, text)



class ApplicabilityReviewTests(unittest.TestCase):
    def test_cli_smoke_does_not_require_browser(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            hc.write_json(root / '_run/presentation.json', {'schemaVersion': 2, 'handoff': {'capabilities': ['cli']}})
            report = review.Report()
            review.check_extras(report, {17: {'body': '端到端冒烟：运行真实命令，核退出码和标准输出。', 'file': '17-测试策略.md'}}, root, False)
            self.assertFalse(any(i['code'] == 'X16' for i in report.items))

    def test_product_density_is_not_applied_to_commerce(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            hc.write_json(root / '_run/presentation.json', {'schemaVersion': 2, 'handoff': {'capabilities': ['frontend'], 'design': {'register': 'commerce'}}})
            report = review.Report()
            review.check_extras(report, {11: {'body': 'register: commerce\n:root {--color:#fff;}\n商品页的布局。', 'file': '11-UI.md'}}, root, False)
            self.assertFalse(any(i['code'] == 'X21' for i in report.items))

    def test_unselected_product_judgment_is_not_enabled_by_words(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            hc.write_json(root / '_run/presentation.json', {'schemaVersion': 2, 'handoff': {'capabilities': ['backend']}})
            self.assertFalse(review.uses_typesafe({5: {'body': '普通流程使用TypeSafe；产品无判断层。'}}, root))

    def test_presentation_schema_examples_resolve(self):
        import re
        reference_root = SCRIPTS.parent if SCRIPTS.name == 'scripts' else SCRIPTS
        document = (reference_root / 'references/presentation.md').read_text(encoding='utf-8')
        samples = [json.loads(match) for match in re.findall(r'```json\s*\n(.*?)\n```', document, re.S)]
        presentation, contracts = samples[0], samples[1]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            hc.write_json(root / '_run/presentation.json', presentation)
            hc.write_json(root / '_run/task-contracts.json', contracts)
            declarations = [json.loads(value) for value in re.findall(r'```entry-declarations\s*\n(.*?)\n```', document, re.S)]
            by_kind = {('routes' if 'routes' in value else 'pages'): value for value in declarations}
            hc.write_text(root / '07-前端架构.md', '# 前端架构\n\n## 路由入口表\n```entry-declarations\n' + json.dumps(by_kind['routes'], ensure_ascii=False) + '\n```')
            hc.write_text(root / '11-UI.md', '# UI\n\n```entry-declarations\n' + json.dumps(by_kind['pages'], ensure_ascii=False) + '\n```')
            hc.write_text(root / '12-UX.md', '# UX\n\n## 订单详情失败分支\n权限失败显示403。')
            tasks = [{'id': 'M1-T1', 'module': 'M1', 'title': '订单查询', 'input': 'id', 'output': 'GET /orders/{id}', 'accept': 'return order', 'deps': []},
                     {'id': 'M1-T2', 'module': 'M1', 'title': '订单详情', 'input': 'GET /orders/{id}', 'output': 'view', 'accept': 'show order', 'deps': ['M1-T1']}]
            checked = hc.analyze(root, tasks, presentation, endpoints=[{'method': 'GET', 'path': '/orders/{id}'}])
            self.assertEqual([i for i in checked['issues'] if i['level'] == 'BLOCK'], [])


class S6HealthTests(unittest.TestCase):
    setUp = ContractTests.setUp
    save = ContractTests.save
    analyze = ContractTests.analyze
    write_entries = ContractTests.write_entries
    def stage_fixture(self, mode='formal', reviewed=True):
        checked = self.analyze()
        hc.write_json(self.doc / '_run/build-manifest.json', {'sourceVersion': hc.source_version(self.doc), 'deliveryMode': mode})
        hc.write_text(self.doc / 'AGENTS.md', '<!-- handoff:begin -->\ninstalled\n<!-- handoff:end -->')
        for task in self.tasks:
            text = '---\nid: ' + task['id'] + '\n---\n'
            for block in ('code', 'notes', 'verification'):
                text += '<!-- ' + block + ':begin -->\n<!-- ' + block + ':end -->\n'
            hc.write_text(self.doc / '图谱/任务' / (task['id'] + '.md'), text)
        if reviewed:
            hc.write_json(self.doc / '_run/task-reviews.json', {tid: {'contractHash': contract['hash'], 'verdict': 'pass', 'evidence': ['actual review location']} for tid, contract in checked['contracts'].items()})
        # Source AGENTS is represented in the current manifest, independently of derived notes.
        manifest = hc.read_json(self.doc / '_run/build-manifest.json')
        manifest['sourceVersion'] = hc.source_version(self.doc)
        hc.write_json(self.doc / '_run/build-manifest.json', manifest)
        return checked

    def health(self, checked):
        with patch('maintain_docs.state', return_value=({'tasks': self.tasks}, checked)), patch.object(stage, 'project_root', return_value=self.doc), patch.object(hc, 'stale_reasons', return_value=[]):
            return stage.gate_s6(self.doc, [])

    def test_formal_current_contract_evidence_and_notes_pass(self):
        self.assertEqual(self.health(self.stage_fixture()), [])

    def test_formal_missing_semantic_evidence_blocks(self):
        self.assertTrue(any('CONTRACT_REVIEW_REQUIRED' in x for x in self.health(self.stage_fixture(reviewed=False))))

    def test_draft_is_not_formal_completion(self):
        self.assertTrue(any('DELIVERY_NOT_FORMAL' in x for x in self.health(self.stage_fixture(mode='draft'))))

    def test_same_note_count_with_wrong_identity_is_blocked(self):
        checked = self.stage_fixture()
        hc.write_text(self.doc / '图谱/任务/M1-T2.md', '---\nid: M9-T9\n---')
        problems = self.health(checked)
        self.assertTrue(any('TASK_NOTE_MISSING：M1-T2' in x for x in problems))
        self.assertTrue(any('TASK_NOTE_ORPHAN：M9-T9' in x for x in problems))


class SharedPrimitivesTests(unittest.TestCase):
    """摘要、JSON 读取和写入各只有一份实现。原先两个模块各有一份，同一个值算出的摘要不同。"""

    def test_both_modules_use_the_same_digest_and_reader(self):
        import hashlib
        import workflow_data
        self.assertIs(hc.digest, workflow_data.digest)
        self.assertIs(hc.read_json, workflow_data.read_json)
        value = {'b': [1, 2], 'a': '中文'}
        compact = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
        self.assertEqual(hc.digest(value), hashlib.sha256(compact).hexdigest())
        self.assertEqual(hc.digest(b'raw bytes'), hashlib.sha256(b'raw bytes').hexdigest())

    def test_contract_writer_joins_the_transaction_undo_log(self):
        import workflow_data
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / '_run/review.json'
            hc.write_json(target, {'before': True})
            def operation():
                self.assertTrue(hc.write_json(target, {'before': False}))
                self.assertFalse(hc.write_json(target, {'before': False}))
                raise ValueError('failed after writing')
            with self.assertRaises(ValueError):
                workflow_data.mutate_transaction(root, 'writer', operation)
            self.assertEqual(hc.read_json(target), {'before': True})
            with self.assertRaisesRegex(ValueError, 'INVALID_JSON'):
                target.write_text('{broken', encoding='utf-8')
                hc.read_json(target)


class RuleSourceVersionTests(unittest.TestCase):
    """规则来源的版本是「所引内容」的摘要，不是文件的 sha256。原先没有命令能算它，不匹配时也不给实际值，登记只能反复试。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.docs = Path(self.temp.name) / 'docs'
        self.section = self.docs / '02-设计/08-后端架构.md'
        self.section.parent.mkdir(parents=True)
        self.section.write_text('# 后端架构\n\n## 错误处理\n\n统一返回 code 与 message。\n\n### 重试\n\n幂等请求最多重试 3 次。\n\n## 日志\n\n结构化日志。\n', encoding='utf-8')
        self.markdown = {'path': '02-设计/08-后端架构.md', 'block': '错误处理'}
        self.json_source = {'path': '_run/presentation.json', 'block': 'handoff.architecture.shared.errors'}
        self.write_registry('stale', 'stale')

    def write_registry(self, markdown_version, json_version):
        hc.write_json(self.docs / '_run/presentation.json', {'handoff': {
            'architecture': {'shared': {'errors': 'E_*'}},
            'ruleRegistry': [{'id': 'errors', 'source': dict(self.markdown, version=markdown_version)},
                             {'id': 'shared', 'source': dict(self.json_source, version=json_version)}]}})

    def cli(self, *arguments):
        import os
        import subprocess
        result = subprocess.run([sys.executable, '-B', str(Path(hc.__file__).with_name('maintain_docs.py')), str(self.docs), 'source-version', *arguments],
                                capture_output=True, text=True, encoding='utf-8', env=dict(os.environ, PYTHONIOENCODING='utf-8'), timeout=120)
        return result.returncode, [json.loads(line) for line in result.stdout.splitlines() if line.startswith('{')], result.stderr

    def test_markdown_block_covers_its_subsections_and_reports_lines(self):
        current = hc.source_version_of(self.docs, self.markdown)
        block = '## 错误处理\n\n统一返回 code 与 message。\n\n### 重试\n\n幂等请求最多重试 3 次。'
        self.assertEqual((current['version'], current['kind'], current['lines']), (hc.digest(block), 'markdown', [3, 9]))
        self.assertEqual(hc.resolve_source(self.docs, dict(self.markdown, version=current['version'])), block)

    def test_json_source_uses_a_dotted_path(self):
        current = hc.source_version_of(self.docs, self.json_source)
        self.assertEqual((current['version'], current['kind']), (hc.digest('E_*'), 'json'))

    def test_mismatch_names_registered_and_current_values(self):
        current = hc.source_version_of(self.docs, self.markdown)['version']
        with self.assertRaisesRegex(ValueError, 'SOURCE_VERSION_MISMATCH: .*#错误处理 登记 stale 当前 ' + current):
            hc.resolve_source(self.docs, dict(self.markdown, version='stale'))

    def test_missing_and_duplicate_headings_are_told_apart(self):
        with self.assertRaisesRegex(ValueError, '没有这个标题；该文件的标题：后端架构、错误处理、重试、日志'):
            hc.source_version_of(self.docs, dict(self.markdown, block='限流'))
        self.section.write_text(self.section.read_text(encoding='utf-8') + '\n## 日志\n\n第二处。\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '标题重名，出现 2 次'):
            hc.source_version_of(self.docs, dict(self.markdown, block='日志'))

    def test_command_reads_one_source_and_compares_registered_rules_without_writing(self):
        before = {path.relative_to(self.docs).as_posix(): path.read_bytes() for path in self.docs.rglob('*') if path.is_file()}
        code, rows, _ = self.cli('--path', self.markdown['path'], '--block', self.markdown['block'])
        self.assertEqual((code, rows[0]['version']), (0, hc.source_version_of(self.docs, self.markdown)['version']))
        code, rows, _ = self.cli('--all')
        self.assertEqual((code, [(row['rule'], row['registered'], row['match']) for row in rows]),
                         (1, [('errors', 'stale', False), ('shared', 'stale', False)]))
        self.assertEqual({path.relative_to(self.docs).as_posix(): path.read_bytes() for path in self.docs.rglob('*') if path.is_file()}, before)
        self.write_registry(rows[0]['version'], rows[1]['version'])
        code, rows, _ = self.cli('--all')
        self.assertEqual((code, [row['match'] for row in rows]), (0, [True, True]))
        code, rows, _ = self.cli('--rule', 'shared')
        self.assertEqual((code, [row['rule'] for row in rows]), (0, ['shared']))
        code, rows, error = self.cli('--rule', 'absent')
        self.assertEqual((code, rows), (2, []))
        self.assertIn('absent', error)
        code, rows, error = self.cli('--path', self.markdown['path'])
        self.assertEqual(code, 2)


class SharedTableParserTests(unittest.TestCase):
    """抽取、结构检查、阶段关卡与知识库共用一个表格解析器；转义竖线留在单元格里，多出来的列报错而不是错位。"""
    PIPE = chr(92) + '|'
    HEAD = '| 任务 | 标题 | 模块 | 前置 | 输入 | 产出 | 验收 | 工期 |\n|---|---|---|---|---|---|---|---|\n'

    def setUp(self):
        import build_docs
        import handoff_contract
        import review
        self.build, self.contract, self.review = build_docs, handoff_contract, review

    def test_escaped_pipe_stays_inside_its_cell(self):
        self.assertEqual(self.contract.split_table_row('| a ' + self.PIPE + ' b | c |'), ['a | b', 'c'])
        self.assertEqual(self.contract.split_table_row('| a |  |'), ['a', ''])
        self.assertEqual(self.contract.split_table_row('| a | b'), ['a', 'b'])

    def test_task_row_with_union_type_keeps_every_field(self):
        row = ('| M1-T1 | 查询订单接口实现 | M1 | — | 10 节接口 | `src/orders.ts` 导出 `Order ' + self.PIPE + ' null` '
               '| 1) 返回 `Order ' + self.PIPE + ' null`；2) 覆盖 E-01、E-02 | 1d |\n')
        task = self.build.extract({19: self.HEAD + row})['tasks'][0]
        self.assertEqual(task['output'], '`src/orders.ts` 导出 `Order | null`')
        self.assertEqual((task['est'], task['edges']), (1.0, ['E-01', 'E-02']))
        cells = self.review.rows_matching(self.HEAD + row, r'M\d{1,2}-T\d{1,3}')[0]
        self.assertEqual((len(cells), self.review.col(cells, 7)), (8, '1d'))

    def test_decision_row_with_escaped_pipe_keeps_its_confidence(self):
        head = '| # | 问题 | 评审 | 选定 | 理由 | 边界编号 | 隐含假设 | 置信 |\n|---|---|---|---|---|---|---|---|\n'
        row = '| 7 | 返回 A ' + self.PIPE + ' B 哪种 | sound | A | 可逆 | E-03 | 无 | low |\n'
        decision = self.build.extract({22: head + row})['decisions'][0]
        self.assertEqual((decision['conf'], decision['edges'], decision['q']), ('low', ['E-03'], '返回 A | B 哪种'))

    def test_unescaped_pipe_is_reported_with_section_and_line(self):
        row = '| M1-T1 | 查询订单接口实现 | M1 | — | 10 节接口 | `Order | null` | 1) 返回；2) 覆盖 E-01 | 1d |\n'
        with self.assertRaisesRegex(ValueError, 'TABLE_COLUMN_OVERFLOW: 19 节 第 3 行有 9 列，表头只有 8 列'):
            self.build.extract({19: self.HEAD + row})
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'spec.md'
            path.write_text('## 19. 模块任务拆分\n\n' + self.HEAD + row, encoding='utf-8')
            items = [item for item in self.review.review(str(path)).items if item['code'] == 'TB1']
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['level'], 'BLOCK')
        self.assertIn('第 3 行有 9 列', items[0]['msg'])


if __name__ == '__main__':
    unittest.main()
