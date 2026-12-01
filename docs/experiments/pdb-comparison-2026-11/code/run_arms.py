import json
import re
import urllib.request
from pathlib import Path

S='/tmp/claude-0/-workspace-TJRHQ/bffb2bca-3748-59ae-be75-b7595ba47a19/scratchpad/'
P=json.loads(Path(S+'evidence_pack_v1.json').read_text())['pool']
MODEL='gemini-2.5-flash'
URL=f'https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent'
SPEC='''You are writing the Captain's MORNING PDB for an Australian principal (national resilience, essential services, cyber, sector and systemic risk). Purpose: inform, educate and prepare the principal: breadth of what matters, materiality, historical context, cross-sector connections, emerging risks, opportunities, forward implications, and what to do or ask.
Rules: use ONLY the evidence items provided. Cite item IDs in square brackets for every factual claim. Never invent facts, numbers, dates or links. Label analytic judgements as JUDGEMENT with confidence (high/moderate/low) and basis. Label cross-sector links PLAUSIBLE (mechanism not shown) or EVIDENCED. Say explicitly when the evidence is insufficient. Do not present events after 24 Nov 2026. Do not use headlines as the content of a bullet; synthesise.
Sections, in order:
1. Bottom line (max 120 words)
2. Key judgements (3-6): judgement; confidence; basis [IDs]; what would change it
3. Material developments: each with what, where, scale, status, unknowns [IDs]
4. Historical context (only where the evidence supports it)
5. Cross-sector connections
6. Emerging risks and early warnings
7. Opportunities and positive developments
8. Forward implications and dated watch items
9. Collection limitations
10. Considered and set aside (short list with reason)
Output markdown only.'''
def items_text(pool):
    return '\n'.join(f"[{p['id']}] {p['published']} | {p['source']} | {p.get('sector','')} {p.get('geo','')} {p.get('event_type','')} | {p['title']} | {p.get('summary','')} | {p.get('url','')}" for p in pool)
def call(prompt):
    body={'contents':[{'parts':[{'text':prompt}]}],'generationConfig':{'temperature':0.2,'maxOutputTokens':16000,'thinkingConfig':{'thinkingBudget':1500}}}
    req=urllib.request.Request(URL,data=json.dumps(body).encode(),headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=300) as r:
        d=json.load(r)
    c=d['candidates'][0]
    return ''.join(p.get('text','') for p in c['content']['parts']), d.get('usageMetadata',{})
# Arm B: AI-first, full pack
pB=SPEC+'\n\nEVIDENCE (as-of 24 Nov 2026, full pack, unfiltered):\n'+items_text(P)
tB,uB=call(pB)
Path(S+'armB_brief.md').write_text(tB)
# Arm C: hybrid - deterministic dedupe and integrity, AI decides significance
def norm(t): return re.sub(r'[^a-z0-9 ]','',t.lower())[:55]
seen=set();C=[]
for p in P:
    k=norm(p['title'])
    if k in seen: continue
    seen.add(k); C.append(p)
pC=SPEC+'\n\nEVIDENCE (as-of 24 Nov 2026; deterministically deduplicated, all sources retained, significance NOT pre-filtered; you decide what matters):\n'+items_text(C)
tC,uC=call(pC)
Path(S+'armC_raw.md').write_text(tC)
ids={p['id'] for p in P}
cited=set(re.findall(r'\[([A-Z]{1,2}-[A-Za-z0-9\-_]+)\]',tC))
bad=sorted(x for x in cited if x not in ids)
# integrity: numeric tokens in the brief must appear in some evidence text
blob=' '.join(p['title']+' '+p.get('summary','')+' '+p['published'] for p in P)
nums=set(re.findall(r'\b\d[\d,\.]*\b',tC))
unsupported=sorted(n for n in nums if n.rstrip('.,') not in blob and n.replace(',','') not in blob.replace(',',''))
print('B tokens',uB,'| C tokens',uC)
print('C dedupe kept',len(C),'of',len(P))
print('C invalid citations',bad)
print('C numeric tokens not found in evidence (may be date/section numbers):',unsupported[:40], len(unsupported))
Path(S+'armC_integrity.json').write_text(json.dumps({'invalid_citations':bad,'unsupported_numbers':unsupported,'cited':sorted(cited)},indent=1))
Path(S+'armC_brief.md').write_text(tC)
