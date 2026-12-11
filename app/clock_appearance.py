"""Independent, validated desktop clock appearance."""
import re
from appearance_presets import LIQUID_TINT, MATERIALS, PANEL_PRESETS, PRESET_IDS, preset_design, DEFAULT_PRESET_ID, THEME_INKS, THEME_GRADIENTS, dock_appearance, material_design, migrate_surface

ACCENT_VERSION=2
LEGACY_ACCENTS={'crystal':'#ff755e','flowing':'#ff68a1','paper_glass':'#ffad37','vivid':'#5b8def'}
DEFAULTS={'source':'custom','design':'follow','material':'liquid','theme':'light','color':LIQUID_TINT,'opacity':38,'blur':8,'highlight':45,
          'typography_version':2,'accent_version':ACCENT_VERSION,'font':'Segoe UI','font_scale':110,'text_color':'','text_effect':'clear','show_date':True,'hour_format':'24'}
DEFAULTS.update(layout='auto',align='left',date_font='Microsoft YaHei UI',date_scale=100,font_weight=63,letter_spacing=100,
                padding=7,accent_color='',text_opacity=100,shadow='none',auto_contrast=True,content_mode='auto',bar_width=8,ring_width=9,corner_radius=22,
                show_work=True,show_week=True,show_month=True,show_year=True,show_lunar=True,show_holidays=True,ring_mode='day',work={},progress=None)
FONTS=[('现代宽体（推荐）','Segoe UI'),('几何数字','Bahnschrift'),('简洁中文','Microsoft YaHei UI')]
STYLES=[('现代数字','digital'),('现代表盘','analog'),('纵向时间','stacked'),('日历周览','calendar'),('时光进度','orbit'),('月历看板','month')]
CALENDAR_STYLES=(('月历','calendar_card'),('农历节气','almanac'))
PRESETS=[(name,dict(values,design=preset_design(key),accent_color='',text_color='#ffffff' if values['material']=='clear' or values['theme']=='dark' else THEME_INKS.get(key,'#19384e'),text_effect='clear')) for key,(name,values) in zip(PRESET_IDS,PANEL_PRESETS)]
DEFAULT_STYLE = dict(DEFAULTS, **PRESETS[PRESET_IDS.index(DEFAULT_PRESET_ID)][1])


def theme_family(appearance):
    material=appearance['material']
    design=appearance['design']
    if material=='liquid' and design=='vivid':return 'vivid'
    return material if material in THEME_GRADIENTS else design


def effective_appearance(options, cfg):
    if options.get('source') != 'app':
        return options
    surface = dock_appearance(cfg)
    return dict(options, **surface, design=material_design(surface['material'], 'aurora'))


def normalize(value, cfg=None):
    result=dict(DEFAULTS)
    legacy_accent=isinstance(value,dict) and value.get('accent_version')!=ACCENT_VERSION
    if not value and cfg:
        for key in ('material','theme','color','opacity','blur','highlight'):
            result[key]=cfg.get('panel_'+key,result[key])
    if isinstance(value,dict):
        for key in result:
            if key in value:result[key]=value[key]
    result=migrate_surface(result)
    if isinstance(value,dict):
        if 'typography_version' not in value and value.get('font','Segoe UI')=='Segoe UI':
            if value.get('font_scale',100)==100:result['font_scale']=110
        elif value.get('typography_version')==1 and value.get('font')=='Bahnschrift' and value.get('font_scale')==110:
            result['font']='Segoe UI'
    result['typography_version']=2
    if result['source'] not in ('app', 'custom'):
        result['source'] = 'custom'
    from card_design import DESIGNS
    from appearance_presets import CONTENT_MODES
    for key,allowed in [('content_mode',{v for _,v in CONTENT_MODES}),('design',{'follow'}|{value for _,value in DESIGNS}),('material',{v for _,v in MATERIALS}),('theme',{'auto','light','dark'}),('hour_format',{'12','24'}),('text_effect',{'glass','clear'}),('layout',{'auto','wide','portrait'}),('align',{'left','center'}),('shadow',{'none','soft'}),('ring_mode',{'day','work'})]:
        if not isinstance(result[key],str) or result[key] not in allowed:result[key]=DEFAULTS[key]
    for key,low,high in [('opacity',0,100),('blur',0,30),('highlight',0,100),('font_scale',60,180),('date_scale',70,150),('font_weight',50,87),('letter_spacing',90,115),('padding',4,14),('text_opacity',50,100),('bar_width',4,18),('ring_width',4,18),('corner_radius',8,36)]:
        value=result[key];result[key]=max(low,min(high,value)) if type(value) is int else DEFAULTS[key]
    for key in ('color','text_color','accent_color'):
        value=result[key];result[key]=value.lower() if isinstance(value,str) and re.fullmatch(r'#[0-9a-fA-F]{6}',value) else ''
    if legacy_accent and result['accent_color']==LEGACY_ACCENTS.get(theme_family(result)):
        result['accent_color']=''
    result['accent_version']=ACCENT_VERSION
    for key in ('font','date_font'):
        if not isinstance(result[key],str) or not result[key].strip() or len(result[key])>100:result[key]=DEFAULTS[key]
    for key in ('show_date','show_work','show_week','show_month','show_year','show_lunar','show_holidays','auto_contrast'):
        if type(result[key]) is not bool:result[key]=DEFAULTS[key]
    from work_schedule import normalize as work_options
    result['work']=work_options(result['work'])
    from clock_faces import normalize_progress
    result['progress']=normalize_progress(result['progress'],result)
    return result
