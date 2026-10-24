#!/usr/bin/env python3
"""Measure recorded Codex usage for one coordinator run; never read credentials.

The local rollout format is version-dependent. Unsupported/missing native usage
is unavailable, not zero. Only sanitized usage metadata is written to the ledger.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile


FIELDS = ('input_tokens', 'cached_input_tokens', 'output_tokens', 'total_tokens')
OPTIONAL = ('reasoning_output_tokens', 'cache_write_input_tokens')


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temp = tempfile.mkstemp(prefix='.usage-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream, indent=2, ensure_ascii=False)
            stream.write('\n')
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def events(path):
    """Ignore only an unfinished final line while the app appends to the log."""
    with Path(path).open('rb') as stream:
        while True:
            offset = stream.tell()
            line = stream.readline()
            if not line:
                break
            try:
                item = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                if not line.endswith(b'\n') and not stream.read(1):
                    break
                raise ValueError('Malformed rollout record; measurement unavailable') from None
            if not isinstance(item, dict):
                raise ValueError('Unsupported rollout record')
            yield offset, item


def locate(source, thread_id, codex_home=None):
    if source:
        return Path(source).expanduser().resolve()
    if not thread_id or not re.fullmatch(r'[a-zA-Z0-9-]+', thread_id):
        raise ValueError('Supply --source or a valid --thread-id / CODEX_THREAD_ID')
    home = Path(codex_home or os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    matches = []
    for folder in ('sessions', 'archived_sessions'):
        matches.extend((home / folder).rglob('*' + thread_id + '.jsonl'))
    if len(matches) != 1:
        raise ValueError('Expected one matching rollout; supply its exact --source')
    return matches[0].resolve()


def latest_context(path):
    result = None
    for offset, item in events(path):
        if item.get('type') == 'turn_context':
            payload = item.get('payload', {})
            if payload.get('turn_id'):
                result = (offset, payload['turn_id'])
    if result is None:
        raise ValueError('No turn boundary found; measurement unavailable')
    return result


def validated_usage(raw):
    if not isinstance(raw, dict):
        raise ValueError('Native usage record has no usage object')
    result = {}
    for key in FIELDS + OPTIONAL:
        value = raw.get(key)
        if value is None and key in OPTIONAL:
            result[key] = None
            continue
        if type(value) is not int or value < 0:
            raise ValueError('Missing/invalid native token counter: ' + key)
        result[key] = value
    if result['cached_input_tokens'] > result['input_tokens']:
        raise ValueError('Cached input exceeds total input')
    if result['input_tokens'] + result['output_tokens'] != result['total_tokens']:
        raise ValueError('Inconsistent native token totals')
    for subset, total in (('reasoning_output_tokens', 'output_tokens'),
                          ('cache_write_input_tokens', 'input_tokens')):
        if result[subset] is not None and result[subset] > result[total]:
            raise ValueError('Inconsistent native token subset: ' + subset)
    return result


def summed(rows):
    if not rows:
        return dict.fromkeys(FIELDS + OPTIONAL + ('uncached_input_tokens',), 0)
    totals = {}
    for key in FIELDS + OPTIONAL:
        values = [row[key] for row in rows]
        totals[key] = None if any(v is None for v in values) else sum(values)
    totals['uncached_input_tokens'] = totals['input_tokens'] - totals['cached_input_tokens']
    return totals


def capture(state):
    path = Path(state['source'])
    with path.open('rb') as stream:
        prefix = stream.read(state['prefix_bytes'])
    if hashlib.sha256(prefix).hexdigest() != state['prefix_sha256']:
        raise ValueError('Rollout was replaced/truncated; original boundary is invalid')
    contexts, records, completed = {}, {}, set()
    previous_total = None
    last_context = None
    end_seen = False
    end_turn = state.get('end_turn_id')
    warnings = []
    for offset, item in events(path):
        payload = item.get('payload', {})
        kind = item.get('type')
        if kind == 'turn_context':
            turn = payload.get('turn_id')
            if end_seen and turn != end_turn:
                break  # A refresh never includes the next unrelated coordinator turn.
            if offset >= state['start_offset'] and turn == end_turn:
                end_seen = True
            last_context = payload
            if turn:
                contexts[turn] = dict(payload)
        if offset < state['start_offset']:
            if kind == 'token_usage_record' and payload.get('thread_id') == state['thread_id']:
                previous_total = payload.get('thread_token_usage', {}).get('total_tokens')
            continue
        if kind == 'event_msg' and payload.get('type') == 'task_complete':
            completed.add(payload.get('turn_id'))
        if kind == 'event_msg' and payload.get('type') in ('model_rerouted', 'model/rerouted'):
            target = payload.get('to_model') or payload.get('toModel')
            turn = payload.get('turn_id') or payload.get('turnId')
            if turn in contexts and target:
                contexts[turn] = dict(contexts[turn], model=target)
        if kind != 'token_usage_record':
            continue  # Never also sum the mirrored event_msg/token_count counters.
        if payload.get('thread_id') != state['thread_id']:
            warnings.append('Excluded usage attributed to another thread')
            continue
        turn = payload.get('turn_id')
        context = contexts.get(turn, {})
        model = payload.get('model') or context.get('model')
        if not model:
            raise ValueError('Native usage cannot be attributed to a recorded model')
        response_id = payload.get('response_id')
        if not response_id:
            raise ValueError('Native usage lacks a response ID for deduplication')
        record = {
            'model': model, 'turn_id': turn,
            'effort': context.get('effort'), 'service_tier': context.get('service_tier'),
            'usage': validated_usage(payload.get('usage')),
            'timestamp': item.get('timestamp'),
        }
        if response_id in records:
            previous = {k: v for k, v in records[response_id].items() if k != 'timestamp'}
            current = {k: v for k, v in record.items() if k != 'timestamp'}
            if previous != current:
                raise ValueError('Conflicting duplicate response usage')
            continue
        cumulative = payload.get('thread_token_usage', {}).get('total_tokens')
        if type(cumulative) is not int:
            warnings.append('Response coverage could not be reconciled with thread counters')
        elif previous_total is None:
            if cumulative != record['usage']['total_tokens']:
                warnings.append('Initial native counter includes unobserved usage')
        elif cumulative - previous_total != record['usage']['total_tokens']:
            raise ValueError('Gap/reset in native cumulative counters; complete usage is unavailable')
        previous_total = cumulative
        records[response_id] = record
    if not records:
        raise ValueError('No supported native usage records in this interval; not zero usage')
    by_model = {}
    for model in sorted({r['model'] for r in records.values()}):
        by_model[model] = summed([r['usage'] for r in records.values() if r['model'] == model])
    astra = [r for r in records.values() if re.match(r'^gpt-6-astra(?:$|[-.])', r['model'])]
    return {
        'status': 'measured', 'source_format': 'local-rollout/token_usage_record',
        'updated_at': now(), 'through_timestamp': list(records.values())[-1]['timestamp'],
        'response_count': len(records), 'astra_response_count': len(astra),
        'by_model': by_model, 'astra': summed([r['usage'] for r in astra]),
        'settings': sorted({json.dumps({k: r[k] for k in ('model', 'effort', 'service_tier')},
                                      sort_keys=True) for r in astra}),
        'finalized': bool(end_turn and end_turn in completed),
        'warnings': sorted(set(warnings)),
        'coverage': 'One coordinator thread from the start of the turn containing start; '
                    'through finish turn if sealed. Active-turn final usage may not yet be recorded. '
                    'Reasoning is a subset of output; cached input is a subset of input. '
                    'Recorded token activity is not an invoice or subscription quota percentage.',
        'latest_turn_id': last_context.get('turn_id') if last_context else None,
    }


def refresh(state):
    try:
        state['measurement'] = capture(state)
    except (OSError, ValueError) as exc:
        state['measurement'] = {'status': 'unavailable', 'reason': str(exc), 'updated_at': now()}
    return state['measurement']


def ledger_path(run):
    return Path(run).expanduser().resolve() / 'usage' / 'astra-usage.json'


def save(run, state):
    path = ledger_path(run)
    write_json(path, state)
    m = state['measurement']
    lines = ['# Coordinator usage', '', 'Scope: ' + state['scope'],
             'Strategy: ' + state['strategy'], 'Telemetry: ' + m['status'],
             'Acceptance: ' + state.get('acceptance', 'pending'), '']
    if m['status'] == 'measured':
        lines += ['| Astra token category | Recorded count |', '|---|---:|']
        lines += ['| ' + k + ' | ' + str(v) + ' |' for k, v in m['astra'].items()]
        lines += ['', 'Finalized through completed finish turn: ' + str(m['finalized']),
                  'Other coordinator models: ' + ', '.join(m['by_model']),
                  'Coverage: ' + m['coverage']]
        lines += ['Warning: ' + warning for warning in m['warnings']]
    else:
        lines += [m['reason']]
    lines += ['', 'Savings: not measured without a comparable accepted baseline.',
              'Claude monetary cost is excluded from this user\'s objective.']
    report = path.with_suffix('.md')
    report.write_text('\n'.join(lines) + '\n')
    report.chmod(0o600)


def compare(baseline, candidate, confirmed=False):
    if not confirmed:
        raise ValueError('Confirm matched scope, acceptance, complexity and settings with --confirm-comparable')
    if baseline['strategy'] != 'astra-only' or candidate['strategy'] != 'delegated':
        raise ValueError('Expected a measured Astra-only baseline and a delegated candidate')
    key = baseline.get('comparison_key')
    if not key or key != candidate.get('comparison_key'):
        raise ValueError('Both runs need the same acceptance/scope comparison key')
    for run in (baseline, candidate):
        m = run['measurement']
        if run.get('acceptance') != 'accepted' or not run.get('evidence'):
            raise ValueError('Both deliverables need acceptance evidence')
        if m['status'] != 'measured' or not m['finalized'] or m['warnings']:
            raise ValueError('Both runs need complete, warning-free recorded coverage')
    a, b = baseline['measurement'], candidate['measurement']
    if a['settings'] != b['settings']:
        raise ValueError('Astra model/effort/service settings differ; no automatic comparison')
    if a['astra']['total_tokens'] == 0:
        raise ValueError('Baseline has no measured Astra usage')
    reduction = {}
    for key in FIELDS + ('uncached_input_tokens',):
        old, new = a['astra'][key], b['astra'][key]
        reduction[key] = None if old == 0 else round(100 * (old - new) / old, 2)
    return {
        'metric': 'Recorded Astra token reduction, not billed-money or quota savings',
        'comparison_key': baseline['comparison_key'], 'reduction_percent': reduction,
        'baseline': a['astra'], 'delegated': b['astra'],
        'limit': 'Comparable accepted runs are observational evidence, not a controlled causal experiment. '
                 'Different cache/output mixes prevent inferring cost savings from total-token reduction.',
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    start = sub.add_parser('start')
    start.add_argument('--run', required=True)
    start.add_argument('--scope', required=True)
    start.add_argument('--comparison-key')
    start.add_argument('--strategy', choices=('delegated', 'astra-only'), default='delegated')
    start.add_argument('--source')
    start.add_argument('--thread-id')
    start.add_argument('--codex-home')
    for name in ('checkpoint', 'finish', 'report'):
        p = sub.add_parser(name)
        p.add_argument('--run', required=True)
        if name == 'checkpoint':
            p.add_argument('--phase', required=True,
                           choices=('planning', 'dispatch', 'review', 'integration', 'delivery', 'rework'))
        if name == 'finish':
            p.add_argument('--accepted', action='store_true')
            p.add_argument('--evidence')
    p = sub.add_parser('compare')
    p.add_argument('--baseline', required=True)
    p.add_argument('--candidate', required=True)
    p.add_argument('--confirm-comparable', action='store_true')
    args = parser.parse_args(argv)
    if args.command == 'compare':
        states = []
        for run in (args.baseline, args.candidate):
            state = json.loads(ledger_path(run).read_text())
            if not state.get('measurement', {}).get('finalized'):
                refresh(state)
                save(run, state)
            states.append(state)
        print(json.dumps(compare(*states, confirmed=args.confirm_comparable), indent=2))
        return
    path = ledger_path(args.run)
    if args.command == 'start':
        if path.exists():
            raise ValueError('Run already measured; use checkpoint/report or a new run directory')
        state = {'schema_version': 1, 'scope': args.scope, 'comparison_key': args.comparison_key,
                 'strategy': args.strategy, 'started_at': now(), 'checkpoints': [],
                 'acceptance': 'pending', 'end_turn_id': None}
        try:
            thread_id = args.thread_id or (os.environ.get('CODEX_THREAD_ID') if not args.source else None)
            source = locate(args.source, thread_id, args.codex_home)
            offset, turn = latest_context(source)
            if not thread_id:
                for _, item in events(source):
                    if item.get('type') == 'session_meta':
                        thread_id = item.get('payload', {}).get('id')
                        break
            if not thread_id:
                raise ValueError('Cannot establish source thread identity')
            with source.open('rb') as stream:
                prefix = stream.read(4096)
            state.update(source=str(source), thread_id=thread_id, start_offset=offset,
                         start_turn_id=turn, prefix_bytes=len(prefix),
                         prefix_sha256=hashlib.sha256(prefix).hexdigest())
            refresh(state)
        except (OSError, ValueError) as exc:
            state['measurement'] = {'status': 'unavailable', 'reason': str(exc), 'updated_at': now()}
    else:
        state = json.loads(path.read_text())
        if 'source' not in state:
            print(json.dumps(state['measurement'], indent=2))
            return
        if args.command == 'finish':
            if state.get('end_turn_id'):
                raise ValueError('Run is already sealed; report refreshes the original finish boundary')
            if args.accepted and not args.evidence:
                raise ValueError('--accepted requires a path/URL to acceptance evidence')
            state['end_turn_id'] = latest_context(state['source'])[1]
            state['acceptance'] = 'accepted' if args.accepted else 'not-accepted'
            state['evidence'] = args.evidence
        m = refresh(state)
        if args.command == 'checkpoint':
            if state.get('end_turn_id'):
                raise ValueError('Run is sealed; use report')
            state['checkpoints'].append({'phase': args.phase, 'timestamp': now(), 'measurement': m})
    save(args.run, state)
    print(json.dumps(state['measurement'], indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError) as error:
        print('Usage measurement: ' + str(error), file=sys.stderr)
        sys.exit(1)
