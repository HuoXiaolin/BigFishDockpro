"""Offline illustrations, verses and Chinese civil dates for the desktop almanac."""
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from types import MappingProxyType
import json
from pathlib import Path
import sys

from almanac_verses import VERSES
from calendar_details import SOLAR, civil_festivals, lunar_details, next_civil_festivals

ASSETS = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1])) / 'assets' / 'almanac'
FIRST_DAY, LAST_DAY = date(1901, 1, 1), date(2099, 12, 31)

JANUARY_ORDER = tuple((
    '小寒 大寒 立春 雨水 惊蛰 春分 清明 谷雨 立夏 小满 芒种 夏至 '
    '小暑 大暑 立秋 处暑 白露 秋分 寒露 霜降 立冬 小雪 大雪 冬至'
).split())


@dataclass(frozen=True)
class Illustration:
    name: str
    key: str
    verses: tuple
    paper: str
    accent: str


# Both editions share the paper and ink. Rotation changes the scene without
# flashing a different background behind the date and countdowns.
_ARTWORK = {
    '立春': ('spring-1', '#e3f3cf', '#386820'),
    '雨水': ('spring-2', '#d7edf6', '#176281'),
    '惊蛰': ('spring-3', '#eee2fb', '#893c67'),
    '春分': ('spring-4', '#d7f2fe', '#176282'),
    '清明': ('spring-5', '#dcf1ee', '#246358'),
    '谷雨': ('spring-6', '#e7f4d6', '#3f6a27'),

    '立夏': ('summer-1', '#daf3da', '#226538'),
    '小满': ('summer-2', '#f8f0be', '#755015'),
    '芒种': ('summer-3', '#fce9b7', '#875217'),
    '夏至': ('summer-4', '#d6f4fc', '#17558b'),
    '小暑': ('summer-5', '#d2efea', '#056669'),
    '大暑': ('summer-6', '#ffe0d2', '#963645'),

    '立秋': ('autumn-1', '#fff1c8', '#815119'),
    '处暑': ('autumn-2', '#ffe0cd', '#944522'),
    '白露': ('autumn-3', '#dbedf9', '#285a89'),
    '秋分': ('autumn-4', '#ffe4b0', '#8c4218'),
    '寒露': ('autumn-5', '#e5e2fa', '#644784'),
    '霜降': ('autumn-6', '#ffdbce', '#a63828'),

    '立冬': ('winter-1', '#fae4ca', '#8d471d'),
    '小雪': ('winter-2', '#deeff1', '#276572'),
    '大雪': ('winter-3', '#cce5ff', '#164d8d'),
    '冬至': ('winter-4', '#ffdfd2', '#9f3427'),
    '小寒': ('winter-5', '#e2e7fa', '#3e5191'),
    '大寒': ('winter-6', '#d5f3f3', '#9b2847'),

    '春节': ('festivals-a-1', '#8c1722', '#ffd68c'),
    '元宵节': ('festivals-a-2', '#182e59', '#ffc087'),
    '龙抬头': ('festivals-a-3', '#cdeeea', '#126465'),
    '端午节': ('festivals-a-4', '#d4f4e1', '#096149'),
    '七夕': ('festivals-a-5', '#342760', '#ffbfe1'),
    '中元节': ('festivals-a-6', '#143950', '#ffca93'),

    '中秋节': ('festivals-b-1', '#152d5b', '#ffda86'),
    '重阳节': ('festivals-b-2', '#fce5ba', '#8b431a'),
    '腊八节': ('festivals-b-3', '#f7d8dc', '#8b2848'),
    '北方小年': ('festivals-b-4', '#ffe2d4', '#ad3320'),
    '南方小年': ('festivals-b-5', '#fbe9ca', '#885025'),
    '除夕': ('festivals-b-6', '#591730', '#ffd782'),

    '上巳节': ('festivals-c-1', '#ffdfdf', '#953655'),
    '寒衣节': ('festivals-c-2', '#dce1f2', '#444e79'),
    '下元节': ('festivals-c-3', '#123b42', '#a9f0e5'),

    '母亲节': ('civil-mothers-day', '#ffdae6', '#a12a4c'),
    '父亲节': ('civil-fathers-day', '#d6edfa', '#17567d'),
    '感恩节': ('civil-thanksgiving', '#fce1bd', '#8a3a18'),

    '元旦': ('civil-new-year', '#dfeaff', '#73477a'),
    '情人节': ('civil-valentines-day', '#ffdae4', '#b01843'),
    '妇女节': ('civil-womens-day', '#ebdfff', '#67409b'),
    '植树节': ('civil-arbor-day', '#dcf3c7', '#356b2c'),
    '愚人节': ('civil-april-fools', '#cbf4f5', '#105487'),
    '劳动节': ('civil-labour-day', '#ffe7c3', '#804316'),

    '青年节': ('civil-youth-day', '#cef1fe', '#006085'),
    '护士节': ('civil-nurses-day', '#dbf5f2', '#086364'),
    '儿童节': ('civil-childrens-day', '#d3edff', '#135b97'),
    '建党节': ('civil-party-day', '#9b2023', '#ffe6a4'),
    '建军节': ('civil-army-day', '#dfeacb', '#405f2b'),
    '教师节': ('civil-teachers-day', '#d8f0e3', '#195c4f'),

    '国庆节': ('civil-national-day', '#a51920', '#ffd48c'),
    '万圣夜': ('civil-halloween-eve', '#332044', '#ffbe73'),
    '万圣节': ('civil-halloween', '#eae3f8', '#5b428e'),
    '平安夜': ('civil-christmas-eve', '#162f4d', '#ffd99d'),
    '圣诞节': ('civil-christmas', '#103d34', '#ffde9e'),
}
ART = {name: Illustration(name, key, VERSES[name], paper, accent)
       for name, (key, paper, accent) in _ARTWORK.items()}
CIVIL_HOLIDAYS = {day: ART[name] for day, name in SOLAR.items()}


@lru_cache(maxsize=1)
def _table():
    payload = json.loads((ASSETS / 'solar-terms.json').read_text(encoding='utf-8'))
    return payload['first_year'], payload['years']


@lru_cache(maxsize=4)
def term_dates(year):
    first, years = _table()
    if not 0 <= year-first < len(years):
        return ()
    digits = years[year-first]
    return tuple((date(year, i//2+1, int(digits[2*i:2*i+2])), name)
                 for i, name in enumerate(JANUARY_ORDER))


@lru_cache(maxsize=16)
def next_festival(day):
    for i in range(1, min(366, (LAST_DAY-day).days)+1):
        on = day + timedelta(days=i)
        name = lunar_details(on)[2]
        if name:
            return name, i
    return '', 0


def next_civil_holiday(day):
    names, distance = next_civil_festivals(day)
    return '、'.join(names), distance


ROTATION_MINUTES = 10


def verse_index(now):
    return (now.hour*60 + now.minute) // ROTATION_MINUTES % 4


def edition(now):
    return verse_index(now) % 2


def until_rotation(now):
    boundary = now.replace(second=0, microsecond=0) + timedelta(minutes=ROTATION_MINUTES-now.minute%ROTATION_MINUTES)
    return max(1, int((boundary-now).total_seconds()*1000)+1)


@dataclass(frozen=True)
class AlmanacDay:
    day: date
    lunar: str
    term: str
    term_today: bool
    next_term: str
    days_left: int
    festival: str
    civil_names: tuple

    @property
    def civil_festival(self):
        return '、'.join(self.civil_names)

    @property
    def events(self):
        return tuple(filter(None, (*self.civil_names, self.festival, self.term if self.term_today else '')))

    def card(self, choice=0):
        events = self.events
        name = events[choice % len(events)] if events else self.term
        return ART[name]

    def civil_countdown(self):
        if self.civil_festival:
            return f'今日{self.civil_festival}'
        holiday, distance = next_civil_holiday(self.day)
        return f'距{holiday} {distance} 天'

    def badge_due(self, categories):
        return (('term' in categories and self.term_today) or ('lunar' in categories and bool(self.festival))
                or ('civil' in categories and bool(self.civil_names)))

    @lru_cache(maxsize=64)
    def badge_lines(self, categories=('term','lunar','civil')):
        entries = []
        if 'term' in categories:
            entries.append((self.term, 0) if self.term_today else (self.next_term, self.days_left))
        if 'lunar' in categories:
            entries.append((self.festival, 0) if self.festival else next_festival(self.day))
        if 'civil' in categories:
            civil, days = (self.civil_names, 0) if self.civil_names else next_civil_festivals(self.day)
            entries.extend((name, days) for name in civil)
        # Start with today's event, then keep cycling through the three calendars.
        start = next((i for i, (name, left) in enumerate(entries) if name and left == 0), 0)
        rows = {}
        for name, left in entries[start:] + entries[:start]:
            if name:
                short = '新春' if name == '春节' else name.removesuffix('节')
                countdown = f'{left}天' if left else '今天'
                rows[short+countdown if left else short] = (short,countdown)
        return MappingProxyType(rows)

    def badge_labels(self, categories=('term','lunar','civil')):
        return tuple(self.badge_lines(categories))

    def badge(self, page=0):
        labels = self.badge_labels()
        return labels[page % len(labels)]


@lru_cache(maxsize=32)
def almanac(day):
    if not FIRST_DAY <= day <= LAST_DAY:
        return None
    entries = term_dates(day.year-1) + term_dates(day.year) + term_dates(day.year+1)
    at = bisect_right(entries, day, key=lambda entry: entry[0])
    previous, term = entries[at-1] if at else (None, '冬至')
    upcoming, name = entries[at]
    _, lunar, festival = lunar_details(day)
    return AlmanacDay(day, lunar, term, previous == day, name, (upcoming-day).days, festival, civil_festivals(day))
