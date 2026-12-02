"""Launchable Windows applications and their registered installation dates."""
import ctypes
from ctypes import wintypes
from datetime import datetime
from functools import lru_cache
import json
import os
from pathlib import PureWindowsPath
import re
import subprocess
import unicodedata
import winreg

from app_catalog import common_windows_tools, discover_apps, is_uninstall_entry, launch_identity, path_key, store_apps_output
from running_apps import HOSTS, program_description
from shortcut_mapping import is_reference, map_entry


APPS_FOLDER = 'shell:AppsFolder\\'
ELEVATED_EXTENSIONS = {'.exe', '.com'}
APPLICATION_EXTENSIONS = ELEVATED_EXTENSIONS | {'.msc', '.appref-ms'}
WRAPPERS = {'cmd.exe', 'powershell.exe', 'pwsh.exe', 'wscript.exe', 'cscript.exe'}
SYSTEM_HOSTS = HOSTS | {'dllhost.exe', 'rundll32.exe', 'regsvr32.exe', 'taskhostw.exe'}
DEPENDENCY_NAME = re.compile(r'^(?:microsoft\s+)?(?:visual\s+c\+\+.*(?:redistributable|runtime|运行库|可再发行|可再分发)|'
                             r'\.net\b.*(?:runtime|host|targeting pack|运行时)|'
                             r'windows\s+(?:desktop\s+runtime|app\s+runtime))', re.I)
INSTALLER_NAME = re.compile(r'^(?:setup|install|vc_?redist|vcruntime)(?:$|[_. -])', re.I)
PACKAGE_ID = re.compile(r'[A-Za-z0-9][.A-Za-z0-9-]*_[A-Za-z0-9]+![.A-Za-z0-9_-]+')
UNINSTALL_KEY = r'Software\Microsoft\Windows\CurrentVersion\Uninstall'
APP_PATHS_KEY = r'Software\Microsoft\Windows\CurrentVersion\App Paths'
SYSTEM_SEARCH_NAMES = {
    'control': 'Control Panel', 'settings': '系统设置 Windows Settings ms-settings',
    'explorer': '文件管理 File Explorer explorer', 'taskmgr': 'Task Manager taskmgr',
    'devmgmt': 'Device Manager devmgmt', 'compmgmt': 'Computer Management compmgmt',
    'diskmgmt': 'Disk Management diskmgmt', 'msinfo': 'System Information msinfo32',
    'resmon': 'Resource Monitor resmon', 'snipping': '截图工具 Snipping Tool',
    'calculator': '计算器 Calculator calc', 'notepad': '记事本 Notepad', 'paint': '画图 Paint mspaint',
    'cmd': 'Command Prompt cmd', 'terminal': '终端 Windows Terminal wt', 'store': '微软商店 Microsoft Store',
}

# Use the same current-user catalog as Start, and query package metadata in the
# same cancellable PowerShell process. A failure in one source leaves the others.
SHELL_CATALOG = r"""
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$ProgressPreference='SilentlyContinue'
$apps=@(Get-StartApps -ErrorAction SilentlyContinue | Select-Object Name,AppID)
$packages=@()
try {
    $manager=[Windows.Management.Deployment.PackageManager,Windows.Management.Deployment,ContentType=WindowsRuntime]::new()
    $user=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $packages=@(foreach($package in $manager.FindPackagesForUser($user)){
        try {
            [pscustomobject]@{
                family=$package.Id.FamilyName
                directory=$package.InstalledLocation.Path
                installed=$package.InstalledDate.ToString('yyyyMMddHHmmss')
            }
        }catch{}
    })
}catch{}
@{apps=$apps;packages=$packages} | ConvertTo-Json -Depth 4 -Compress
"""


def words(text):
    return tuple(re.findall(r'[^\W_]+', unicodedata.normalize('NFKC', text).casefold()))


def search_form(name):
    parts = words(name)
    return (' '.join(parts), ''.join(parts), ''.join(part[0] for part in parts))


def matches(form, terms):
    name, compact, initials = form
    for term in terms:
        if term in name or term in compact or initials.startswith(term):
            continue
        # Ordered letters also find abbreviations across word boundaries.
        position = 0
        for character in term:
            position = compact.find(character, position) + 1
            if position == 0:
                return False
    return True


def install_date(value):
    value = str(value or '').strip()
    if not value:
        return 0
    for fmt in ('%Y%m%d', '%Y%m%d%H%M%S', '%Y-%m-%d'):
        try:
            date = datetime.strptime(value, fmt)
        except ValueError:
            continue
        return int(date.strftime('%Y%m%d%H%M%S')) if date.year >= 1980 else 0
    return 0


def executable_from_icon(value):
    # DisplayIcon may end with a signed icon index, including for a quoted path.
    path = os.path.expandvars(re.sub(r',\s*-?\d+\s*$', '', value or '').strip(' "'))
    return path if os.path.isabs(path) and PureWindowsPath(path).suffix.casefold() == '.exe' else ''


def registry_entries(branch, cancelled):
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, branch, 0, winreg.KEY_READ | view) as root:
                    for index in range(winreg.QueryInfoKey(root)[0]):
                        if cancelled():
                            return
                        try:
                            name = winreg.EnumKey(root, index)
                            with winreg.OpenKey(root, name) as key:
                                yield name, key
                        except OSError:
                            continue
            except OSError:
                continue


def registered_installs(cancelled):
    result = {}
    for _, key in registry_entries(UNINSTALL_KEY, cancelled):
        values = registry_values(key)
        name = values['DisplayName']
        if not isinstance(name, str) or not name.strip() or values['SystemComponent'] or values['ParentKeyName']:
            continue
        icon = executable_from_icon(values['DisplayIcon']) if isinstance(values['DisplayIcon'], str) else ''
        location = values['InstallLocation']
        directory = os.path.expandvars(location.strip(' "')) if isinstance(location, str) else ''
        if not os.path.isabs(directory):
            directory = ''
        result[name.strip(), install_date(values['InstallDate']), icon, directory] = None
    return list(result)


def registered_programs(cancelled):
    result = {}
    for _, key in registry_entries(APP_PATHS_KEY, cancelled):
        try:
            value = winreg.QueryValueEx(key, '')[0]
        except OSError:
            continue
        path = os.path.expandvars(value.strip(' "')) if isinstance(value, str) else ''
        if os.path.isabs(path) and os.path.isfile(path) and path_token(path) not in result:
            result[path_token(path)] = {'path': path, 'name': program_description(path)}
    return list(result.values())


def registry_values(key):
    values = {}
    for field in ('DisplayName', 'SystemComponent', 'ParentKeyName', 'DisplayIcon', 'InstallLocation', 'InstallDate'):
        try:
            values[field] = winreg.QueryValueEx(key, field)[0]
        except OSError:
            values[field] = None
    return values


def path_token(path):
    return os.path.normcase(os.path.normpath(path))


def package_rows(data):
    return {row['family'].casefold(): row for row in data.get('packages', []) if row.get('family')}


@lru_cache(maxsize=1)
def binary_type_api():
    function = ctypes.WinDLL('kernel32').GetBinaryTypeW
    function.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    function.restype = wintypes.BOOL
    return function


def executable(path):
    kind = wintypes.DWORD()
    return bool(binary_type_api()(path, ctypes.byref(kind))) and kind.value in (0, 6)


def argument_targets(item):
    from shell_appid import arguments_list
    arguments = item.get('arguments')
    return arguments_list(arguments) if arguments else ()


def registered_shell_command(subkey):
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, subkey) as key:
            for name in ('', 'DelegateExecute'):
                try:
                    if winreg.QueryValueEx(key, name)[0]:
                        return True
                except FileNotFoundError:
                    continue
    except OSError:
        pass
    return False


def launchable(item, registered_ids):
    path = item['path']
    if DEPENDENCY_NAME.match(item['name'].strip()) or is_uninstall_entry(item):
        return False
    if path.casefold().startswith(APPS_FOLDER.casefold()):
        return path[len(APPS_FOLDER):].casefold() in registered_ids
    if path.casefold() == 'ms-settings:':
        return not item.get('arguments') and registered_shell_command(r'ms-settings\shell\open\command')
    binary = PureWindowsPath(path)
    suffix = binary.suffix.casefold()
    if (not os.path.isabs(path) or suffix not in APPLICATION_EXTENSIONS or not os.path.isfile(path)
            or binary.name.casefold() in SYSTEM_HOSTS or INSTALLER_NAME.match(binary.stem)):
        return False
    if suffix in ELEVATED_EXTENSIONS and not executable(path):
        return False
    if suffix == '.msc' and not os.path.isfile(os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'System32', 'mmc.exe')):
        return False
    arguments = argument_targets(item)
    # Settings is opened through its registered protocol or packaged app. Shell
    # hosts with arguments can represent documents, folders or individual applets.
    if binary.name.casefold() in ('systemsettings.exe', 'explorer.exe', 'control.exe'):
        host = launch_identity(path)
        if host == ('windows', 'settings') or (arguments and host in (('windows', 'explorer'), ('windows', 'control'))):
            return False
    if arguments and binary.name.casefold() in WRAPPERS:
        return False
    for argument in arguments:
        if argument.startswith(('-', '/')) and not argument.startswith('//'):
            continue
        argument = os.path.expandvars(argument)
        if is_reference(argument) or (os.path.isabs(argument) and
                (PureWindowsPath(argument).suffix.casefold() != '.msc' or not os.path.isfile(argument))):
            # A browser or file viewer shortcut can point to content instead of an application.
            return False
    return True


def app_keys(item):
    path = item['path']
    identity = launch_identity(item)
    keys = {identity}
    app_id = item.get('app_user_model_id')
    if path.casefold().startswith(APPS_FOLDER.casefold()):
        app_id = path[len(APPS_FOLDER):]
    elif identity[0] == 'target':
        # Browser-installed apps and MMC consoles share a host executable.
        # Their app argument identifies the published application.
        entry = next((arg.casefold() for arg in argument_targets(item)
                      if arg.casefold().startswith('--app-id=') or arg.casefold().endswith('.msc')), '')
        keys.add(('binary', path_key(path), entry))
    if app_id:
        keys.add(('appid', app_id.casefold()))
    return keys


def name_key(name):
    return ' '.join(unicodedata.normalize('NFKC', name).casefold().split())


def assemble(shortcuts, shell, installs, cancelled, programs=()):
    packages = package_rows(shell)
    by_name, by_binary, by_directory = {}, {}, {}
    for install in sorted(installs, key=lambda row: row[1], reverse=True):
        name, _, binary, directory = install
        by_name.setdefault(name_key(name), install)
        if directory:
            by_directory.setdefault(path_token(directory), install)
        if binary:
            by_binary.setdefault(path_token(binary), install)

    # The uninstall registry describes products and their icons. It supplies
    # metadata to launch entries even when a product itself has no UI.
    known_ids, start_apps = set(), []
    for row in shell.get('apps', []):
        name, app_id = row.get('Name'), row.get('AppID')
        if not name or not app_id:
            continue
        if PACKAGE_ID.fullmatch(app_id):
            family = app_id.split('!', 1)[0].casefold()
            if not packages or family in packages:
                known_ids.add(app_id.casefold())
                start_apps.append({'name': name, 'path': APPS_FOLDER + app_id})
        elif os.path.isabs(app_id):
            start_apps.append({'name': name, 'path': app_id})

    system_apps = common_windows_tools(applications_only=True)
    system_entries = {launch_identity(row): row for row in system_apps}
    candidates = []
    for source, rows in enumerate((shortcuts, start_apps, programs, system_apps)):
        for row in rows:
            if cancelled():
                return []
            item = map_entry(row)
            if not item:
                continue
            path = item['path']
            if source == 2 and path_token(path) in by_binary:
                item['name'] = by_binary[path_token(path)][0]
            if not launchable(item, known_ids):
                continue
            decorated = decorate(item, packages, by_name, by_binary, by_directory)
            identity = decorated['_identity']
            if identity[0] == 'windows':
                system_entry = system_entries.get(identity, item)
                name = system_entry['name']
                launcher = system_entry['path']
                command = '' if is_reference(launcher) else PureWindowsPath(launcher).name
                aliases = SYSTEM_SEARCH_NAMES.get(identity[1], '')
                decorated['_search'] = search_form(' '.join((name, decorated['name'], aliases, command)))
                decorated['name'] = name
            label = name_key(decorated['name'])
            standard = label in by_name or source == 1
            system_launcher = identity in system_entries and (source == 3 or path.casefold().startswith(APPS_FOLDER.casefold()))
            preferred = (not system_launcher, not standard, len(label), -decorated['_installed'], source, label, path.casefold())
            candidates.append((preferred, decorated))

    result, seen = [], set()
    for _, item in sorted(candidates, key=lambda pair: pair[0]):
        keys = app_keys(item) | {('title', name_key(item['name']))}
        if seen.isdisjoint(keys):
            result.append(item)
        seen.update(keys)
    return result


def decorate(item, packages, by_name, by_binary, by_directory):
    path = item['path']
    item = dict(item, _identity=launch_identity(item), _search=search_form(item['name']), _installed=0, _directory='')
    local = not is_reference(path)
    if path.casefold().startswith(APPS_FOLDER.casefold()):
        family = path[len(APPS_FOLDER):].split('!', 1)[0].casefold()
        package = packages.get(family, {})
        item['_installed'] = install_date(package.get('installed'))
        item['_directory'] = package.get('directory') or ''
    elif path.casefold() == 'ms-settings:':
        icon = item.get('icon', '')
        if os.path.isfile(icon):
            item['_directory'] = str(PureWindowsPath(icon).parent)
    elif local:
        parent = PureWindowsPath(path).parent
        item['_directory'] = str(parent)
        if item['_identity'][0] != 'windows':
            record = (by_binary.get(path_token(path)) or
                      next((by_directory[path_token(str(folder))] for folder in PureWindowsPath(path).parents
                            if path_token(str(folder)) in by_directory), None) or
                      by_name.get(name_key(item['name'])))
            if record:
                item['_installed'] = record[1]
                item['_directory'] = record[3] or str(parent)
    suffix = PureWindowsPath(path).suffix.casefold()
    item['_elevated'] = local and (suffix in ELEVATED_EXTENSIONS or
                                   (suffix == '.msc' and registered_shell_command(r'MSCFile\shell\runas\command')))
    if not os.path.isdir(item['_directory']):
        item['_directory'] = str(PureWindowsPath(path).parent) if local else ''
    return item


def discover(cancelled):
    shortcuts = discover_apps(include_store=False, cancelled=cancelled, all_windows=True, deduplicate=False)
    if cancelled():
        return []
    try:
        shell = json.loads(store_apps_output(SHELL_CATALOG, cancelled).decode('utf-8-sig'))
    except (OSError, subprocess.SubprocessError, ValueError):
        shell = {}
    if not isinstance(shell, dict):
        shell = {}
    installs = registered_installs(cancelled)
    programs = registered_programs(cancelled)
    return assemble(shortcuts, shell, installs, cancelled, programs)
