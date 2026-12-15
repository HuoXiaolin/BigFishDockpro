# Build a directory bundle, then let the installer compress it once with LZMA2.
from pathlib import Path
import json
import os
import ssl
import sys
root = Path(SPECPATH).parent
single_file = os.environ.get('FISHDOCK_ONEFILE') == '1'
# Store the optional installer in the Python archive. Both builds can export
# the original bytes without unpacking a runnable setup file at startup.
pawnio_dir = root / 'artifacts/pawnio'
pawnio_setup = pawnio_dir / 'PawnIO_setup.exe'
(pawnio_dir / '_pawnio_payload.py').write_text(
    f'INSTALLER = {pawnio_setup.read_bytes()!r}\n', encoding='ascii')
# Some Python distributions load additional trust restrictions from ssl.py's
# directory. Keep that file beside the frozen module as well.
tls_policy = Path(ssl.__file__).with_name('codex-rejected-cas.pem')
tls_data = [(str(tls_policy), '.')] if tls_policy.is_file() else []
cursor_data = []
if os.environ.get('FISHDOCK_LOCAL_CURSOR_STYLES') == '1':
    cursor_payload = root / 'artifacts/local-cursor-styles'
    cursor_index = cursor_payload / 'index.json'
    cursor_files = [filename for _, filename in json.loads(cursor_index.read_text(encoding='utf-8'))]
    cursor_data = [(str(cursor_payload / name), 'assets/cursor-styles/local')
                   for name in (cursor_index.name, *cursor_files)]
taskbar_data = []
if single_file:
    payload = root / 'artifacts/taskbar-payload'
    taskbar_data = [(str(payload / name), 'taskbar-payload') for name in ('VCLibs-x64.appx', 'WinUI-x64.appx')]
    taskbar_data.append((str(payload / 'backend'), 'taskbar-payload/backend'))
    taskbar_data.append((str(root / 'tools/install_taskbar_frameworks.ps1'), 'taskbar-payload'))
# Select the current shell payload explicitly. A build cache can still contain
# the retired shared-host DLL from a previous version.
shell = root / 'artifacts/shell-appearance'
shell_files = json.loads((shell / 'manifest.json').read_text(encoding='utf-8'))['files']
shell_data = [(str(shell / name), 'shell-appearance') for name in ('manifest.json', *shell_files)]
a = Analysis([str(root / 'app/dock.py')], pathex=[str(root/name) for name in ('app','tests','tools')] + [str(pawnio_dir)],
    binaries=[(str(root / 'artifacts/dock-render/DockRefraction.dll'), 'dock-render')],
    datas=[(str(root / 'artifacts/generated/DesktopResourceProbe.exe'), 'resource-probe'), (str(root / 'artifacts/presentmon/PresentMon.exe'), 'resource-probe'), (str(root / 'artifacts/presentmon/DesktopFrameProbe.exe'), 'resource-probe'), (str(root / 'licenses/PresentMon-LICENSE.txt'),'licenses'), (str(root / 'assets/dock.ico'), 'assets'), (str(root / 'assets/holidays'), 'assets/holidays'), (str(root / '使用说明.md'), '.'), (str(root / 'LICENSE'), '.'),
                        (str(root / 'licenses'), 'licenses'),
                        (str(root / 'docs/2.4G外设适配.md'), 'docs'),
                        (str(root / 'docs/系统面板外观.md'), 'docs'),
                        (str(root / 'assets/ai-providers'), 'assets/ai-providers'),
                        (str(root / 'assets/cursor-styles/*.tar.xz'), 'assets/cursor-styles'),
                        (str(root / 'assets/almanac'), 'assets/almanac'),
                        (str(root / 'assets/runner/*.png'), 'assets/runner'),
                        (str(root / 'assets/reminder-sounds'), 'assets/reminder-sounds'),
                        (str(root / 'artifacts/deck-bridge/BigFishDeckBridge.exe'), 'deck-bridge'),
                        (str(root / 'artifacts/generated/version.json'), '.'),
                        (str(root / 'tools/apply_update.ps1'), 'update'),
                        (str(root / 'assets/default_settings.json'), 'assets')] + shell_data + tls_data + taskbar_data + cursor_data,
    hiddenimports=[], hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['PyQt5.QtNetwork', 'PyQt5.QtQml', 'PyQt5.QtQuick', 'PyQt5.QtWebEngine',
              'PyQt5.QtWebEngineCore', 'PyQt5.QtWebEngineWidgets', 'PyQt5.QtSql',
              'PyQt5.QtMultimedia', 'PyQt5.QtPrintSupport', 'PyQt5.QtTest', 'tkinter'],
    # Keep assertions executable in the bundled self-test modules.
    noarchive=False, optimize=0)
# Only the native Windows platform and the icon/image formats used by this app.
def retain(entry):
    name = entry[0].replace('\\', '/').lower()
    # Qt's hook collects optional dependencies before plugin filtering. This app
    # uses QPainter's raster engine and loads Qt SVG only for imported faces.
    if name.rsplit('/', 1)[-1] in {
        'opengl32sw.dll', 'd3dcompiler_47.dll', 'libegl.dll', 'libglesv2.dll',
        'qt5quick.dll', 'qt5qml.dll', 'qt5qmlmodels.dll', 'qt5websockets.dll',
        'qt5network.dll', 'qt5dbus.dll'}:
        return False
    if '/translations/' in name:
        return False
    if '/plugins/' in name:
        return name.endswith(('/platforms/qwindows.dll', '/imageformats/qico.dll',
                              '/imageformats/qjpeg.dll','/imageformats/qgif.dll',
                              '/imageformats/qwebp.dll','/imageformats/qtiff.dll'))
    return True
a.binaries = [e for e in a.binaries if retain(e)]
a.datas = [e for e in a.datas if retain(e)]
pyz = PYZ(a.pure)
windows_options = dict(debug=False, bootloader_ignore_signals=False, strip=False, upx=False, console=False,
                       manifest=str(root/'assets/BigFishDockpro.manifest'), icon=str(root/'assets/dock.ico'),
                       version=str(root/'artifacts/generated/version_info.txt'))
# Keep the stock launcher for the installed directory bundle. Both portable
# variants use the pinned windowed launcher with bounded session cleanup.
class PortableEXE(EXE):
    def _bootloader_file(self, exe, extension=None):
        if exe != 'run' or extension != '.exe' or self.debug or self.console:
            raise ValueError('The portable launcher requires a windowed Windows release build')
        path = root / 'artifacts/portable-bootloader/runw.exe'
        if not path.is_file():
            raise FileNotFoundError(path)
        return str(path)

exe_type = PortableEXE if single_file else EXE
exe = exe_type(pyz, a.scripts, *( [a.binaries, a.datas] if single_file else [[]] ),
          exclude_binaries=not single_file, name='BigFishDockpro', **windows_options)
if single_file and os.environ.get('FISHDOCK_BUNDLE_DOTNET') == '1':
    sys.path.insert(0, str(root/'tools'))
    from portable_dotnet import BASENAME, runtime_entries
    bundled = PortableEXE(pyz, a.scripts, a.binaries, a.datas, runtime_entries(),
                  name=Path(BASENAME).stem, **windows_options)
if not single_file:
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='BigFishDockpro')
