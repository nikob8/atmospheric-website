"""Where forecasters outside of the US write about the weather, and those of the US about the tropical cyclones of the world. For discussions.py.

Few weather services let everyone use what their forecasters write. These do:

Germany         Deutscher Wetterdienst (CC BY 4.0), in German
Netherlands     KNMI (CC0, with KNMI as the source, which has no part in this and does not need to agree with it), in Dutch
Spain           AEMET (with AEMET as the source), in Spanish, and only when something special is going on
Canada          Environment and Climate Change Canada (its end-use licence), about the Prairies and the Arctic
Hong Kong       Hong Kong Observatory (the terms of data.gov.hk)
Oceans          National Hurricane Center and Joint Typhoon Warning Center of the US, which are free to use. The first one is with the other
                discussions of the US

None of these needs a key. Each reader turns what a service sends into [when it was written, address for people, parts], and each part is a
title, which may name days and regions, with the text below it.
"""
import datetime as dt
import html
import json
import re
import zoneinfo
from typing import Callable, NamedTuple

import regions
from tongues import DUTCH, ENGLISH, GERMAN, SPANISH, Tongue
from update_weather import UTC

RELAY = 'https://tgftp.nws.noaa.gov/data/raw/'
LASTS = dt.timedelta(hours=30)  # how long what they write counts. Most write once or twice a day


class Service(NamedTuple):
    by: str
    tongue: Tongue
    home: list  # what it writes about if it names no place: longitude, latitude, and how many km around that
    pages: dict  # what to ask for, and the address for people, if that is another one
    read: Callable


def moment(day, month, year, hour, minute, zone=UTC):
    return dt.datetime(*(int(x) for x in (year, month, day, hour, minute)), tzinfo=zone).astimezone(UTC)


def lines(page):
    """The text of a web page, each heading and paragraph on lines of its own."""
    page = re.sub(r'(?s)<(script|style)\b.*?</\1>', '', page)
    page = re.sub(r'(?i)<(h\d)\b[^>]*>', '\n\n# ', re.sub(r'(?i)</?(?:p|div|br|/h\d|li)\b[^>]*>|</h\d>', '\n\n', page))
    return re.sub(r'[ \t\r]+', ' ', html.unescape(re.sub(r'<[^>]+>', '', page)))


def german(raw):
    """The text is about one day after the other. How the models differ comes in between, and is left out."""
    text = raw.decode('latin-1')
    when = re.search(r'ausgegeben am \w+, den (\d\d)\.(\d\d)\.(\d{4}) um (\d\d?)(?:[.:](\d\d))? UTC', text)
    parts, kept = [['', []]], True
    for line in text[when.end():].splitlines():
        if re.match(r'\s*(?:\d\. Folgetag|Entwicklung von|(?:Mon|Diens|Donners|Frei|Sams|Sonn)tag, |Mittwoch, )', line) and re.search(r'\d\d\.\d\d\.\d{4}', line):
            parts.append([line.strip(' :'), []])
            kept = True
        elif re.match(r'(?:Modellvergleich|Konsistenz|Clusteranalyse|Basis für|GWL|Entwicklung der Großwetterlage)', line):
            kept = False
        elif re.match(r'(?:Schlagzeile|Fazit)', line):
            parts.append(['', []])
            kept = True
        elif re.match(r'(?:[A-ZÄÖÜ][\w ]+:|Synoptische Entwicklung .*|[-_ ]+)\s*$', line):
            kept = kept or line[0].isalpha()
            parts[-1][1].append('')
        elif kept:
            parts[-1][1].append(re.sub(r'^([A-ZÄÖÜ/ -]{4,}): ?', '\n', line))
    return when and moment(*when.groups()[:4], when[5] or 0), [(title, '\n'.join(body)) for title, body in parts]


def dutch(raw):
    text = lines(raw.decode('utf-8', 'replace'))
    when = re.search(r'Uitgifte: (\d\d?)/(\d\d?)/(\d{4}) (\d\d?)[.:](\d\d)', text)
    valid = re.search(r'[Gg]eldig (?:van|tot)[^\n]*', text)
    body = '\n\n'.join(part[1] for part in re.findall(r'# ([^\n]*)\n((?:(?!\n# |Uitgifte:|Paraaf).)*)', text, re.S) if not re.match('Guidance|Modelb|Zicht|Aandacht', part[0]))
    return when and moment(*when.groups(), zoneinfo.ZoneInfo('Europe/Amsterdam')), [(valid[0] if valid else '', body)]


def spanish(raw):
    text = lines(raw.decode('iso-8859-15'))
    when = re.search(r'Fecha de elaboraci.n:\s*\w+, (\d\d?) de (\w+) de (\d{4}), a las (\d\d?):(\d\d)', text)
    if not when or 'No existe información de este tipo en vigor' in text:
        return None, []
    day, month, year, hour, minute = when.groups()
    body = re.split(r'Nota:|Descargar predicción|© AEMET', text[when.end():])[0]
    parts = re.split(r'\n# ([^\n]*)', body)
    return moment(day, SPANISH.months.index(month.lower()) + 1, year, hour, minute, zoneinfo.ZoneInfo('Europe/Madrid')), [('', parts[0]), *zip(parts[1::2], parts[2::2])]


PROVINCES = {'AB': 'Alberta', 'SK': 'Saskatchewan', 'MB': 'Manitoba', 'NT': 'Northwest Territories', 'NWT': 'Northwest Territories', 'NU': 'Nunavut', 'YT': 'Yukon', 'BC': 'British Columbia', 'ON': 'Ontario'}
PLACES = [
    'Sachs Harbour', 'Baffin Island', 'Baffin Bay', 'Davis Strait', 'Haida Gwaii', 'Victoria Island', 'Beaufort Sea', 'Arctic Ocean', 'Arctic Islands', 'Kivalliq', 'Kitikmeot', 'Qikiqtaaluk', 'Mackenzie', 'Hudson Bay', 'James Bay',
    'Great Slave Lake', 'Great Bear Lake', 'Lake Winnipeg', 'Lake Athabasca', 'Peace River', 'Foxe Basin', 'Banks Island', 'Ellesmere Island', 'Grise Fiord', 'Cambridge Bay', 'Prairies', 'Foothills', 'Red River Valley', 'Interlake', 'Alaska', 'Greenland',
]
NAMES = re.compile(r'\b(?:MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY|JANUARY|FEBRUARY|MARCH|APRIL|JUNE|JULY|AUGUST|SEPTEMBER|OCTOBER|NOVEMBER|DECEMBER|ARCTIC|PACIFIC|ATLANTIC|INDIAN OCEAN|ROCKY MOUNTAINS|CELSIUS|CHRISTMAS)\b')
SMALL = {'KM/H': 'km/h', 'MM': 'mm', 'CM': 'cm', 'KT': 'kt', 'KTS': 'kts', 'KM': 'km', 'FT': 'ft', 'NM': 'nm', 'AM': 'am', 'PM': 'pm'}
KEPT = re.compile(r'\b(?:BC|AB|SK|MB|NT|NWT|NU|YT|TC|TD|TY|STY|STR|LLCC|MSI|VWS|SST|SSTS|JTWC|PGTW|CDO|ASCAT|SAR|GFS|ECMWF|UTC|BLSN|SM|\d+[A-Z]+\d*|[A-Z]+\d+\w*)\b')


def calm(text, names=()):
    """A text that is all in capitals, as people write. names: what else begins with a capital."""
    text = re.sub(r'(?<=\d)( ?)(MB|KM/H|KTS?)\b', lambda one: one[1] + one[2].lower(), text)
    proper = {word: word.title() for word in NAMES.findall(text)} | {name.upper(): name for name in names}
    kept = {word: word for word in KEPT.findall(text)}
    known = SMALL | kept | proper
    pattern = re.compile(r'\b(?:' + '|'.join(re.escape(word) for word in sorted(known, key=len, reverse=True)) + r')\b')
    done, last = [], 0
    for one in pattern.finditer(text):
        done += [text[last:one.start()].lower(), known[one[0]]]
        last = one.end()
    whole = ''.join(done) + text[last:].lower()
    return re.sub(r'(?:^|(?<=[.!?]\s)|(?<=\n\n))(\s*[a-z])', lambda one: one[1].upper(), whole)


def canadian(raw):
    """All in capitals, and after how the weather is now come the provinces, or parts of them."""
    text = raw.decode('ascii', 'replace')
    when = re.search(r'\bCWWG (\d\d)(\d\d)(\d\d)', text)
    year = re.search(r'\b(20\d\d)\.', text)
    month = re.search(r'\b(' + '|'.join(month.upper() for month in ENGLISH.months) + r')\s+\d+', text)
    parts, names = [], towns_of(*CANADA)
    for title, body in re.findall(r'(?m)^([A-Z][A-Z /,]{1,60})\.\.\.((?:.|\n(?![A-Z][A-Z /,]{1,60}\.\.\.|END/))*)', text):
        if not re.match('ALERTS|SYNOP', title):
            title = re.sub(r'\b[A-Z]{2,3}\b', lambda one: PROVINCES.get(one[0], one[0]), title)
            title = 'Prairies' if 'PRAIRIES' in title and not regions.find(title.title()) else 'High Arctic' if title == 'ARCTIC' else title.title()
            parts.append((title, calm(re.sub(r'\b([A-Z]{2,3})\b(?=[ ,.\n])', lambda one: PROVINCES[one[1]].upper() if one[1] in ('AB', 'SK', 'NWT', 'BC') else one[1], body), names)))
    return when and year and month and moment(when[1], ENGLISH.months.index(month[1].lower()) + 1, year[1], when[2], when[3]), parts


CANADA = [-141, -60, 49, 84]


def towns_of(west, east, south, north):
    """The names of the towns and regions in a part of the world."""
    return [name for name, spots in regions.towns().items() if len(name) > 4 and any(west < x < east and south < y < north for x, y in spots)] + [*regions.cells(), *PROVINCES.values(), *PLACES]


def chinese(raw):
    """What they send are records with some texts in them."""
    about = json.loads(raw)
    tips = about.get('swt')
    if tips is not None:  # one for each warning tip
        return (max(dt.datetime.fromisoformat(tip['updateTime']) for tip in tips).astimezone(UTC), [('', '\n\n'.join(tip['desc'] for tip in tips))]) if tips else (None, [])
    return dt.datetime.fromisoformat(about['updateTime']).astimezone(UTC), [('', '\n\n'.join(about.get(name) or '' for name in ('generalSituation', 'tcInfo', 'forecastDesc', 'outlook')))]


SERVICES = {
    'DWD': Service('Deutscher Wetterdienst, Germany', GERMAN, [10.4, 51.1, 450], {f'https://opendata.dwd.de/weather/text_forecasts/txt/SXDL{number}_DWAV_LATEST': '' for number in (31, 33)}, german),
    'KNMI': Service('KNMI, the Netherlands', DUTCH, [5.3, 52.2, 250], {f'https://www.knmi.nl/nederland-nu/weer/waarschuwingen-en-verwachtingen/extra/guidance-{name}': '' for name in ('modelbeoordeling', 'meerdaagse')}, dutch),
    'AEMET': Service('AEMET, Spain', SPANISH, [-3.7, 40.3, 600], {f'https://www.aemet.es/es/eltiempo/prediccion/destacados/p5_t?tipo=p5{number}tesp1': '' for number in (1, 2, 3)}, spanish),
    'CWWG': Service('Environment and Climate Change Canada', ENGLISH, None, {f'{RELAY}fo/focn45.cwwg..txt': ''}, canadian),
    'HKO': Service('Hong Kong Observatory', ENGLISH, [114.2, 22.3, 300], {
        f'https://data.weather.gov.hk/weatherAPI/opendata/weather.php?dataType={kind}&lang=en': page for kind, page in (
            ('swt', 'https://www.hko.gov.hk/en/'), ('flw', 'https://www.hko.gov.hk/en/wxinfo/currwx/flw.htm'), ('fnd', 'https://www.hko.gov.hk/en/wxinfo/currwx/fnd.htm'))}, chinese),
}


def spot(text, before=''):
    """The first position in a text, such as 14.9S 148.9W, as longitude and latitude."""
    found = re.search(before + r'\s*(\d\d?\.\d)([NS])\s+(\d{1,3}\.\d)([EW])', text)
    return found and [float(found[3]) * (1 if found[4] == 'E' else -1), float(found[1]) * (1 if found[2] == 'N' else -1)]


def typhoons(folder):
    """Which files there may be news of cyclones in, out of the listing of the folder, and when each was put there."""
    for name, when in re.findall(r'>(wd\w\w3\d\.pgtw\.\.txt)</a>\D*?(\d\d-\w{3}-\d{4} \d\d:\d\d)', folder):
        yield f'{RELAY}wd/{name}', dt.datetime.strptime(when, '%d-%b-%Y %H:%M').replace(tzinfo=UTC)


def typhoon(text):
    """What the Joint Typhoon Warning Center writes about one: the day, hour and minute, where it is, and the parts of the text that say something."""
    head, at = re.search(r'^WD\w\w3\d PGTW (\d\d)(\d\d)(\d\d)', text, re.M), spot(text, 'INITIAL POSITION:')
    names = [name.title() for name in re.findall(r'\((\w+)\)\s+WARNING', text)]
    texts = re.findall(r'(?:SATELLITE ANALYSIS, INITIAL POSITION AND INTENSITY DISCUSSION|FORECAST DISCUSSION):\s*((?:(?!\n\s*\n).)*)', text, re.S)
    return head and at and (head.groups(), at, [('', calm(re.sub(r'\s+', ' ', one), names)) for one in texts])
