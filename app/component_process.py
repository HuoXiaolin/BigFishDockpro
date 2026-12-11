"""Command lines for the private components bundled with Dock."""
import os
from pathlib import Path
import sys


SWITCH = '--dock-component'
COMPONENTS = {
    'desktopresourceprobe.exe': 'resources',
    'desktopframeprobe.dll': 'desktop-frames',
    'presentmon.dll': 'presentmon',
    'bigfishdeckbridge.dll': 'deck',
}


def hosted(role, arguments):
    return [sys.executable, SWITCH, role, *map(str, arguments)]


def command(program, arguments):
    """Only redirect bundled components. Source runs use the development tools."""
    program = Path(program)
    role = COMPONENTS.get(program.name.casefold())
    if role and getattr(sys, 'frozen', False) and program.is_relative_to(Path(sys._MEIPASS)):
        return hosted(role, arguments)
    return [os.fspath(program), *map(str, arguments)]
