"""The words by which discussions.py finds out what a forecaster writes about, for each language: what is out of the ordinary, what kind of
weather it is, which day is meant, and what says that it will not be, or only if something else happens.

No program that understands texts reads them, so these lists make mistakes, and the more so in languages other than English. To
add one, copy another. Everything is a regular expression in which capitals do not matter, unless it says so.
"""
import re
from typing import NamedTuple


def words(text, flags=re.I):
    return re.compile(rf'\b(?:{text})', flags)


class Tongue(NamedTuple):
    code: str
    name: str
    signs: list  # [points, words] of what says that something is out of the ordinary, and how much that counts, the most first
    much: re.Pattern  # what only says that it will be a lot. That is enough for a quote about an event that was found in another way
    kinds: dict  # what it is about. The first of two at the same place counts
    no: re.Pattern  # what says that it will not be, that it is over, or only if something else happens, or that it was in another year
    jargon: re.Pattern  # what only those in the trade know. Another sentence is better
    soon: re.Pattern  # what names a day
    days: list  # the first three letters of the days, from Monday on, without accents
    months: list  # and of the months. Longer ones than needed do no harm
    feasts: dict
    past: re.Pattern  # what says that it has happened,
    coming: re.Pattern  # and what that it will
    long: re.Pattern  # what is about a whole season and not about some days
    short: str = ''  # what a dot can come after within a sentence


def soon(days, months, last, today, tomorrow, weekend, feasts, date, only='(?!)'):
    """What names a day. date: a pattern with the groups month and date, and {months} for the names."""
    return re.compile(
        rf"\b(?P<last>{last})?\s*(?:(?P<today>{today})|(?P<tomorrow>{tomorrow})|(?P<weekend>{weekend})|(?P<feast>{'|'.join(sorted(feasts, key=len, reverse=True))})|"
        rf"{date.replace('{months}', months)}|(?P<day>{days})|(?P<only>{only}))", re.I)


def english():
    months = 'january february march april may june july august september october november december'.split()
    month = '(?-i:' + '|'.join(name.title() for name in months) + ')'  # or it may be the verb
    most = '(?:warm|mild|hott|cold|chilli|wett|dri|snowi|raini|windi|stormi|strong|deep|heavi|larg|high|low)est'
    spread = r'(?:sigma|stdevs?|std\.?(?: devs?)?|sds?|standard dev\w*)'
    feasts = {'christmas eve': (12, 24), 'christmas day': (12, 25), 'christmas': (12, 25), "new year.?s eve": (12, 31), "new year.?s day": (1, 1)}
    return Tongue(
        'en', 'English',
        signs=[(points, words(text)) for points, text in (
            (4, r"unprecedented|all.time (?:\w+ ){0,3}records?|(?:warm|mild|cold|wett|dri|strong|deep|heavi|high|low)est (?:\w+ ){0,4}(?:ever|of all time)\b|never (?:before )?(?:been )?(?:seen|observed|recorded|happened)|"
                r"historic (?:\w+ )?(?:event|flood\w*|rain\w*|snow\w*|storm|blizzard|heat|cold|winds?|crests?|levels?|stretch|wave)"),
            (3, rf"record (?:river )?(?:flood\w*|crests?|stages?)|(?:very|extremely|quite|exceedingly|exceptionally|incredibly) rare|once.in.a.\w+|(?:new |{month} )monthly records?|{month} (?!on )(?:[a-z-]+ )?records?\b|records? (?:\w+ ){{0,2}}for (?:the (?:entire )?month\b|the (?:season|winter|summer)\b|{month}\b(?! \d))|"
                rf"as \w+ as (?:i|we)(?:'ve| have) (?:ever )?seen|(?:50|100|200|500|1000).?(?:year|yr)\b(?! (?:flood ?plain|normal))|{most} (?:\w+ ){{0,3}}(?:in|of|during) (?:the )?(?:entire )?(?:month of )?{month}\b(?! \d)|"
                rf"{most}\b[^.;]{{0,60}}?\b(?:in (?:over |more than |nearly |at least |about )?(?:\d\d+ years|decades|(?:a|several|two|three|four) decades?)|(?:since|back to) (?:\w+ ){{0,2}}(?:1[89]\d\d|200\d|201\d))"),
            (2, r"(?<!be )(?<!are )(?<!is )(?<!was )(?<!were )rare(?! (?:with|in|and|but|air|earth|to))\b|rare (?:for|event)|on record\b|(?:near.|at.or.near.)?record.(?:break|sett|shatter|challeng|warm|high|low|cold|heat|rain|snow|daily|max|min|pwat|precipit|moist|wind|temp|level|territor|value|pressure|mslp|dry)\w*|"
                rf"(?:break|set|tie|exceed|challeng|approach|near|threaten|rival|shatter|smash|at or above)\w* (?:\w+ ){{0,3}}records?\b|(?<![\d.])(?:[5-9]|1\d)(?:\.\d+)?\+? ?{spread}\b"),
            (1, rf"(?<![\d.])4(?:\.\d+)?\+? ?{spread}\b|exceptional\w*|extraordinar\w*|unusual\w*|unseasonabl\w*|(?:highly|extremely|very|incredibly) anomalous|remarkabl[ey]|99(?:\.\d+)?(?:th)? percentile|climatological max\w*|abnormal\w*"),
        )],
        much=words(r"(?:(?:heavy|widespread)(?! (?:\w+ )?(?:frost|dew|fog|surf)\b)|heaviest|strong(?:er|est)?|powerful|significant|major|dangerous|intense|damaging|impactful|deep(?:en\w*)?|well (?:above|below)|much (?:above|below)|bitter\w*|feet of|blizzard|severe|extreme\w*)\b"),
        kinds={kind: words(text) for kind, text in {
            'high': r"high pressure|surface high\b",
            'low': r"record low (?:value|pressure|mslp|height)s?|low pressure|central pressure|mslp|(?:low|cyclone) of this|bomb\w*|surface (?:low|cyclone)\b|cyclogenesis",
            'ice': r"freezing rain|ice storm|ice accum\w*|icing",
            'snow': r"snow\w*|blizzard",
            'flood': r"flood\w*|crests?|river levels?|(?:storm|tidal|coastal) surge|high tides?",
            'rain': r"rain\w*|wett(?:est|er)|precip\w*|pwats?|pws?|moist\w*|qpf|atmospheric river|ivt|downpours?",
            'wind': r"wind(?!.chill)\w*|gust\w*|jet|llj",
            'warmth': r"warm\w*|mild\w*|heat\w*|hott?\w*|record highs?|highs?\b(?= (?:temp|min)|s)|(?:hi|high).?min\w*|balmy|max temp\w*|dew ?points?|temperatures? (?:\w+ ){1,4}(?:[6-9]|1[012])0s",
            'cold': r"cold\w*|frigid|arctic|wind.chills?|record lows?(?! (?:value|pressure|mslp|height))|lows?\b(?= temp|s)|chill\w*|freez\w*|min temp\w*",
            'storm': r"severe|tornad\w*|supercell\w*|hail|thunderstorms?|instability|cape|shear",
            'dust': r"dust\w*|haboobs?",
            'drought': r"dri(?:est|er)|dry\w*|drought|humidit\w*",
        }.items()},
        no=re.compile(
            r"^should\b|\bnear zero|\btaper|\bsubsid|\bdiminish|\bdropped to|\bTAFs?\b|\baviation\b|\bwarning in effect|\bnot\b(?! only| just)|n't\b|\bno\b(?! doubt)|\bnor\b|\bneither|\bunlikely|\bshy\b|\bshort of|\bbelow (?:\w+ )?record|\bout of reach|\brather than|\bless than|\bcannot|\blow(?:er)? (?:confidence|chance|probab)|\btoo (?:early|soon)|\bif\b|\bunless|"
            r"\bdegrees (?:off|from|below|shy|lower|away)|\bwithin (?:a |\d|one|two|three)|\bmiss(?:ed|ing)?\b|\bprevious|\bstanding record|\bdoubt|\bthis time in|\bafter record|\bfollowing (?:the )?(?:near.)?record|\bdone with|\bonly a\b|\bwould take|\bhistorically|\bin contrast|\bcompared to|"
            # it is over, it stays away, something is in the way, or nobody knows
            r"\bweaken|\b(?:decreas|eas|abat|relax)ing (?:winds?|gusts|rain|snow|precip)|\b(?:evaluat\w*|assess\w*) the need|\bneed for (?:an? |any )?(?:[\w ]+ )?(?:advisor|warning|watch|headline)|\bexits\b|\bcom(?:e|es|ing) to an end|\breceding|\blight (?:snow|rain)\b(?! to)|\bwithout (?:any|a|the)\b|\bwake of (?:the )?(?:near.)?record|\bconfidence\b[^.;]{0,60} (?:is|are|remains?) (?:\w+ )?low\b|"
            r"\b(?:threat|risk|potential)\b[^.;]{0,30} (?:is|remains?) (?:\w+ )?(?:low|minimal)\b|\brain.free|\bdry(?:ing)? out|\bsunny skies|\b(?:has|have) (?:\w+ )?(?:ended|passed|exited)|\bexiting|\bwan(?:e|es|ing)\b|\buncertain\w*|\brun.to.run|\black of|\blackluster|\bleast favou?rable|\bshaking confidence|\bkeep\w* [^.;]{0,60}\bfrom\b|"
            r"\b(?:limit(?:s|ed|ing)?(?! (?:the )?visib)|prevent\w*|inhibit\w*|preclud\w*|mitigat\w*|hinder\w*|suppress\w*)\b|\b(?:keep|stay|remain)\w* (?:\w+ ){0,8}(?:offshore|aloft|above the surface|(?:north|south|east|west)\w* of (?:the area|the region|our|us\b))|"
            r"\bconfined to (?:the )?(?:above|offshore|aloft)|"
            # a table, or only what the record is
            r"\.{4,}(?!\.*$)|^(?:for reference, )?(?:the |[\w ]+'s )?(?:current |daily )?record (?:highs?|lows?|max\w*|min\w*)\b(?!.*\b(?:broken|reach|jeopardy|likely|threaten\w*|possible)\b)[^.;]* (?:is|are|was|were) [\d/]+",
            re.I),
        jargon=words(
            rf"(?:PWATs?|PWATS|PWs?|IVT|{spread}|sigmas|STDEVs?|STDs?|EFI|SOTs?|NAEFS|GEFS|ECENS|EPS|ENS|NBM|QPF|MSLP|LLJ|H[2578]5?0?|[2578][05]0 ?(?:mb|hpa)?|WAA|CAA|CWA|FA|mb|kts?|dam|heights?|hghts|climo\w*|anomal\w*|percentile|isentropic|advect\w*|\w*baric|shortwave|troughs?|"
            r"CONUS|LREF|HREF|ARI|warm sector|ensembles?|guidance|synoptic\w*|jet|kinematic\w*|v-component|meridional|fetch|ridg\w*|FROPA|GFS|ECMWF|sounding\w*|progged|upstream|PoPs?|(?:the|some|in|few|of|many|most) members|(?:dynamic|evaporative|diabatic) cooling|[Ss]now.to.liquid|ratios?|SLRs?|"
            r"precipitable water|CAPE|J/kg|RAOBs?|lapse rates?|inversions?|deformation zone|stratiform)\b", 0),
        days='mon tue wed thu fri sat sun'.split(), months=months, feasts=feasts,
        soon=soon(
            r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tues?|wed|thurs?|fri|(?-i:Sat|Sun|SAT|SUN))s?\b", '|'.join([*months, *(month[:3] for month in months)]),
            'last|past|since|yesterday', r'today|this (?:morning|afternoon|evening)|tonight|overnight|currently|now', 'tomorrow', r'(?:next |this |upcoming )?weekend', feasts,
            r"(?P<month>{months})\.? (?P<date>\d\d?)(?:st|nd|rd|th)?\b(?!%|°|\s*(?:degrees|inch|mph))", r"the \d\d?(?:st|nd|rd|th)\b(?!(?:[- ]|(?: and | to |-)\d\d?th )(?:perc|century)| \w+est\b| (?:consecutive|straight|time|year|record|concern))"),
        past=words(r"(?:was|were|had|broke|set(?! to\b)|tied|reached|saw|fell|exceeded|climbed|observed|recorded)\b"),
        coming=words(r"(?:will|would|could|may|might|can|should|expect\w*|forecast\w*|likely|possib\w*|potential\w*|probab\w*|chances?|looks?|continues?|set to|through (?:\w+ )?(?:mon|tues|wednes|thurs|fri|satur|sun)day|to (?:be|reach|break|set))\b"),
        long=words(
            r"(?:(?:winter|summer|spring|autumn)\b(?!.(?:storms?|weather|systems?|impacts?|precip\w*|driving|feel|conditions|headlines?|events?|mix|threats?|hazards?|travel)\b)|season\b|year.to.date|"
            rf"(?:month|year) so far|{month}s on record|{most} {month}|top.(?:\d+|five|ten|three) )"),
        short=r'\b(?:St|Ste|Mt|Mts|Ft|Pt|Dr|vs|approx)',
    )


def german():
    months = 'januar februar märz april mai juni juli august september oktober november dezember'.split()
    month = '(?:' + '|'.join(months) + ')'
    since = r'seit (?:\w+ ){0,3}(?:1[89]\d\d|200\d|201\d|\d\d+ jahren|jahrzehnten)'
    feasts = {'heiligabend': (12, 24), 'weihnachten': (12, 25), 'silvester': (12, 31), 'neujahr': (1, 1)}
    return Tongue(
        'de', 'German',
        signs=[(points, words(text)) for points, text in (
            (4, r"beispiellos\w*|(?:noch )?nie (?:zuvor|dagewesen\w*|(?:da )?gewesen\w*|gemessen\w*|beobachtet\w*|registriert\w*)|seit (?:beginn der )?(?:\w+ )?(?:mess|aufzeichnungs|beobachtungs|wetteraufzeichnung)\w*|(?:allzeit|jahrhundert)\w+|"
                r"historisch\w* (?:\w+ )?(?:ereignis\w*|sturm\w*|hochwasser\w*|\w*flut\w*|hitze\w*|kälte\w*|schnee\w*|regen\w*)"),
            (3, rf"(?:{month}|monats|stations|landes|winter|sommer|temperatur|hitze|kälte|wärme|regen|niederschlags|schnee|luftdruck)rekord\w*|(?:sehr|äußerst|extrem|ausgesprochen|höchst|ganz) (?:selten|ungewöhnlich|außergewöhnlich)\w*|"
                rf"(?:wärm|kält|nass|näss|mild|trocken|stärk|heftig|tief|höch|heiß|größ)\w*ste[nrms]?\b[^.;]{{0,60}}?\b{since}"),
            (2, r"(?:tages)?rekord\w*|außergewöhnlich\w*|selten\w* (?:wetter\w*|ereignis\w*|lage\w*)|extrem\w* (?:unwetter|sturm|orkan|\w*niederschl|\w*regen|\w*schnee|glatteis|hitze|kälte|wetter)\w*|orkantief\w*|extremwetter\w*"),
            (1, r"ungewöhnlich\w*|bemerkenswert\w*|unwetter\w*|orkan\w*|außerordentlich\w*|(?:un)?typisch\w* für die jahreszeit|jahreszeitlich untypisch\w*|für die jahreszeit (?:viel |deutlich |sehr |ausgesprochen )?zu \w+|extrem\w*"),
        )],
        much=words(r"(?:kräftig\w*|stark(?:e[nrms]?)?(?! bewölkt)|stärkere?[nrms]?|schwere?[nrms]?|heftig\w*|ergiebig\w*|markant\w*|verbreitet\w*|gefährlich\w*|erheblich\w*|intensiv\w*|größere\w*|sturm\w*|deutlich (?:über|unter)|sehr (?:mild|warm|kalt|windig|stürmisch|nass)\w*)\b"),
        kinds={kind: words(text) for kind, text in {
            'high': r"hoch(?:s|druck\w*)?\b",
            'low': r"tief(?:s|druck\w*|kern\w*)?\b|(?:sturm|orkan|rand|boden)tief\w*|kerndruck\w*|\w*zyklogenese",
            'ice': r"glatteis\w*|gefrierend\w* (?:sprüh)?regen\w*|eisregen\w*|blitzeis\w*|eisansatz",
            'snow': r"\w*schnee\w*",
            'flood': r"\w*hochwasser\w*|überflut\w*|überschwemm\w*|sturmflut\w*|pegel\w*",
            'rain': r"\w*regen\w*|\w*niederschl[aä]g\w*",
            'wind': r"\w*wind\w*|\w*böe?n?\b|sturm\w*|stürmisch\w*|orkan\w*",
            'warmth': r"mild\w*|\w*warm\w*|wärm\w*|hitze\w*|heiß\w*|höchst(?:wert|temperatur)\w*",
            'cold': r"\w*kalt\w*|kält\w*|\w*frost\w*|frostig\w*|eisig\w*|tiefst(?:wert|temperatur)\w*",
            'storm': r"\w*gewitter\w*|\w*hagel\w*|tornado\w*|superzelle\w*",
            'dust': r"\w*staub\w*",
            'drought': r"trocken\w*|dürre\w*",
        }.items()},
        no=words(r"nicht\b(?! nur)|kein\w*|ohne\b|kaum\b|weder\b|unterhalb|unwahrscheinlich\w*|(?:geringe?|niedrige?)\w* (?:\w+ )?\w*(?:wahrscheinlichkeit\w*|gefahr\w*|risik\w*)|fraglich\w*|falls\b|wenn\b|sofern\b|weniger als|nur (?:noch )?(?:leicht|schwach|gering|vereinzelt)\w*|im gegensatz|damals\b|abnehmend\w*|nachlassend\w*|gering wahrscheinlich|(?:etwas|wenig) (?:regen|schnee)|leicht\w* \w*(?:regen|niederschl|schnee)\w*|(?:auf dem |der )?brocken\b|(?:beschrieben|genannt|erwähnt|besagt)\w*|siehe\b|unsicher\w*"),
        jargon=words(
            r"\w*(?:advektion|geopoten[tz]\w*|trog\w*|keil\w*|zyklon\w*)\b|(?:PVA|WLA|KLA|hPa|T[58][05]0|Bft|EFI|SOT|ENS|EPS|IFS|ICON|GFS|UKMO|CAPE|PPW|Hebung\w*|Höhen\w+|Jet\w*|Modell\w*|Member\w*|Cluster\w*|\w*[Gg]radient\w*|Frontalzone\w*|progressiv\w*|\w*[Tt]rogung|"
            r"amplifizier\w*|okklu\w*|labil\w*|Labil\w*|Scherung\w*|Absinken\w*|diabatisch\w*|baroklin\w*|konvektiv\w*|präfrontal\w*|postfrontal\w*|rückseitig\w*)\b", 0),
        days='mon die mit don fre sam son'.split(), months=months, feasts=feasts,
        soon=soon(
            r'(?:montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonnabend|sonntag)(?=s?\b|\w*(?:morgen|mittag|abend|nacht|früh))', '|'.join(months), r'(?:am )?(?:letzt|vergangen|vorig|gestrig)e[nrms]?|seit|gestern|vorgestern',
            r'heute|aktuell\b|derzeit|momentan', '(?<!heute )(?<!am )(?-i:morgen)(?! früh)?\\b', r'wochenende\w*', feasts, r"(?P<date>\d\d?)\. ?(?P<month>{months}|1[012]\b|0?[1-9]\b)(?:\.|\b)(?: ?\d{4})?"),
        past=words(r"(?:war|waren|wurden?|gab|brachten?|fiel|fielen|erreichten?|sorgten?|registriert|gemessen|kam|kamen)\b"),
        coming=words(r"(?:wird|werden|könn\w*|kann|dürft\w*|soll\w*|erwart\w*|möglich\w*|wahrscheinlich\w*|voraussichtlich\w*|bleibt|bleiben|bringt|kommt|kommen|zieht|nimmt|lässt|droh\w*|ist|sind)\b"),
        long=words(r"(?:(?:der|dieser|im|des) (?:bisherige\w* )?(?:winter|sommer|frühling|frühjahr|herbst|jahr)\w*|jahreszeitlich\w* mittel|bisherig\w*)\b"),
        short=r'\b(?:bzw|ca|z\. ?B|z|d\. ?h|v\. ?a|u\. ?a|evtl|ggf|bzgl|etc|insb|vsl|ehem|Nr|St|max|min|rd|sog|inkl|i\. ?d\. ?R|bspw|usw|vgl|zzt|Dr|\d\d?)',
    )


def dutch():
    months = 'januari februari maart april mei juni juli augustus september oktober november december'.split()
    month = '(?:' + '|'.join(months) + ')'
    since = r'(?:sinds|in) (?:\w+ ){0,3}(?:1[89]\d\d|200\d|201\d|\d\d+ jaar|decennia)'
    feasts = {'kerstavond': (12, 24), '(?:eerste )?kerstdag': (12, 25), 'kerst': (12, 25), 'oudejaars\\w+': (12, 31), 'oud en nieuw': (12, 31), 'nieuwjaars\\w+': (1, 1)}
    return Tongue(
        'nl', 'Dutch',
        signs=[(points, words(text)) for points, text in (
            (4, r"ongekend\w*|nooit eerder|(?:nog )?nooit (?:eerder )?(?:gemeten|voorgekomen|waargenomen)|sinds (?:het )?(?:begin|start) van de (?:\w+ )?(?:metingen|waarnemingen)|historisch\w* (?:\w+ )?(?:gebeurtenis|storm|hoogwater|hitte|kou|regen\w*|sneeuw\w*)"),
            (3, rf"(?:{month}|maand|winter|zomer|temperatuur|hitte|kou|warmte|regen|neerslag|sneeuw|datum)record\w*|(?:zeer|uiterst|heel|extreem) (?:zeldzaam|zeldzame|uitzonderlijk|ongebruikelijk|ongewoon)\w*|(?:warm|zacht|koud|nat|droog|zwaar|hoog|laag|diep|he)\w*ste\b[^.;]{{0,60}}?\b{since}"),
            (2, r"(?:dag)?record\w*|zeldza\w*|uitzonderlijk\w*|extreem weer|extreme (?:regen|neerslag|sneeuw|storm|wind|hitte|kou|gladheid)\w*|code rood|zeer zware storm\w*|orkaan\w*"),
            (1, r"ongewo\w*|ongebruikelijk\w*|buitengewo\w*|opmerkelijk\w*|code oranje|zware storm\w*|extre+m\w*|voor de tijd van het jaar"),
        )],
        much=words(r"(?:zwaar|zware|krachtig\w*|hevig\w*|fors\w*|storm\w*|flinke?|gevaarlijk\w*|grote hoeveelhe\w*|intensie\w*|zeer (?:zacht|warm|koud|nat|winderig)\w*)\b"),
        kinds={kind: words(text) for kind, text in {
            'high': r"hogedruk\w*|hoog\b(?=[ ,.]*(?:boven|met|van))", 'low': r"lagedruk\w*|\w*depressie\w*|kerndruk|cyclogenese", 'ice': r"\w*ijzel\w*|onderkoelde (?:mot)?regen", 'snow': r"\w*sneeuw\w*",
            'flood': r"hoogwater\w*|overstrom\w*|stormvloed\w*|wateroverlast", 'rain': r"\w*regen\w*|neerslag\w*|\w*buien", 'wind': r"\w*wind\w*|storm\w*|orkaan\w*", 'warmth': r"zacht\w*|warm\w*|hitte\w*|maximum\w*",
            'cold': r"koude?\w*|kou\b|\w*vorst\w*|minimum\w*", 'storm': r"\w*onwe[ed]e?r\w*|\w*hagel\w*|windho\w+|supercel\w*", 'dust': r"\w*stof\b", 'drought': r"dro+g\w*",
        }.items()},
        no=words(r"niet\b(?! alleen)|geen\b|zonder\b|nauwelijks\b|onwaarschijnlijk\w*|(?:kleine|geringe|lage) kans|indien\b|mits\b|tenzij\b|als (?:er|de|het|een)\b|minder dan|afnemend\w*"),
        jargon=words(r"(?:TCu\S*|SC|FL\d+|FIR|EC|EPS|Harmonie\w*|HARMONIE|GFS|hPa|Bft|CAPE|\w*advectie|\w*trog\w*|\w*rug\b|pluim|ensemble\w*|modellen|convecti\w*|baroclien\w*|stratus\w*|cumuli\w*|occlu\w*|polaire front|zonale)\b", 0),
        days='maa din woe don vri zat zon'.split(), months=months, feasts=feasts,
        soon=soon(
            r'(?:maandag|dinsdag|woensdag|donderdag|vrijdag|zaterdag|zondag)\w*', '|'.join(months), r'afgelopen|vorige|sinds|gisteren|eergisteren', r'vandaag|vanmiddag|vanavond|vannacht|vanochtend|momenteel|actueel\b', r'morgen(?!s)\w*|morgen\b',
            r'(?:komend |volgend )?weeke(?:nd|inde)\w*', feasts, r"(?P<date>\d\d?) (?P<month>{months})\b"),
        past=words(r"(?:was|waren|werd|werden|viel|vielen|bereikte\w*|gemeten|kwam|kwamen)\b"),
        coming=words(r"(?:zal|zullen|kan|kunnen|wordt|worden|verwacht\w*|mogelijk\w*|waarschijnlijk\w*|blijft|komt|komen|is|zijn)\b"),
        long=words(r"(?:(?:de|deze|dit) (?:winter|zomer|lente|herfst|jaar)|seizoen\w*|langjarig\w*|tot nu toe)\b"),
        short=r'\b(?:ca|bijv|o\.a|m\.n|t\.o\.v|i\.v\.m|evt|max|min|nr|resp|ong|\d\d?)',
    )


def spanish():
    months = 'enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre'.split()
    since = r'(?:desde|en) (?:\w+ ){0,3}(?:1[89]\d\d|200\d|201\d|\d\d+ años|décadas)'
    feasts = {'nochebuena': (12, 24), 'navidad': (12, 25), 'nochevieja': (12, 31), 'año nuevo': (1, 1)}
    return Tongue(
        'es', 'Spanish',
        signs=[(points, words(text)) for points, text in (
            (4, r"sin precedentes?|nunca (?:antes|visto|registrad)\w*|históric[ao]s?|desde que (?:hay|existen|se tienen|se dispone de) (?:registros|datos)|desde el (?:inicio|comienzo) de (?:los registros|las mediciones|la serie)"),
            (3, rf"récords? (?:mensual|absolut|de (?:{'|'.join(months)}))\w*|muy (?:excepcional|inusual|inhabitual|poco (?:frecuente|habitual)|rar[ao])\w*|más (?:\w+ ){{1,3}}[^.;]{{0,60}}?\b{since}"),
            (2, r"récords?\b|excepcional\w*|extraordinari[ao]\w*|(?:nivel|avisos?) (?:de nivel )?(?:rojo|extraordinario)s?|riesgo extremo|extremadamente \w+|fenómenos? extremos?"),
            (1, r"inusual\w*|inhabitual\w*|poco (?:habitual|frecuente)\w*|anormal\w*|anómal\w*|atípic\w*|nivel naranja|(?:muy|especialmente) (?:significativ|intens|advers|destacad)\w*|(?:muy )?(?:por encima|superiores|inferiores|por debajo) (?:de|a) (?:lo|los) (?:normal|habitual)\w*"),
        )],
        much=words(r"(?:(?:muy )?fuertes?|intens[ao]s?|temporal(?:es)?|significativ[ao]s?|abundantes?|persistentes?|notables?|acusad[ao]s?|importantes?|copios[ao]s?|huracanad[ao]s?|sever[ao]s?|advers[ao]s?|generalizad[ao]s?)\b"),
        kinds={kind: words(text) for kind, text in {
            'high': r"anticicl\w*|altas presiones", 'low': r"borrascas?\b|bajas presiones|ciclogénesis|danas?\b", 'ice': r"lluvias? (?:helada|engelante)s?|hielo\b", 'snow': r"nev\w*|nieves?\b",
            'flood': r"inundaci\w*|crecidas?\b|avenidas?\b|desborda\w*", 'rain': r"lluvi\w*|precipitaci\w*|chubascos?\b|aguaceros?\b", 'wind': r"vientos?\b|rachas?\b|tramontana|cierzo|galerna|temporal(?:es)? (?:marítimo|costero)s?|olas\b|oleaje",
            'warmth': r"calor\b|cálid\w*|calur\w*|(?:temperaturas )?máximas\b|temperaturas? (?:\w+ )?(?:altas|elevadas)|\w+mente (?:altas|elevadas)", 'cold': r"frí[ao]s?\b|helad\w*|gélid\w*|(?:temperaturas )?mínimas\b|temperaturas? (?:\w+ )?bajas|\w+mente bajas",
            'storm': r"tormentas?\b|tormentos\w*|granizo|tornados?\b", 'dust': r"calima|polvo\b", 'drought': r"sequía\w*",
        }.items()},
        no=words(r"no\b(?! solo| sólo)|sin\b(?! precedente)|tampoco\b|ningun\w*|ningún|(?:poco|menos) probable\w*|baja probabilidad|menos de\b|salvo\b|si\b|remiti\w*|débil\w*|en contraste"),
        jargon=words(r"(?:hPa|vaguada\w*|dorsal\w*|advecci\w*|baroclin\w*|ciclogénesis|modelos?|ensemble|geopotencial\w*|DANA|IFS|GFS|HARMONIE)\b", 0),
        days='lun mar mie jue vie sab dom'.split(), months=months, feasts=feasts,
        soon=soon(
            r'(?:lunes|martes|miércoles|miercoles|jueves|viernes|sábado|sabado|domingo)s?\b', '|'.join(months), r'(?:el )?pasado|último|desde ayer|ayer|anteayer', r'hoy\b|esta (?:tarde|noche|mañana)|actualmente', r'(?<!la )(?<!esta )(?<!por la )mañana\b',
            r'(?:próximo )?fin de semana', feasts, r"(?P<date>\d\d?) de (?P<month>{months})\b"),
        past=words(r"(?:fue|fueron|ha sido|han sido|hubo|se registr(?:ó|aron)|alcanz(?:ó|aron)|dej(?:ó|aron)|provoc(?:ó|aron))\b"),
        coming=words(r"(?:prev\w*|esper\w*|podr\w*|posible\w*|probable\w*|\w{3,}r(?:á|án|ía|ían)|continú\w*)\b"),
        long=words(r"(?:(?:el|este|del) (?:invierno|verano|otoño|año)|(?:la|esta) primavera|temporada|en lo que va de)\b"),
        short=r'\b(?:aprox|p\. ?ej|máx|mín|Sr|Sra|núm|a\. ?m|p\. ?m)',
    )


ENGLISH, GERMAN, DUTCH, SPANISH = english(), german(), dutch(), spanish()
