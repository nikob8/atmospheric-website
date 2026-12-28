"""Where the weather holds up flights in the US. For update_unusual.py.

The Federal Aviation Administration says at https://nasstatus.faa.gov which airports take fewer planes than want to come, why, and how long
these have to wait on average. It has no archive, so what this saw is kept for the three weeks. Only delays that the weather causes
count. They go on the card of the storm that they belong to. Where there is none, very long ones are an event of their own.

Nobody else tells this for free, for any other part of the world.
"""
import datetime as dt
import json
import re

import news
from update_weather import get

STATUS = 'https://nasstatus.faa.gov/api/airport-events'
LONG = 45  # minutes on average, to be on a card
VERY_LONG = 120  # to be an event, which happens on some forty days a year
NEAR = 300  # km from an airport to the weather that is to blame
TOGETHER = 500  # km between two airports of one event
KEEP = dt.timedelta(days=21)
WEATHER = {  # what the reasons are called, and how to say it
    r'thunder|t-?storm|lightning': 'thunderstorms', r'tornado': 'tornadoes', r'hurricane|tropical': 'a tropical storm', r'snow|\bice\b|icing|freez|sleet|blizzard': 'snow or ice', r'wind': 'wind', r'fog|visib': 'fog',
    r'ceiling|cloud': 'low clouds', r'rain|flood': 'rain', r'volcan|ash\b': 'volcanic ash', r'smoke': 'smoke', r'dust|sand': 'dust', r'^wx|weather|storm': 'the weather',
}
# The kinds of events that can be to blame.
CAUSES = {'wind', 'low', 'snow', 'rain', 'storm', 'ice', 'fog', 'flood', 'tornado', 'dust', 'smoke', 'volcano', 'cold'}


def iso(when):
    return when.strftime('%Y-%m-%dT%H:%M:%SZ')


def moment(when):
    return dt.datetime.fromisoformat(when)


def reason(text):
    """What the weather does by the reason that is given, or None if it is something else, such as too many planes."""
    return next((plain for words, plain in WEATHER.items() if re.search(words, text or '', re.I)), None)


def minutes(text):
    """As in: 1 hour and 5 minutes."""
    return sum(int(number) * (60 if unit == 'hour' else 1) for number, unit in re.findall(r'(\d+) (hour|minute)', text or ''))


def delays(airport, now):
    """The delays that an airport has now because of the weather: [from, until, minutes on average, the most, why, whether for flights to or from there]."""
    program, stop = airport.get('groundDelay'), airport.get('groundStop')
    for one in filter(None, (program, stop)):
        why = reason(one.get('impactingCondition'))
        if why and one.get('startTime') and one.get('endTime'):
            yield moment(one['startTime']), moment(one['endTime']), round(one.get('avgDelay') or 0), round(one.get('maxDelay') or 0), why, 'to'
    for way, name in ('to', 'arrivalDelay'), ('from', 'departureDelay'):  # these have a range, and it is not known until when
        one = airport.get(name) or {}
        why, there = reason(one.get('reason')), one.get('arrivalDeparture') or {}
        if why:
            least, most = minutes(there.get('min')), minutes(there.get('max'))
            yield now, now + dt.timedelta(hours=1), (least + most) // 2, most, why, way


def read(now, known):
    """The long delays of the last three weeks: those that are known, with what there is now. Each is for one airport, and one for as long as it goes on."""
    kept = [one for one in known if now - moment(one['until']) < KEEP]
    for airport in json.loads(get(STATUS)):
        code, at = airport['airportId'], [round(float(airport['longitude']), 2), round(float(airport['latitude']), 2)]
        for start, end, average, longest, why, way in delays(airport, now):
            if average < LONG or end <= now:
                continue
            same = next((one for one in kept if one['airport'] == code and moment(one['until']) >= start - dt.timedelta(hours=2)), None)
            if same:  # the worst of it counts, but it can end sooner than they thought
                same |= {'until': iso(end)} | ({'average': average, 'longest': longest, 'why': why, 'way': way} if average > same['average'] else {})
            else:
                kept.append({'airport': code, 'name': airport.get('airportLongName') or code, 'at': at, 'from': iso(start), 'until': iso(end), 'average': average, 'longest': longest, 'why': why, 'way': way})
    return kept


def told(one):
    """What a card needs to know of a delay."""
    return {key: one[key] for key in ('airport', 'name', 'average', 'longest', 'why', 'way')}


def add(events, known, within):
    """Put the delays on the cards of the events that they belong to, and give events of their own to the long ones that are left. within(one): whether a delay is
    of the time that the events are of."""
    left = sorted((one for one in known if within(one)), key=lambda one: -one['average'])
    whole = []
    for event in events:
        here = [one for one in left if event['kind'] in CAUSES and event['from'] < one['until'] and one['from'] < event['until'] and news.apart(one['at'], [event['at'], *event.get('spots', ())]).min() < NEAR]
        whole.append(event | {'flights': [told(one) for one in here][:3]} if here else event)
        left = [one for one in left if not any(one is other for other in here)]
    while left and left[0]['average'] >= VERY_LONG:
        worst = left[0]
        here = [one for one in left if one['from'] < worst['until'] and worst['from'] < one['until'] and news.apart(worst['at'], [one['at']])[0] < TOGETHER]
        left = [one for one in left if not any(one is other for other in here)]
        whole.append({
            'kind': 'delay', 'at': worst['at'], 'spots': [one['at'] for one in here], 'from': min(one['from'] for one in here), 'until': max(one['until'] for one in here),
            'flights': [told(one) for one in here][:3], 'news': [], 'reports': 0, 'did': [],
        })
    return whole
