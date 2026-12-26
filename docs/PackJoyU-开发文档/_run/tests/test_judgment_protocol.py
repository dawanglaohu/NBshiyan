"""Jev response validation and explicit calibration configuration regressions."""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import unittest
import tempfile
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
SCRIPT = (BASE if BASE.name == '_run' else BASE / 'scripts') / 'typesafe_ask.py'
spec = importlib.util.spec_from_file_location('strict_typesafe', SCRIPT)
ts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ts)

STATE = {'requirement': 'Preserve behavior', 'task': {'title': 'Retry', 'accept': 'One retry'},
         'conflict': 'Repeated retries', 'options': {'A': 'Retry once', 'B': 'Return error'}}


def response():
    return {'model': 'jev-1.13.0', 'usage': {'input_tokens': 12, 'output_tokens': 4}, 'answers': {
        'pick': {'type': 'choice', 'choice': 'B', 'confidence': .2, 'probabilities': {'A': .4, 'B': .6}},
        'spec_change': {'type': 'noul', 'noul': .1}, 'outside_stack': {'type': 'noul', 'noul': .1},
        'needs_owner': {'type': 'noul', 'noul': .1}, 'reversible': {'type': 'noul', 'noul': .9}}}


class StrictJudgmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='judgment-protocol-')
        self.addCleanup(self.tmp.cleanup)
        self.log = str(Path(self.tmp.name) / 'judgments.jsonl')

    def call(self, resp=None, argv=None, key='fixture-key'):
        stream = io.StringIO()
        with patch.object(ts, 'find_key', return_value=(key, 'fixture', [])), \
                patch.object(ts, 'run_request', return_value=(200, resp, {})) as request, \
                contextlib.redirect_stdout(stream):
            code = ts.main(['--log', self.log] + (argv or ['run', 'adjudicate', '--state-json', json.dumps(STATE)]))
        return code, json.loads(stream.getvalue()), request.call_count

    def test_complete_low_confidence_response_keeps_take(self):
        code, out, calls = self.call(response())
        self.assertEqual((code, calls, out['verdicts']['adopt']['action']), (0, 1, 'take'))
        self.assertEqual(out['verdicts']['adopt']['confidence'], 'low')

    def test_missing_model_question_fields_and_probability_are_blocked(self):
        mutations = [lambda r: r.pop('model'), lambda r: r['answers'].pop('needs_owner'),
                     lambda r: r['answers']['needs_owner'].pop('noul'),
                     lambda r: r['answers']['pick'].pop('probabilities'),
                     lambda r: r['answers']['pick']['probabilities'].pop('A'),
                     lambda r: r['answers']['pick'].update(choice='Z'),
                     lambda r: r['answers']['pick'].update(type='score'),
                     lambda r: r['answers'].update(extra={'type': 'noul', 'noul': .1})]
        for change in mutations:
            with self.subTest(change=change):
                r = response(); change(r)
                code, out, _ = self.call(r)
                self.assertNotEqual(code, 0)
                self.assertEqual(out['status'], 'blocked')
                self.assertEqual(out['judgmentState'], 'awaiting_judgment')
                self.assertNotIn('verdicts', out)

    def test_nonfinite_or_out_of_range_numbers_are_blocked(self):
        for value in (float('nan'), float('inf'), -.1, 1.1, True, '0.2'):
            with self.subTest(value=value):
                r = response(); r['answers']['needs_owner']['noul'] = value
                code, out, _ = self.call(r)
                self.assertNotEqual(code, 0)
                self.assertEqual(out['status'], 'blocked')

    def test_log_preserves_unreported_usage_without_fabricating_counts(self):
        r = response(); r['usage'] = {}
        self.assertEqual(self.call(r)[0], 0)
        record = json.loads(Path(self.log).read_text(encoding='utf-8'))
        self.assertEqual(record['usage'], {})
        self.assertFalse(record['usageReported'])
        self.assertEqual(record['options'], STATE['options'])
        self.assertEqual(record['action'], 'take')

    def test_owner_unsure_requires_authorization(self):
        r = response(); r['answers']['needs_owner']['noul'] = .5
        self.assertEqual(self.call(r)[1]['verdicts']['adopt']['action'], 'red_line')

    def test_disabled_calibration_never_reads_state_or_calls_provider(self):
        args = ['--enabled', 'false', '--config-source', '_run/presentation.json#calibration.enabled',
                'run', 'review', '--state', 'absent-state.json']
        code, out, calls = self.call(argv=args)
        self.assertEqual((code, out['status'], calls), (0, 'disabled', 0))
        self.assertEqual(out['source'], '_run/presentation.json#calibration.enabled')

    def test_calibration_requires_explicit_configuration_and_key(self):
        args = ['run', 'review', '--state-json', '{"diff":"x"}']
        self.assertEqual(self.call(argv=args)[1]['code'], 'CALIBRATION_CONFIG_MISSING')
        args = ['--enabled', 'true', '--config-source', 'project#calibration.enabled'] + args
        code, out, calls = self.call(argv=args, key=None)
        self.assertEqual((out['status'], out['code'], calls), ('blocked', 'CREDENTIAL_MISSING', 0))

    def test_required_adjudication_cannot_be_disabled(self):
        args = ['--enabled', 'false', '--config-source', 'project#calibration.enabled',
                'run', 'adjudicate', '--state-json', json.dumps(STATE)]
        self.assertEqual(self.call(argv=args)[1]['code'], 'REQUIRED_JUDGMENT_DISABLED')

    def test_granularity_asks_about_semantics_without_creating_formal_verdict(self):
        q = ts.t_task({'task': {'title': 'x', 'input': 'y', 'output': 'z', 'accept': 'a'}})
        self.assertIn('granularity', q)
        self.assertEqual(set(q['granularity']['criteria']), {'keep', 'split', 'insufficient_data'})
        self.assertNotIn('formal_verdict', q)


if __name__ == '__main__':
    unittest.main()