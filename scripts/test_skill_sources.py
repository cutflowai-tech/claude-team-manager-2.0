#!/usr/bin/env python3
"""Offline checks for staged skill discovery; no GitHub calls or installs."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock


spec = importlib.util.spec_from_file_location('skill_sources', Path(__file__).with_name('skill_sources.py'))
sources = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sources)


class SkillSourceTests(unittest.TestCase):
    def test_accepts_only_plain_github_repository_urls(self):
        self.assertEqual(sources.github_url('https://github.com/example/repo'),
                         'https://github.com/example/repo.git')
        for value in ('https://github.com/example/repo/tree/main/skill',
                      'https://someone:secret@github.com/example/repo',
                      'https://evil.example/example/repo',
                      'https://github.com/example/repo?ref=main'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                sources.github_url(value)

    def test_installed_lists_only_actual_skill_directories(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'real').mkdir()
            (root / 'real' / 'SKILL.md').write_text('---\nname: real\n---\n')
            (root / 'empty').mkdir()
            (root / 'shortcut').symlink_to(root / 'real', target_is_directory=True)
            self.assertEqual([item['name'] for item in sources.installed(root)], ['real'])

    def test_clone_stages_and_reports_skill_paths_without_installing(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / 'candidate'

            def fake_clone(_command, **_kwargs):
                (dest / 'skills' / 'reviewer').mkdir(parents=True)
                (dest / 'skills' / 'reviewer' / 'SKILL.md').write_text('skill')

            with mock.patch.object(sources.subprocess, 'run', side_effect=fake_clone), \
                 mock.patch.object(sources.subprocess, 'check_output', return_value='abc123\n'):
                result = sources.clone('https://github.com/example/repo', dest)
            self.assertEqual(result['skill_paths'], ['skills/reviewer'])
            self.assertEqual(result['commit'], 'abc123')
            self.assertFalse(result['installed'])
            with self.assertRaisesRegex(ValueError, 'already exists'):
                sources.clone('https://github.com/example/repo', dest)


if __name__ == '__main__':
    unittest.main()
