#!/usr/bin/env python3
"""Discover installed skills and stage GitHub skill repositories for review."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen


def github_url(value):
    parsed = urlparse(value)
    if (parsed.scheme != 'https' or parsed.hostname != 'github.com' or parsed.port is not None
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError('Use a plain https://github.com/owner/repository URL')
    parts = parsed.path.strip('/').removesuffix('.git').split('/')
    if len(parts) != 2 or not all(re.fullmatch(r'[A-Za-z0-9_.-]+', part) for part in parts):
        raise ValueError('Use a GitHub repository URL, not a file or branch URL')
    return 'https://github.com/' + '/'.join(parts) + '.git'


def installed(root):
    root = Path(root).expanduser()
    if not root.is_dir():
        return []
    return [{'name': folder.name, 'path': str(folder / 'SKILL.md')}
            for folder in sorted(root.iterdir())
            if folder.is_dir() and not folder.is_symlink() and (folder / 'SKILL.md').is_file()]


def search(query, limit):
    if not query.strip():
        raise ValueError('Search query is empty')
    url = 'https://api.github.com/search/repositories?q=' + quote(query) + '&per_page=' + str(limit)
    request = Request(url, headers={'Accept': 'application/vnd.github+json',
                                    'User-Agent': 'claude-team-manager-2'})
    with urlopen(request, timeout=20) as response:
        payload = json.load(response)
    return [{'full_name': item['full_name'], 'description': item.get('description'),
             'url': item['html_url'], 'default_branch': item.get('default_branch')}
            for item in payload.get('items', [])]


def clone(url, destination):
    source = github_url(url)
    target = Path(destination).expanduser()
    if not target.is_absolute():
        raise ValueError('Destination must be an absolute path')
    if target.exists() or target.is_symlink():
        raise ValueError('Destination already exists; refusing to replace it')
    if not target.parent.is_dir():
        raise ValueError('Destination parent directory does not exist')
    try:
        subprocess.run(['git', 'clone', '--depth', '1', source, str(target)],
                       check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        commit = subprocess.check_output(['git', '-C', str(target), 'rev-parse', 'HEAD'], text=True).strip()
        skills = []
        for path in target.rglob('SKILL.md'):
            if '.git' in path.parts or path.is_symlink() or not path.is_file():
                continue
            skills.append(str(path.parent.relative_to(target)))
        if not skills:
            raise ValueError('Cloned repository contains no SKILL.md; staged clone removed')
        return {'source': source, 'commit': commit, 'destination': str(target),
                'skill_paths': sorted(skills), 'installed': False}
    except Exception:
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    p = sub.add_parser('installed')
    p.add_argument('--codex-root', default=str(Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')) / 'skills'))
    p.add_argument('--claude-root', default=str(Path.home() / '.claude' / 'skills'))
    p = sub.add_parser('search')
    p.add_argument('--query', required=True)
    p.add_argument('--limit', type=int, default=10)
    p = sub.add_parser('clone')
    p.add_argument('--url', required=True)
    p.add_argument('--destination', required=True)
    args = parser.parse_args()
    try:
        if args.action == 'installed':
            result = {'codex': installed(args.codex_root), 'claude': installed(args.claude_root)}
        elif args.action == 'search':
            if not 1 <= args.limit <= 20:
                raise ValueError('Limit must be between 1 and 20')
            result = search(args.query, args.limit)
        else:
            result = clone(args.url, args.destination)
        print(json.dumps(result, indent=2))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(json.dumps({'error': str(exc)}), file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
