#!/usr/bin/env python3
"""Isolated Claude Code or Codex workers. Run --help; state stays outside the source."""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

EXCLUDED = {'.git', 'node_modules', '.next', '__pycache__', '.venv', 'venv', 'dist', 'build', 'target', '.cache'}
SECRET_NAMES = {'.env', '.env.local', '.env.production', '.env.development', '.env.test', 'id_rsa', 'id_ed25519', '.npmrc', '.pypirc'}


def fail(message):
    raise ValueError(message)


def atomic(path, data):
    path = Path(path)
    fd, name = tempfile.mkstemp(prefix='.state-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def read(path):
    return json.loads(Path(path).read_text())


@contextlib.contextmanager
def locked(run):
    with (run / '.lock').open('a') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def command(args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, stderr=subprocess.PIPE).decode().strip()


def relpath(value):
    p = PurePosixPath(value)
    if not value or p.is_absolute() or any(x in ('', '.', '..') for x in value.split('/')) or '\\' in value:
        fail('Ownership paths must be exact, normalized relative file paths')
    if any(x in EXCLUDED for x in p.parts) or sensitive(p):
        fail('Ownership cannot include metadata, build output, dependencies or credentials')
    return str(p)


def sensitive(path):
    return any(part in SECRET_NAMES or part in ('secrets', '.ssh') or part.endswith(('.pem', '.key', '.p12')) or (part.startswith('.env.') and not part.endswith(('example', 'sample', 'template'))) for part in path.parts)


def safe(root, relative):
    p = root / relative
    for part in [p, *p.parents]:
        if part == root.parent:
            break
        if part.is_symlink():
            fail('Symlink refused: ' + relative)
    if not p.resolve().is_relative_to(root.resolve()):
        fail('Path escapes workspace: ' + relative)
    return p


def digest(path):
    if not path.exists():
        return None
    if not path.is_file() or path.is_symlink():
        fail('Expected regular file: ' + str(path))
    return {'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'executable': bool(path.stat().st_mode & 0o111)}


def files(root, source=False):
    """Snapshot source respects git ignore; auditing observes ignored extra files too."""
    if source and (root / '.git').exists():
        raw = subprocess.check_output(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], cwd=root)
        candidates = [os.fsdecode(p) for p in raw.split(b'\0') if p]
    else:
        candidates = []
        for base, dirs, names in os.walk(root, followlinks=False):
            dirs[:] = [d for d in dirs if d not in EXCLUDED]
            for d in dirs:
                if (Path(base) / d).is_symlink():
                    fail('Symlink directory refused: ' + str(Path(base) / d))
            candidates.extend(str((Path(base) / n).relative_to(root)) for n in names)
    result = {}
    for name in sorted(set(candidates)):
        p = PurePosixPath(name)
        if any(x in EXCLUDED for x in p.parts) or (source and sensitive(p)):
            continue
        target = safe(root, name)
        if target.exists():
            result[name] = digest(target)
    return result


def state_path(run, name):
    if not re.fullmatch(r'[a-z][a-z0-9_-]{0,39}', name):
        fail('Worker name must match [a-z][a-z0-9_-]{0,39}')
    return run / 'workers' / name / 'state.json'


def load_worker(run, name):
    return read(state_path(run, name))


def managed_alive(worker):
    pid = worker.get('pid')
    if not pid:
        return False
    try:
        args = command(['ps', '-p', str(pid), '-o', 'command='])
        return worker.get('token', 'INVALID') in args and '_run' in args
    except subprocess.CalledProcessError:
        return False


def group_members(pgid):
    if not pgid:
        return []
    probe = subprocess.Popen(['ps', '-axo', 'pid=,pgid=,stat='], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    output, _ = probe.communicate()
    if probe.returncode:
        fail('Cannot inspect managed process group')
    rows = output.decode().splitlines()
    return [int(parts[0]) for row in rows if len(parts := row.split()) >= 3 and parts[0] != str(probe.pid) and parts[1] == str(pgid) and not parts[2].startswith('Z')]


def group_alive(pid):
    return bool(group_members(pid))


def drain_children():
    """Supervisor owns this session; leave no background writers after completion."""
    own = os.getpid()
    pgid = os.getpgrp()
    if pgid != own:
        fail('Supervisor does not own its process group')
    if not any(pid != own for pid in group_members(pgid)):
        return
    previous = signal.signal(signal.SIGTERM, signal.SIG_IGN)
    try:
        os.killpg(pgid, signal.SIGTERM)
        deadline = time.monotonic() + 3
        while any(pid != own for pid in group_members(pgid)) and time.monotonic() < deadline:
            time.sleep(0.05)
        for pid in group_members(pgid):
            if pid != own and pid in group_members(pgid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        deadline = time.monotonic() + 3
        while any(pid != own for pid in group_members(pgid)) and time.monotonic() < deadline:
            time.sleep(0.05)
        if any(pid != own for pid in group_members(pgid)):
            fail('Worker left live background processes; inspect managed group')
    finally:
        signal.signal(signal.SIGTERM, previous)


def live(worker):
    return worker.get('status') in ('starting', 'running') and managed_alive(worker)


def init(args):
    project = Path(args.project).resolve()
    run = Path(args.run).resolve()
    if not project.is_dir() or run.exists() or run.is_relative_to(project) or project.is_relative_to(run):
        fail('Project must exist; run must be new and outside project')
    def snapshot():
        items = files(project, source=True)
        for value in args.include:
            name = relpath(value)
            target = safe(project, name)
            if not target.is_file():
                fail('Included input must be an existing regular file: ' + name)
            items[name] = digest(target)
        return items
    manifest = snapshot()
    run.mkdir(parents=True, mode=0o700)
    baseline = run / 'baseline'
    baseline.mkdir()
    for name in manifest:
        dest = baseline / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(safe(project, name), dest)
    # Detect source edits that raced the snapshot; leave source untouched.
    if snapshot() != manifest or files(baseline) != manifest:
        fail('Source changed while snapshotting; initialize a fresh run')
    command(['git', 'init', '-q'], baseline)
    command(['git', 'add', '-f', '--', '.'], baseline)
    command(['git', '-c', 'user.name=Claude Team Snapshot', '-c', 'user.email=local@invalid', '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false', 'commit', '--allow-empty', '-qm', 'Isolated working-copy snapshot'], baseline)
    (run / 'workers').mkdir()
    (run / 'workspaces').mkdir()
    atomic(run / 'run.json', {'project': str(project), 'baseline': manifest, 'created_at': time.time(), 'source_git': (project / '.git').exists()})
    return {'run': str(run), 'files': len(manifest)}


def add(args, run):
    config = read(run / 'run.json')
    owns = sorted(set(relpath(x) for x in args.own))
    if any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_:-]{0,99}', skill) for skill in args.skill):
        fail('Skill names must be simple installed skill identifiers')
    if any(a != b and (a.startswith(b + '/') or b.startswith(a + '/')) for a in owns for b in owns):
        fail('Owned file paths conflict as file and directory')
    task = Path(args.task_file).read_text()
    sp = state_path(run, args.worker)
    if sp.exists():
        fail('Worker already exists')
    for other in (run / 'workers').glob('*/state.json'):
        if any(a == b or a.startswith(b + '/') or b.startswith(a + '/') for a in read(other)['owns'] for b in owns):
            fail('Owned file overlaps another worker')
    workspace = run / 'workspaces' / args.worker
    if workspace.exists():
        fail('Worker workspace already exists; inspect and recover it before retrying')
    for own in owns:
        p = safe(run / 'baseline', own)
        if p.exists() and not p.is_file():
            fail('Ownership is files only')
    try:
        if config['source_git']:
            command(['git', 'worktree', 'add', '--detach', str(workspace), 'HEAD'], run / 'baseline')
        else:
            shutil.copytree(run / 'baseline', workspace, ignore=shutil.ignore_patterns('.git'))
        sp.parent.mkdir()
        (sp.parent / 'task.txt').write_text(task)
        worker = {'name': args.worker, 'provider': args.provider, 'workspace': str(workspace),
                  'owns': owns, 'skills': sorted(set(args.skill)),
                  'session_id': str(uuid.uuid4()) if args.provider == 'claude' else None,
                  'status': 'ready', 'attempt': 0}
        atomic(sp, worker)
    except Exception:
        if workspace.exists():
            if config['source_git']:
                command(['git', 'worktree', 'remove', '--force', str(workspace)], run / 'baseline')
            else:
                shutil.rmtree(workspace)
        if sp.parent.exists() and not sp.exists():
            shutil.rmtree(sp.parent)
        raise
    return worker


def launch(args, run, resume=False):
    w = load_worker(run, args.worker)
    provider = w.get('provider', 'claude')
    if w.get('merged_at'):
        fail('Worker was merged; start a new baseline and worker for dependent work')
    if live(w) or group_alive(w.get('pid')):
        fail('Worker or previous process-group children are still running; stop before resuming')
    if resume and w['attempt'] == 0:
        fail('Cannot resume a worker never launched')
    if resume and provider == 'codex' and not w.get('session_id'):
        previous = state_path(run, args.worker).parent / f"events-{w['attempt']}.jsonl"
        if previous.exists():
            for line in previous.read_text(errors='replace').splitlines():
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get('type') == 'thread.started' and event.get('thread_id'):
                    w['session_id'] = event['thread_id']
                    break
        if not w.get('session_id'):
            fail('Codex session ID is unavailable; preserve files and start a new worker')
    if not resume and w['attempt'] > 0:
        fail('Use resume for an existing session')
    if sum(group_alive(read(p).get('pid')) for p in (run / 'workers').glob('*/state.json')) >= 6:
        fail('Maximum six active workers')
    task = Path(args.task_file).read_text() if getattr(args, 'task_file', None) else (state_path(run, args.worker).parent / 'task.txt').read_text()
    prompt = ('You are one worker in a coordinated project. Work only in this workspace.\n'
              'Exact files you may change: ' + json.dumps(w['owns']) + '\n'
              'Relevant installed skills: ' + json.dumps(w.get('skills', [])) + '. Use a relevant skill when available; report any missing skill.\n'
              'Other files are reference only. Do not commit, push, deploy, spawn workers, or alter external systems. '
              'If shared changes or permissions are needed, report blocked with the precise reason. '
              'Run relevant checks; report changed paths, checks/results and blockers.\n\nTask:\n' + task)
    executable = shutil.which(provider)
    if not executable:
        fail(provider + ' executable not found in PATH')
    if provider == 'codex' and args.allowed_tools:
        fail('--allowed-tools applies only to Claude workers')
    if provider == 'codex' and args.effort != 'medium':
        fail('--effort applies only to Claude workers; Codex keeps its configured model and effort')
    attempt = w['attempt'] + 1
    folder = state_path(run, args.worker).parent
    (folder / f'prompt-{attempt}.txt').write_text(prompt)
    token = str(uuid.uuid4())
    w.pop('approval', None)
    w.update(status='starting', token=token, attempt=attempt, started_at=time.time(), pid=None,
             exit_code=None, requested_effort=args.effort if provider == 'claude' else None)
    if provider == 'claude':
        cmd = [executable, '-p', '--output-format', 'stream-json', '--verbose', '--effort', args.effort,
               '--resume' if resume else '--session-id', w['session_id']]
        if args.allowed_tools:
            cmd += ['--allowedTools', args.allowed_tools]
    else:
        config = read(run / 'run.json')
        cmd = [executable, 'exec']
        if resume:
            cmd += ['resume', '--json']
        else:
            cmd += ['--json', '--sandbox', 'workspace-write']
        if not config['source_git']:
            cmd.append('--skip-git-repo-check')
        if resume:
            cmd.append(w['session_id'])
        cmd.append('-')
    atomic(folder / f'command-{attempt}.json', cmd)
    atomic(state_path(run, args.worker), w)
    with (folder / f'supervisor-{attempt}.log').open('ab') as log:
        proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '_run', '--run', str(run), '--worker', args.worker, '--token', token], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    w['pid'] = proc.pid
    atomic(state_path(run, args.worker), w)
    return {'worker': args.worker, 'provider': provider, 'pid': proc.pid,
            'session_id': w['session_id'], 'attempt': attempt, 'requested_effort': w['requested_effort']}


def supervise(args, run):
    with locked(run):
        w = load_worker(run, args.worker)
        if w['token'] != args.token:
            fail('Stale supervisor')
        w['status'] = 'running'
        atomic(state_path(run, args.worker), w)
    folder = state_path(run, args.worker).parent
    attempt = w['attempt']
    try:
        with (folder / f'prompt-{attempt}.txt').open('rb') as prompt, (folder / f'events-{attempt}.jsonl').open('wb') as out, (folder / f'stderr-{attempt}.log').open('wb') as err:
            proc = subprocess.Popen(read(folder / f'command-{attempt}.json'), cwd=w['workspace'], stdin=prompt, stdout=out, stderr=err)
            code = proc.wait()
        drain_children()
        results = []
        codex_threads = []
        codex_completed = []
        codex_failed = []
        codex_messages = []
        malformed_events = False
        for line in (folder / f'events-{attempt}.jsonl').read_text(errors='replace').splitlines():
            try:
                event = json.loads(line)
                if event.get('type') == 'result':
                    results.append(event)
                if event.get('type') == 'thread.started' and event.get('thread_id'):
                    codex_threads.append(event['thread_id'])
                if event.get('type') == 'turn.completed':
                    codex_completed.append(event)
                if event.get('type') in ('turn.failed', 'error'):
                    codex_failed.append(event)
                item = event.get('item', {})
                if event.get('type') == 'item.completed' and item.get('type') == 'agent_message':
                    codex_messages.append(item.get('text', ''))
            except json.JSONDecodeError:
                malformed_events = True
        if w.get('provider', 'claude') == 'claude':
            result = results[-1] if results else None
            status = 'completed' if code == 0 and result and not result.get('is_error', False) and not result.get('permission_denials') else 'failed'
            session_id = w['session_id']
        else:
            session_id = codex_threads[-1] if codex_threads else w.get('session_id')
            if w.get('session_id') and session_id != w['session_id']:
                codex_failed.append({'type': 'session_mismatch'})
            usage = {}
            for event in codex_completed:
                for key, value in event.get('usage', {}).items():
                    if type(value) is int and value >= 0:
                        usage[key] = usage.get(key, 0) + value
            if 'total_tokens' not in usage and 'input_tokens' in usage and 'output_tokens' in usage:
                usage['total_tokens'] = usage['input_tokens'] + usage['output_tokens']
            result = {'type': 'codex_result', 'thread_id': session_id,
                      'message': codex_messages[-1][:4000] if codex_messages else None,
                      'usage': usage, 'failure_events': len(codex_failed)}
            status = 'completed' if code == 0 and session_id and codex_completed and not codex_failed and not malformed_events else 'failed'
        with locked(run):
            current = load_worker(run, args.worker)
            if current['token'] == args.token:
                usage_total = dict(current.get('usage_total', {}))
                if w.get('provider') == 'codex':
                    for key, value in result['usage'].items():
                        usage_total[key] = usage_total.get(key, 0) + value
                current.update(status=status, exit_code=code, ended_at=time.time(),
                               session_id=session_id, result=result, usage_total=usage_total)
                atomic(state_path(run, args.worker), current)
    except Exception as exc:
        with locked(run):
            current = load_worker(run, args.worker)
            if current['token'] == args.token:
                current.update(status='failed', error=str(exc), ended_at=time.time())
                atomic(state_path(run, args.worker), current)


def audit(run, name):
    w = load_worker(run, name)
    baseline = read(run / 'run.json')['baseline']
    actual = files(Path(w['workspace']))
    changes = sorted(p for p in baseline.keys() | actual.keys() if baseline.get(p) != actual.get(p))
    changed_state = {p: actual.get(p) for p in changes}
    fingerprint = hashlib.sha256(json.dumps(changed_state, sort_keys=True).encode()).hexdigest()
    return {'worker': name, 'changes': changes, 'changed_state': changed_state,
            'fingerprint': fingerprint, 'outside_ownership': [p for p in changes if p not in w['owns']],
            'running': group_alive(w.get('pid'))}


def approve(run, name, evidence):
    w = load_worker(run, name)
    if w['status'] != 'completed' or group_alive(w.get('pid')):
        fail('Only completed, stopped workers may be approved')
    report = audit(run, name)
    if report['outside_ownership']:
        fail('Outside-ownership changes: ' + json.dumps(report['outside_ownership']))
    proof_input = Path(evidence)
    if proof_input.is_symlink():
        fail('Review evidence cannot be a symlink')
    proof = proof_input.resolve()
    if not proof.is_file() or not proof.read_bytes().strip():
        fail('Review evidence must be an existing nonempty regular file')
    w['approval'] = {'fingerprint': report['fingerprint'], 'evidence': str(proof),
                     'evidence_sha256': digest(proof)['sha256'], 'approved_at': time.time()}
    atomic(state_path(run, name), w)
    return {'worker': name, 'approved_fingerprint': report['fingerprint'], 'evidence': str(proof)}


def merge(run, name):
    w = load_worker(run, name)
    if w['status'] != 'completed' or group_alive(w.get('pid')):
        fail('Only completed, stopped workers may be merged')
    report = audit(run, name)
    if report['outside_ownership']:
        fail('Outside-ownership changes: ' + json.dumps(report['outside_ownership']))
    approval = w.get('approval')
    if not approval or approval['fingerprint'] != report['fingerprint']:
        fail('Current worker changes need reviewed approval before merge')
    proof_digest = digest(Path(approval['evidence']))
    if not proof_digest or proof_digest['sha256'] != approval['evidence_sha256']:
        fail('Review evidence changed since approval')
    config = read(run / 'run.json')
    source, workspace = Path(config['project']), Path(w['workspace'])
    conflicts = []
    todo = []
    for path in report['changes']:
        src, dest = safe(workspace, path), safe(source, path)
        current, desired = digest(dest), digest(src)
        if current == desired:
            continue
        if current != config['baseline'].get(path):
            conflicts.append(path)
        else:
            todo.append((src, dest, current))
    if conflicts:
        fail('Source changed since snapshot; manual reconciliation required: ' + json.dumps(conflicts))
    # Freeze every approved source file before changing the destination. A worker
    # workspace can be edited manually even after its managed process exits.
    with tempfile.TemporaryDirectory(prefix='merge-stage-', dir=run) as stage_dir:
        stage = Path(stage_dir)
        for src, _dest, _expected in todo:
            relative = str(src.relative_to(workspace))
            if report['changed_state'][relative] is None:
                if src.exists() or src.is_symlink():
                    fail('Worker deletion changed after approval: ' + relative)
                continue
            staged = stage / relative
            staged.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, staged)
            if digest(staged) != report['changed_state'][relative]:
                fail('Worker file changed after approval: ' + relative)
        journal_dir = run / 'merge-journals'
        journal_dir.mkdir(exist_ok=True)
        journal_path = journal_dir / (name + '-' + str(uuid.uuid4()) + '.json')
        journal = {'worker': name, 'approval_fingerprint': report['fingerprint'],
                   'planned': [str(src.relative_to(workspace)) for src, _dest, _expected in todo],
                   'applied': [], 'pending': None, 'status': 'applying', 'started_at': time.time()}
        atomic(journal_path, journal)
        applied = []
        try:
            for src, dest, expected in todo:
                relative = str(src.relative_to(workspace))
                journal['pending'] = relative
                atomic(journal_path, journal)
                if digest(dest) != expected:
                    fail('Source changed during integration: ' + str(dest))
                staged = stage / relative
                if staged.exists():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    fd, temp = tempfile.mkstemp(prefix='.claude-team-', dir=dest.parent)
                    os.close(fd)
                    try:
                        shutil.copy2(staged, temp)
                        os.replace(temp, dest)
                    finally:
                        if os.path.exists(temp):
                            os.unlink(temp)
                else:
                    dest.unlink()
                applied.append(relative)
                journal['applied'] = applied.copy()
                journal['pending'] = None
                atomic(journal_path, journal)
        except Exception as exc:
            journal['status'] = 'failed'
            journal['error'] = str(exc)
            atomic(journal_path, journal)
            fail('Merge stopped; inspect destination and journal ' + str(journal_path) +
                 ' before retrying. Cause: ' + str(exc))
        journal['status'] = 'completed'
        journal['ended_at'] = time.time()
        atomic(journal_path, journal)
    w['merged_at'] = time.time()
    atomic(state_path(run, name), w)
    return {'merged': report['changes'], 'note': 'Run project checks; no commits were made'}


def stop(run, name, confirm_orphan_pgid=None):
    w = load_worker(run, name)
    pid = w.get('pid')
    if not group_alive(pid):
        return {'worker': name, 'stopped': False, 'reason': 'No matching managed process'}
    if not live(w) and confirm_orphan_pgid != pid:
        fail('Supervisor exited but its process group is alive. Inspect group ' + str(pid) +
             ' and repeat stop with --confirm-orphan-pgid ' + str(pid))
    os.killpg(w['pid'], signal.SIGTERM)
    deadline = time.monotonic() + 3
    while group_alive(w['pid']) and time.monotonic() < deadline:
        time.sleep(0.05)
    if group_alive(w['pid']):
        os.killpg(w['pid'], signal.SIGKILL)
        deadline = time.monotonic() + 3
        while group_alive(w['pid']) and time.monotonic() < deadline:
            time.sleep(0.05)
    if group_alive(w['pid']):
        fail('Managed group still alive; refusing to mark stopped')
    w.update(status='stopped', ended_at=time.time())
    atomic(state_path(run, name), w)
    return {'worker': name, 'stopped': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    p = sub.add_parser('init'); p.add_argument('--project', required=True); p.add_argument('--run', required=True); p.add_argument('--include', action='append', default=[], help='Explicit nonsecret ignored file needed by workers; repeatable')
    for name in ('add', 'launch', 'resume', 'status', 'audit', 'approve', 'merge', 'stop', '_run'):
        p = sub.add_parser(name); p.add_argument('--run', required=True)
        if name != 'status': p.add_argument('--worker', required=True)
        if name == 'add':
            p.add_argument('--own', action='append', default=[]); p.add_argument('--task-file', required=True)
            p.add_argument('--provider', choices=('claude', 'codex'), default='claude')
            p.add_argument('--skill', action='append', default=[], help='Reviewed installed skill name relevant to this worker; repeatable')
        if name in ('launch', 'resume'):
            p.add_argument('--task-file'); p.add_argument('--allowed-tools', help='Explicit task-scoped approval only; never use broad bypass permissions')
            p.add_argument('--effort', choices=('low', 'medium', 'high', 'xhigh', 'max'), default='medium', help='Session-scoped Claude effort (default: medium); record the reason for escalation in the task contract')
        if name == 'approve': p.add_argument('--evidence', required=True, help='Nonempty reviewed result/decision file')
        if name == 'stop': p.add_argument('--confirm-orphan-pgid', type=int, help='After inspecting an orphaned process group, confirm its recorded PGID')
        if name == '_run': p.add_argument('--token', required=True)
    args = parser.parse_args()
    try:
        if args.action == 'init':
            result = init(args)
        else:
            run = Path(args.run).resolve()
            if not (run / 'run.json').is_file(): fail('Not an initialized run')
            if args.action == '_run':
                supervise(args, run); return
            with locked(run):
                if args.action == 'add': result = add(args, run)
                elif args.action in ('launch', 'resume'): result = launch(args, run, args.action == 'resume')
                elif args.action == 'audit': result = audit(run, args.worker)
                elif args.action == 'approve': result = approve(run, args.worker, args.evidence)
                elif args.action == 'merge': result = merge(run, args.worker)
                elif args.action == 'stop': result = stop(run, args.worker, args.confirm_orphan_pgid)
                else:
                    result = []
                    for path in sorted((run / 'workers').glob('*/state.json')):
                        w = read(path)
                        status = w['status']
                        if status in ('starting', 'running') and not managed_alive(w):
                            status = 'orphaned' if group_alive(w.get('pid')) else 'interrupted'
                        result.append({k: w.get(k) for k in ('name', 'provider', 'skills', 'attempt', 'session_id', 'exit_code', 'started_at', 'ended_at', 'requested_effort', 'merged_at')} | {'status': status, 'approved': bool(w.get('approval')), 'usage': w.get('usage_total'), 'logs': str(path.parent)})
        print(json.dumps(result, indent=2))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(json.dumps({'error': str(exc)}), file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
