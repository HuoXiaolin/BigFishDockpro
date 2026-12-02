"""Opt-in, asynchronous update checks against this project's own manifest."""
import json
import re
import threading
from pathlib import Path
from urllib.parse import unquote, urlparse
from PyQt5.QtCore import QObject, pyqtSignal, pyqtSlot, QTimer
from app_version import VERSION, PROJECT_ID
from update_sources import (DEFAULT_SOURCE, PACKAGES, PACKAGE_LABELS, REPOSITORY, https_link,
                            release_package, resolve_source, parse_github_release)
from update_packages import download_package, fetch_checksums, handoff, read_json, request, running_kind, update_opener


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d+\.\d+\.\d+', value):
        raise ValueError('版本清单中的版本必须是三段数字。')
    return tuple(map(int, value.split('.')))


def parse_manifest(payload, current=VERSION):
    if not isinstance(payload, dict) or payload.get('product_id') != PROJECT_ID:
        raise ValueError('版本清单不属于 BigFishDockpro，已拒绝使用。')
    version = payload.get('version')
    newer = version_tuple(version) > version_tuple(current)
    release_url = payload.get('release_url') or payload.get('download_url') or ''
    if release_url and not https_link(release_url):
        raise ValueError('更新链接必须使用 HTTPS。')
    raw=payload.get('packages',{})
    if not isinstance(raw,dict):raise ValueError('版本清单中的更新包格式无效。')
    packages={}
    for kind in PACKAGES:
        if kind in raw:
            item=raw[kind]
            if not isinstance(item,dict):raise ValueError('版本清单中的更新包格式无效。')
            packages[kind]=release_package(kind,item.get('url'),item.get('sha256'),item.get('size'))
    download=payload.get('download_url') or release_url
    if download:
        for kind,name in PACKAGES.items():
            if kind not in packages and unquote(urlparse(download).path).split('/')[-1]==name:
                packages[kind]=release_package(kind,download,payload.get('sha256'),payload.get('size'))
    checksum_url=payload.get('checksum_url') or ''
    if checksum_url and not https_link(checksum_url):raise ValueError('校验清单必须使用 HTTPS 地址。')
    return {'newer': newer, 'version': version, 'release_url': release_url,
            'packages':packages,'checksum_url':checksum_url,'page_url':payload.get('release_url',''),
            'notes': str(payload.get('release_notes', ''))[:4000]}


def fetch_manifest(url, use_proxy):
    if not https_link(url):
        raise ValueError('更新源必须是本项目的 HTTPS 版本清单地址。')
    url,is_github=resolve_source(url)
    opener=update_opener(use_proxy)
    import urllib.error
    try:response=opener.open(request(url,'application/json'),timeout=12)
    except urllib.error.HTTPError as error:
        if not is_github:raise
        if error.code in (403, 429):
            error.close()
            try:
                page_request = request(DEFAULT_SOURCE,'text/html')
                with opener.open(page_request, timeout=12) as page:
                    release_url = page.geturl()
                prefix = REPOSITORY + '/releases/tag/'
                if not release_url.startswith(prefix):
                    raise ValueError('发布页未返回正式版本。')
                tag = unquote(urlparse(release_url).path[len(urlparse(prefix).path):])
                version = tag[1:] if tag.startswith(('v', 'V')) else tag
                newer=version_tuple(version) > version_tuple(VERSION)
                base=REPOSITORY+'/releases/download/'+tag+'/'
                packages={}
                if newer:
                    try:hashes=fetch_checksums(opener,base+'SHA256SUMS.txt')
                    except (OSError,ValueError):hashes={}
                    packages={kind:release_package(kind,base+name,hashes[name])
                              for kind,name in PACKAGES.items() if name in hashes}
                return {'newer': newer, 'packages':packages,
                        'version': version, 'release_url': release_url,'page_url':release_url,
                        'notes': '', 'release_page_fallback': True}
            except (OSError, ValueError):
                raise ValueError('GitHub API 访问受限，请稍后重试，或直接打开安装包发布页。') from error
        if error.code==404:raise ValueError('本仓库暂未提供可读取的正式 Release，请确认已公开发布。') from error
        raise
    with response:
        if urlparse(response.geturl()).scheme != 'https':
            raise ValueError('更新源重定向到了非 HTTPS 地址。')
        content = response.read(512*1024+1)
        if len(content) > 512*1024:
            raise ValueError('版本清单超过大小限制。')
    payload=json.loads(content.decode('utf-8-sig'))
    return parse_github_release(payload,VERSION,version_tuple) if is_github else parse_manifest(payload)


class UpdateWorker(QObject):
    ready = pyqtSignal(object)
    failed = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(self, source, proxy, fetcher=fetch_manifest):
        super().__init__()
        self.source, self.proxy, self.fetcher = source, proxy, fetcher
        self.cancelled = threading.Event()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def isRunning(self):
        return bool(self.thread and self.thread.is_alive())

    def wait(self, milliseconds):
        if self.thread:
            self.thread.join(milliseconds/1000)

    def run(self):
        try:
            result = self.fetcher(self.source, self.proxy)
            if not self.cancelled.is_set():
                self.ready.emit(result)
        except Exception as error:
            if not self.cancelled.is_set():
                self.failed.emit(str(error))
        finally:
            try:self.finished.emit()
            except RuntimeError:pass


class DownloadWorker(UpdateWorker):
    progress=pyqtSignal(int,int)

    def __init__(self, root, release, kind, proxy):
        super().__init__(None,proxy)
        self.fetcher=lambda *_: download_package(root,release,kind,proxy,self.cancelled,self.progress.emit)


class UpdateService(QObject):
    changed = pyqtSignal(str)

    def __init__(self, runtime):
        super().__init__()
        self.runtime = runtime
        self.worker = None
        self.generation = 0
        self.closed = False
        self.restart_requested = False
        self.root=Path(runtime.api.CONFIG_DIR)/'updates'
        self.local_kind=running_kind()
        self.kind=self.local_kind if self.local_kind in PACKAGES else 'installer'
        self.result=None
        self.package=None
        self.downloader=None
        self.phase='idle'
        self.percent=-1
        last=read_json(self.root/'last-result.json')
        self.message='当前版本 '+VERSION+'，尚未检查更新'
        if last.get('state')=='cleanup':
            self.message='更新已完成，文件清理未完成。'+str(last.get('detail',''))
        elif last.get('state')=='success' and last.get('version')==VERSION:
            self.message='已更新至 '+VERSION
            if last.get('backup'):self.message+='。旧版备份：'+str(last['backup'])
        elif last.get('state') in ('failed','cancelled'):
            status='已取消安装' if last['state']=='cancelled' else '上次更新未完成'
            self.message=status+'，更新包保留在 '+str(last.get('package',''))+'。 '+str(last.get('detail',''))
        self.release_url = DEFAULT_SOURCE if resolve_source(runtime.dock.cfg.get('update_source',''))[1] else ''

    def source_key(self):
        cfg = self.runtime.dock.cfg
        return cfg.get('update_source', ''), bool(cfg.get('update_use_proxy', True))

    def settings_changed(self):
        self.generation += 1
        self.restart_requested = False
        if self.worker:
            self.worker.cancelled.set()
        self.cancel_download()
        self.result=self.package=None
        self.phase='idle'
        self.release_url = DEFAULT_SOURCE if resolve_source(self.source_key()[0])[1] else ''
        self.set_message('更新设置已保存，尚未检查')

    def check(self):
        if self.closed or self.downloader or self.phase=='applying':
            return
        if self.worker and self.worker.isRunning():
            if self.worker.request_key != self.source_key() or self.worker.cancelled.is_set():
                self.worker.cancelled.set()
                self.restart_requested = True
                self.set_message('正在结束上次检查，随后检查当前更新源…')
            return
        source, proxy = self.source_key()
        if not source:
            self.set_message('尚未配置更新源；没有发起网络请求。')
            return
        self.generation += 1
        self.result=self.package=None
        self.phase='checking'
        self.set_message('正在检查更新…')
        self.worker = UpdateWorker(source, proxy)
        self.worker.request_key = (source, proxy)
        self.worker.generation = self.generation
        self.worker.ready.connect(self.completed)
        self.worker.failed.connect(self.failed)
        self.worker.finished.connect(self.worker_finished)
        self.worker.start()

    def current_result(self):
        worker = self.sender()
        return (not self.closed and worker is self.worker and
                worker is not None and worker.generation == self.generation and
                worker.request_key == self.source_key() and not worker.cancelled.is_set())

    @pyqtSlot()
    def worker_finished(self):
        if self.sender() is not self.worker:
            return
        self.worker = None
        if self.restart_requested and not self.closed:
            self.restart_requested = False
            QTimer.singleShot(0, self.check)

    def set_message(self, message):
        self.message = message
        self.changed.emit(message)

    @pyqtSlot(object)
    def completed(self, result):
        if not self.current_result():
            return
        self.result=result
        self.release_url = result.get('page_url') or result['release_url']
        self.describe_release()
        if result['newer']:
            self.runtime.tray.showMessage('大肥鱼Dock 更新','发现 '+result['version']+'，可在「更新设置」下载更新。', self.runtime.tray.icon(), 5000)

    def describe_release(self):
        result=self.result
        self.phase='available' if result and result['newer'] else 'idle'
        if not result:return
        if not result['newer']:
            self.set_message('当前已是最新版本（'+VERSION+'）')
        elif self.kind not in result.get('packages',{}):
            self.set_message('发现新版本 '+result['version']+'，此更新源尚未提供'+PACKAGE_LABELS[self.kind]+'附件。')
        else:
            self.set_message('可更新至 '+result['version']+' · '+PACKAGE_LABELS[self.kind])

    def select_kind(self, kind):
        if kind not in PACKAGES or self.downloader or self.phase=='applying' or kind==self.kind:return
        self.kind=kind
        self.package=None
        if self.result:self.describe_release()

    def start_download(self):
        if (self.closed or self.downloader or self.phase!='available' or not self.result or
                self.kind not in self.result.get('packages',{})):return
        self.downloader=DownloadWorker(self.root,self.result,self.kind,self.source_key()[1])
        self.downloader.generation=self.generation
        self.downloader.ready.connect(self.downloaded)
        self.downloader.failed.connect(self.download_failed)
        self.downloader.progress.connect(self.download_progress)
        self.downloader.finished.connect(self.download_finished)
        self.phase='downloading'
        self.percent=-1
        self.set_message('正在下载'+PACKAGE_LABELS[self.kind]+'…')
        self.downloader.start()

    def cancel_download(self):
        if self.downloader:
            self.downloader.cancelled.set()
            self.phase='cancelling'
            self.set_message('正在取消下载…')

    def active_download(self):
        worker=self.sender()
        return (not self.closed and worker is self.downloader and worker.generation==self.generation
                and not worker.cancelled.is_set())

    @pyqtSlot(int,int)
    def download_progress(self, received, total):
        if self.active_download():
            self.percent=min(99,received*100//total) if total else -1
            self.set_message(f'正在下载{PACKAGE_LABELS[self.kind]} · {received/2**20:.1f} MB')

    @pyqtSlot(object)
    def downloaded(self, package):
        if self.active_download():
            self.package=package
            self.phase='ready'
            self.set_message(package['version']+' '+PACKAGE_LABELS[self.kind]+'已下载，SHA-256 校验通过。')

    @pyqtSlot(str)
    def download_failed(self, error):
        if self.active_download():
            self.phase='available'
            self.set_message('下载失败，可重试。'+error[:180])

    @pyqtSlot()
    def download_finished(self):
        if self.sender() is not self.downloader:return
        self.downloader=None
        if self.phase=='cancelling':
            self.phase='available' if self.result else 'idle'
            self.set_message('已取消下载。')
        else:self.changed.emit(self.message)

    def apply(self, target, keep_backup=False):
        if self.closed or self.phase!='ready' or not self.package:return
        try:
            self.phase='applying'
            self.set_message('正在准备重启更新…')
            if self.runtime.request_exit(before_quit=lambda:handoff(self.root,self.package,target,keep_backup)):
                return
            message='尚未退出，可稍后继续更新。'
        except (OSError,ValueError) as exc:
            message='无法开始更新：'+str(exc)
        self.phase='ready'
        self.set_message(message)

    @pyqtSlot(str)
    def failed(self, error):
        if not self.current_result():
            return
        self.phase='idle'
        self.release_url = DEFAULT_SOURCE if resolve_source(self.runtime.dock.cfg.get('update_source',''))[1] else ''
        self.runtime.api.log('检查更新失败: ' + error)
        self.set_message('检查失败：'+error[:160])

    def close(self,wait_ms=500):
        self.closed = True
        self.generation += 1
        self.restart_requested = False
        if self.downloader:
            self.downloader.cancelled.set()
            if wait_ms:self.downloader.wait(wait_ms)
        if self.worker:
            self.worker.cancelled.set()
            if wait_ms:self.worker.wait(wait_ms)
