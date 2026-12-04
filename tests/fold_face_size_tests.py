"""Measure the face passed to the real renderer in each folded presentation."""
import copy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PyQt5.QtCore import QRect,QRectF


def painted_size(widget, tracker, role):
    with patch.object(tracker.face,'paint',wraps=tracker.face.paint) as paint:
        widget.grab()
        assert paint.called, (type(widget).__name__,role)
        args=paint.call_args.args
        return args[1].width() if tracker.grok else args[3]


def grok_ink(widget,tracker,origin=None):
    pixmap=widget.grab()
    image=pixmap.toImage()
    ratio=pixmap.devicePixelRatioF()
    rect=QRectF(tracker.grok_bounds)
    if origin is not None:rect.translate(-origin)
    rect=QRectF(rect.x()*ratio,rect.y()*ratio,rect.width()*ratio,rect.height()*ratio).toAlignedRect().intersected(image.rect())
    ink=[(x,y) for x in range(rect.left(),rect.right()+1) for y in range(rect.top(),rect.bottom()+1)
         if (c:=image.pixelColor(x,y)).alpha()>150 and c.name()=='#2a92fe']
    assert ink, (widget,rect)
    xs,ys=zip(*ink)
    return max(xs)-min(xs)+1,max(ys)-min(ys)+1


def run(api,runtime,app,output,checks):
    from grok_face_model import GROK_ROLE
    from resource_options import ball_diameter
    from resource_settings import ResourceOptions
    from settings_sections import SIZE

    service=runtime.resources
    cfg=service.cfg
    saved=copy.deepcopy(cfg)
    previous_fold=service.auto_compact
    from face_role_tests import make_package
    from face_roles import RoleLibrary
    temporary=TemporaryDirectory(dir=output)
    previous_roles=runtime.face_roles
    try:
        runtime.face_roles=RoleLibrary(temporary.name)
        imported=runtime.face_roles.import_package(make_package(Path(temporary.name)/'fixture','size-fixture','尺寸核对'))
        cfg.update(resource_enabled=True,resource_collapsed=True,resource_auto_hide=False,
                   resource_compact_height=33,resource_ball_diameter=0,resource_content_scale=90,
                   resource_compact_width=480,resource_compact_auto_width=False,resource_edge='free',
                   resource_capsule_taskbar=False,resource_face=True,resource_face_interactive=False,
                   resource_face_auto_switch=False,resource_face_scale=100,resource_runner_enabled=False,
                   resource_fold='pill',resource_app_fold='ball',resource_face_role=GROK_ROLE,
                   panel_enabled=True,panels_visible=True,panel_auto_hide=False,panel_face=True,
                   panel_face_role=GROK_ROLE,panel_face_interactive=False,motion_enabled=False)
        cfg.update(resource_face_grok_color='blue',resource_face_grok_mood='idle',panel_face_grok_color='blue',panel_face_grok_mood='idle')
        service.auto_compact=None
        service.sync()
        w=service.window
        dialog=ResourceOptions(service)
        try:
            dialog.tabs.setCurrentIndex(SIZE)
            dialog.show()
            app.processEvents()
            def diameter():return dialog.fields['resource_ball_diameter']
            assert diameter().follow.isChecked() and diameter().amount.value()==33 and not diameter().amount.isEnabled()
            assert dialog.grab().save(str(output/'capsule-ball-diameter.png'))
            dialog.fields['resource_compact_height'].setValue(42)
            assert diameter().amount.value()==42
            dialog.tabs.setCurrentIndex(0)
            dialog.tabs.setCurrentIndex(SIZE)
            assert diameter().amount.value()==42
            diameter().follow.setChecked(False)
            diameter().amount.setValue(57)
            dialog.fields['resource_compact_height'].setValue(33)
            assert diameter().value()==57 and dialog.commit()
            assert api.load_config()['resource_ball_diameter']==57
        finally:
            dialog.reject()
        service.set_options(resource_fold='ball',resource_ball_diameter=57)
        assert w.floating_rect(True).height()==57
        bar={'rect':QRect(0,0,600,40)}
        old_placement=w.taskbar_placement
        from types import SimpleNamespace
        try:
            w.taskbar_placement=SimpleNamespace(slot_bar=bar)
            assert w.taskbar_rect(QRect(0,0,160,40),True).height()==36
            bar['rect']=QRect(0,0,36,600)
            assert w.taskbar_rect(QRect(0,0,36,100),True).size().width()==32
        finally:
            w.taskbar_placement=old_placement
        service.set_options(resource_fold='pill')
        edge=w.edge_reveal
        edge.edge='center';edge.hidden_shape='ball';edge.target=0
        edge.set_fraction(0.)
        assert edge.light.width()==edge.light.height()==57 and w.height()>=57
        edge.target=1;edge.set_fraction(1.)
        assert w.height()==33
        service.set_options(resource_ball_diameter=0)
        assert api.load_config()['resource_ball_diameter']==0 and ball_diameter(cfg)==33
        for role in ('',GROK_ROLE,imported):
            for percent in (80,100,125):
                cfg.update(resource_face_role=role,resource_face_scale=percent,resource_fold='pill',
                           resource_compact_order=['face'],resource_compact_zones={'face':'left'})
                w.sync_window()
                usual=painted_size(w,w.liquid,role)
                if role==GROK_ROLE:
                    normal_pixels=grok_ink(w,w.liquid)
                    w.grab().save(str(output/f'grok-pill-{percent}.png'))
                edge.edge='center';edge.hidden_shape='ball';edge.target=0;edge.set_fraction(0.)
                assert edge.light.height()==33
                assert abs(painted_size(edge.light,w.liquid,role)-usual)<.01
                if role==GROK_ROLE:
                    marker_pixels=grok_ink(edge.light,w.liquid,edge.light.pos())
                    edge.light.grab().save(str(output/f'grok-marker-{percent}.png'))
                    assert max(abs(a-b) for a,b in zip(normal_pixels,marker_pixels))<=1,(percent,normal_pixels,marker_pixels)
                edge.target=1;edge.set_fraction(1.)
                for order in ([],['face']):
                    cfg.update(resource_fold='ball',resource_compact_order=order,resource_compact_zones={})
                    w.sync_window()
                    assert w.height()==33 and abs(painted_size(w,w.liquid,role)-usual)<.01
                    if role==GROK_ROLE:
                        ball_pixels=grok_ink(w,w.liquid)
                        assert max(abs(a-b) for a,b in zip(normal_pixels,ball_pixels))<=1,(percent,order,normal_pixels,ball_pixels,w.liquid.grok_bounds)
        checks.append('Capsule ball diameter follows height, saves a manual override, restores automatic sizing and fits taskbar bounds. Regular, ordered and background-marker faces match at height 33 and content scale 90% with three face sizes.')

        runtime.panels.apply_settings()
        for merged in (False,True):
            cfg['merged_panels']=merged
            runtime.panels.apply_settings()
            panel=next(win for win in runtime.panels.windows.values() if win.isVisible())
            assert runtime.panels.is_merged(panel.identity)==merged
            for role in ('',GROK_ROLE,imported):
                cfg['panel_face_role']=role
                panel.apply_options()
                sizes=[]
                pixels=[]
                for shape in ('capsule','ball'):
                    assert runtime.panels.update_panel(panel.identity,fold={'style':shape,'ratio':75,'height':37,'diameter':37})
                    panel.set_collapsed_geometry(True)
                    app.processEvents()
                    sizes.append((panel.height(),painted_size(panel,panel.face_tracker,role)))
                    if role==GROK_ROLE:pixels.append(grok_ink(panel,panel.face_tracker))
                    assert panel.option('collapse_style')==shape
                assert sizes[0]==sizes[1], (merged,role,sizes)
                if pixels:assert max(abs(a-b) for a,b in zip(*pixels))<=1, pixels
        checks.append('Detached and merged cards preserve the painted size of built-in, imported and GrokBot faces. Actual GrokBot fill spans match within one antialiased pixel across each pair of shapes.')
    finally:
        runtime.face_roles=previous_roles
        cfg.clear();cfg.update(saved);service.auto_compact=previous_fold
        runtime.apply_settings()
        api.save_config(cfg)
        temporary.cleanup()
