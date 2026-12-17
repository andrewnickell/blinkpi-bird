import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from bird.config import Settings
from bird.updates import UpdateManager
from bird.update_runner import run as install


def git(root, *args):
    result = subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True, text=True)
    return result.stdout.strip()


@pytest.fixture
def repository(tmp_path):
    remote = tmp_path / 'origin.git'
    subprocess.run(['git', 'init', '--bare', str(remote)], check=True, capture_output=True)
    root = tmp_path / 'app'
    root.mkdir()
    git(root, 'init', '-b', 'main')
    git(root, 'config', 'user.name', 'Update test')
    git(root, 'config', 'user.email', 'test@example.invalid')
    (root / '.gitignore').write_text('data/\nconfig.local.json\n')
    (root / 'app.txt').write_text('version one')
    git(root, 'add', '.')
    git(root, 'commit', '-m', 'Version one')
    before = git(root, 'rev-parse', 'HEAD')
    git(root, 'remote', 'add', 'origin', str(remote))
    git(root, 'push', '-u', 'origin', 'main')
    author = tmp_path / 'author'
    subprocess.run(['git', 'clone', '--branch', 'main', str(remote), str(author)], check=True, capture_output=True)
    git(author, 'config', 'user.name', 'Update test')
    git(author, 'config', 'user.email', 'test@example.invalid')
    (author / 'app.txt').write_text('version two')
    git(author, 'add', '.')
    git(author, 'commit', '-m', 'Improve the feeder journal')
    git(author, 'push', 'origin', 'main')
    target = git(author, 'rev-parse', 'HEAD')
    manager = UpdateManager(Settings(root), root)
    return root, before, target, manager


def test_check_only_fetches_and_exact_approval_is_required(repository, monkeypatch):
    root, before, target, manager = repository
    manager.check()
    assert manager.status()['state'] == 'available'
    assert manager.snapshot['target'] == target
    assert git(root, 'rev-parse', 'HEAD') == before
    assert (root / 'app.txt').read_text() == 'version one'
    review = manager.approval()
    monkeypatch.setenv('BIRD_SUPERVISED', '1')
    with pytest.raises(ValueError): manager.prepare_install(target, review['token'], False)
    with pytest.raises(ValueError): manager.prepare_install(target, 'wrong approval', True)
    with pytest.raises(ValueError): manager.prepare_install(before, review['token'], True)
    assert not (manager.directory / 'request.json').exists()
    assert manager.prepare_install(target, review['token'], True)['accepted']
    assert (manager.directory / 'installer.py').exists()
    assert git(root, 'rev-parse', 'HEAD') == before  # The supervisor has not installed yet.


def test_dirty_checkout_blocks_install_and_preserves_changes(repository, monkeypatch):
    root, before, target, manager = repository
    manager.check()
    review = manager.approval()
    monkeypatch.setenv('BIRD_SUPERVISED', '1')
    (root / 'app.txt').write_text('my local changes')
    with pytest.raises(ValueError, match='local code changes'):
        manager.prepare_install(target, review['token'], True)
    assert (root / 'app.txt').read_text() == 'my local changes'


def test_diverged_history_never_offers_install(repository):
    root, before, target, manager = repository
    (root / 'local.txt').write_text('local work')
    git(root, 'add', '.')
    git(root, 'commit', '-m', 'Local branch work')
    manager.check()
    assert manager.status()['state'] == 'diverged'
    with pytest.raises(ValueError): manager.approval()


@pytest.mark.parametrize('fail_install', [False, True])
def test_install_fast_forwards_or_rolls_back_without_touching_journal(repository, monkeypatch, fail_install):
    root, before, target, manager = repository
    manager.check()
    from bird.store import Store
    store = Store(manager.settings.data / 'birds.sqlite3')
    store.add(('a' * 64, 'real', 'Camera', '2026-12-17', '2026-12-17'))
    manager.settings.save({'name': 'My real journal'})
    original_run = subprocess.run
    failures = [0]
    def run_command(args, **kwargs):
        if args[0] == sys.executable:
            if fail_install and failures[0] == 0:
                failures[0] += 1
                raise subprocess.CalledProcessError(1, args)
            return subprocess.CompletedProcess(args, 0, b'', b'')
        return original_run(args, **kwargs)
    monkeypatch.setattr('bird.update_runner.subprocess.run', run_command)
    plan = {'root': str(root), 'home': str(root), 'before': before, 'target': target, 'branch': 'main', 'extras': []}
    assert install(plan, manager.directory / 'result.json') is not fail_install
    assert git(root, 'rev-parse', 'HEAD') == (before if fail_install else target)
    result = json.loads((manager.directory / 'result.json').read_text())
    assert result['state'] == ('rolled_back' if fail_install else 'installed')
    assert (Path(result['backup']) / 'birds.sqlite3').exists()
    assert store.visits()[0]['id'] == 'a' * 64
    assert manager.settings.config.name == 'My real journal'
