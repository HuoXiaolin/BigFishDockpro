"""Apply only the settings that actually changed; keep unrelated widgets/caches."""
from PyQt5.QtWidgets import QApplication

DOCK_LAYOUT={'icon_size','items','position','custom_bottom','bottom_margin','show_name','sep_split','bump_level',
              'dock_clock','dock_quick_settings','dock_app_search','dock_add_button','dock_reflections'}
DOCK_GLASS={'theme','dock_material','theme_color','transparency','glass','clear_background','blur_px','blur_mode','dock_highlight'}


def apply_changes(tray,api,previous):
    cfg=tray.cfg;changed={key for key in set(previous)|set(cfg) if previous.get(key)!=cfg.get(key)}
    changed.difference_update(('settings_recent', 'settings_favorites'))
    dock=tray.dock
    if not changed:return changed
    if 'lang' in changed:api.set_lang(cfg['lang'])
    if 'theme' in changed:
        dock._sys_light=api.system_is_light()
        from ui_style import apply_theme
        apply_theme(QApplication.instance(),dock.is_light())
    if changed&{'dock_icon_shape','dock_reflections'}:
        dock.extras.prepare(dock.items)
    if changed&{'icon_size','items','dock_clock','dock_quick_settings','dock_app_search','dock_add_button',
                'dock_clock_seconds','dock_clock_weekday','dock_clock_lunar','dock_clock_festival'}:dock.reload()
    elif changed&DOCK_LAYOUT:
        dock.refresh_geometry()
    elif changed&DOCK_GLASS:dock.start_backdrop();dock.update()
    elif changed & {'magnify','motion_enabled'}:dock._recalc();dock._kick()
    elif any(key.startswith('dock_') for key in changed) or changed & {'lang','show_name','layer','adaptive_text_material'}:
        dock.update()
    if 'layer' in changed:dock.apply_layer()
    if 'running_dots' in changed:
        if not cfg['running_dots']:dock.running.clear();dock.update()
        dock.sync_background_polling(refresh=True)
    runtime=getattr(tray,'runtime',None)
    if runtime:runtime.apply_settings(changed)
    if hasattr(dock,'extras') and (changed & (DOCK_LAYOUT | DOCK_GLASS | {'lang','motion_enabled','dock_visible'})
                                   or any(key.startswith('dock_clock') for key in changed)):
        dock.extras.sync_clock()
    return changed


def save_changes(tray,api,changes,*,interactive=False):
    previous=dict(tray.cfg);candidate=dict(previous,**changes)
    if candidate==previous:return True
    if (api.save_config(candidate, background=True) if interactive else api.save_config(candidate)) is False:
        return False
    tray.cfg.update(candidate);apply_changes(tray,api,previous)
    sync_main_fields(tray,changes)
    return True


def sync_main_fields(tray,changes):
    dialog=getattr(tray,'settings_dialog',None)
    if dialog and (dialog.isVisible() or getattr(dialog, '_suspended', False)):
        if 'appearance_mode' in changes:
            if dialog.import_candidate is None:
                dialog.load_profile(tray.cfg)
                dialog.show_profile_fields(tray.cfg)
            return
        dialog.set_draft_values(changes)
        for key, value in changes.items():
            if key in dialog._runtime_switch_baseline:
                dialog._runtime_switch_baseline[key] = value
        if getattr(dialog, 'hub', None) and dialog.in_hub():
            dialog.hub.external_update(changes)
