"""Local district correction for an inaccurate Windows weather fix."""
import json
from pathlib import Path

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QVBoxLayout

from background_worker import BackgroundWorker
from config_store import _atomic
from ui_style import button, SettingsHeader
from weather_location import coordinates
from resource_weather import clean_cities, fetch_json, WEATHER_ERRORS


_FILE = 'weather-correction.json'
_AREAS = 'https://geo.datav.aliyun.com/areas_v3/bound/all.json'


def load_correction(directory):
    try:
        with (Path(directory) / _FILE).open('rb') as source:
            record = json.loads(source.read(1025))
        if (coordinates(record) is not None and
                clean_cities([record.get('source'), record.get('name')])):
            return record
    except (OSError, ValueError, RecursionError):
        pass
    return None


def save_correction(directory, record):
    path = Path(directory) / _FILE
    if record is None:
        path.unlink(missing_ok=True)
    else:
        _atomic(path, json.dumps(record, ensure_ascii=False).encode('utf-8'))


def corrected(fix, record):
    if record and fix and fix[0] == record['source']:
        return record['name'], coordinates(record)
    return fix


def districts(rows):
    """Build unambiguous choices, including municipalities without a city tier."""
    if not isinstance(rows, list):
        return
    areas = {row['adcode']: row for row in rows if isinstance(row, dict)
             and type(row.get('adcode')) is int and clean_cities([row.get('name')])}
    for row in areas.values():
        if row.get('level') not in ('province', 'city', 'district'):
            continue
        coords = coordinates(dict(latitude=row.get('lat'), longitude=row.get('lng')))
        if not coords or not (3 <= coords[0] <= 55 and 73 <= coords[1] <= 136):
            continue
        chain = [row['name']]
        for _ in range(2):
            row = areas.get(row.get('parent'))
            if not row or row.get('level') not in ('city', 'province'):
                break
            if row['name'] not in chain:
                chain.insert(0, row['name'])
        name = ' · '.join(chain[-2:])
        if clean_cities([name]):
            yield ' · '.join(chain), name, coords


class AreaJob(BackgroundWorker):
    ready = pyqtSignal(object)

    def run(self):
        try:
            # Only request the common directory. Search terms stay on this PC.
            choices = tuple(districts(fetch_json(_AREAS, limit=1024*1024)))
        except WEATHER_ERRORS:
            choices = ()
        if not self.isInterruptionRequested():
            self.ready.emit(choices)


class CorrectionDialog(QDialog):
    def __init__(self, parent, extras):
        super().__init__(parent, Qt.Window | Qt.FramelessWindowHint | Qt.BypassGraphicsProxyWidget)
        self.setWindowTitle('校正天气位置')
        self.resize(400, 420)
        self.extras = extras
        self.source = extras.system_location
        self.items = ()
        self.job = None
        layout = QVBoxLayout(self)
        layout.addWidget(SettingsHeader(self, self.windowTitle()))
        status = '系统定位为 ' + self.source
        if extras.correction:
            status += '\n已校正 ' + extras.correction['source'] + ' → ' + extras.correction['name']
        info = QLabel(status)
        info.setTextFormat(Qt.PlainText)
        info.setWordWrap(True)
        layout.addWidget(info)
        hint = QLabel('仅在系统返回同一地点时使用校正位置。切换到其他地区后，天气继续跟随自动定位。')
        hint.setObjectName('Subtle')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.query = QLineEdit()
        self.query.setPlaceholderText('搜索省、市或区县')
        self.query.setMaxLength(40)
        layout.addWidget(self.query)
        self.list = QListWidget()
        self.list.setAccessibleName('校正位置')
        layout.addWidget(self.list, 1)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        reset = button('清除校正', lambda: self.commit(None))
        reset.setVisible(bool(extras.correction))
        actions.addWidget(reset)
        actions.addStretch()
        self.retry = button('重试', self.load)
        actions.addWidget(self.retry)
        actions.addWidget(button('取消', self.reject))
        self.save = button('保存', self.select, 'primary')
        actions.addWidget(self.save)
        self.save.setEnabled(False)
        self.list.currentRowChanged.connect(lambda index: self.save.setEnabled(index >= 0))
        self.list.itemDoubleClicked.connect(self.select)
        self.query.textChanged.connect(self.filter)
        self.query.returnPressed.connect(self.select)
        self.finished.connect(self.stop)
        self.load()

    def load(self):
        self.retry.hide()
        self.message.setText('正在载入全国行政区划…')
        self.job = AreaJob()
        self.job.ready.connect(self.receive, Qt.QueuedConnection)
        self.job.start()

    def stop(self):
        if self.job:
            self.job.requestInterruption()
            self.job.deleteLater()
            self.job = None

    def receive(self, choices):
        if self.sender() is not self.job:
            return
        self.stop()
        self.items = choices
        self.filter()

    def filter(self):
        if self.job:
            return
        self.list.clear()
        if not self.items:
            self.message.setText('行政区划暂时无法载入，原定位保持不变。')
            self.retry.show()
            return
        terms = self.query.text().replace('·', ' ').split()
        self.matches = [row for row in self.items if all(term in row[0] for term in terms)]
        self.list.addItems([row[0] for row in self.matches[:100]])
        if len(self.matches) == 1:
            self.list.setCurrentRow(0)
        self.message.setText('显示前 100 项，请输入地名缩小范围。' if len(self.matches)>100 else
                             '天气和预警将使用所选地区的中心位置。' if self.matches else '未找到匹配的地区。')

    def select(self):
        index = self.list.currentRow()
        if index >= 0:
            _, name, (lat, lon) = self.matches[index]
            self.commit(dict(source=self.source, name=name, latitude=lat, longitude=lon))

    def commit(self, record):
        if self.extras.closed or self.extras.system_location != self.source:
            self.message.setText('系统位置已变化，请重新打开校正窗口。')
            return
        try:
            self.extras.set_correction(record)
        except OSError:
            self.message.setText('保存失败，请检查数据目录的写入权限。')
            return
        self.accept()
