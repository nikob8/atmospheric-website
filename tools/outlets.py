"""Which news sites count as reliable, and whether one of them is known to be infected or malicious. For news.py and update_unusual.py.

outlets.txt has the sites. A site that is not in it is not used at all, neither to find out what is going on nor for a headline.
What is safe changes from day to day, so before the page links to one of these sites, two lists are asked about it: the sites
that Cloudflare's resolver for families and companies does not lead anyone to, because they spread malware or steal passwords, and
those where URLhaus of abuse.ch has found malware that is still there. Neither needs a key. Both only learn the name of the news site.
"""
import concurrent.futures
import datetime as dt
import email.utils
import hashlib
import json
import pathlib
import re
import time
import unicodedata
import urllib.request

LIST = pathlib.Path(__file__).with_name('outlets.txt')
LINES = frozenset(line.strip() for line in LIST.read_text(encoding='utf-8').splitlines() if line.strip() and not line.startswith('#'))
RELIABLE, NOT = frozenset(line for line in LINES if line[0] != '-'), frozenset(line[1:] for line in LINES if line[0] == '-')
LINK = re.compile(r"https://([a-z0-9-]+(?:\.[a-z0-9-]+)+)(/[\w.~!$&'()*+,;=:@%/?#\[\]|-]*)?", re.ASCII)
LONGEST = 1000  # letters in an address
# Where newspapers have what readers and advertisers write: names in the address of the site, and folders. Anybody could get a headline in there.
READERS = {'blog', 'blogs', 'forum', 'forums', 'foro', 'foros', 'community', 'comunidad', 'homepage', 'members', 'users', 'branded', 'sponsored', 'patrocinados', 'promociones', 'oferplan'}
ADVERTS = re.compile(  # always whole folders, because on many sites the headline is a folder too. _ counts as - here
    r'/(?:(?:ani-)?press-?releases?[^/]*|company-releases|contributor-content|immediapress|pressemitteilung(?:en)?|comunicados?[^/]*|(?:globe-?|business-?|pr-?|tmt-?)(?:news-?)?wires?|'
    r'sponsor(?:ed|izzato)?(?:-[^/]*)?|promoted|promotions?|promocionales|partner-?content|unsere-partner|patrocinados?|genesis|content-?factory|mas-contenido|'
    r'brand(?:ed|hub|story|stories|studio|channel|voice|rap)?-?(?:content|stories)?|brands|brand-(?:connect|post|strategy|studio)|branding-voice|brandavestudios|'
    r'contenu-(?:publicitaire|sponsorise)|contenido-?(?:patrocinado|promocionado)|conteudo-(?:de-marca|patrocinado)|messaggio-promozionale|informacion-comercial|'
    r'(?:especial|espacio|informe)-?publicitario|publir?reportaj?g?es?|publicidad|publicidade|advertorials?(?:-[^/]*)?|advertising|'
    r'foros?|foro-de-lectores|forums?|forum-dos-leitores|blogs?|blogs-[^/]*|toi-blogs|readers-?blog|u-?report|participacion|segnalazioni|community-(?:bulletins|calendar)|users|usuarios)/', re.I)

RESOLVER = 'https://security.cloudflare-dns.com/dns-query?type=A&name='
NOWHERE = '0.0.0.0'  # its answer for a site that is not safe
INFECTED = 'https://malware-filter.gitlab.io/malware-filter/urlhaus-filter-online.txt'  # not the one of hosts, which leaves out all sites that are well known
AGAIN = dt.timedelta(hours=6)  # how often to ask
TRUST = dt.timedelta(days=2)  # how long an answer counts if there is no newer one
LARGEST = 200_000_000  # bytes to read of an answer. The list has 40 million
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
    for i in range(len(parts) - 1):
        site = '.'.join(parts[i:])
        if site in RELIABLE:
            return site
        if site in NOT or parts[i] in READERS:
            return None
    return None


def article(address):
    """The address of an article as the page may use it, and the site of the list that it is on, or None twice. Always by the address itself, whatever
    anyone says it is."""
    address = link(address)
    site = address and not ADVERTS.search(address.replace('_', '-')) and outlet(host(address))
    return (address, site) if site else (None, None)


def clean(text):
    """Without what does not show, such as signs that turn the letters after them around."""
    return ''.join(c for c in re.sub(r'\s+', ' ', text) if unicodedata.category(c)[0] != 'C').strip()


EDITION = hashlib.sha256('\n'.join([*sorted(LINES), *sorted(READERS), ADVERTS.pattern]).encode()).hexdigest()[:12]  # another one for every change of what counts


def ask(address, until, accept='*/*'):
    """An answer as text. until: when to stop waiting for it, by time.monotonic()."""
    request, data = urllib.request.Request(address, headers={'User-Agent': 'globe-updater/1', 'Accept': accept}), bytearray()
    with urllib.request.urlopen(request, timeout=10) as answer:
        while part := answer.read1(65536):
            data += part
            if len(data) > LARGEST or time.monotonic() > until:
                raise ValueError(f'too long, or too slow: {len(data)} bytes so far')
        if answer.length:
            raise ValueError(f'cut short: {answer.length} bytes are missing')
    return data.decode('utf-8', 'replace')


def written(text):
    """When a list was made, by the lines at its top, or None if they do not say it in a way that this knows."""
    found = re.search(r'^[!#]\s*(?:Updated|Last modified):\s*(.+?)\s*$', text[:5000], re.M | re.I)
    for parse in (dt.datetime.fromisoformat, email.utils.parsedate_to_datetime):
        try:
            when = parse(found[1])
            return when if when.tzinfo else when.replace(tzinfo=dt.UTC)
        except (TypeError, ValueError):
            pass
    return None


def infected(until, now):
    """The sites of the list where malware was found, on any of their hosts."""
    text = ask(INFECTED, until)
    when = written(text)
    if when is None:
        print('the list of infected sites does not say when it is from')
    elif now - when > TRUST:  # whoever makes it has stopped
        raise ValueError(f'the list of infected sites is from {when}')
    hosts = {host.lower() for host in re.findall(r'^(?:\|\|)?([a-z0-9._-]+)(?=[/^:$?]|$)', text, re.M | re.I)}  # with || those where only some addresses are bad
    if len(hosts) < 50:  # or an error page would make everything look clean
        raise ValueError(f'only {len(hosts)} sites in the list of infected ones')
    return sorted({site for site in map(outlet, hosts) if site})


def blocked(name, until):
    """Whether the resolver leads nobody to a host. Raises an error if it does not know."""
    answer = json.loads(ask(RESOLVER + name, until, 'application/dns-json'))
    if answer['Status'] == 3:
        return True  # there is no such site, so whoever gets that name next could be anyone
    found = [one['data'] for one in answer.get('Answer', []) if one['type'] == 1]
    if answer['Status'] != 0 or not found:
        raise ValueError(f"no address for {name}: status {answer['Status']}")
    return NOWHERE in found


class Checks:
    """What is known about the safety of the sites. known: what this remembers until the next time, which is changed: hosts has for
    each host when it was last asked about and whether it was safe, infected the sites that the list last had, listed when that was,
    edition of which news sites it was asked about, resolved when the resolver last answered, and since when this was first asked."""

    def __init__(self, known, now):
        self.known, self.now, self.asked = known, now, set()
        known.setdefault('since', now.isoformat(timespec='seconds'))
        for what in ('since', 'listed', 'resolved'):
            if what in known and self.age(known[what]) < dt.timedelta():
                del known[what]  # from the future
        hosts = known.setdefault('hosts', {})
        for name in [name for name, (when, _) in hosts.items() if not dt.timedelta() <= self.age(when) <= TRUST]:
            del hosts[name]

    def age(self, when):
        return self.now - dt.datetime.fromisoformat(when)

    def listed(self, time):
        """Whether the list of infected sites was read not longer ago than that, and for the news sites that there are now."""
        return self.known.get('edition') == EDITION and 'listed' in self.known and self.age(self.known['listed']) <= time

    def look(self, addresses):
        """Ask about the hosts of some addresses, unless that was done a short time ago, or in vain in this run. Whatever goes wrong with that, the rest goes on."""
        known, stamp, hosts, until = self.known, self.now.isoformat(timespec='seconds'), self.known['hosts'], time.monotonic() + TIME
        names = [name for name in sorted(set(map(host, addresses))) if name not in hosts or self.age(hosts[name][0]) > AGAIN]
        if not self.listed(AGAIN):
            names.insert(0, INFECTED)
        names = [name for name in names if name not in self.asked]
        self.asked.update(names)
        pool, wrong = concurrent.futures.ThreadPoolExecutor(8), []
        answers = {pool.submit(infected, until, self.now) if name == INFECTED else pool.submit(blocked, name, until): name for name in names}
        try:
            for answer in concurrent.futures.as_completed(answers, TIME):
                name = answers[answer]
                try:
                    if name == INFECTED:
                        known['infected'], known['listed'], known['edition'] = answer.result(), stamp, EDITION
                    else:
                        hosts[name], known['resolved'] = [stamp, not answer.result()], stamp
                except Exception as error:
                    wrong.append(f'{name}: {error!r}')
        except TimeoutError:
            wrong.append('not all answers came in time')
        pool.shutdown(wait=False, cancel_futures=True)
        if wrong:
            print(f"whether the news sites are safe: {len(wrong)} of {len(names)} not known, such as {', '.join(wrong[:3])}")

    def bad(self, address):
        """Whether an address is on a site that one of the lists has."""
        name = host(address)
        return outlet(name) in self.known.get('infected', ()) or self.known['hosts'].get(name, ('', True))[1] is False

    def fine(self, address):
        """Whether both lists were asked about an address not long ago, and neither has it."""
        return not self.bad(address) and host(address) in self.known['hosts'] and self.listed(TRUST)

    def late(self):
        """Whether one of the two has not answered for a day."""
        return any(self.age(self.known.get(what, self.known.get('since', self.now.isoformat()))) > dt.timedelta(days=1) for what in ('listed', 'resolved'))
