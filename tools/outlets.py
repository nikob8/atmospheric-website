"""Which news sites count as reliable, and whether one of them is known to be infected or malicious. For news.py and update_unusual.py.

outlets.txt has the sites. A site that is not in it is not used at all, neither to find out what is going on nor for a headline.
What is safe changes from day to day, so before the page links to one of these sites, two lists are asked about it: the sites
that Cloudflare's resolver for families and companies does not lead anyone to, because they spread malware or steal passwords, and
those where URLhaus of abuse.ch has found malware that is still there. Neither needs a key. Both only learn the name of the news site.
"""
import concurrent.futures
import datetime as dt
import hashlib
import http.client
import json
import pathlib
import re
import time
import urllib.request

LIST = pathlib.Path(__file__).with_name('outlets.txt')
RELIABLE = frozenset(line.strip() for line in LIST.read_text(encoding='utf-8').splitlines() if line.strip() and not line.startswith('#'))
EDITION = hashlib.sha256('\n'.join(sorted(RELIABLE)).encode()).hexdigest()[:12]  # another one for every change of the list
LINK = re.compile(r"https://([a-z0-9-]+(?:\.[a-z0-9-]+)+)(/[\w.~!$&'()*+,;=:@%/?#\[\]|-]*)?", re.ASCII)
LONGEST = 1000  # letters in an address

RESOLVER = 'https://security.cloudflare-dns.com/dns-query?type=A&name='
NOWHERE = '0.0.0.0'  # its answer for a site that is not safe
INFECTED = 'https://malware-filter.gitlab.io/malware-filter/urlhaus-filter-hosts-online.txt'
AGAIN = dt.timedelta(hours=6)  # how often to ask
TRUST = dt.timedelta(days=2)  # how long an answer counts if there is no newer one
LARGEST = 20_000_000  # bytes to read of an answer
TIME = 25  # seconds for all sites together


def link(address):
    """The address of an article as the page may use it, or None. Only encrypted ones without anything unusual in them, such as a name and password, or
    letters that only look like others. Most lists still have the old address of some sites, without encryption. Then it is the same with it."""
    address = re.sub(r'^http://([^/:]+)(?::80)?(?=/|$)', r'https://\1', address.strip())
    address = re.sub(r'^https://([^/]*?)(?::443)?(?=/|$)', lambda host: f'https://{host[1].lower()}', address)
    return address if len(address) <= LONGEST and LINK.fullmatch(address) else None


def host(address):
    return LINK.fullmatch(address)[1]


def outlet(name):
    """The site of the list that a host belongs to, or None: news.bbc.co.uk to bbc.co.uk, but not bbc.co.uk.example.com or notbbc.co.uk."""
    parts = name.split('.')
    return next((site for site in ('.'.join(parts[i:]) for i in range(len(parts) - 1)) if site in RELIABLE), None)


def ask(address, accept='*/*'):
    request = urllib.request.Request(address, headers={'User-Agent': 'globe-updater/1', 'Accept': accept})
    with urllib.request.urlopen(request, timeout=10) as answer:
        data = answer.read(LARGEST + 1)
    if len(data) > LARGEST:
        raise ValueError(f'more than {LARGEST} bytes')
    return data.decode('utf-8', 'replace')


def infected():
    """The sites of the list that have a host where malware was found."""
    hosts = re.findall(r'^(?:0\.0\.0\.0|127\.0\.0\.1)\s+([a-z0-9.-]+)\s*$', ask(INFECTED), re.M)
    if len(hosts) < 50:  # or an error page would make everything look clean
        raise ValueError(f'only {len(hosts)} sites in the list of infected ones')
    return sorted({site for site in map(outlet, hosts) if site})


def blocked(name):
    """Whether the resolver leads nobody to a host. Raises an error if it does not know."""
    answer = json.loads(ask(RESOLVER + name, 'application/dns-json'))
    found = [one['data'] for one in answer.get('Answer', []) if one.get('type') == 1]
    if answer.get('Status') == 3:
        return True  # there is no such site, so whoever gets that name next could be anyone
    if answer.get('Status') != 0 or not found:
        raise ValueError(f"no address for {name}: status {answer.get('Status')}")
    return NOWHERE in found


class Checks:
    """What is known about the safety of the sites. known: what this remembers until the next time, which is changed: hosts has for
    each host when it was last asked about and whether it was safe, infected the sites of the last list, and listed when that was."""

    def __init__(self, known, now):
        self.known, self.now, self.asked, self.tired = known, now, set(), False  # tired: a list cannot be had, so do not wait for it again
        hosts = known.setdefault('hosts', {})
        for name in [name for name, (when, _) in hosts.items() if self.age(when) > TRUST]:
            del hosts[name]

    def age(self, when):
        return self.now - dt.datetime.fromisoformat(when)

    def look(self, addresses):
        """Ask about the hosts of some addresses, unless that was done a short time ago."""
        known, stamp, hosts = self.known, self.now.isoformat(timespec='seconds'), self.known['hosts']
        if self.tired:
            return
        try:
            if 'listed' not in known or self.age(known['listed']) > AGAIN:
                known['infected'], known['listed'] = infected(), stamp
        except (OSError, http.client.HTTPException, ValueError) as error:
            self.tired = True
            print(f'the list of infected sites: {error!r}')
        names = sorted(name for name in set(map(host, addresses)) - self.asked if name not in hosts or self.age(hosts[name][0]) > AGAIN)
        self.asked.update(names)
        until, pool = time.monotonic() + TIME, concurrent.futures.ThreadPoolExecutor(8)
        answers = {pool.submit(blocked, name): name for name in names}
        try:
            for answer in concurrent.futures.as_completed(answers, max(0, until - time.monotonic())):
                try:
                    hosts[answers[answer]] = [stamp, not answer.result()]
                except ValueError as error:  # only about this one
                    print(f'whether {answers[answer]} is safe: {error!r}')
        except (OSError, http.client.HTTPException) as error:  # or not all answers came in time
            self.tired = True
            print(f'whether the news sites are safe: {error!r}')
        pool.shutdown(wait=False, cancel_futures=True)

    def bad(self, address):
        """Whether an address is on a site that one of the lists has."""
        name = host(address)
        return outlet(name) in self.known.get('infected', ()) or self.known['hosts'].get(name, ('', True))[1] is False

    def fine(self, address):
        """Whether both lists were asked about an address not long ago, and neither has it."""
        return not self.bad(address) and host(address) in self.known['hosts'] and 'listed' in self.known and self.age(self.known['listed']) <= TRUST

    def late(self):
        """Whether there has been no answer for a day."""
        return 'listed' not in self.known or self.age(self.known['listed']) > dt.timedelta(days=1)
