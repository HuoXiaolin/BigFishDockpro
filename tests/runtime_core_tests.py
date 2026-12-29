"""Non-interactive verification of the settings writer and the native raster path."""
import json
from pathlib import Path
import sys
import tempfile
from threading import Event, Thread
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'app'), str(ROOT / 'tests')]


def writes():
    from config_store import ConfigStore
    import config_store
    from reliability_state_tests import check_config_store
    check_config_store()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/'config.json'
        store = ConfigStore(path, lambda message: None)
        plain = dict(entries=[dict(v=0)])
        assert store.save(plain)
        writer = store.writer
        writer.delay = .035
        writer.max_delay = .25
        entered, permit = Event(), Event()
        real = config_store._atomic
        def disk(target, payload):
            if target == path and not entered.is_set():
                entered.set()
                if not permit.wait(4):
                    raise OSError('timeout')
            real(target, payload)
        def read():
            return json.loads(path.read_text('utf8'))
        with patch('config_store._atomic', disk):
            assert store.save(plain, background=True)
            for i in range(1, 12):
                plain['entries'][0]['v'] = i
                assert store.save(plain, background=True)
            assert entered.wait(1.5)
            for i in range(12, 40):
                plain['entries'][0]['v'] = i
                assert store.save(plain, background=True)
            plain['entries'][0]['v'] = 42
            assert read()['entries'][0]['v'] == 0
            permit.set()
            assert writer.sync()
            assert read()['entries'][0]['v'] == 39
        assert writer.coalesced >= 37
        assert store.save(dict(x=11), background=True)
        assert store.save(dict(x=22)) and read()==dict(x=22)
        assert store.save(dict(x=33),background=True)
        assert not store.save(dict(x=float('nan')))
        assert writer.sync() and read()==dict(x=33)
        # Serial saves wait behind an already-writing snapshot, but cannot be
        # overwritten by that older generation when the disk becomes writable.
        entered.clear()
        permit.clear()
        with patch('config_store._atomic', disk):
            assert store.save(dict(x=44), background=True)
            assert entered.wait(2)
            saved=[]
            caller = Thread(target=lambda:saved.append(store.save(dict(x=55))))
            caller.start()
            permit.set()
            caller.join(3)
            assert saved==[True] and read()==dict(x=55)
        failed=Event()
        writer.notify = lambda generation: failed.set()
        with patch('config_store._atomic', side_effect=OSError('read only')):
            assert store.save(dict(x=66), background=True) and failed.wait(2)
            assert writer.failed and read()==dict(x=55)
            assert store.backup.read_bytes()==path.read_bytes()
        assert store.save(dict(x=77),background=True)
        assert writer.stop() and read()==dict(x=77)
        if writer.thread:
            writer.thread.join(1)
        assert not writer.thread and not writer.failed and path.read_bytes()==store.backup.read_bytes()
        path.write_bytes(b'bad')
        store.backup.unlink()
        store.load({})
        assert store.blocked and not store.save({},background=True)
        assert path.read_bytes()==b'bad'
        assert not list(path.parent.glob('*.tmp'))
        return writer.coalesced


def outline():
    from PyQt5.QtCore import QRectF, Qt
    from PyQt5.QtGui import QPainter, QImage
    import dock_contour as c
    fn = c.outline_kernel()
    assert fn is not None
    def pixels(path):
        img = QImage(730,170,QImage.Format_ARGB32_Premultiplied)
        img.fill(0)
        p = QPainter(img)
        p.setRenderHint(p.Antialiasing)
        p.fillPath(path, Qt.white)
        p.end()
        return img
    n=0
    for size in (18,32,42,80,120):
        for ratio in (1.,1.25,1.5,2.):
            for down in (True,False):
                for exp in (2.1,4.,5.5):
                    for fraction in (.02,.22,.5,.93):
                        rect=QRectF(.25,42.25,219*ratio,30*ratio)
                        args=(rect, 14*ratio, rect.width()*fraction, float(size), 13., down, exp)
                        old,new=c._path(*args), c._native_path(fn,*args)
                        assert new is not None and pixels(old)==pixels(new),args
                        n+=1
    args = (QRectF(0,0,450,65), 16.,118.,64.,13.,False,4.)
    with patch.object(c,'outline_kernel',return_value=None):
        assert c.segment_path(*args[:4],42,*args[4:])==c._path(*args)
    def score(method):
        samples=[]
        for _ in range(5):
            start=perf_counter()
            for i in range(600):
                method(*args)
            samples.append((perf_counter()-start)*1e6/600)
        return round(sorted(samples)[2],2)
    return dict(masks=n,python_us=score(c._path),native_us=score(lambda *args:c._native_path(fn,*args)))


if __name__ == '__main__':
    start=perf_counter()
    results=dict(coalesced=writes(),outline=outline(),passed=True,elapsed_seconds=round(perf_counter()-start,2))
    print(json.dumps(results))
