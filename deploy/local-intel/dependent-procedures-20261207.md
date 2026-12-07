# Dependent procedures (run only after Codex pre-execution review and the authorised owner execution of package 2747ca809)

Order (each step verified before the next):
1. Confirm package hashes match deploy/local-intel/owner-package-20261207/SHA256SUMS.txt and the recorded commit.
2. Confirm grant state: 02 post-check shows exactly one change (intel_g_scheduler, content_signals, INSERT); 04 denial matrix returns zero rows.
3. Content signal recovery, dry run first, through the scheduler wrapper (credentials from the existing path):
       python3 deploy/local-intel/recover_content_signals.py --days 7
   Review counts (scored_or_would_write, no titles). Then with --apply. Record counts: written, already_present, failed.
   Unrecoverable = failed rows and events withheld by the terms-review gate (log line "events withheld"). Report both.
4. Live morning selection verification (flag stays OFF for production):
   a. Run tools/intelligence/reconstruct_morning.py over the last 7 mornings (read-only).
   b. Compare its corrected selection with the delivered editions (captains_daily_briefs, confirmed cycles).
   c. Only after Captain decision: enable BRIEF_PUBLICATION_SELECTION_V2 for one morning, check the brief and the publication rows, then disable if any check differs.
5. Historical overlay exposure: from the same store read, count content_signals rows whose source has no reviewed terms (should be 0 for rows written after the gate; historical rows written before 7 Dec 2026 are reported, not deleted without approval).
6. Assurance access: after 04 passes, one positive read (views) and one negative read (underlying table) through the identity listener, by the operator.
7. Rollback for each step: see owner package 05_rollback.sql; flag rollback = remove the environment variable and restart the scheduler.

Stop conditions: any post-check difference, any failed count above zero without explanation, any read exposing restricted text, any unexplained spike in writes.
