import hashlib
import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path, PurePosixPath

import pytest

from bird.capture import USBOperations
from bird.config import Settings
from bird.pipeline import Pipeline
from bird.store import Store
from scripts.configure_pi import boot_values, render
from scripts.usb_helper import Device


@pytest.fixture
def capture(tmp_path, monkeypatch):
    settings = Settings(tmp_path)
    settings.save({'capture_enabled': True})
    pipeline = Pipeline(settings, Store(settings.data / 'birds.sqlite3'))
    capture = pipeline.capture
    capture.marker.write_text('{}')
    capture.image.write_bytes(b'\0' * 32768)
    capture.mount.mkdir()
    monkeypatch.setattr(capture, 'platform_supported', lambda: True)
    calls = []
    class Operations:
        def refresh(self): calls.append('refresh')
        def mount_ro(self): calls.append('mount'); return True
        def unmount(self): calls.append('unmount')
    monkeypatch.setattr('bird.capture.USBOperations', Operations)
    config = capture.config()
    config = replace(config, validation=replace(config.validation, min_bytes=1, settle_seconds=0))
    monkeypatch.setattr(capture, 'config', lambda: config)
    monkeypatch.setattr('blink_usb_bridge.sync._ffprobe_duration', lambda *args: 2.0)
    path = capture.mount / 'blink/26-12/26-12-17/17-00-00_back_feeder_001.mp4'
    path.parent.mkdir(parents=True)
    path.write_bytes(b'finalized camera bytes')
    return capture, pipeline, calls, path


def test_native_blinkpi_sync_archives_directly_with_exact_metadata(capture):
    engine, pipeline, calls, clip = capture
    engine.sync_once()
    engine.sync_once()
    rows = pipeline.store.visits()
    assert len(rows) == 1
    visit = rows[0]
    assert visit['camera'] == 'back_feeder'
    assert visit['seen_at'] == '2026-12-17T17:00:00+00:00'
    assert visit['status'] == 'queued'
    assert visit['source'].startswith('blinkpi:blink/')
    assert (pipeline.settings.data / 'clips' / f"{visit['id']}.mp4").read_bytes() == clip.read_bytes()
    assert engine.imported == 1
    assert engine.status()['mode'] == 'integrated'
    assert engine.status()['state'] == 'ready'
    assert calls == ['refresh', 'mount', 'unmount'] * 2


def test_failed_archive_is_not_marked_synced_and_retries(capture, monkeypatch):
    engine, pipeline, calls, clip = capture
    ingest = pipeline.ingest
    def fail(*args):
        raise OSError('Disk full')
    monkeypatch.setattr(pipeline, 'ingest', fail)
    engine.sync_once()
    assert engine.error
    assert not json.loads(engine.config().state_file.read_text())['bird_journal']
    monkeypatch.setattr(pipeline, 'ingest', ingest)
    engine.sync_once()
    assert len(pipeline.store.visits()) == 1
    assert engine.error is None
    assert calls[-1] == 'unmount'


def test_capture_pauses_without_touching_usb(capture):
    engine, pipeline, calls, clip = capture
    pipeline.settings.save({'capture_enabled': False})
    engine.sync_once()
    assert calls == []
    assert engine.status()['state'] == 'paused'


def test_capture_ignores_staging_and_paid_backup(capture):
    engine, pipeline, calls, clip = capture
    for relative in ('blink/.tmp/unfinished.mp4', 'blink_backup/26-12/26-12-17/18-00-00_other_001.mp4'):
        path = engine.mount / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'staging')
    engine.sync_once()
    assert len(pipeline.store.visits()) == 1


def test_cleanup_only_removes_verified_archived_source_bytes(capture, monkeypatch):
    from datetime import datetime, timezone
    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 17, 20, tzinfo=timezone.utc)
    monkeypatch.setattr('scripts.usb_helper.datetime', FrozenDateTime)
    engine, pipeline, calls, clip = capture
    engine.sync_once()
    device = Device(pipeline.settings.root)
    assert device.prune_archived(1) == 0  # Current visit is still within retention.
    old = engine.mount / 'blink/20-01/20-01-01/12-00-00_back_feeder_001.mp4'
    old.parent.mkdir(parents=True)
    old.write_bytes(clip.read_bytes())
    unarchived = old.with_name('12-00-01_back_feeder_001.mp4')
    unarchived.write_bytes(b'never archived')
    corrupt = old.with_name('12-00-02_back_feeder_001.mp4')
    corrupt.write_bytes(b'archive was corrupted')
    corrupt_id = hashlib.sha256(corrupt.read_bytes()).hexdigest()
    pipeline.ingest(corrupt, 'corrupt fixture')
    (engine.directory / 'receipts' / f'{corrupt_id}.json').write_text(json.dumps({'id': corrupt_id}))
    (pipeline.settings.data / 'clips' / f'{corrupt_id}.mp4').write_bytes(b'broken')
    staging = engine.mount / 'blink/.tmp/unfinished.mp4'
    staging.parent.mkdir(parents=True)
    staging.write_bytes(b'preserve')
    backup = engine.mount / 'blink_backup/backup.mp4'
    backup.parent.mkdir()
    backup.write_bytes(b'preserve')
    assert device.prune_archived(1) == 1
    assert not old.exists()
    assert unarchived.exists() and corrupt.exists() and staging.exists() and backup.exists()
    assert clip.exists()


def test_service_plan_has_one_app_no_http_bridge_and_fixed_privileges():
    units, rules = render(PurePosixPath('/home/pi/blinkpi-bird'), 'pi')
    assert 'blinkpi-bird.service' in units
    assert 'blinkpi-bird-gadget.service' in units
    assert 'blinkpi-bird-cleanup.timer' in units
    assert 'blinkpi-bird serve' in units['blinkpi-bird.service']
    assert 'bub-web' not in ''.join(units.values())
    assert '8080' not in ''.join(units.values())
    assert '*' not in rules
    assert 'cleanup' not in rules  # Only root timer may clean the buffer.
    for bad in ('pi;root', 'pi\nroot'):
        with pytest.raises(ValueError): render(PurePosixPath('/home/pi/app'), bad)
    with pytest.raises(ValueError): render(PurePosixPath('/home/pi/a path'), 'pi')


def test_boot_configuration_preserves_existing_modules_and_is_idempotent():
    command, config = boot_values('console=tty1 modules-load=foo root=PARTUUID=abc\n', '[all]\ngpu_mem=64\n')
    assert 'modules-load=foo,dwc2' in command
    assert 'gpu_mem=64' in config
    assert boot_values(command, config) == (command, config)
    with pytest.raises(ValueError): boot_values('root=abc', 'dtoverlay=dwc2,dr_mode=host')


def test_privileged_operations_only_pass_fixed_actions(monkeypatch):
    calls = []
    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, '', '')
    monkeypatch.setattr('bird.capture.subprocess.run', run)
    operations = USBOperations()
    operations.refresh(); operations.mount_ro(); operations.unmount()
    assert [args[-1] for args in calls] == ['refresh', 'mount', 'unmount']
    assert all(args[:3] == ['sudo', '-n', '/usr/local/libexec/blinkpi-bird-usb'] for args in calls)


@pytest.mark.parametrize('failed_unmount', [False, True])
def test_cleanup_restores_gadget_after_failure_unless_image_stays_writable(capture, monkeypatch, failed_unmount):
    import sys
    from types import SimpleNamespace
    engine, pipeline, calls, clip = capture
    engine.sync_once()  # Creates the app-owned coordination lock.
    device = Device(pipeline.settings.root)
    commands = []
    mounted = [False]
    monkeypatch.setitem(sys.modules, 'fcntl', SimpleNamespace(flock=lambda *args: None, LOCK_EX=1))
    monkeypatch.setattr('scripts.usb_helper.time.sleep', lambda *args: None)
    monkeypatch.setattr('scripts.usb_helper.os.path.ismount', lambda *args: mounted[0])
    monkeypatch.setattr(device, 'command', lambda *args: commands.append(args))
    monkeypatch.setattr(device, 'mount_image', lambda **kwargs: mounted.__setitem__(0, True))
    def prune(*args):
        raise OSError('Cannot read an archived clip')
    monkeypatch.setattr(device, 'prune_archived', prune)
    def unmount():
        if failed_unmount:
            raise OSError('Unmount failed')
        mounted[0] = False
    monkeypatch.setattr(device, 'unmount', unmount)
    with pytest.raises(OSError):
        device.cleanup()
    starts = [command for command in commands if command[:2] == ('systemctl', 'start')]
    assert bool(starts) is not failed_unmount
    assert mounted[0] is failed_unmount
