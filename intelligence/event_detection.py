"""Staged event detection (method wk-detect/0.5.1-v1) — offline, not wired into any live path.

Replaces title-term scoring with four stages. Every rule is deterministic; the lexicons are data, below.

  Stage 1  candidate detection   entities/sectors, event type, potential vs actual consequence, commentary
  Stage 2  incident correlation  event class + shared entities/rare content terms + time + geography; syndication
  Stage 3  materiality/evidence  actual vs potential impact (materiality) kept separate from evidence confidence
  Stage 4  decision              ESCALATE / VERIFY / WATCH / REFERENCE with provisional marking

Uncertainty handling: nothing is dropped at Stage 1 for lacking corroboration; an uncertain high-impact candidate
is kept and routed to VERIFY. Co-occurrence never implies causation (no causal edges are produced at all).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from intelligence import weekly_evidence as we

METHOD_VERSION = "wk-detect/0.6.0-v1c"

# ── Lexicons (data) ──────────────────────────────────────────────────────────────────────────────────
EVENT_TYPES = {
    "cyber_incident": (r"cyber[- ]?attacks?", r"cyber ?security (?:incident|breach|event|attack)", r"cyber incident",
                       r"data breach(?:es)?", r"breach(?:ed)?", r"hack(?:ed|ers?|ing)?", r"ransomware", r"malware",
                       r"data (?:was |were |has been )?stolen", r"stolen data", r"security incident",
                       r"compromis(?:ed|e)", r"unauthori[sz]ed access", r"data (?:likely |was )?accessed",
                       r"personal data", r"leak(?:ed|s)?", r"wiped", r"card skimmers?", r"skimmers?", r"hijacked"),
    "outage": (r"unable to (?:access|use|log ?in)", r"outages?", r"blackouts?", r"power cuts?", r"power outages?", r"without power", r"goes? down",
               r"went down", r"is down", r"offline", r"disruptions?", r"disrupted", r"ground stops?", r"grounded",
               r"flights? (?:cancell?ed|delayed)", r"shut ?down", r"(?:system|network|service|power) failures?", r"degraded",
               r"restor(?:e|ed|ing) services?", r"services? (?:restored|disabled|suspended)", r"portal disabled",
               r"power (?:is |still |remains? )?out", r"knock(?:s|ed|ing)? out power", r"cuts? power", r"cut power",
               r"los(?:t|e|es|ing) power", r"supply (?:is )?at risk", r"(?:power|energy|fuel) shortages?",
               r"(?:towers?|lines?|poles?|substations?) (?:\w+ )?(?:crushed|toppled?|downed|collapsed?|damaged)",
               r"(?:crushed|toppl\w+|downed|collapsed) (?:\w+ )?(?:transmission )?(?:towers?|lines?|poles?)"),
    "hazard": (r"earthquakes?", r"quakes?", r"tsunamis?", r"cyclones?", r"bushfires?", r"fire warnings?", r"emergency warnings?", r"flash flood\w*", r"(?:major|severe|moderate) flood(?:ing)?", r"flood (?:warnings?|emergency|evacuation\w*)",
               r"hail(?:storm)?", r"severe (?:thunder)?storms?", r"(?:severe|extreme|catastrophic) heatwaves?", r"heatwave warnings?", r"tornado(?:es)?", r"tremors?", r"storm warnings?",
               r"evacuation (?:order|warning)s?", r"damaging winds?"),
    "supply_shortfall": (r"lack of reserve", r"lor[123]", r"reserve shortfalls?", r"supply (?:gap|shortfall)s?", r"(?:power|energy|gas|fuel) shortages?",
                         r"load shedding", r"grid (?:emergency|strain)"),
    "water_quality": (r"contaminat\w+", r"boil[- ]water", r"do not drink", r"unsafe to drink", r"above (?:health |safety )?guidelines",
                      r"water quality", r"e\.? coli"),
    "service_disruption": (r"ambulance (?:delays?|ramping|shortages?)", r"waiting for an ambulance", r"hospital (?:bypass|diversion)",
                           r"ambulances? unavailable", r"tech(?:nology)? failure"),
    "physical": (r"fires?", r"explosions?", r"blasts?", r"sunk", r"sinks?", r"derail\w*", r"collapse[sd]?",
                 r"(?:missile|drone|rocket) (?:strike|attack)s?", r"attacks? on"),
    "vulnerability": (r"cve-\d{4}-\d+", r"vulnerabilit(?:y|ies)", r"zero-?days?", r"known exploited",
                      r"actively exploited", r"exploited in the wild", r"security bulletins?", r"patch(?:es)?",
                      r"security advisor(?:y|ies)", r"authorization bypass", r"remote code execution", r"auth(?:entication)? bypass",
                      r"exploited (?:flaws?|bugs?|vulnerabilit(?:y|ies))"),
}
# Sectors whose disruption is a consequence in itself, with the entity words that identify them.
SECTORS = {
    "retail_food": (r"coles", r"woolworths", r"aldi", r"supermarkets?", r"grocer(?:y|ies)", r"food (?:supply|chain)",
                    r"freezers?", r"fridges?", r"refrigerat\w*", r"cold chain"),
    "health": (r"hospitals?", r"nsw health", r"sa health", r"qld health", r"health (?:system|service|network)s?",
               r"ambulance", r"medicare", r"pharmac(?:y|ies)", r"medibank", r"clinics?"),
    "telecom": (r"telstra", r"optus", r"vodafone", r"tpg", r"nbn", r"telecom\w*", r"mobile network",
                r"triple zero", r"emergency calls?", r"telco"),
    "aviation": (r"airlines?", r"airports?", r"qantas", r"virgin australia", r"jetstar", r"flights?",
                 r"air traffic", r"ground stops?", r"faa", r"grounded"),
    "energy": (r"aemo", r"power grid", r"electricity", r"blackouts?", r"power (?:cuts?|outages?)", r"without power",
               r"transmission (?:lines?|towers?)", r"ausgrid", r"electranet", r"powercor", r"energy (?:market|supply)"),
    "finance": (r"banks?", r"banking", r"financial(?: services?| firm| group)?", r"brokers?", r"brokerage", r"insurers?",
                r"superannuation", r"super funds?", r"westpac", r"anz", r"commonwealth bank", r"nab", r"payments?", r"eftpos",
                r"visa", r"mastercard", r"asx", r"apra", r"financial system"),
    "cloud_platform": (r"microsoft", r"azure", r"aws", r"amazon web services", r"google cloud", r"cloudflare",
                       r"crowdstrike", r"outlook", r"office 365", r"microsoft 365", r"m365", r"oracle cloud",
                       r"salesforce", r"github", r"google", r"amazon", r"apple", r"okta", r"atlassian", r"zoom", r"slack"),
    "government": (r"services australia", r"centrelink", r"mygov", r"ato", r"home affairs", r"department of"),
    "emergency_services": (r"emergency services?", r"police", r"fire (?:brigade|service|rescue)s?", r"ambulance",
                           r"triple zero", r"(?<![\d,.])000(?![\d,])", r"state emergency service", r"ses"),
    "transport_water": (r"water (?:supply|treatment)", r"(?:tap|drinking) water", r"water quality", r"rail(?:way)?", r"trains?", r"ports?", r"ferry", r"toll"),
    "consumer_service": (r"tourism", r"resorts?", r"hotels?", r"theme parks?", r"cinemas?", r"holiday parks?", r"gyms?",
                         r"booking (?:portal|service|system)s?", r"portals?", r"national parks", r"campgrounds?",
                         r"customers? (?:data|accounts?)", r"loyalty"),
}
ESSENTIAL = frozenset({"emergency_services", "retail_food", "health", "telecom", "aviation", "energy", "finance", "cloud_platform",
                       "government", "transport_water"})
# Captain's tiered operational-relevance model. A sector NEVER escalates on its own: the tier only weights a
# stated event with a stated consequence (see decide()).
#   Tier 1 critical essential services/infrastructure; Tier 2 systemically important dependencies and supply
#   chains; Tier 3 context-dependent services (including anything with no recognised sector).
SECTOR_TIER = {"emergency_services": 1, "energy": 1, "telecom": 1, "health": 1, "aviation": 1, "transport_water": 1, "finance": 1,
               "cloud_platform": 2, "retail_food": 2, "government": 2, "consumer_service": 3}
CONSEQUENCE = (r"outages?", r"offline", r"(?:is|are|went|goes) down", r"disabled", r"grounded", r"ground stops?",
               r"without power", r"power (?:is |still )?out", r"unable to (?:access|use|log ?in)", r"suspend\w*", r"cancell?ed",
               r"spoil\w*", r"useless", r"knock\w* out", r"halted", r"shut ?down", r"los(?:t|e|ing) power", r"(?:power|grid|network|service|system|payment|platform|cloud|server)s? (?:\w+ )?fail\w*",
               r"(?:system|network|service|power) failures?", r"sunk", r"disrupt\w+", r"wiped", r"taken offline", r"blackouts?")
DATA_EXPOSURE = (r"data (?:was |were |has been )?(?:stolen|exposed|leaked|accessed)", r"(?:stolen|leaked|exposed) (?:data|details)",
                 r"breach(?:es)? (?:affects?|exposes?|hits?)", r"personal data", r"customer (?:data|details)",
                 r"client data", r"card details", r"\d{2,3},\d{3}\s+(?:clients|customers|users|people)")
SAFETY = (r"injur\w+", r"deaths?", r"killed", r"fatal\w*", r"evacuat\w+", r"hospitali[sz]ed", r"casualt\w+", r"trapped")
CASCADING = (r"cascad\w+", r"knock-?on", r"flow-?on", r"across (?:multiple|several) (?:sectors|services|industries)")
MINOR = (r"\w+-minute", r"minutes?", r"brief(?:ly)?", r"some customers", r"partial(?:ly)?", r"limited", r"intermittent", r"isolated")
RETROSPECTIVE = (r"investigated", r"post-(?:blackout|outage|incident)", r"convicted", r"charged", r"sentenced", r"jailed", r"guilty", r"trial", r"verdict", r"inquest", r"court", r"fined",
                 r"complaints?", r"compensation", r"claims?", r"agm", r"inquiry", r"review", r"restored", r"resolved",
                 r"apolog\w+", r"lessons?", r"anniversary", r"fallout",
                 # governance and aftermath coverage of a PAST outage (AGM, shareholder questions, economic-cost modelling, 'fell short'): it reports
                 # on the outage, it is not evidence the outage is live (Telstra, 13 Oct: nine such headlines read as 'URGENT TO VERIFY, ongoing')
                 r"shareholder grilling", r"annual general meeting", r"hot seat",
                 r"cost(?:s|ing)?\s+(?:the\s+)?(?:\w+\s+){0,2}economy", r"economic (?:cost|impact|modell?ing|damage|toll)",
                 r"modell?ing (?:finds|shows|suggests|estimates)", r"fell short",
                 r"report (?:finds|says|reveals|shows)", r"(?:says|finds|reveals|shows) (?:new )?report",
                 r"near[- ]miss(?:es)?", r"post-?mortems?",
                 # a root cause that HAS BEEN found is retrospective; 'engineers investigate root cause' is a live incident
                 r"root[- ]cause\b[^.;]{0,40}\b(?:identified|found|revealed|confirmed|analysis|report)",
                 r"(?:identified|found|reveals?|revealed|confirmed|confirms)\b[^.;]{0,40}\broot[- ]cause")        # #669: commentary and analysis about a PAST event
HEDGE = (r"likely", r"may have", r"might have", r"possibly", r"suspected", r"reportedly", r"apparent", r"alleged\w*", r"believed to")
POLITICS = (r"liberal", r"labor", r"coalition", r"opposition", r"minister", r"premier", r"election", r"policy", r"parliament",
            r"senator", r"prime minister", r"government plan", r"throws open")
WARNING = (r"warnings?", r"alerts?", r"watch", r"advis(?:ory|ed)", r"issued", r"expected", r"possible", r"could")
FORECAST = (r"forecast", r"lor[123]", r"scheduled", r"planned", r"projected", r"outlook")
CANCELLED = (r"cancell?ation of", r"cancell?ed:", r"reclassification of", r"ceased operating", r"resolved")
CONFLICT = (r"troops?", r"military", r"missiles?", r"drones?", r"air ?strikes?", r"\bwar\b", r"rebels?", r"shelling", r"invasion",
            r"insurgents?", r"strikes on", r"killed in", r"blast after", r"projectile")
ROUTINE_CAUSE = (r"due to (?:the )?(?:weather|fog|wind|storms?|bad weather|weather conditions)", r"weather (?:conditions|delays?)")
ANON_SOURCE = (r"(?<![-\w])sources?\b(?!\s+code)", r"anonymous", r"unnamed")
ONGOING = (r"continues?", r"still", r"ongoing", r"remains?", r"races? to", r"live:")
SCALE = (r"nation(?:wide|al)", r"global(?:ly)?", r"worldwide", r"widespread", r"millions?", r"major incident",
         r"in (?:three|four|five|\d+) states", r"across (?:the )?(?:country|australia|us|world)", r"hundreds of",
         r"billions?", r"almost 24 hours")
ACTUAL = (r"hit by", r"disabled", r"stolen", r"(?:is|are|went|goes) down", r"outages?", r"grounded", r"ground stop",
          r"declared", r"wiped", r"knocked out", r"races? to (?:restore|fix)", r"apologis\w+", r"(?:deeply )?sorry",
          r"suffering", r"hacked", r"breached", r"confirmed", r"investigat\w+", r"affected", r"impacted",
          r"without power", r"offline", r"taken offline", r"useless", r"disrupt\w+", r"restor\w+")
POTENTIAL = (r"warns?", r"could", r"risk", r"threat", r"may ", r"might", r"fears?", r"experts? say", r"just the start",
             r"at risk", r"vulnerab\w+", r"potential")
COMMENTARY = (r"exposes? (?:global )?reliance", r"under scrutiny", r"opinion", r"analysis[:,]", r"what we know",
              r"lessons?", r"why ", r"how .* (?:could|might)", r"just the start", r"puts? .* (?:under|at risk)",
              r"reliance on", r"explainer", r"fallout", r"wake-?up call", r"shows? how", r"anxiety", r"unready", r"unprepared")
# A single named-feed suffix marks a syndicated copy of that wire/outlet's story.
_SYNDICATION_SUFFIX = re.compile(r"\s[-–]\s(reuters|ap news|aap|bloomberg|afp)\s*$", re.IGNORECASE)

_WORDS = re.compile(r"[a-z0-9][a-z0-9'\-]+")
_STOP = frozenset(["the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "with", "after", "as", "at", "by", "from", "is", "are", "was", "were", "be", "been", "it", "its", "this", "that", "into", "over", "amid", "about", "says", "said", "say", "new", "breaking", "live", "how", "why", "what", "who", "will", "can", "could", "may", "might", "not", "no", "more", "most", "than", "their", "they", "them", "his", "her", "he", "she", "we", "you", "our", "your", "up", "out", "off", "per", "vs", "via", "also", "still", "just", "now", "today", "week", "day", "year"])


def _rx(terms) -> re.Pattern:
    return re.compile(r"(?<![a-z0-9])(?:" + "|".join(terms) + r")(?![a-z0-9])", re.IGNORECASE)


_TYPE_RX = {k: _rx(v) for k, v in EVENT_TYPES.items()}
_SECTOR_RX = {k: _rx(v) for k, v in SECTORS.items()}
_CONSEQ_RX, _EXPOSE_RX, _RETRO_RX, _ONGOING_RX = _rx(CONSEQUENCE), _rx(DATA_EXPOSURE), _rx(RETROSPECTIVE), _rx(ONGOING)
_SAFETY_RX, _CASCADE_RX, _MINOR_RX = _rx(SAFETY), _rx(CASCADING), _rx(MINOR)
_HEDGE_RX, _POLITICS_RX = _rx(HEDGE), _rx(POLITICS)
_WARN_RX, _FORECAST_RX, _CANCEL_RX, _CONFLICT_RX, _ROUTINE_RX = _rx(WARNING), _rx(FORECAST), _rx(CANCELLED), _rx(CONFLICT), _rx(ROUTINE_CAUSE)
_ANON_RX = re.compile("|".join(ANON_SOURCE), re.IGNORECASE)
_CUSTOMERS_RX = re.compile(r"(\d{1,3}(?:,\d{3})+|\d{3,})\s+(?:\w+\s+){0,2}(?:customers|homes|households|properties|residents|people|users|clients)", re.IGNORECASE)
_DURATION_RX = re.compile(r"(\d+|a|an|one|two|three|four|five|six|several)[- ](minutes?|hours?|days?)", re.IGNORECASE)
# 'Inquiry continues into the Telstra outage' / 'review ongoing' / 'trial continues': a PROCESS about a past event continues; the service
# disruption does not. It is not a continuation cue for the outage itself.
_PROCESS_CONT_RX = re.compile(r"\b(?:inquiry|inquest|investigation|investigations|probe|review|reviews|hearing|hearings|trial|audit|talks|negotiations|"
                              r"court case|class action|royal commission|search|clean-?up)\b(?:(?!\b(?:as|while|after|when|but|and|amid|because|although|though)\b)[^.;,]){0,30}?"
                              r"\b(?:continues?|ongoing|still|remains?)\b", re.IGNORECASE)


def _ongoing_cue(text: str) -> bool:
    """An explicit continuation cue about the SERVICE (still / continues / ongoing / remains), not about an inquiry or other process."""
    return bool(_ONGOING_RX.search(_PROCESS_CONT_RX.sub(" ", text or "")))


_RESTORED_RX = _rx((r"restored", r"resolved", r"back online", r"power is back", r"services? resumed"))
# Negated / in-progress / partial restoration ('power not restored', 'services yet to come back online', 'being restored', 'partially back
# online', 'restoration unlikely'): the service is NOT restored. These spans are removed before looking for an affirmative restoration.
_NEG_RESTORE_RX = re.compile(
    r"(?:\b(?:not|never|no longer|yet to|\w+n't)\s+(?:\w+\s+){0,3}?(?:be\s+)?(?:restored|resolved|back online))"
    r"|(?:\bbeing\s+(?:\w+\s+){0,2}?(?:restored|resolved))"
    r"|(?:\b(?:partial(?:ly)?|partly|mostly|largely)\s+(?:\w+\s+){0,1}?(?:restored|resolved|back online))"
    r"|(?:\brestoration\s+(?:is\s+)?(?:unlikely|delayed|uncertain|postponed))", re.IGNORECASE)


def _negated_restore(text: str) -> bool:
    return bool(_NEG_RESTORE_RX.search(text))


def _affirmative_restored(text: str) -> bool:
    """True when the text affirms restoration, ignoring negated, in-progress and partial phrasings."""
    return bool(_RESTORED_RX.search(_NEG_RESTORE_RX.sub(" ", text)))


# 'restored' / 'resolved' make a report retrospective only when they state a COMPLETED restoration. A forecast ('will be restored by 5pm'),
# a wait ('remain down until resolved'), or a negated / in-progress / partial restoration describes a live outage.
_UNTIL_RESTORE_RX = re.compile(r"\buntil\s+(?:\w+\s+){0,3}?(?:restored|resolved|fixed)\b", re.IGNORECASE)


def _strip_live_restore(text: str) -> str:
    text = _NEG_RESTORE_RX.sub(" ", text or "")
    text = _FORECAST_RESTORE_RX.sub(" ", text)
    return _UNTIL_RESTORE_RX.sub(" ", text)


# A forecast ('will be restored by 5pm', 'restoration expected') says the service is NOT yet restored; a hedged claim ('reportedly restored',
# 'believed to be restored') is not an affirmative status statement. Neither may override explicit ongoing evidence as 'restored'.
_FORECAST_RESTORE_RX = _rx((r"(?:will|would|should|could|may|might|expected to|due to|set to|hoped? to|likely to|yet to|not yet|aim(?:s|ing)? to|working to)\s+(?:be\s+)?(?:fully\s+)?(?:restored|resolved|back online)",
                            r"restoration\s+(?:expected|due|estimated|forecast|by|time)", r"(?:until|before)\s+(?:power|service|services|supply)\s+(?:is|are|can be|has been)\s+(?:restored|resolved)"))
_HEDGED_RESTORE_RX = _rx((r"(?:reportedly|allegedly|apparently|supposedly|believed to be|said to be|claims? to be|understood to be|thought to be|possibly|perhaps)\s+(?:\w+\s+){0,2}(?:restored|resolved|back online)",
                          r"(?:restored|resolved|back online)\b[^.;]{0,60}\b(?:reportedly|allegedly|apparently|unconfirmed)"))
# Proportionality (Captain, 2026-11-23): customer count is NOT a universal threshold. For Tier 1 network services (energy,
# telecom, water) an ONGOING confirmed outage of at least this many customers is high materiality even when described as regional.
ONGOING_NETWORK_OUTAGE_CUSTOMERS = 10_000
_NETWORK_SECTORS = frozenset({"energy", "telecom", "transport_water", "emergency_services"})
_SCALE_RX, _ACTUAL_RX, _POTENTIAL_RX, _COMM_RX = _rx(SCALE), _rx(ACTUAL), _rx(POTENTIAL), _rx(COMMENTARY)
_COMPROMISE_RX = re.compile(r"(?<![a-z])(?:hijacked|hacked|breached|ransomware|stolen|skimmers?|compromised|wiped|malware|hit (?:by|with) (?:a )?(?:cyber\w*|ransomware|malware))(?![a-z])", re.IGNORECASE)
_PROPER = re.compile(r"\b([A-Z][a-zA-Z]{2,}(?:\s+[A-Z][a-zA-Z]{2,})*)\b")
_PROPER_STOP = frozenset({"breaking", "live", "the", "australia", "australian", "government", "minister", "morning",
                          "why", "how", "what", "who", "nationwide", "monday", "tuesday", "wednesday", "thursday",
                          "friday", "saturday", "sunday"})


# ── Stage 1: candidate detection ─────────────────────────────────────────────────────────────────────────
@dataclass
class Candidate:
    event_id: str
    title: str
    source: str
    published: datetime | None
    geography: str
    types: tuple[str, ...]
    sectors: tuple[str, ...]
    orgs: frozenset
    scale: bool
    compromise: bool
    actual: bool
    potential: bool
    commentary: bool
    is_candidate: bool
    consequence: str          # essential_service | broad_user_impact | unknown | none
    family: str
    kind: str
    tier: int | None = None   # 1/2/3 from the sectors found; None = no recognised sector
    status: str = "none"      # stated | unconfirmed | retrospective | potential | warning | forecast | none  (what the HEADLINE says about impact)
    exposure: bool = False    # a data-exposure consequence is stated
    safety: bool = False      # a safety consequence (injury, death, evacuation) is stated
    cascading: bool = False   # cascading / knock-on impact is stated
    minor: bool = False       # the disruption is described as brief/partial/limited
    customers: int | None = None   # affected customers stated in the headline
    ongoing: bool = False     # still in progress (not stated as restored/resolved)
    conflict: bool = False    # armed-conflict reporting (never escalated on its own)
    hedged: bool = False      # hedged or anonymously sourced (likely / reportedly / 'sources say')
    legacy: dict = field(default_factory=dict)
    url: str = ""             # the report's address
    origin: str = ""          # underlying origin established outside the text, else unknown
    summary: str = ""         # the report's summary text (used only for Australian-relevance checks, never for classification)
    time_verified: bool = False   # ``published`` is a parseable publication time (not the collection-time fallback): see _time_verified
    time_claimed: bool = False    # ``published`` parses but its provenance says it is only CLAIMED (aggregator pubDate, date-only): see _time_trusted
    day_precision: bool = False   # the publication time is a DATE (confidence verified/claimed, precision day): can support KNOWN STALE, never hour-level freshness
    provenance: dict = field(default_factory=dict)   # published_at_basis / precision / confidence / publisher_domain ... present on the row, else {}

    @property
    def primary_type(self) -> str:
        for t in ("cyber_incident", "outage", "supply_shortfall", "water_quality", "service_disruption", "hazard", "physical", "vulnerability"):
            if t in self.types:
                return t
        return "other"


_ORG_LEX = _rx((r"coles", r"woolworths", r"aldi", r"medibank", r"telstra", r"optus", r"vodafone", r"tpg", r"nbn",
                r"qantas", r"jetstar", r"virgin australia", r"westpac", r"anz", r"commonwealth bank", r"nab",
                r"microsoft", r"azure", r"aws", r"amazon web services", r"google cloud", r"cloudflare", r"crowdstrike",
                r"oracle", r"salesforce", r"github", r"aemo", r"ausgrid", r"electranet", r"nsw health", r"sa health",
                r"services australia", r"national parks"))
_PUBLISHER_SUFFIX = re.compile(r"\s[-–|]\s[^-–|]{2,60}$")


def core_title(title: str) -> str:
    """Title without a trailing ' - Publisher' feed suffix (aggregators append the outlet name)."""
    return _PUBLISHER_SUFFIX.sub("", title or "").strip()


def _orgs(title: str) -> frozenset:
    t = core_title(title)
    first, _, rest = t.partition(" ")
    t = rest if first[:1].isupper() else t              # a sentence-initial word is capitalised by position, not as a name
    found = {m.group(1).lower() for m in _PROPER.finditer(t)} | {m.group(0).lower() for m in _ORG_LEX.finditer(core_title(title))}
    return frozenset(o for o in found if o not in _PROPER_STOP and len(o) > 2)


def _pub_not_credible(event: dict) -> bool:
    """Provenance says ``published_at`` is not a usable publication time (basis unknown / collected_fallback: e.g. a date taken from the
    title that may be an EVENT date). It is then ignored and the report is timed by collection, as if it had no published time. Rows with
    no provenance are never affected."""
    return event.get("published_at_basis") in ("unknown", "collected_fallback")


def _report_time(event: dict):
    """When the report was PUBLISHED. Report chronology (restored vs ongoing) must follow publication, not ingestion: an older
    restoration article collected after a newer ongoing report must not win. The stored ``published_at`` is used when it parses
    and is not later than collection (plus a small clock skew); otherwise collection time, which is the only time we have."""
    collected = we._parse_ts(event.get("collected_at"))
    published = we._parse_ts(event.get("published_at")) if event.get("published_at") and not _pub_not_credible(event) else None
    if published and (collected is None or published <= collected + timedelta(hours=1)):
        return published
    return collected


def _time_verified(event: dict) -> bool:
    """True only when the report carries a parseable published time that is not later than its collection time (+1h skew), i.e. when
    _report_time() returned a real publication time. A row with no published time (Google News and some other feeds) is timed by its
    collection time, which says when WE saw it, not when it was written: a nine-day-old republished story would look new."""
    if not event.get("published_at") or _pub_not_credible(event):
        return False
    published = we._parse_ts(event.get("published_at"))
    collected = we._parse_ts(event.get("collected_at"))
    return bool(published) and (collected is None or published <= collected + timedelta(hours=1))


def _time_trusted(event: dict) -> bool:
    """Provenance check on a parseable publication time. True when the row carries NO provenance (today's behaviour, unchanged) or its
    basis is the source's own clock (feed / feed_corrected_utc) at better than day precision and not marked claimed/unknown. An aggregator's
    pubDate (aggregator_claimed), a date-only value, a collection fallback or an unknown basis is only CLAIMED: it can place a report in time
    but cannot ESTABLISH that it is current. A publisher domain is never consulted here."""
    basis, conf, prec = event.get("published_at_basis"), event.get("published_at_confidence"), event.get("published_at_precision")
    if not (basis or conf or prec):
        return True
    if basis is not None and basis not in ("feed", "feed_corrected_utc"):
        return False
    if conf is not None and conf not in ("verified", "feed"):
        return False
    return prec != "day"


def _event_provenance(event: dict) -> dict:
    return {k: event[k] for k in ("publisher_domain", "publisher_family", "published_at_basis", "published_at_precision",
                                  "published_at_confidence", "published_at_label", "event_window_start", "event_window_end") if event.get(k) is not None}


# Four freshness states of a report / incident (Captain's rule). Unverified times never ESTABLISH currency, yet a potentially severe
# emerging incident must still be surfaced for urgent verification; known-stale reports never surface as urgent.
FRESH_VERIFIED, FRESH_CLAIMED, FRESH_UNKNOWN, FRESH_STALE = "VERIFIED", "CLAIMED", "UNKNOWN", "KNOWN STALE"
FRESHNESS_STATES = (FRESH_VERIFIED, FRESH_CLAIMED, FRESH_UNKNOWN, FRESH_STALE)
URGENT_MAX_AGE_HOURS = 24      # 'urgent' is about what is happening now: an incident whose newest report is older than this is KNOWN STALE


def report_freshness(m: Candidate, now: datetime | None) -> str:
    """One report's freshness. Its best-known time (``published``: the stated time, else collection, which can only be LATER than the
    true publication) older than URGENT_MAX_AGE_HOURS is KNOWN STALE whatever its provenance. Within the window: VERIFIED (trusted
    publication time), CLAIMED (a parseable time whose provenance is claimed only) or UNKNOWN (no publication time, timed by collection)."""
    # A DAY-precision date spans 24h, so it is stale only once the whole day is older than the window.
    limit = URGENT_MAX_AGE_HOURS + (24 if m.day_precision else 0)
    if now is not None and m.published and now - m.published > timedelta(hours=limit):
        return FRESH_STALE
    return FRESH_VERIFIED if m.time_verified else FRESH_CLAIMED if m.time_claimed else FRESH_UNKNOWN


def incident_freshness(members: list[Candidate], now: datetime | None) -> str:
    """The best freshness among an incident's reports; KNOWN STALE only when every report is stale (its newest report is older than the
    window). Never 'confirmed current': only VERIFIED rests on a trusted publication time, and even that is a freshness label, not
    a statement of service state (restoration status has its own live-evidence rule)."""
    states = {report_freshness(m, now) for m in members if m.published}
    for s in (FRESH_VERIFIED, FRESH_CLAIMED, FRESH_UNKNOWN):
        if s in states:
            return s
    return FRESH_STALE if states else FRESH_UNKNOWN


# A hazard warning is often stated only in the report's first summary sentence ("The weather bureau is warning of severe storms west of
# Charleville") under a headline with no hazard term ("Storms to hit south-western Qld as heatwave lingers"). Everything else is still
# read from the headline only; this narrow rule reads the summary's FIRST sentence for the hazard class alone, and only when that sentence
# also says the hazard is being warned about or has struck, so a business story that merely mentions an earthquake is not a hazard report.
_SUMMARY_HAZARD_EVENT_RX = re.compile(r"\b(?:warn(?:s|ed|ing|ings)?|alerts?|struck|strikes?|rattled|shaken|magnitude|damag\w+)\b", re.IGNORECASE)


def _summary_first_sentence(event: dict) -> str:
    summary = re.sub(r"<[^>]+>|&\w+;", " ", event.get("summary") or "").strip()
    return re.split(r"(?<=[.!?])\s+", summary, maxsplit=1)[0] if summary else ""


def _summary_hazard(event: dict) -> bool:
    sentence = _summary_first_sentence(event)
    return bool(sentence and _TYPE_RX["hazard"].search(sentence) and _SUMMARY_HAZARD_EVENT_RX.search(sentence))


# "blackout" is also a restriction idiom (a central-bank or trading "blackout period", a media or news blackout). It names no power or
# service failure, so it must not make a headline an outage candidate or link it to a real blackout (24 Nov preview: "Top Fed official
# probed over whether she breached 'blackout period'" was grouped with five reports of the Eyre Peninsula power blackout and shown
# as an ACTIVE alert-level incident).
_NONOUTAGE_BLACKOUT = re.compile(r"\b(?:(?:trading|reporting|quiet|media|news|information|press|earnings|election)\s+blackouts?|blackouts?\s+(?:periods?|dates?|windows?|restrictions?|rules?))\b", re.IGNORECASE)


def _neutralise_blackout_idioms(text: str) -> str:
    return _NONOUTAGE_BLACKOUT.sub(" restriction ", text or "")


# A publisher's own feed is a primary source for its own service or jurisdiction only (principal, 30 Nov 2026). Exact registry names; anything
# else the same feed says keeps the ordinary name-based kind.
_OWN_SERVICE = {                       # status feed -> the names of its own company and products
    "cloudflare status": "cloudflare workers pages r2 warp zero trust magic", "google cloud status": "google cloud compute engine bigquery gke",
    "supabase status": "supabase auth storage realtime database edge functions", "twilio status": "twilio sendgrid",
    "vercel status": "vercel edge functions", "tpg telecom service status": "tpg telecom message messaging sms mms inbox outbound sending contacts emails ui", "github status": "github actions copilot pages codespaces code pull requests webhooks git lfs completions checks",
    "akamai status": "akamai edge control center application load balancer", "zoom status": "zoom phone meetings", "canva status": "canva", "notion status": "notion",
    "digitalocean status": "digitalocean droplets spaces app cloud panel managed kubernetes storage", "ato online services for agents status": "ato online services for agents sbr",
    "ato practitioner lodgment service status": "ato practitioner lodgment service sbr", "ato online services for business status": "ato online services for business sbr",
}
# A headline is about the publisher's own service only when every word, in any case, is its own name, a place, a site code or an ordinary
# status word. Anything else may name another party, so it is not promoted: a missed promotion leaves the item as it was before.
_STATUS_WORDS = frozenset("""a access affected affecting an and api are as at available availability be been being by cdn connection
 connectivity console customer customers dashboard data database degradation degraded delay delayed delays delivery disruption dns down
 elevated email error errors failure failures for from global has have impact impacted in incident increased intermittent internet investigating
 is issue issues latency loading login logins major minor mobile monitoring network of on online outage partial performance platform portal
 region regional requests resolved response service services sign slow some system systems the timeouts to traffic unable unavailable
 unresponsive update users voice web website with identified australia australian sydney melbourne brisbane perth adelaide canberra hobart
 darwin new south wales victoria queensland western northern territory tasmania zealand auckland asia pacific apac oceania east west north
 southeast central maintenance infrastructure reporting upgrade support advisory security singapore japan indonesia au
 we our currently experiencing may multiple widespread across impact including products all more than after during when this that sending receiving logging accessing""".split())  # noqa: SIM905
_SITE_CODE_RX = re.compile(r"[A-Z]{3}\d{1,2}")      # data-centre codes such as SYD1
_OTHER_PARTY_RX = re.compile(r"third.?part|upstream|\b(?:partners?|carriers?|operators?|providers?|vendors?|suppliers?)\b", re.IGNORECASE)


def _own_service(source: str, title: str, own: str) -> bool:
    text = title[len(source) + 1:] if title.casefold().startswith(f"{source.casefold()}:") else title
    if _OTHER_PARTY_RX.search(text):
        return False
    names = set(own.split())
    return all(word.casefold() in names or word.casefold() in _STATUS_WORDS or _SITE_CODE_RX.fullmatch(word)
               for word in re.findall(r"[^\W\d_][\w'-]*", text))


def _payment_kind(source: str, title: str) -> str:
    """First-party for the provider's own service. A report naming anyone else is the provider's credible account, not an official
    statement about them."""
    return we.PRIMARY if _own_service(source.strip(), title, PAYMENT_FEEDS[source.strip().casefold()]) else we.SPECIALIST


_SERVICE_TYPES = ("cyber_incident", "outage", "service_disruption", "other")
_TRANSIT_SOURCE = "translink seq service alerts"                 # the operator's alerts about its own network
_REGISTER_SOURCE = "federal register of legislation"       # Australia's register of its own law
# An Australian earthquake from the national agency is first-party only from this magnitude: below it, it stays as before.
_QUAKE_SOURCE, _QUAKE_MIN_MAGNITUDE = "geoscience australia earthquakes", 4.5
_MAGNITUDE_RX = re.compile(r"\b(?:M|magnitude )\s?(\d(?:\.\d+)?)\b", re.IGNORECASE)


# Microsoft is first-party only where the flaw's own title names a Microsoft product; its list also carries other projects' flaws.
_MSRC_SOURCE = "microsoft exploited vulnerabilities"
_MSRC_OWN_RX = re.compile(r"^Microsoft reports an exploited vulnerability: (?:Microsoft|Windows|Azure)\b(?!.*\bchromium\b)", re.IGNORECASE)


def _source_kind(source: str, title: str, types: tuple[str, ...], geography: str) -> str:
    name = source.strip().casefold()
    if name == _MSRC_SOURCE and "vulnerability" in types and _MSRC_OWN_RX.search(title):
        return we.PRIMARY
    primary_type = next((t for t in ("cyber_incident", "outage", "supply_shortfall", "water_quality", "service_disruption", "hazard",
                                     "physical", "vulnerability") if t in types), "other")
    if name == _REGISTER_SOURCE or (name == _TRANSIT_SOURCE and primary_type in _SERVICE_TYPES):
        return we.PRIMARY
    if name in _OWN_SERVICE and primary_type in _SERVICE_TYPES and _own_service(source.strip(), title, _OWN_SERVICE[name]):
        return we.PRIMARY
    if name == _QUAKE_SOURCE and geography == "AU" and (m := _MAGNITUDE_RX.search(title)) and float(m.group(1)) >= _QUAKE_MIN_MAGNITUDE:
        return we.PRIMARY
    return we.source_kind(source)


# Payment providers' status feeds (principal, 30 Nov 2026: their material disruptions must be able to reach the brief). Status pages
# do not use news wording, so a disruption is recognised from the provider's own wording. Routine maintenance and disruption confined
# to a foreign method or currency stay as before.
_PAYMENT_WORDS = ("payment payments card cards transaction transactions transfer transfers payout payouts apple google pay checkout "
                  "terminal terminals claim claims claiming decline declines declined declining code increase fail fails failing failed processing aud")
PAYMENT_FEEDS = {f"{n} status": f"{n} {_PAYMENT_WORDS}" for n in ("airwallex", "tyro", "wise", "azupay", "zai")}
AU_PAYMENT_FEEDS = frozenset({"tyro status", "azupay status", "zai status"})      # Australian providers
_PAY_FAULT_RX = re.compile(r"\b(?:errors?|delay(?:s|ed)?|degrad\w*|outage|disrupt\w*|unavailab\w*|unable|fail\w*|declin\w*|issues?|"
                           r"incident|down|impact\w*|timeouts?|latency|connectivity)\b", re.IGNORECASE)
_PAY_OBJECT_RX = re.compile(r"\b(?:payments?|transactions?|transfers?|payouts?|cards?|npp|payid|payto|bpay|eftpos|osko|claim\w*|"
                            r"settlements?|apple pay|google pay|checkout|terminals?|service|platform|api|widespread)\b", re.IGNORECASE)
# planned work, and faults that are not in the live payment service
_PAY_PLANNED_RX = re.compile(r"\b(?:maintenance|scheduled|planned|upcoming|upgrade|sandbox|prelive|service desk|simulation|dashboard)\b", re.IGNORECASE)
_PAY_AU_RX = re.compile(r"\b(?:australia\w*|aud|npp|payid|payto|bpay|eftpos|osko|westpac|anz|nab|commbank|commonwealth bank)\b",
                        re.IGNORECASE)
_PAY_FOREIGN_RX = re.compile(
    r"\b(?:pix|fpx|gcash|payme|duitnow|jkopay|paynow|promptpay|upi|sepa|ach|interac|faster payments|korea\w*|brazil\w*|india\w*|"
    r"euro\w*|united states|united kingdom|canad\w*|china|chinese|hong kong|singapore|malaysia\w*|indonesia\w*|philippine\w*|"
    r"thai\w*|vietnam\w*|japan\w*|mexic\w*|colombia\w*|new zealand|"
    r"eur|gbp|usd|cad|nzd|inr|php|idr|myr|thb|vnd|jpy|cny|hkd|sgd|brl|mxn|cop|krw|zar|aed|chf)\b", re.IGNORECASE)


# a fault that happened after planned work is not the planned work
_PAY_AFTER_WORK_RX = re.compile(r"\b(?:after|following|since|post)[- ](?:[\w']+ ){0,3}?(?:maintenance|upgrade)\b(?: (?:work|window|completed))*",
                                re.IGNORECASE)
# wording that states the fault in the negative, then wording that denies one
_PAY_NEGATIVE_FAULT_RX = re.compile(r"\b(?:not|unable to|cannot|can't) (?:be(?:ing)? )?(?:process\w*|work\w*|complet\w*|go(?:ing)? through|"
                                    r"receiv\w*|sent|send\w*)\b", re.IGNORECASE)
_PAY_DENIED_RX = re.compile(r"\b(?:no|not|never|none|without|unaffected|ruled out|averted|false alarm|denie[sd])\b|n't\b", re.IGNORECASE)
_PAY_CLAUSE_RX = re.compile(r"[,;:()|]|\s[-\u2013\u2014]\s|\bbut\b", re.IGNORECASE)


def payment_planned_work(title: str) -> bool:
    return bool(_PAY_PLANNED_RX.search(_PAY_AFTER_WORK_RX.sub(" ", title)))


def _payment_denied(title: str) -> bool:
    """A denial anywhere leaves no fault to report."""
    return any(_PAY_DENIED_RX.search(_PAY_NEGATIVE_FAULT_RX.sub(" failing ", c)) for c in _PAY_CLAUSE_RX.split(title))


def _payment_disruption(source: str, title: str) -> bool:
    if source.strip().casefold() not in PAYMENT_FEEDS or payment_planned_work(title) or _payment_denied(title):
        return False
    if _PAY_FOREIGN_RX.search(title) and not _PAY_AU_RX.search(title):
        return False
    return bool((_PAY_FAULT_RX.search(title) or _PAY_NEGATIVE_FAULT_RX.search(title)) and _PAY_OBJECT_RX.search(title))


# A publisher's own status feed saying its service is degraded, or that several of its products are affected, states a disruption
# even without news wording. One component or one region stays as before.
_BROAD_STATUS_RX = re.compile(r"\bservice degradation\b|\bacross multiple\b|\bmultiple (?:[\w.]+ ){0,2}(?:products|services)\b", re.IGNORECASE)


# naming several products is scope, not a fault: the headline must also state one, and not deny it
_STATUS_FAULT_RX = re.compile(r"\b(?:degradation|degraded|impact(?:ed|ing)?|errors?|disrupt\w*|outages?|issues?|unavailab\w*|fail\w*|delay\w*|"
                              r"incident|latency|timeouts?)\b", re.IGNORECASE)


def _broad_status(source: str, title: str) -> bool:
    return (source.strip().casefold() in _OWN_SERVICE and bool(_BROAD_STATUS_RX.search(title) and _STATUS_FAULT_RX.search(title))
            and not payment_planned_work(title) and not _payment_denied(title)
            and not re.search(r"\bresolved\b|\brestored\b", title, re.IGNORECASE))


def detect_candidate(event: dict) -> Candidate:
    title = event.get("title") or ""
    text = _neutralise_blackout_idioms(title)        # headline only: this is what every measurement was made on; summaries add unmeasured noise
    types = tuple(k for k, rx in _TYPE_RX.items() if rx.search(text))
    summary_hazard_warning = False
    if "hazard" not in types and _summary_hazard(event):
        types = types + ("hazard",)
        summary_hazard_warning = True       # the headline states no consequence: a hazard read from the summary is a warning-class notice, never a stated outage
    sectors = tuple(k for k, rx in _SECTOR_RX.items() if rx.search(text))
    geography = event.get("geography") or ""
    payment = _payment_disruption(event.get("source") or "", title)
    if payment:
        # a stated fault is a disruption, an outage only when the provider says so
        # delays or errors, however widespread, are not an outage
        types = tuple(t for t in types if t != "outage") + (("outage",) if re.search(r"\boutages?\b|\bwidespread unavailab", title, re.IGNORECASE)
                                                             else ("service_disruption",))
        sectors = tuple(dict.fromkeys((*sectors, "finance")))
        if (event.get("source") or "").strip().casefold() in AU_PAYMENT_FEEDS:
            geography = "AU"
    if not {"outage", "service_disruption", "cyber_incident"} & set(types) and _broad_status(event.get("source") or "", title):
        types = (*types, "service_disruption")
    scale = bool(_SCALE_RX.search(text))
    actual = bool(_ACTUAL_RX.search(text))
    potential = bool(_POTENTIAL_RX.search(text))
    # A multi-topic roundup headline ("A, B, C") reports no single incident, so it can never carry one.
    roundup = len([seg for seg in re.split(r",(?!\d{3})", title) if len(seg.split()) >= 2 and seg.strip()[:1].isupper()]) >= 3   # topics, not a list "…, taking out banks, airlines"
    commentary = (bool(_COMM_RX.search(text)) or we.is_commentary(title) or roundup
                  or we.source_kind(event.get("source") or "") == we.CONTENT
                  or (bool(_POLITICS_RX.search(text)) and not _SAFETY_RX.search(text) and not _COMPROMISE_RX.search(text)))       # magazines/newsletters comment, they do not report
    essential = any(s in ESSENTIAL for s in sectors)
    # Recall-oriented: any disruption/cyber/vulnerability type plus a sector OR a scale cue. A bare cyber mention with no
    # sector and no scale is NOT a candidate (otherwise every security-vendor press release would be).
    compromise = bool(_COMPROMISE_RX.search(text))      # a stated compromise needs no sector to be worth verifying
    conseq = bool(_CONSEQ_RX.search(text))
    exposure = bool(_EXPOSE_RX.search(text))
    safety = bool(_SAFETY_RX.search(text))
    cascading = bool(_CASCADE_RX.search(text))
    minor = bool(_MINOR_RX.search(text))
    cm = _CUSTOMERS_RX.search(text)
    customers = int(cm.group(1).replace(",", "")) if cm else None
    ongoing = _ongoing_cue(text) or (not _affirmative_restored(text) and not _RETRO_RX.search(text))
    conflict = bool(_CONFLICT_RX.search(text))
    hedged = bool(_HEDGE_RX.search(text) or _ANON_RX.search(text))
    if _ROUTINE_RX.search(text):
        minor = True        # a routine cause (weather) is not a severe disruption on its own
    forward = bool(_FORECAST_RX.search(text))
    hazardous = any(t in types for t in ("hazard", "supply_shortfall", "water_quality", "service_disruption"))
    cancelled = bool(_CANCEL_RX.search(_strip_live_restore(text)))
    is_cand = (bool(types or exposure or (conseq and essential)) and (bool(sectors) or scale or compromise or conseq or exposure or safety
                                           or ("vulnerability" in types and we.exploited(text)))) or hazardous
    consequence = ("essential_service" if essential else "broad_user_impact" if sectors
                   else "unknown" if (types and scale) else "none")
    tier = min((SECTOR_TIER[x] for x in sectors if x in SECTOR_TIER), default=None)
    retro = bool(_RETRO_RX.search(_strip_live_restore(text))) and not _ongoing_cue(text)
    if commentary or not is_cand:
        status = "potential" if (commentary and is_cand) else "none"
    elif cancelled:
        status = "retrospective"                       # a cancelled / resolved notice is no longer live
    elif retro or _historic_at(title, _report_time(event)):
        status = "retrospective"                       # about a past event (named older date): not a stated live disruption, so never an escalation on its own
    elif hazardous and forward and not any(t in types for t in ("water_quality", "service_disruption")):
        status = "forecast"                            # a forecast is not a stated outage
    elif "hazard" in types and (bool(_WARN_RX.search(text)) or summary_hazard_warning):
        status = "warning"                             # an emergency warning is not a stated consequence
    elif conseq or exposure or safety or hazardous:
        status = "unconfirmed" if hedged else "stated"       # "likely accessed" is a report, not a statement of fact
    else:
        status = "unconfirmed"
    if payment:
        # news-wording cues do not apply to a status headline: it is a current fault unless the provider says it is over
        status = "retrospective" if re.search(r"\bresolved\b|\brestored\b|post.?mortem|root cause", title, re.IGNORECASE) else "stated"
    src = event.get("source") or ""
    return Candidate(
        event_id=str(event.get("id")), title=title, source=src, published=_report_time(event), url=event.get("url") or "", origin=event.get("origin") or "",
        time_verified=_time_verified(event) and _time_trusted(event), time_claimed=_time_verified(event) and not _time_trusted(event),
        day_precision=event.get("published_at_precision") == "day" and event.get("published_at_confidence") in ("verified", "claimed")
        and _time_verified(event),
        provenance=_event_provenance(event),
        geography=geography, types=types, sectors=sectors, orgs=_orgs(title), scale=scale, compromise=compromise,
        actual=actual, potential=potential, commentary=commentary, is_candidate=is_cand, consequence=consequence,
        tier=tier, status=status, exposure=exposure, safety=safety, cascading=cascading, minor=minor, customers=customers, ongoing=ongoing, conflict=conflict, hedged=hedged,
        family=we.publisher_family(src, title), kind=_payment_kind(src, title) if payment else _source_kind(src, title, types, geography), legacy=event.get("legacy") or {},
        summary=str(event.get("summary") or "")[:1500])


# ── Stage 2: incident correlation ──────────────────────────────────────────────────────────────────────────
_WINDOW = {"outage": timedelta(hours=72), "cyber_incident": timedelta(days=7), "vulnerability": timedelta(days=3),
           "other": timedelta(hours=48)}


def _content_stems(title: str) -> frozenset:
    return frozenset(we._stem(w) for w in _WORDS.findall(core_title(title).lower()) if w not in _STOP and len(w) > 2)


@dataclass
class Group:
    incident_id: str
    members: list[Candidate]
    pairs: list[tuple[str, str, float, str]]      # (id_a, id_b, confidence, reason) — why members were joined
    grouping_confidence: float
    independent_publishers: int
    syndicated_ids: list[str]
    commentary_ids: list[str]
    publishers: int = 0     # distinct publishers reporting: attention and priority only, never evidence status or confidence


# #669: the class two reports share decides their comparison window and whether they can be one incident. Outages and cyber
# incidents come first (unchanged); the other prose-correlated classes (hazards, supply shortfalls, water quality, service
# disruptions) are now correlated on their OWN class instead of being lumped under "vulnerability" and rejected.
_CLASS_PRIORITY = ("outage", "cyber_incident", "hazard", "supply_shortfall", "water_quality", "service_disruption")


def _shared_class(a: Candidate, b: Candidate) -> str | None:
    shared = set(a.types) & set(b.types)
    if not shared:
        return None
    for cls in _CLASS_PRIORITY:
        if cls in shared:
            return cls
    return "vulnerability" if "vulnerability" in shared else min(shared)


def _comparable(a: Candidate, b: Candidate) -> bool:
    """True when two reports fall inside the time window of their shared event class (a pair outside it is simply not comparable)."""
    cls = _shared_class(a, b)
    if cls is None or not (a.published and b.published):
        return True
    return abs(a.published - b.published) <= _WINDOW.get(cls, _WINDOW["other"])


def _idf(cands: list[Candidate]) -> dict[str, float]:
    """Rarity score per stem. A stem is rare when it appears in at most max(2, 5% of the pool) headlines, so a pair of reports is
    judged the same way whether the pool holds 5 events or 5,000 (a log-IDF cut-off would call everything common in a small pool)."""
    df = Counter()
    for c in cands:
        df.update(_content_stems(c.title))
    n = len(cands)
    limit = max(2, int(0.05 * n)) if n >= 200 else max(2, int(0.4 * n))      # small pools: a term in under 40% of headlines still carries information
    return {s: (3.0 if d <= limit else 0.0) for s, d in df.items()}


def _link(a: Candidate, b: Candidate, idf: dict[str, float]) -> tuple[float, str] | None:
    """Confidence (0-1) that two candidates report ONE incident, with the reason; None if they do not."""
    if not (a.is_candidate and b.is_candidate):
        return None
    cls = _shared_class(a, b)
    if cls is None:
        return None
    if a.published and b.published and abs(a.published - b.published) > _WINDOW.get(cls, _WINDOW["other"]):
        return None
    if cls == "vulnerability":
        return None            # advisories are grouped by CVE/product, never by prose similarity
    shared_orgs = (a.orgs & b.orgs) - {"australia", "microsoft"} | ((a.orgs & b.orgs) & {"microsoft"})
    shared_sectors = set(a.sectors) & set(b.sectors)
    shared = _content_stems(a.title) & _content_stems(b.title)
    rare = sum(1 for s in shared if idf.get(s, 0) >= 2.0)
    score, reasons = 0.0, []
    if shared_orgs:
        score += 0.5
        reasons.append("named entity " + "/".join(sorted(shared_orgs)))
    if shared_sectors & ESSENTIAL or shared_sectors:
        score += 0.2
        reasons.append("sector " + "/".join(sorted(shared_sectors)))
    if rare:
        score += min(0.3, 0.15 * rare)
        reasons.append(f"{rare} rare shared term(s)")
    if a.geography and b.geography and a.geography != b.geography and {a.geography, b.geography} != {"GLOBAL", "AU"} \
            and "GLOBAL" not in (a.geography, b.geography):
        score -= 0.2
    # distinct-incident guard: same organisation but disjoint specific services/locations -> separate incidents
    if shared_orgs and _service_conflict(a, b):
        return None
    # #669: hazards, supply shortfalls, water quality and service disruptions are place-specific. Two reports that each name a
    # place, and name DIFFERENT places, are different incidents however alike their headlines (a Sydney and a Melbourne boil
    # water notice). Outage and cyber links keep their existing guards.
    if cls in _PLACE_SPECIFIC_CLASSES and _location_conflict(a, b):
        return None
    if score >= 0.6 or (score >= 0.5 and (shared_orgs or rare >= 2)):
        return round(min(1.0, score), 2), "; ".join(reasons) + f"; class {cls}"
    return None


_PLACE_SPECIFIC_CLASSES = ("hazard", "supply_shortfall", "water_quality", "service_disruption")
_PLACES = ("sydney", "melbourne", "brisbane", "perth", "adelaide", "canberra", "hobart", "darwin", "newcastle", "wollongong", "illawarra",
           "gold coast", "sunshine coast", "geelong", "cairns", "townsville", "launceston", "alice springs", "kimberley", "pilbara",
           "eyre peninsula", "nsw", "new south wales", "victoria", "victorian", "queensland", "tasmania", "tasmanian", "south australia",
           "western australia", "northern territory", "act")
_PLACE_RX = re.compile(r"\b(" + "|".join(re.escape(p) for p in sorted(_PLACES, key=len, reverse=True)) + r")\b", re.IGNORECASE)
_PLACE_ALIAS = {"victorian": "victoria", "tasmanian": "tasmania", "new south wales": "nsw"}


# State abbreviations as headlines write them ("SA Health ...", "Vic Police ..."). Case-sensitive on purpose: "sa"/"vic" as ordinary
# words are not places. Before 2026-11-25 a South Australian story ("SA Health denies using blackout as smokescreen") named no place
# the guards could see, so it was attached to a Canberra outage and gave it South Australian sectors.
_PLACE_ABBREV_RX = re.compile(r"\b(SA|Qld|QLD|Vic|VIC|Tas|TAS)\b")
_PLACE_ABBREV = {"SA": "south australia", "Qld": "queensland", "QLD": "queensland", "Vic": "victoria", "VIC": "victoria", "Tas": "tasmania", "TAS": "tasmania"}


def _places(title: str) -> frozenset:
    named = {_PLACE_ALIAS.get(m.lower(), m.lower()) for m in _PLACE_RX.findall(title)}
    named |= {_PLACE_ABBREV[m] for m in _PLACE_ABBREV_RX.findall(title)}
    return frozenset(named)


def _location_conflict(a: Candidate, b: Candidate) -> bool:
    """True when both reports name places and share none of them."""
    pa, pb = _places(a.title), _places(b.title)
    return bool(pa and pb and not (pa & pb))


_SERVICE_RX = re.compile(r"\b(outlook|teams|azure|aws|gmail|sharepoint|onedrive|exchange|office|xbox|github|"
                         r"mobile|broadband|nbn|triple zero|payments?|app|website|portal)\b", re.IGNORECASE)


def _service_conflict(a: Candidate, b: Candidate) -> bool:
    sa = {m.lower() for m in _SERVICE_RX.findall(a.title)}
    sb = {m.lower() for m in _SERVICE_RX.findall(b.title)}
    return bool(sa and sb and not (sa & sb))


def _independent_publishers(original: list[Candidate]) -> set[str]:
    """Publishers counted as separate origins. Wording cannot show independence (two outlets can quote one witness or one document), so a
    second origin counts only where origins were established outside the text (evidence development or a reviewer). Otherwise the
    reports count once; all of them stay listed as evidence."""
    solid = [m for m in original if m.kind != we.AGGREGATOR]
    by_origin: dict[str, str] = {}
    for m in solid:
        if m.origin:
            by_origin.setdefault(m.origin, m.family)
    if len(by_origin) >= 2 and len(set(by_origin.values())) >= 2:
        return set(by_origin.values())
    return {m.family for m in solid[:1]}


def reporting_publishers(original: list[Candidate]) -> int:
    """How many publishers are reporting it. A signal of attention, not of independent evidence."""
    return len({m.family for m in original if m.kind != we.AGGREGATOR})


def correlate(cands: list[Candidate]) -> list[Group]:
    """Agglomerate by descending link confidence with average linkage: two clusters merge only if at least half of the
    cross pairs of non-commentary members are linked and every member is tied to the other cluster, so one chance
    pairing cannot chain unrelated incidents together. Commentary
    attaches to a cluster through any single link and never bridges two clusters."""
    idf = _idf(cands)
    pairs: dict[tuple[int, int], tuple[float, str]] = {}
    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            link = _link(cands[i], cands[j], idf)
            if link:
                pairs[(i, j)] = link

    def linked(i, j):
        return (min(i, j), max(i, j)) in pairs
    clusters: list[list[int]] = [[i] for i in range(len(cands))]
    where = {i: i for i in range(len(cands))}
    for (i, j), _ in sorted(pairs.items(), key=lambda kv: -kv[1][0]):
        a, b = where[i], where[j]
        if a == b:
            continue
        ca, cb = clusters[a], clusters[b]
        if cands[i].commentary and cands[j].commentary:
            continue                                   # commentary never bridges to other commentary
        core_a = [m for m in ca if not cands[m].commentary]
        core_b = [m for m in cb if not cands[m].commentary]
        if core_a and core_b:
            # Only pairs that fall inside the class time window are comparable: a week-long incident has early and late reports that were
            # never within 72 h of each other, which must not count as "not linked".
            cross = [(x, y) for x in core_a for y in core_b if _comparable(cands[x], cands[y])] or [(x, y) for x in core_a for y in core_b]
            coverage = sum(linked(x, y) for x, y in cross) / len(cross)
            # every member must be tied to the other cluster unless it has no comparable partner there (early and late reports of a long incident)
            every_member_tied = all(any(linked(x, y) for y in core_b) for x in core_a if any(_comparable(cands[x], cands[y]) for y in core_b)) and \
                all(any(linked(x, y) for x in core_a) for y in core_b if any(_comparable(cands[x], cands[y]) for x in core_a))
            if coverage < 0.5 or not every_member_tied:
                continue                               # average linkage: stops one chance pair chaining incidents
        if (not core_a and len(ca) > 1) or (not core_b and len(cb) > 1):
            continue                                   # a commentary-only cluster does not absorb others
        clusters[a] = ca + cb
        clusters[b] = []
        for m in cb:
            where[m] = a
    # Follow-up pass: a lone commentary/retrospective report ("blackout prompts questions over the network upgrade", "to be investigated
    # post-blackout") carries no entity or term that links it to the incident. Attach it, at LOW grouping confidence, only when exactly one
    # active incident of the same sector and event class lies within 96 h. It can never carry an escalation (commentary/retrospective).
    followups: dict[int, tuple[int, str]] = {}
    for k in list(range(len(clusters))):
        v = clusters[k]
        if len(v) != 1:
            continue
        f = cands[v[0]]
        if not (f.is_candidate and (f.commentary or f.status == "retrospective") and f.published and f.sectors):
            continue
        targets = [kk for kk, vv in enumerate(clusters) if kk != k and vv and any(
            (not cands[m].commentary) and cands[m].status == "stated" and cands[m].published
            and set(cands[m].sectors) & set(f.sectors) and set(cands[m].types) & set(f.types)
            and not _location_conflict(f, cands[m])        # a story about one place never follows an incident in another
            and abs(f.published - cands[m].published) <= timedelta(hours=96) for m in vv)]
        if len(targets) == 1:
            followups[v[0]] = (targets[0], "probable follow-up: same sector and event class, only one active incident within 96 h")
            clusters[targets[0]] = clusters[targets[0]] + v
            clusters[k] = []
    buckets = {k: v for k, v in enumerate(clusters) if v}
    groups: list[Group] = []
    for n, idxs in enumerate(sorted(buckets.values(), key=lambda v: v[0])):
        members = [cands[i] for i in idxs]
        plist = [(cands[i].event_id, cands[j].event_id, *pairs[(i, j)]) for (i, j) in pairs if i in idxs and j in idxs]
        plist += [(cands[i].event_id, cands[idxs[0]].event_id, 0.4, followups[i][1]) for i in idxs if i in followups]
        conf = round(min((p[2] for p in plist), default=1.0), 2)
        gid = "inc-" + "-".join(sorted(m.event_id for m in members))[:40]
        synd, seen = [], {}
        for m in members:
            key = _content_stems(m.title)
            for ks in seen.values():
                if ks and len(key & ks) / max(1, len(key | ks)) >= 0.8:
                    synd.append(m.event_id)
                    break
            seen[m.event_id] = key
            if len(members) > 1 and _SYNDICATION_SUFFIX.search(m.title):
                synd.append(m.event_id)         # a wire suffix marks a copy only when the group holds other reports of it
        original = [m for m in members if not m.commentary and m.event_id not in synd]
        fams = _independent_publishers(original)
        groups.append(Group(gid, members, plist, conf, len(fams), sorted(set(synd)),
                            [m.event_id for m in members if m.commentary], publishers=reporting_publishers(original)))
    return groups


# ── Stage 3 + 4: operational materiality, evidence confidence, urgency, decision ─────────────────────────────
@dataclass
class Decision:
    """Six separate axes: sector relevance (tier), event type, impact status, operational materiality,
    evidence confidence and action urgency; the priority is derived from them by the rules in decide()."""
    group: Group
    headline: Candidate
    sector_tier: int | None   # 1 critical services | 2 systemic dependencies/supply chains | 3 context-dependent | None
    event_type: str
    impact_status: str        # what the headline states: stated | unconfirmed | retrospective | potential | warning | forecast | none
    materiality: str          # high | medium | low (operational, not sector)
    evidence_confidence: float
    urgency: str              # immediate | soon | routine
    priority: str             # ESCALATE | VERIFY | WATCH | REFERENCE
    provisional: bool
    reasons: list[str]
    evidence_status: str = "unverified"       # officially_confirmed | corroborated | reported | unverified (source-level, see evidence_status())
    evidence_basis: list[str] = field(default_factory=list)   # the sources that support that status
    method_version: str = METHOD_VERSION


_STATUS_ORDER = {"stated": 6, "warning": 5, "forecast": 4, "unconfirmed": 3, "retrospective": 2, "potential": 1, "none": 0}


def _materiality(c: Candidate) -> str:
    """Operational materiality from the STATED consequence (rubric 2.1): severe disruption, major safety consequence tied to a critical service,
    essential-service interruption or cascading impact. A tier never sets materiality by itself; armed-conflict reporting and routine causes never
    reach high; a forecast or warning is a different status, not a stated outage."""
    if not c.is_candidate or c.status in ("none", "potential", "warning", "forecast"):
        return "low"
    tier = c.tier or None
    if c.status == "stated":
        if c.cascading and not c.conflict:
            return "high"
        if c.safety:
            return "high" if (tier and not c.conflict) else "medium"      # needs a dependency link; geography alone is not enough
        if c.conflict:
            return "medium"
        if (c.ongoing and c.customers and c.customers >= ONGOING_NETWORK_OUTAGE_CUSTOMERS
                and "outage" in c.types and set(c.sectors) & _NETWORK_SECTORS):
            return "high"                      # significant active network outage; proportionality, not a universal threshold
        if c.minor:
            return "medium"                    # brief / partial / routine-cause disruption is not severe on its own
        if any(t in c.types for t in ("hazard", "supply_shortfall", "water_quality", "service_disruption")) and not ({"outage"} & set(c.types)):
            return "high" if ("do not drink" in c.title.lower() or "boil" in c.title.lower()) else "medium"
        if (tier == 1) or (tier == 2 and c.scale) or (c.scale and c.exposure):
            return "high"
        return "medium"
    if c.status == "retrospective":
        return "medium" if tier == 1 else "low"
    return "medium" if tier == 1 else "low"       # unconfirmed: a Tier 1 candidate is worth a look, others are not


def evidence_status(group: Group) -> tuple[str, list[str]]:
    """Source-level evidence status, independent of what the headline says about impact.
    officially_confirmed: a primary/official source (regulator, operator, advisory body) is among the original reports.
    corroborated: at least two INDEPENDENT publishers (syndicated copies excluded) including a non-aggregator.
    reported: one non-aggregator original report. unverified: aggregator-only, hedged or anonymously sourced, or no original report."""
    originals = [m for m in group.members if not m.commentary and m.event_id not in group.syndicated_ids]
    basis = [f"{m.source or m.family} ({m.kind})" for m in originals]
    if any((m.kind == we.PRIMARY or m.source.strip().casefold() in NZ_HAZARD_SOURCES) and not m.hedged for m in originals):
        return "officially_confirmed", basis
    solid = [m for m in originals if m.kind != we.AGGREGATOR and not m.hedged]
    if not solid:
        return "unverified", basis
    # #669: corroboration needs two independent publishers among the SOLID reports. group.independent_publishers also
    # counts hedged / anonymously sourced publishers, so a "reportedly ..." second report must not lift the status.
    solid_publishers = {m.family for m in solid}
    return ("corroborated" if len(solid_publishers) >= 2 and group.independent_publishers >= 2 else "reported"), basis


# #669: an incident enters the AUSTRALIAN operational brief only with demonstrated Australian relevance or dependency.
# OPERATIONAL relevance: the collected geography is Australian, or a report (title or summary) names Australia, an Australian
# state/city or an Australian organisation; or the incident is an outage or compromise of a global platform that Australian
# services run on (cloud, payments, telecommunications, critical software, supply-chain chokepoints). A provider's own status
# page counts: 'Supabase Status' reporting a Supabase disruption is a dependency report. Advisories (vulnerabilities) are
# exempt: they are judged by exposure, not geography. A publisher's nationality is NOT operational relevance (see below).
_AU_MARKER_RX = _rx((r"australia\w*", r"aussie\w*", r"nsw", r"new south wales", r"queensland\w*", r"tasmania\w*", r"victorian",
                     r"canberra", r"asx", r"nbn", r"apra", r"acsc", r"aemo", r"northern territory", r"nt government",
                     r"ausgrid", r"electranet", r"endeavour energy", r"ergon", r"energex", r"essential energy", r"ausnet", r"powercor",
                     r"jemena", r"western power", r"sa power networks", r"tasnetworks", r"evoenergy",
                     r"telstra", r"optus", r"tpg", r"qantas", r"jetstar", r"virgin australia", r"westpac",
                     r"anz", r"national australia bank", r"commonwealth bank", r"coles", r"woolworths", r"medibank", r"services australia",
                     r"centrelink", r"agl", r"origin energy", r"suncorp", r"bhp", r"woodside", r"transurban"))
# Place names that also exist outside Australia: they count only when NOT followed by a non-Australian region ('Sydney, Nova Scotia',
# 'Perth Amboy', 'Newcastle upon Tyne', 'Victoria, BC') unless an unambiguous Australian signal is also present.
_AU_AMBIGUOUS_PLACE_RX = _rx((r"sydney", r"melbourne", r"brisbane", r"perth", r"adelaide", r"hobart", r"darwin", r"cairns", r"townsville",
                              r"geelong", r"wollongong", r"gold coast", r"newcastle",
                              r"(?:(?:in|across|hits?|throughout|over|state of|affects?)\s+victoria(?! falls))", r"victoria(?= (?:state|government|police)\b)"))
_NON_AU_REGION_RX = re.compile(
    r"\s*,?\s*(?:amboy|upon tyne|uk|u\.k\.|usa|u\.s\.|us|canada|england|scotland|wales|ireland|britain|united kingdom|united states|"
    r"nova scotia|british columbia|bc|ontario|quebec|alberta|manitoba|new brunswick|newfoundland|"
    r"alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|"
    r"kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|"
    r"new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|"
    r"south dakota|tennessee|texas|utah|vermont|virginia|west virginia|wisconsin|wyoming|washington|seychelles|zimbabwe|zambia)(?![a-z])",
    re.IGNORECASE)
_AU_CO_SIGNAL_RX = re.compile(r"\.au\b|\b(?:NSW|Vic|Qld|WA|SA|Tas|NT|ACT)\b")
_NAB_RX = re.compile(r"\bNAB\b")                       # case-sensitive: the verb 'nab' is not the bank
_DATELINE_RX = re.compile(
    r"\b[A-Z][A-Z .'-]{2,30}(?:,\s*[A-Za-z .]{2,30})?\s*\((?:Reuters|AP|AFP|AAP|Bloomberg|UPI|CNN|dpa|EFE|Xinhua)\)\s*[-\u2013\u2014:]?"
    r"|\b[A-Za-z]+(?: [A-Za-z]+)?\s+(?:bureau|dateline)\b(?!\s+of\b)|\b(?:reporting|reported|report|story|filed|written)\s+by\b[^.\n]{0,60}?\bbureau\b|\b[A-Za-z]+-based\s+(?:reporter|correspondent|journalist|newsroom)\b",
    re.IGNORECASE)

def _au_marker(text: str) -> bool:
    """True when the text names Australia, an Australian organisation or (unambiguously) an Australian place."""
    if _AU_MARKER_RX.search(text) or _NAB_RX.search(text):
        return True
    cosig = bool(_AU_CO_SIGNAL_RX.search(text))
    for hit in _AU_AMBIGUOUS_PLACE_RX.finditer(text):
        if cosig or not _NON_AU_REGION_RX.match(text, hit.end()):
            return True
    return False


_AU_DEPENDENCY_RX = _rx((
    # cloud and hosting
    r"microsoft", r"azure", r"office 365", r"microsoft 365", r"m365", r"exchange online", r"onedrive", r"sharepoint",
    r"outlook(?:\.com)? (?:outage|down|email|service|not working)", r"aws", r"amazon web services", r"google cloud", r"cloudflare", r"akamai", r"fastly",
    r"oracle cloud", r"ibm cloud", r"alibaba cloud", r"digitalocean", r"vercel", r"netlify", r"supabase", r"snowflake", r"databricks",
    # payments
    r"mastercard", r"swift network", r"swift messaging", r"apple pay", r"google pay", r"paypal", r"stripe", r"adyen", r"worldpay", r"fiserv",
    # telecommunications
    r"subsea cables?", r"submarine cables?", r"undersea cables?", r"starlink", r"inmarsat", r"intelsat", r"equinix", r"digital realty",
    # critical software and SaaS
    r"crowdstrike", r"cisco", r"okta", r"oracle", r"salesforce", r"atlassian", r"github", r"zoom", r"servicenow", r"citrix", r"vmware",
    r"fortinet", r"palo alto networks", r"ivanti", r"solarwinds", r"twilio", r"sendgrid", r"slack", r"pagerduty", r"datadog",
    r"openai", r"anthropic",
    # supply chain
    r"maersk", r"cma cgm", r"hapag-lloyd", r"dp world", r"suez canal", r"panama canal", r"strait of hormuz", r"red sea shipping"))
# Outlets whose whole editorial scope is Australia. Australian-audience reporting is EDITORIAL relevance only: it keeps an item
# visible at WATCH, but it never establishes an Australian operational impact on its own (the Captain's rule).
_AU_AUDIENCE_SOURCE_RX = _rx((r"the mandarin", r"innovationaus", r"smartcompany", r"government news", r"cyber daily", r"information age"))


def _publisher_suffix(m: Candidate):
    """The trailing ' - Outlet' of an aggregator feed title, but only when it is established to be publisher attribution: the report
    comes through an aggregator, or the clause names a recognised publisher. A direct-source clause such as ' - Microsoft investigates
    disruption' is headline content and is kept."""
    suffix = _PUBLISHER_SUFFIX.search(m.title or "")
    if not suffix:
        return None
    outlet = re.sub(r"^\s[-–|]\s", "", suffix.group(0)).strip()
    if we.source_kind(m.source or "") == we.AGGREGATOR or we.source_kind(outlet) != we.UNKNOWN:
        return suffix
    return None


def _outlet(m: Candidate) -> str:
    suffix = _publisher_suffix(m)                         # aggregator feeds carry the real outlet as a trailing ' - Outlet'
    return f"{m.source or ''} {suffix.group(0) if suffix else ''}"


def _relevance_parts(m: Candidate) -> tuple[str, str]:
    """(title, summary) WITHOUT the publisher attribution: an outlet called 'The Australian' or 'Guardian Australia' must not
    establish operational relevance (the aggregator's trailing ' - Outlet' and any copy of the outlet name in the summary).
    Datelines and bureau credits ('SYDNEY (Reuters) -') are also removed: they say where the reporter is, not what is affected."""
    title, summary = m.title or "", m.summary or ""
    if m.kind == we.AGGREGATOR:                  # a direct-source headline's dash clause is content ('Global email outage - Microsoft investigates'), not attribution
        suffix = _publisher_suffix(m)
        if suffix:
            title = title[:suffix.start()].strip()
            outlet = re.sub(r"^\s[-\u2013|]\s", "", suffix.group(0)).strip()
            if outlet:
                summary = re.sub(re.escape(outlet), " ", summary, flags=re.IGNORECASE)
    return _DATELINE_RX.sub(" ", title), _DATELINE_RX.sub(" ", summary)


def _relevance_text(m: Candidate) -> str:
    title, summary = _relevance_parts(m)
    return f"{title} {summary}"


# A summary mention of a platform only counts when the SAME sentence says that platform is being disrupted, and is not merely
# the channel an unrelated party used to communicate ('the utility posted an update on Microsoft Teams').
_DISRUPTION_RX = _rx((r"outages?", r"down", r"disrupt\w*", r"unavailable", r"unavailability", r"degraded", r"degradation", r"failures?",
                      r"failed", r"offline", r"not working", r"faults?", r"unstable", r"instability"))
_COMMS_CHANNEL_RX = re.compile(
    r"\b(?:posted|tweeted|(?:re)?shared on|said on|(?:updates?|updated|announced|statements?|published|communicated|messaged)"
    r"\s+(?:on|via|through|over)|x/twitter|twitter|facebook|teams channel)\b", re.IGNORECASE)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


_INCIDENT_RX = _rx((r"outages?", r"down", r"disrupt\w*", r"unavailable", r"unavailability", r"degraded", r"degradation", r"failures?",
                    r"failed", r"offline", r"not working", r"faults?", r"unstable", r"instability", r"explosions?", r"blasts?", r"fires?",
                    r"cyber-?attacks?", r"attacked", r"ransomware", r"breach\w*", r"hack\w*", r"compromis\w*", r"cut", r"severed",
                    r"damaged", r"halted", r"suspended", r"crash\w*", r"(?<!un)affected", r"hit", r"hits", r"cancel\w*", r"delay\w*"))
# A clause: headline text split at punctuation and at words that introduce a separate cause or aside.
_CLAUSE_SPLIT = re.compile(r"[;:,]|\s[-\u2013\u2014|]\s|\b(?:after|following|due to|because of|caused by|amid|as|while|when|but)\b", re.IGNORECASE)
# An unrelated physical event in the clause: the outage is of a plant, grid or building, not of the platform.
_PHYSICAL_RX = _rx((r"power", r"grid", r"blackouts?", r"electricity", r"plant", r"factory", r"refinery", r"substation", r"hospital",
                    r"fire", r"wildfire", r"storm", r"flood\w*", r"earthquake", r"cyclone", r"hurricane", r"gas", r"pipeline", r"warehouse"))
# Real channel-use constructions only. A bare 'on' is NOT one: 'cyberattack/outage/failure on <platform>' means the platform is the
# affected service; 'on' is a channel only after a communication verb ('chatted on Zoom', 'met on Teams', 'on a call on Zoom').
_CHANNEL_BEFORE_RX = re.compile(
    r"\b(?:(?:used|using|via|through|over|per)|(?:call|calls|meeting|meetings|chat|chats|chatted|talk|talks|talked|met|meet|joined|hosted|held|"
    r"posted|shared|announced|streamed|webinar)\s+on)\s+$", re.IGNORECASE)
_PLATFORM_DOWN_RX = re.compile(
    r"^\s*(?P<gap>(?:[\w.\-]+\s+){0,1}?)(?:outages?|down|offline|disrupt\w*|unavailable|unavailability|degraded|failures?|failed|not working)\b",
    re.IGNORECASE)
_DENIAL_RX = re.compile(
    r"\b(?:not|never|n't|hasn't|haven't)\s+(?:\w+\s+){0,2}?(?:affected|impacted|hit|disrupted)\b|\bunaffected\b|\bunimpacted\b|"
    r"\bno\s+(?:\w+\s+){0,3}?(?:impact|australian\w*|disruption|effect)\b|\b(?:were |was |been |remain(?:s|ed)? )?spared\b|\bwithout\s+(?:\w+\s+){0,2}?(?:impact|disruption)\b",
    re.IGNORECASE)


def _platform_stated_down(clause: str, hit) -> bool:
    """The platform itself is stated as down/offline/disrupted right after its name ('Microsoft Azure offline', 'Cloudflare outage')."""
    m = _PLATFORM_DOWN_RX.match(clause[hit.end():])
    return bool(m and not _PHYSICAL_RX.search(m.group("gap")))


_VICTIM_AFTER_RX = re.compile(r"\s*(?:users?|customers?|staff|employees|workers|clients|subscribers)\b", re.IGNORECASE)


def _platform_in_clause(clause: str) -> str | None:
    """The platform named in this clause when the clause says the PLATFORM is what is disrupted: an incident word after it, or
    before it when the platform is not merely the affected users' tool. Not a channel mention ('staff used Zoom'), and not a
    clause about an unrelated physical event ('Oracle plant fire', 'Texas power outage')."""
    physical = bool(_PHYSICAL_RX.search(clause))
    for hit in _AU_DEPENDENCY_RX.finditer(clause):
        if _CHANNEL_BEFORE_RX.search(clause[:hit.start()]):
            continue
        if physical:                              # a physical cause may be named, but only a platform stated as down is the affected thing
            if _platform_stated_down(clause, hit):
                return hit.group(0)
            continue
        rest = clause[hit.end():]
        if _INCIDENT_RX.search(hit.group(0)) or _INCIDENT_RX.search(rest):
            return hit.group(0)
        if _INCIDENT_RX.search(clause[:hit.start()]) and not _VICTIM_AFTER_RX.match(rest):
            return hit.group(0)
    return None


def _dependency_platform(m: Candidate) -> str | None:
    """The global platform this report says is AFFECTED, or None. A headline match needs the platform to be what is disrupted
    (see _platform_in_clause); a status page's own name stands; a summary match needs a sentence that also describes that platform
    being disrupted and is not a communication-channel mention."""
    title, summary = _relevance_parts(m)
    for clause in _CLAUSE_SPLIT.split(title):
        platform = _platform_in_clause(clause)
        if platform:
            return platform
    hit = _AU_DEPENDENCY_RX.search(m.source or "")
    if hit:
        return hit.group(0)
    for sentence in _SENTENCE_SPLIT.split(summary):
        if _COMMS_CHANNEL_RX.search(sentence) or _DENIAL_RX.search(sentence):
            continue
        for clause in _CLAUSE_SPLIT.split(sentence):
            platform = _platform_in_clause(clause)
            if platform:
                return platform
    return None


def _marker_in_member(m: Candidate) -> bool:
    """An Australian marker in the headline, or in a summary sentence that also reports an incident (a passing 'Qantas passengers
    unaffected' or a dateline is not Australian impact)."""
    title, summary = _relevance_parts(m)
    if _au_marker(title):
        return True
    return any(_au_marker(sent) and _INCIDENT_RX.search(sent) and not _DENIAL_RX.search(sent) for sent in _SENTENCE_SPLIT.split(summary))


# geography == "AU" is a keyword guess over the headline+summary (classification/classifier.py: substring hits on 'australian',
# 'victoria', 'sa', 'act', ...), not a verified location: the sentence 'Australian ports were not affected' itself tags a California
# incident AU. So the tag is WEAK evidence: explicit text beats it.
_FOREIGN_PLACE_RX = _rx((r"u\.?s\.?a?", r"united states", r"america\w*", r"uk", r"britain", r"british", r"england", r"canada", r"canadian",
                         r"europe\w*", r"china", r"chinese", r"russia\w*", r"ukrain\w*", r"libya", r"india\w*", r"japan\w*", r"korea\w*",
                         r"los angeles", r"long beach", r"new york", r"california", r"texas", r"florida", r"london", r"singapore", r"germany",
                         r"france", r"israel\w*", r"iran\w*", r"brazil\w*", r"mexic\w*", r"nigeria\w*", r"south africa\w*"))


def _denies_au_impact(text: str) -> bool:
    """A sentence that explicitly says Australia/an Australian organisation was not affected, or 'no Australian ...'."""
    for sent in _SENTENCE_SPLIT.split(text):
        if _DENIAL_RX.search(sent) and (_au_marker(sent) or re.search(r"\bno\s+(?:\w+\s+){0,3}?australian", sent, re.IGNORECASE)):
            return True
    return False


def _geography_tag_is_credible(m: Candidate) -> bool:
    """geography=AU establishes relevance unless the text denies Australian impact, or names a clearly foreign place with no
    Australian marker (then the tag is collection scope / audience, not where the event is)."""
    title, summary = _relevance_parts(m)
    text = f"{title}. {summary}"
    if _denies_au_impact(text):
        return False
    return not (_FOREIGN_PLACE_RX.search(text) and not _au_marker(text))


def _payment_relevance(group: Group) -> str | None:
    for m in group.members:
        name = m.source.strip().casefold()
        if not _payment_disruption(m.source, m.title):
            continue
        if name in AU_PAYMENT_FEEDS or _PAY_AU_RX.search(m.title):
            return "Australian payment provider or payment rail"
        return f"plausible dependency on {name.removesuffix(' status').title()} (Australian impact not established)"
    return None


def australian_relevance(group: Group) -> str | None:
    """Why this incident has demonstrated Australian OPERATIONAL relevance ('australian geography', 'names Australia or an
    Australian organisation'), or a PLAUSIBLE dependency ('plausible dependency on <platform> (Australian impact not
    established)'), or None."""
    for m in group.members:
        if (m.geography or "").strip().upper() == "AU" and _geography_tag_is_credible(m):
            return "australian geography"
    for m in group.members:
        if _marker_in_member(m):
            return "names Australia or an Australian organisation"
    for m in group.members:
        platform = _dependency_platform(m)
        if platform:
            return f"plausible dependency on {platform} (Australian impact not established)"
    return _payment_relevance(group)


def australian_editorial_relevance(group: Group) -> bool:
    """True when a report comes from an outlet whose whole scope is Australia. Editorial relevance only."""
    return any(_AU_AUDIENCE_SOURCE_RX.search(_outlet(m)) for m in group.members)


# New Zealand's official hazard feeds. A material warning from them is international intelligence, never an Australian incident. Material:
# a red warning, a severe or extreme warning or quake not issued as a watch or orange notice, or a stated disruption to an essential service.
NZ_HAZARD_SOURCES = frozenset({"metservice nz cap warnings", "geonet nz quake cap"})
NZ_REASON = "New Zealand official hazard: material for New Zealand, not an Australian event"
_NZ_SEVERE_RX = re.compile(r"\bred\b.*\bwarning\b|\b(?:severe|extreme)\b", re.IGNORECASE)
_NZ_RED_RX = re.compile(r"\bred\b", re.IGNORECASE)
_NZ_LESSER_RX = re.compile(r"\b(?:watch|orange|yellow|minor|advisory|outlook)\b", re.IGNORECASE)
_NZ_OVER_RX = re.compile(r"\b(?:cancell?ed|lifted|expired|restored|no longer)\b", re.IGNORECASE)
_NZ_SERVICE_RX = re.compile(r"\b(?:power|electricity|telecommunications|phone|mobile|internet|broadband|highways?|roads?|rail|trains?|flights?|"
                            r"airports?|ferr(?:y|ies)|water|payments?|eftpos)\b", re.IGNORECASE)
_NZ_DISRUPTED_RX = re.compile(r"\b(?:outages?|cuts?|without|closed|closures?|disrupt\w*|cancell\w*|suspended|damaged|down)\b", re.IGNORECASE)


# Cancelled transport is a disruption, not a cancelled warning; a clause saying something will not happen is not evidence it did.
_NZ_CANCELLED_TRAVEL_RX = re.compile(
    r"\b(?:flights?|trains?|rail services?|ferr(?:y|ies)|ferry services?|sailings?)(?: (?:are|were|being|have been|has been))? cancell?ed\b"
    r"|\bcancell?ed (?:flights?|trains?|ferr(?:y|ies)|sailings?)\b", re.IGNORECASE)
_NZ_CLAUSE_RX = re.compile(r"[,;:.()]|\s[-\u2013\u2014]\s|\bbut\b", re.IGNORECASE)
# A clause that denies, rules out or only forecasts a disruption does not show one.
_NZ_NEGATED_RX = re.compile(
    r"\b(?:no|not|none|never|nil|unlikely|avoid(?:s|ed)?|averted|prevented|ruled out|denie[sd]|deny|unaffected|normal(?:ly)?|free of"
    r"|possible|possibly|potential(?:ly)?|may|might|could|risk|expected|likely|forecast)\b|n['\u2019]t\b"
    r"|\bwithout (?:(?:any|major|significant|further|serious|widespread|notable|substantial|material|reported|service)\s+)*(?:disruptions?|outages?|interruptions?|incidents?|closures?|cuts?|damage|problems?|issues?)\b",
    re.IGNORECASE)


def _nz_official(group: Group) -> bool:
    return any(m.source.strip().casefold() in NZ_HAZARD_SOURCES for m in group.members)


def _nz_material(title: str) -> bool:
    if _NZ_OVER_RX.search(_NZ_CANCELLED_TRAVEL_RX.sub(" ", title)):
        return False
    title = ", ".join(c for c in _NZ_CLAUSE_RX.split(title) if not _NZ_NEGATED_RX.search(c))
    if _NZ_SERVICE_RX.search(title) and _NZ_DISRUPTED_RX.search(title):
        return True
    return bool(_NZ_SEVERE_RX.search(title)) and (bool(_NZ_RED_RX.search(title)) or not _NZ_LESSER_RX.search(title))


def decide(group: Group, *, now: datetime | None = None) -> Decision:
    """Priority rules (see _decide_core) plus the Australian-relevance gate. An incident that would be escalated, verified or
    watched but shows no Australian operational relevance or dependency is kept as REFERENCE, with the reason recorded. If its
    only Australian link is an Australian-audience outlet it keeps editorial relevance: visible, but never above WATCH."""
    d = _decide_core(group, now=now)
    if _nz_official(group) and australian_relevance(group) is None:
        if any(_nz_material(m.title) for m in group.members):
            d.reasons.append(NZ_REASON)
            d.priority, d.urgency, d.provisional = "WATCH", "soon", False
        else:
            d.reasons.append("no demonstrated Australian relevance or dependency: kept as reference, not escalated into the Australian brief")
            d.priority, d.urgency, d.provisional = "REFERENCE", "routine", False
        return d
    if d.priority in ("ESCALATE", "VERIFY", "WATCH") and d.event_type != "vulnerability":
        why = australian_relevance(group)
        if why is not None:
            d.reasons.append(f"Australian relevance: {why}")
            if why.startswith("plausible dependency") and d.priority == "ESCALATE":
                d.reasons.append("dependency only, no Australian impact evidence: capped at VERIFY")
                d.priority, d.urgency, d.provisional = "VERIFY", "soon", True
            elif why.startswith("plausible dependency") and d.priority == "VERIFY" and d.urgency == "immediate":
                d.reasons.append("dependency only, no Australian impact evidence: ordinary verification, not urgent")
                d.urgency = "soon"
        elif australian_editorial_relevance(group):
            d.reasons.append("Australian-audience outlet only: editorial relevance, Australian operational impact not established (capped at WATCH)")
            d.priority, d.urgency, d.provisional = "WATCH", "routine", False
        else:
            d.reasons.append("no demonstrated Australian relevance or dependency: kept as reference, not escalated into the Australian brief")
            d.priority, d.urgency, d.provisional = "REFERENCE", "routine", False
    return d


def _decide_core(group: Group, *, now: datetime | None = None) -> Decision:
    originals = [m for m in group.members if not m.commentary] or group.members
    head = max(originals, key=lambda c: (_STATUS_ORDER[c.status], -(c.tier or 3), c.kind == we.PRIMARY,
                                         c.published or datetime.min.replace(tzinfo=timezone.utc)))
    status = max((c.status for c in originals), key=_STATUS_ORDER.get)
    mat = max((_materiality(c) for c in originals), key={"high": 2, "medium": 1, "low": 0}.get)
    kinds = {c.kind for c in originals}
    primary = we.PRIMARY in kinds
    flags: list[str] = []
    conf = we.confidence(we.PRIMARY if primary else (we.MAINSTREAM if we.MAINSTREAM in kinds else head.kind),
                         group.independent_publishers, flags)
    solid = bool(primary or kinds & {we.MAINSTREAM, we.SPECIALIST} or group.publishers >= 2)
    provisional = group.independent_publishers < 2 and not primary
    tier = head.tier
    reasons = [f"tier={tier}", f"type={head.primary_type}", f"status={status}", f"materiality={mat}",
               f"evidence confidence {conf}", f"{group.independent_publishers} independent publisher(s)"]

    ev_status, ev_basis = evidence_status(group)
    reasons.append(f"evidence status {ev_status}")

    def out(pr, urgency, prov=False):
        return Decision(group, head, tier, head.primary_type, status, mat, conf, urgency, pr, prov, reasons, ev_status, ev_basis)

    if status in ("warning", "forecast") and head.primary_type != "vulnerability":
        # A warning or forecast is a different thing from a stated outage: it goes to WATCH (forward watch) when an authoritative or
        # mainstream source issues it, and only an imminent shortfall (LOR3 / load shedding) is raised to VERIFY.
        imminent = bool(re.search(r"lor3|load shedding", head.title, re.IGNORECASE))
        reasons.append(f"{status}, not a stated incident")
        if imminent and solid:
            return out("VERIFY", "immediate")
        return out("WATCH" if solid else "REFERENCE", "soon")

    if head.primary_type == "vulnerability":
        exploited_, exposed = we.exploited(head.title), we.known_exposure(head.title)
        mat = "high" if (exploited_ and exposed) else "medium" if exploited_ else "low"
        reasons.append(f"advisory: exploited={exploited_} known_exposure={exposed} (KEV alone is not critical)")
        if exploited_ and exposed and primary:
            return out("ESCALATE", "immediate")
        return out("WATCH" if exploited_ or "critical" in head.title.lower() else "REFERENCE", "soon" if exploited_ else "routine")
    if mat == "high" and head.hedged:
        reasons.append("hedged or anonymously sourced: verify before acting")
        return out("VERIFY", "soon")
    if mat == "high":
        if solid:
            if provisional:
                reasons.append("single credible report: provisional, follow-up verification required")
            return out("ESCALATE", "immediate", provisional)
        # Captain's rule: high materiality + low confidence is a PROMINENT verification priority, so stricter corroboration never
        # buries a potentially severe emerging incident (brief_evidence shows it under URGENT TO VERIFY).
        reasons.append("high operational materiality but weak evidence: verify before acting")
        return out("VERIFY", "immediate")
    if status == "unconfirmed" and head.is_candidate and (tier in (1, 2) or head.compromise):
        # An unconfirmed incident with no stated operational consequence is VERIFY, whatever the sector or tier.
        return out("VERIFY", "soon")
    if mat == "medium":
        return out("WATCH" if solid else "VERIFY", "soon")
    if status == "stated" and head.is_candidate:
        return out("WATCH" if solid else "REFERENCE", "routine")
    return out("REFERENCE", "routine")


def run(events: list[dict], *, now: datetime | None = None) -> list[Decision]:
    cands = [detect_candidate(e) for e in events]
    return [decide(g, now=now) for g in correlate(cands)]


_VERIFY_NEXT = {
    "outage": "confirm the customer count, affected area and restoration estimate with the network operator or regulator (primary source)",
    "cyber_incident": "obtain the organisation's own statement or the regulator's notice confirming what was affected",
    "physical": "confirm casualties, damage and service impact with the responsible authority",
    "vulnerability": "check the vendor advisory and whether affected products are in our estate",
}


def _next_action(primary_type: str, impact_status: str, restoration: str) -> str:
    """The verification step that fits the incident class AND its chronology. A retrospective investigation, or a disruption reported
    restored, never receives a live-restoration task; a disruption whose current status is unknown is first checked for currency."""
    if primary_type == "outage" and restoration == "restored":
        return "confirm the restoration time, root cause and any customer remediation with the operator (reported restored; no live restoration action)"
    if impact_status == "retrospective":
        return "read the cited review, inquiry or analysis and confirm its findings and any remedial actions with the operator or regulator (no live restoration action)"
    if primary_type == "outage":
        if restoration in CURRENT_DISRUPTION:          # ongoing or partially restored: still a live disruption
            return "confirm the customer count, affected area and restoration estimate with the operator or regulator (primary source)"
        return ("confirm the disruption is current (operator status page or a dated primary statement); if it is not, treat the report as "
                "historical and take no live restoration action")
    return _VERIFY_NEXT.get(primary_type, "confirm with an official source")


# Partial / mixed restoration wording is classified by _PARTIAL_RESTORE_RX and _MIXED_RX beside _report_state() below.


# ── Historical dated references ────────────────────────────────────────────────────────────────────────────
# A headline such as "Microsoft's Friday 13th outage continues ..." re-surfaced on the 22nd names an event nine days old. 'continues'
# in such a headline is a historical reference, not current evidence that the service is still disrupted. A report that names a
# calendar date well before its own publication time cannot, by its wording alone, establish an ongoing status.
HISTORIC_DATE_HOURS = 48
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_DMY_RX = re.compile(r"\b(\d{1,2})/(\d{1,2})/(20\d{2})\b")
_DAY_MONTH_RX = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(" + "|".join(_MONTHS) + r")\b", re.IGNORECASE)
_MONTH_DAY_RX = re.compile(r"\b(" + "|".join(_MONTHS) + r")\s+(\d{1,2})(?:st|nd|rd|th)?\b(?!,\d)", re.IGNORECASE)
_WEEKDAY_ORD_RX = re.compile(r"\b(" + "|".join(_WEEKDAYS) + r")\s+(\d{1,2})(?:st|nd|rd|th)\b", re.IGNORECASE)


def named_date(title: str, ref: datetime) -> datetime | None:
    """The latest calendar date the headline names that is not after ``ref`` (a weekday-and-day-of-month such as 'Friday 13th', a
    'day month', a 'month day', or dd/mm/yyyy), or None. Dates are read, never inferred."""
    t = core_title(title or "")
    found: list[datetime] = []

    def add(y: int, mo: int, d: int):
        try:
            dt = datetime(y, mo, d, tzinfo=timezone.utc)
        except ValueError:
            return
        if dt > ref:                                   # a future date (e.g. an estimated restoration time) is never a historical reference
            return
        found.append(dt)

    for m in _DMY_RX.finditer(t):
        add(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    for m in _DAY_MONTH_RX.finditer(t):
        add(ref.year, _MONTHS.index(m.group(2).lower()) + 1, int(m.group(1)))
    for m in _MONTH_DAY_RX.finditer(t):
        if m.group(1).lower() == "may" and m.group(1) != "May":
            continue                                   # lowercase / shouty 'may 10,000' is the modal verb, not a date
        add(ref.year, _MONTHS.index(m.group(1).lower()) + 1, int(m.group(2)))
    for m in _WEEKDAY_ORD_RX.finditer(t):
        wd, day = _WEEKDAYS.index(m.group(1).lower()), int(m.group(2))
        y, mo = ref.year, ref.month
        for _ in range(14):                            # latest month (back from ref) whose day-th falls on that weekday
            try:
                dt = datetime(y, mo, day, tzinfo=timezone.utc)
                if dt <= ref and dt.weekday() == wd:
                    found.append(dt)
                    break
            except ValueError:
                pass
            mo -= 1
            if mo == 0:
                y, mo = y - 1, 12
    return max(found) if found else None


def _historic_at(title: str, published) -> bool:
    """True when the headline names a date more than HISTORIC_DATE_HOURS before it was published."""
    if not published:
        return False
    d = named_date(title, published)
    return d is not None and published - d > timedelta(hours=HISTORIC_DATE_HOURS)


def _historic(m: Candidate) -> bool:
    return _historic_at(m.title, m.published)


CUE_MAX_AGE_HOURS = 48     # a continuation cue ('continues', 'still' ...) is current evidence only in a report this recent
FRESH_REPORT_HOURS = 12    # a stated, non-retrospective report this recent is current evidence that a disruption is live

# The restoration status of an incident. Exhaustive: every consumer must handle all four.
#   ongoing             live evidence of a continuing disruption (a continuation cue, an unresolved statement, or a fresh stated report)
#                       in a report whose publication time is verified and recent
#   partially_restored  a recent, time-verified report says service is only partly back ('partly restored', 'back for most'); still a
#                       CURRENT disruption, never resolved
#   restored            a report affirms full restoration with no continuation cue, partial wording, hedge or negation, live or stale
#   unknown             current state cannot be established (stale cue, unverified report time, ambiguous reopen); never resolved
RESTORATION_STATUSES = ("ongoing", "partially_restored", "restored", "unknown")
CURRENT_DISRUPTION = frozenset({"ongoing", "partially_restored"})
# Less resolved first: when reports at the same instant disagree, the first status present wins.
_LEAST_RESOLVED_FIRST = ("ongoing", "partially_restored", "unknown", "restored")

# Partial restoration: some service is back, some is not. Checked before (and excluded from) an affirmative full restoration.
_PARTIAL_RESTORE_RX = _rx((r"(?:partial(?:ly)?|partly|mostly|largely)\s+(?:\w+\s+)?(?:restored|resolved|back(?: online)?|returned|resumed)",
                           r"restored (?:to|for) (?:some|most|many|part|parts|a number)\b", r"back (?:for|to) (?:some|most|many)\b",
                           r"not all (?:\w+ ){0,3}restored", r"being (?:\w+ ){0,2}restored",
                           r"services? (?:returning|coming back|slowly returning|gradually returning|resuming)"))
# An unresolved statement that is not a continuation word: a forecast, a negation ('yet to be restored', 'not restored') or a mixed
# 'restored ... but thousands without power'. Like a continuation cue it is live evidence only in a recent, time-verified report.
_MIXED_RX = _rx((r"(?:yet|not yet) (?:to be )?restored", r"(?:but|although|while|however)\b[^.;]{0,60}\b(?:without|remain\w*|yet to|outstanding|still)"))


def _live(m: Candidate, now: datetime | None, hours: int = CUE_MAX_AGE_HOURS) -> bool:
    """The report is current evidence: with a clock, its publication time is VERIFIED (not the collection-time fallback) and within
    ``hours`` of ``now``. No clock keeps the previous behaviour (every report counts)."""
    if now is None:
        return True
    return bool(m.time_verified and m.published and now - m.published <= timedelta(hours=hours))


def _live_cue(m: Candidate, now: datetime | None) -> bool:
    """An explicit continuation cue in the headline, in a report that is live (_live: verified time, within CUE_MAX_AGE_HOURS)."""
    return _ongoing_cue(m.title) and _live(m, now)


def _report_state(m: Candidate, now: datetime | None = None, active_default: bool = False) -> str | None:
    """What one report says about service: 'ongoing', 'partially_restored', 'restored', 'unknown' (it speaks to current state but
    cannot establish it: a stale or unverified-time continuation / partial statement), 'reopened' (a stated interruption after a
    restoration that is no longer fresh) or None (it says nothing about restoration). 'restored' only for an affirmative, unhedged,
    full restoration with no continuation cue, partial wording or negation: a stale cue can never leave the word 'restored' standing."""
    t = m.title
    forecast = bool(_FORECAST_RESTORE_RX.search(t))
    partial = bool(_PARTIAL_RESTORE_RX.search(t))
    unresolved = _ongoing_cue(t) or forecast or bool(_MIXED_RX.search(t)) or (_negated_restore(t) and not partial)
    restored = (_affirmative_restored(t) and not forecast and not partial and not unresolved
                and not _HEDGED_RESTORE_RX.search(t))
    if _historic(m):
        # An old dated event: no continuation or partial statement in it is current evidence, and none can read as restored.
        return "restored" if restored else None
    if unresolved:
        return "ongoing" if _live(m, now) else "unknown"
    if partial:
        return "partially_restored" if _live(m, now) else "unknown"
    if active_default and not restored and m.ongoing and m.status == "stated":
        # A stated, still-active interruption with no explicit 'still' ('... without power again') reopens an earlier restoration. It is
        # live evidence only while fresh and time-verified; otherwise it still INVALIDATES the earlier restoration ('reopened' -> unknown).
        if now is None or (_live(m, now, FRESH_REPORT_HOURS) and m.published <= now):
            return "ongoing"
        return "reopened"
    return "restored" if restored else None


def _least_resolved(states: set) -> str:
    states = {"unknown" if s == "reopened" else s for s in states}
    return next(s for s in _LEAST_RESOLVED_FIRST if s in states)


def _restoration_status(originals: list[Candidate], now: datetime | None = None) -> str:
    """One of RESTORATION_STATUSES. #669/#674: decide by report CHRONOLOGY. The latest dated report that speaks to restoration wins, so
    an earlier 'still without power' no longer vetoes a later 'power restored', a later 'still' or 'partly restored' reopens an earlier
    'restored', and a later full restoration closes an earlier partial one. Reports at the same instant that disagree resolve to the
    LESS resolved status (ongoing > partially_restored > unknown > restored). A latest report that cannot establish current state (stale
    or unverified-time cue) gives 'unknown', never an earlier 'restored'. Reports without a date cannot be ordered, so with no dated
    statement the any-report rule applies. 'ongoing' always needs live evidence: a verified report time within the window."""
    dated = sorted((m for m in originals if m.published), key=lambda m: m.published)
    for m in reversed(dated):
        latest = m.published
        states = {_report_state(x, now, active_default=True) for x in dated if x.published == latest} - {None}
        if states:
            return _least_resolved(states)
    states = {_report_state(m, now) for m in originals} - {None}
    if states - {"unknown"}:
        return _least_resolved(states - {"unknown"})
    if now is None:                         # callers that do not say what time it is keep the previous rule
        return "ongoing" if any(m.ongoing and m.status == "stated" and not _historic(m) for m in originals) else "unknown"
    # #669: "ongoing" needs CURRENT evidence: a live continuation cue in a stated report, or a stated, non-retrospective report from the
    # last FRESH_REPORT_HOURS, in both cases with a VERIFIED publication time. Anything else is "unknown" rather than a live disruption.
    for m in originals:
        if m.status != "stated" or _historic(m):   # retrospective, unconfirmed, warning or a re-surfaced old dated event: not a live disruption
            continue
        if _live_cue(m, now):
            return "ongoing"
        if m.ongoing and _live(m, now, FRESH_REPORT_HOURS) and m.published <= now:
            return "ongoing"
    return "unknown"


def escalation_record(d: Decision, *, now: datetime | None = None) -> dict:
    """The facts the Captain needs beside every ESCALATE/VERIFY item: what is confirmed vs merely reported, scale, duration and
    restoration, critical-service dependencies, geography, source confidence and the next verification action. Recomputed whenever the
    incident gains reports, so the classification is reassessed on new evidence."""
    originals = [m for m in d.group.members if not m.commentary] or d.group.members
    h = d.headline
    counts = [m.customers for m in originals if m.customers]
    text = " ".join(m.title for m in originals)
    dur = _DURATION_RX.search(text)
    # A probable follow-up was attached only by sector/class proximity (low confidence), not by an incident-specific link, so its
    # restoration wording must not close the incident (Codex P2: an unrelated operator's 'restored' report removed an ongoing outage).
    speculative = {p[0] for p in d.group.pairs if str(p[3]).startswith("probable follow-up")}
    restoration = _restoration_status([m for m in originals if m.event_id not in speculative] or originals, now)
    return {
        "impact": "stated in headline" if d.impact_status == "stated" else "reported" if d.impact_status in ("unconfirmed", "retrospective") else d.impact_status,
        "evidence_status": d.evidence_status, "evidence_basis": d.evidence_basis,
        "affected_customers": max(counts) if counts else None,
        "duration": dur.group(0) if dur else None,
        "restoration_status": restoration,
        "critical_service_dependencies": sorted({x for m in originals for x in m.sectors}),
        "sector_tier": d.sector_tier,
        "geographic_scope": sorted({m.geography for m in originals if m.geography}),
        "source_confidence": {"evidence_confidence": d.evidence_confidence, "independent_publishers": d.group.independent_publishers,
                              "source_kinds": sorted({m.kind for m in originals}), "provisional": d.provisional},
        "next_verification_action": _next_action(h.primary_type, d.impact_status, restoration),
        "report_ids": [m.event_id for m in d.group.members],
        "reassess": "re-run when new reports arrive; customer count is a proportionality input, not a universal threshold",
    }
