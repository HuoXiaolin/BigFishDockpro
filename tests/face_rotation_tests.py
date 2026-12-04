"""Observe real Qt timeouts and paints, including the separate edge marker and settings preview."""
import copy
import time
from contextlib import ExitStack
from unittest.mock import patch

from PyQt5.QtCore import QPoint
from PyQt5.QtGui import QCursor
from ui_test_events import Events


def run(api,runtime,app,output,checks,*,real_minute=False):
    from face_role_controls import GrokPreview
    from grok_face_model import GROK_ROLE
    from resource_settings import ResourceOptions
    from settings_sections import FACE

    service=runtime.resources
    cfg=service.cfg
    saved=copy.deepcopy(cfg)
    dialog=None
    try:
        cfg.update(resource_enabled=True,resource_collapsed=True,resource_fold='ball',resource_auto_hide=False,
                   resource_app_fold='off',resource_compact_order=['face'],resource_halo=False,
                   resource_face=True,resource_face_role=GROK_ROLE,resource_face_interactive=True,
                   resource_face_grok_mood='auto',resource_face_auto_switch=True,resource_face_switch_minutes=1,
                   panel_enabled=True,panels_visible=True,panel_auto_hide=False,panel_face=True,
                   panel_face_role=GROK_ROLE,panel_face_interactive=True,panel_face_grok_mood='auto',
                   panel_face_auto_switch=True,panel_face_switch_minutes=1,motion_enabled=True)
        with ExitStack() as stack:
            stack.enter_context(patch.object(QCursor,'pos',return_value=QPoint(-9999,-9999)))
            runtime.apply_settings()
            w=service.window
            panel=next(win for win in runtime.panels.windows.values() if win.isVisible())
            panel.set_collapsed_geometry(True)
            dialog=ResourceOptions(service)
            dialog.tabs.setCurrentIndex(FACE)
            dialog.show()
            app.processEvents()
            preview=dialog.findChild(GrokPreview)
            surfaces=(('capsule',w,w.liquid),('desktop',panel,panel.face_tracker),('preview',preview,preview))
            observed={}
            for name,widget,tracker in surfaces:
                face=tracker.face
                def observe(*args,paint=face.paint,face=face,name=name,**kwargs):
                    result=paint(*args,**kwargs)
                    observed[name]=face.mood
                    return result
                stack.enter_context(patch.object(face,'paint',new=observe))
                widget.grab()
                assert tracker.rotation.isActive() and tracker.rotation.period==60_000
                if not real_minute:tracker.rotation.due=time.monotonic()+.6
            before=dict(observed)
            deadlines=[tracker.rotation.due for _,_,tracker in surfaces]
            # Native layer changes can hide and re-show a card between timer ticks.
            if real_minute:Events.qWait(4_000)
            for _,widget,tracker in surfaces:
                widget.hide()
                assert not tracker.rotation.isActive()
                widget.show()
                assert tracker.rotation.isActive()
            assert deadlines==[tracker.rotation.due for _,_,tracker in surfaces]
            finish=max(deadlines)+3
            while any(observed[name]==before[name] for name,_,_ in surfaces) and time.monotonic()<finish:
                Events.qWait(50)
            assert all(observed[name]!=before[name] for name,_,_ in surfaces),(before,observed)
            checks.append(f'Qt painted a timed GrokBot change on the capsule, desktop card and settings preview after a hide/show, without mouse movement: {before} -> {observed}.')

            cfg.update(resource_face_grok_mood='humming',panel_face_grok_mood='loading')
            w.sync_window();panel.apply_options()
            preview.mood.setCurrentIndex(preview.mood.findData('humming'))
            preview.choices_changed()
            # Count actual paints while the pointer stays away, after the pose
            # and the interaction timer have both finished. No forced grabs.
            Events.qWait(1300)
            with ExitStack() as frames:
                belts=[frames.enter_context(patch.object(tracker.face,'paint_belts',wraps=tracker.face.paint_belts))
                       for _,_,tracker in surfaces]
                Events.qWait(380)
                for (name,_,tracker),draw in zip(surfaces,belts):
                    strokes=[call.args[1][0][1] for call in draw.call_args_list if call.args[2] and call.args[1]]
                    assert tracker.frames.isActive() and len(set(strokes))>1,(name,len(strokes))
            checks.append('After pointer exit and the end of the pose, rainbow belts advanced on actual capsule, desktop card and settings preview paints.')

            cfg.update(resource_face_interactive=False,resource_face_grok_mood='sleeping',resource_fold='pill',resource_app_fold='ball')
            w.sync_window()
            edge=w.edge_reveal
            edge.edge='left';edge.hidden_shape='ball';edge.target=0.;edge.set_fraction(0.)
            edge.light.grab()
            assert observed['capsule']=='sleeping'
            w.liquid.rotation.start(25)
            Events.qWait(160)
            assert observed['capsule']!='sleeping' and w.liquid.face.forced_mood==observed['capsule']
            cfg['resource_face_auto_switch']=False
            w.sync_window();edge.light.grab()
            assert not w.liquid.rotation.isActive() and w.liquid.face.mood=='sleeping'
            checks.append('An edge ball redraws the new mood with halo, motion tracking and pointer activity off. Disabling rotation restores the selected fixed mood.')
            cfg.update(resource_halo=True,resource_halo_speed='fast',resource_face_interactive=True,
                       resource_face_grok_mood='humming')
            w.sync_window()
            edge.idle.stop();edge.app_timer.stop()
            edge.target=0.;edge.set_fraction(0.)
            from resource_compact import paint_halo
            phases=[]
            def record_halo(window,painter,*args,**kwargs):
                if kwargs.get('ball_widget') is edge.light:phases.append(window.halo_phase)
                return paint_halo(window,painter,*args,**kwargs)
            with patch('resource_compact.paint_halo',side_effect=record_halo):
                Events.qWait(1200);phases.clear()
                Events.qWait(350)
            assert len(set(phases))>=3,phases
            checks.append('The foreground ball kept repainting its separate outer halo while the pointer stayed away.')
    finally:
        if dialog:dialog.reject()
        cfg.clear();cfg.update(saved);runtime.apply_settings();api.save_config(cfg)
