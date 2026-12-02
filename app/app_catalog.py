"""Application discovery and batch pinning, independent of the GUI."""
import json
import os
import subprocess
import re
from functools import lru_cache
from pathlib import Path

EXTENSIONS = {'.lnk', '.url', '.exe', '.appref-ms', '.bat', '.cmd', '.msc', '.ps1'}

SHELL_TOOLS = [
    ('recycle', '回收站', 'shell:::{645ff040-5081-101b-9f08-00aa002f954e}'),
    ('computer', '此电脑', 'shell:::{20d04fe0-3aea-1069-a2d8-08002b30309d}'),
    ('control', '控制面板', 'shell:::{26ee0668-a00a-44d7-9371-beb064c98683}'),
    ('network','网络','shell:::{f02c1a0d-be21-4350-88b0-7367fc96ef3c}'),
    ('profile','用户文件夹','shell:::{59031a47-3f72-44a7-89c5-5595fe6b30ee}'),
    ('desktop','桌面','shell:Desktop'),
    ('downloads','下载','shell:Downloads'),
    ('documents','文档','shell:Personal'),
    ('pictures','图片','shell:My Pictures'),
    ('music','音乐','shell:My Music'),
    ('videos','视频','shell:My Video'),
]
TOOL_FILES = [('explorer','文件管理','explorer.exe'), ('hyperv','Hyper-V 管理器',r'System32\virtmgmt.msc'),
              ('taskmgr','任务管理器',r'System32\Taskmgr.exe'), ('calculator','计算器',r'System32\calc.exe'),
              ('notepad','记事本',r'System32\notepad.exe'), ('paint','画图',r'System32\mspaint.exe'),
              ('cmd','命令提示符',r'System32\cmd.exe'), ('powershell','PowerShell',r'System32\WindowsPowerShell\v1.0\powershell.exe')]
QUICK_SYSTEM_FILES = [
    ('control', '控制面板', r'System32\control.exe'), ('devmgmt', '设备管理器', r'System32\devmgmt.msc'),
    ('compmgmt', '计算机管理', r'System32\compmgmt.msc'), ('diskmgmt', '磁盘管理', r'System32\diskmgmt.msc'),
    ('resmon', '资源监视器', r'System32\resmon.exe'), ('msinfo', '系统信息', r'System32\msinfo32.exe'),
    ('snipping', '截图工具', r'System32\SnippingTool.exe'),
]
TOOL_BY_PATH = {os.path.normcase(path): key for key, _, path in TOOL_FILES + QUICK_SYSTEM_FILES}
TOOL_BY_PATH[os.path.normcase(r'ImmersiveControlPanel\SystemSettings.exe')] = 'settings'
TOOL_BY_PATH[os.path.normcase(r'System32\CompMgmtLauncher.exe')] = 'compmgmt'
STORE_TOOLS = {'microsoft.windowscalculator':'calculator', 'microsoft.windowsnotepad':'notepad',
               'microsoft.paint':'paint', 'microsoft.windowsterminal':'terminal',
               'microsoft.windowsstore':'store', 'microsoft.screensketch':'snipping',
               'windows.immersivecontrolpanel':'settings'}


def windows_relative_path(path):
    if not os.path.isabs(path):
        return ''
    windir = os.path.normcase(os.path.abspath(os.environ.get('WINDIR', r'C:\Windows'))) + os.sep
    absolute = os.path.normcase(os.path.abspath(path))
    return absolute[len(windir):] if absolute.startswith(windir) else ''


def windows_tool_id(path):
    lower = path.casefold()
    if lower == 'ms-settings:': return 'settings'
    if lower == 'shell:controlpanelfolder': return 'control'
    for identity, _, value in SHELL_TOOLS:
        if lower == value.casefold(): return identity
    if lower.startswith('shell:appsfolder\\'):
        package = lower.split('\\',1)[1].split('_',1)[0]
        return STORE_TOOLS.get(package)
    parts = Path(lower).parts
    if 'windowsapps' in parts:
        index = parts.index('windowsapps')+1
        if index < len(parts): return STORE_TOOLS.get(parts[index].split('_',1)[0])
    return TOOL_BY_PATH.get(windows_relative_path(path))


def launch_identity(path):
    extra=''
    if isinstance(path,dict):
        extra=str(path.get('arguments') or '').strip();path=path['path']
    try:
        info = os.stat(path)
        stamp = (info.st_mtime_ns, info.st_size)
    except OSError: stamp = None
    return _launch_identity(path, stamp,extra)


@lru_cache(maxsize=1024)
def _launch_identity(path, stamp,extra=''):
    target, arguments, seen = path, extra, set()
    from shortcut_targets import lnk_details
    from shortcut_mapping import is_reference, is_shortcut_file
    for _ in range(8):
        key = path_key(target)
        if key in seen: break
        seen.add(key)
        if not is_shortcut_file(target, '.lnk'): break
        details = lnk_details(target)
        if not details: break
        target, args = details
        arguments = (args+' '+arguments).strip()
    apps_folder = 'shell:::{4234d49b-0245-4df3-b780-3893943456e1}\\'
    if target.casefold().startswith(apps_folder): target = 'shell:AppsFolder\\'+target[len(apps_folder):]
    if not arguments or (target.casefold().endswith('.msc') and arguments.casefold() == '/s'):
        tool = windows_tool_id(target)
        if tool: return ('windows', tool)
    if is_reference(target) and not target.casefold().startswith('shell:'):return ('url',target,arguments)
    relative = windows_relative_path(target) if arguments else ''
    if relative == r'system32\perfmon.exe' and arguments.casefold() == '/res':
        return ('windows', 'resmon')
    if relative in (r'system32\mmc.exe', r'syswow64\mmc.exe'):
        from shell_appid import arguments_list
        documents = [arg for arg in arguments_list(arguments) if arg.casefold() not in ('/s', '/32', '/64')]
        if len(documents) == 1 and documents[0].casefold().endswith('.msc'):
            console = windows_tool_id(os.path.expandvars(documents[0]))
            if console: return ('windows', console)
    if is_shortcut_file(target, '.url'):
        from configparser import ConfigParser, Error
        try:
            parser = ConfigParser(interpolation=None)
            parser.read(target, encoding='utf-8-sig')
            address = parser.get('InternetShortcut','URL',fallback='').strip()
            if address.lower().startswith('file:'):
                from shortcut_targets import shortcut_target
                local = shortcut_target(target)
                if local: return ('target', path_key(local), arguments)
            if address: return ('url', address, arguments)
        except (OSError, UnicodeError, Error): pass
    return ('target', path_key(target), arguments)


def unique_apps(rows):
    """Merge duplicate launch targets for display, retaining their saved paths."""
    result, seen = [], {}
    for row in rows:
        identity = launch_identity(row)
        if identity in seen:
            seen[identity]['_paths'].append(row['path'])
        else:
            item = dict(row, _paths=[row['path']])
            if not item.get('name'):
                item['name'] = entry_name(item['path'])
            seen[identity] = item
            result.append(item)
    return result


def common_windows_tools(*, applications_only=False):
    windir = os.environ.get('WINDIR', r'C:\Windows')
    if applications_only:
        rows = [dict(name='Windows 设置', path='ms-settings:', icon=os.path.join(windir, r'ImmersiveControlPanel\SystemSettings.exe'))]
        files = TOOL_FILES + QUICK_SYSTEM_FILES
    else:
        rows = [dict(name=name, path=path) for _, name, path in SHELL_TOOLS]
        files = TOOL_FILES
    for key, name, relative in files:
        path = os.path.join(windir, relative)
        if os.path.isfile(path):
            name = '文件资源管理器' if applications_only and key == 'explorer' else name
            rows.append(dict(name=name, path=path))
    return [dict(row, column='windows', source='Windows 常用工具') for row in rows]


def path_key(path):
    if path.lower().startswith(('https://', 'http://')): return path.casefold()
    if path.lower().startswith('shell:'):
        return path.casefold()
    return os.path.normcase(os.path.realpath(os.path.abspath(path))).casefold()


def is_file_entry(path):
    """Documents and real directories use the collection card's file artwork."""
    from shortcut_mapping import is_reference
    return bool(path) and not is_reference(path) and (
        Path(path).suffix.casefold() not in EXTENSIONS or os.path.isdir(path))


def entry_name(path):
    target = Path(path)
    name = target.name if is_file_entry(path) else target.stem
    return name or target.anchor or path


def merge_items(existing, candidates):
    """Keep order and resolved launch metadata; never copy a dragged file."""
    result = [dict(item) for item in existing]
    from dock_folders import application_entries
    seen = {launch_identity(i) for i in application_entries(result) if i.get('path')}
    added = duplicates = invalid = 0
    for item in candidates:
        from shortcut_mapping import map_entry,metadata,is_reference
        mapped=map_entry(item)
        if mapped is None:
            invalid+=1;continue
        item=mapped
        path = str(item.get('path', '')).strip()
        store = is_reference(path)
        if not path or (not store and not os.path.exists(path)):
            invalid += 1
            continue
        if launch_identity(item) in seen:
            duplicates += 1
            continue
        seen.add(launch_identity(item))
        result.append({'path': path if store else os.path.abspath(path),
                       'name': item.get('name') or entry_name(path),
                       'group': item.get('group') or ('Windows 工具' if item.get('column') == 'windows' else infer_group(path, item.get('name', ''))),
                       **metadata(item),**({'icon':item['icon']} if item.get('icon') else {})})
        added += 1
    return result, added, duplicates, invalid


def infer_group(path, name=''):
    if os.path.isdir(path):
        return '文件夹'
    text = (name + ' ' + os.path.basename(path)).casefold()
    for group, words in [('开发', ('studio', 'code', 'python', 'git', 'terminal', 'powershell')),
                         ('办公', ('office', 'word', 'excel', 'wps', 'note', '文档')),
                         ('网络', ('chrome', 'edge', 'firefox', 'browser', '微信', 'qq')),
                         ('影音', ('music', 'video', 'vlc', 'player', '音乐')),
                         ('游戏', ('steam', 'epic', 'game', '游戏'))]:
        if any(word in text for word in words):
            return group
    return '未分类'


def discovery_roots():
    roots = []
    for env, suffix in [('APPDATA', r'Microsoft\Windows\Start Menu\Programs'),
                        ('PROGRAMDATA', r'Microsoft\Windows\Start Menu\Programs'),
                        ('USERPROFILE', 'Desktop'), ('PUBLIC', 'Desktop')]:
        if os.environ.get(env):
            roots.append(os.path.join(os.environ[env], suffix))
    # Honor redirected/OneDrive desktops through Windows Known Folders registry.
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as key:
            roots.insert(0, os.path.expandvars(winreg.QueryValueEx(key, 'Desktop')[0]))
    except OSError:
        pass
    return list(dict.fromkeys(roots))


def is_uninstall_entry(row):
    """Filter discovered removal launchers; never remove saved user entries."""
    title = str(row.get('name') or '').strip().casefold()
    if title.startswith(('卸载','反安装','解除安装')) or title.endswith('卸载程序'): return True
    identity = launch_identity(row['path'])
    target = identity[1] if identity[0]=='target' else row['path']
    binary = Path(target).name.casefold()
    # Keep the standalone utility called Uninstall Tool, rather than mistaking it for a removal link.
    if binary not in ('uninstalltool.exe',):
        if re.match(r'^(uninstall(?:er)?|unins[0-9]*)(?:$|[\s_-])',title): return True
    if re.fullmatch(r'(?:uninst(?:all(?:er)?)?|unins[0-9]*|unwise)(?:32|64)?\.exe',binary): return True
    if binary.startswith(('uninstall_','uninstall-')): return True
    args = identity[2] if identity[0]=='target' and len(identity)>2 else ''
    if re.search(r'(?:^|\s)(?:--?|/)uninstall(?:\s|$)',args,re.I): return True
    return binary=='msiexec.exe' and bool(re.search(r'(?:^|\s)/x(?=[{\s]|$)',args,re.I))


def store_apps_output(command,cancelled):
    import time
    from external_launch import clean_environment
    owner=getattr(cancelled,'__self__',None)
    with clean_environment() as env:
        process=subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW,env=env)
    register=getattr(owner,'own_process',None);release=getattr(owner,'release_process',None)
    if register:register(process)
    deadline=time.monotonic()+25
    try:
        while not cancelled():
            remaining=deadline-time.monotonic()
            if remaining<=0:raise subprocess.TimeoutExpired(process.args,25)
            try:
                output,_=process.communicate(timeout=min(.1,remaining))
                if process.returncode:raise subprocess.CalledProcessError(process.returncode,process.args)
                return output
            except subprocess.TimeoutExpired:
                if time.monotonic()>=deadline:raise
        return b'[]'
    finally:
        try:
            if process.poll() is None:
                try:process.kill()
                except OSError:pass
                try:process.communicate(timeout=.2)
                except subprocess.TimeoutExpired:pass
        finally:
            if release:release(process)


def discover_apps(roots=None, include_store=True, cancelled=lambda: False, *, all_windows=False, deduplicate=True):
    apps = {}
    for root in discovery_roots() if roots is None else roots:
        for directory, dirs, files in os.walk(root, followlinks=False):
            if cancelled():
                return []
            dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(directory, d))]
            for name in files:
                if os.path.splitext(name)[1].lower() not in EXTENSIONS:
                    continue
                path = os.path.join(directory, name)
                title = os.path.splitext(name)[0]
                apps.setdefault(path_key(path), {'name': title, 'path': path,
                                'source': '桌面 / 开始菜单'})
    if include_store and not cancelled():
        for tool in common_windows_tools(): apps.setdefault(path_key(tool['path']), tool)
        # Windows supplies launchable AppUserModelIDs, rather than package IDs.
        command = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; @(Get-StartApps | Where-Object {$_.AppID -like '*!*'}) | ConvertTo-Json -Compress"
        try:
            output = store_apps_output(command,cancelled)
            entries = json.loads(output.decode('utf-8-sig'))
            for app in entries if isinstance(entries, list) else [entries]:
                path = 'shell:AppsFolder\\' + app['AppID']
                builtin = app['AppID'].casefold().startswith(('microsoft.', 'windows.', 'microsoftwindows.', 'microsoftcorporationii.'))
                if builtin and not windows_tool_id(path): continue
                apps.setdefault(path_key(path), {'name': app['Name'], 'path': path,
                                'source': 'Windows 应用' if builtin else '商店应用',
                                'column': 'windows' if builtin else 'apps'})
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            pass
    rows = []
    for app in apps.values():
        if cancelled():return []
        identity = launch_identity(app['path'])
        target = identity[1] if identity[0] == 'target' else ''
        system = identity[0] == 'windows' or target.startswith(os.path.normcase(os.environ.get('WINDIR',r'C:\Windows')).casefold()+os.sep)
        parts = Path(target).parts
        if 'windowsapps' in parts:
            index = parts.index('windowsapps')+1
            if index < len(parts) and parts[index].startswith(('microsoft.', 'windows.', 'microsoftwindows.')): system = True
        rows.append(dict(app, column='windows' if system or app.get('column') == 'windows' else 'apps'))
    # Curated Windows tools win over duplicate Start-menu aliases; remaining
    # system components are hidden rather than flooding the ordinary app list.
    tools = {launch_identity(row['path']) for row in common_windows_tools()}
    if not all_windows:
        rows = [row for row in rows if row['column'] != 'windows' or launch_identity(row['path']) in tools or windows_tool_id(row['path'])]
    rows = [row for row in rows if not is_uninstall_entry(row)]
    return sorted(unique_apps(rows) if deduplicate else rows, key=lambda a: (a['name'].casefold(), a['path'].casefold()))


def clear_discovery_cache():
    _launch_identity.cache_clear()
