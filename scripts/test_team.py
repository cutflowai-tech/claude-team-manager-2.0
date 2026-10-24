#!/usr/bin/env python3
"""Offline behavioral tests; fake Claude never authenticates or uses a network."""
import json
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HELPER = Path(__file__).with_name('team.py')
FAKE = '''#!/usr/bin/env python3
import json, pathlib, signal, subprocess, sys, time
prompt = sys.stdin.read()
args = sys.argv[1:]
flag = '--resume' if '--resume' in args else '--session-id'
session = args[args.index(flag) + 1]
if 'FIXTURE_STUBBORN' in prompt:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    child = subprocess.Popen([sys.executable, '-c', 'import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)'])
    pathlib.Path('child.pid').write_text(str(child.pid))
    time.sleep(30)
if 'FIXTURE_ORPHAN_SUCCESS' in prompt:
    child = subprocess.Popen([sys.executable, '-c', 'import os,pathlib,signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); pathlib.Path("out.txt").write_text("child output"); pathlib.Path("child.pid").write_text(str(os.getpid())); time.sleep(30)'])
    deadline = time.monotonic() + 5
    while not pathlib.Path('child.pid').exists() and time.monotonic() < deadline:
        time.sleep(.01)
if 'FIXTURE_SLEEP' in prompt:
    time.sleep(30)
if 'FIXTURE_FAIL' in prompt:
    print(json.dumps({'type':'result','is_error':True,'session_id':session,'result':'fixture failure'}))
    sys.exit(9)
if 'FIXTURE_NO_RESULT' in prompt:
    print(json.dumps({'type':'system','session_id':session}))
    sys.exit(0)
if 'FIXTURE_DENIED' in prompt:
    print(json.dumps({'type':'result','is_error':False,'session_id':session,'permission_denials':[{'tool_name':'Write'}]}))
    sys.exit(0)
for line in prompt.splitlines():
    if line.startswith('FIXTURE_WRITE '):
        path, content = line[len('FIXTURE_WRITE '):].split('=',1)
        p = pathlib.Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    elif line.startswith('FIXTURE_DELETE '):
        pathlib.Path(line[len('FIXTURE_DELETE '):]).unlink()
print(json.dumps({'type':'result','is_error':False,'session_id':session,'result':'fixture complete'}))
'''

FAKE_CODEX = '''#!/usr/bin/env python3
import json, pathlib, sys, uuid
args = sys.argv[1:]
prompt = sys.stdin.read()
resumed = 'resume' in args
session = args[-2] if resumed else str(uuid.uuid4())
print(json.dumps({'type':'thread.started','thread_id':session}), flush=True)
if 'FIXTURE_FAIL' in prompt:
    print(json.dumps({'type':'turn.failed','error':{'message':'fixture failure'}}), flush=True)
    sys.exit(9)
if 'FIXTURE_NO_COMPLETION' in prompt:
    sys.exit(0)
for line in prompt.splitlines():
    if line.startswith('FIXTURE_WRITE '):
        path, content = line[len('FIXTURE_WRITE '):].split('=', 1)
        p = pathlib.Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'fixture complete'}}), flush=True)
print(json.dumps({'type':'turn.completed','usage':{'input_tokens':100,'cached_input_tokens':20,'output_tokens':30}}), flush=True)
'''


class TeamTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='claude-team-test-')
        self.root = Path(self.tmp.name)
        self.project = self.root / 'project'
        self.project.mkdir()
        self.run = self.root / 'run'
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        fake = self.bin / 'claude'
        fake.write_text(FAKE)
        fake.chmod(0o700)
        fake_codex = self.bin / 'codex'
        fake_codex.write_text(FAKE_CODEX)
        fake_codex.chmod(0o700)
        self.env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ.get('PATH', ''))
        self.workers = []

    def tearDown(self):
        for name in self.workers:
            if self.run.exists():
                self.call('stop', '--worker', name, okay=False)
        self.tmp.cleanup()

    def call(self, action, *args, okay=True):
        argv = [sys.executable, str(HELPER), action]
        if action == 'init':
            argv += ['--project', str(self.project)]
        argv += ['--run', str(self.run), *args]
        p = subprocess.run(argv, env=self.env, capture_output=True, text=True, timeout=15)
        if okay:
            self.assertEqual(p.returncode, 0, p.stderr)
            return json.loads(p.stdout)
        return p

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.project, stderr=subprocess.PIPE)

    def setup_git(self):
        self.git('init', '-q')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@invalid')

    def add(self, name, owns, prompt, provider='claude', skills=()):
        task = self.root / (name + '.txt')
        task.write_text(prompt)
        args = ['--worker', name, '--task-file', str(task), '--provider', provider]
        for path in owns:
            args += ['--own', path]
        for skill in skills:
            args += ['--skill', skill]
        result = self.call('add', *args)
        self.workers.append(name)
        return result

    def workspace(self, name):
        return self.run / 'workspaces' / name

    def helper_module(self):
        spec = importlib.util.spec_from_file_location('team_helper_under_test', HELPER)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def launch(self, name):
        return self.call('launch', '--worker', name)

    def approve(self, name):
        evidence = self.root / (name + '-review.txt')
        evidence.write_text('Reviewed the owned diff and worker result; fixture acceptance passed.\n')
        return self.call('approve', '--worker', name, '--evidence', str(evidence))

    def wait(self, name, wanted=None):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            found = next(w for w in self.call('status') if w['name'] == name)
            if found['status'] not in ('starting', 'running'):
                if wanted is not None:
                    self.assertEqual(found['status'], wanted, found)
                return found
            time.sleep(.05)
        self.fail('Worker did not finish: ' + name)

    def test_dirty_git_snapshot_preserves_index_head_and_untracked(self):
        self.setup_git()
        (self.project / 'tracked.txt').write_text('committed')
        (self.project / '.gitignore').write_text('ignored.txt\n.env\n')
        self.git('add', '.')
        self.git('-c', 'commit.gpgsign=false', 'commit', '-qm', 'baseline')
        (self.project / 'tracked.txt').write_text('staged')
        self.git('add', 'tracked.txt')
        (self.project / 'tracked.txt').write_text('working edit')
        (self.project / 'new.txt').write_text('untracked')
        (self.project / 'ignored.txt').write_text('ignored')
        (self.project / '.env').write_text('PRIVATE=value')
        before_index = (self.project / '.git/index').read_bytes()
        before_head = self.git('rev-parse', 'HEAD')
        self.call('init')
        self.add('one', ['tracked.txt'], 'Inspect')
        self.assertEqual((self.workspace('one') / 'tracked.txt').read_text(), 'working edit')
        self.assertEqual((self.workspace('one') / 'new.txt').read_text(), 'untracked')
        self.assertFalse((self.workspace('one') / 'ignored.txt').exists())
        self.assertFalse((self.workspace('one') / '.env').exists())
        self.assertEqual((self.project / '.git/index').read_bytes(), before_index)
        self.assertEqual(self.git('rev-parse', 'HEAD'), before_head)
        self.assertEqual((self.project / 'tracked.txt').read_text(), 'working edit')

    def test_explicit_ignored_config_include_preserves_source_and_rejects_secrets(self):
        self.setup_git()
        (self.project / '.gitignore').write_text('.claude/settings.local.json\n.env\n')
        (self.project / '.claude').mkdir()
        config = self.project / '.claude/settings.local.json'
        config.write_text('{"permissions":{"allow":[]}}')
        (self.project / '.env').write_text('SECRET=value')
        self.git('add', '.gitignore')
        index_before = (self.project / '.git/index').read_bytes()
        refused = self.call('init', '--include', '.env', okay=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertFalse(self.run.exists())
        self.call('init', '--include', '.claude/settings.local.json')
        self.add('one', [], 'Read-only review')
        self.assertEqual((self.workspace('one') / '.claude/settings.local.json').read_bytes(), config.read_bytes())
        self.assertFalse((self.workspace('one') / '.env').exists())
        self.assertEqual((self.project / '.git/index').read_bytes(), index_before)
        self.assertEqual(config.read_text(), '{"permissions":{"allow":[]}}')

    def test_success_drains_orphan_before_completion_and_merge(self):
        self.call('init')
        self.add('orphan', ['out.txt', 'child.pid'], 'FIXTURE_ORPHAN_SUCCESS')
        self.launch('orphan')
        self.wait('orphan', 'completed')
        child = (self.workspace('orphan') / 'child.pid').read_text()
        status = subprocess.run(['ps', '-p', child, '-o', 'stat='], capture_output=True, text=True)
        self.assertTrue(status.returncode != 0 or status.stdout.strip().startswith('Z'), status.stdout)
        self.assertFalse(self.call('audit', '--worker', 'orphan')['running'])
        self.approve('orphan')
        self.call('merge', '--worker', 'orphan')
        self.assertEqual((self.project / 'out.txt').read_text(), 'child output')

    def test_three_independent_workers_integrate_without_overwriting_each_other(self):
        (self.project / 'untouched.txt').write_text('original')
        self.call('init')
        for i in range(3):
            self.add(f'worker{i}', [f'part{i}.txt'], f'FIXTURE_WRITE part{i}.txt=value{i}')
        identities = [self.launch(f'worker{i}')['session_id'] for i in range(3)]
        self.assertEqual(len(set(identities)), 3)
        for i in range(3):
            name = f'worker{i}'
            self.wait(name, 'completed')
            self.assertFalse((self.project / f'part{i}.txt').exists())
            self.approve(name)
            self.call('merge', '--worker', name)
        for i in range(3):
            self.assertEqual((self.project / f'part{i}.txt').read_text(), f'value{i}')
        self.assertEqual((self.project / 'untouched.txt').read_text(), 'original')
        self.assertFalse((self.project / '.git').exists())

    def test_outside_ownership_blocks_all_changes(self):
        (self.project / 'other.txt').write_text('keep')
        self.call('init')
        self.add('one', ['owned.txt'], 'FIXTURE_WRITE owned.txt=okay\nFIXTURE_WRITE other.txt=bad')
        self.launch('one')
        self.wait('one', 'completed')
        report = self.call('audit', '--worker', 'one')
        self.assertEqual(report['outside_ownership'], ['other.txt'])
        result = self.call('merge', '--worker', 'one', okay=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.project / 'owned.txt').exists())
        self.assertEqual((self.project / 'other.txt').read_text(), 'keep')

    def test_source_conflict_blocks_all_changes(self):
        (self.project / 'existing.txt').write_text('baseline')
        self.call('init')
        self.add('one', ['existing.txt', 'new.txt'], 'FIXTURE_WRITE existing.txt=worker\nFIXTURE_WRITE new.txt=new')
        self.launch('one')
        self.wait('one', 'completed')
        (self.project / 'existing.txt').write_text('user changed this')
        self.approve('one')
        result = self.call('merge', '--worker', 'one', okay=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.project / 'existing.txt').read_text(), 'user changed this')
        self.assertFalse((self.project / 'new.txt').exists())

    def test_delete_is_explicit_owned_change(self):
        (self.project / 'remove.txt').write_text('old')
        self.call('init')
        self.add('one', ['remove.txt'], 'FIXTURE_DELETE remove.txt')
        self.launch('one')
        self.wait('one', 'completed')
        self.approve('one')
        self.call('merge', '--worker', 'one')
        self.assertFalse((self.project / 'remove.txt').exists())

    def test_failure_resume_keeps_session_and_succeeds(self):
        self.call('init')
        self.add('one', ['out.txt'], 'FIXTURE_FAIL')
        original = self.launch('one')
        failed = self.wait('one', 'failed')
        self.assertNotEqual(failed['exit_code'], 0)
        retry = self.root / 'retry.txt'
        retry.write_text('FIXTURE_WRITE out.txt=recovered')
        resumed = self.call('resume', '--worker', 'one', '--task-file', str(retry))
        self.assertEqual(resumed['session_id'], original['session_id'])
        self.assertEqual(resumed['attempt'], 2)
        self.wait('one', 'completed')
        self.approve('one')
        self.call('merge', '--worker', 'one')
        self.assertEqual((self.project / 'out.txt').read_text(), 'recovered')
        self.assertNotEqual(self.call('resume', '--worker', 'one', okay=False).returncode, 0)
        command = json.loads((self.run / 'workers/one/command-2.json').read_text())
        self.assertIn('--resume', command)

    def test_missing_result_and_denied_permission_never_count_as_completed(self):
        self.call('init')
        for name, marker in [('empty', 'FIXTURE_NO_RESULT'), ('denied', 'FIXTURE_DENIED')]:
            self.add(name, [name + '.txt'], marker)
            self.launch(name)
            self.wait(name, 'failed')
            self.assertNotEqual(self.call('merge', '--worker', name, okay=False).returncode, 0)

    def test_running_worker_cannot_launch_twice_or_merge_and_can_stop(self):
        self.call('init')
        self.add('slow', ['out.txt'], 'FIXTURE_SLEEP')
        self.launch('slow')
        self.assertNotEqual(self.call('launch', '--worker', 'slow', okay=False).returncode, 0)
        self.assertNotEqual(self.call('merge', '--worker', 'slow', okay=False).returncode, 0)
        result = self.call('stop', '--worker', 'slow')
        self.assertTrue(result['stopped'])
        self.wait('slow', 'stopped')

    def test_symlink_and_traversal_cannot_escape(self):
        (self.project / 'owned.txt').write_text('old')
        outside = self.root / 'outside.txt'
        outside.write_text('untouched')
        self.call('init')
        self.add('one', ['owned.txt'], 'FIXTURE_WRITE owned.txt=changed')
        self.launch('one')
        self.wait('one', 'completed')
        target = self.workspace('one') / 'owned.txt'
        target.unlink()
        target.symlink_to(outside)
        self.assertNotEqual(self.call('audit', '--worker', 'one', okay=False).returncode, 0)
        self.assertNotEqual(self.call('merge', '--worker', 'one', okay=False).returncode, 0)
        self.assertEqual(outside.read_text(), 'untouched')
        task = self.root / 'escape.txt'
        task.write_text('nothing')
        self.assertNotEqual(self.call('add', '--worker', 'escape', '--own', '../outside.txt', '--task-file', str(task), okay=False).returncode, 0)

    def test_source_symlink_blocks_merge(self):
        (self.project / 'owned.txt').write_text('old')
        outside = self.root / 'outside.txt'
        outside.write_text('untouched')
        self.call('init')
        self.add('one', ['owned.txt'], 'FIXTURE_WRITE owned.txt=changed')
        self.launch('one')
        self.wait('one', 'completed')
        (self.project / 'owned.txt').unlink()
        (self.project / 'owned.txt').symlink_to(outside)
        self.approve('one')
        self.assertNotEqual(self.call('merge', '--worker', 'one', okay=False).returncode, 0)
        self.assertEqual(outside.read_text(), 'untouched')

    def test_read_only_worker_and_secret_generated_file_audit(self):
        self.call('init')
        self.add('reviewer', [], 'Read-only review')
        self.launch('reviewer')
        self.wait('reviewer', 'completed')
        self.assertEqual(self.call('audit', '--worker', 'reviewer')['changes'], [])
        (self.workspace('reviewer') / '.env').write_text('SHOULD_NOT_MERGE=value')
        report = self.call('audit', '--worker', 'reviewer')
        self.assertEqual(report['outside_ownership'], ['.env'])
        self.assertNotEqual(self.call('merge', '--worker', 'reviewer', okay=False).returncode, 0)
        self.assertFalse((self.project / '.env').exists())

    def test_stop_kills_term_resistant_descendant(self):
        self.call('init')
        self.add('stubborn', ['child.pid'], 'FIXTURE_STUBBORN')
        self.launch('stubborn')
        marker = self.workspace('stubborn') / 'child.pid'
        deadline = time.monotonic() + 5
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertTrue(marker.exists())
        child = marker.read_text()
        self.assertTrue(self.call('stop', '--worker', 'stubborn')['stopped'])
        status = subprocess.run(['ps', '-p', child, '-o', 'stat='], capture_output=True, text=True)
        self.assertTrue(status.returncode != 0 or status.stdout.strip().startswith('Z'), status.stdout)
        self.wait('stubborn', 'stopped')

    def test_seventh_active_worker_rejected(self):
        self.call('init')
        for i in range(7):
            self.add(f'worker{i}', [f'file{i}.txt'], 'FIXTURE_SLEEP')
        for i in range(6):
            self.launch(f'worker{i}')
        result = self.call('launch', '--worker', 'worker6', okay=False)
        self.assertNotEqual(result.returncode, 0)
        states = self.call('status')
        self.assertEqual(next(w for w in states if w['name'] == 'worker6')['status'], 'ready')
        for i in range(6):
            self.assertTrue(self.call('stop', '--worker', f'worker{i}')['stopped'])

    def test_parent_child_ownership_conflicts_rejected(self):
        self.call('init')
        self.add('first', ['new-path'], 'nothing')
        task = self.root / 'second.txt'
        task.write_text('nothing')
        self.assertNotEqual(self.call('add', '--worker', 'second', '--own', 'new-path/child.txt', '--task-file', str(task), okay=False).returncode, 0)
        self.assertNotEqual(self.call('add', '--worker', 'third', '--own', 'folder', '--own', 'folder/file.txt', '--task-file', str(task), okay=False).returncode, 0)

    def test_excluded_dependency_symlink_does_not_block_snapshot(self):
        dependencies = self.root / 'external-modules'
        dependencies.mkdir()
        (dependencies / 'package.js').write_text('dependency')
        (self.project / 'node_modules').symlink_to(dependencies, target_is_directory=True)
        (self.project / 'main.py').write_text('pass')
        self.call('init')
        self.add('one', ['main.py'], 'nothing')
        self.assertFalse((self.workspace('one') / 'node_modules').exists())
        self.assertEqual((self.workspace('one') / 'main.py').read_text(), 'pass')

    def test_overlapping_ownership_rejected(self):
        self.call('init')
        self.add('first', ['one.txt'], 'nothing')
        task = self.root / 'second.txt'
        task.write_text('nothing')
        self.assertNotEqual(self.call('add', '--worker', 'second', '--own', 'one.txt', '--task-file', str(task), okay=False).returncode, 0)

    def test_mixed_claude_codex_workers_share_reviewed_merge_gate(self):
        self.call('init')
        self.add('claude_worker', ['claude.txt'], 'FIXTURE_WRITE claude.txt=Claude')
        self.add('codex_worker', ['codex.txt'], 'FIXTURE_WRITE codex.txt=Codex',
                 provider='codex', skills=['review-pr'])
        self.launch('claude_worker')
        launched = self.launch('codex_worker')
        self.assertIsNone(launched['session_id'])
        self.wait('claude_worker', 'completed')
        codex_status = self.wait('codex_worker', 'completed')
        self.assertEqual(codex_status['provider'], 'codex')
        self.assertTrue(codex_status['session_id'])
        self.assertEqual(codex_status['skills'], ['review-pr'])
        self.assertEqual(codex_status['usage']['input_tokens'], 100)
        self.assertEqual(codex_status['usage']['total_tokens'], 130)
        self.assertNotEqual(self.call('merge', '--worker', 'codex_worker', okay=False).returncode, 0)
        for name in ('claude_worker', 'codex_worker'):
            self.approve(name)
            self.call('merge', '--worker', name)
        self.assertEqual((self.project / 'claude.txt').read_text(), 'Claude')
        self.assertEqual((self.project / 'codex.txt').read_text(), 'Codex')
        command = json.loads((self.run / 'workers/codex_worker/command-1.json').read_text())
        self.assertIn('--sandbox', command)
        self.assertIn('workspace-write', command)
        self.assertIn('--skip-git-repo-check', command)

    def test_codex_resume_keeps_session_after_failure(self):
        self.call('init')
        self.add('codex_worker', ['out.txt'], 'FIXTURE_FAIL', provider='codex')
        self.launch('codex_worker')
        first = self.wait('codex_worker', 'failed')
        self.assertTrue(first['session_id'])
        retry = self.root / 'codex-retry.txt'
        retry.write_text('FIXTURE_WRITE out.txt=recovered')
        resumed = self.call('resume', '--worker', 'codex_worker', '--task-file', str(retry))
        self.assertEqual(resumed['session_id'], first['session_id'])
        second = self.wait('codex_worker', 'completed')
        self.assertEqual(second['session_id'], first['session_id'])
        self.approve('codex_worker')
        self.call('merge', '--worker', 'codex_worker')
        self.assertEqual((self.project / 'out.txt').read_text(), 'recovered')

    def test_merge_needs_review_and_reapproval_after_worker_edit(self):
        self.call('init')
        self.add('one', ['out.txt'], 'FIXTURE_WRITE out.txt=first')
        self.launch('one')
        self.wait('one', 'completed')
        self.assertIn('reviewed approval', self.call('merge', '--worker', 'one', okay=False).stderr)
        self.approve('one')
        (self.workspace('one') / 'out.txt').write_text('later edit')
        self.assertIn('reviewed approval', self.call('merge', '--worker', 'one', okay=False).stderr)
        self.approve('one')
        self.call('merge', '--worker', 'one')
        self.assertEqual((self.project / 'out.txt').read_text(), 'later edit')
        journals = list((self.run / 'merge-journals').glob('one-*.json'))
        self.assertEqual(len(journals), 1)
        self.assertEqual(json.loads(journals[0].read_text())['status'], 'completed')

    def test_invalid_ownership_does_not_leave_workspace(self):
        (self.project / 'src').mkdir()
        (self.project / 'src' / 'a.py').write_text('pass\n')
        self.call('init')
        task = self.root / 'invalid.txt'
        task.write_text('nothing')
        result = self.call('add', '--worker', 'invalid', '--own', 'src', '--task-file', str(task), okay=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.workspace('invalid').exists())
        self.assertFalse((self.run / 'workers' / 'invalid').exists())

    def test_orphaned_group_requires_inspection_and_can_be_stopped(self):
        self.call('init')
        self.add('orphan', ['child.pid'], 'FIXTURE_STUBBORN')
        launched = self.launch('orphan')
        marker = self.workspace('orphan') / 'child.pid'
        deadline = time.monotonic() + 5
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertTrue(marker.exists())
        os.kill(launched['pid'], 9)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            state = next(w for w in self.call('status') if w['name'] == 'orphan')
            if state['status'] == 'orphaned':
                break
            time.sleep(.05)
        self.assertEqual(state['status'], 'orphaned')
        self.assertNotEqual(self.call('stop', '--worker', 'orphan', okay=False).returncode, 0)
        result = self.call('stop', '--worker', 'orphan', '--confirm-orphan-pgid', str(launched['pid']))
        self.assertTrue(result['stopped'])

    def test_merge_rejects_worker_change_during_staging(self):
        self.call('init')
        self.add('one', ['out.txt'], 'FIXTURE_WRITE out.txt=approved')
        self.launch('one')
        self.wait('one', 'completed')
        self.approve('one')
        helper = self.helper_module()
        original_copy = helper.shutil.copy2

        def change_before_copy(src, dst, *args, **kwargs):
            if Path(src).resolve() == (self.workspace('one') / 'out.txt').resolve():
                Path(src).write_text('unreviewed')
            return original_copy(src, dst, *args, **kwargs)

        with mock.patch.object(helper.shutil, 'copy2', side_effect=change_before_copy):
            with self.assertRaisesRegex(ValueError, 'changed after approval'):
                helper.merge(self.run, 'one')
        self.assertFalse((self.project / 'out.txt').exists())

    def test_failed_merge_journal_records_partial_application(self):
        (self.project / 'a.txt').write_text('old a')
        (self.project / 'b.txt').write_text('old b')
        self.call('init')
        self.add('one', ['a.txt', 'b.txt'], 'FIXTURE_WRITE a.txt=new a\nFIXTURE_WRITE b.txt=new b')
        self.launch('one')
        self.wait('one', 'completed')
        self.approve('one')
        helper = self.helper_module()
        original_replace = helper.os.replace

        def fail_second_copy(src, dst):
            if Path(dst).resolve() == (self.project / 'b.txt').resolve():
                raise OSError('fixture copy failure')
            return original_replace(src, dst)

        with mock.patch.object(helper.os, 'replace', side_effect=fail_second_copy):
            with self.assertRaisesRegex(ValueError, 'Merge stopped'):
                helper.merge(self.run, 'one')
        journals = list((self.run / 'merge-journals').glob('one-*.json'))
        self.assertEqual(len(journals), 1)
        journal = json.loads(journals[0].read_text())
        self.assertEqual(journal['status'], 'failed')
        self.assertEqual(journal['applied'], ['a.txt'])
        self.assertEqual(journal['pending'], 'b.txt')
        self.assertEqual((self.project / 'a.txt').read_text(), 'new a')
        self.assertEqual((self.project / 'b.txt').read_text(), 'old b')
        self.call('merge', '--worker', 'one')
        self.assertEqual((self.project / 'b.txt').read_text(), 'new b')


if __name__ == '__main__':
    unittest.main(verbosity=2)
