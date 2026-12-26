"""Explicit immutable batch import, strict schema, numeric rounds and shared UI."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS=Path(__file__).resolve().parents[1]
if (SCRIPTS/'scripts').is_dir():SCRIPTS/='scripts'
sys.path.insert(0,str(SCRIPTS));sys.path.insert(0,str(Path(__file__).resolve().parent))
import build_docs
import handoff_contract as hc
import maintain_docs as maintenance
import test_prompt_routing as routing
from test_maintenance import fixture

# Historical input is used only by explicit migration scenarios.
RECORD='---\nbatch: {batch}\ntasks: {tasks}\ndate: {date}\nverdict: {verdict}\ntests: pass\npr: none\nnote: 历史收口\n---\n\n## 交付了什么\n任务结果。\n'

def record_text(name,round=1,batch=1,tasks='M1-T1, M1-T2, M1-T3',verdict='clean',tests='pass',required_checks='["acceptance"]',extra='',body='',date='2026-11-10'):
    return ('---\nid: '+name+'\nround: '+str(round)+'\nbatch: '+str(batch)+'\ntasks: '+tasks+'\ndate: '+date+'\nverdict: '+verdict+'\ntests: '+tests+'\nrequired_checks: '+required_checks+'\npr: none\nnote: 已核验本轮结果\n'+extra+'\n---\n\n'+body+'\n')

def write_record(root,name,**kwargs):
    path=Path(root)/'_run/batches'/(name+'.md');path.parent.mkdir(parents=True,exist_ok=True);path.write_text(record_text(name,**kwargs),encoding='utf-8');return path

class BatchWrapupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='batch-v2-');self.addCleanup(self.temp.cleanup);self.base=Path(self.temp.name);self.doc=fixture(self.base)
    def test_read_does_not_implicitly_import_or_write(self):
        path=write_record(self.doc,'round-1');before=path.read_bytes()
        self.assertEqual(build_docs.read_batch_records(self.doc),{});self.assertFalse((self.doc/'_run/batch-records').exists());self.assertEqual(path.read_bytes(),before)
    def test_explicit_import_preserves_source_and_numeric_rounds(self):
        first=write_record(self.doc,'round-2',round=2);before=(first.read_bytes(),first.stat().st_mtime_ns)
        build_docs.import_batch_records(self.doc);write_record(self.doc,'round-10',round=10)
        records=build_docs.import_batch_records(self.doc);self.assertEqual(sorted(r['round'] for r in records.values()),[2,10]);self.assertEqual((first.read_bytes(),first.stat().st_mtime_ns),before)
    def test_invalid_enum_is_rejected_before_publication(self):
        write_record(self.doc,'round-1',verdict='typo')
        with self.assertRaisesRegex(ValueError,'BATCH_ENUM_INVALID'):build_docs.import_batch_records(self.doc)
        self.assertFalse((self.doc/'_run/batch-records/round-1.json').exists())
    def test_same_round_and_changed_source_are_rejected(self):
        p=write_record(self.doc,'first');build_docs.import_batch_records(self.doc);write_record(self.doc,'second')
        with self.assertRaisesRegex(ValueError,'BATCH_ROUND_DUPLICATE'):build_docs.import_batch_records(self.doc)
        p.write_text(p.read_text(encoding='utf-8')+'changed',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'BATCH_SOURCE_CHANGED'):build_docs.read_batch_records(self.doc)
    def test_batch_output_is_conditional_and_matches_export(self):
        routing.PromptRoutingTests.setUpClass.__func__(routing.PromptRoutingTests);helper=routing.PromptRoutingTests();p=routing.payload_for('M1-T1');p['handoff']['contracts']['M1-T1']['context']['capabilities']=['cli']
        export=helper.compiled(p)['batches']['0'];self.assertIn('本批任务全部MERGED',export['wrapup']);self.assertIn('--batches',export['wrapup']);self.assertIn('退出码',export['wrapup']);self.assertEqual(helper.browser(p)['pure0'],export['wrapup'])
    def test_immutable_import_is_idempotent(self):
        write_record(self.doc,'round-1');build_docs.import_batch_records(self.doc);record=self.doc/'_run/batch-records/round-1.json';before=(record.read_bytes(),record.stat().st_mtime_ns)
        build_docs.import_batch_records(self.doc);self.assertEqual((record.read_bytes(),record.stat().st_mtime_ns),before)
    def test_skipped_requires_no_mandatory_checks_and_evidence_source(self):
        write_record(self.doc,'bad',tests='skipped',extra='skip_reason: 环境缺失\nskip_source: config')
        with self.assertRaisesRegex(ValueError,'BATCH_REQUIRED_CHECK_BLOCKED'):build_docs.import_batch_records(self.doc)
    def test_valid_no_required_checks_can_be_skipped(self):
        write_record(self.doc,'none-required',tests='skipped',required_checks='[]',extra='skip_reason: 本轮所有执行检查显式关闭且无必需项\nskip_source: confirmed-checklist')
        self.assertEqual(build_docs.import_batch_records(self.doc)['none-required']['tests'],'skipped')
    def test_missing_round_demands_explicit_migration(self):
        p=write_record(self.doc,'old');p.write_text(RECORD.format(batch=1,tasks='M1-T1',date='2026-01-01',verdict='clean'),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'BATCH_MIGRATION_REQUIRED'):build_docs.import_batch_records(self.doc)
    def test_round_10_does_not_sort_before_2_in_js(self):
        routing.PromptRoutingTests.setUpClass.__func__(routing.PromptRoutingTests);helper=routing.PromptRoutingTests();p=routing.payload_for('M1-T1');p['batchRecords']={'r10':dict(round=10,tasks=['M1-T1'],verdict='clean',tests='pass'),'r2':dict(round=2,tasks=['M1-T1'],verdict='open',tests='fail')}
        script="const fs=require('fs'),vm=require('vm'),i=JSON.parse(fs.readFileSync(0,'utf8')),c={D:i.payload,DT:i.payload.data,PR:i.payload.pres,window:{},localStorage:{getItem:()=>null}};vm.createContext(c);vm.runInContext(i.core,c);console.log(JSON.stringify(c.batchRecord(0).round));"
        self.assertEqual(helper.run_node(['node','-e',script],{'payload':p,'core':helper.core}),10)

if __name__=='__main__':unittest.main()
