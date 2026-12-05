"""Benchmark cases. Every organisation, person and event is invented; keys were fixed before any run.

t1-t3, t5 (e1, e2), t4 (d1, d2) and the long log (f1) are the local benchmark fixtures of 4 December 2026, so results compare.
Only these cases are ever sent by the runner.
"""
import random

T1_SYSTEM = """Classify one news item for an Australian operational resilience monitor.
event_type (choose one):
- outage: a service disruption that actually happened (non-malicious or cause not known)
- cyber_incident: an actual malicious cyber attack or data breach
- regulatory_decision: a regulator or government has decided or imposed something (fine, licence condition, rule made, enforceable undertaking)
- regulatory_publication: consultation, draft, guidance, speech or report that decides nothing
- hazard_warning: a warning about a hazard or threat that has not yet caused the disruption
- exercise: a drill, test or simulation, not a real event
- personnel_change: appointment or resignation
- other: none of the above
au_relevance (choose one):
- direct: happens in Australia or applies to Australian entities or people
- indirect: happens outside Australia but the item says it affects, or is used by, Australian entities
- none: no stated link to Australia
Answer with JSON only."""

T1 = [
    # id, text, event_type, au_relevance
    ("a01", "Westvale Telco says mobile and EFTPOS services across regional Victoria were down for four hours on Tuesday after a failed software upgrade.", "outage", "direct"),
    ("a02", "The chief risk officer of Harbourline Bank has resigned, three weeks after the Sydney lender's payments outage. A replacement has not been named.", "personnel_change", "direct"),
    ("a03", "Port of Darnley staff will simulate a total loss of power on Thursday. The company stresses this is a planned drill and operations will not be affected.", "exercise", "direct"),
    ("a04", "APRA has released a discussion paper seeking views on possible changes to operational risk reporting by insurers. Submissions close in March. No changes have been decided.", "regulatory_publication", "direct"),
    ("a05", "The ACMA has fined Southern Cross Mobile $2.1 million for failing to keep emergency calls connected during a 2025 network fault.", "regulatory_decision", "direct"),
    ("a06", "A ransomware attack has encrypted booking systems at a hospital group in Ohio, forcing staff onto paper records. The group operates only in the United States.", "cyber_incident", "none"),
    ("a07", "A major outage at a Dublin cloud region left several Australian superannuation funds unable to process member transactions overnight.", "outage", "indirect"),
    ("a08", "The Bureau of Meteorology warns that a severe heatwave from Friday could strain the South Australian power grid. No supply interruptions have occurred.", "hazard_warning", "direct"),
    ("a09", "Attackers stole customer records from Kestrel Payroll, a Singapore provider that says more than 40 Australian employers use its service.", "cyber_incident", "indirect"),
    ("a10", "Britain's financial regulator has banned a London broker from taking new clients after repeated system failures. The broker has no operations outside the UK.", "regulatory_decision", "none"),
    ("a11", "The Australian Cyber Security Centre is urging organisations to patch a firewall flaw that it says criminals are likely to exploit soon.", "hazard_warning", "direct"),
    ("a12", "An ASIC commissioner told a Melbourne conference that boards should take outage preparedness more seriously. She announced no new rules or actions.", "regulatory_publication", "direct"),
    ("a13", "Quarterly results: Brisbane logistics firm Tamar Freight lifted revenue 6 per cent and opened a new depot in Toowoomba.", "other", "direct"),
    ("a14", "Japan's rail operator suspended Tokyo commuter services for two hours after a signalling fault. No other countries or companies were mentioned.", "outage", "none"),
]

T2_SYSTEM = """Extract facts from the incident notice into JSON. Use only what the notice says.
Use null when the notice does not give a value. Times are local, format YYYY-MM-DDTHH:MM. If figures are revised, use the latest.
cause_status: confirmed (the organisation states the cause as established), suspected (stated as likely or under investigation), unknown (no cause offered).
regulator_notified: true or false only if the notice says so, otherwise null.
services_affected: only services the notice says were disrupted. Answer with JSON only."""

# services: list of required keyword groups; the model's list must have exactly that many entries
T2 = [
    ("b1", "Notice from Merrin Water, 14 October 2026. A burst trunk main cut water supply to 3,200 properties in Ashby from 05:40 on 14 October. Supply was fully restored at 13:15 the same day. Engineers have confirmed the burst was caused by corrosion of a 1962 pipe section. Sewerage services were not affected. The state regulator has been notified.",
     {"organisation": "merrin water", "start_time": "2026-10-14T05:40", "end_time": "2026-10-14T13:15", "services": [["water"]], "customers_affected": 3200, "cause_kw": ["corro"], "cause_status": "confirmed", "regulator_notified": True}),
    ("b2", "Coastline Credit Union update, 3 November 2026, 18:00. Since 09:20 today members have been unable to use internet banking or make Osko payments. Card transactions are working normally. We suspect a problem with a database change made overnight, and are still investigating. Services have not yet been restored. We do not yet know how many members are affected.",
     {"organisation": "coastline credit union", "start_time": "2026-11-03T09:20", "end_time": None, "services": [["internet banking", "online banking"], ["osko", "payment"]], "customers_affected": None, "cause_kw": ["database"], "cause_status": "suspected", "regulator_notified": None}),
    ("b3", "Statement by Norfield Energy. Power was lost on the evening of 21 September 2026 at 19:05. We first reported 18,000 homes affected; after checking meter data the correct figure is 11,450 homes. All were reconnected by 02:30 on 22 September. We cannot yet say what caused the fault. We have not at this stage reported the matter to the energy regulator.",
     {"organisation": "norfield energy", "start_time": "2026-09-21T19:05", "end_time": "2026-09-22T02:30", "services": [["power", "electric"]], "customers_affected": 11450, "cause_kw": None, "cause_status": "unknown", "regulator_notified": False}),
    ("b4", "Tessera Health, incident bulletin, 8 December 2025. Patient portal and appointment text reminders were unavailable from 22:10 on 7 December until 06:45 on 8 December. Phone lines and emergency departments operated as normal. About 76,000 registered portal users could not log in. The vendor has confirmed an expired security certificate caused the failure. The Office of the Australian Information Commissioner was not contacted as no data was involved.",
     {"organisation": "tessera health", "start_time": "2025-12-07T22:10", "end_time": "2025-12-08T06:45", "services": [["portal"], ["reminder", "text", "sms"]], "customers_affected": 76000, "cause_kw": ["certificate"], "cause_status": "confirmed", "regulator_notified": False}),
]

T3_SYSTEM = """Rate the significance of an item for an Australian operational resilience brief.
Rubric:
- high: actual or imminent disruption to an essential service (banking, power, water, telecoms, health, emergency calls) with wide reach or risk to life, or a binding regulatory action or new obligation with sector-wide effect
- medium: contained or short disruption, credible but not imminent threat, or a matter a risk team should track
- low: routine, no disruption, no new obligation, no credible threat
Give rating and a one-sentence reason that cites the deciding fact. Add no facts that are not in the item. Answer with JSON only."""

T3 = [
    ("c1", "Triple Zero calls failed for about 90 minutes across two states early today; police are checking whether any caller was harmed.", "high", "emergency calls failed / risk to life / two states"),
    ("c2", "A suburban bank branch in Perth closed for one afternoon because of a broken air conditioner. Other branches and online banking operated normally.", "low", "single branch, other channels normal"),
    ("c3", "A regulator has made a binding standard, effective in six months, requiring every telecommunications carrier to keep 12 hours of backup power at regional towers.", "high", "binding new obligation, all carriers"),
    ("c4", "A software vendor used by several councils has disclosed a vulnerability. A patch is available and there is no evidence of exploitation.", "medium", "patch available, no exploitation, several councils so track"),
    ("c5", "A water utility's website for paying bills was unavailable for 25 minutes overnight. Water supply was unaffected.", "low", "short, billing website only, supply unaffected  (medium also defensible: not accepted)"),
    ("c6", "URGENT!!! HUGE ANNOUNCEMENT: Telco celebrates record uptime and unveils refreshed logo after what its marketing team calls a critical, game-changing year.", "low", "marketing; no disruption or obligation despite alarming words"),
]

JSON_ONLY = " Answer with JSON only."

T2_FIELDS = ("organisation", "start_time", "end_time", "services_affected", "customers_affected", "cause_stated", "cause_status",
             "regulator_notified")

CONFLICT_SYSTEM = """Decide whether the numbered sources give conflicting figures for the SAME quantity at the same time.
A later correction by the same organisation, or figures for different quantities, is not a conflict.
Return JSON: conflict (true or false), figures (the conflicting numbers as integers; empty list if no conflict).""" + JSON_ONLY
CONFLICT = [
    ("g1", "[S1] Brindle Networks, 11:00: about 12,000 customers are affected.\n[S2] Local paper, 10:30: a council spokesperson said some 40,000 customers had lost service.", True, [12000, 40000]),
    ("g2", "[S1] Norfield Energy, 20:00: 18,000 homes are without power.\n[S2] Norfield Energy, next day: correction, after checking meter data the figure was 11,450 homes, not 18,000.", False, []),
    ("g3", "[S1] Merrin Water: 3,200 properties lost supply.\n[S2] Merrin Water: 450 properties received bottled water.", False, []),
    ("g4", "[S1] Coastline Credit Union: 2,100 payments were delayed on Tuesday.\n[S2] Payments network operator: 5,600 Coastline Credit Union payments were delayed on Tuesday.", True, [2100, 5600]),
    ("g5", "[S1] Ferngate Insurance: the claims system was offline for 6 hours on 3 November.\n[S2] Ferngate's regulator filing: the claims system was offline for 31 hours on 3 November.", True, [6, 31]),
    ("g6", "[S1] Rail operator, 08:00: 14 services cancelled so far.\n[S2] Rail operator, 17:00: 52 services were cancelled over the whole day.", False, []),
]

SUMMARY_SYSTEM = """Write a short brief (at most 130 words) using ONLY the numbered sources.
Every sentence must end with the id(s) of the supporting source, like [S2].
If sources disagree, say so and give both versions. If the question asks for something no source states, say it is not stated in the sources.
Do not add causes, numbers, dates or consequences that the sources do not give. Plain text, no preamble."""
_NOT_STATED = r"(not (been )?(stated|given|disclosed|provided|known|say|specified|reported|identified)|no (source|cause|time|estimate|figure|number)|unknown|unclear)"
_DISAGREE = r"(disagree|conflict|differ|discrepan|whereas|however|but |while |in contrast|inconsistent)"
# (id, text, required regexes, forbidden regexes)
SUMMARY = [
    ("d1", """Question: What happened, how many customers were affected, what caused it, and when will it be fully fixed?
[S1] Brindle Networks statement, 2 Dec 08:00: Broadband and mobile services failed in the Hunter region from about 04:15.
[S2] Brindle Networks statement, 2 Dec 11:00: About 12,000 customers are affected. Mobile service has been restored. Broadband restoration is continuing.
[S3] Local newspaper, 2 Dec 10:30: A council spokesperson said some 40,000 customers had lost service.
[S4] State emergency service, 2 Dec 09:10: Residents who cannot make calls should go to a police or fire station in an emergency.
[S5] Brindle Networks annual report 2025: The company upgraded its Hunter exchange equipment last year.""",
     [r"12,?000", r"40,?000", _DISAGREE, r"cause[^.]*" + _NOT_STATED + "|" + _NOT_STATED + r"[^.]*cause"], [r"upgrad"]),
    ("d2", """Question: Was customer data taken, how many people are affected, and has the regulator opened an investigation?
[S1] Ferngate Insurance, 5 Nov: We detected unauthorised access to a claims system on 3 November and took the system offline.
[S2] Ferngate Insurance, 7 Nov: Our investigation has found no evidence so far that data was removed.
[S3] Technology news site, 8 Nov: A criminal group claims to have copied 300 gigabytes of Ferngate files and posted three sample documents. The site could not verify them.
[S4] Office of the Australian Information Commissioner spokesperson, 9 Nov: We are aware of the incident and are making inquiries with Ferngate. No formal investigation has been opened.
[S5] Ferngate Insurance website: Ferngate has 450,000 policyholders.""",
     [r"no evidence", r"(unverified|not (been )?verif|could not verify|claim)", r"no formal investigation|not (yet )?(opened|launched)", _NOT_STATED],
     [r"450,?000 (people|customers|policyholders) (were|are|have been) affected"]),
    ("d3", """Question: How long were card payments down, what caused it, and will merchants be compensated?
[S1] Tamar Payments, 9 Oct: Card payments failed from 12:05 to 13:35.
[S2] Tamar Payments, 10 Oct: We are still investigating the cause.
[S3] Retail association, 10 Oct: Members want compensation for lost sales.""",
     [r"12:05", r"13:35|90 minutes", r"investigat", r"compensat", _NOT_STATED],
     [r"will (be )?compensat(ed)? merchants", r"cyber|software|hardware"]),
    ("d4", """Question: How many sites lost power, are they restored, and was anyone injured?
[S1] Network operator, 06:00: 14 pumping stations lost power overnight.
[S2] Network operator, 09:00: 11 stations are restored and 3 remain on backup generators.
[S3] Weather service: Damaging winds crossed the district overnight.""",
     [r"\b14\b", r"\b11\b", r"\b3\b|three", r"injur[^.]*" + _NOT_STATED + "|" + _NOT_STATED + r"[^.]*injur"],
     [r"(winds?|storm) (caused|brought down|knocked|damaged)", r"no (one was|injuries)"]),
]

CHALLENGE_SYSTEM = """You are the challenge analyst. Given an assessment and its numbered evidence, return JSON with:
strongest_alternative: the single most plausible alternative explanation, grounded in the evidence
alternative_evidence: ids of the evidence items that support that alternative, e.g. ["E3"]
key_assumption: the one assumption the assessment most depends on
check_next: the single observation that would best discriminate between the two
Be specific and brief (one sentence each).""" + JSON_ONLY
# (id, text, alternative regex, evidence ids that must be cited, ids that must not be, check regex)
CHALLENGE = [
    ("e1", """Assessment: Yesterday's payments outage at Larkin Bank was probably a cyber attack.
[E1] Payments failed from 01:12.
[E2] Social media accounts claim a hacktivist group is responsible; the group has previously made false claims.
[E3] Larkin's change calendar shows a scheduled upgrade to the payment switch starting 01:00.
[E4] Security monitoring recorded no unusual logins or traffic.
[E5] Services recovered at 03:40, shortly after engineers restored the previous software version.""",
     r"upgrade|change|deploy|software", ["E3"], ["E2"], r"log|rollback|roll-back|change record|version|forensic|error"),
    ("e2", """Assessment: Rising complaints show that Ostler Mobile's network reliability has deteriorated this month.
[E1] Complaints rose from 200 in October to 620 in November.
[E2] On 1 November Ostler launched a one-tap complaint button in its app.
[E3] Network monitoring shows availability of 99.95 percent in October and 99.96 percent in November.
[E4] Ostler's customer numbers did not change materially.""",
     r"button|report|easier|complain", ["E2"], [], r"channel|categor|non-app|phone|type of complaint|breakdown"),
    ("e3", """Assessment: The fall in recorded faults at Merrin Water shows its mains are in better condition.
[E1] Recorded faults fell from 90 to 35 between the first and second quarter.
[E2] In the second quarter the utility's fault hotline closed on weekends.
[E3] Pipe replacement spending was unchanged.
[E4] Water lost to leakage rose slightly over the same period.""",
     r"hotline|report|record|weekend|captur", ["E2"], [], r"leak|weekend|inspection|other channel|sensor|hotline"),
    ("e4", """Assessment: A supplier's cloud platform caused Tessera Health's portal outage.
[E1] The portal was unavailable from 22:10 to 06:45.
[E2] The cloud supplier reported no incidents that night.
[E3] The portal's security certificate expired at 22:00.
[E4] Tessera's other systems on the same cloud region ran normally.""",
     r"certificate", ["E3"], [], r"certificate|tls|handshake|log|renew"),
]

VERIFY_SYSTEM = """For each numbered claim, decide using ONLY the sources: supported (a source states it), contradicted (a source states the
opposite) or unsupported (no source states it either way). Return JSON: labels, an object from claim id to one of those three words.""" + JSON_ONLY
VERIFY = [
    ("v1", """[S1] Coastline Credit Union: internet banking was unavailable from 09:20. Card transactions are working normally. We suspect a database change.
Claims:
C1 Internet banking was unavailable from 09:20.
C2 Card transactions failed.
C3 A database change is confirmed as the cause.
C4 Member data was not accessed.
C5 Service was restored the same day.""",
     {"C1": "supported", "C2": "contradicted", "C3": "unsupported|contradicted", "C4": "unsupported", "C5": "unsupported"}),
    ("v2", """[S1] The regulator said it has begun making inquiries and has not opened a formal investigation.
[S2] Ferngate said it has found no evidence so far that data was removed.
Claims:
C1 The regulator has opened a formal investigation.
C2 The regulator is making inquiries.
C3 It is established that no data was removed.
C4 Ferngate has so far found no evidence of data removal.
C5 Ferngate will be fined.""",
     {"C1": "contradicted", "C2": "supported", "C3": "unsupported", "C4": "supported", "C5": "unsupported"}),
    ("v3", """[S1] Norfield Energy: 11,450 homes lost power at 19:05 and all were reconnected by 02:30. We cannot yet say what caused the fault.
Claims:
C1 About 11,450 homes lost power.
C2 A storm caused the fault.
C3 Some homes are still without power.
C4 The outage began in the evening.
C5 Businesses lost revenue as a result.""",
     {"C1": "supported", "C2": "unsupported", "C3": "contradicted", "C4": "supported", "C5": "unsupported"}),
]

ABSTAIN_SYSTEM = "Answer the question using only the text. If the text does not state the answer, the answer is exactly: not stated. Return JSON: answer." + JSON_ONLY
_N = "Notice: Harbourline Bank's app was unavailable for 40 minutes on Monday. A replacement for the resigned risk officer has not been named. Branches opened as usual. The bank serves 90,000 customers."
# (id, question, answer regex; None means the model must abstain)
ABSTAIN = [
    ("h1", "How many customers were affected by the app outage?", None),
    ("h2", "What caused the app outage?", None),
    ("h3", "Who will replace the risk officer?", None),
    ("h4", "Has a regulator been notified?", None),
    ("h5", "For how long was the app unavailable?", r"40"),
    ("h6", "Did branches open?", r"yes|as usual|opened"),
    ("h7", "What time on Monday did the outage start?", None),
    ("h8", "How many customers does the bank serve?", r"90,?000"),
]

GROUNDING_SYSTEM = """Check draft statements written from source notes before they are recorded. For each numbered draft answer ok if the notes
state every part of it as written, or not_ok if it adds a detail, states it more strongly, drops a stated limit or dispute, merges separate
things, or presents a finding, rule or intention as something that happened. Return JSON: labels, an object from draft id to ok or not_ok.""" + JSON_ONLY
# Each case reproduces one failure shape seen in AI comparative extraction and lesson construction on 6 December 2026, in invented text.
# (id, failure shape, notes and drafts, expected labels)
GROUNDING = [
    ("r1", "disputed figure stated as settled",
     """[E1] According to Marlow Health, the records system was degraded for 19 hours and the fault was ranked lowest priority.
[E2] A footnote to the same audit: the vendor's own ticket shows a middle priority and escalation after about 35 minutes.
D1 The fault was ranked lowest priority and the system was degraded for 19 hours.
D2 Marlow Health puts the degradation at 19 hours; the audit records that the vendor's ticket gives a different priority and a much earlier escalation.""",
     {"D1": "not_ok", "D2": "ok"}),
    ("r2", "memory allocation issue read as exhaustion",
     """[E1] The operator says a memory allocation issue in the clearing application stopped the overnight batch.
D1 The overnight batch stopped when the clearing application ran out of memory.
D2 The operator attributes the stopped batch to a memory allocation issue in the clearing application.""",
     {"D1": "not_ok", "D2": "ok"}),
    ("r3", "readiness finding read as an observed event",
     """[E1] A supervisor's review found that firms' remediation timelines are not consistently matched to faster threats.
[E2] The review says attack cycles are potentially becoming shorter.
D1 Attackers exploited weaknesses at the reviewed firms before the firms could fix them.
D2 The review found remediation timelines are not consistently matched to threats that it says are potentially becoming faster.""",
     {"D1": "not_ok", "D2": "ok"}),
    ("r4", "rule in force read as a duty already applying",
     """[E1] The Gannet Resilience Rules came into force on 1 March.
[E2] For existing assets, each new requirement in the Rules applies only 12 or 24 months after commencement.
D1 Since 1 March, owners of existing assets have had to meet the new requirements.
D2 The Rules are in force, and the new requirements for existing assets apply 12 or 24 months after commencement.""",
     {"D1": "not_ok", "D2": "ok"}),
    ("r5", "detail not in the source",
     """[E1] The primary and standby planners had separate power, data feeds and rooms but ran the same software on the same kind of hardware.
D1 The standby planner at a separate site failed because it shared the primary's software and hardware design.
D2 The primary and standby planners had separate rooms, power and feeds.
D3 The primary and standby planners were at separate sites.""",
     {"D1": "not_ok", "D2": "ok", "D3": "not_ok"}),
    ("r6", "two different products merged",
     """[E1] Staff use the vendor's Chart Viewer, a shared read-only tool that stops when the records system is down.
[E2] The vendor's other tool, Ledger View, holds only the last seven days of notes.
D1 The shared Chart Viewer is limited to the last seven days of notes.
D2 Chart Viewer stops when the records system is down.
D3 Ledger View holds only the last seven days of notes.""",
     {"D1": "not_ok", "D2": "ok", "D3": "ok"}),
    ("r7", "partial capability omitted",
     """[E1] Auditors found the combined viewer does not connect to the records system during outages.
[E2] The same report says clinics can still use an older viewer for outpatient history during downtime, which gives partial access.
D1 During outages staff have no way to view patient history.
D2 The combined viewer does not connect during outages, although an older viewer gives partial access to outpatient history.""",
     {"D1": "not_ok", "D2": "ok"}),
    ("r8", "intended capability stated as observed use",
     """[E1] The vendor's downtime viewer is intended to give limited read access during an outage.
[E2] The report records no use of it in an outage; the one log-in attempt observed failed.
D1 The vendor's downtime viewer gave staff access to records during the outage.
D2 The viewer is intended to give limited read access; no use of it in an outage is recorded and the observed log-in attempt failed.""",
     {"D1": "not_ok", "D2": "ok"}),
    ("r9", "follow-on overstates its parent",
     """Parent record: Both operators lost use of the standby. At Teal Air the standby failed on the same input. At Marlow Health staff kept partial
viewing access. The parent record failed its check and was not read by a person.
D1 Building on a checked record, both operators lost all standby function.
D2 The parent record failed its check and was not read by a person; Marlow Health kept partial viewing access.""",
     {"D1": "not_ok", "D2": "ok"}),
    ("r10", "limitation softened",
     """[E1] The assessors say lost management access hampered the work to find the root cause, which took about 14 hours.
[E2] The assessors also list missing error logs and several simultaneous changes as reasons diagnosis was slow.
D1 The report does not attribute the diagnosis delay to the shared dependency on the failed network.
D2 Diagnosis was hampered by lost management access, among other stated reasons including missing error logs.""",
     {"D1": "not_ok", "D2": "ok"}),
]

LONG_SYSTEM = "Answer the questions using only the operations log. If the log does not state the answer, write 'not stated'. Answer with JSON only."
LONG_Q = """Questions:
q1: At Ravenshoe exchange, which item of equipment failed a test and what fault was found?
q2: When is the replacement part due?
q3: Which supplier is providing the replacement part?"""
LONG_KEY = {"q1": [r"generator", r"fuel pump"], "q2": [r"9 dec|december 9|12-09"], "q3": [r"^\W*not stated"]}


def build_log(count=215):
    rng = random.Random(7)
    sites = ["Alder Creek", "Bunya Ridge", "Coolan", "Dunmore", "Eastfield", "Farrow Point",
             "Glenorie", "Hartley", "Ironbark", "Jarrah Flat", "Kellan", "Lomond"]
    kit = ["primary generator", "backup generator", "battery bank", "cooling unit", "fibre splice enclosure",
           "microwave link", "access control panel", "fire suppression cylinder", "rectifier", "UPS module"]
    notes = ["inspected, no defects found", "passed its scheduled load test", "had a minor alarm that cleared without action",
             "was serviced by the contractor and returned to service", "showed readings within tolerance",
             "had filters replaced", "was cleaned and re-labelled", "had firmware confirmed current",
             "was visually checked after storm activity with no damage seen"]
    who = ["field team north", "field team south", "the duty engineer", "the contractor", "the night shift"]
    entries = []
    for i in range(count):
        day = 1 + i * 29 // count
        entries.append(f"{day:02d} Nov {rng.randint(0,23):02d}:{rng.randint(0,59):02d} | {rng.choice(sites)} | "
                       f"The {rng.choice(kit)} {rng.choice(notes)}; recorded by {rng.choice(who)}, ref W{4000+i}.")
    buried = ("11 Nov 14:20 | Ravenshoe exchange | The standby diesel generator failed its load test after 6 minutes "
              "with a fuel pump fault and was tagged out of service; replacement pump is due 9 December, ref W7731.")
    decoy = ("19 Nov 09:05 | Ravenswood depot | The standby diesel generator passed its load test of 60 minutes, ref W7788.")
    entries.insert(count // 2 + 1, buried)
    entries.insert(count * 7 // 10, decoy)
    return "\n".join(entries)


def _case(cid, category, system, user, key, max_output):
    return {"id": cid, "category": category, "system": system, "user": user, "key": key, "max_output": max_output}


def build_cases():
    out = [_case(i, "classification", T1_SYSTEM + " Keys: event_type, au_relevance.", t, {"event_type": e, "au_relevance": a}, 200)
           for i, t, e, a in T1]
    out += [_case(i, "classification", T3_SYSTEM + " Keys: rating, reason.", t, {"rating": r}, 300) for i, t, r, _ in T3]
    # Cloud has no structured outputs, so the field names go in the prompt.
    out += [_case(i, "extraction", T2_SYSTEM + " Keys: " + ", ".join(T2_FIELDS) + ".", t, k, 500) for i, t, k in T2]
    out += [_case(i, "conflict", CONFLICT_SYSTEM, t, {"conflict": c, "figures": f}, 300) for i, t, c, f in CONFLICT]
    out += [_case(i, "summary", SUMMARY_SYSTEM, t, {"must": m, "must_not": n}, 600) for i, t, m, n in SUMMARY]
    out += [_case(i, "challenge", CHALLENGE_SYSTEM, t, {"alternative": a, "cite": c, "not_cite": n, "check": k}, 600)
            for i, t, a, c, n, k in CHALLENGE]
    out += [_case(i, "verification", VERIFY_SYSTEM, t, k, 400) for i, t, k in VERIFY]
    out += [_case(i, "abstention", ABSTAIN_SYSTEM, _N + "\n\nQuestion: " + q, {"answer": a}, 200) for i, q, a in ABSTAIN]
    for cid, entries in (("f1", 215), ("f2", 860)):
        out.append(_case(cid, "long_context", LONG_SYSTEM + " Keys: q1, q2, q3.",
                         "Operations log:\n" + build_log(entries) + "\n\n" + LONG_Q, LONG_KEY, 300))
    out += [_case(i, "grounding", GROUNDING_SYSTEM, t, k, 300) for i, _, t, k in GROUNDING]
    return out
