"""What was unusual on each day of the last three weeks. For update_unusual.py.

A forecast can be wrong, so what a circle said before is not kept. When a day is over, it is looked at again, and what is
found then is what stays. Days that are missing are looked at too, the latest first, for as long as there is time. So a gap
closes by itself, and the three weeks fill up at the start.

What is kept is {day: {source: events}}. A number in place of the events is how often looking at that day went wrong. Such days are
tried again, but after the others.
"""
import datetime as dt
import sys
import time

import news

DAYS = 21
FAILS = 2  # after so many days that went wrong one after the other, the source is likely down, so leave the rest for the next time
NEAR = 250  # km from an event of one day to the same one on the next


def fill(kept, now, finders, until, save):
    """Look at the days that are over and have not been looked at. finders: for each source how many hours after the end of a day all of it
    is there, and a function that takes the day and gives its events. until: when to begin no more, on the clock of time.monotonic().
    save() is called after each day, because the program can be stopped."""
    days = [now.date() - dt.timedelta(days=back) for back in range(1, DAYS + 1)]
    for day in set(kept) - {str(day) for day in days}:
        del kept[day]
    for source, (wait, find) in finders.items():
        failed, there = 0, {day: kept.setdefault(str(day), {}) for day in days}
        left = [day for day in days if not isinstance(there[day].get(source), list) and day <= (now - dt.timedelta(days=1, hours=wait)).date()]
        for day in sorted(left, key=lambda day: there[day].get(source, 0)):  # the latest first, as it was
            if time.monotonic() > until:
                return
            try:
                there[day][source], failed = find(day), 0
            except Exception as error:
                print(f'{source} on {day}: {error!r}', file=sys.stderr)
                there[day][source] = there[day].get(source, 0) + 1
                failed += 1
            save()
            if failed == FAILS:
                break


def near(event, other, far):
    """Whether two events are within so many km of each other, as far as is known where they reach."""
    return min(news.apart(event['at'], [other['at'], *other.get('spots', ())]).min(), news.apart(other['at'], [event['at'], *event.get('spots', ())]).min()) < far


def follow(kept, source, alike, far=NEAR, gap=1):
    """The events of one source, where those that went on from one day to the next are one: that of the worst day, with when it began and
    ended. alike(event, other) says whether they are of the same sort, and gap how many days can be between two, so 1 is without a day off."""
    done = []  # [the last day, the event]
    for day in sorted(kept):
        events, today = kept[day].get(source), dt.date.fromisoformat(day)
        for event in events if isinstance(events, list) else ():
            same = [one for one in done if (today - one[0]).days <= gap and alike(event, one[1]) and near(event, one[1], far)]
            some = [event, *(one for _, one in same)]
            done = [one for one in done if not any(one is other for other in same)]
            done.append([today, min(some, key=lambda one: one['rank']) | {'from': min(one['from'] for one in some), 'until': max(one['until'] for one in some)}])
    return [event for _, event in done]
