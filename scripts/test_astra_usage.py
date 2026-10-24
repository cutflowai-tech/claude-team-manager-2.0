"""Synthetic telemetry tests: no model calls, account access or production data."""
import copy
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest


spec = importlib.util.spec_from_file_location('astra_usage', Path(__file__).with_name('astra_usage.py'))
meter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(meter)


def context(turn='turn-1', model='gpt-6-astra'):
    return {'type': 'turn_context', 'payload': {
        'turn_id': turn, 'model': model, 'effort': 'high', 'service_tier': 'standard'}}


def usage(response='response-1', turn='turn-1', total=110, cumulative=None, model=None):
    raw = {'input_tokens': total - 10, 'cached_input_tokens': (total - 10) // 2,
           'output_tokens': 10, 'reasoning_output_tokens': 2,
           'cache_write_input_tokens': 0, 'total_tokens': total}
    payload = {'thread_id': 'thread-1', 'turn_id': turn,
               'response_id': response, 'usage': raw,
               'thread_token_usage': {'total_tokens': total if cumulative is None else cumulative}}
    if model:
        payload['model'] = model
    return {'timestamp': '2026-10-22T10:00:00Z', 'type': 'token_usage_record', 'payload': payload}


def complete(turn='turn-1'):
    return {'type': 'event_msg', 'payload': {'type': 'task_complete', 'turn_id': turn}}


class UsageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / 'rollout.jsonl'

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rows, append=False):
        with self.source.open('a' if append else 'w') as f:
            for row in rows:
                f.write(json.dumps(row) + '\n')

    def state(self, rows, end=None, start_offset=0):
        self.write(rows)
        return {'source': str(self.source), 'thread_id': 'thread-1',
                'start_offset': start_offset, 'end_turn_id': end,
                'prefix_bytes': 0, 'prefix_sha256': meter.hashlib.sha256(b'').hexdigest()}

    def test_subsets_are_not_double_counted(self):
        m = meter.capture(self.state([context(), usage()]))
        self.assertEqual(m['astra']['total_tokens'], 110)
        self.assertEqual(m['astra']['uncached_input_tokens'], 50)
        self.assertEqual(m['astra']['reasoning_output_tokens'], 2)
        self.assertFalse(m['finalized'])

    def test_duplicate_and_counter_mirror_not_added(self):
        duplicate = usage()
        duplicate['timestamp'] = '2026-10-22T10:00:01Z'
        mirror = {'type': 'event_msg', 'payload': {'type': 'token_count', 'info': {
            'total_token_usage': {'total_tokens': 110}, 'last_token_usage': {'total_tokens': 110}}}}
        m = meter.capture(self.state([context(), usage(), duplicate, mirror]))
        self.assertEqual(m['response_count'], 1)
        self.assertEqual(m['astra']['total_tokens'], 110)

    def test_conflicting_duplicate_is_unavailable(self):
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            meter.capture(self.state([context(), usage(), usage(total=120)]))

    def test_model_split_and_turn_boundary(self):
        rows = [context('old'), usage('old', 'old'), context(),
                usage('new', cumulative=220), context('turn-2', 'gpt-6.1-sol'),
                usage('sol', 'turn-2', cumulative=330)]
        state = self.state(rows)
        state['start_offset'] = len(''.join(json.dumps(x) + '\n' for x in rows[:2]).encode())
        m = meter.capture(state)
        self.assertEqual(m['astra']['total_tokens'], 110)
        self.assertEqual(m['by_model']['gpt-6.1-sol']['total_tokens'], 110)
        self.assertEqual(m['warnings'], [])

    def test_sealed_refresh_counts_final_response_but_not_new_task(self):
        state = self.state([context(), usage()], end='turn-1')
        self.assertFalse(meter.capture(state)['finalized'])
        self.write([usage('final', cumulative=220), complete(), context('unrelated'),
                    usage('unrelated', 'unrelated', cumulative=330)], append=True)
        m = meter.capture(state)
        self.assertTrue(m['finalized'])
        self.assertEqual(m['astra']['total_tokens'], 220)

    def test_missing_telemetry_is_not_zero(self):
        state = self.state([context()])
        m = meter.refresh(state)
        self.assertEqual(m['status'], 'unavailable')
        self.assertNotIn('astra', m)

    def test_missing_optional_counter_stays_unknown(self):
        row = usage()
        del row['payload']['usage']['reasoning_output_tokens']
        m = meter.capture(self.state([context(), row]))
        self.assertIsNone(m['astra']['reasoning_output_tokens'])

    def test_gap_or_reset_refuses_complete_measurement(self):
        for cumulative in (300, 10):
            with self.subTest(cumulative=cumulative), self.assertRaisesRegex(ValueError, 'Gap/reset'):
                meter.capture(self.state([context(), usage(), usage('second', cumulative=cumulative)]))

    def test_unreconciled_initial_usage_is_flagged(self):
        m = meter.capture(self.state([context(), usage(cumulative=999)]))
        self.assertTrue(m['warnings'])

    def test_trailing_partial_line_is_ignored(self):
        state = self.state([context(), usage()])
        with self.source.open('ab') as f:
            f.write(b'{"type":')
        self.assertEqual(meter.capture(state)['astra']['total_tokens'], 110)

    def test_malformed_complete_line_fails(self):
        state = self.state([context(), usage()])
        with self.source.open('ab') as f:
            f.write(b'bad-json\n')
        with self.assertRaisesRegex(ValueError, 'Malformed'):
            meter.capture(state)

    def test_unknown_model_refuses_attribution(self):
        with self.assertRaisesRegex(ValueError, 'model'):
            meter.capture(self.state([usage()]))

    def test_reported_reroute_changes_attribution(self):
        reroute = {'type': 'event_msg', 'payload': {
            'type': 'model_rerouted', 'turn_id': 'turn-1', 'to_model': 'gpt-6.1-sol'}}
        m = meter.capture(self.state([context(), usage(), reroute,
                                     usage('sol', cumulative=220)]))
        self.assertEqual(m['astra']['total_tokens'], 110)
        self.assertEqual(m['by_model']['gpt-6.1-sol']['total_tokens'], 110)

    def test_non_astra_is_not_charged_to_astra(self):
        m = meter.capture(self.state([context(model='gpt-6.1-sol'), usage()]))
        self.assertEqual(m['astra']['total_tokens'], 0)
        self.assertEqual(m['astra_response_count'], 0)

    def test_replace_source_invalidates_boundary(self):
        state = self.state([context(), usage()])
        prefix = self.source.read_bytes()[:100]
        state.update(prefix_bytes=len(prefix), prefix_sha256=meter.hashlib.sha256(prefix).hexdigest())
        self.write([context(model='gpt-6.1-sol')])
        with self.assertRaisesRegex(ValueError, 'replaced/truncated'):
            meter.capture(state)

    def accepted_run(self, strategy='astra-only', total=110):
        m = meter.capture(self.state([context(), usage(total=total), complete()], end='turn-1'))
        return {'strategy': strategy, 'comparison_key': 'same-scope-v1', 'acceptance': 'accepted',
                'evidence': '/synthetic/acceptance.md', 'measurement': m}

    def test_comparable_reduction_is_token_only(self):
        a, b = self.accepted_run(total=210), self.accepted_run('delegated', total=110)
        result = meter.compare(a, b, confirmed=True)
        self.assertAlmostEqual(result['reduction_percent']['total_tokens'], 47.62)
        self.assertIn('not billed-money', result['metric'])

    def test_increase_is_negative_and_zero_denominator_undefined(self):
        a, b = self.accepted_run(total=10), self.accepted_run('delegated', total=110)
        r = meter.compare(a, b, confirmed=True)['reduction_percent']
        self.assertEqual(r['total_tokens'], -1000)
        self.assertIsNone(r['input_tokens'])

    def test_comparison_guardrails(self):
        a, b = self.accepted_run(), self.accepted_run('delegated')
        with self.assertRaisesRegex(ValueError, 'Confirm'):
            meter.compare(a, b)
        changes = [('comparison_key', 'other'), ('acceptance', 'pending'), ('evidence', None),
                   ('strategy', 'astra-only')]
        for key, value in changes:
            bad = copy.deepcopy(b)
            bad[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                meter.compare(a, bad, confirmed=True)
        for key, value in [('finalized', False), ('warnings', ['gap']), ('settings', ['different'])]:
            bad = copy.deepcopy(b)
            bad['measurement'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                meter.compare(a, bad, confirmed=True)

    def test_ledger_contains_only_sanitized_metadata(self):
        secret = {'type': 'response_item', 'payload': {'text': 'PRIVATE_PROMPT_AND_SECRET'}}
        state = self.state([context(), secret, usage()])
        state.update(scope='synthetic test', strategy='delegated')
        meter.refresh(state)
        meter.save(self.root / 'run', state)
        ledger = meter.ledger_path(self.root / 'run')
        data = ledger.read_text()
        self.assertNotIn('PRIVATE_PROMPT_AND_SECRET', data)
        self.assertEqual(ledger.stat().st_mode & 0o777, 0o600)

    def test_cli_lifecycle_and_late_final_response(self):
        self.write([{'type': 'session_meta', 'payload': {'id': 'thread-1'}}, context(), usage()])
        run = str(self.root / 'cli-run')
        with redirect_stdout(io.StringIO()):
            meter.main(['start', '--run', run, '--source', str(self.source), '--scope', 'synthetic'])
            self.write([context('turn-2'), usage('second', 'turn-2', cumulative=220)], append=True)
            meter.main(['checkpoint', '--run', run, '--phase', 'review'])
            meter.main(['finish', '--run', run, '--accepted', '--evidence', '/synthetic/accepted.md'])
            provisional = json.loads(meter.ledger_path(run).read_text())
            self.assertFalse(provisional['measurement']['finalized'])
            self.write([usage('final', 'turn-2', cumulative=330), complete('turn-2'),
                        context('unrelated'), usage('later', 'unrelated', cumulative=440)], append=True)
            meter.main(['report', '--run', run])
        final = json.loads(meter.ledger_path(run).read_text())
        self.assertTrue(final['measurement']['finalized'])
        self.assertEqual(final['measurement']['astra']['total_tokens'], 330)
        self.assertEqual(len(final['checkpoints']), 1)
        self.assertEqual(final['acceptance'], 'accepted')
        self.assertEqual(final['end_turn_id'], 'turn-2')


if __name__ == '__main__':
    unittest.main()
