# -*- coding: utf-8 -*-
"""
Liquid Glass Dock —— Windows 11 仿 macOS / iOS 液态玻璃桌面图标栏
================================================================
运行环境：Windows 10/11 + 官方 Python 3.9 及以上 + PyQt5
特点：
  * 屏幕底部居中悬浮，真毛玻璃（自己抓屏模糊）+ 液态玻璃高光
  * macOS 风格鼠标放大（鱼眼）效果，点击有回弹动画
  * Dock 右键可管理应用、打开设置，支持快捷方式拖入和独立桌面收纳
  * 当前用户登录时自动启动，任务计划不可用时使用 HKCU Run
  * 配置文件：%APPDATA%\\LiquidGlassDock\\config.json
  * 日志文件：%APPDATA%\\LiquidGlassDock\\dock.log

调试：命令行运行  python dock.py --preview 预览.png  可以导出一张预览图
     命令行运行  python dock.py --reset          清空所有已固定的图标
"""

import ctypes
from collections import OrderedDict
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import tempfile
import time
import traceback
from ctypes import wintypes
from feature_config import DEFAULTS as FEATURE_DEFAULTS, normalize as normalize_features

# ----------------------------------------------------------------------------
# 基本常量
# ----------------------------------------------------------------------------
APP_NAME = "BigFishDockpro"         # 当前项目标识
COMPAT_NAME = "BigFishDock"          # 保留原配置、启动项和互斥键，兼容既有用户数据
APP_TITLE = "大肥鱼Dock"           # 显示给用户看的名字
from app_version import VERSION
LEGACY_APP_NAME = "LiquidGlassDock"  # 旧名字，用来迁移配置和清理旧自启动项

# 打包成 exe 之后（PyInstaller），__file__ 指向临时解包目录，不能用；
# 这时程序目录就是 exe 自己所在的目录。
IS_FROZEN = bool(getattr(sys, "frozen", False))
if IS_FROZEN:
    SCRIPT_PATH = os.path.abspath(sys.executable)
    APP_DIR = os.path.dirname(SCRIPT_PATH)
else:
    SCRIPT_PATH = str(Path(__file__).resolve().parent.parent/'dock.py')
    APP_DIR = os.path.dirname(SCRIPT_PATH)
CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), COMPAT_NAME)
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
LOG_PATH = os.path.join(CONFIG_DIR, "dock.log")
LEGACY_CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), LEGACY_APP_NAME)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

DEFAULT_CONFIG = {
    "taskbar_mode": "system",
    "taskbar_color": "#85c6ed",
    "taskbar_opacity": 32,
    "taskbar_blur": 12,
    "items": [],          # [{"path": "...", "name": "..."}]
    "icon_size": 52,      # 图标基准尺寸（像素）
    "magnify": True,      # 鼠标放大效果
    "glass": True,        # 毛玻璃（背景模糊）效果
    "running_dots": True, # 运行中的程序显示小圆点
    "show_name": True,    # 鼠标悬停时在图标上方显示程序名称
    "transparency": 40,   # 玻璃通透度 0~100（越大越透）
    "theme": "auto",      # 颜色模式：auto=跟随系统 / light=浅色 / dark=深色
    "layer": "bottom",    # 窗口层级：bottom=置底（不挡窗口）/ top=置顶
    "blur_mode": "smart", # 背景抓取频率：smart/fast/normal/slow/off
    "blur_px": 6,         # 毛玻璃模糊程度（缩小的倍数，越大越糊）
    "bump_level": "mid",  # 拉伸鼓包程度：low/mid/high
    "lang": "zh",         # 界面语言：zh=中文 / en=English
    "reorder": True,      # 新配置默认允许拖动排序；已有明确设置保留
    "sep_split": True,    # 分隔符隔断模式：夹在两图标之间的分隔符会切开玻璃背景
    "position": "bottom", # 位置：bottom=底部 / top=顶部 / custom=自定义
    "custom_bottom": 200, # 自定义位置时，距屏幕底部多少像素
    "autostart": False,   # 开机自启动
    "bottom_margin": 6,   # 距离任务栏上方的高度
}

DEFAULT_CONFIG.update(FEATURE_DEFAULTS)
ICON_SIZES = [("小", 42), ("中", 52), ("大", 62), ("特大", 74)]

# 玻璃通透度（数值越大越透，越能看见背后的模糊画面）
TRANSPARENCIES = [("默认", 40), ("通透", 60), ("很通透", 80)]

# 语言
LANGS = [("简体中文", "zh"), ("English", "en")]

# 颜色模式
THEMES = [("跟随系统", "auto"), ("浅色", "light"), ("深色", "dark")]

# 窗口层级
LAYERS = [("置底（不挡任何窗口，推荐）", "bottom"), ("置顶（始终看得见）", "top")]

# 窗口位置
POSITIONS = [("屏幕底部（默认）", "bottom"), ("屏幕顶部", "top"), ("自定义…", "custom")]

# 背景抓取频率（毫秒）。静态壁纸不需要频繁抓，智能模式平时几乎不干活。
BLUR_MODES = [("智能（省电，推荐）", "smart"), ("实时（每秒一次）", "fast"),
              ("普通（每 3 秒）", "normal"), ("省电（每 10 秒）", "slow"),
              ("停止抓取（静态壁纸，只抓一次）", "off")]
BLUR_INTERVAL = {"smart": 8000, "fast": 1000, "normal": 3000, "slow": 10000, "off": 0}

# 毛玻璃模糊程度（数值 = 缩小的倍数，越大越模糊）
BLUR_LEVELS = [("低（更清晰）", 3), ("中（默认）", 6), ("高（更朦胧）", 11)]

# ----------------------------------------------------------------------------
# 语言：托盘里可以中英切换。英文直接查表，查不到就原样返回中文。
# ----------------------------------------------------------------------------
LANG = {"cur": "zh"}

EN = {
    # 主菜单
    "显示 / 隐藏 Dock": "Show / Hide Dock",
    "添加图标…": "Add Icon…",
    "添加分隔符": "Add Separator",
    "分隔符隔断背景": "Split Background at Separators",
    "图标顺序可拖动": "Draggable Icon Order",
    "移除图标": "Remove Icon",
    "—— 分隔符 ——": "—— Separator ——",
    "（还没有固定任何图标）": "(nothing pinned yet)",
    # 图标大小
    "图标大小": "Icon Size",
    "小": "Small",
    "中": "Medium",
    "大": "Large",
    "特大": "Extra Large",
    "%s（%d 像素）": "%s (%d px)",
    "自定义…（当前 %d 像素）": "Custom… (%d px now)",
    # 颜色模式
    "颜色模式": "Color Mode",
    "跟随系统": "Follow System",
    "浅色": "Light",
    "深色": "Dark",
    "光感": "Glossy",
    # 层级
    "窗口层级": "Window Layer",
    "置底（不挡任何窗口，推荐）": "Bottom (recommended)",
    "置顶（始终看得见）": "Top (always visible)",
    # 位置
    "窗口位置": "Window Position",
    "屏幕底部（默认）": "Screen Bottom (default)",
    "屏幕顶部": "Screen Top",
    "自定义…": "Custom…",
    "调整自定义高度…（当前距底部 %d 像素）": "Custom Height… (%d px from bottom)",
    # 背景抓取
    "背景抓取频率": "Background Capture",
    "智能（省电，推荐）": "Smart (power saving)",
    "实时（每秒一次）": "Realtime (every second)",
    "普通（每 3 秒）": "Normal (every 3 s)",
    "省电（每 10 秒）": "Low power (every 10 s)",
    "停止抓取（静态壁纸，只抓一次）": "Never (static wallpaper)",
    "立即刷新一次背景": "Refresh Background Now",
    # 放大与鼓包
    "放大与拉伸": "Magnify & Stretch",
    "启用鼠标放大与拉伸": "Enable Magnify & Stretch",
    "拉伸鼓包程度": "Stretch Bulge",
    "拉伸鼓包程度：%s": "Stretch Bulge: %s",
    "低（轻微）": "Low (subtle)",
    "中（默认）": "Medium (default)",
    "高（明显）": "High (obvious)",
    # 毛玻璃
    "毛玻璃（背景模糊）": "Frosted Glass",
    "启用毛玻璃效果": "Enable Frosted Glass",
    "模糊程度：%s": "Blur: %s",
    "低（更清晰）": "Low (clearer)",
    "高（更朦胧）": "High (hazier)",
    "模糊程度：自定义…（当前 %d）": "Blur: Custom… (%d now)",
    # 其它开关
    "运行中的程序显示小圆点": "Show Running Dots",
    "悬停时显示程序名称": "Show App Name on Hover",
    "玻璃通透度": "Glass Transparency",
    "默认": "Default",
    "通透": "Clear",
    "很通透": "Very Clear",
    "%s（%d%%）": "%s (%d%%)",
    "开机自动启动": "Start with Windows",
    # 语言本身
    "语言 / Language": "语言 / Language",
    "简体中文": "简体中文",
    "English": "English",
    # 底部
    "使用说明": "User Guide",
    "打开配置文件夹": "Open Config Folder",
    "退出": "Quit",
    # 对话框与提示
    "快捷映射 · 原文件保留": "Shortcuts only · Originals stay in place",
    "添加应用…": "Add application…",
    "添加文件…": "Add files…",
    "添加文件夹…": "Add folder…",
    "选择要固定到 Dock 的程序（可多选）": "Choose programs to pin (multi-select)",
    "选择要固定到 Dock 的文件（可多选）": "Choose files to pin (multi-select)",
    "选择要固定到 Dock 的文件夹": "Choose a folder to pin",
    "所有文件 (*)": "All files (*)",
    "程序与快捷方式 (*.exe *.lnk *.url *.appref-ms *.bat *.cmd *.msc *.ps1)":
        "Programs and shortcuts (*.exe *.lnk *.url *.appref-ms *.bat *.cmd *.msc *.ps1)",
    "已添加 %d 个图标到 Dock": "Added %d icon(s) to the dock",
    "毛玻璃模糊强度：\n（0 ~ 30，0 为不模糊）":
        "Blur strength:\n(0 ~ 30, 0 = no blur)",
    "玻璃条距离屏幕底部多少像素？\n（Dock 始终水平居中，数字越大越往上）":
        "How many pixels from the bottom of the screen?\n(the dock stays horizontally centered)",
    "请输入图标像素大小：\n（建议 32 ~ 160，数字越大图标越大）":
        "Icon size in pixels:\n(32 ~ 160 recommended)",
    "已开启开机自启动": "Autostart enabled",
    "已取消开机自启动": "Autostart disabled",
    "设置失败，请查看日志：\n": "Failed, please check the log:\n",
    "请在托盘菜单里操作：添加图标 / 移除图标。": "Use the tray menu: Add Icon / Remove Icon.",
    "请在右下角托盘图标上右键 → 添加图标": "Right-click the tray icon → Add Icon",
    "Dock 已经在运行了（请看右下角托盘）。": "The dock is already running (see the tray).",
}


def T(s):
    """把界面文字翻成当前语言。"""
    if LANG["cur"] == "en":
        return EN.get(s, s)
    return s


def set_lang(v):
    LANG["cur"] = "en" if str(v) == "en" else "zh"

# ----------------------------------------------------------------------------
# 日志
# ----------------------------------------------------------------------------
def log(msg):
    try:
        if not os.path.isdir(CONFIG_DIR):
            os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def _excepthook(etype, value, tb):
    log("未捕获异常:\n" + "".join(traceback.format_exception(etype, value, tb)))


sys.excepthook = _excepthook


# ----------------------------------------------------------------------------
# 配置读写
# ----------------------------------------------------------------------------
def migrate_legacy():
    """从旧名字（LiquidGlassDock）迁移配置，并清掉旧的自启动项。

    这样改名之后用户原来的图标列表和设置都不会丢，也不会开机启动两次。
    """
    try:
        if (not os.path.exists(CONFIG_PATH)) and os.path.isdir(LEGACY_CONFIG_DIR):
            old = os.path.join(LEGACY_CONFIG_DIR, "config.json")
            if os.path.exists(old):
                if not os.path.isdir(CONFIG_DIR):
                    os.makedirs(CONFIG_DIR, exist_ok=True)
                shutil.copy2(old, CONFIG_PATH)
                log("已从旧目录迁移配置: " + old)
    except Exception:
        log("迁移配置失败: " + traceback.format_exc())
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                             winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE)
        try:
            winreg.DeleteValue(key, LEGACY_APP_NAME)
            log("已清理旧的自启动项")
        except FileNotFoundError:
            pass
        finally:
            winreg.CloseKey(key)
    except Exception:
        pass


_config_store = None


def _configuration_store():
    global _config_store
    from config_store import ConfigStore
    if _config_store is None or _config_store.path != Path(CONFIG_PATH):
        if _config_store is not None:
            _config_store.writer.stop()
        _config_store = ConfigStore(CONFIG_PATH, log)
    return _config_store


def config_status():
    return _configuration_store().status()


def recover_config_defaults(cfg=None):
    import copy
    candidate = normalize_features(copy.deepcopy(DEFAULT_CONFIG)) if cfg is None else cfg
    return _configuration_store().save(candidate, explicit_recovery=True)


def initial_defaults(*, first_run=False):
    from default_settings import load
    try:
        return load(first_run=first_run)
    except (OSError, ValueError) as error:
        log('读取默认设置失败：'+str(error))
        return {}


def load_config():
    from app_catalog import entry_name
    from default_settings import upgrade_defaults
    from resource_options import migrate_docked
    preset = initial_defaults()
    cfg = _configuration_store().load(DEFAULT_CONFIG, upgrade_defaults(preset),
                                      migrate=migrate_docked, first_run=lambda: initial_defaults(first_run=True))
    if not isinstance(cfg.get("items"), list):
        cfg["items"] = []
    if str(cfg.get("theme")) == "fog":
        cfg["theme"] = "gloss"        # 旧的"雾透模式"改名成"光感"
    cfg = normalize_features(cfg)
    clean = []
    for it in cfg["items"]:
        if not isinstance(it, dict):
            continue
        if it.get("sep"):
            clean.append({"sep": True})
        elif 'folder' in it:
            from dock_folders import normalize_folder
            clean.extend(normalize_folder(it))
        elif isinstance(it.get("path"),str) and it['path']:
            from shortcut_mapping import metadata
            clean.append({"path": it["path"],
                          "name": it.get("name") or entry_name(it["path"]),
                          "group": str(it.get('group') or '未分类')[:40],
                          **({'icon': it['icon']} if isinstance(it.get('icon'), str) and it['icon'].strip() else {}),**metadata(it)})
    cfg["items"] = clean
    from shortcut_mapping import map_items
    mapped=map_items(clean)
    if mapped!=clean:
        candidate=dict(cfg,items=mapped)
        if save_config(candidate):cfg=candidate
    return cfg


def save_config(cfg, *, background=False):
    return _configuration_store().save(cfg, background=background)


# ----------------------------------------------------------------------------
# Windows 系统相关的小工具（全部用 ctypes，不需要额外库）
# ----------------------------------------------------------------------------
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32
shell32 = ctypes.windll.shell32
comctl32 = ctypes.windll.comctl32

# --- 屏幕捕获排除（抓背景时把自己藏起来） --------------------------------
WDA_NONE = 0x0
WDA_EXCLUDEFROMCAPTURE = 0x11


# --- 图标提取（尽量拿高分辨率图标） --------------------------------------
class BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wintypes.LONG),
        ("bmWidth", wintypes.LONG),
        ("bmHeight", wintypes.LONG),
        ("bmWidthBytes", wintypes.LONG),
        ("bmPlanes", wintypes.WORD),
        ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


# IID_IImageList
_IID_IIMAGELIST = _GUID(0x46EB5926, 0x582E, 0x4017,
                        (ctypes.c_ubyte * 8)(0x9F, 0xDF, 0xE8, 0x99, 0x8D, 0xAA, 0x09, 0x50))

try:
    # SHGetImageList 在 shell32 里只有序号 727，没有名字导出，只能按序号取：
    # 注意写法是 (序号, 库)，不是把序号当第二个参数传
    _SHGetImageList = ctypes.WINFUNCTYPE(
        ctypes.c_long, ctypes.c_int, ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p))((727, shell32))
    _SHGetImageList.restype = ctypes.c_long
    _SHGetImageList.argtypes = [ctypes.c_int, ctypes.POINTER(_GUID),
                                ctypes.POINTER(ctypes.c_void_p)]
except Exception:
    _SHGetImageList = None
    log("SHGetImageList 绑定失败: " + traceback.format_exc())


class SHFILEINFOW(ctypes.Structure):
    _fields_ = [("hIcon", wintypes.HICON),
                ("iIcon", ctypes.c_int),
                ("dwAttributes", wintypes.DWORD),
                ("szDisplayName", wintypes.WCHAR * 260),
                ("szTypeName", wintypes.WCHAR * 80)]


def extract_shell_hicon(path, size=256):
    """用 Windows 外壳的"超大图标"列表取图标。

    文件夹、URL 快捷方式、商店应用这些没法用 PrivateExtractIconsW 抠图标，
    只能问外壳要。QFileIconProvider 只给 32/40 像素，放大会糊，
    这里直接取 256 像素那一档（取不到再退 48 / 32）。
    """
    if _SHGetImageList is None:
        return None
    try:
        SHGFI_SYSICONINDEX = 0x000004000
        info = SHFILEINFOW()
        pidl = ctypes.c_void_p()
        if path.lower().startswith('shell:'):
            shell32.SHParseDisplayName.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), wintypes.DWORD, ctypes.c_void_p]
            if shell32.SHParseDisplayName(path, None, ctypes.byref(pidl), 0, None) != 0: return None
        try:
            r = shell32.SHGetFileInfoW(pidl if pidl else ctypes.c_wchar_p(path), 0, ctypes.byref(info),
                                       ctypes.sizeof(info), SHGFI_SYSICONINDEX | (8 if pidl else 0))
        finally:
            if pidl:
                ctypes.windll.ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
                ctypes.windll.ole32.CoTaskMemFree(pidl)
        if not r:
            return None
        comctl32.ImageList_GetIcon.restype = wintypes.HICON
        comctl32.ImageList_GetIcon.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.UINT]
        # SHIL_JUMBO=4(256px) → SHIL_EXTRALARGE=2(48px) → SHIL_LARGE=0(32px)
        for shil in (4, 2, 0):
            himl = ctypes.c_void_p()
            if _SHGetImageList(shil, ctypes.byref(_IID_IIMAGELIST), ctypes.byref(himl)) != 0:
                continue
            if not himl:
                continue
            hicon = comctl32.ImageList_GetIcon(himl, int(info.iIcon), 0x1)
            if hicon:
                return int(hicon)
    except Exception:
        log("extract_shell_hicon 失败 %s: %s" % (path, traceback.format_exc()))
    return None


def extract_hicon(path, size=256, index=0):
    """用 PrivateExtractIconsW 从 exe/dll/ico 里取出指定尺寸的 HICON。"""
    try:
        fn = user32.PrivateExtractIconsW
    except AttributeError:
        return None
    try:
        fn.restype = wintypes.UINT
        fn.argtypes = [wintypes.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                       ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.UINT),
                       wintypes.UINT, wintypes.UINT]
        hicon = wintypes.HICON(0)
        n = fn(path, index, size, size, ctypes.byref(hicon), None, 1, 0)
        if n and hicon.value:
            return hicon.value
    except Exception:
        log("extract_hicon 失败 %s: %s" % (path, traceback.format_exc()))
    return None


def hicon_to_qimage(hicon):
    """HICON -> QImage（带透明通道）。"""
    from PyQt5.QtGui import QImage
    from PyQt5.QtCore import Qt
    info = ICONINFO()
    if not user32.GetIconInfo(wintypes.HICON(int(hicon)), ctypes.byref(info)):
        user32.DestroyIcon(wintypes.HICON(int(hicon)))
        return None
    hdc = None
    memdc = None
    hdib = None
    try:
        if not info.hbmColor:
            return None
        bm = BITMAP()
        if not gdi32.GetObjectW(wintypes.HGDIOBJ(int(info.hbmColor)), ctypes.sizeof(BITMAP), ctypes.byref(bm)):
            return None
        w, h = int(bm.bmWidth), int(bm.bmHeight)
        if w <= 0 or h <= 0:
            return None
        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h          # 负数 = 从上到下的行序
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0      # BI_RGB
        hdc = user32.GetDC(None)
        bits = ctypes.c_void_p()
        hdib = gdi32.CreateDIBSection(wintypes.HDC(hdc), ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        if not hdib:
            return None
        memdc = gdi32.CreateCompatibleDC(wintypes.HDC(hdc))
        old = gdi32.SelectObject(wintypes.HDC(memdc), wintypes.HGDIOBJ(hdib))
        user32.DrawIconEx(wintypes.HDC(memdc), 0, 0, wintypes.HICON(int(hicon)), w, h, 0, None, 3)  # DI_NORMAL
        buf = ctypes.string_at(bits, w * h * 4)
        img = QImage(buf, w, h, w * 4, QImage.Format_ARGB32_Premultiplied).copy()
        gdi32.SelectObject(wintypes.HDC(memdc), old)
        return img.convertToFormat(QImage.Format_ARGB32)
    except Exception:
        log("hicon_to_qimage 失败: " + traceback.format_exc())
        return None
    finally:
        try:
            if hdib:
                gdi32.DeleteObject(wintypes.HGDIOBJ(hdib))
            if memdc:
                gdi32.DeleteDC(wintypes.HDC(memdc))
            if hdc:
                user32.ReleaseDC(None, wintypes.HDC(hdc))
            if info.hbmColor:
                gdi32.DeleteObject(wintypes.HGDIOBJ(info.hbmColor))
            if info.hbmMask:
                gdi32.DeleteObject(wintypes.HGDIOBJ(info.hbmMask))
            user32.DestroyIcon(wintypes.HICON(int(hicon)))
        except Exception:
            pass


def resolve_lnk_target(path):
    from shortcut_targets import lnk_target
    return lnk_target(path) if path.lower().endswith('.lnk') else None


# --- 正在运行的进程 ------------------------------------------------------
class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260)]


def get_running_exe_names():
    """返回当前正在运行的进程的可执行文件名集合（小写）。

    用 CreateToolhelp32Snapshot 一次拿全，比逐个 OpenProcess 快十倍以上
    （后者要 6ms 左右，每几秒跑一次会造成动画微卡顿）。
    """
    names = set()
    try:
        TH32CS_SNAPPROCESS = 0x00000002
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or int(snap) == -1:
            return names
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            ok = kernel32.Process32FirstW(wintypes.HANDLE(snap), ctypes.byref(entry))
            while ok:
                name = entry.szExeFile
                if name:
                    names.add(name.lower())
                ok = kernel32.Process32NextW(wintypes.HANDLE(snap), ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(wintypes.HANDLE(snap))
    except Exception:
        log("get_running_exe_names 失败: " + traceback.format_exc())
    return names


# --- 开机自启动 ----------------------------------------------------------
def pythonw_path():
    """返回 pythonw.exe 的绝对路径（用它启动才不会弹出黑色控制台窗口）。"""
    exe = sys.executable or ""
    d = os.path.dirname(exe)
    cand = os.path.join(d, "pythonw.exe")
    if os.path.exists(cand):
        return cand
    return exe


def autostart_command():
    """开机自启动要执行的命令行。打包成 exe 后直接就是 exe 自己。"""
    if IS_FROZEN:
        return '"%s" --autostart' % SCRIPT_PATH
    return '"%s" "%s" --autostart' % (pythonw_path(), SCRIPT_PATH)


def set_autostart(enable):
    from startup_service import set_enabled
    return set_enabled(sys.modules[__name__], bool(enable))


def get_autostart():
    from startup_service import inspect_startup
    return inspect_startup(sys.modules[__name__])['status']=='ok'


def system_is_light():
    """读注册表判断 Windows 当前是不是浅色模式（读不到就当作深色）。"""
    import winreg
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                             0, winreg.KEY_QUERY_VALUE)
    except Exception:
        return False
    try:
        for name in ("SystemUsesLightTheme", "AppsUseLightTheme"):
            try:
                v, _ = winreg.QueryValueEx(key, name)
                return bool(int(v))
            except FileNotFoundError:
                continue
        return False
    except Exception:
        return False
    finally:
        winreg.CloseKey(key)


def start_menu_dirs():
    out = []
    for p in (os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
              os.path.join(os.environ.get("ProgramData", ""), r"Microsoft\Windows\Start Menu\Programs")):
        if p and os.path.isdir(p):
            out.append(p)
    return out


# ----------------------------------------------------------------------------
# PyQt5 部分
# ----------------------------------------------------------------------------
from dpi_support import prepare as prepare_dpi
prepare_dpi()

from PyQt5.QtCore import (Qt, QTimer, QPoint, QPointF, QRect, QRectF, QSize, QFileInfo,
                          QSharedMemory, QEvent, pyqtSignal)
from PyQt5.QtGui import (QColor, QIcon, QImage, QPainter, QPainterPath, QPixmap,
                         QLinearGradient, QRadialGradient, QPen, QBrush, QFont,
                         QFontMetrics, QGuiApplication, QCursor)
from PyQt5.QtWidgets import (QApplication, QWidget, QSystemTrayIcon, QMenu,
                             QAction, QActionGroup, QMessageBox,
                             QFileIconProvider, QToolTip, QInputDialog)
from dock_icon_motion import IconFeedback, paint_contact, smoothstep
from dock_contour import BUMP_LEVELS, bump_height, segment_path


class IconProvider(object):
    """负责把文件路径变成好看的图标（会缓存）。"""

    def __init__(self):
        self.provider = QFileIconProvider()
        self.cache = OrderedDict()
        self.shell_until = {}
        self.cache_bytes = 0
        self.max_cache_bytes = 6*1024*1024
        self.max_cache_entries = 128

    def for_entry(self, entry, px, *, cache_result=True):
        from app_catalog import is_file_entry
        path = entry['path']
        icon = entry.get('icon')
        if icon and (icon.lower().startswith('shell:') or os.path.isfile(icon)):
            return self.get(icon, px, True, icon_index=entry.get('icon_index', 0),cache_result=cache_result)
        if is_file_entry(path):
            from card_file_ui import file_item_pixmap
            return file_item_pixmap(self, path, px)
        return self.get(path, px,cache_result=cache_result)

    @staticmethod
    def shell_image(path, px, hide_shortcut):
        # This path can also run on the card refresh worker. Never create
        # QPixmap or use QFileIconProvider off the GUI thread.
        from card_file_ui import extract_card_hicon
        hicon=extract_card_hicon(sys.modules[__name__],path,px,hide_shortcut=hide_shortcut)
        return hicon_to_qimage(hicon) if hicon else None

    def get(self, path, px, custom=False, shell_state=False, hide_shortcut=False, icon_index=0, *, cache_result=True, on_stale=None, on_shell_miss=None):
        state=None
        if shell_state:
            try:
                stat=os.stat(path,follow_symlinks=False)
                state=(stat.st_mtime_ns,stat.st_ctime_ns,getattr(stat,'st_file_attributes',0))
            except OSError:state=('unavailable',)
        if not shell_state:
            try:state=os.stat(path).st_mtime_ns
            except OSError:state=None
        key = (path.lower(), int(px), custom, state, bool(hide_shortcut),int(icon_index))
        if key in self.cache:
            # A global 15 s time bucket could expire the entire card between
            # two clicks. Give each Shell result its own full lifetime.
            if not shell_state or time.monotonic() < self.shell_until[key]:
                self.cache.move_to_end(key)
                return self.cache[key]
            if on_stale:
                self.cache.move_to_end(key)
                on_stale(key,self.cache[key].cacheKey())
                return self.cache[key]
            expired = self.cache.pop(key)
            self.shell_until.pop(key)
            self.cache_bytes -= expired.width()*expired.height()*expired.depth()//8
        if shell_state and on_shell_miss is not None:
            return on_shell_miss(key)
        pm = None
        if shell_state:
            try:
                img=self.shell_image(path,px,hide_shortcut)
                if img is not None and not img.isNull():pm=QPixmap.fromImage(img)
            except Exception:log('卡片 Shell 状态图标读取失败：'+traceback.format_exc())
        if custom and path.lower().endswith(('.png', '.jpg', '.jpeg', '.bmp', '.webp', '.gif')):
            from PyQt5.QtGui import QImageReader
            reader=QImageReader(path);reader.setAutoTransform(True);size=reader.size();cap=max(96,int(px*1.6))
            if size.width()>cap or size.height()>cap:reader.setScaledSize(size.scaled(cap,cap,Qt.KeepAspectRatio))
            pm=QPixmap.fromImage(reader.read())
        # 1) exe / dll / ico：直接抠出大图标，最清晰
        real = path
        if (pm is None or pm.isNull()) and path.lower().endswith(".lnk") and not os.path.isdir(path):
            t = resolve_lnk_target(path)
            if t:
                real = t
        if (pm is None or pm.isNull()) and real.lower().endswith((".exe", ".dll", ".ico")) and os.path.isfile(real):
            hicon = extract_hicon(real, max(64, int(px)),icon_index) if icon_index else extract_hicon(real, max(64, int(px)))
            if hicon:
                img = hicon_to_qimage(hicon)
                if img is not None and not img.isNull():
                    # 预乘格式是 Qt 平滑缩放/合成的快路径（每帧都要缩放图标，
                    # 不转的话那一步会慢好几倍）
                    if img.format() != QImage.Format_ARGB32_Premultiplied:
                        img = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
                    pm = QPixmap.fromImage(img)
        # 2) 兜底一：问 Windows 外壳要"超大图标"（文件夹、URL 快捷方式、商店应用都靠这个，
        #    能拿到 256 像素，比 QFileIconProvider 的 32/40 像素清楚得多）
        if pm is None or pm.isNull():
            hicon = extract_shell_hicon(path, 256)
            if hicon:
                img = hicon_to_qimage(hicon)
                if img is not None and not img.isNull():
                    if img.format() != QImage.Format_ARGB32_Premultiplied:
                        img = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
                    pm = QPixmap.fromImage(img)
        # 3) 兜底二：交给 Qt 自带的方式
        if pm is None or pm.isNull():
            try:
                ic = self.provider.icon(QFileInfo(path))
                if not ic.isNull():
                    pm = ic.pixmap(QSize(int(px), int(px)))
            except Exception:
                pm = None
        if pm is None or pm.isNull():
            pm = QPixmap(int(px), int(px))
            pm.fill(Qt.transparent)
        else:
            img = pm.toImage()
            if img.format() != QImage.Format_ARGB32_Premultiplied:
                img = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
            # 源图太大就先缩到合适尺寸：外壳给的"超大图标"是 256 像素，
            # 而实际只会画到 60~90 像素，每帧从 256 缩下来很慢
            cap = max(96, int(px * 1.6))
            if img.width() > cap or img.height() > cap:
                img = img.scaled(cap, cap, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pm = QPixmap.fromImage(img)
        if cache_result:self.remember(key,pm,shell_state)
        return pm

    def remember(self, key, pm, shell_state):
        cost = pm.width()*pm.height()*pm.depth()//8
        if cost <= self.max_cache_bytes:
            while self.cache and (len(self.cache)>=self.max_cache_entries or self.cache_bytes+cost>self.max_cache_bytes):
                old_key, discarded = self.cache.popitem(last=False)
                self.shell_until.pop(old_key, None)
                self.cache_bytes -= discarded.width()*discarded.height()*discarded.depth()//8
            self.cache[key] = pm
            if shell_state:self.shell_until[key] = time.monotonic()+15
            self.cache_bytes += cost

    def replace_shell(self, key, previous, image):
        old=self.cache.get(key)
        if previous is None:
            # A concurrent load may already have filled this exact cache key.
            if old is not None:return old
            pm=QPixmap.fromImage(image)
            if pm.isNull():return None
            self.remember(key,pm,True)
            return pm
        if old is None or old.cacheKey()!=previous:return old
        pm=QPixmap.fromImage(image)
        if pm.isNull():return old
        self.cache.pop(key)
        self.shell_until.pop(key)
        self.cache_bytes-=old.width()*old.height()*old.depth()//8
        self.remember(key,pm,True)
        return pm

    def clear(self):
        self.cache.clear()
        self.shell_until.clear()
        self.cache_bytes = 0


from ui_style import AlignedMenu as QMenu

WM_OPEN_SETTINGS = 0x8000 + 804
EMPTY_DOCK_HINT = "拖入应用、文件或文件夹创建快捷入口（不复制原文件）\n桌面中键：切换图标　按住 Alt：临时解除鼠标穿透\n右键：应用批量管理 · 设置"
EMPTY_DOCK_HINT_EN = ("Drop apps, files or folders to create shortcuts\n"
                      "Desktop middle-click: toggle icons · Hold Alt: bypass click-through\n"
                      "Right-click: Manage Apps · Settings")


class Dock(QWidget):
    """悬浮在桌面底部的 Dock 图标栏。"""

    running_ready = pyqtSignal(object)     # 后台线程扫描完进程后回传结果

    def __init__(self, cfg, tray=None, preview=False):
        super(Dock, self).__init__(None)
        self.cfg = cfg
        self.tray = tray
        self.preview = preview
        self.icons = IconProvider()

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool
                            | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setWindowTitle(APP_TITLE)

        from screen_layout import screen_records, scale
        displays=screen_records()
        # Use the same work area as DisplayLayout from the first layout.
        # An unchanged primary screen must not rebuild all the launchers twice.
        self._display_area=QRect(*displays[0]['area']) if displays else None
        self.display_scale=scale(cfg.get('display_layout',{}).get('dock',{}),displays[0] if displays else None)
        self.base_icon = int(cfg["icon_size"])
        self.ui_mult = self._ui_mult()
        self.icon_size = self._scaled(self.base_icon)
        self.font_pt = max(5, int(round(9 * self.ui_mult * getattr(self,'display_scale',1.0))))
        self.pad_x = int(self.icon_size * 0.36)
        self.pad_y = int(self.icon_size * 0.34)
        self.gap_ratio = 0.26
        self.max_scale = 1.55
        self.corner_n = 4.0            # 超椭圆圆角指数（越大越"方"，2=正圆）
        self.mouse_x = -99999.0
        self.mouse_smooth = -99999.0   # 平滑后的鼠标位置，用于顶边拉伸
        self.wave_width = float(self.icon_size)
        self.stretch = 0.0             # 顶边拉伸程度 0~1（带过渡动画）
        self.stretch_target = 0.0
        self.label_alpha = 0.0         # 名称气泡的淡入淡出
        self.label_index = -1
        self.spec_x = -99999.0
        self.spec_alpha = 0.0
        self.spec_target = 0.0
        self.hover_index = -1
        self.selected_item = None
        self.pressed = -1
        self.drag_idx = -1
        self.drag_moved = False
        self.drag_origin = None
        self.folder_hover = -1
        self.folder_candidate = -1
        self.folder_timer = QTimer(self)
        self.folder_timer.setSingleShot(True)
        self.folder_timer.setInterval(360)
        self.folder_timer.timeout.connect(self._arm_folder_hover)
        self.items = []
        self.page_index = int(cfg.get("dock_page", 0))
        self.page_count = 1
        self.page_offset = 0
        self.cur = []
        self.tgt = []
        self.rects = []
        self.running = set()
        self.backdrop = None          # 模糊后的背景画面
        self.backdrop_ok = None       # 是否支持屏幕捕获排除
        self._sys_light = system_is_light()   # 缓存的系统深浅色状态
        self.label_below = False      # 名称是否画在玻璃条下方（贴屏幕顶部时为 True）
        self._hover_layout_pending = False
        self._motion_parts = None
        self._split_flags = []
        self._logged_once = False

        from frame_clock import FrameTimer
        self.timer = FrameTimer(self)
        self.timer.timeout.connect(self._tick)

        self.proc_timer = QTimer(self)
        self.proc_timer.setInterval(8000)
        self.proc_timer.timeout.connect(self.refresh_running)
        self.running_ready.connect(self._apply_running)
        self._proc_busy = False

        self.geo_timer = QTimer(self)
        self.geo_timer.setInterval(2500)
        self.geo_timer.timeout.connect(self.check_position)

        # 定期重新抓一次背后的画面，让毛玻璃里的内容保持新鲜。
        # 具体间隔由"背景抓取频率"设置决定，智能模式下平时几乎不抓，
        # 只在显示、鼠标靠近、改设置时抓一次。
        self.blur_timer = QTimer(self)
        self.blur_timer.setInterval(BLUR_INTERVAL["smart"])
        self.blur_timer.timeout.connect(self._refresh_when_still)
        self._backdrop_pending = False

        from dock_extras import DockExtras
        self.extras=DockExtras(self)
        self._build_items()
        self.reposition()
        # Polling starts with the visible Dock, never while initially hidden.

    def nativeEvent(self, event_type, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == WM_OPEN_SETTINGS and self.tray:
            runtime = getattr(self.tray,'runtime',None)
            QTimer.singleShot(0,runtime.show_settings if runtime else self.tray.show_settings)
            return True, 0
        if msg.message in (0x031a,0x0320) or (msg.message == 0x001a and msg.wParam == 0):
            runtime = getattr(self.tray, 'runtime', None)
            if runtime and not runtime.closed and runtime.resources.ai_tray:
                QTimer.singleShot(0, self.refresh_tray_theme)
        return super().nativeEvent(event_type,message)

    def refresh_tray_theme(self):
        self.apply_theme_follow()
        runtime = getattr(self.tray, 'runtime', None)
        if runtime and (tray := runtime.resources.ai_tray):
            tray.sync_taskbar_text()

    def is_light(self):
        """当前是不是浅色系（文字/小圆点用深色）。光感模式也算浅色系。"""
        t = str(self.cfg.get("theme", "auto"))
        if t in ("light", "gloss", "fog"):
            return True
        if t == "dark":
            return False
        return bool(self._sys_light)

    def theme_colors(self):
        from liquid_glass import dock_theme_colors
        return dock_theme_colors(self.cfg, self._sys_light)

    def base_theme_colors(self, theme=None):
        from liquid_glass import base_theme_colors
        return base_theme_colors(self.cfg.get('theme', 'auto') if theme is None else theme, self._sys_light)

    def apply_theme_follow(self):
        """跟随系统模式下，定期检查系统有没有切换深浅色。"""
        cur = system_is_light()
        if cur != self._sys_light:
            self._sys_light = cur
            if self.cfg.get("theme", "auto") == "auto":
                from ui_style import apply_theme
                apply_theme(QApplication.instance(), self.is_light())
            self.update()
            runtime = getattr(getattr(self, 'tray', None), 'runtime', None)
            if runtime:
                from clock_appearance import effective_appearance
                for panel in runtime.panels.windows.values(): panel.apply_options()
                if runtime.resources.window:runtime.resources.window.sync_window()
                for card in runtime.resources.desktop_cards.values():card.sync_window()
                if runtime.resources.ai_tray:runtime.resources.ai_tray.refresh()
                for component in runtime.time_windows.values():
                    style=effective_appearance(component.option('appearance'),self.cfg)
                    if component.isVisible() and component.isWindow() and style['theme']=='auto':
                        component.sync()
                for note in runtime.notes.windows.values():
                    if note.isVisible() and note.effective_appearance()['theme']=='auto':note.apply_style()
                if 'flash' in vars(runtime) and runtime.flash.edge:runtime.flash.sync()
                if runtime.spectrum:runtime.spectrum.update()
                if runtime.daily_picture:runtime.daily_picture.update()
                if runtime.custom_cards:runtime.custom_cards.redraw()

    # ---------------- 尺寸与布局 ----------------
    def _ui_mult(self):
        # Qt owns per-monitor DPI. Multiplying by GetDpiForSystem applies it twice
        # or retains the previous monitor's system DPI after a hot switch.
        return 1.0

    def _scaled(self, v):
        return max(12, int(round(v * self.ui_mult * getattr(self,'display_scale',1.0))))

    def bar_h(self):
        height = self.icon_size + self.pad_y + self.extras.bottom_space()
        if not self.items:
            height = max(height,QFontMetrics(QFont("Microsoft YaHei UI",self.font_pt)).height()*3+16)
        return height

    def sep_width(self):
        """分隔符竖条本身的宽度（很窄）。"""
        return max(7.0, self.icon_size * 0.17)

    def sep_gap_width(self):
        """隔断模式下，被切开的玻璃条之间留出的空隙宽度。"""
        return max(14.0, self.icon_size * 0.42)

    def is_split_sep(self, i):
        """第 i 项是不是"隔断分隔符"：本身是分隔符，且左右两边都还有图标。

        结果在 _compute_split_flags() 里一次算好，避免每次查询都切片扫描列表
        （鼠标事件里会频繁调用，性能关键）。
        """
        flags = getattr(self, "_split_flags", None)
        if not flags or not (0 <= i < len(flags)):
            return False
        return flags[i]

    def _compute_split_flags(self):
        n = len(self.items)
        first_icon = -1
        last_icon = -1
        for i, it in enumerate(self.items):
            if not it.get("sep"):
                if first_icon < 0:
                    first_icon = i
                last_icon = i
        on = bool(self.cfg.get("sep_split", True))
        self._split_flags = [
            bool(on and self.items[i].get("sep") and first_icon >= 0 and first_icon < i < last_icon)
            for i in range(n)
        ]

    def item_slot_width(self, i):
        """第 i 项在排版里占的宽度。"""
        if not (0 <= i < len(self.items)):
            return float(self.icon_size)
        if not self.items[i].get("sep"):
            return float(self.icon_size)
        if self.is_split_sep(i):
            return self.sep_gap_width()
        return self.sep_width()

    def head_room(self):
        # 玻璃条【上方】留出的透明空间，用来放：
        #   1) 放大后凸出条子的图标（苹果 Dock 就是这样）
        #   2) 顶边被"拉起来"的那一块
        #   3) 悬停时显示的程序名称
        # 贴屏幕顶部时整个 Dock 是镜像的（图标向下长、鼓包也向下、名称也在下面），
        # 上方就不需要留白了。
        if self.bump_down():
            return 0
        room = int(max(self.icon_size * 0.55, self.bump_max())) + 8
        if self.cfg.get("show_name", True) and not self.label_below:
            room += self.label_height() + 8
        return room

    def bump_down(self):
        """贴屏幕顶部时，拉伸改为【底边向下鼓】，免得顶边鼓出屏幕被切掉。"""
        return bool(self.label_below)

    def bump_max(self):
        return bump_height(self.icon_size, self.cfg.get('bump_level', 'mid'))

    def foot_room(self):
        """玻璃条【下方】留出的透明空间。

        贴屏幕顶部时整个 Dock 镜像：图标向下生长、鼓包向下、名称也在下面，
        所以下方要一次留够；否则会被窗口边缘切掉。
        """
        if not self.bump_down():
            return 0
        grow = int(max(self.icon_size * 0.62, self.bump_max())) + 8   # 图标向下放大 + 鼓包
        room = grow
        if self.cfg.get("show_name", True):
            room = max(room, int(self.label_height() + grow + 6))
        return room

    def label_top_y(self, bar):
        """名称气泡的顶部 y 坐标（窗口坐标）。

        名称放下方时，要躲开向下鼓出去的那块，所以额外留出鼓包的高度。
        """
        if self.label_below:
            return bar.bottom() + self.bump_max() * self.stretch + 4.0
        return 2.0

    def label_height(self):
        key = self.font_pt, self.logicalDpiY()
        if key != getattr(self, '_label_size_key', None):
            self._label_height = float(QFontMetrics(QFont("Microsoft YaHei UI", self.font_pt)).height() + 10)
            self._label_size_key = key
        return self._label_height

    def side_room(self):
        """左右两侧预留的透明空间：拉伸时玻璃条会往这两边撑出去。

        这个值同时决定了"放大时能有多少额外空间可用"——留够的话，
        鼠标滑过时其它图标就不用被压缩了（留太少会因为放不下而整体缩一圈）。
        """
        return int(self.icon_size * 0.55) + 4

    def side_expand(self):
        return self.side_room() * self.stretch

    def bar_rect_f(self, *, expanded=True):
        """当前玻璃条的矩形（会随拉伸向左右外扩，底边固定不动）。"""
        e = self.side_expand() if expanded else 0.
        left = self.side_room() - e
        return QRectF(left, float(self.head_room()),
                      float(self.width()) - 2.0 * left, float(self.bar_h()))

    def empty_hint(self):
        return EMPTY_DOCK_HINT_EN if LANG['cur']=='en' else EMPTY_DOCK_HINT

    def empty_hint_rect(self):
        return self.bar_rect_f(expanded=False).adjusted(0,0,-self.extras.width(),0)

    def total_size(self):
        n = len(self.items)
        if n == 0:
            font = QFontMetrics(QFont("Microsoft YaHei UI", self.font_pt))
            label = max(font.horizontalAdvance(line) for line in self.empty_hint().splitlines())
            w = max(330, int(self.icon_size * 5.1), label + 2*self.pad_x)
        else:
            gap = self.icon_size * self.gap_ratio
            body = sum(self.item_slot_width(i) for i in range(n))
            w = int(self.pad_x * 2 + body + (n - 1) * gap)
        # 左右各留一条透明带，给"外扩"用
        h = int(self.bar_h() + self.head_room() + self.foot_room())
        area=self.available_area()
        return QSize(min(area.width(),w+self.side_room()*2+self.extras.width()),min(area.height(),h))

    def _build_items(self):
        from app_catalog import entry_name
        self._motion_parts = None
        previous={it["path"]:it for it in self.items if not it.get("sep")}
        self.items = []
        self.running = set()
        available = self.available_area().width()
        page_size = max(1, int((available-self.side_room()*2-self.pad_x*2-self.extras.width()-40) / (self.icon_size*(1+self.gap_ratio))))
        self.page_count = max(1, math.ceil(len(self.cfg['items']) / page_size))
        self.page_index = min(self.page_index, self.page_count-1)
        self.page_offset = self.page_index*page_size
        for it in self.cfg["items"][self.page_offset:self.page_offset+page_size]:
            if it.get("sep"):
                self.items.append({"sep": True, "path": "", "name": "",
                                   "pixmap": None, "exe": ""})
                continue
            path = it["path"]
            if 'folder' in it:
                from dock_folders import folder_icon
                self.items.append(dict(it, pixmap=folder_icon(self, it), exe=''))
                continue
            from shortcut_mapping import metadata
            try:path_stamp=os.stat(path).st_mtime_ns
            except OSError:path_stamp=None
            loaded={
                "path": path,"_path_stamp":path_stamp,
                "name": it.get("name") or entry_name(path),
                "pixmap": self.icons.for_entry(it, max(96, int(self.icon_size * 2.0))),
                "exe": previous[path]['exe'] if path in previous and previous[path].get('_path_stamp')==path_stamp else self._exe_name(path),
                **metadata(it),
            }
            if path in previous:
                for key in ('_reflected','_reflection_ratio','_reflection_key','_circle_icon','_circle_key'):
                    if key in previous[path]:loaded[key]=previous[path][key]
            self.items.append(loaded)
        self.extras.prepare(self.items)
        n = len(self.items)
        self.cur = []
        self.tgt = []
        self.label_alpha = 0.
        self.label_index = -1
        self.icon_feedback = {i:IconFeedback() for i,item in enumerate(self.items) if not item.get('sep')}
        self.icon_feedback.update({key:IconFeedback() for key in ('quick','app_search','add')})
        self.wave_width = float(self.icon_size)
        self._compute_split_flags()
        if n == 0:
            self.stretch_target = 0.0
            self.stretch = 0.0
        self.resize(self.total_size())
        self._recalc(uniform=True)

    @staticmethod
    def _exe_name(path):
        real = path
        if path.lower().endswith(".lnk") and not os.path.isdir(path):
            real = resolve_lnk_target(path) or path
        base = os.path.basename(real)
        return base.lower()

    def _measure_rest_layout(self):
        bar = self.bar_rect_f(expanded=False)
        utilities = self.extras.width()
        available = max(0., bar.width() - 2*self.pad_x - utilities)
        n = len(self.items)
        widths = [self.item_slot_width(i) for i in range(n)]
        total = sum(widths)
        if total > available:
            scale = available / total
            widths = [width * scale for width in widths]
            total = available
        gap = min(self.icon_size*self.gap_ratio, (available-total)/(n-1)) if n > 1 else 0.
        x = bar.left() + self.pad_x
        if n == 1:
            x += (available - total)/2
        self._rest_slots = []
        for width in widths:
            self._rest_slots.append((x+width/2, width))
            x += width + gap

        self._rest_gap = gap
        self._gap_compression = gap * .60
        self._utility_edge = bar.right() - self.pad_x - utilities if utilities else math.inf
        self._icon_runs = []
        start = 0
        for stop in range(n+1):
            if stop < n and not self.items[stop].get('sep'):
                continue
            if start < stop:
                # Leave the rounded glass corners clear on both sides of a divider.
                inner_room = gap*.16
                left_room = inner_room if start else self.pad_x*.70
                right_room = inner_room if stop < n else (0. if utilities else self.pad_x*.70)
                # Borrow a little padding and spacing within this group. The
                # separators and the trailing utility slots stay in place.
                room = left_room + right_room + (stop-start-1)*self._gap_compression
                self._icon_runs.append((start, stop, left_room, room))
            start = stop+1

    def _recalc(self, uniform=False, light=False):
        n = len(self.items)
        if n == 0:
            self.tgt = []
            self.cur = []
            self.rects = []
            return
        reset = uniform or len(self.cur) != n
        if reset:
            self._measure_rest_layout()
        self.tgt = [width for _, width in self._rest_slots]
        if not uniform and self.cfg['magnify'] and self.mouse_x > -9000:
            focus = self.mouse_x
            reach = self.icon_size * 2.35
            fade = self.icon_size * .68
            for start, stop, _, room in self._icon_runs:
                left, right = -math.inf, self._utility_edge
                if start:
                    center, width = self._rest_slots[start-1]
                    left = center + width/2
                if stop < n:
                    center, width = self._rest_slots[stop]
                    right = center - width/2
                strength = smoothstep(min(focus-left, right-focus)/fade)
                if not strength or not room:
                    continue
                growth = []
                for center, width in self._rest_slots[start:stop]:
                    distance = min(1., abs(focus-center)/reach)
                    weight = .5 * (1. + math.cos(math.pi*distance))
                    growth.append(width * (self.max_scale-1.) * weight)
                wanted = sum(growth)
                if wanted:
                    factor = strength * min(1., room/wanted)
                    for i, extra in enumerate(growth, start):
                        self.tgt[i] += extra * factor
        if reset:
            self.cur = self.tgt.copy()
        if not light:
            # During animation the frame applies all new widths in one layout.
            self._layout()
            self.update(self.repaint_rect())

    def repaint_rect(self):
        """需要重绘的区域。比整个窗口小一圈，能明显省下绘制开销。

        注意：只要开着名称显示，就必须**无条件**把名称那一条也圈进来。
        名称画在玻璃条外面的透明区，如果只在"名称正在显示"时才重绘那一块，
        淡出的最后一帧就不会被擦掉，屏幕上的旧名称会一直残留。
        """
        bar = self.bar_rect_f()
        reach = max(self.bump_max(), self.icon_size * .75) + 5
        r = QRectF(0, bar.top(), self.width(), bar.height()).adjusted(
            0, -4 if self.bump_down() else -reach, 0, reach if self.bump_down() else 4)
        if self.cfg.get("show_name", True):
            th = self.label_height()
            ly = self.label_top_y(bar)
            r = r.united(QRectF(0.0, ly, float(self.width()), th))
        return r.toAlignedRect()

    # ---------------- 外形 ----------------

    def corner_ratio(self):
        """与材质预览共用圆角比例，保留旧光感模式的圆角。"""
        from liquid_glass import SURFACE_FINISHES
        finish = SURFACE_FINISHES.get(self.cfg.get('dock_material'))
        if finish:
            return finish['corner']
        t = str(self.cfg.get("theme", "auto"))
        return 0.44 if t in ("gloss", "fog") else 0.40

    def corner_radius(self):
        return max(8.0, min(self.bar_h() * self.corner_ratio(), self.bar_h() / 2.0))

    def shape_segments(self, bar=None):
        """把玻璃背景按"隔断分隔符"切成若干段，返回 [(x_left, x_right), ...]。

        只有夹在两个图标中间的分隔符才会隔断；放在最左/最右的不生效。
        """
        if bar is None:
            bar = self.bar_rect_f()
        n = len(self.items)
        if n == 0 or not self.rects:
            return [(bar.left(), bar.right())]
        segs = []
        start = bar.left()
        gap_w = self.sep_gap_width()
        for i in range(n):
            if not self.is_split_sep(i):
                continue
            if i >= len(self.rects):
                continue
            c = self.rects[i][0]
            segs.append((start, c - gap_w / 2.0))
            start = c + gap_w / 2.0
        segs.append((start, bar.right()))
        # 太窄的段直接丢掉，避免画出怪东西
        ratio = self.devicePixelRatioF()
        # Align the two lips of each gap to the display's physical pixel grid.
        # Pointer and icon poses, including the moving crest, keep full precision.
        return [(round(a*ratio)/ratio, round(b*ratio)/ratio) for a, b in segs if b - a > 12.0]

    def _one_shape(self, x_l, x_r, top0, bot):
        if x_r-x_l <= 2:
            return None
        height = self.bump_max() * self.stretch if self.cfg.get('motion_enabled', True) else 0.
        return segment_path(QRectF(x_l, top0, x_r-x_l, bot-top0), self.corner_radius(),
                            self.mouse_smooth, self.wave_width, self.icon_size, height,
                            self.bump_down(), self.corner_n)

    def shape_paths(self, bar=None, region=None):
        """整条玻璃的全部形状（隔断模式下会是好几段）。"""
        if bar is None:
            bar = self.bar_rect_f()
        top0 = bar.top()
        bot = bar.bottom()
        out = []
        for (a, b) in self.shape_segments(bar):
            if region is not None and not region.intersects(QRectF(a-2, 0, b-a+4, self.height()).toAlignedRect()):
                continue
            pa = self._one_shape(a, b, top0, bot)
            if pa is not None:
                out.append(pa)
        return out

    def shape_path(self):
        """兼容用：返回第一段形状（没有隔断时就等于整条）。"""
        ps = self.shape_paths()
        return ps[0] if ps else QPainterPath()

    def _layout(self):
        if not self.items:
            self.rects = []
            return
        bar = self.bar_rect_f()
        # rects 里第 4 个值存的是"锚点"：
        #   平时（贴屏幕底部）= 图标底边，放大时向上长
        #   贴屏幕顶部时      = 图标顶边，放大时向下长（整体镜像，不会被屏幕边缘切掉）
        if self.bump_down():
            base_y = bar.top() + self.pad_y
        else:
            base_y = bar.bottom() - self.extras.bottom_space()
        out = [(center, width, width, base_y, bool(item.get('sep')))
               for (center, width), item in zip(self._rest_slots, self.items)]
        for start, stop, left_room, room in self._icon_runs:
            if not room:
                continue
            growth = sum(self.cur[i]-self._rest_slots[i][1] for i in range(start, stop))
            amount = max(0., min(1., growth/room))
            gap = self._rest_gap - self._gap_compression*amount
            center, width = self._rest_slots[start]
            x = center - width/2 - left_room*amount
            for i in range(start, stop):
                w = self.cur[i]
                out[i] = (x+w/2, w, w, base_y, False)
                x += w + gap
        self.rects = out

    # ---------------- 位置 ----------------
    def available_area(self):
        area=getattr(self,'_display_area',None)
        if area is not None and area.isValid():return QRect(area)
        screen=QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen else QRect(0,0,1920,1080)

    def layout_position(self):
        """算出玻璃条应该贴在哪，并决定程序名称放条子上方还是下方。

        返回 (玻璃条顶边的 y 坐标, 屏幕可用区域)。
        Dock 永远是水平居中的。
        """
        geo=self.available_area()
        mode=str(self.cfg.get('position','bottom'))
        base=self.cfg.get('display_layout',{}).get('dock',{}).get('area')
        vertical=geo.height()/base[3] if base and base[3]>0 else 1.0
        margin=round(int(self.cfg.get('bottom_margin',6))*vertical)
        if mode=='top':bar_top=geo.top()+margin
        elif mode=='custom':bar_top=geo.bottom()+1-round(int(self.cfg.get('custom_bottom',200))*vertical)-self.bar_h()
        else:bar_top=geo.bottom()+1-margin-self.bar_h()
        bar_top=max(geo.top(),min(bar_top,geo.bottom()+1-self.bar_h()))
        # 上方空间不够放名称时，把名称改放到玻璃条下面
        need_above = int(self.icon_size * 0.55) + 8
        if self.cfg.get("show_name", True):
            need_above += int(self.label_height() + 8)
        self.label_below = bool(bar_top - geo.top() < need_above)
        return bar_top, geo

    def target_geometry(self):
        bar_top, geo = self.layout_position()
        size = self.total_size()
        x = geo.left() + (geo.width() - size.width()) // 2
        y = bar_top - self.head_room()
        x = max(geo.left(), min(x, geo.right() + 1 - size.width()))
        y = max(geo.top(), min(y, geo.bottom() + 1 - size.height()))
        return QRect(QPoint(int(x), int(y)), size)

    def reposition(self):
        # Commit position and size together when Windows moves the Dock to a new screen.
        self.setGeometry(self.target_geometry())
        # 窗口尺寸 / 名称方向可能变了，图标坐标必须跟着重算，
        # 否则会出现"玻璃条位置对了、图标还停在旧位置"的现象
        self.cur = []
        self.tgt = []
        self._recalc(uniform=True)

    def apply_layer(self):
        """把窗口放到指定层级。

        置底用 HWND_BOTTOM：Dock 会退到所有普通窗口的下面（和桌面同级），
        这样最大化窗口、全屏应用都不会被它挡住；因为有定时重设，
        其它窗口激活改变 z 序后它会自动再沉下去。
        """
        if self.preview:
            return
        try:
            from window_layers import effective_top, BOTTOM, TOPMOST, restack
            restack(int(self.winId()), TOPMOST if effective_top(self.cfg,self.cfg.get('layer')=='top') else BOTTOM)
            runtime=getattr(self.tray,'runtime',None)
            if runtime and self.cfg['component_passthrough'].get('dock')=='apps':runtime.click_policy.apply(self)
        except Exception:
            log("apply_layer 失败: " + traceback.format_exc())

    def check_position(self):
        layout=getattr(getattr(self.tray,'runtime',None),'layout',None)
        if layout:
            layout.check_work_area()
            if layout.pending:
                return
        was_below = self.label_below
        target = self.target_geometry()
        changed = target.size() != self.size()
        if target != self.geometry():
            self.setGeometry(target)
        # 尺寸或名称方向变了，图标坐标要重算（否则图标会停在旧位置）
        if changed or self.label_below != was_below:
            self.cur = []
            self.tgt = []
            self._recalc(uniform=True)
        self.apply_theme_follow()
        self.apply_layer()

    # ---------------- 运行状态 ----------------
    def refresh_running(self):
        """扫描"哪些程序正在运行"。

        这个扫描要 6~8 毫秒，放在主线程里每几秒就会让动画卡一下，
        所以丢到后台线程做，扫完用信号把结果传回来。
        """
        if self.preview or not self.isVisible():
            return
        if not self.cfg["running_dots"]:
            if self.running:
                self.running = set()
                self.update()
            return
        if getattr(self, "_proc_busy", False):
            return
        self._proc_busy = True
        threading.Thread(target=self._scan_procs, daemon=True).start()

    def _scan_procs(self):
        try:
            names = get_running_exe_names()
        except Exception:
            names = set()
        try:
            self.running_ready.emit(names)
        except Exception:
            pass

    def _apply_running(self, names):
        self._proc_busy = False
        if not self.isVisible():
            return
        if names != self.running:
            self.running = names
            self.update()

    # ---------------- 动画 ----------------
    def _tick(self):
        moving = False
        now = time.perf_counter()
        elapsed = min(.08, max(.001, now - getattr(self, '_motion_tick', now-.016)))
        self._motion_tick = now
        animate = self.cfg.get('motion_enabled', True)
        if not animate:
            self.stretch_target = 0.
        delta = self.stretch_target - self.stretch
        if delta:
            if abs(delta) > .004:
                self.stretch += delta * (1. - math.exp(-elapsed / .092))
            else:
                self.stretch = self.stretch_target
            moving = True
        if self._hover_layout_pending:
            self._recalc(light=True)
            self._hover_layout_pending = False
        if self.cur != self.tgt:
            changes = [target-current for current, target in zip(self.cur, self.tgt)]
            if any(abs(change) > .4 for change in changes):
                step = 1. - math.exp(-elapsed / .045)
                # Settle each run independently. Moving into the next group
                # must not keep sub-pixel tails in every prior group alive.
                self.cur = [width + step*change if abs(change)>.025 else target
                            for width, change, target in zip(self.cur, changes, self.tgt)]
            else:
                self.cur = self.tgt.copy()
            self._layout()
            moving = True
        hovered = self.extras.hover or self.hover_index
        pressed = self.extras.pressed or self.pressed
        for key, feedback in self.icon_feedback.items():
            if feedback.advance(elapsed, key==hovered, key==pressed and not self.drag_moved, animate):
                moving = True
        d = self.spec_target - self.spec_alpha
        if abs(d) > 0.02:
            self.spec_alpha += d * 0.18
            moving = True
        else:
            self.spec_alpha = self.spec_target
        if self.mouse_x > -9000:
            focus = self.mouse_x
            width = float(self.icon_size)
            pose = None
            if self.extras.hover:
                pose = self.extras.rects().get(self.extras.hover)
            elif 0 <= self.hover_index < len(self.rects):
                index = self.hover_index
                cx, w, h, by, sep = self.rects[index]
                if not sep:
                    pose = self.icon_feedback[index].rect(cx,w,h,by,self.bump_down())
            if pose is not None and pose.width() > 0.:
                # Hand the crest back to the pointer gradually at the edge
                # of the icon or button it is leaving.
                offset = focus - pose.center().x()
                fraction = smoothstep((1. - 2.*abs(offset)/pose.width())/.30)
                nudge = max(-pose.width()*.05, min(pose.width()*.05, offset*.16))
                focus -= (offset-nudge)*fraction
                width += (pose.width()-width)*fraction
            if abs(width-self.wave_width) > .12:
                self.wave_width = width - (width-self.wave_width)*math.exp(-elapsed/.045)
                moving = True
            else:
                self.wave_width = width
            d = focus - self.mouse_smooth
            if abs(d) > 0.25:
                self.mouse_smooth = focus if self.mouse_smooth < -9000 else focus - d * math.exp(-elapsed / .053)
                moving = True
            else:
                self.mouse_smooth = focus
        # 名称气泡淡入淡出
        lt = float(0 <= self.hover_index < len(self.items))
        if lt:
            self.label_index = self.hover_index
        d = lt - self.label_alpha
        if abs(d) > 0.03:
            self.label_alpha += d * (1. - math.exp(-elapsed/.047))
            moving = True
        else:
            self.label_alpha = lt
            if not lt:
                self.label_index = -1
        if not moving:
            self.timer.stop()
        from dock_damage import update_motion
        update_motion(self)
        if not moving and self._backdrop_pending:
            QTimer.singleShot(0, self._refresh_when_still)

    def _refresh_when_still(self):
        # Wallpaper metadata may involve Explorer and disk access. Keep it
        # outside pointer handling and coalesce polls during magnification.
        self._backdrop_pending = False
        if not self.isVisible() or self.cfg.get('blur_mode') == 'off':
            return
        if self.timer.isActive():
            self._backdrop_pending = True
        else:
            self.refresh_backdrop()

    def _kick(self):
        if self.isVisible() and not self.timer.isActive():
            self._motion_tick = time.perf_counter()
            screen = self.screen()
            hz = screen.refreshRate() if screen else 0.
            self.timer.start(1000 / (min(hz, 240.) if hz >= 24. else 60.))

    request_glass_frame = _kick

    # ---------------- 鼠标 ----------------
    def enterEvent(self, e):
        self.spec_target = 1.0
        try:
            if self.items and self.cfg.get('motion_enabled', True) and self.bar_rect_f().adjusted(0,-12,0,12).contains(QPointF(e.pos())):
                self.stretch_target = 1.0
        except Exception:
            pass
        if self.mouse_x > -9000:
            self.mouse_smooth = self.mouse_x
        if str(self.cfg.get("blur_mode", "smart")) != "off":
            self._backdrop_pending = True
        self._kick()
        super(Dock, self).enterEvent(e)

    def leaveEvent(self, e):
        self.mouse_x = -99999.0
        self.spec_target = 0.0
        self.stretch_target = 0.0
        self.hover_index = -1
        self.pressed = -1
        self.extras.hover=None
        self.setCursor(Qt.ArrowCursor)
        QToolTip.hideText()
        self._recalc()
        self._kick()
        super(Dock, self).leaveEvent(e)

    def event(self, event):
        if event.type()==QEvent.ToolTip and hasattr(self,'extras') and self.extras.hit(event.pos())=='app_search':
            QToolTip.showText(event.globalPos(),'应用快搜',self,self.extras.rects()['app_search'].toAlignedRect())
            return True
        return super().event(event)

    def mouseMoveEvent(self, e):
        pos = e.pos()
        previous_utility = self.extras.hover
        utility=self.extras.move(pos)
        self.spec_x = float(pos.x())
        # 拖动排序模式：按住左键移动 = 排序
        if self.drag_idx >= 0 and (e.buttons() & Qt.LeftButton):
            if (pos - self.drag_origin).manhattanLength() >= QApplication.startDragDistance():
                self.drag_moved = True
            if self.drag_moved:
                self._update_folder_hover(pos)
                self.setCursor(Qt.DragCopyCursor if self.folder_hover >= 0 else Qt.ClosedHandCursor)
                self.update()
                super(Dock, self).mouseMoveEvent(e)
                return
        # 只有鼠标进到玻璃条附近才触发拉伸；上方留白（放名称的地方）不触发，
        # 免得鼠标从上面路过时整条乱动。
        reach = max(12., self.bump_max() * self.stretch + 6)
        idx = -1 if utility else self._hit(pos)
        near = utility or idx >= 0 or self.bar_rect_f().adjusted(0, -reach, 0, reach).contains(QPointF(pos))
        if near and self.mouse_x < -9000 and self.stretch <= .04:
            self.mouse_smooth = float(pos.x())
        self.mouse_x = float(pos.x()) if near else -99999.0
        self.stretch_target = float(bool((self.items or utility) and near and self.cfg.get('motion_enabled', True)))
        if idx != self.hover_index or utility != previous_utility:
            self.hover_index = idx
            QToolTip.hideText()
            # 只有悬停目标变了才设置鼠标形状（SetCursor 是系统调用，别每次都调）
            self.setCursor(Qt.PointingHandCursor if utility or idx >= 0 else Qt.ArrowCursor)
        self._hover_layout_pending = True
        self._kick()
        super(Dock, self).mouseMoveEvent(e)

    def _hit(self, pos):
        if not self.rects:
            return -1
        y = float(pos.y())
        x = float(pos.x())
        for i, r in enumerate(self.rects):
            if r[4]:            # 分隔符不响应鼠标
                continue
            cx, w, h, by = r[0], r[1], r[2], r[3]
            if abs(x - cx) > w / 2.0:
                continue
            if self.bump_down():
                # by 是图标顶边
                if (by - 6) <= y <= (by + h + 10):
                    return i
            else:
                # by 是图标底边
                if (by - h - 4) <= y <= (by + 10):
                    return i
        return -1

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            key=self.extras.hit(e.pos())
            if key:
                self.extras.pressed = key
                self.drag_moved = False
                self._kick()
                e.accept()
                return
            self.pressed = self._hit(e.pos())
            self._kick()
            self.drag_idx = -1
            self.drag_moved = False
            self._cancel_folder_hover()
            if (self.cfg.get("reorder") and self.pressed >= 0
                    and not self.items[self.pressed].get("sep")):
                self.drag_idx = self.pressed
                self.drag_origin = e.pos()
        super(Dock, self).mousePressEvent(e)

    def _drag_reorder(self, x):
        """Move to the last crossed slot after the pointer is released."""
        source = self.drag_idx
        margin = self.icon_size * 0.20
        target = source
        if x < self.rects[source][0]:
            for index in range(source - 1, -1, -1):
                if x >= self.rects[index][0] + margin:
                    break
                target = index
        else:
            for index in range(source + 1, len(self.items)):
                if x <= self.rects[index][0] - margin:
                    break
                target = index
        if target == source:
            return
        items = list(self.cfg['items'])
        item = items.pop(self.page_offset + source)
        items.insert(self.page_offset + target, item)
        return self.commit_folder_items(items, save_config)

    def folder_target(self, pos):
        index = self._hit(pos)
        if self.drag_idx < 0 or index < 0 or index == self.drag_idx or self.items[self.drag_idx].get('folder'):
            return -1
        center, width = self.rects[index][:2]
        return index if abs(pos.x() - center) <= width * 0.28 else -1

    def _cancel_folder_hover(self):
        self.folder_timer.stop()
        self.folder_candidate = self.folder_hover = -1

    def _update_folder_hover(self, pos):
        candidate = self.folder_target(pos)
        if candidate == self.folder_candidate:
            return
        self._cancel_folder_hover()
        self.folder_candidate = candidate
        if candidate >= 0:
            self.folder_timer.start()

    def _arm_folder_hover(self):
        if self.drag_idx >= 0 and self.drag_moved and self.folder_candidate >= 0:
            self.folder_hover = self.folder_candidate
            self.setCursor(Qt.DragCopyCursor)
            self.update()

    def commit_folder_items(self, items, save):
        importer = getattr(self.tray, 'importer', None) if self.tray else None
        if importer:
            accepted = importer.apply_items(items)
        else:
            accepted = save(dict(self.cfg, items=items)) is not False
            if accepted:
                self.cfg['items'] = items
                self.reload()
        if accepted:
            self.drag_idx = self.pressed = self.hover_index = -1
            self._cancel_folder_hover()
            return True
        return False

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.extras.pressed:
            key=self.extras.pressed;self.extras.pressed=None
            if key==self.extras.hit(e.pos()):
                self.icon_feedback[key].release = float(self.cfg.get('motion_enabled',True))
                self.selected_item = ('utility',key)
                self._kick()
                self.extras.activate(key)
            elif key=='app_search' and self.extras.app_search:
                self.extras.app_search.check_focus()
            e.accept();return
        if e.button() == Qt.LeftButton:
            if self.drag_idx >= 0:
                if self.drag_moved:
                    from dock_folders import animate_transfer, combine
                    target = self.folder_hover if self.folder_hover == self.folder_target(e.pos()) else -1
                    self._cancel_folder_hover()
                    self.unsetCursor()
                    if target >= 0:
                        items = combine(self.cfg['items'], self.page_offset+self.drag_idx,
                                        self.page_offset+target)
                        if items is not None:
                            source = self.page_offset + self.drag_idx
                            destination = self.page_offset + target - int(source < self.page_offset + target)
                            item = self.items[self.drag_idx]
                            pixmap = item.get('_circle_icon', item['pixmap'])
                            if self.commit_folder_items(items, save_config):
                                animate_transfer(self, pixmap, e.globalPos(), destination, into_folder=True)
                            else:
                                self.drag_idx = self.pressed = -1
                                self.update()
                            e.accept()
                            return
                    self._drag_reorder(float(e.pos().x()))
                    self.drag_idx = -1
                    self.pressed = -1
                    self._kick()
                    super(Dock, self).mouseReleaseEvent(e)
                    return
                self.drag_idx = -1
            idx = self._hit(e.pos())
            if idx >= 0 and idx == self.pressed:
                self.icon_feedback[idx].release = float(self.cfg.get('motion_enabled', True))
                self.selected_item = ('entry',self.items[idx]['path'])
                self._kick()
                self.launch(self.items[idx])
            self.pressed = -1
        super(Dock, self).mouseReleaseEvent(e)

    def launch(self, path, source='dock_launch'):
        if isinstance(path, dict) and 'folder' in path:
            from dock_folders import show_folder
            folder = next((item for item in self.cfg['items'] if item.get('path') == path['path']), None)
            if folder:
                show_folder(self, folder, save_config)
            return
        if isinstance(path,dict):entry=path;path=entry['path']
        else:
            matches=[item for item in self.cfg['items'] if item.get('path')==path] if source=='dock_launch' else []
            entry=matches[0] if len(matches)==1 else {'path':path}
        log("启动: " + path)
        if source=='dock_launch':
            try:
                from window_activation import activate_existing
                if activate_existing(entry):
                    from usage_stats import record
                    record(self,source);return True
            except (OSError,ValueError,RuntimeError):log('现有窗口检测失败，沿用正常启动。')
        options={key:entry[key] for key in ('arguments','working_directory','verb','show_command') if entry.get(key)}
        try:
            from external_launch import launch
            launch(path,**options)
        except Exception:
            log("启动失败，尝试 os.startfile: " + traceback.format_exc())
            try:
                from external_launch import startfile
                startfile(path,**options)
            except Exception:
                log("启动彻底失败: " + traceback.format_exc())
                return False
        from usage_stats import record
        record(self,source)
        return True

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)

    def change_page(self, delta):
        if self.page_count <= 1:
            return
        self.page_index = (self.page_index+delta) % self.page_count
        self.cfg["dock_page"] = self.page_index
        save_config(self.cfg, background=True)
        self.mouse_x = self.mouse_smooth = -99999.0
        self.hover_index = self.pressed = self.drag_idx = -1
        self._cancel_folder_hover()
        self._build_items()
        self.reposition()
        self._kick()

    def wheelEvent(self, event):
        if self.page_count > 1:
            self.change_page(1 if event.angleDelta().y() < 0 else -1)
            event.accept()
        else:
            super().wheelEvent(event)

    def dropEvent(self, event):
        if not self.tray or not hasattr(self.tray, 'importer'):
            event.ignore()
            return
        candidates = [{'path': url.toLocalFile()} for url in event.mimeData().urls() if url.isLocalFile()]
        if not candidates:
            event.ignore()
            return
        self.tray.importer.pin(candidates)
        event.setDropAction(Qt.CopyAction)
        event.accept()

    def icon_context_menu(self, idx):
        m = QMenu(self)
        if idx >= 0 and 'folder' in self.items[idx]:
            index = self.page_offset + idx
            m.addAction('打开文件夹').triggered.connect(lambda: self.launch(self.items[idx]))
            def dissolve():
                items = list(self.cfg['items'])
                items[index:index+1] = items[index]['folder']
                self.commit_folder_items(items, save_config)
            from dock_folders import rename_folder
            m.addAction('重命名文件夹…').triggered.connect(lambda: rename_folder(self, self.cfg['items'][index], save_config))
            m.addAction('解散文件夹').triggered.connect(dissolve)
            m.addSeparator()
        elif idx >= 0 and not self.items[idx].get("sep"):
            it = self.items[idx]
            a = QAction("打开 " + it["name"], m)
            a.triggered.connect(lambda _=False, entry=dict(it): self.launch(entry))
            m.addAction(a)
            m.addAction('图标设置…').triggered.connect(lambda _=False, index=self.page_offset+idx: self.edit_icon(index))
            m.addAction('移除').triggered.connect(lambda _=False, index=self.page_offset+idx, entry=dict(self.cfg['items'][self.page_offset+idx]): self.remove_icon(index, entry))
            m.addSeparator()
        if self.tray:
            if 0<=idx<len(self.items) and self.items[idx].get('sep'):
                snapshot=[dict(item) for item in self.cfg['items']]
                index=self.page_offset+idx
                m.addAction('移除此分隔符').triggered.connect(lambda checked=False:self.tray.remove_separator(index,snapshot));m.addSeparator()
            from tray_menu import common_actions
            insert_at=self.page_offset+idx+1 if 0<=idx<len(self.items) else None
            common_actions(m,self.tray,dock_context=True,insert_at=insert_at)
        return m

    def edit_icon(self, index):
        from icon_settings import IconSettings
        dialog = IconSettings(self, index)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.show()

    def remove_icon(self, index, entry):
        # Guard against a reorder while the context menu was open.
        if 0 <= index < len(self.cfg['items']) and self.cfg['items'][index] == entry:
            items = [dict(item) for item in self.cfg['items']]
            del items[index]
            self.tray.importer.apply_items(items)

    def contextMenuEvent(self, e):
        index=self._hit(e.pos())
        if index<0:
            x,y=float(e.pos().x()),float(e.pos().y())
            for i,rect in enumerate(self.rects):
                if not rect[4] or abs(x-rect[0])>max(7,rect[1]/2):continue
                by,h=rect[3],rect[2]
                hit=(by-6<=y<=by+h+10) if self.bump_down() else (by-h-10<=y<=by+6)
                if hit:index=i;break
        menu = self.icon_context_menu(index)
        menu.exec_(e.globalPos())
        menu.deleteLater()

    # ---------------- 绘制 ----------------
    from liquid_glass import _stop_alpha
    _stop_alpha = staticmethod(_stop_alpha)

    def merged_grad_stops(self, colors):
        from liquid_glass import merged_grad_stops
        return merged_grad_stops(colors)

    def icon_scaled(self, it, size):
        """取"已经缩放到目标尺寸"的图标（按 2 像素一档缓存）。

        每帧都对 256×256 的原始图标做一次平滑缩放很贵；缓存之后大部分帧
        变成 1:1 贴图，只有尺寸跨档时才重新缩一次。
        """
        q = max(4, int(round(size / 2.0)) * 2)
        cache = it.get("_scaled")
        if cache is None:
            cache = {}
            it["_scaled"] = cache
        pm = cache.get(q)
        if pm is not None:
            return pm
        src = it.get('_circle_icon', it.get('pixmap'))
        if src is None or src.isNull():
            return None
        if q == src.width() and q == src.height():
            pm = src                      # 尺寸刚好一样，直接用（省一次缩放）
        else:
            # 一定要缩放到目标尺寸：源图可能比目标小（文件夹图标以前常常只有 40 像素），
            # 直接返回源图的话画出来会又小又偏（是按左上角贴的，不是按格子居中）
            pm = src.scaled(q, q, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        # 缓存满了就淘汰最旧的一个，不要整体清空 ——
        # 整体清空会让那一帧所有图标都重新缩放，滑动时每隔十几帧卡一下（抽搐感来源之一）
        if len(cache) >= 4:
            cache.pop(next(iter(cache)), None)
        cache[q] = pm
        return pm

    def _paint_glass_piece(self, p, path, path_rect, bar, c, tint_a, stops):
        from liquid_glass import paint_liquid_glass
        paint_liquid_glass(self, p, path, path_rect, bar, c, tint_a, stops)

    def paint_dock_surface(self, surface, painter, paths, bar, colors, *, preview_rim=False):
        from liquid_glass import dock_tint_layers, paint_liquid_glass

        tint, opacity = dock_tint_layers(colors, surface.cfg.get('transparency', 40))
        stops = self.merged_grad_stops(colors)
        for path in paths:
            paint_liquid_glass(surface, painter, path, path.boundingRect(), bar, colors, tint, stops,
                               backing_opacity=opacity, dock_rim=surface is self or preview_rim)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)

        bar = self.bar_rect_f()
        damage = e.region()
        c = self.theme_colors()
        from dock_surface_cache import paint_segments
        paint_segments(self, p, damage, bar, c)

        # 悬停时的程序名称：默认画在最上方（图标、拉伸动画的上方），不挡任何东西；
        # 如果 Dock 贴着屏幕顶部，就改画在玻璃条下面，保证看得清。
        if (self.cfg.get("show_name", True) and self.label_alpha > 0.02
                and 0 <= self.label_index < len(self.rects)
                and damage.intersects(QRectF(0,self.label_top_y(bar)-2,self.width(),self.label_height()+4).toAlignedRect())):
            name = self.items[self.label_index]["name"]
            f = QFont("Microsoft YaHei UI", self.font_pt)
            fm = QFontMetrics(f)
            tw = float(fm.width(name) + 24)
            th = self.label_height()
            cx = self.rects[self.label_index][0]
            lx = min(max(cx - tw / 2.0, 4.0), max(4.0, self.width() - tw - 4.0))
            ly = self.label_top_y(bar)
            lab = QRectF(lx, ly, tw, th)
            lp = QPainterPath()
            rad = min(th / 2.0, 9.0 * self.ui_mult)
            lp.addRoundedRect(lab, rad, rad)
            p.save()
            p.setOpacity(self.label_alpha)
            p.fillPath(lp, c["label_bg"])
            lg = QLinearGradient(lab.topLeft(), lab.bottomLeft())
            lg.setColorAt(0.0, QColor(255, 255, 255, 44 if not c["light"] else 120))
            lg.setColorAt(1.0, QColor(255, 255, 255, 8 if not c["light"] else 30))
            p.fillPath(lp, QBrush(lg))
            p.setPen(QPen(c["label_border"], 1.0))
            p.setBrush(Qt.NoBrush)
            p.drawPath(lp)
            p.setFont(f)
            p.setPen(c["label_fg"])
            p.drawText(lab, Qt.AlignCenter, name)
            p.restore()

        slot = getattr(self, '_folder_drop_slot', None)
        if slot is not None and self.rects:
            index = slot - self.page_offset
            if 0 <= index <= len(self.rects):
                left = self.rects[index-1] if index else None
                right = self.rects[index] if index < len(self.rects) else None
                left_edge = left[0] + left[1]/2 if left else bar.left()
                right_edge = right[0] - right[1]/2 if right else bar.right()
                x = (left_edge + right_edge) / 2
                height = min(bar.height() * .66, self.icon_size)
                marker = QRectF(x-2, bar.center().y()-height/2, 4, height)
                p.setPen(QPen(QColor('#e9f7ff'), 1))
                p.setBrush(QColor('#2789e5'))
                p.drawRoundedRect(marker, 2, 2)

        self.extras.paint(p,c,damage)
        if not self.items:
            f = QFont("Microsoft YaHei UI", self.font_pt)
            p.setFont(f)
            p.setPen(self.extras.empty_hint_ink(c))
            p.drawText(self.empty_hint_rect(), Qt.AlignCenter, self.empty_hint())
            return

        # 图标 / 分隔符（点击时弹一下：平时以底边为支点往上弹，贴屏幕顶部时反过来）
        down = self.bump_down()
        dirty = e.rect()
        viewport_height = self.height()
        first, last = dirty.left()-1, dirty.right()+1
        for i, it in enumerate(self.items):
            cx, w, h, by, separator = self.rects[i]
            # A clock tick invalidates only the clock. Include the breathing
            # icon, marker and folder target before skipping a disjoint column.
            reach = .55*w + 5
            if cx+reach < first or cx-reach > last:
                continue
            if not damage.intersects(QRectF(cx-reach,0,2*reach,viewport_height).toAlignedRect()):
                continue
            if separator or it.get("sep"):
                # 分隔符：一根居中的圆头细竖条，长度约为图标区的 44%
                sh = max(9.0, self.icon_size * 0.44)
                swid = max(1.6, self.icon_size * 0.055)
                dc = QColor(c["fg"])
                dc.setAlpha(96 if c["light"] else 120)
                p.setPen(Qt.NoPen)
                p.setBrush(dc)
                cy = (by + self.icon_size / 2.0) if down else (by - self.icon_size / 2.0)
                p.drawRoundedRect(QRectF(cx - swid / 2.0, cy - sh / 2.0, swid, sh),
                                  swid / 2.0, swid / 2.0)
                continue
            if it['path'] == getattr(self, '_folder_landing_path', None):
                continue
            feedback = self.icon_feedback[i]
            rect = feedback.rect(cx,w,h,by,down)
            dw, dh = rect.width(), rect.height()
            selected = self.selected_item == ('entry',it['path'])
            if selected or feedback.hover or feedback.release:
                paint_contact(p, rect, by, down, c, feedback, selected)
            if i == self.folder_candidate and i != self.folder_hover:
                p.setPen(QPen(QColor(90, 160, 215, 160), 1, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), 9, 9)
            if i == self.folder_hover:
                p.setPen(QPen(QColor('#2789e5'), 2))
                p.setBrush(QColor(65, 155, 237, 80))
                p.drawRoundedRect(rect.adjusted(-4, -4, 4, 4), 9, 9)
            # 运行中的小圆点：始终在图标【下方】，而且是先画它、再画图标，
            # 所以它的层级低于图标 —— 图标放大盖过来时会挡住圆点，而不是压在图标上面。
            if self.cfg["running_dots"] and it["exe"] and it["exe"] in self.running:
                dot = max(3.0, self.icon_size * 0.075)
                dc = QColor(c["fg"])
                dc.setAlpha(210)
                p.setPen(Qt.NoPen)
                p.setBrush(dc)
                if down:
                    # 贴屏幕顶部时图标是从上边缘向下长的，点放在"静止时图标的下边"
                    dy = by + self.icon_size + dot * 1.4
                else:
                    dy = by + dot * 1.6
                p.drawEllipse(QPointF(cx, dy), dot, dot)
            reflected=it.get('_reflected') if self.cfg.get('dock_reflections',True) else None
            pm = reflected if reflected is not None else self.icon_scaled(it, dw)
            # One precomposed image replaces the original draw; no reflection work
            # or extra drawPixmap call is performed by the paint/animation path.
            if reflected is not None:rect.setHeight(rect.height()*(1+it['_reflection_ratio']))
            if pm is None:
                pass
            elif c.get("tile") and '_circle_icon' not in it and 'folder' not in it:
                # 雾透模式：图标坐在一块白色圆角底板上（iOS 那种观感）
                tile_r = dw * float(c.get("tile_radius", 0.30))
                tile = QRectF(rect)
                # 柔和投影：先画一块略深、往下偏一点的圆角块
                p.setPen(Qt.NoPen)
                p.setBrush(c["tile_shadow"])
                p.drawRoundedRect(tile.adjusted(dw * 0.02, dh * 0.045,
                                                -dw * 0.02, dh * 0.045),
                                  tile_r, tile_r)
                p.setBrush(c["tile_color"])
                p.drawRoundedRect(tile, tile_r, tile_r)
                # 原图标按比例缩小画在底板正中
                k = float(c.get("tile_icon", 0.60))
                iw = dw * k
                ih = dh * k
                p.drawPixmap(QRectF(tile.center().x() - iw / 2.0,
                                    tile.center().y() - ih / 2.0, iw, ih),
                             pm, QRectF(pm.rect()))
            else:
                # 按精确矩形缩放绘制（缓存图只是"接近目标尺寸"的中间图）。
                # 不能直接 1:1 贴：缓存是按 2 像素分档的，直接贴会让图标尺寸
                # 一跳一跳地变（鼠标滑动时看起来就是"抽搐"）。
                p.drawPixmap(rect, pm, QRectF(pm.rect()))

    # ---------------- 背景模糊（自己实现的真毛玻璃） ----------------
    def _capture_behind(self):
        """Read the wallpaper region currently under the Dock."""
        from glass_capture import capture_behind,surface_windows
        pixmap=capture_behind(self,surface_windows(self))
        return pixmap,pixmap is not None

    def blur_divisor(self):
        """Material blur radius in logical pixels."""
        try:
            from liquid_glass import material_blur
            return material_blur(int(self.cfg.get("blur_px", 6)),self.cfg.get("dock_material","liquid"))
        except Exception:
            return 6

    def refresh_backdrop(self):
        """Sample wallpaper and prepare a smooth native-resolution backdrop."""
        if self.preview:
            return
        if not self.cfg["glass"] or self.cfg.get('clear_background', False) or self.cfg.get('dock_material') in ('clear','solid'):
            # 关掉毛玻璃：完全不抓屏，直接用半透明底色
            self.blur_timer.stop()
            if self.backdrop is not None:
                self.backdrop = None
                self.update()
            return
        layout=getattr(getattr(self.tray,'runtime',None),'layout',None)
        if layout and (layout.pending or layout.applying):
            return
        from glass_capture import backdrop_key
        key=backdrop_key(self,self.blur_divisor())
        if key is not None and key==getattr(self,'_backdrop_key',None) and self.backdrop is not None:return
        pm, ok = self._capture_behind()
        if not ok:
            if self.backdrop_ok is not False:
                self.backdrop_ok = False
                log("无法读取当前位置的壁纸，玻璃材质使用半透明底色和边缘反光")
            self.backdrop = None
            self.update()
            return
        if pm is None or pm.isNull():
            return
        self.backdrop_ok = True
        try:
            from glass_capture import smooth_backdrop
            self.backdrop=smooth_backdrop(pm,self.blur_divisor())
            self._backdrop_key=key
        except Exception:
            log("模糊处理失败: " + traceback.format_exc())
            return
        self.update()

    def start_backdrop(self):
        if self.cfg.get('clear_background', False) or self.cfg.get('dock_material') in ('clear','solid'):
            self.blur_timer.stop()
            self.backdrop = None
            return
        if self.preview:
            return
        mode = str(self.cfg.get("blur_mode", "smart"))
        self.blur_timer.setInterval(BLUR_INTERVAL.get(mode, BLUR_INTERVAL["smart"]))
        if not self._logged_once:
            self._logged_once = True
            try:
                scr = QGuiApplication.primaryScreen()
                try:
                    dpi_sys = int(user32.GetDpiForSystem())
                except Exception:
                    dpi_sys = -1
                try:
                    dpi_win = int(user32.GetDpiForWindow(wintypes.HWND(int(self.winId()))))
                except Exception:
                    dpi_win = -1
                log("屏幕=%dx%d 可用=%dx%d 缩放=%s 系统DPI=%d 窗口DPI=%d 倍率=%.2f 图标=%d 窗口=%dx%d 位置=(%d,%d) 毛玻璃=%s 层级=%s 抓取=%s"
                    % (scr.geometry().width(), scr.geometry().height(),
                       scr.availableGeometry().width(), scr.availableGeometry().height(),
                       scr.devicePixelRatio(), dpi_sys, dpi_win, self.ui_mult, self.icon_size,
                       self.width(), self.height(), self.x(), self.y(), self.cfg["glass"],
                       self.cfg.get("layer", "bottom"), mode))
            except Exception:
                pass
        if not self.cfg["glass"]:
            self.backdrop = None
            self.blur_timer.stop()
            self.update()
            return
        self.refresh_backdrop()
        if mode == "off":
            # "停止抓取"：只抓这一次，之后一次都不再抓。
            # Dock 在桌面层，背后永远只有壁纸，所以这一张画面可以一直用下去。
            self.blur_timer.stop()
        elif self.backdrop_ok and not self.blur_timer.isActive():
            self.blur_timer.start()

    def sync_background_polling(self, refresh=False):
        runtime = getattr(self.tray, 'runtime', None) if self.tray else None
        enabled = (self.isVisible() and not self.preview
                   and not getattr(runtime, 'game_active', False))
        if enabled:
            if not self.geo_timer.isActive(): self.geo_timer.start(2500)
            if self.cfg['running_dots']:
                starting = not self.proc_timer.isActive()
                if starting: self.proc_timer.start(8000)
                if refresh or starting: self.refresh_running()
            else:
                self.proc_timer.stop()
                self.running = set()
        else:
            self.proc_timer.stop()
            self.geo_timer.stop()

    def showEvent(self, e):
        super(Dock, self).showEvent(e)
        self.sync_background_polling(refresh=True)
        self.extras.prepare(self.items)
        self.extras.sync_clock()
        self.apply_layer()
        # Wallpaper sampling does not need a visible desktop frame. Prepare it
        # before the first paint instead of swapping backgrounds 50 ms later.
        self.start_backdrop()
        QTimer.singleShot(0,self.apply_layer)
        QTimer.singleShot(250,self.apply_layer)
        QTimer.singleShot(1000,self.apply_layer)

    def hideEvent(self, e):
        self._backdrop_pending = False
        self._motion_parts = None
        self._shelf_cache = None
        self.proc_timer.stop()
        self.geo_timer.stop()
        self.timer.stop()
        self._cancel_folder_hover()
        self.blur_timer.stop()
        self.extras.clock.stop()
        self.extras.clock_sample.stop()
        if self.extras.app_search:self.extras.app_search.close()
        self.backdrop=None
        for item in self.items:
            for key in ('_scaled','_reflected','_reflection_key','_reflection_ratio'):item.pop(key,None)
        self.icons.clear()
        super(Dock, self).hideEvent(e)

    def closeEvent(self, e):
        # Session shutdown must not turn a temporary native hide into user intent.
        if QApplication.instance().isSavingSession() or getattr(getattr(self.tray,'runtime',None),'session_ending',False):
            e.accept();return
        # 关闭 Dock 窗口 = 退出整个程序
        try:
            QApplication.instance().quit()
        except Exception:
            pass
        super(Dock, self).closeEvent(e)

    def reload(self, *, refresh_backdrop=True):
        self.base_icon = int(self.cfg["icon_size"])
        self.ui_mult = self._ui_mult()
        self.icon_size = self._scaled(self.base_icon)
        self.font_pt = max(5, int(round(9 * self.ui_mult * getattr(self,'display_scale',1.0))))
        self.pad_x = int(self.icon_size * 0.36)
        self.pad_y = int(self.icon_size * 0.34)
        self._build_items()
        self.reposition()
        if refresh_backdrop:
            self.start_backdrop()
        self.extras.sync_clock()
        self.sync_background_polling()
        self._kick()

    def refresh_geometry(self):
        """只重新算尺寸和位置（比如开关名称显示、开关隔断时布局变了）。

        reposition() 内部已经会算好位置、调整窗口大小并重算图标坐标，
        这里不用再重复一遍。
        """
        self._compute_split_flags()
        self.reposition()
        self.start_backdrop()
        self._kick()


# ----------------------------------------------------------------------------
# 托盘图标
# ----------------------------------------------------------------------------
_TRAY_ICON_CACHE = []


def make_tray_icon(size=64):
    """托盘图标：优先用程序目录里的 dock.ico（软件图标），拿不到就自己画一个。"""
    if _TRAY_ICON_CACHE:
        return _TRAY_ICON_CACHE[0]
    icon = None
    try:
        p = os.path.join(getattr(sys, "_MEIPASS", APP_DIR), "assets", "dock.ico")
        if os.path.exists(p):
            ic = QIcon(p)
            if not ic.isNull():
                icon = ic
    except Exception:
        icon = None
    if icon is None:
        # 打包成 exe 后如果没带 ico 文件，就从 exe 自身把图标抠出来
        try:
            if IS_FROZEN:
                pm = IconProvider().get(SCRIPT_PATH, 128)
                if pm is not None and not pm.isNull():
                    icon = QIcon(pm)
        except Exception:
            icon = None
    if icon is None:
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(2, 2, size - 4, size - 4)
        path = QPainterPath()
        path.addRoundedRect(r, size * 0.28, size * 0.28)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0.0, QColor(110, 195, 255))
        g.setColorAt(1.0, QColor(178, 140, 255))
        p.fillPath(path, QBrush(g))
        p.setPen(QPen(QColor(255, 255, 255, 190), 2))
        p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 235))
        d = size * 0.11
        for i in (-1, 0, 1):
            p.drawEllipse(QPointF(size / 2.0 + i * size * 0.26, size / 2.0), d, d)
        p.end()
        icon = QIcon(pm)
    _TRAY_ICON_CACHE.append(icon)
    return icon


class DockTray(QSystemTrayIcon):
    def __init__(self, dock):
        super(DockTray, self).__init__(make_tray_icon())
        self.dock = dock
        self.cfg = dock.cfg
        set_lang(self.cfg.get("lang", "zh"))     # 按配置设好界面语言
        from tray_menu import TrayContextMenu
        self.menu = TrayContextMenu()
        self.setContextMenu(self.menu)
        self.menu.aboutToShow.connect(self.rebuild)
        self.activated.connect(self._activated)
        self.setToolTip(APP_TITLE + " —— 右键管理图标")

    def _activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.menu.popup(QCursor.pos())

    # ---------- 菜单 ----------
    def rebuild(self):
        from tray_menu import rebuild
        rebuild(self)

    def _show_dock(self):
        self.dock.reposition()
        self.dock.show()
        self.dock.apply_layer()
        self.dock.start_backdrop()

    def show_settings(self):
        from usage_stats import record
        record(self.dock,'settings_open')
        budget = getattr(getattr(self, 'runtime', None), 'memory_budget', None)
        dialog = getattr(self, 'settings_dialog', None)
        if budget and dialog is None:
            budget.prepare_settings()
        if hasattr(self, 'runtime'):
            self.runtime.settings_open = True
        if not hasattr(self, 'settings_dialog'):
            from settings_dialog import SettingsDialog
            # Use this module's globals even when launched as the frozen __main__.
            self.settings_dialog = SettingsDialog(self, sys.modules[__name__], start_home=hasattr(self, "runtime"))
        if hasattr(self, 'runtime') and not getattr(self.settings_dialog, '_runtime_bound', False):
            self.settings_dialog.finished.connect(lambda _: self.runtime.settings_closed())
            self.settings_dialog.finished.connect(self.settings_dialog.after_close)
            self.settings_dialog._runtime_bound = True
        if self.settings_dialog.isVisible() and not self.settings_dialog.isMinimized():
            self.settings_dialog.raise_()
            self.settings_dialog.activateWindow()
        else:
            self.settings_dialog.reveal()

    def add_icons(self):
        from batch_import import choose_pin_paths
        from ui_style import menu_heading
        menu = QMenu(self.dock)
        menu_heading(menu, T('快捷映射 · 原文件保留'))
        for kind, title in [('app', '添加应用…'), ('file', '添加文件…'), ('folder', '添加文件夹…')]:
            menu.addAction(T(title)).setData(kind)
        selected = menu.exec_(QCursor.pos())
        kind = selected.data() if selected else None
        menu.deleteLater()
        if not kind:
            return
        importer = getattr(self, 'importer', None)
        start = next(iter(start_menu_dirs()), '') if kind == 'app' else getattr(importer, 'last_directory', '')
        files = choose_pin_paths(self.dock, kind, start, T)
        if not files:
            return
        if importer:
            if kind != 'app':
                importer.last_directory = os.path.dirname(files[0])
            importer.pin([{'path': f} for f in files])
            self.runtime.set_dock_visible(True) if hasattr(self,'runtime') else self._show_dock()
            return
        from app_catalog import merge_items
        items, added, _, _ = merge_items(self.cfg['items'], [{'path': f} for f in files])
        if not self.dock.commit_folder_items(items, save_config): return
        self.runtime.set_dock_visible(True) if hasattr(self,'runtime') else self._show_dock()
        if added:
            self.showMessage(APP_TITLE, T("已添加 %d 个图标到 Dock") % added, make_tray_icon(), 2000)

    def add_separator(self,index=None):
        items=[dict(item) for item in self.cfg['items']]
        slot=max(0,min(len(items),index)) if type(index) is int else len(items)
        items.insert(slot,{'sep':True})
        if self.importer.apply_items(items):
            self.runtime.set_dock_visible(True) if hasattr(self,'runtime') else self._show_dock()

    def remove_separator(self,index=None,snapshot=None):
        current=self.cfg['items']
        if snapshot is not None and current!=snapshot:
            self.showMessage(APP_TITLE,'Dock 列表已变化，请重新打开菜单后操作。',self.icon(),3000);return False
        if index is None:items=[dict(item) for item in current if not item.get('sep')]
        elif type(index) is int and 0<=index<len(current) and current[index].get('sep'):
            items=[dict(item) for i,item in enumerate(current) if i!=index]
        else:return False
        return self.importer.apply_items(items)

    def remove_index(self, idx):
        if type(idx) is not int or not 0 <= idx < len(self.cfg['items']): return False
        items = list(self.cfg['items']); del items[idx]
        return self.dock.commit_folder_items(items, save_config)

    def set_icon_size(self, px):
        self.cfg["icon_size"] = int(px)
        save_config(self.cfg, background=True)
        self.dock.reload()

    def set_bump(self, key):
        from settings_effects import save_changes
        return save_changes(self, sys.modules[__name__], {'bump_level': str(key)})

    def set_language(self, val):
        self.cfg["lang"] = "en" if str(val) == "en" else "zh"
        save_config(self.cfg, background=True)
        set_lang(self.cfg["lang"])
        self.dock.update()                # Dock 上的提示文字也跟着换

    def set_blur(self, val):
        self.cfg["blur_px"] = int(val)
        save_config(self.cfg, background=True)
        self.dock.refresh_backdrop()      # 立刻按新的模糊程度重抓一次

    def ask_blur(self):
        cur = int(self.cfg.get("blur_px", 6))
        val, ok = QInputDialog.getInt(
            None, APP_TITLE,
            T("毛玻璃模糊强度：\n（0 ~ 30，0 为不模糊）"),
            cur, 0, 30, 1)
        if ok:
            self.set_blur(val)

    def set_transparency(self, val):
        self.cfg["transparency"] = int(val)
        save_config(self.cfg, background=True)
        self.dock.update()

    def set_theme(self, val):
        self.cfg["theme"] = val
        save_config(self.cfg, background=True)
        if val == "auto":
            self.dock._sys_light = system_is_light()
        from ui_style import apply_theme
        apply_theme(QApplication.instance(), self.dock.is_light())
        self.dock.update()
        runtime = getattr(self, 'runtime', None)
        if runtime and runtime.resources.ai_tray:
            runtime.resources.ai_tray.refresh()

    def set_layer(self, val):
        self.cfg["layer"] = val
        save_config(self.cfg, background=True)
        self.dock.apply_layer()

    def set_position(self, val):
        if val == "custom":
            self.ask_custom_position()
            return
        self.cfg["position"] = val
        save_config(self.cfg, background=True)
        self.dock.reposition()
        self.dock.refresh_backdrop()      # 换了位置，背后的画面也要重抓一次

    def ask_custom_position(self):
        cur = int(self.cfg.get("custom_bottom", 200))
        val, ok = QInputDialog.getInt(
            None, APP_TITLE,
            T("玻璃条距离屏幕底部多少像素？\n（Dock 始终水平居中，数字越大越往上）"),
            cur, 0, 2000, 5)
        if not ok:
            return
        self.cfg["custom_bottom"] = int(val)
        self.cfg["position"] = "custom"
        save_config(self.cfg, background=True)
        self.dock.reposition()
        self.dock.refresh_backdrop()      # 换了位置，背后的画面也要重抓一次

    def set_blur_mode(self, val):
        self.cfg["blur_mode"] = val
        save_config(self.cfg, background=True)
        self.dock.start_backdrop()

    def refresh_now(self):
        self.dock.refresh_backdrop()

    def custom_icon_size(self):
        cur = int(self.cfg["icon_size"])
        val, ok = QInputDialog.getInt(
            None, APP_TITLE,
            T("请输入图标像素大小：\n（建议 32 ~ 160，数字越大图标越大）"),
            cur, 20, 256, 1)
        if ok:
            self.set_icon_size(val)

    def set_flag(self, key, value, glass=False, running=False, geometry=False):
        self.cfg[key] = bool(value)
        save_config(self.cfg, background=True)
        if glass:
            self.dock.start_backdrop()
        if running:
            self.dock.refresh_running()
        if geometry:
            self.dock.refresh_geometry()
        self.dock.update()

    def toggle_autostart(self, value):
        ok = set_autostart(bool(value))
        self.cfg["autostart"] = bool(value)
        save_config(self.cfg)
        if ok:
            self.showMessage(APP_TITLE,
                             T("已开启开机自启动") if value else T("已取消开机自启动"),
                             make_tray_icon(), 2000)
        else:
            QMessageBox.warning(None, APP_TITLE, T("设置失败，请查看日志：\n") + LOG_PATH)

    def open_readme(self):
        for name in ("使用说明.txt", "使用说明.md"):
            p = os.path.join(APP_DIR, name)
            if os.path.exists(p):
                from external_launch import startfile
                startfile(p)
                return
        QMessageBox.information(None, APP_TITLE, "将应用或快捷方式拖入 Dock，或右键打开应用批量管理、设置。桌面卡片可在设置中开启。")


# ----------------------------------------------------------------------------
# 预览模式（用于截图检查外观，不影响正常使用）
# ----------------------------------------------------------------------------
def run_preview(out_path, hover_index=None, size_px=None):
    app = QApplication(sys.argv)
    cfg = load_config()
    if not cfg["items"]:
        demo = []
        for p in (r"C:\Windows\explorer.exe", r"C:\Windows\system32\notepad.exe",
                  r"C:\Windows\system32\mspaint.exe", r"C:\Windows\system32\calc.exe",
                  r"C:\Windows\system32\cmd.exe", r"C:\Windows\system32\mstsc.exe",
                  r"C:\Windows\system32\control.exe"):
            if os.path.exists(p):
                demo.append({"path": p, "name": os.path.splitext(os.path.basename(p))[0]})
        cfg["items"] = demo
    if size_px:
        cfg["icon_size"] = int(size_px)
    dock = Dock(cfg, None, preview=True)
    dock.show()
    app.processEvents()
    if hover_index is not None and 0 <= hover_index < len(dock.items):
        cx = dock.rects[hover_index][0]
        dock.mouse_x = cx
        dock.mouse_smooth = cx
        dock.stretch = 1.0
        dock.stretch_target = 1.0
        dock.spec_x = cx
        dock.spec_alpha = 1.0
        dock.spec_target = 1.0
        dock.hover_index = hover_index
        dock._recalc()
        dock.cur = list(dock.tgt)
        dock._layout()
    app.processEvents()

    # 造一个假的桌面背景，方便看毛玻璃质感
    W, H = 1400, 460
    bg = QImage(W, H, QImage.Format_ARGB32)
    bp = QPainter(bg)
    bp.setRenderHint(QPainter.Antialiasing, True)
    g = QLinearGradient(0, 0, W, H)
    g.setColorAt(0.0, QColor(28, 42, 92))
    g.setColorAt(0.45, QColor(96, 74, 150))
    g.setColorAt(0.75, QColor(196, 108, 140))
    g.setColorAt(1.0, QColor(240, 176, 120))
    bp.fillRect(0, 0, W, H, QBrush(g))
    bp.setBrush(QColor(255, 255, 255, 26))
    bp.setPen(Qt.NoPen)
    for i in range(9):
        bp.drawEllipse(QPointF(W * (0.08 + i * 0.11), H * (0.25 + 0.4 * math.sin(i))), 90, 90)
    bp.end()

    pm = QPixmap(dock.size())
    pm.fill(Qt.transparent)
    dock.render(pm)
    out = QImage(W, H, QImage.Format_ARGB32)
    out.fill(Qt.transparent)
    op = QPainter(out)
    op.drawImage(0, 0, bg)
    x = (W - pm.width()) // 2
    y = H - 46 - pm.height()
    op.drawPixmap(x, y, pm)
    op.end()
    out.save(out_path)
    print("预览已保存:", out_path, "尺寸:", pm.width(), "x", pm.height())
    return 0


# ----------------------------------------------------------------------------
# 主程序
# ----------------------------------------------------------------------------
def main():
    args = sys.argv[1:]
    if args == ['--remove-startup']:
        from startup_service import remove_owned
        remove_owned(sys.modules[__name__])
        return 0
    if '--memory-profile' in args:
        from configured_memory_runner import main as profile_memory
        return profile_memory()
    probe = None
    if '--startup-test' in args:
        from startup_probe import StartupProbe
        probe = StartupProbe(args, sys.modules[__name__])

    if '--clipboard-test' in args:
        from clipboard_tests import run
        return run(args[args.index('--clipboard-test')+1])

    if '--runtime-check' in args:
        from current_ui_tests import run
        return run(args[args.index('--runtime-check')+1])

    if '--self-test' in args:
        from smoke_test import run
        return run(args[args.index('--self-test') + 1])

    if "--stop" in args:
        try:
            user32.FindWindowW.restype = wintypes.HWND
            user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
            user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            hwnd = user32.FindWindowW(None, APP_TITLE)
            if hwnd:
                user32.PostMessageW(hwnd, 0x0010, 0, 0)   # WM_CLOSE
                print("已通知 Dock 退出。")
            else:
                print("没有找到正在运行的 Dock。")
        except Exception:
            print("退出失败：" + traceback.format_exc())
        return 0

    if "--reset" in args:
        cfg = load_config()
        cfg["items"] = []
        save_config(cfg)
        print("已清空 Dock 上固定的图标。")
        return 0

    if "--preview" in args:
        i = args.index("--preview")
        out = args[i + 1] if len(args) > i + 1 else "preview.png"
        hover = None
        if "--hover" in args:
            try:
                hover = int(args[args.index("--hover") + 1])
            except Exception:
                hover = None
        size_px = None
        if "--size" in args:
            try:
                size_px = int(args[args.index("--size") + 1])
            except Exception:
                size_px = None
        return run_preview(out, hover, size_px)

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)   # 关掉窗口不退出，常驻托盘
    app.setApplicationName(APP_TITLE)

    # 只允许运行一个实例
    shm = QSharedMemory(COMPAT_NAME + (('_test_'+os.environ['FISHDOCK_TEST_DESKTOP']) if probe else "_single_instance"))
    if not shm.create(1):
        if "--autostart" in args: return 0
        cfg0 = load_config()
        set_lang(cfg0.get("lang", "zh"))
        user32.FindWindowW.restype = wintypes.HWND
        user32.PostMessageW.argtypes = [wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
        handle = user32.FindWindowW(None,APP_TITLE)
        if handle and user32.PostMessageW(handle,WM_OPEN_SETTINGS,0,0): return 0
        QMessageBox.information(None,APP_TITLE,'大肥鱼Dock 已在运行，请从 Dock 右键进入设置。')
        return 0

    if not probe:
        migrate_legacy()          # 从旧名字迁移配置 + 清理旧自启动项
        from component_traces import recover_traces
        recover_traces(log)       # 仅由持有单实例锁的主进程处理
    cfg = load_config()
    set_lang(cfg.get("lang", "zh"))

    state = {}

    def initialize():
        from platform_services import set_priority
        priority=cfg['startup_priority']
        # Honour low priority during logon. Apply an above-normal priority
        # only after Dock has restored its own windows.
        set_priority('normal' if '--autostart' in args and priority=='high' else priority)
        dock = Dock(cfg, preview=bool(probe and probe.fresh))
        tray = DockTray(dock)
        dock.tray = tray
        from batch_import import BatchImporter
        tray.importer = BatchImporter(dock, tray, save_config, log)
        from ui_style import apply_theme
        apply_theme(app, dock.is_light())
        tray.setVisible(not cfg['hide_tray'])
        if cfg.get('dock_visible', True):
            dock.show()
        from runtime_controller import RuntimeController
        tray.runtime = RuntimeController(dock, tray, sys.modules[__name__], from_logon='--autostart' in args,
                                         startup_ready=complete_startup)
        dock.winId()  # A hidden instance still needs its settings-wake HWND.
        state.update(dock=dock, tray=tray, runtime=tray.runtime)

    def finish_startup():
        if probe or state.get('closing'):
            return
        state['runtime'].start_pawnio()
        if not cfg.get('autostart') or '--scheduled-startup' in args:
            return
        from startup_service import set_enabled
        QTimer.singleShot(250, lambda: not state.get('closing') and cfg.get('autostart') and
                          set_enabled(sys.modules[__name__], True, automatic=True))

    def animation_closed():
        state.pop('startup_animation', None)
        # Scheduler and registry calls can wait until the animation is gone.
        finish_startup()

    def complete_startup():
        if state.get('closing') or state['runtime'].closed:return
        if cfg['check_updates_on_start']:
            QTimer.singleShot(2000, state['runtime'].updater.check)
        log('启动完成，共 %d 个入口' % len(cfg['items']))
        if cfg['startup_animation']:
            from startup_animation import StartupAnimation
            animation = state['startup_animation'] = StartupAnimation(cfg['startup_animation_style'], cfg['lang'])
            animation.destroyed.connect(animation_closed)
            animation.play()
        else:
            finish_startup()
        if probe:
            QTimer.singleShot(200, lambda: probe.complete(state))

    delay_ms = cfg['startup_delay']*1000 if '--autostart' in args else 0
    QTimer.singleShot(delay_ms, initialize)
    try:
        return app.exec_()
    finally:
        state['closing'] = True
        if state.get('startup_animation'): state['startup_animation'].close()
        if state.get('runtime'): state['runtime'].close()
        if state.get('tray') and getattr(state['tray'], 'importer', None): state['tray'].importer.close()
        from ui_style import shutdown_ui
        shutdown_ui(app)


if __name__ == "__main__":
    sys.exit(main())
