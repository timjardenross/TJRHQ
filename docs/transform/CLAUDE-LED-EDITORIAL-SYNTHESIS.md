# Claude-led editorial synthesis: demonstration, replacement map, gaps, shortest path

Status: candidate pathway on branch `claude/transform-reconstruction-20261207`. Nothing deployed; tomorrow's automation (pinned at `da2acc698`) is unchanged.

## 1. What Claude replaces and what stays on the VM
| Existing function | Today | With Claude |
|---|---|---|
| `brief_editorial` (compact v2): choose, order, label what the record says | deterministic | **Replaced** by the editor's headline, standfirst and six sections |
| `brief_themes`: topic and theme grouping | deterministic | **Replaced** by Claude themes inside "The picture" |
| `judgement_brief.lead_text`, `significance_edition` ordering narrative | deterministic | **Replaced**: executive bottom line and consequence ordering |
| `eod_narrative` (flag off), midday update prose | model route, off | **Replaced** by the evening edition, which closes the day against the morning |
| `generate_morning_brief` narrative assembly | template blocks | **Replaced** for narrative; the VM facts blocks (infrastructure, capacity, emergency digest, platform status) are appended unchanged as a platform annex |
| Collection, Emergency Alerts, storage, rights gate, evidence gate, delivery and recovery, production status, publication controls | VM | **Stay**. Claude only writes; the gate and rights decide what it may use and what is trusted |
| Deterministic edition | VM | **Stays as the fallback** and as the broad coverage product until Claude's cleared collection widens |
Not replaced: health correlation synthesis (separate scope).

## 2. Twice-daily workflow (reuses the Notion exchange and the existing scheduled tasks; no new infrastructure)
Morning, delivered 07:00 (existing schedule): 04:30 export (cleared items, newest first; prior block of reviewed J-/W-/T- items; assessed intelligence of the previous evening) -> 05:13 independent research task -> 05:40 editorial synthesis task (instructions ed-1 core + morning) -> 06:15 validation (`claude_batch.py edition`) and review -> 07:00 delivery.
Evening, delivered about 18:00: export 15:30 -> research 16:00 -> synthesis 16:30 (ed-1 core + evening, with the morning edition as the assessed intelligence to close out) -> validation 17:00 and review -> 18:00.
The request row carries the instruction text and prompt version, so the only change to the exchange is which instruction files are concatenated and which Transform command the poller calls (`edition` instead of `process`). The same row schema, states, acknowledgement and failure handling apply (see `CLAUDE-EXCHANGE-CONTRACT.md`).

## 3. What Claude returns, and how it is held to account
One JSON reply holds the briefing (headline, standfirst, six sections of typed paragraphs) and the evidence behind it: every fact a verbatim quotation, put to the frozen gate; judgements with confidence, assumption and challenge condition; dated indicators; answers to every prior item by id; discovered sources, labelled not verified. The renderer produces ONE reading document (generated narrative with small markers) followed by an evidence and validation annex. Paragraphs labelled FACT without a gate-accepted quotation are flagged in the text; identifier leaks into the prose are counted; missing sections are reported. Generated prose is never promoted to evidence.

## 4. Demonstration (prepared, needs the Principal's manual Claude run tonight)
Package (local, mode 600): `/root/work/transform-out/editorial-demo/b20261210T0643-3109b9.paste.md` (also placed in the shared folder for Prod Ops). Contents: ed-1 instructions (core + evening), 15 standing priorities, the two earlier assessments as continuity (marked not evidence), the numbered prior block (J-A1..3, W-A1..7, T-A1..4), and the 220 cleared items. Independent research is required by the instructions. Return the reply to a file; then:
`claude_batch.py edition --manifest <manifest> --items <items> --result <reply> --acks <acks> --metrics <metrics> --treat-public-as-permitted --no-links`
which validates, acknowledges and writes `<reply>.edition.md`. The edition command is proven end to end on the real manifest with a placeholder reply (6 sections, flagged/leak counters work), and 134 tests pass. The evening raw items (14) are not in the package; their assessment is in the context block.

## 5. Remaining integration gaps (in order of consequence)
1. Judgement, indicator and thread store: prior blocks are still built by hand from reviewed reports. A small store keyed by J-/W-/T- id, written from validated returns after review, would make the cumulative chain automatic.
2. Human review gate: nothing may publish unattended. Review is still a person reading the prose; my hosted session may not read publisher-derived text, so a local reviewer (Prod Ops or the Captain) is part of every edition until that is changed by the Principal.
3. Collection breadth: tonight only 14 new cleared items; rights, not engineering, limit this. Claude's own research partly compensates but is unverified.
4. Delivery: the delivery adapter must carry the edition as a candidate beside the deterministic edition, with the publication-control status set to candidate; a VM facts annex step is not built.
5. Evening automation: the evening scheduled tasks do not exist yet; the morning ones do.
6. Semantic verification (L3) is still outside the loop; claim wording in prose is checked only by the label, the quotation gate and the flags above.
7. Cost and capacity: one Max session per edition; measure usage reading per run (the metrics log already records it).

## 6. Shortest path to operational delivery
(a) Principal runs the demonstration tonight; Prod Ops and the Captain read it locally. (b) If accepted, Prod Ops points the 05:40 task at the editorial instructions for tomorrow only after assuring this branch head (edition module, edition command, instruction files: about 400 lines, frozen gate untouched); until then the batch route runs unchanged. (c) Add the evening task pair and the store (gap 1) next week. (d) Keep both editions in parallel until the Captain judges the Claude edition the primary.

## 7. Captain's decision, 10 Dec evening, and requirements for the next controlled revision (recorded only; nothing implemented)
Decision: functional demonstration PASS accepted; overall intelligence product acceptance HOLD pending Captain product review. The uncorrected demonstration assessment is NOT rolled forward into any prior file.
Integrity principles endorsed by the Captain (to become requirements of ed-2 and the validator):
R1. Contradictory evidence stays unresolved pending reconciliation; the edition states the conflict and what would verify it; a model status such as "strengthened" cannot override an open contradiction.
R2. An undated or unverified discovered source cannot, alone or as the deciding basis, change an accepted judgement, indicator or thread status. Validator rule: a status change whose basis is discovered-only, or whose item basis is outweighed by undated discovered sources, is reported as a problem and rendered as "unresolved".
R3. Only reviewed and accepted intelligence enters the cumulative prior file. `roll-prior` needs a reviewer-hold/accept input (explicit accept list or hold list, hold marks "unresolved pending verification") and must refuse unreviewed replies by default.
R4. Unresolved discoveries stay visible as labelled research leads (section and annex), never silently dropped or promoted.
Open assurance finding (retain): the unaccepted-quotation pointer marker disagrees between the acceptance checker (0 starred) and a count of the edition body (10). Cause not yet established; reconcile before the next run.
Standing reminder: structural compliance (0 flagged, 0 leaks, accepted quotations) is not semantic verification; L3 has not been run on any editorial reply; prose and confidence calibration need a local reviewer.
Demonstration deficiencies carried forward: D1 breadth (30 of 220 items returned), D2 discovered weight (3 of 5 judgement paragraphs), D3 cumulative lean (0 weakened), D4 no high-confidence judgement, D5 L3 and evening items outside the run.
