"""Layout for an explicitly ordered row of readings, controls and reminders."""
from math import ceil,lcm
from typing import NamedTuple

from PyQt5.QtCore import QRectF, Qt
from PyQt5.QtGui import QRegion

from capsule_order import ZONES, badge_key, clock_turn, device_key, display_order, item_zones
from capsule_scale import content_scale, content_size, window_rect
from resource_options import (COMPACT_CLOCK_FORMATS, COMPACT_GAP as GAP,
                              RUNNER_SLOT, ball_diameter, compact_text_height, compact_tile_height, component_location)

READOUT_KEYS = ('resources', 'traffic')


class Slot(NamedTuple):
    key: str
    kind: str
    width: int
    data: tuple = ()
    page_widths: tuple = ()


class Placed(NamedTuple):
    slot: Slot
    x: float
    width: int
    data: tuple


class PageGroup(NamedTuple):
    slots: list
    fixed: set
    pages: list

    def stride(self, key):
        return 1 if key in self.fixed else len(self.pages)


def span(slots, gap=GAP):
    return sum(slot.width for slot in slots) + gap * max(0, len(slots)-1)


def aligned_span(widths, gap):
    middle=widths.get('center',0)
    wing=max(widths.get('left',0),widths.get('right',0))
    if middle and wing:
        return middle+2*(wing+gap)
    return sum(widths.values())+gap*max(0,len(widths)-1)


def share_space(needs, room):
    """Split spare pixels between titles, returning unused room from short titles."""
    room=max(0,int(room))
    growth={}
    for key in sorted(needs,key=needs.get):
        extra=min(needs[key],room//(len(needs)-len(growth)))
        growth[key]=extra
        room-=extra
    return growth


def grow_slots(slots,zones,targets,capacity):
    """Distribute spare room among visible titles and readings, preserving the center."""
    needs={p.slot.key:targets[p.slot.key]-p.width for p in slots if targets.get(p.slot.key,0)>p.width}
    if not needs:return slots
    totals={}
    for p in slots:
        z=zones[p.slot.key]
        totals[z]=totals[z]+GAP+p.width if z in totals else p.width
    middle=totals.get('center',0)
    spare=capacity-aligned_span(totals,GAP)
    if not middle or len(totals)==1:
        growth=share_space(needs,spare)
    else:
        by_zone={z:{k:v for k,v in needs.items() if zones[k]==z} for z in ZONES}
        wings=('left','right')
        widest=max(totals.get(z,0) for z in wings)
        target=max(totals.get(z,0)+sum(by_zone[z].values()) for z in wings)
        budget=share_space({'center':sum(by_zone['center'].values()),'sides':2*(target-widest)},spare)
        growth=share_space(by_zone['center'],budget['center'])
        side_room=(capacity-middle-sum(growth.values()))//2-GAP
        for z in wings:
            growth.update(share_space(by_zone[z],side_room-totals.get(z,0)))
    return [p._replace(width=p.width+growth.get(p.slot.key,0)) for p in slots]


def page_group(slots, capacity, urgent):
    if span(slots) <= capacity:
        return PageGroup(slots, {slot.key for slot in slots}, [[]])
    by_key = {slot.key:slot for slot in slots}
    widest_first = sorted(slots, key=lambda slot:slot.width, reverse=True)
    fixed = set()
    room = capacity
    for key in dict.fromkeys(['clock', *urgent, 'resources', 'alert_almanac', *by_key]):
        if key not in by_key:
            continue
        # A fixed item must leave enough room to read every other item on its turn.
        needed = next((slot.width for slot in widest_first if slot.key != key and slot.key not in fixed), 0)
        if room - by_key[key].width - GAP >= needed:
            fixed.add(key)
            room -= by_key[key].width + GAP
    pages = [[]]
    used = 0
    for slot in slots:
        if slot.key in fixed:
            continue
        width = min(slot.width, room)
        if pages[-1] and used + GAP + width > room:
            pages.append([])
            used = 0
        used += width + (GAP if pages[-1] else 0)
        pages[-1].append(slot._replace(width=width))
    return PageGroup(slots, fixed, pages)


def edge_bands(groups, capacity):
    widths = {zone: min(capacity,max(s.width for s in slots)) for zone, slots in groups.items()}
    bands = [[]]
    used = 0
    for zone, width in widths.items():
        if bands[-1] and used + GAP + width > capacity:
            bands.append([])
            used = 0
        used += width + (GAP if bands[-1] else 0)
        bands[-1].append(zone)
    needs = {zone: span(slots)-widths[zone] for zone, slots in groups.items()}
    for band in bands:
        spare = capacity - sum(widths[z] for z in band) - GAP*max(0,len(band)-1)
        for index, zone in enumerate(sorted(band, key=needs.get)):
            extra = min(needs[zone], spare // (len(band)-index))
            widths[zone] += extra
            spare -= extra
    return widths,bands


def zone_pages(ordered, zones, capacity, urgent):
    groups={zone:[s for s in ordered if zones[s.key]==zone] for zone in ZONES}
    groups={zone:slots for zone,slots in groups.items() if slots}
    totals={zone:span(slots) for zone,slots in groups.items()}
    middle=groups.get('center')
    if not middle:
        widths,bands=edge_bands(groups,capacity)
    else:
        sides={zone:slots for zone,slots in groups.items() if zone!='center'}
        middle_min=min(capacity,max(s.width for s in middle))
        widest_side=max((s.width for slots in sides.values() for s in slots),default=0)
        # Keep the center visible while either side can still display a usable tile.
        # On smaller rows share pages instead of putting another item across the center.
        if sides and middle_min+2*(min(26,widest_side)+GAP)>capacity:
            widths,other_bands=edge_bands(sides,capacity)
            widths['center']=min(capacity,totals['center'])
            bands=[['center'],*other_bands]
        else:
            center_room=capacity-2*(widest_side+GAP) if sides else capacity
            center_width=min(totals['center'],max(middle_min,center_room))
            side_room=(capacity-center_width)//2-GAP
            widths={zone:center_width if zone=='center' else min(total,side_room) for zone,total in totals.items()}
            bands=[list(groups)]
    pages={zone:page_group(slots,widths[zone],urgent) for zone,slots in groups.items()}
    return pages,widths,bands,aligned_span(totals,GAP)


def make_plan(window, limit, height=None, *, scale=None):
    from compact_clock import capsule_clock_width, capsule_headers
    from resource_compact import (MAIL_STEP, almanac_badge_lines, badge_slots, cell_gap, cell_width, compact_badges, compact_face_width,
                                  compact_margin, grouped_values, info_width, readout_frame, status_values)
    cfg = window.service.cfg
    height = content_size(window).height() if height is None else height
    side = compact_tile_height(cfg,height)
    margin = compact_margin(cfg,scale if scale is not None else content_scale(window))
    inner = max(1,limit-2*margin)
    dense = cfg['resource_compact_density']=='dense' or limit<420 or window.height()<38
    items = {}
    component_counts = {}
    growth_targets = {}
    for key, rows in grouped_values(window).items():
        row_widths=tuple(cell_width(row,dense,window,side) for row in rows)
        if key == 'resources':
            if cfg.get('resource_compact_readout_mode')=='multi' and len(rows)>1:
                items[key]=Slot(key,'readings',max(row_widths),tuple(zip(rows,row_widths)))
                growth_targets[key]=ceil(sum(row_widths)+cell_gap(dense)*(len(rows)-1))
                continue
            component_counts[key] = len(rows)
            row = rows[window.component_pages[key] % len(rows)]
            items[key] = Slot(key,'value',max(row_widths),row)
        else:
            items[key] = Slot(key,'value',max(row_widths),tuple(rows),row_widths)
    for row in status_values(window.service):
        items[row[0]] = Slot(row[0],'status',side,row)
    if cfg['resource_face']:
        items['face'] = Slot('face','face',compact_face_width(cfg,window.height(),scale))
    if cfg['resource_mail'] and cfg['resource_mail_icon']:
        items['mail'] = Slot('mail','mail',MAIL_STEP)
    if cfg['resource_runner_enabled']:
        # Face animation invalidates 3 extra pixels on either side. A runner
        # can land on either side of it when the row pages or is reordered.
        guard = max(0, 3-GAP) if 'face' in items else 0
        items['runner'] = Slot('runner','runner',RUNNER_SLOT+2*guard)
    if cfg['resource_clock']:
        formats = COMPACT_CLOCK_FORMATS[cfg['resource_clock_format']][1]
        items['clock'] = Slot('clock','clock',capsule_clock_width(cfg, formats, height),formats)

    urgent = []
    badges,active_count = compact_badges(window.service,window.component_pages['alert_almanac'])
    for index,badge in enumerate(badges):
        active = index < active_count
        key = badge_key(badge[0],active)
        chip = badge_slots(window,[badge],max(25,inner),limit)[0][0]
        width=chip[2]
        if badge[0]=='weather_notice':
            component_counts[key]=len(window.service.weather_rotation_labels())
        if info_width(cfg,*badge,rotating_weather=component_counts.get('alert_weather',0)>1)==0:
            growth_targets[key]=width
            width=min(width,44)
        items[key] = Slot(key,'badge',width,chip)
        if badge[0] == 'almanac':
            component_counts[key] = len(almanac_badge_lines(cfg))
        if active:
            urgent.append(key)
            if badge[0]=='battery':items.pop('battery',None)
    indicators = window.service.indicators
    if indicators:
        for cell in indicators.cells(4096,height):
            key = device_key(cell[0])
            items[key] = Slot(key,'device',cell[2],cell)
            if cell[0] in indicators.transitions:urgent.append(key)

    order = display_order(cfg)
    ordered = [items[key] for key in order if key in items]
    zones = item_zones(cfg, order)
    groups, widths, bands, natural = zone_pages(ordered, zones, inner, urgent)
    readout_margin=margin
    if any(key in items for key in READOUT_KEYS):
        readout_margin=max(margin,ceil(readout_frame(window,compact_text_height(cfg,height),scale).left()))
    if growth_targets or readout_margin>margin:
        totals={zone:span(group.slots)+sum(growth_targets.get(s.key,s.width)-s.width for s in group.slots)
                for zone,group in groups.items()}
        for zone,index in (('left',0),('right',-1)):
            if zone in groups and groups[zone].slots[index].key in READOUT_KEYS:
                totals[zone]+=readout_margin-margin
        natural=aligned_span(totals,GAP)
    periods = {}
    clock_stride = 1
    for zone, group in groups.items():
        period = len(group.pages)
        for slot in group.slots:
            if slot.page_widths:
                period = lcm(period, len(slot.data) * group.stride(slot.key))
            elif slot.kind == 'clock':
                clock_stride = group.stride(slot.key)
                period = lcm(period, len(capsule_headers(cfg, slot.data)) * clock_stride)
        periods[zone] = period
    layout = dict(width=max(1,min(limit,max(96,2*margin+natural))), margin=margin, readout_margin=readout_margin,
                  dense=dense, pages=range(len(bands)*lcm(*periods.values())),
                  groups=groups, zones=zones, zone_widths=widths, clock_stride=clock_stride, clock_zone=zones['clock'],
                  bands=bands, zone_periods=periods, growth_targets=growth_targets,
                  resources_page=window.component_pages['resources'],reading_gap=cell_gap(dense),
                  clock=(), clock_width=0, runner_width=0, face=0, active_badges=[], routine_badges=[])
    layout['anchors'] = page_anchors(layout,limit)
    layout['positions'] = positions(layout,window.page_turns)
    layout['component_counts'] = component_counts
    for key,placed in layout['positions'].items():
        if placed.slot.kind=='readings':
            component_counts['resources']=placed.data[1]
        elif key=='clock':
            layout['clock'],layout['clock_width'] = placed.data,placed.width
        elif key=='runner':layout['runner_width'] = placed.width
        elif key=='face':layout['face'] = placed.width
        elif placed.slot.kind=='badge':
            layout['active_badges' if key in urgent else 'routine_badges'].append(placed.data)
    return layout


def readout_at_edge(placed, index):
    slot=placed.slot
    if slot.kind=='page':
        return any(page[index].key in READOUT_KEYS for page in slot.data)
    return slot.key in READOUT_KEYS


def align_slots(slots, zones, width, margin, gap, readout_margin=0):
    groups = {zone:[] for zone in ZONES}
    for placed in slots:
        groups[zones[placed.slot.key]].append(placed)
    left, middle, right = groups.values()
    left_x = margin
    right_x = width - margin - span(right,gap)
    middle_x = (width-span(middle,gap))/2
    # Use empty space toward the middle before fitting a reading into a
    # narrower slot. Never move a centered item or widen gaps between items.
    if readout_margin>margin:
        left_width=span(left,gap)
        if left and readout_at_edge(left[0],0):
            stop=middle_x if middle else right_x
            left_x+=min(readout_margin-margin,max(0,stop-left_width-left_x-(gap if middle or right else 0)))
        if right and readout_at_edge(right[-1],-1):
            start=width-middle_x if middle else left_x+left_width
            right_x-=min(readout_margin-margin,max(0,right_x-start-(gap if middle or left else 0)))
    result = {}
    for group, x in ((left,left_x),(middle,middle_x),(right,right_x)):
        for placed in group:
            result[placed.slot.key] = placed._replace(x=x)
            x += placed.width + gap
    return result


def reading_page(entries,width,gap,page):
    pages=[[]]
    used=0
    for row,natural in entries:
        size=min(natural,width)
        if pages[-1] and used+gap+size>width:
            pages.append([])
            used=0
        used+=size+(gap if pages[-1] else 0)
        pages[-1].append((row,size))
    return pages[page%len(pages)],len(pages)


def page_anchors(layout,width):
    """Size each shared page at its widest turn before distributing spare room."""
    zones=dict(layout['zones'])
    targets=dict(layout['growth_targets'])
    anchors=[]
    for band in layout['bands']:
        slots=[]
        for zone in band:
            group=layout['groups'][zone]
            # Keep the first rotating item's place in the configured order.
            # Later alternatives use it even if a fixed badge lies between them.
            inserted=False
            for slot in group.slots:
                if slot.key not in group.fixed:
                    if inserted:continue
                    inserted=True
                    pages=group.pages
                    reserved=max(span(page) for page in pages)
                    zones[zone]=zone
                    targets[zone]=max(span(page)+sum(max(0,targets.get(s.key,0)-s.width) for s in page)
                                      for page in pages)
                    slot=Slot(zone,'page',reserved,pages)
                slots.append(Placed(slot,0,slot.width,slot.data))
        slots=grow_slots(slots,zones,targets,width-2*layout['margin'])
        anchors.append(align_slots(slots,zones,width,layout['margin'],GAP,layout['readout_margin']))
    return anchors


def page_contents(anchor,zone,offset,targets):
    if anchor.slot.kind!='page':
        return (anchor,)
    page=anchor.data[offset%len(anchor.data)]
    needs={s.key:targets[s.key]-s.width for s in page if targets.get(s.key,0)>s.width}
    spare=anchor.width-span(page)
    extra=share_space(needs,spare)
    spare-=sum(extra.values())
    x=anchor.x+(spare if zone=='right' else spare/2 if zone=='center' else 0)
    placed=[]
    for slot in page:
        width=slot.width+extra.get(slot.key,0)
        placed.append(Placed(slot,x,width,slot.data))
        x+=width+GAP
    return placed


def positions(layout,turns):
    bands=layout['anchors']
    result={}
    for key,anchor in bands[turns.shared%len(bands)].items():
        zone=key if anchor.slot.kind=='page' else layout['zones'][key]
        offset=getattr(turns,zone)//len(bands)
        for placed in page_contents(anchor,zone,offset,layout['growth_targets']):
            slot=placed.slot
            data=slot.data
            if slot.page_widths:
                page=offset//layout['groups'][zone].stride(slot.key)%len(data)
                data=data[page]
            elif slot.kind=='badge':
                data=(data[0],data[1],placed.width,data[3])
            elif slot.kind=='readings':
                data=reading_page(data,placed.width,layout['reading_gap'],layout['resources_page'])
            result[slot.key]=placed._replace(data=data)
    return result


def paint_item(window,p,placed,mid,dense,overlays,clip,clock_turn=0):
    from resource_compact import paint_badges,paint_clock,paint_mail_status,paint_status,paint_values
    slot,x,width,data = placed
    height = content_size(window).height()
    rect = QRectF(x,mid-height/2,width,height)
    if slot.kind=='value':
        window.compact_bounds.extend(paint_values(window,p,[data],x,mid,width,dense,[width],clip,overlays))
    elif slot.kind=='readings':
        rows,sizes=zip(*data[0])
        window.compact_bounds.extend(paint_values(window,p,rows,x,mid,width,dense,sizes,clip,overlays))
    elif slot.kind=='badge':
        kind,label,_,wanted = data
        paint_badges(window,p,[(kind,label,width,wanted)],x+width,mid,overlays)
    elif slot.kind=='device':
        kind,side,_,label = data
        window.service.indicators.paint(p,[(kind,min(side,width),width,label)],x,mid,window.colors,overlays)
    elif slot.kind=='status':
        paint_status(window,p,data,x,width,mid)
    elif slot.kind=='mail':
        paint_mail_status(window,p,rect)
    elif slot.kind=='clock':
        paint_clock(window,p,data,x,width,mid,clock_turn)
    # The face and the runner have independently animated paint layers.


class PageTransition:
    """Paint only the outgoing and incoming slots over the stationary layer."""
    def __init__(self,window,items):
        self.items=items
        self.damage=QRegion()
        for area,*_ in items:
            self.damage|=QRegion(window_rect(window,area).toAlignedRect().adjusted(-1,-1,1,1))
        # paint_item records hit targets as it draws. Start each frame with
        # just the fixed targets so the moving ones cannot accumulate.
        self.fixed={name:getattr(window,name) for name in (
            'compact_bounds','compact_shown','compact_providers','compact_ai_hits',
            'reminder_bounds','reminder_kinds','status_bounds')}
        self.media=window.compact_media

    def paint(self,window,p,dense,scroll):
        for name,hits in self.fixed.items():
            setattr(window,name,hits.copy())
        window.compact_media=self.media
        _,progress,direction=scroll
        eased=progress*progress*(3-2*progress)
        for area,placed,entering,turn in self.items:
            dy=area.height()*direction*(entering-eased)
            visible=area.intersected(area.translated(0,dy))
            if visible.isEmpty():continue
            p.save()
            p.setClipRect(visible,Qt.IntersectClip)
            paint_item(window,p,placed,area.center().y()+dy,dense,None,visible,turn)
            p.restore()
            # Value hits are already clipped by paint_values. Keep the two
            # halves of a reminder or mail transition independently clickable.
            slot=placed.slot
            if slot.kind=='badge':
                window.reminder_bounds[-1]=window.reminder_bounds[-1].intersected(window_rect(window,visible))
            elif slot.kind in ('mail','status') and slot.key in window.status_bounds:
                window.status_bounds[slot.key]=window.status_bounds[slot.key].intersected(window_rect(window,visible))


def paint_page(window,p,layout,scroll,overlays):
    current = layout['positions']
    calendar_page = clock_turn(layout,window.page_turns)
    size = content_size(window)
    mid = size.height()/2
    clip = QRectF(0,0,size.width(),size.height())
    if not scroll:
        for placed in current.values():
            paint_item(window,p,placed,mid,layout['dense'],overlays,clip,calendar_page)
        return
    previous=scroll[0]
    before = positions(layout,previous)
    height=compact_text_height(window.service.cfg,size.height())
    moving=[]
    for entering,slots,other,turn in ((0,before,current,clock_turn(layout,previous)),(1,current,before,calendar_page)):
        for key,placed in slots.items():
            if placed==other.get(key):
                if entering:paint_item(window,p,placed,mid,layout['dense'],overlays,clip,calendar_page)
            else:
                area=QRectF(placed.x,mid-height/2,placed.width,height)
                moving.append((area,placed,entering,turn))
    transition=PageTransition(window,moving)
    if overlays is None:transition.paint(window,p,layout['dense'],scroll)
    else:overlays.page_turn=transition


def ball_layout(window,limit,height=None,*,scale=None):
    """The ball has a round main icon and a short row of optional companions."""
    from resource_compact import badge_slots
    height = content_size(window).height() if height is None else height
    scale = content_scale(window) if scale is None else scale
    cfg = window.service.cfg
    diameter=min(round(ball_diameter(cfg)/scale),height,limit)
    stamp = ('ordered-ball',limit,height,scale,diameter)
    cached = getattr(window,'_compact_cache',None)
    if cached and cached[0]==stamp:return cached[1]
    reading = getattr(window.service.deck,'ball_quota',None)
    has_ring = reading and cfg['resource_ai'] and cfg['resource_compact_ai'] and component_location(cfg,'ai')=='capsule'
    core = 'face' if cfg['resource_face'] or not has_ring else 'ai'
    items = {core:Slot(core,'ball',diameter)}
    if has_ring:
        items['ai'] = Slot('ai','quota',diameter if core=='ai' else 26,(reading,))
    if cfg['resource_mail'] and cfg['resource_mail_icon']:
        items['mail'] = Slot('mail','mail',22)
    if cfg['resource_runner_enabled']:
        items['runner'] = Slot('runner','runner',RUNNER_SLOT)
    alerts = window.service.reminders()
    for index,(kind,label) in enumerate(alerts):
        timer = kind in ('stopwatch','stopwatch_paused','alarm','alarm_due')
        if index and not timer:continue
        key = badge_key(kind,True)
        chip = badge_slots(window,[(kind,label)],max(25,limit),limit)[0][0]
        items[key] = Slot(key,'badge',chip[2]+GAP if timer else 25,chip)
    indicators = window.service.indicators
    if indicators:
        for cell in indicators.cells(4096,height):
            key = device_key(cell[0])
            items[key] = Slot(key,'device',cell[2]+GAP,cell)
    order = display_order(cfg)
    keys = [key for key in order if key in items]
    zones=item_zones(cfg,order)
    widths={zones[core]:diameter}
    kept = {core}
    for key in keys:
        if key==core:continue
        zone=zones[key]
        candidate={**widths,zone:widths.get(zone,0)+items[key].width}
        if aligned_span(candidate,0)<=limit:
            widths=candidate
            kept.add(key)
    slots = [Placed(items[key],0,items[key].width,items[key].data) for key in keys if key in kept]
    result = align_slots(slots,zones,limit,0,0),aligned_span(widths,0)
    window._compact_cache = (stamp,result)
    return result


def ball_slots(window,limit,height=None):
    return ball_layout(window,limit,height)[0]


def paint_ball(window,p,overlays=None):
    from resource_compact import compact_face_width,paint_ball_meter,paint_ball_quota
    size = content_size(window)
    scale = content_scale(window)
    positions = ball_slots(window,size.width())
    mid = size.height()/2
    for placed in positions.values():
        slot,x,width,data = placed
        inset=1/scale
        rect = QRectF(x+inset,inset,width-2*inset,size.height()-2*inset)
        if slot.kind=='ball':
            if window.service.cfg['resource_face']:
                height=min(window.height(),window.width(),ball_diameter(window.service.cfg))
                window.liquid.paint_face(p,rect.center(),compact_face_width(window.service.cfg,height))
            else:
                paint_ball_meter(window,p,rect)
        elif slot.kind=='quota':
            side=min(34,min(rect.width(),rect.height())-2/scale)
            ring=QRectF(0,0,side,side);ring.moveCenter(rect.center())
            paint_ball_quota(window,p,ring,data[0])
            window.compact_ai_hits.append((window_rect(window,ring),data[0]))
        elif slot.kind in ('badge','device'):
            paint_item(window,p,placed._replace(x=x+GAP/2,width=width-GAP),mid,True,overlays,rect)
        else:
            paint_item(window,p,placed,mid,True,None,rect)
    runner=window.service.runners.get('capsule')
    if runner and 'runner' in positions:runner.paint(p,window)
