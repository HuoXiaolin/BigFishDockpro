"""Download verified release assets and hand off after the Dock can exit cleanly."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.request import HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request

from app_version import VERSION
from update_sources import checksums, https_link


class SecureRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not https_link(newurl):
            raise ValueError('更新请求被重定向到非 HTTPS 地址。')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def update_opener(use_proxy):
    import urllib.request
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    handlers = [HTTPSHandler(context=context), SecureRedirect()]
    if not use_proxy:
        handlers.append(ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def request(url, accept='application/octet-stream'):
    if not https_link(url):
        raise ValueError('更新地址必须使用 HTTPS。')
    return Request(url, headers={'User-Agent':'BigFishDockpro/'+VERSION, 'Accept':accept})


def fetch_checksums(opener, url):
    with opener.open(request(url, 'text/plain'), timeout=12) as response:
        data = response.read(64*1024+1)
        if not https_link(response.geturl()) or len(data)>64*1024:
            raise ValueError('发布校验清单无效。')
    return checksums(data)


def file_hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def write_json(path, payload):
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.tmp', delete=False) as temp:
        tmp = Path(temp.name)
    try:
        tmp.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf-8')
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path):
    try:
        data=json.loads(path.read_text(encoding='utf-8-sig'))
        return data if isinstance(data,dict) else {}
    except (OSError, ValueError):
        return {}


def owned_package(directory, record):
    name=record.get('file')
    if not isinstance(name,str) or Path(name).name!=name or ':' in name:
        return None
    path=directory/name
    if path.suffix.lower()!='.exe' or path.is_symlink() or not path.is_file():return None
    return path if file_hash(path)==record.get('sha256') else None


def download_package(root, release, kind, proxy, cancelled, progress):
    asset=release['packages'][kind]
    opener=update_opener(proxy)
    digest=asset['sha256']
    if not digest and release.get('checksum_url'):
        digest=fetch_checksums(opener, release['checksum_url']).get(asset['name'],'')
    if not digest:
        raise ValueError('发布方尚未提供此文件的 SHA-256，无法校验下载。')
    directory=root/'downloads'
    directory.mkdir(parents=True,exist_ok=True)
    receipt=root/(kind+'.json')
    previous=read_json(receipt)
    old=owned_package(directory,previous)
    if old and previous['sha256']==digest:
        return dict(path=str(old),sha256=digest,kind=kind,version=release['version'])
    if cancelled.is_set():raise InterruptedError('下载已取消。')
    actual=hashlib.sha256()
    limit=1024**3
    stage=None
    try:
        with opener.open(request(asset['url']), timeout=25) as response:
            if not https_link(response.geturl()):raise ValueError('下载连接必须使用 HTTPS。')
            length=int(response.headers.get('Content-Length') or 0)
            expected=asset['size'] or length
            if max(expected,length)>limit or (expected and length and expected!=length):
                raise ValueError('更新文件大小与发布记录不符。')
            with tempfile.NamedTemporaryFile(dir=directory,suffix='.part',delete=False) as stream:
                stage=Path(stream.name)
                received=0
                next_report=0.
                while True:
                    if cancelled.is_set():raise InterruptedError('下载已取消。')
                    chunk=response.read(256*1024)
                    if not chunk:break
                    received+=len(chunk)
                    if received>(expected or limit):raise ValueError('下载超过发布文件的大小。')
                    stream.write(chunk)
                    actual.update(chunk)
                    if time.monotonic()>=next_report:
                        progress(received,expected)
                        next_report=time.monotonic()+.20
        if not received or (expected and received!=expected) or actual.hexdigest()!=digest:
            raise ValueError('下载文件不完整或 SHA-256 校验失败。')
        if cancelled.is_set():raise InterruptedError('下载已取消。')
        name=Path(asset['name'])
        destination=directory/name
        counter=1
        while True:
            try:
                # Windows rename never replaces an existing file.
                stage.rename(destination)
                break
            except FileExistsError:
                counter+=1
                destination=directory/(name.stem+' ('+str(counter)+')'+name.suffix)
        try:
            write_json(receipt,dict(file=destination.name,sha256=digest,version=release['version']))
        except OSError:
            destination.unlink(missing_ok=True)
            raise
        if old and old!=destination:
            try:old.unlink(missing_ok=True)
            except OSError:pass
        return dict(path=str(destination),sha256=digest,kind=kind,version=release['version'])
    finally:
        if stage:stage.unlink(missing_ok=True)


def running_kind():
    if not getattr(sys,'frozen',False):return 'source'
    bundle=Path(sys._MEIPASS)
    if bundle==Path(sys.executable).parent/'_internal':return 'installer'
    return 'portable_dotnet' if (bundle/'dotnet'/'dotnet.exe').is_file() else 'portable'


def install_directory():
    import winreg
    subkey=r'Software\Microsoft\Windows\CurrentVersion\Uninstall\{EA308E7C-37E0-4CC4-858F-04342D329791}_is1'
    for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive,subkey,0,winreg.KEY_READ|view) as key:
                    value=Path(winreg.QueryValueEx(key,'InstallLocation')[0])
                    if value.is_absolute() and value.is_dir():return value
            except OSError:pass
    return Path(os.environ['LOCALAPPDATA'])/'Programs'/'BigFishDockpro'


def handoff(root, package, target, keep_backup):
    target=Path(target).resolve()
    current=Path(sys.executable).resolve() if running_kind()!='source' else None
    if not current==target and target.exists() and package['kind']!='installer':
        raise ValueError('请选择空的便携版目标位置，或从已有便携版运行原位更新。')
    if package['kind']!='installer' and (target.parent/'_internal'/'version.json').is_file():
        raise ValueError('这个目录属于安装版，请为便携版选择其他位置。')
    if target.is_relative_to(root.resolve()):raise ValueError('更新缓存不能用作程序目录。')
    package_path=Path(package['path']).resolve()
    if package_path.parent!=(root/'downloads').resolve() or not package_path.is_file():
        raise ValueError('已下载的更新包不存在，请重新下载。')
    helper=(Path(sys._MEIPASS)/'update' if getattr(sys,'frozen',False)
            else Path(__file__).resolve().parents[1]/'tools')/'apply_update.ps1'
    job_dir=Path(tempfile.mkdtemp(prefix='apply-',dir=root))
    job_file=job_dir/'job.json'
    script=job_dir/helper.name
    try:
        shutil.copyfile(helper,script)
        launcher_pid=os.getppid() if running_kind().startswith('portable') else 0
        write_json(job_file,dict(package, target=str(target), previous=str(current or ''),
                                 pid=os.getpid(), launcherPid=launcher_pid, backup=bool(keep_backup)))
        executable=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        subprocess.Popen([str(executable),'-NoProfile','-NonInteractive','-ExecutionPolicy','RemoteSigned',
                          '-File',str(script),str(job_file)],cwd=str(job_dir.parent),
                         creationflags=subprocess.CREATE_NO_WINDOW,close_fds=True,
                         env=dict(os.environ,PYINSTALLER_RESET_ENVIRONMENT='1'))
    except Exception:
        job_file.unlink(missing_ok=True)
        script.unlink(missing_ok=True)
        job_dir.rmdir()
        raise
