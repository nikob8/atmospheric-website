"""Where the weather holds up flights in the US. For update_unusual.py.

The Federal Aviation Administration says at https://nasstatus.faa.gov which airports take fewer planes than want to come, why, and how long
these have to wait on average. It has no archive, so what this saw is kept for the three weeks. Only delays that the weather causes
count. They go on the card of the storm that they belong to. Where there is none, very long ones are an event of their own.

No free source like this is known for other parts of the world.
"""
import datetime as dt
import json
import re

import news

STATUS = 'https://nasstatus.faa.gov/api/airport-events'
LONG = 45  # minutes on average, to be on a card
VERY_LONG = 120  # to be an event
NEAR = 300  # km from an airport to the weather that is to blame
TOGETHER = 500  # km between two airports of one event
KEEP = dt.timedelta(days=21)
WEATHER = {  # what the reasons are called, and how to say it
    r'thunder|t-?storm|lightning': 'thunderstorms', r'tornado': 'tornadoes', r'hurricane|tropical': 'a tropical storm', r'snow|\bice\b|icing|freez|sleet|blizzard': 'snow or ice', r'\b(?:cross|head|tail)?winds?\b|\bgust': 'wind', r'\bfog|visib': 'fog',
    r'ceiling|cloud': 'low clouds', r'\brain|flood|\bshower': 'rain', r'volcan|\bash\b': 'volcanic ash', r'smoke': 'smoke', r'\bdust|\bsand': 'dust', r'^wx|weather|storm': 'the weather',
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
    """The delays that an airport has now because of the weather: [from, until, minutes on average, the least if that is
    known and not the average, the most, why, whether for flights to or from there]."""
    program, stop = airport.get('groundDelay'), airport.get('groundStop')
    for one in filter(None, (program, stop)):
        why = reason(one.get('impactingCondition'))
        if why and one.get('startTime') and one.get('endTime'):
            yield moment(one['startTime']), moment(one['endTime']), round(one.get('avgDelay') or 0), None, round(one.get('maxDelay') or 0), why, 'to'
    for way, name in ('to', 'arrivalDelay'), ('from', 'departureDelay'):  # these have a range, and it is not known until when
        one = airport.get(name) or {}
        why, there = reason(one.get('reason')), one.get('arrivalDeparture') or {}
        if why:
            least, most = minutes(there.get('min')), minutes(there.get('max'))
            yield now, now + dt.timedelta(hours=1), (least + most) // 2, least, most, why, way


def read(now, known):
    """The long delays of the last three weeks: those that are known, with what there is now. Each is for one airport, and one for as long as it goes on.
    One that is no longer there is over, whenever it was to end."""
    kept, seen = [one for one in known if now - moment(one['until']) < KEEP], set()
    for airport in json.loads(news.ask(STATUS)):
        code = airport['airportId']
        for start, end, average, least, longest, why, way in delays(airport, now):
            if average < LONG or end <= now:
                continue
            same = next((one for one in kept if one['airport'] == code and moment(one['until']) >= start - dt.timedelta(hours=2)), None)
            about = {'average': average, 'least': least, 'longest': longest, 'why': why, 'way': way}
            if same:  # the worst of it counts, but it can end sooner than they thought
                same |= {'from': min(iso(start), same['from']), 'until': max(iso(end), same['until']) if code in seen else iso(end)} | (about if average > same['average'] else {})
            else:
                at = [round(float(airport[side]), 2) for side in ('longitude', 'latitude')]
                kept.append({'airport': code, 'name': airport.get('airportLongName') or code, 'at': at, 'from': iso(start), 'until': iso(end)} | about)
            seen.add(code)
    return [one if one['airport'] in seen else one | {'until': min(one['until'], iso(now))} for one in kept if one['airport'] in seen or one['from'] < iso(now)]


def told(delays):
    """What a card needs to know of some delays, of which the longest come first: that of each airport, for up to three."""
    worst = {}
    for one in delays:
        worst.setdefault(one['airport'], {key: one[key] for key in ('airport', 'name', 'average', 'least', 'longest', 'why', 'way') if one.get(key) is not None})
    return list(worst.values())[:3]


def blamed(event, one):
    """Whether an event is the weather that a delay is from."""
    return event['kind'] in CAUSES and event['from'] < one['until'] and one['from'] < event['until'] and news.apart(one['at'], [event['at'], *event.get('spots', ())]).min() < NEAR


def add(events, known, within):
    """Put the delays on the cards of the events that they belong to, and give events of their own to the long ones that are left. within(one): whether a delay is
    of the time that the events are of."""
    left = sorted((one for one in known if within(one)), key=lambda one: -one['average'])
    whole = []
    for event in events:
        here = [one for one in left if blamed(event, one)]
        whole.append(event | {'flights': told(here)} if here else event)
        left = [one for one in left if not any(one is other for other in here)]
    while left and left[0]['average'] >= VERY_LONG:
        worst = left[0]
        here = [one for one in left if one['from'] < worst['until'] and worst['from'] < one['until'] and news.apart(worst['at'], [one['at']])[0] < TOGETHER]
        left = [one for one in left if not any(one is other for other in here)]
        whole.append({
            'kind': 'delay', 'at': worst['at'], 'spots': [one['at'] for one in here], 'from': min(one['from'] for one in here), 'until': max(one['until'] for one in here),
            'flights': told(here), 'news': [], 'reports': 0, 'did': [],
        })
    return whole
