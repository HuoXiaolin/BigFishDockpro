"""Run with the project's Python. Only temporary fixtures, no desktop or registry writes."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from threading import Event
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import component_cleanup as cleanup
from cursor_styles import CursorStyles, pack_id
from shell_appearance import PAYLOAD_FILES
from taskbar_appearance import BACKEND_FILES, BACKEND_VERSION, PREVIOUS_BACKENDS


def make_shell(root, number, *, shared=False):
    folder = root / f'{number:016x}'
    folder.mkdir(parents=True)
    files = {}
    for name in PAYLOAD_FILES + (('BigFishShellAppearance.dll',) if shared else ()):
        data = (name + str(number)).encode()
        (folder / name).write_bytes(data)
        files[name] = hashlib.sha256(data).hexdigest()
    (folder / 'manifest.json').write_text(json.dumps(
        dict(protocol=1, build=folder.name, files=files)), encoding='utf-8')
    time.sleep(.01)
    return folder


@unittest.skipUnless(os.name == 'nt', 'Windows file and registry semantics')
class CleanupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.shell = self.root / 'BigFishDock/ShellAppearance'
        self.bar = self.root / 'BigFishDock/TaskbarBackend'
        self.config = self.root / 'Roaming/BigFishDock'
        self.payload = make_shell(self.root / 'dist', 4)

    def plans(self):
        return list(cleanup.candidates(self.root, self.config, self.payload, self.root / 'packs'))

    def test_shell_and_sandbox_two_revisions_and_rollback(self):
        for root in [self.shell, *[self.root / 'Packages' / pkg / 'LocalState/BigFishDock/shell-appearance/components'
                                   for pkg in cleanup.SHELL_PACKAGES]]:
            folders = [make_shell(root, i, shared=(i == 3)) for i in range(1, 6)]
            (root / 'unknown').mkdir()
            plans = self.plans()
            self.assertEqual({r.folder for r in plans}, set(folders[:2]))
            for plan in plans:
                self.assertTrue(cleanup.retire(plan, preview=True))
                self.assertTrue(plan.folder.is_dir())
                self.assertTrue(cleanup.retire(plan))
            self.assertTrue(all(f.is_dir() for f in folders[2:]))  # includes a newer install
            self.assertTrue((root / 'unknown').is_dir())
            self.assertEqual(self.plans(), [])

    def test_incomplete_rollback_and_unmanaged_files(self):
        old, previous, active = [make_shell(self.shell, i) for i in (1, 3, 4)]
        plan, = self.plans()
        unknown = old / 'keep.txt'
        unknown.write_text('user file')
        self.assertEqual(self.plans(), [])
        with self.assertRaises(ValueError):
            cleanup.retire(plan)
        unknown.unlink()
        (previous / PAYLOAD_FILES[0]).write_bytes(b'broken')
        self.assertEqual(self.plans(), [])
        self.assertTrue(old.exists() and active.exists())

    def test_reject_hardlinks_and_keep_foreign_archive(self):
        old, _, _ = [make_shell(self.shell, i) for i in (1, 3, 4)]
        alias = self.root / 'external.dll'
        os.link(old / PAYLOAD_FILES[0], alias)
        self.assertEqual(self.plans(), [])
        self.assertTrue(alias.is_file())
        for name in (BACKEND_VERSION, *PREVIOUS_BACKENDS[:2]):
            d = self.bar / name
            d.mkdir(parents=True)
            for fn in BACKEND_FILES:
                (d / fn).write_bytes(b'payload')
            (d / 'settings.json').write_bytes(b'custom')
        foreign = self.bar / 'retired-settings.zip'
        foreign.write_bytes(b'unrelated')
        plan, = self.plans()
        with self.assertRaises(zipfile.BadZipFile):
            cleanup.retire(plan)
        self.assertEqual((plan.folder / 'settings.json').read_bytes(), b'custom')
        self.assertEqual(foreign.read_bytes(), b'unrelated')

    def test_locked_or_changed_revision_survives_and_unlock_can_retry(self):
        old, _, _ = [make_shell(self.shell, i) for i in (1, 3, 4)]
        plan, = self.plans()
        target = old / PAYLOAD_FILES[-1]
        with target.open('rb'):
            with self.assertRaises(OSError):
                cleanup.retire(plan)
        original = target.read_bytes()
        target.write_bytes(b'X' * len(original))
        with self.assertRaises(ValueError):
            cleanup.retire(plan)
        target.write_bytes(original)
        stop = Event()
        stop.set()
        self.assertFalse(cleanup.retire(plan, cancelled=stop))
        self.assertEqual(len(list(old.iterdir())), 4)
        self.assertTrue(cleanup.retire(plan))

    def test_windows_mapped_dll_does_not_partially_delete(self):
        import _ctypes
        folder = self.root / 'mapped'
        folder.mkdir()
        a, b = folder / 'first.txt', folder / 'sample.dll'
        a.write_bytes(b'preserve')
        shutil.copyfile(Path(os.environ['SystemRoot']) / 'System32/version.dll', b)
        hashes = {p.name: cleanup._hash(p) for p in (a, b)}
        plan = cleanup.Revision('shell', folder, hashes, sum(p.stat().st_size for p in (a, b)))
        lib = ctypes.WinDLL(str(b))
        try:
            with self.assertRaises(OSError):
                cleanup.retire(plan)
        finally:
            _ctypes.FreeLibrary(lib._handle)
        self.assertTrue(a.is_file() and b.is_file())
        self.assertTrue(cleanup.retire(plan))

    def test_taskbar_saves_settings_and_skips_unknown_files(self):
        for name in (BACKEND_VERSION, *PREVIOUS_BACKENDS):
            d = self.bar / name
            (d / 'Assets').mkdir(parents=True)
            for f in BACKEND_FILES:
                (d / f).write_bytes(b'file')
            (d / 'Assets/SplashScreen.jpeg').write_bytes(b'image')
            (d / 'settings.json').write_bytes(name.encode())
            (d / 'tray-overflow.ini').write_bytes(b'keep')
        custom = self.bar / PREVIOUS_BACKENDS[-1]
        (custom / 'user.txt').write_bytes(b'user')
        plans = self.plans()
        self.assertEqual({r.folder.name for r in plans}, set(PREVIOUS_BACKENDS[1:-1]))
        for plan in plans:
            self.assertTrue(cleanup.retire(plan))
        with zipfile.ZipFile(self.bar / 'retired-settings.zip') as z:
            for name in PREVIOUS_BACKENDS[1:-1]:
                self.assertEqual(z.read(name + '/settings.json'), name.encode())
                self.assertEqual(z.read(name + '/tray-overflow.ini'), b'keep')
        self.assertTrue(all((self.bar / n / 'settings.json').exists() for n in (BACKEND_VERSION, PREVIOUS_BACKENDS[0], custom.name)))
        self.assertFalse(self.plans())

    def test_cursor_revisions_grouped_by_name_and_guarded_at_commit(self):
        service = CursorStyles(self.config, None)
        groups = {}
        packs = {}
        for name in ('GrokBot · 黑色', 'GrokBot · 蓝色'):
            folders = []
            for i in range(4):
                files = {'pack.ini': f'name={name}\nArrow=arrow.cur\n'.encode(), 'arrow.cur': bytes([i])}
                folder, _ = service._store({}, files, 'bundled')
                self.assertEqual(folder.name, pack_id({k: hashlib.sha256(v).digest() for k, v in files.items()}))
                folders.append(folder)
                time.sleep(.01)
            groups[name] = folders
            packs[name] = (name, {}, files)
            service._store({}, files, 'imported')
        black, blue = groups.values()
        (blue[0] / 'arrow.cur').write_bytes(b'modified')
        refs = {black[0].name}
        with patch('cursor_styles.bundled_styles', return_value=[SimpleNamespace(name=n, source=n) for n in groups]), \
                patch('cursor_styles.read_pack', side_effect=packs.get), patch.object(cleanup, 'cursor_references', return_value=refs):
            plans = self.plans()
            self.assertEqual({r.folder for r in plans}, {black[1], blue[1]})
            refs.add(black[1].name)
            for plan in plans:
                self.assertEqual(cleanup.retire(plan), plan.folder == blue[1])
        self.assertTrue(all(p.exists() for p in black + [blue[0], *blue[2:]]))
        self.assertEqual(len(list((service.library / 'imported').iterdir())), 2)

    def test_idle_start_and_no_work_after_exit(self):
        from runtime_controller import RuntimeController
        runtime = SimpleNamespace(closed=False, session_ending=False, startup=True,
                                  cleanup_cancelled=None, ui_busy=lambda: False,
                                  api=SimpleNamespace(CONFIG_DIR=str(self.config), log=print))
        runtime.cleanup_component_versions = lambda: RuntimeController.cleanup_component_versions(runtime)
        with patch('runtime_controller.QTimer') as timer, patch('threading.Thread') as worker:
            runtime.cleanup_component_versions()
            timer.singleShot.assert_called_once_with(15000, runtime.cleanup_component_versions)
            worker.assert_not_called()
            runtime.startup = None
            runtime.cleanup_component_versions()
            runtime.cleanup_component_versions()
            worker.return_value.start.assert_called_once()
            runtime.closed = True
            runtime.cleanup_cancelled = None
            runtime.cleanup_component_versions()
            worker.return_value.start.assert_called_once()

    def test_background_pass_and_restart_after_interruption(self):
        import threading
        env = {'LOCALAPPDATA': str(self.root), 'FISHDOCK_TEST_DESKTOP': ''}
        folders = [make_shell(self.shell, i) for i in range(1, 5)]
        messages = []
        stop = Event()
        with patch.dict(os.environ, env), patch('shell_appearance.payload_root', return_value=self.payload):
            with patch.dict(os.environ, {'FISHDOCK_TEST_DESKTOP': 'preview'}):
                cleanup.cleanup(self.config, stop, messages.append)
            self.assertTrue(all(p.exists() for p in folders))
            # The cancellation point is between two fully committed revisions.
            def stop_pass(seconds):
                stop.set()
                return True
            with patch.object(stop, 'wait', side_effect=stop_pass):
                cleanup.cleanup(self.config, stop, messages.append)
            self.assertEqual(sum(p.exists() for p in folders), 3)
            self.assertTrue(all(p.exists() for p in folders[2:]))
            worker = threading.Thread(target=cleanup.cleanup, args=(self.config, Event(), messages.append))
            worker.start()
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive())
            self.assertEqual([p.exists() for p in folders], [False, False, True, True])
            self.assertEqual(len(messages), 1)
            with patch('shell_appearance.verify_payload', side_effect=AssertionError('Redundant verification')):
                cleanup.cleanup(self.config, Event(), messages.append)
            self.assertEqual(len(messages), 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
