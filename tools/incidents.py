"""What the weather and the Earth do to people and animals, in the titles of the news. For news.py.

effects() finds the power cuts, the flights and trains that do not go, and the accidents. They only count in a title that also names the
weather, because the rest has nothing to do with it. strange() finds what counts by itself: planes in turbulence, gas leaks,
ground that falls in, and animals where they should not be, or that do or suffer something strange. All in English, Spanish,
Portuguese, French, German and Italian.
"""
import re

FLYER = (
    r"(?:air)?planes?|aircraft|(?:private |fighter |business |passenger |cargo )?jets?(?! set)|jetliners?|airliners?|helicopters?|choppers?|boeing(?: \d+)?|airbus(?: \w\d+)?|avi[oó]n(?:es)?|avionetas?|helic[oó]pteros?|avi(?:ão|ões)|"
    r"aeronaves?|avions?|hélicoptères?|(?:klein|passagier)?(?:flugzeuge?s?|maschine)|hubschraubers?|aere[oi]|elicotter[oi]|velivol[oi]"
)
VEHICLE = (
    FLYER + r"|flights?|trains?|trams?|bus(?:es)?|coach|minibus|(?:\d+|dozens of|multi).?(?:cars?|vehicles?)|pile.?ups?|(?:motor|speed|fishing|migrant|tourist)?.?boats?|ferr(?:y|ies)|(?:cargo |cruise |container )?ships?|vessels?|trawlers?|yachts?|"
    r"tankers?|barges?|canoes?|shipwreck|trenes|tren|autob[uú]s(?:es)?|barcos?|lanchas?|embarcaci[oó]n(?:es)?|pateras?|buques?|naufragios?|trem|trens|comboios?|[oô]nibus|embarcaç\w+|navios?|bateaux?|navires?|pirogues?|autocar|"
    r"züge?|reisebus|schiffe?|boote?|fähren?|massenkarambolage|massenunfall|tren[oi]|pullman|barc(?:a|he|on[ei])|nav[ei]|traghett[oi]|naufrag\w+"
)
HIT = (
    r"crash(?:es|ed)?|collisions?|collides?|collided|derail\w*|(?:went|goes|came) down|pile.?ups?|plung\w*|overturn\w*|sink(?:s|ing)?|sank|sunk|capsiz\w*|(?:runs?|ran) aground|shipwreck|accidents?|disappear(?:s|ed)|missing|"
    r"accidentes?|se estrell\w+|cayó|choque|chocan|carambola|descarril\w*|vuelc\w+|volc[aó]\w*|naufrag\w*|hund\w+|desaparec\w+|acidentes?|caiu|queda|engavetamento|tomb(?:a|ou|amento)|vir(?:a|ou)|s.écras\w+|collision|déraill\w*|carambolage|chavir\w*|"
    r"abst[uü]rz\w*|abgestürzt|zusammensto\w*|entgleis\w*|unfall|massenunfall|massenkarambolage|gesunken|sinkt|gekentert|kentert|incidente|schiant\w*|precipit\w*|deragli\w*|scontro|tamponamento|affond\w*|ribalt\w*"
)
HURT = (
    r"kill\w*|dead|die[sd]?|deaths?|fatal\w*|injur\w*|hurt|wounded|hospital\w*|missing|feared|on ?board|aboard|passengers?|people|crew|rescue\w*|dozens|muert\w*|muer\w+|fallec\w+|herid\w+|desaparecid\w+|pasajeros|personas|tripula\w+|"
    r"mort\w*|morre\w*|ferid\w+|vítimas|passageiros|pessoas|tué\w*|blessé\w*|disparu\w*|passagers|personnes|tote?|todesopfer|verletzt\w*|vermisst\w*|insassen|passagiere|menschen|ferit[oi]|dispers[oi]|passeggeri|persone|vittime"
)
MANY = (  # that this is about many people
    r"\d{1,3}(?:[,. ]\d{3})+|(?!20[12]\d)[1-9]\d{3,}|\d+ ?k|\d+(?:[.,]\d+)? ?mila?|milhão|thousands|hundreds|millions?|miles|cientos|millones|milhares|centenas|milhões|milliers|centaines|tausende\w*|hunderte\w*|zehntausende\w*|millionen|migliaia|centinaia|milioni|"
    r"mass(?:ive|iv\w*|iv[oa])|masiv[oa]s?|maciç\w+|nationwide|country.?wide|island.?wide|general(?:izado)?|widespread|entire|whole|half of|major|huge|enorm\w+|largest|worst|state of emergency"
)
POWER = (
    r"power (?:outages?|cuts?|failures?)|(?:lost|loses?|losing|without|no|knocks? out|knock(?:ed|ing) out|cuts?|leaves? \w+ without) (?:power|electricity)|electricity (?:outages?|cuts?)|blackouts?|(?:mega)?apag[oó]n(?:es)?|"
    r"sin (?:luz|electricidad|energía|suministro)|cortes? de (?:luz|energía)|apag(?:ão|ões)|sem (?:luz|energia)|falta de (?:luz|energia)|queda de energia|coupures? (?:d.électricité|de courant)|pannes? (?:d.électricité|de courant|électrique)|"
    r"(?:sans|privés d.) ?(?:électricité|courant)|strom(?:ausfall|ausfälle)|ohne strom|senza (?:corrente|elettricità|luce)"
)
TRAFFIC = (
    r"flights?|airports?|air travel|air traffic|trains?|rail|railways?|ferr(?:y|ies)|travell?ers|passengers|motorists|drivers|highways?|motorways?|roads|vuelos?|aeropuertos?|trenes|autopistas?|carreteras|pasajeros|voos?|aeroportos?|trens|rodovias?|"
    r"passageiros|vols?|aéroports?|trains|routes|passagers|flüge|flughafen|flugverkehr|züge|bahnverkehr|zugverkehr|reisende|autobahn(?:en)?|voli|aeroport[oi]|treni|strade|passeggeri"
)
STOPPED = (
    r"cancel\w*|scrap(?:s|ped)|ground(?:ed|s)|ground stop|suspend\w*|halt(?:ed|s)?|clos(?:es?|ed|ure)|shuts?|stranded|stuck|trapped|disrupt\w*|chaos|delay\w*|divert\w*|paraly[sz]\w*|retras\w*|cerrad[oa]s?|cierr[ea]\w*|varad[oa]s|atrapad[oa]s|"
    r"demor\w*|atras\w*|fechad[oa]s?|annul\w*|perturb\w*|retards?|bloqu\w+|ausfäll\w*|ausgefallen|gestrichen|gesperrt|lahm\w*|gestrandet\w*|festsitz\w*|sospes[oi]|cancellat[oi]|ritard[oi]|caos|bloccat[oi]"
)
ALL = (  # the same as MANY for flights and trains
    MANY + r"|all (?:flights|trains|services|operations)|every flight|todos los (?:vuelos|trenes)|todos os voos|tous les vols|alle flüge|tutti i voli|\d{3} (?:\w+ )?(?:flights|vuelos|voos|vols|flüge|voli)|dozens|airspace|ground stop|"
    r"airports? (?:\w+ ){0,2}?(?:clos\w+|shut\w*|suspend\w*|halt\w*)|(?:clos\w+|shuts?(?: down)?|suspend\w*|halts?) (?:\w+ ){0,3}?airports?|aeropuertos? (?:\w+ ){0,2}?(?:cerrad\w+|cierra)|cierre del aeropuerto|stranded|varad\w+|gestrandet|"
    r"flights? (?:\w+ ){0,3}?cancel\w*|cancel\w* (?:\w+ ){0,3}?flights?|vuelos cancelados|cancela\w* vuelos|voos cancelados|vols annulés|flüge gestrichen|voli cancellati|bloqués|trapped|atrapad\w+|chaos|caos|paraly\w+|lahmgelegt"
)
# Each has to be in the title, in one place or another.
EFFECTS = {'power': (POWER, MANY), 'travel': (TRAFFIC, STOPPED, ALL), 'crash': (VEHICLE, HIT, HURT)}
# What people do, or did, or will do, or should.
NOT = (
    r"drones?|missiles?|airstrikes?|air strikes?|shelling|shot down|warships?|attack\w*|attentat\w*|angriff\w*|ataques?|attacc\w+|attaques?|sabot\w+|arson\w*|vandal\w*|(?:brand)?anschl[aä]g\w*|cyber\w*|ciberataques?|glitch\w*|grid failure|fall[ao]|protest\w*|walk.?out|strike action|huelga|greve|grève|streik|sciopero|planned|scheduled|maintenance|programad\w*|"
    r"ntsb|hearings?|preliminary|investigat\w*|investig\w+|ermittl\w*|enquête|indagin\w+|probe[sd]?|promot\w*|funerals?|mourn\w*|vigil|buried|black box\w*|lessons|last (?:week|month|year|summer|winter)|(?:days|weeks|months?|years?|años|ans|jahre|anni) (?:after|later|since|on|después|après|nach|dopo)|"
    r"reopen\w*|resum(?:es?|ed|ing)|restor(?:ed|es|ing)|lifted|back to normal|reabr\w+|reanud\w+|normaliz\w+|could|might|may|threatens?|brac(?:e|es|ing)|prepar\w+|expected|likely|forecast\w*|how to|what to do|why|tips|here.s|simulat\w+|drill|exercise|mock|"
    r"lawsuits?|sued?|trial|court|charged|arrest\w*|convicted|jailed|sentenced|insurance|compensation|documentary|netflix|lyrics|song"
)
# A hole, where the word can also mean something else, and what shows that it is one in the ground.
PIT = r"voragin[ei]"
STREET = r"strad[ae]|vi[ae]|auto|asfalto|camion|cas[ae]|palazz[oi]|marciapiede|si apre"
# By themselves: what it is about, what has to be with it, and what shows that it is about something else.
STRANGE = {
    'turbulence': (
        (r"turb[uo]l[eê]n(?:ces?|cias?|z\w*)", FLYER + r"|flights?|passengers?|airlines?|cabin crew|crew|flight attendants?|vuelos?|pasajeros|aerol[ií]neas?|voos?|passageiros|vols?|passagers|flug|flüge|passagiere|volo|passeggeri|mid.?air",),
        r"economic|political|markets?|geopolitical|leadership|ceo|boss|financial|trade|study|climate change|afraid|fear of|how|what is|why|worst routes|most turbulent|seats?|bankrupt\w*|layoffs?|jobs?|orders?|deliver(?:y|ies)|investors?|schedules?|"
        r"reputation|recovery|profits?|rivals?|supply chain|safety risk|gobierno|casos|continues|stellen|vorstand|lieferkette|insolven\w+|privati[zs]\w+|quiebra|crisis|crise|krise",
    ),
    'gas': (
        (r"gas|gasoline|methane|pipelines?|lng|propane|ammonia|am[oô]n[ií]a[ck]?o?|chlorine|gasoductos?|metano|gás|gasodutos?|gaz|gazoduc|méthane|gasleitung|gaspipeline|gasexplosion|gasaustritt|gasleck|gasdotto|(?:coal|gold|copper|salt|rat.hole|illegal) mines?|mine(?=.*\b(?:trapped|miners?|rescue\w*|underground)\b)|colliery|mina de carb[oó]n|mine de charbon|miniera di carbone|zeche|bergwerk|miners|mineros|mineurs|bergleute|minatori",
         r"leak(?:s|ed|ing)?|explo\w+|blasts?|ruptur\w*|blowout|fuga|escape|estall\w+|vazamento|fuites?|coup de grisou|firedamp|gasexplosion|gasaustritt|gasleck|esplo\w+",
         HURT + r"|evacuat\w*|evacua\w+|évacu\w*|evakuier\w*|homes?|houses?|building|casas?|viviendas|maisons?|immeuble|häuser|haus|palazz\w+|destroy\w*|trapped|atrapad\w+|emergency|emergencia"),
        r"tear gas|gas(?:oline)? prices?|gas stations?|explor\w+|explosive growth|water (?:main )?leak|leaked|data|memo|documents?|kitchen|gas chamber|laughing gas|poisoning|russia\w*|ukrain\w*|gaza|israel\w*|iran\w*|houthi\w*|sabotage|nord ?stream|bombs?|ied|land ?mines?|soldiers?|troops|peacekeepers?|military|convoy|tanker|strait|soldados?|militar(?:es)?|soldats?|soldaten|comandante|guardia civil|artesanal(?:es)?|militants?|terror\w*|"
        r"minas? antipersona\w*|minas? terrestres?|fireworks|suicide",
    ),
    'sinkhole': (
        (rf"sinkholes?|erdfall|socav[oó]n(?:es)?|crateras?|(?:{PIT})\b(?=.*\b(?:{STREET})\b)|(?:{STREET})\b.*\b(?:{PIT})",),
        r"budget|taxpayers?|water (?:main|pipe)|burst pipe|hydrant|sewer|tuber[ií]as?|fuga de agua|tubula(?:ção|ções)|adutora|tubatur[ae]|canalisation|(?:wasser)?rohrbruch|golf|council|senator|president|charity|raises|debt|deficit|fiscal|financial|repairs? (?:complete|finished|begins?)|miliardi|milioni|conti|bilanci\w*|casse|sanità|millones|milhões|virgen|santuario|carnaval|mineros|minas?|lua|marte|russ[ao]|megapetardo|"
        r"meteorit\w*|asteroide|no es un",
    ),
}
# The animals, by what a card can call them.
ANIMALS = {
    'whales': r"whales?|dolphins?|porpoises?|orcas?|ballenas?|cachalotes?|delf[ií]n(?:es)?|baleias?|golfinhos?|baleines?|dauphins?|(?:pott)?wale?|delfine?|balen[ae]|delfin[oi]|capodogli\w*",
    'sharks': r"sharks?|tibur[oó]n(?:es)?|tubar(?:ão|ões)|requins?|haie?|squal[oi]",
    'fish': r"fish|oarfish|squid|octopus\w*|crabs?|starfish|peces|calamar(?:es)?|peixes?|poissons|fische|pesci",
    'jellyfish': r"jellyfish|man.o.war|medusas?|águas?-vivas?|méduses?|quallen|meduse",
    'turtles': r"(?:sea )?turtles?|tortugas?|tartarugas?|tortues?|schildkröten?|tartarughe",
    'seals': r"seals|sea lions?|walrus(?:es)?|manatees?|focas?|lobos? marinos?|leões? marinhos?|phoques?|robben|foche",
    'birds': r"birds?|geese|ducks|crows|pelicans?|penguins?|seabirds?|flamingos?|aves|pájaros|ping[uü]inos?|pássaros|pinguins|oiseaux|vögel|uccelli",
    'insects': r"locusts?|bees?|wasps|hornets?|(?:flying )?ants|moths|butterfl(?:y|ies)|mosquito(?:e?s)?|cicadas?|langostas|abejas|avispas|mosquitos|gafanhotos|abelhas|criquets|frelons?|abeilles|heuschrecken|wespen|cavallette|zanzare",
    'animals': r"elephants?|(?:polar |grizzly |brown )?bears?|wolves|leopards?|boars?|coyotes?|moose|monkeys?|macaques?|hippos?|crocodiles?|alligators?|snakes?|rats|mice|frogs|toads|kangaroos?|animals?|livestock|cattle|reindeer|osos?|lobos|elefantes?|jabal[ií](?:es)?|serpientes|animales|onças?|animais|ours|"
               r"loups|sangliers?|animaux|bären?|wölfe|wildschweine?|tiere|ors[oi]|lup[oi]|cinghiali?|animali",
}
ODD = (
    r"strand(?:ed|ings?)|beach(?:ed|ing)|wash(?:ed|es|ing)? (?:up|ashore)|mass (?:deaths?|die.?offs?|mortality|strandings?)|die.?offs?|(?:found|turn(?:ed|ing)? up) dead|dead (?:birds|fish|whales?|dolphins?|seals|sharks?|turtles?)|"
    r"(?:hundreds|thousands|dozens|scores|millions|tons) of dead \w+|(?:hundreds|thousands|dozens|scores|millions) of (?:\w+ ){0,2}?(?:birds|fish|crabs|animals|whales|dolphins|jellyfish|bees|bats|turtles|penguins|seals|snakes|locusts|moths|ants)|swarm(?:s|ed|ing)?|(?:invasions?|invad\w+|infestations?)(?=.*\b(?:beach\w*|towns?|cit(?:y|ies)|streets?|crops?|homes?|villages?|airport|millions|thousands|hundreds)\b)|(?:ram(?:s|med|ming)?|sinks?|sank|attack(?:s|ed)?) (?:\w+ ){0,3}?(?:boats?|yachts?|sailboats?)|"
    r"rampag\w+|(?:unusual(?:ly)?|strange(?:ly)?|bizarre|unprecedented|never.before|unexplained|baffl\w+|myster\w+)(?=.*\b(?:behaviou?r|sight\w+|spotted|seen|appear\w*|deaths?|dead|die[sd]?|dying|beach\w*|numbers|hundreds|thousands)\b)|(?:fall|fell|falling) from the sky|unusual behaviou?r|far from home|"
    r"varad[oa]s?|varamientos?|encallad[oa]s?|mortandad|aparecen muert\w+|plaga|enjambres?|insólit\w+|extrañ\w+|inusual|encalh\w+|mortandade|enxame|incomum|échou\w+|hécatombe|mortalité massive|inhabituel\w*|essaims?|gestrandet\w*|"
    r"massensterben|fischsterben|vogelsterben|ungewöhnlich\w*|spiaggiat\w+|moria|sciam[ei]|insolit\w+"
)
TAME = (  # animals in the names of teams and companies, on a plate, in a zoo or in a book
    r"miami|chargers|warriors|golden knights|nets|shootout|points?|goals?|coach|season|wins?|beat|games?|quarterback|shark tank|bull|markets?|stocks?|shares|movie|film|(?:loan|claim) sharks?|patriots|bills|jets|nhl|nfl|nba|mlb|playoffs?|chicago|detroit|"
    r"super bowl|recipes?|restaurant|zodiac|horoscope|pets?|dogs?|cats?|zoo|circus|fossil\w*|dinosaurs?|millions? years|study|scientists? (?:discover|find)\w*|flu|h5n1|vogelgrippe|gripe aviar|grippe aviaire|aviaria|new species|stamps?|coins?|tattoo|pokemon|crypto|bitcoin|"
    r"whale (?:wallet|watching)|hunting|festival|christmas|weihnacht\w*|navidad|museum|skeleton|trafficking|smuggl\w+|sell(?:ing)?|book|novel|artist|art|exhibition|stuffed|toy|trains?|rail services?|police|teddy|paddington|sculpture|ancient|archaeolog\w*|century|filthy|squalid|cruelty|neglect\w*|hoard\w*|exports?|exported|imports?|bomb|fined|multa\w*|pollut\w*|contamina\w*|polui\w*|spill\w*|sewage|industrial|invasive|species|gallery|exhibit\w*|gm|contract|ice cream|anglers?|bait|lures?|planes?|flights?|aircraft|"
    r"releas(?:e[sd]?|ing)|rehabilitat\w+|tenants?|landlords?|cottage|shipwreck|oily|oiled"
)


def words(some):
    return re.compile(rf'(?<!\w)(?:{some})(?!\w)', re.I)


EFFECTS = {kind: [words(some) for some in all_of] for kind, all_of in EFFECTS.items()}
STRANGE = {kind: ([words(some) for some in all_of], words(other)) for kind, (all_of, other) in STRANGE.items()}
ANIMALS = {kind: words(some) for kind, some in ANIMALS.items()}
NOT, ODD, TAME, ATTACK = words(NOT), words(ODD), words(TAME), words(r'attack(?:s|ed|ing)?|ataques?|attaques?')


def effects(title):
    """Which of power, travel and crash a title is about."""
    return [kind for kind, all_of in EFFECTS.items() if all(some.search(title) for some in all_of)] if not NOT.search(title) else []


def strange(title):
    """The kinds that count without any weather."""
    if not NOT.search(title):
        found = [kind for kind, (all_of, other) in STRANGE.items() if all(some.search(title) for some in all_of) and not other.search(title)]
        if found:
            return found
    if ODD.search(title) and not TAME.search(title) and not NOT.search(ATTACK.sub(' ', title)):  # animals can attack too
        return [kind for kind, some in ANIMALS.items() if some.search(title)][:1]
    return []
