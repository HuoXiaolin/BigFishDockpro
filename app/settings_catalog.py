"""Settings navigation and searchable field definitions without Qt widgets."""
from panel_preferences import FOLD_SIZE_RANGE
from face_moods import mood_choices
from grok_face_model import OPTIONS as GROK_OPTIONS

APPEARANCE, COLLECTION, APPS, RUNNING, UPDATES, USAGE, ABOUT, TASKBAR, WIDGETS, CAPSULES, DATA = range(11)
START_MENU, NOTIFICATIONS, CURSORS = 11, 12, 13
INTERACTION, VISUALS = 14, 15
PAGES = ('Dock 外观与停靠', '桌面卡片与收纳', '应用与文件入口', '启动与运行', '更新设置', '使用统计',
         '关于', '任务栏', '时钟、日历与便签', '灵动与闪念胶囊', '数据与备份', '开始菜单', '通知面板', '鼠标样式',
         '全局显示与交互', '图片、频谱与水印')
PAGE_SYMBOLS = ('palette', 'panels', 'apps', 'startup', 'update', 'size', 'info',
                'position', 'calendar', 'wave', 'notes', 'apps', 'calendar', 'cursor', 'position', 'palette')
PAGE_GROUPS = (
    ('Dock 栏', (APPEARANCE, APPS)),
    ('桌面组件', (INTERACTION, CAPSULES, COLLECTION, WIDGETS, VISUALS)),
    ('Windows 界面', (TASKBAR, START_MENU, NOTIFICATIONS, CURSORS)),
    ('运行与维护', (RUNNING, DATA, USAGE, UPDATES, ABOUT)),
)
PAGE_TARGETS = {'@usage': USAGE, '@taskbar': TASKBAR, '@widgets': WIDGETS, '@capsules': CAPSULES, '@data': DATA,
                '@start': START_MENU, '@notifications': NOTIFICATIONS, '@cursors': CURSORS, '@interaction': INTERACTION,
                '@visuals': VISUALS, '@dock': APPEARANCE, '@apps': APPS, '@collection': COLLECTION, '@running': RUNNING,
                '@updates': UPDATES, '@about': ABOUT}


ALT_PASSTHROUGH_LABEL = '按住 Alt 临时解除鼠标穿透'


def field_catalog(api, cfg):
    from appearance_presets import APPEARANCE_SOURCES, BACKDROP_MODES, COLOR_MODES, MATERIALS, material_choices
    from appearance_presets import CONTENT_MODES
    from card_design import DESIGNS
    from flash_data import COLORS, PALETTES
    from settings_layout import MODES as SIZE_MODES
    from sticky_notes_store import STYLES
    from taskbar_appearance import MODES
    from taskbar_text import MODES as TEXT_MODES
    from feature_config import DOCK_ICON_SHAPES, SPECTRUM_COLOR_MODES, SPECTRUM_STYLES, STARTUP_ANIMATION_STYLES
    from feature_config import WATERMARK_LAYERS, WATERMARK_MODES, WATERMARK_POSITIONS, WATERMARK_RANGES
    from resource_options import FACE_SWITCH_RANGE, RUNNER_ANIMALS, RUNNER_METRICS, RUNNER_SPEEDS
    from shell_appearance_model import catalog as shell_catalog

    return {
        **shell_catalog(START_MENU, NOTIFICATIONS),
        'dock_material': (0, '材质', 'combo', material_choices(cfg['dock_material'])),
        'theme': (0, '明暗模式', 'combo', COLOR_MODES),
        'theme_color': (0, '主题色', 'color', None),
        'adaptive_text_material': (0, '自动配色优先考虑材质', 'check', None),
        'dock_highlight': (0, '高光（%）', 'number', (0, 100)),
        'transparency': (0, '不透明度（%）', 'number', (0, 100)),
        'blur_px': (0, '模糊强度', 'number', (0, 30)),
        'icon_size': (0, '图标大小（像素）', 'number', (20, 256)),
        'dock_icon_shape': (0, '图标形状', 'combo', DOCK_ICON_SHAPES),
        'glass': (0, '背景模糊', 'check', None),
        'clear_background': (0, '背景全透明', 'check', None),
        'blur_mode': (0, '壁纸取样刷新', 'combo', api.BLUR_MODES),
        'magnify': (0, '悬停放大图标', 'check', None),
        'motion_enabled': (0, '交互柔光动效', 'check', None),
        'bump_level': (0, '拉伸鼓包', 'combo', [(title, key) for key, title, _ in api.BUMP_LEVELS]),
        'position': (0, '停靠位置', 'combo', api.POSITIONS),
        'custom_bottom': (0, '自定义距底部（像素）', 'number', (0, 2000)),
        'bottom_margin': (0, '边缘距离（像素）', 'number', (0, 200)),
        'layer': (0, 'Dock 自定义层级', 'combo', api.LAYERS),
        'desktop_layer_mode': (INTERACTION, '全局层级', 'combo', [('各组件自定义','custom'),('置顶','top'),('置底','bottom')]),
        'passthrough_mode': (INTERACTION, '全局鼠标穿透', 'combo', [('各组件自定义','custom'),('穿透','all'),('不穿透','none')]),
        'desktop_idle_fade_mode': (INTERACTION, '全局空闲淡化', 'combo', [('各组件自定义','custom'),('全部开启','on'),('全部关闭','off')]),
        'desktop_idle_fade_amount': (INTERACTION, '淡化程度（%）', 'number', (0, 95)),
        'dock_idle_fade': (APPEARANCE, 'Dock 空闲淡化', 'check', None),
        'resource_idle_fade': (CAPSULES, '灵动胶囊空闲淡化', 'check', None),
        'flash_idle_fade': (CAPSULES, '闪念胶囊空闲淡化', 'check', None),
        'clock_idle_fade': (WIDGETS, '时钟空闲淡化', 'check', None),
        'calendar_idle_fade': (WIDGETS, '日历空闲淡化', 'check', None),
        'daily_picture_idle_fade': (VISUALS, '每日图片空闲淡化', 'check', None),
        'watermark_idle_fade': (VISUALS, '文字水印空闲淡化', 'check', None),
        'spectrum_idle_fade': (VISUALS, '音乐频谱空闲淡化', 'check', None),
        'show_name': (0, '悬停时显示应用名称', 'check', None),
        'passthrough_alt_unlock': (INTERACTION, ALT_PASSTHROUGH_LABEL, 'check', None),
        'sep_split': (0, '分隔符切开玻璃背景', 'check', None),
        'lang': (0, '原 Dock 菜单语言', 'combo', [(name, key) for name, key in api.LANGS]),
        'screen_corners': (INTERACTION, '启用屏幕圆角', 'check', None),
        'corner_radius': (INTERACTION, '屏幕圆角半径（像素）', 'number', (0, 120)),
        'taskbar_mode': (TASKBAR, '任务栏效果', 'combo', MODES),
        'taskbar_text_mode': (TASKBAR, '任务栏文字与系统图标', 'combo', TEXT_MODES),
        'taskbar_text_auto': (TASKBAR, '文字随壁纸自动切换黑白色', 'check', None),
        'taskbar_color': (TASKBAR, '任务栏颜色', 'color', None),
        'taskbar_opacity': (TASKBAR, '任务栏不透明度（%）', 'number', (0, 100)),
        'taskbar_blur': (TASKBAR, '任务栏模糊强度', 'number', (0, 50)),
        'resource_tray_runner_enabled': (TASKBAR, '显示托盘小动物', 'check', None),
        'resource_tray_runner_animal': (TASKBAR, '动物形象', 'combo', [(label, value) for value, label in RUNNER_ANIMALS.items()]),
        'resource_tray_runner_metric': (TASKBAR, '监测指标', 'combo', [(label, value) for value, label in RUNNER_METRICS.items()]),
        'resource_tray_runner_device': (TASKBAR, '监测设备', 'combo', ()),
        'resource_tray_runner_speed': (TASKBAR, '奔跑速度', 'combo', [(label, value) for value, label in RUNNER_SPEEDS.items()]),
        'panel_enabled': (1, '显示桌面卡片', 'check', None),
        'desktop_auto_sort': (1, '按文件类型自动分类', 'check', None),
        'panel_content_mode': (1, '文字与方块', 'combo', CONTENT_MODES),
        'daily_picture_content_mode': (VISUALS, '图片卡文字与方块', 'combo', CONTENT_MODES),
        'note_content_mode': (WIDGETS, '便签文字与方块', 'combo', CONTENT_MODES),
        'flash_content_mode': (CAPSULES, '闪念文字与方块', 'combo', CONTENT_MODES),
        'custom_card_content_mode': (WIDGETS, '自定义卡片文字与方块', 'combo', CONTENT_MODES),
        'card_design': (1, '装饰样式', 'combo', DESIGNS),
        'panel_appearance_source': (1, '外观来源', 'combo', APPEARANCE_SOURCES),
        'panel_backdrop_mode': (1, '玻璃背景', 'combo', BACKDROP_MODES),
        'panel_material': (1, '材质', 'combo', material_choices(cfg['panel_material'])),
        'panel_theme': (1, '明暗模式', 'combo', COLOR_MODES),
        'panel_color': (1, '主题色', 'color', None),
        'panel_highlight': (1, '高光（%）', 'number', (0, 100)),
        'panel_opacity': (1, '不透明度（%）', 'number', (0, 100)),
        'panel_blur': (1, '模糊强度', 'number', (0, 30)),
        'panel_layer': (1, '桌面卡片层级', 'combo', [('置底','bottom'),('置顶','top')]),
        'panel_locked': (1, '锁定卡片位置与大小', 'check', None),
        'card_snap': (1, '卡片吸附（屏幕边缘与相邻卡片）', 'check', None),
    'card_edge_hide': (1, '桌面卡片贴边隐藏为光条', 'check', None),
        'card_snap_distance': (1, '吸附距离（像素）', 'number', (2, 64)),
        'panel_auto_hide': (1, '鼠标离开后自动收起', 'check', None),
        'panel_expand_mode': (1, '展开方式', 'combo', [('鼠标移入', 'hover'), ('点击展开', 'click')]),
        'panel_face': (1, '显示小表情（展开与收起均保留）', 'check', None),
        'panel_face_interactive': (1, '表情跟随鼠标与按压互动', 'check', None),
        'panel_face_mood': (1, '表情样式', 'combo', mood_choices()),
        'panel_face_auto_switch': (1, '定时切换表情', 'check', None),
        'panel_face_switch_minutes': (1, '切换间隔（分钟）', 'number', FACE_SWITCH_RANGE),
        'panel_face_scale': (1, '表情大小（%）', 'number', (60, 130)),
        'panel_face_role': (1, '表情角色', 'face_role', None),
        'panel_face_grok_color': (1, 'GrokBot 颜色', 'combo', GROK_OPTIONS['face_grok_color']),
        'panel_face_grok_mood': (1, 'GrokBot 表情', 'combo', GROK_OPTIONS['face_grok_mood']),
        'panel_collapse_style': (1, '收起形状', 'combo', [('胶囊', 'capsule'), ('圆球', 'ball'), ('方条', 'bar')]),
    'panel_capsule_ratio': (1, '胶囊宽度比例（%）', 'number', (30, 100)),
    'panel_ball_diameter': (1, '圆球直径（像素）', 'number', FOLD_SIZE_RANGE),
    'panel_fold_height': (1, '收起栏高度（像素）', 'number', FOLD_SIZE_RANGE),
        'desktop_icon_mode': (1, '桌面图标显示', 'combo', [('桌面与卡片同时显示', 'both'), ('隐藏全部桌面图标', 'hide_all')]),
        'desktop_middle_toggle': (1, '鼠标中键切换桌面图标', 'check', None),
        'clock_enabled': (WIDGETS, '桌面时钟', 'check', None),
        'watermark_enabled': (VISUALS, '显示桌面文字水印', 'check', None),
        'watermark_text': (VISUALS, '水印文字', 'text', None),
        'watermark_color': (VISUALS, '水印颜色', 'color', None),
        'watermark_auto_contrast': (VISUALS, '水印颜色自动适配背景', 'check', None),
        'watermark_size': (VISUALS, '水印字号（像素）', 'number', WATERMARK_RANGES['watermark_size']),
        'watermark_angle': (VISUALS, '旋转角度（°）', 'number', WATERMARK_RANGES['watermark_angle']),
        'watermark_opacity': (VISUALS, '水印不透明度（%）', 'number', WATERMARK_RANGES['watermark_opacity']),
        'watermark_layer': (VISUALS, '水印层级', 'combo', WATERMARK_LAYERS),
        'watermark_mode': (VISUALS, '水印模式', 'combo', WATERMARK_MODES),
        'watermark_position': (VISUALS, '单一位置', 'combo', WATERMARK_POSITIONS),
        'watermark_density': (VISUALS, '平铺密度', 'number', WATERMARK_RANGES['watermark_density']),
        'calendar_enabled': (WIDGETS, '桌面日历', 'check', None),
        'spectrum_enabled': (VISUALS, '桌面音乐频谱', 'check', None),
        'spectrum_style': (VISUALS, '频谱样式', 'combo', SPECTRUM_STYLES),
        'spectrum_appearance_source': (VISUALS, '频谱外观来源', 'combo', APPEARANCE_SOURCES),
        'spectrum_backdrop_mode': (VISUALS, '频谱玻璃背景', 'combo', BACKDROP_MODES),
        'spectrum_layer': (VISUALS, '频谱桌面层级', 'combo', [('置底','bottom'),('置顶','top')]),
        'spectrum_color_mode': (VISUALS, '频谱配色', 'combo', SPECTRUM_COLOR_MODES),
        'spectrum_mono_color': (VISUALS, '频谱单色', 'color', None),
        'daily_picture_enabled': (VISUALS, '桌面每日图片', 'check', None),
        'daily_picture_appearance_source': (VISUALS, '每日图片外观来源', 'combo', APPEARANCE_SOURCES),
        'daily_picture_material': (VISUALS, '每日图片外框材质', 'combo', [('沿用桌面收纳材质','follow'), *MATERIALS]),
        'daily_picture_color': (VISUALS, '每日图片外框颜色', 'color', None),
        'daily_picture_source': (VISUALS, '每日图片来源', 'combo', [('必应每日图片','bing'),('本地图片轮播','local')]),
        'daily_picture_interval': (VISUALS, '本地轮播间隔（秒）', 'number', (5,3600)),
        'notes_enabled': (WIDGETS, '便签卡片', 'check', None),
        'note_appearance_source': (WIDGETS, '新便签外观来源', 'combo', APPEARANCE_SOURCES),
        'note_style': (WIDGETS, '新便签装饰样式', 'combo', STYLES),
        'flash_enabled': (CAPSULES, '显示贴边胶囊', 'check', None),
        'flash_appearance_source': (CAPSULES, '闪念外观来源', 'combo', APPEARANCE_SOURCES),
        'flash_backdrop_mode': (CAPSULES, '闪念玻璃背景', 'combo', BACKDROP_MODES),
        'flash_palette': (CAPSULES, '胶囊配色', 'combo', PALETTES),
        'flash_color': (CAPSULES, '新闪念颜色', 'combo', [(name, key) for key, (name, _) in COLORS.items()]),
        'flash_side': (CAPSULES, '停靠边缘', 'combo', [('右侧', 'right'), ('左侧', 'left')]),
        'flash_edge_hide': (CAPSULES, '贴边隐藏入口，悬停时滑出', 'check', None),
        'flash_drop': (CAPSULES, '拖入选中文字生成闪念', 'check', None),
        'flash_auto_hide': (CAPSULES, '鼠标离开后自动收起', 'check', None),
        'flash_delay': (CAPSULES, '收起延迟（秒）', 'number', (1, 30)),
        'resource_enabled': (CAPSULES, '显示灵动胶囊', 'check', None),
        'resource_taskbar': (TASKBAR, '显示任务栏监控', 'check', None),
        'resource_bt_tray': (CAPSULES, '外设电量托盘图标', 'check', None),
        'resource_ai_tray': (CAPSULES, 'AI 用量托盘图标', 'check', None),
        'reorder': (2, '允许拖动 Dock 图标排序', 'check', None),
        'running_dots': (2, '显示 Dock 应用的运行标记', 'check', None),
        'hide_tray': (3, '隐藏托盘图标', 'check', None),
        'autostart': (3, '开机自动启动', 'check', None),
        'startup_animation': (3, '播放 Dock 启动动画', 'check', None),
        'startup_animation_style': (3, '动画样式', 'combo', STARTUP_ANIMATION_STYLES),
        'startup_priority': (3, '进程优先级', 'combo', [('低（节省后台竞争）', 'low'), ('普通', 'normal'), ('较高（非实时）', 'high')]),
        'startup_delay': (3, '登录后延迟（秒）', 'number', (0, 300)),
        'game_mode': (3, '暂停桌面组件', 'check', None),
        'fullscreen_detection': (3, '全屏自动暂停', 'check', None),
        'check_updates_on_start': (4, '启动时检查更新', 'check', None),
        'update_use_proxy': (4, '使用系统 / 环境代理', 'check', None),
        'update_source': (4, '发布页 / 版本清单地址', 'text', None),
        'dock_reflections': (0, '图标倒影', 'check', None),
        'dock_clock': (0, '时间', 'check', None),
        'dock_clock_seconds': (0, 'Dock 时钟 · 秒数', 'check', None),
        'dock_clock_weekday': (0, 'Dock 时钟 · 星期', 'check', None),
        'dock_clock_lunar': (0, 'Dock 时钟 · 农历', 'check', None),
        'dock_clock_festival': (0, 'Dock 时钟 · 节日', 'check', None),
        'dock_quick_settings': (0, '九宫格', 'check', None),
        'dock_add_button': (0, '＋ 添加', 'check', None),
        'dock_app_search': (0, '应用快搜', 'check', None),
        'card_scale': (1, '卡片整体缩放（%）', 'number', (50,150)),
        'settings_size': (-1, '设置窗口大小', 'combo', SIZE_MODES),
    }


def targets(catalog, runtime=None):
    result = []
    groups = {index:name for name, indices in PAGE_GROUPS for index in indices}
    for key, (page, title, kind, options) in catalog.items():
        if key == 'card_design':
            continue
        result.append(dict(key=key, title=title, page=f'{groups[page]} › {PAGES[page]}' if page >= 0 else '设置',
                           options=' '.join(name for name, _ in options) if kind == 'combo' else ''))
    for key, title in (('@clock', '时钟字体与布局'), ('@calendar', '日历设计与节假日'),
                       ('@notes', '便签管理与搜索'), ('@groups', '卡片分组与合并'),
                       ('@layouts', '桌面布局方案'), ('@references', '失效入口检查')):
        result.append(dict(key=key, title=title, page='组件与整理', options=''))
    aliases = {'@dock':'Dock 外观 主题 停靠位置', '@apps':'应用管理 添加文件 文件夹 快捷映射',
               '@collection':'桌面收纳 分类 分组合并', '@widgets':'桌面组件 桌面时钟 日历 便签',
               '@visuals':'桌面组件 桌面图片 每日图片 音乐频谱 水印', '@capsules':'胶囊与监控 灵动胶囊 闪念胶囊',
               '@interaction':'全局置顶置底 鼠标穿透 Alt 解锁 空闲淡化 屏幕圆角',
               '@usage':'操作趋势 功能排行 重置统计', '@taskbar':'任务栏效果 监控', '@data':'导入配置 导出配置 恢复默认',
             '@cursors':'GrokBot 鼠标指针 光标 整体尺寸 大小 缩放 百分比 导入方案 恢复系统默认 cur ani'}
    for key, page in PAGE_TARGETS.items():
        result.append(dict(key=key,title=PAGES[page],page='总设置 › '+groups[page],options=aliases.get(key,'')))
    if runtime is not None:
        from settings_shortcuts import component_links
        result.extend(entry.search_row() for entry in component_links(runtime,catalog))
    return result
