"""A separate local application that can show a window without taking focus."""
import ctypes as C
from ctypes import wintypes as W
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'app'),str(ROOT/'tools')]
from run_isolated_test import assert_isolated
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication,QWidget
from window_layers import BOTTOM,native,restack


class Fixture(QWidget):
    def nativeEvent(self,event_type,message):
        msg=W.MSG.from_address(int(message))
        if msg.message==0x8001:
            # SWP_SHOWWINDOW | NOACTIVATE | NOZORDER | NOMOVE | NOSIZE.
            native().SetWindowPos(int(self.winId()),None,0,0,0,0,0x57)
            return True,0
        if msg.message==0x8002:
            native().ShowWindow(int(self.winId()),0)
            return True,0
        if msg.message==0x8003:
            QApplication.instance().quit()
            return True,0
        return super().nativeEvent(event_type,message)


if __name__=='__main__':
    assert_isolated()
    app=QApplication([])
    windows=[Fixture(),Fixture()]
    for w in windows:
        w.setWindowTitle('Desktop layer fixture')
        w.setGeometry(18,18,750,540)
        w.setAttribute(Qt.WA_ShowWithoutActivating)
        restack(int(w.winId()),BOTTOM)
    Path(sys.argv[1]).write_text(json.dumps([int(w.winId()) for w in windows]),encoding='ascii')
    sys.exit(app.exec_())
