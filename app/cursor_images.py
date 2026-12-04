"""Decode native CUR planes and authored ANI timing for previews and Dock cursors."""
import struct
from itertools import islice

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QImage


def chunks(data):
    offset = 0
    while offset + 8 <= len(data):
        kind, length = struct.unpack_from('<4sI', data, offset)
        end = offset + 8 + length
        if end > len(data):
            break
        yield kind, data[offset + 8:end]
        offset = end + (length & 1)


def preview_frame(data, frame_index=0):
    if data[:4] == b'RIFF' and data[8:12] == b'ACON':
        for kind, payload in chunks(data[12:]):
            if kind == b'LIST' and payload[:4] == b'fram':
                frames = (frame for tag, frame in chunks(payload[4:]) if tag == b'icon')
                first = next(frames, b'')
                return next(islice(frames, frame_index-1, None), first) if frame_index > 0 else first
        return b''
    return data


def frame_image(data, size):
    """Select the closest plane, scaling its hotspot together with its pixels."""
    if len(data) >= 6 and size > 0:
        reserved, kind, count = struct.unpack_from('<HHH', data)
        end = 6 + 16 * count
        if not reserved and kind in (1, 2) and end <= len(data):
            entries = struct.iter_unpack('<BBBBHHII', data[6:end])
            for w,h,colors,_,hx,hy,length,offset in sorted(entries, key=lambda e: (abs((e[0] or 256)-size), -(e[0] or 256))):
                if offset < end or offset + length > len(data):
                    continue
                payload = data[offset:offset + length]
                if payload.startswith(b'\x89PNG\r\n\x1a\n'):
                    image = QImage.fromData(payload, 'PNG')
                else:
                    # CUR and ICO share their DIB payload; Qt's ICO decoder accepts this directory.
                    header = struct.pack('<HHHBBBBHHII', 0, 1, 1, w, h, colors, 0, 0, 0, length, 22)
                    image = QImage.fromData(header + payload, 'ICO')
                if image.isNull():
                    continue
                if max(image.width(), image.height()) != size:
                    image = image.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                hot = QPoint()
                if kind == 2:
                    hot = QPoint(min(image.width()-1, round(hx*image.width()/(w or 256))),
                                 min(image.height()-1, round(hy*image.height()/(h or 256))))
                return image, hot
    return QImage(), QPoint()


def pointer_image(data, size=32, frame_index=0):
    return frame_image(preview_frame(data, frame_index), size)[0]


def operation_frames(data):
    """Return unique frames plus (frame index, duration in ms) for a bundled operation."""
    if data[:4] != b'RIFF' or data[8:12] != b'ACON':
        return (), ()
    frames, rates, order = (), (), ()
    for tag, payload in chunks(data[12:]):
        if tag == b'LIST' and payload[:4] == b'fram':
            frames = tuple(islice((frame for k, frame in chunks(payload[4:]) if k == b'icon'), 64))
        elif tag in (b'rate', b'seq ') and len(payload) <= 256 and len(payload) % 4 == 0:
            values = tuple(value for value, in struct.iter_unpack('<I', payload))
            if tag == b'rate':
                rates = values
            else:
                order = values
    order = order or tuple(range(len(frames)))
    if any(index >= len(frames) for index in order):
        return (), ()
    return frames, tuple((frame, round(max(1, min(600, rates[i] if i < len(rates) else 5))*1000/60))
                         for i, frame in enumerate(order))
