"""Retire only verified, unused revisions of Dock's installed appearance components."""
from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
import zipfile


SHELL_PACKAGES = ('Microsoft.Windows.ShellExperienceHost_cw5n1h2txyewy',
                  'MicrosoftWindows.Client.CBS_cw5n1h2txyewy')
SETTINGS = {'settings.json', 'tray-overflow.ini'}
TASKBAR_EXTRAS = {'Microsoft-WinUI-LICENSE.txt', 'TranslucentTB-LICENSE.txt',
                  'THIRD-PARTY-NOTICES.txt', 'Assets/SplashScreen.jpeg',
                  'Assets/SplashScreen.scale-400.jpeg'}
ARCHIVE_HEADER = b'BigFishDock retired taskbar settings v1'
ERRORS = (OSError, ValueError, RecursionError, zipfile.BadZipFile)


@dataclass(frozen=True)
class Revision:
    kind: str
    folder: Path
    hashes: dict[str, bytes]
    size: int


def _folder(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return (path.is_absolute() and stat.S_ISDIR(info.st_mode)
            and not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and path.resolve(strict=True) == path)


def _plain(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('Unexpected link or special file')
    return info.st_size


def _files(folder, *, assets=False):
    if not _folder(folder):
        raise ValueError('Invalid revision directory')
    sizes = {}
    for file in folder.iterdir():
        if assets and file.name == 'Assets' and _folder(file):
            for image in file.iterdir():
                sizes['Assets/' + image.name] = _plain(image)
        else:
            sizes[file.name] = _plain(file)
    return sizes


def _hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').digest()


def _history(folders, current):
    """Never remove a more recent install when running a rolled-back executable."""
    if len(folders) < 3:
        return []
    active = next((p for p in folders if p.name == current), None)
    if not active:
        return []
    stamp = active.stat().st_birthtime_ns
    return sorted((p for p in folders if p.stat().st_birthtime_ns < stamp),
                  key=lambda p: p.stat().st_birthtime_ns, reverse=True)


def _shell_manifest(folder):
    from shell_appearance import PAYLOAD_FILES
    sizes = _files(folder)
    if sizes.get('manifest.json', 65537) > 65536:
        raise ValueError('Missing or oversized component manifest')
    raw = (folder / 'manifest.json').read_bytes()
    manifest = json.loads(raw)
    names = set(sizes) - {'manifest.json'}
    if (not isinstance(manifest, dict) or manifest.get('protocol') != 1 or
            manifest.get('build') != folder.name or
            names not in (set(PAYLOAD_FILES), set(PAYLOAD_FILES) | {'BigFishShellAppearance.dll'}) or
            not isinstance(manifest.get('files'), dict) or set(manifest['files']) != names):
        raise ValueError('Unrecognized component manifest')
    hashes = {}
    for name, digest in manifest['files'].items():
        if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('Invalid component digest')
        hashes[name] = bytes.fromhex(digest)
    hashes['manifest.json'] = hashlib.sha256(raw).digest()
    return Revision('shell', folder, hashes, sum(sizes.values()))


def _shell(root, payload):
    from shell_appearance import BUILD_ID, verify_payload
    folders = [p for p in root.iterdir() if BUILD_ID.fullmatch(p.name) and _folder(p)]
    if len(folders) < 3:
        return
    current = verify_payload(payload)
    active = root / current['build']
    history = _history(folders, active.name)
    if len(history) < 2:
        return
    # Make sure the current install and its rollback copy are complete on this host.
    for path in (active, history[0]):
        revision = _shell_manifest(path)
        if path == active and any(revision.hashes.get(name) != bytes.fromhex(digest)
                                  for name, digest in current['files'].items()):
            return
        if any(_hash(path / name) != expected for name, expected in revision.hashes.items()):
            return
    for folder in history[1:]:
        try:
            yield _shell_manifest(folder)
        except ERRORS:
            continue


def _taskbar(root):
    from taskbar_appearance import BACKEND_FILES, BACKEND_VERSION, PREVIOUS_BACKENDS, backend_ready
    active = root / BACKEND_VERSION
    if not _folder(active) or not backend_ready(active):
        return
    installed = [root / name for name in PREVIOUS_BACKENDS
                 if _folder(root / name) and backend_ready(root / name)]
    if len(installed) < 2:
        return
    # Never retire a working fallback if either retained copy has been redirected.
    for folder in (active, installed[0]):
        for name in BACKEND_FILES:
            _plain(folder / name)
    shared = {n: _hash(active / n) for n in BACKEND_FILES if n != 'ExplorerTAP.dll'}
    allowed = set(BACKEND_FILES) | SETTINGS | TASKBAR_EXTRAS
    for folder in installed[1:]:
        try:
            sizes = _files(folder, assets=True)
            if not sizes.keys() <= allowed or any(sizes.get(n, 0) > 65536 for n in SETTINGS):
                continue
            # These releases share the same upstream executable and libraries.
            # Only the patched ExplorerTAP and the notices changed between builds.
            hashes = {n: _hash(folder / n) for n in sizes}
            if any(hashes.get(n) != digest for n, digest in shared.items()):
                continue
            yield Revision('taskbar', folder, hashes, sum(sizes.values()))
        except ERRORS:
            continue


def cursor_references():
    """Also protect individually overridden roles and registered but inactive schemes."""
    import winreg
    from cursor_windows import KEY
    names = set()
    keys = ((winreg.HKEY_CURRENT_USER, KEY), (winreg.HKEY_CURRENT_USER, KEY + r'\Schemes'),
            (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Control Panel\Cursors\Schemes'))
    for hive, key in keys:
        try:
            handle = winreg.OpenKey(hive, key)
        except FileNotFoundError:
            if key == KEY:
                raise
            continue
        with handle:
            for i in range(winreg.QueryInfoKey(handle)[1]):
                value = winreg.EnumValue(handle, i)[1]
                if not isinstance(value, str):
                    continue
                for part in os.path.expandvars(value).split(','):
                    if '~' in part and not part.startswith('\\\\'):
                        part = os.path.realpath(part.strip(' "'))
                    names.update(re.findall(r'[0-9a-f]{24}', part.lower()))
    return names


def _cursor_revision(folder):
    from cursor_styles import CURSOR_EXTENSIONS, NOTICE_FILES, PACK_LIMIT, is_manifest, pack_id
    sizes = _files(folder)
    if sum(sizes.values()) > PACK_LIMIT or any(
            Path(n).suffix.lower() not in CURSOR_EXTENSIONS and
            n.lower() not in NOTICE_FILES and not is_manifest(Path(n)) for n in sizes):
        return None
    hashes = {n: _hash(folder / n) for n in sizes}
    if pack_id(hashes) != folder.name:
        return None
    return Revision('cursor', folder, hashes, sum(sizes.values()))


def _cursors(root, archives):
    from cursor_styles import (INF_LIMIT, LEGACY_GROKBOT, PACK_ERRORS, bundled_styles,
                               is_manifest, pack_id, parse_manifest, read_pack)
    groups = {}
    for folder in root.iterdir():
        if not re.fullmatch('[0-9a-f]{24}', folder.name) or not _folder(folder):
            continue
        try:
            manifests = [p for p in folder.iterdir() if is_manifest(p)]
            if len(manifests) != 1 or _plain(manifests[0]) > INF_LIMIT:
                continue
            name, _ = parse_manifest(manifests[0], manifests[0].read_bytes(), '')
            key = LEGACY_GROKBOT.get(name.casefold(), name).casefold()
            groups.setdefault(key, []).append(folder)
        except PACK_ERRORS:
            continue
    # Do not decompress packs or query Windows on ordinary starts with one or two copies.
    for style in bundled_styles(archives):
        folders = groups.get(style.name.casefold(), [])
        if len(folders) < 3:
            continue
        try:
            name, _, contents = read_pack(style.source)
            if name.casefold() != style.name.casefold():
                continue
            current = pack_id({n: hashlib.sha256(data).digest() for n, data in contents.items()})
            del contents
            history = _history(folders, current)
            if len(history) < 2 or not _cursor_revision(root / current) or not _cursor_revision(history[0]):
                continue
            protected = cursor_references()
            for folder in history[1:]:
                if folder.name in protected:
                    continue
                revision = _cursor_revision(folder)
                if revision:
                    yield revision
        except PACK_ERRORS:
            continue


def candidates(local, config, payload, archives):
    """Only Dock-owned deployment roots. User imports and the original packs are never scanned."""
    roots = [local / 'BigFishDock/ShellAppearance']
    roots += [local / 'Packages' / family / 'LocalState/BigFishDock/shell-appearance/components'
              for family in SHELL_PACKAGES]
    for root in roots:
        try:
            if _folder(root):
                yield from _shell(root, payload)
        except ERRORS:
            continue
    for root, scan in ((local / 'BigFishDock/TaskbarBackend', _taskbar),
                       (config / 'cursor-styles/bundled', lambda p: _cursors(p, archives))):
        try:
            if _folder(root):
                yield from scan(root)
        except ERRORS:
            continue


def _save_settings(root, entries):
    """Keep the original bytes of each retired worker's own settings before removing it."""
    if not entries:
        return
    target = root / 'retired-settings.zip'
    if target.exists():
        if _plain(target) > 2**20:
            raise ValueError('Unexpected settings archive')
        with zipfile.ZipFile(target) as old:
            if old.comment != ARCHIVE_HEADER or sum(x.file_size for x in old.infolist()) > 2**20:
                raise ValueError('Unknown settings archive')
            prior = {entry.filename: old.read(entry) for entry in old.infolist()}
            if len(prior) != len(old.infolist()) or any(
                    name in prior and prior[name] != data for name, data in entries.items()):
                raise ValueError('Conflicting settings archive')
            if entries.items() <= prior.items():
                return
            entries.update(prior)
    with NamedTemporaryFile(dir=root, delete=False, suffix='.pending') as tmp:
        staged = Path(tmp.name)
    try:
        with zipfile.ZipFile(staged, 'w', zipfile.ZIP_DEFLATED) as z:
            z.comment = ARCHIVE_HEADER
            for name, data in entries.items():
                z.writestr(name, data)
        with zipfile.ZipFile(staged) as z:
            if any(z.read(k) != v for k, v in entries.items()):
                raise OSError('Taskbar settings backup failed')
        staged.replace(target)
    finally:
        staged.unlink(missing_ok=True)


def _exclusive(path):
    """Hold a non-sharing handle to the actual file until the whole revision passes preflight."""
    import ctypes
    from ctypes import wintypes as W
    import msvcrt
    open_file = ctypes.WinDLL('kernel32', use_last_error=True).CreateFileW
    open_file.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID, W.DWORD, W.DWORD, W.HANDLE]
    open_file.restype = W.HANDLE
    # GENERIC_READ | DELETE, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT.
    handle = open_file(str(path), 0x80010000, 0, None, 3, 0x00200000, None)
    if handle == W.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        ctypes.windll.kernel32.CloseHandle(W.HANDLE(handle))
        raise
    return os.fdopen(fd, 'rb')


def _delete_on_close(streams):
    """Windows refuses mapped DLLs. Cancel the other pending deletes if any file is busy."""
    import ctypes
    import msvcrt
    from ctypes import wintypes as W
    disposition = ctypes.WinDLL('kernel32', use_last_error=True).SetFileInformationByHandle
    disposition.argtypes = [W.HANDLE, ctypes.c_int, W.LPVOID, W.DWORD]
    marked = []
    flag = ctypes.c_ubyte(1)
    for stream in streams:
        handle = msvcrt.get_osfhandle(stream.fileno())
        if not disposition(handle, 4, ctypes.byref(flag), 1):  # FileDispositionInfo
            error = ctypes.WinError(ctypes.get_last_error())
            flag.value = 0
            for previous in marked:
                disposition(previous, 4, ctypes.byref(flag), 1)
            raise error
        marked.append(handle)


def retire(revision, *, preview=False, cancelled=None):
    """Check every file and lock before committing. Never recursively remove directories."""
    folder = revision.folder
    sizes = _files(folder, assets=revision.kind == 'taskbar')
    if sizes.keys() != revision.hashes.keys() or sum(sizes.values()) != revision.size:
        raise ValueError('Revision changed during inspection')
    with ExitStack() as stack:
        streams = {}
        for name, expected in revision.hashes.items():
            if cancelled and cancelled.is_set():
                return False
            stream = streams[name] = stack.enter_context(_exclusive(folder / name))
            if hashlib.file_digest(stream, 'sha256').digest() != expected:
                raise ValueError('Modified component')
        if revision.kind == 'cursor' and folder.name in cursor_references():
            return False
        if preview:
            return True
        if revision.kind == 'taskbar':
            settings = {}
            for name in SETTINGS.intersection(streams):
                streams[name].seek(0)
                settings[folder.name + '/' + name] = streams[name].read()
            _save_settings(folder.parent, settings)
        if cancelled and cancelled.is_set():
            return False
        _delete_on_close(streams.values())
    if revision.kind == 'taskbar' and (folder / 'Assets').is_dir():
        (folder / 'Assets').rmdir()
    folder.rmdir()
    return True


def cleanup(config, cancelled, log):
    """One deferred pass. Locked, partial or unknown revisions are left for a later launch."""
    from cursor_styles import ARCHIVES
    from shell_appearance import payload_root
    if (cancelled.is_set() or os.environ.get('FISHDOCK_TEST_DESKTOP')
            or not os.environ.get('LOCALAPPDATA') or os.name != 'nt'):
        return
    local = Path(os.environ['LOCALAPPDATA'])
    count = freed = skipped = 0
    try:
        for revision in candidates(local, Path(config), payload_root(), ARCHIVES):
            if cancelled.is_set():
                return
            try:
                if retire(revision, cancelled=cancelled):
                    count += 1
                    freed += revision.size
            except ERRORS:
                skipped += 1
            if cancelled.wait(.12):
                return
    except ERRORS as error:
        log('外观组件清理已暂停，' + str(error))
    if count or skipped:
        log(f'清理旧版外观组件 {count} 份，移除 {freed / 2**20:.2f} MiB，跳过 {skipped} 份。')
