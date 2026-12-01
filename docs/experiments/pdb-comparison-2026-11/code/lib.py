import collections
import json
import re
import urllib.request

S='/tmp/claude-0/-workspace-TJRHQ/bffb2bca-3748-59ae-be75-b7595ba47a19/scratchpad/'
MODEL='gemini-2.5-flash'
URL=f'https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent'
def call(prompt,max_out=16000,think=1500):
    body={'contents':[{'parts':[{'text':prompt}]}],'generationConfig':{'temperature':0.2,'maxOutputTokens':max_out,'thinkingConfig':{'thinkingBudget':think}}}
    req=urllib.request.Request(URL,data=json.dumps(body).encode(),headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=400) as r: d=json.load(r)
    c=d['candidates'][0]; return ''.join(p.get('text','') for p in c['content']['parts'])
def items_text(pool):
    return '\n'.join(f"[{p['id']}] {p['published']} | {p['source']} | type={p.get('source_type','')} | {p['title']} | {p.get('summary','')[:400]} | {p.get('url','')}" for p in pool)
PIR_TEXT='''A1 Is Australia's capacity to absorb, respond to and recover from disruption changing (preparedness, policy, post-incident reviews)?
A2 Is any essential service (energy, telecom, water, health, transport, finance, government identity/tax) disrupted, degraded or at risk of prolonged outage?
A3 Where do shared dependencies and provider/geographic concentration create systemic exposure, including fourth parties?
A4 Are disruptions concurrent, cascading or prolonged, and what national economic/societal consequences follow?
A5 What government policy, legislation or regulatory developments change national resilience obligations or expectations?
A6 Which geopolitical, supply-chain or international-dependency developments affect Australian exposure or signal future risk (not limited to demonstrated Australian impact)?
A7 Which emerging threats, vulnerabilities, structural weaknesses or international incidents are leading indicators of future Australian risk?
A8 Which physical and environmental hazards threaten infrastructure and essential services?
B1 What is the resilience state of banking, payments and market infrastructure?
B2 What is the resilience state of telecommunications and digital infrastructure?
B3 What regulatory obligations, supervisory expectations and enforcement lessons apply to regulated industries (CPS 230/234, SOCI, sector regimes)?
B4 Which technology changes, exploited vulnerabilities and cyber incidents at regulated or critical entities matter to the sector?
B5 What third/fourth-party and cloud/SaaS/network/software concentration exists across the sector?
B6 What preparedness, response and recovery practice and lessons from material incidents should organisations adopt?
X1 Can the Captain trust this product: what is silent, stale, single-sourced or unmeasured?'''
PIR_KW={'A2':r'outage|power|blackout|telstra|optus|triple zero|electric|hospital|nab|bank|transmission|grid|telco|telecom|network','A8':r'storm|weather|fire|flood|heat|cyclone','A3':r'microsoft|cloud|provider|openai|cloudflare|aws|supplier|outsourc|third.party|shared','A5':r'regulat|review|inquiry|legislation|policy|apra|acma|soci|consult|standard','A7':r'vulnerab|exploit|alert|zero.day|patch|kev|critical','B4':r'breach|hack|cyber|ransom|leak|attack|malware|stolen','B2':r'telstra|optus|telco|mobile|nbn|triple zero|network','B1':r'nab|bank|payments|atm|eftpos|cba|anz|westpac|kraken|cash','A1':r'review|post-incident|preparedness|recovery|inquiry|resilience','A6':r'china|sanction|export|subsea|cable|geopolit|tariff','B6':r'lesson|root cause|post-incident|review findings|investigat'}
def deterministic_brief(pool,title):
    groups=collections.defaultdict(list); untagged=[]
    for p in pool:
        tags=[k for k,rx in PIR_KW.items() if re.search(rx,(p['title']+' '+p.get('summary','')).lower())]
        if not tags: untagged.append(p)
        for t in tags: groups[t].append(p)
    out=[f'{title} (deterministic rendering: keyword PIR tagging, no judgement)','']
    for k in sorted(groups):
        out.append(f'## PIR {k} ({len(groups[k])} items)')
        for p in sorted(groups[k],key=lambda x:x['published'],reverse=True)[:12]:
            out.append(f"- [{p['id']}] {p['published']} {p['source']}: {p['title'][:150]}")
        out.append('')
    out.append(f'## Untagged ({len(untagged)} items; listed as count only)')
    return '\n'.join(out)
