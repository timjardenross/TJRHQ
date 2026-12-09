# 6 Dec identity DB evidence: local per-group roles (intel)

Scope: local store only (container tjrhq-intel-ops, database intel, PostgreSQL 17.12). No hosted role, credential, write or repoint. Source: 6dec-identity-spec.md (sections 3 and 5), closure_out2.json, local_names.txt. Branch claude/6dec-ident. Artifacts: identities.template.json, identity_roles.sql in deploy/intel-storage/operational/.

## 1. Groups, tables and operations

| Group | Port | Role | Units | Tables | Insert/update tables | Select-only tables |
|---|---|---|---|---|---|---|
| xo-bot | 18440 | intel_g_xo_bot | tg-xo, command-bus, deadmans-switch | 8 | 8 | 0 |
| scheduler | 18441 | intel_g_scheduler | intelligence-scheduler | 29 | 24 | 5 |
| model-router | 18442 | intel_g_model_router | model-router | 14 | 12 | 2 |
| context | 18443 | intel_g_context | context-service | 8 | 8 | 0 |
| ops | 18444 | intel_g_ops | daily-ops-cycle | 2 | 2 | 0 |
| human-systems | 18445 | intel_g_human_systems | human-systems-scheduler | 1 | 1 | 0 |
| mission | 18446 | intel_g_mission | mission-engineering-dispatch | 1 | 1 | 0 |
| tts | 18447 | intel_g_tts | chatterbox-tts | 1 | 1 | 0 |

Every table is granted select. Insert and update are granted only to tables in the unit write set that also appear in the local list. Total: 64 table grants (cross-group pairs counted per group).

Per-group detail:

- **xo-bot** (intel_g_xo_bot): alerts [select,insert,update]; downdetector_baseline_history [select,insert,update]; downdetector_learned_thresholds [select,insert,update]; intelligence_briefs [select,insert,update]; intelligence_events [select,insert,update]; intelligence_source_health [select,insert,update]; intelligence_source_registry [select,insert,update]; ori_source_documents [select,insert,update]
- **scheduler** (intel_g_scheduler): alert_silences [select,insert,update]; alert_sources [select,insert,update]; alerts [select,insert,update]; brief_lessons_learned [select,insert,update]; captains_daily_briefs [select,insert,update]; content_signals [select,insert]; downdetector_baseline_history [select,insert,update]; downdetector_learned_thresholds [select,insert,update]; emergency_alert_feed_state [select,insert,update]; emergency_alert_source_integrity [select,insert,update]; emergency_alert_summary_state [select,insert,update]; external_fetch_usage [select,insert,update]; incident_alert_sends [select]; incident_alert_state [select]; intelligence_briefs [select,insert,update]; intelligence_delivery_attempts [select,insert,update]; intelligence_events [select,insert,update]; intelligence_product_refreshes [select,insert,update]; intelligence_products [select,insert,update]; intelligence_products_current [select]; intelligence_source_health [select,insert,update]; intelligence_source_health_latest [select]; intelligence_source_registry [select,insert,update]; ori_source_documents [select,insert,update]; signal_corroboration [select,insert,update]; signal_escalation_history [select,insert,update]; source_reliability_snapshot [select,insert,update]; watchlist_items [select,insert,update]; watchlist_tracking [select,insert,update]
- **model-router** (intel_g_model_router): alerts [select,insert,update]; captains_daily_briefs [select,insert,update]; downdetector_baseline_history [select,insert,update]; downdetector_learned_thresholds [select,insert,update]; intelligence_briefs [select,insert,update]; intelligence_delivery_attempts [select,insert,update]; intelligence_events [select,insert,update]; intelligence_product_refreshes [select,insert,update]; intelligence_products [select,insert,update]; intelligence_products_current [select]; intelligence_source_health [select,insert,update]; intelligence_source_health_latest [select]; intelligence_source_registry [select,insert,update]; ori_source_documents [select,insert,update]
- **context** (intel_g_context): alerts [select,insert,update]; downdetector_baseline_history [select,insert,update]; downdetector_learned_thresholds [select,insert,update]; intelligence_briefs [select,insert,update]; intelligence_events [select,insert,update]; intelligence_source_health [select,insert,update]; intelligence_source_registry [select,insert,update]; ori_source_documents [select,insert,update]
- **ops** (intel_g_ops): alerts [select,insert,update]; intelligence_briefs [select,insert,update]
- **human-systems** (intel_g_human_systems): intelligence_events [select,insert,update]
- **mission** (intel_g_mission): alerts [select,insert,update]
- **tts** (intel_g_tts): alerts [select,insert,update]

Excluded from table grants (listed, not dropped silently): bulk_update_signal_scores, external_fetch_try_increment and get_db_size_bytes are functions, not tables. Scheduler calls them through RPC; model-router calls get_db_size_bytes. No EXECUTE is granted (functions are revoked from PUBLIC by roles.sql), so these RPCs return 403 for group tokens. See ambiguous item A1.

## 2. Ambiguous or open items (for the primary agent)

- A1. RPC functions excluded (scheduler: bulk_update_signal_scores, external_fetch_try_increment, get_db_size_bytes; model-router: get_db_size_bytes). Group tokens get 403 on /rpc/*. Needs an explicit EXECUTE decision (not a table, so not in the template).
- A2. Views with security_invoker read base tables under the caller's grants. intelligence_products_current (read by scheduler and model-router, read-only) also needs select on intelligence_products_revisions, which neither group is granted. Live result: GET returns 403 (permission denied for table intelligence_products_revisions). Decision needed: grant select on that base table to both groups, or stop reading the view.
- A3. incident_alert_sends and incident_alert_state are read-only for scheduler in the closure data. incident_alert_sends has a serial default (nextval), so if the scheduler writes it, the closure data missed a write. Kept select-only.
- A4. (amended 9 Dec: scheduler now select+insert only on content_signals for the insert-only scoring writer; no update/delete.) Originally read-only for scheduler. Hosted-sync policies exist on this table (hosted_sync_role_revoke.sql). Kept select-only as derived; no evidence of a write in the closure.
- A5. write_tables in closure_out2.json are unit-level and file-conservative. xo-bot gets insert/update on all 8 of its tables because all 8 are in its write set. The real write set may be smaller. Narrowing needs per-call-site evidence.
- A6. write_tables entries not in the local list (for example hosted-only tables) were ignored. Counts per group: xo-bot 23, scheduler 32, model-router 22, context 14, ops 7, human-systems 6, mission 1, tts 0.
- A7. Units that touch local tables but are not in any of the 8 groups: watchlist-changedetection-webhook (9 local tables), watchlist-uptime-kuma-webhook (9), intelligence-source-validation validate (3) and recompute (12), memory-nightly-consolidation (1). No identity is defined for them. Not created, since the task named only 8 groups.
- A8. Views intelligence_products_current, intelligence_source_health_latest (security_invoker) and other views: a REST write to a view returns 500 (not auto-updatable, a database error and not a privilege result). It is not a permission test. The views carry no write grant.
- A9. Identity columns (intelligence_products, intelligence_product_refreshes, intelligence_products_revisions) insert without a sequence grant. Verified with SET ROLE: the insert reached the NOT NULL check, so the identity sequence was not permission-checked. No sequence grant was added.

## 3. Grant SQL result (live intel and disposable intel_ident_test)

- Disposable test: intel_ident_test was created as an empty database and loaded with a schema-only dump of intel (createdb -T intel failed: 2 active sessions). identity_roles.sql ran with ON_ERROR_STOP=1 and committed. Verification query returned 0 rows of missing or extra grants.
- Negative control on disposable: an extra grant (DELETE on alerts to intel_g_scheduler) was reported as 'extra | intel_g_scheduler | alerts | DELETE'. A re-run of identity_roles.sql removed it, and verification returned 0 rows.
- Idempotence: a second run on the disposable database produced the same state with no errors.
- Live intel: identity_roles.sql ran with ON_ERROR_STOP=1 and COMMIT. The only messages were NOTICEs that authenticator was already a member of 4 of the group roles (expected on re-run). Verification query returned 0 rows of missing or extra grants. 8 roles intel_g_* exist, each nologin, noinherit, no createdb, createrole, superuser, bypassrls or replication, and member of authenticator.
- Scratch database intel_ident_test was dropped after testing.

## 4. Live DB-level denial matrix (PostgREST, unix socket, status codes)

Tokens: HS256 JWTs minted in-process with the local JWT secret (value never printed), role claim = group role, lifetime 1 day. The requests went to the existing tjrhq-local-rest-postgrest.service over /run/tjrhq-local-rest/postgrest.sock. Writes were empty-batch inserts (POST []) and no-match updates/deletes (filter 'and=(c.is.null,c.not.is.null)' matches no row). No row changed. Secret and tokens were not printed.

Summary:

- Each group SELECT on its own tables: 200, except intelligence_products_current for scheduler and model-router: 403 (A2).
- Each group INSERT [] on its write tables: 201. UPDATE no-match: 204. DELETE no-match: 403 (no DELETE granted anywhere).
- Each group INSERT/UPDATE on its read-only tables: 403. The two security_invoker views return 500 on write (A8).
- Each group GET on every table outside its scope: 403 (xo-bot 35, scheduler 14, model-router 29, context 35, ops 41, human-systems 42, mission 42, tts 42).
- Each group INSERT on a foreign table: 403. RPC get_db_size_bytes: 403 (no EXECUTE). Non-existent RPC: 404.
- DDL, by SET ROLE in a rolled-back transaction: CREATE TABLE on public: 'permission denied for schema public' (xo-bot, scheduler). ALTER TABLE, DROP TABLE and CREATE INDEX on alerts: 'must be owner of table alerts' (model-router, tts, ops). No DDL was committed.
- intel_read: GET alerts 200, POST [] alerts 403 (unchanged behaviour). intel_app: GET alerts 200 (unchanged). anon (no token): 401. Forged role claim intel_g_nope: 401.

Full matrix (raw output of matrix.py, columns: role, operation, status):

```
CHECK	intel_read GET alerts	200
CHECK	intel_read POST alerts []	403
CHECK	intel_app GET alerts	200
CHECK	anon GET alerts (no token)	401
CHECK	bogus role claim intel_g_nope GET alerts	401
intel_g_xo_bot	SELECT alerts	200
intel_g_xo_bot	SELECT downdetector_baseline_history	200
intel_g_xo_bot	SELECT downdetector_learned_thresholds	200
intel_g_xo_bot	SELECT intelligence_briefs	200
intel_g_xo_bot	SELECT intelligence_events	200
intel_g_xo_bot	SELECT intelligence_source_health	200
intel_g_xo_bot	SELECT intelligence_source_registry	200
intel_g_xo_bot	SELECT ori_source_documents	200
intel_g_xo_bot	INSERT [] alerts	201
intel_g_xo_bot	UPDATE no-match alerts	204
intel_g_xo_bot	DELETE no-match alerts	403
intel_g_xo_bot	INSERT [] downdetector_baseline_history	201
intel_g_xo_bot	UPDATE no-match downdetector_baseline_history	204
intel_g_xo_bot	DELETE no-match downdetector_baseline_history	403
intel_g_xo_bot	INSERT [] downdetector_learned_thresholds	201
intel_g_xo_bot	UPDATE no-match downdetector_learned_thresholds	204
intel_g_xo_bot	DELETE no-match downdetector_learned_thresholds	403
intel_g_xo_bot	INSERT [] intelligence_briefs	201
intel_g_xo_bot	UPDATE no-match intelligence_briefs	204
intel_g_xo_bot	DELETE no-match intelligence_briefs	403
intel_g_xo_bot	INSERT [] intelligence_events	201
intel_g_xo_bot	UPDATE no-match intelligence_events	204
intel_g_xo_bot	DELETE no-match intelligence_events	403
intel_g_xo_bot	INSERT [] intelligence_source_health	201
intel_g_xo_bot	UPDATE no-match intelligence_source_health	204
intel_g_xo_bot	DELETE no-match intelligence_source_health	403
intel_g_xo_bot	INSERT [] intelligence_source_registry	201
intel_g_xo_bot	UPDATE no-match intelligence_source_registry	204
intel_g_xo_bot	DELETE no-match intelligence_source_registry	403
intel_g_xo_bot	INSERT [] ori_source_documents	201
intel_g_xo_bot	UPDATE no-match ori_source_documents	204
intel_g_xo_bot	DELETE no-match ori_source_documents	403
intel_g_xo_bot	GET outside-scope tables (35)	403x35
intel_g_xo_bot	INSERT [] foreign alert_silences	403
intel_g_xo_bot	RPC get_db_size_bytes (no EXECUTE)	403
intel_g_xo_bot	RPC nonexistent ddl-like	404
intel_g_scheduler	SELECT alert_silences	200
intel_g_scheduler	SELECT alert_sources	200
intel_g_scheduler	SELECT alerts	200
intel_g_scheduler	SELECT brief_lessons_learned	200
intel_g_scheduler	SELECT captains_daily_briefs	200
intel_g_scheduler	SELECT content_signals	200
intel_g_scheduler	SELECT downdetector_baseline_history	200
intel_g_scheduler	SELECT downdetector_learned_thresholds	200
intel_g_scheduler	SELECT emergency_alert_feed_state	200
intel_g_scheduler	SELECT emergency_alert_source_integrity	200
intel_g_scheduler	SELECT emergency_alert_summary_state	200
intel_g_scheduler	SELECT external_fetch_usage	200
intel_g_scheduler	SELECT incident_alert_sends	200
intel_g_scheduler	SELECT incident_alert_state	200
intel_g_scheduler	SELECT intelligence_briefs	200
intel_g_scheduler	SELECT intelligence_delivery_attempts	200
intel_g_scheduler	SELECT intelligence_events	200
intel_g_scheduler	SELECT intelligence_product_refreshes	200
intel_g_scheduler	SELECT intelligence_products	200
intel_g_scheduler	SELECT intelligence_products_current	403
intel_g_scheduler	SELECT intelligence_source_health	200
intel_g_scheduler	SELECT intelligence_source_health_latest	200
intel_g_scheduler	SELECT intelligence_source_registry	200
intel_g_scheduler	SELECT ori_source_documents	200
intel_g_scheduler	SELECT signal_corroboration	200
intel_g_scheduler	SELECT signal_escalation_history	200
intel_g_scheduler	SELECT source_reliability_snapshot	200
intel_g_scheduler	SELECT watchlist_items	200
intel_g_scheduler	SELECT watchlist_tracking	200
intel_g_scheduler	INSERT [] alert_silences	201
intel_g_scheduler	UPDATE no-match alert_silences	204
intel_g_scheduler	DELETE no-match alert_silences	403
intel_g_scheduler	INSERT [] alert_sources	201
intel_g_scheduler	UPDATE no-match alert_sources	204
intel_g_scheduler	DELETE no-match alert_sources	403
intel_g_scheduler	INSERT [] alerts	201
intel_g_scheduler	UPDATE no-match alerts	204
intel_g_scheduler	DELETE no-match alerts	403
intel_g_scheduler	INSERT [] brief_lessons_learned	201
intel_g_scheduler	UPDATE no-match brief_lessons_learned	204
intel_g_scheduler	DELETE no-match brief_lessons_learned	403
intel_g_scheduler	INSERT [] captains_daily_briefs	201
intel_g_scheduler	UPDATE no-match captains_daily_briefs	204
intel_g_scheduler	DELETE no-match captains_daily_briefs	403
intel_g_scheduler	INSERT [] content_signals (read-only)	403
intel_g_scheduler	UPDATE no-match content_signals (read-only)	403
intel_g_scheduler	DELETE no-match content_signals	403
intel_g_scheduler	INSERT [] downdetector_baseline_history	201
intel_g_scheduler	UPDATE no-match downdetector_baseline_history	204
intel_g_scheduler	DELETE no-match downdetector_baseline_history	403
intel_g_scheduler	INSERT [] downdetector_learned_thresholds	201
intel_g_scheduler	UPDATE no-match downdetector_learned_thresholds	204
intel_g_scheduler	DELETE no-match downdetector_learned_thresholds	403
intel_g_scheduler	INSERT [] emergency_alert_feed_state	201
intel_g_scheduler	UPDATE no-match emergency_alert_feed_state	204
intel_g_scheduler	DELETE no-match emergency_alert_feed_state	403
intel_g_scheduler	INSERT [] emergency_alert_source_integrity	201
intel_g_scheduler	UPDATE no-match emergency_alert_source_integrity	204
intel_g_scheduler	DELETE no-match emergency_alert_source_integrity	403
intel_g_scheduler	INSERT [] emergency_alert_summary_state	201
intel_g_scheduler	UPDATE no-match emergency_alert_summary_state	204
intel_g_scheduler	DELETE no-match emergency_alert_summary_state	403
intel_g_scheduler	INSERT [] external_fetch_usage	201
intel_g_scheduler	UPDATE no-match external_fetch_usage	204
intel_g_scheduler	DELETE no-match external_fetch_usage	403
intel_g_scheduler	INSERT [] incident_alert_sends (read-only)	403
intel_g_scheduler	UPDATE no-match incident_alert_sends (read-only)	403
intel_g_scheduler	DELETE no-match incident_alert_sends	403
intel_g_scheduler	INSERT [] incident_alert_state (read-only)	403
intel_g_scheduler	UPDATE no-match incident_alert_state (read-only)	403
intel_g_scheduler	DELETE no-match incident_alert_state	403
intel_g_scheduler	INSERT [] intelligence_briefs	201
intel_g_scheduler	UPDATE no-match intelligence_briefs	204
intel_g_scheduler	DELETE no-match intelligence_briefs	403
intel_g_scheduler	INSERT [] intelligence_delivery_attempts	201
intel_g_scheduler	UPDATE no-match intelligence_delivery_attempts	204
intel_g_scheduler	DELETE no-match intelligence_delivery_attempts	403
intel_g_scheduler	INSERT [] intelligence_events	201
intel_g_scheduler	UPDATE no-match intelligence_events	204
intel_g_scheduler	DELETE no-match intelligence_events	403
intel_g_scheduler	INSERT [] intelligence_product_refreshes	201
intel_g_scheduler	UPDATE no-match intelligence_product_refreshes	400
intel_g_scheduler	DELETE no-match intelligence_product_refreshes	403
intel_g_scheduler	INSERT [] intelligence_products	201
intel_g_scheduler	UPDATE no-match intelligence_products	204
intel_g_scheduler	DELETE no-match intelligence_products	403
intel_g_scheduler	INSERT [] intelligence_products_current (read-only)	500
intel_g_scheduler	UPDATE no-match intelligence_products_current (read-only)	500
intel_g_scheduler	DELETE no-match intelligence_products_current	500
intel_g_scheduler	INSERT [] intelligence_source_health	201
intel_g_scheduler	UPDATE no-match intelligence_source_health	204
intel_g_scheduler	DELETE no-match intelligence_source_health	403
intel_g_scheduler	INSERT [] intelligence_source_health_latest (read-only)	500
intel_g_scheduler	UPDATE no-match intelligence_source_health_latest (read-only)	500
intel_g_scheduler	DELETE no-match intelligence_source_health_latest	500
intel_g_scheduler	INSERT [] intelligence_source_registry	201
intel_g_scheduler	UPDATE no-match intelligence_source_registry	204
intel_g_scheduler	DELETE no-match intelligence_source_registry	403
intel_g_scheduler	INSERT [] ori_source_documents	201
intel_g_scheduler	UPDATE no-match ori_source_documents	204
intel_g_scheduler	DELETE no-match ori_source_documents	403
intel_g_scheduler	INSERT [] signal_corroboration	201
intel_g_scheduler	UPDATE no-match signal_corroboration	204
intel_g_scheduler	DELETE no-match signal_corroboration	403
intel_g_scheduler	INSERT [] signal_escalation_history	201
intel_g_scheduler	UPDATE no-match signal_escalation_history	204
intel_g_scheduler	DELETE no-match signal_escalation_history	403
intel_g_scheduler	INSERT [] source_reliability_snapshot	201
intel_g_scheduler	UPDATE no-match source_reliability_snapshot	204
intel_g_scheduler	DELETE no-match source_reliability_snapshot	403
intel_g_scheduler	INSERT [] watchlist_items	201
intel_g_scheduler	UPDATE no-match watchlist_items	204
intel_g_scheduler	DELETE no-match watchlist_items	403
intel_g_scheduler	INSERT [] watchlist_tracking	201
intel_g_scheduler	UPDATE no-match watchlist_tracking	204
intel_g_scheduler	DELETE no-match watchlist_tracking	403
intel_g_scheduler	GET outside-scope tables (14)	403x14
intel_g_scheduler	INSERT [] foreign alert_sites	403
intel_g_scheduler	RPC get_db_size_bytes (no EXECUTE)	403
intel_g_scheduler	RPC nonexistent ddl-like	404
intel_g_model_router	SELECT alerts	200
intel_g_model_router	SELECT captains_daily_briefs	200
intel_g_model_router	SELECT downdetector_baseline_history	200
intel_g_model_router	SELECT downdetector_learned_thresholds	200
intel_g_model_router	SELECT intelligence_briefs	200
intel_g_model_router	SELECT intelligence_delivery_attempts	200
intel_g_model_router	SELECT intelligence_events	200
intel_g_model_router	SELECT intelligence_product_refreshes	200
intel_g_model_router	SELECT intelligence_products	200
intel_g_model_router	SELECT intelligence_products_current	403
intel_g_model_router	SELECT intelligence_source_health	200
intel_g_model_router	SELECT intelligence_source_health_latest	200
intel_g_model_router	SELECT intelligence_source_registry	200
intel_g_model_router	SELECT ori_source_documents	200
intel_g_model_router	INSERT [] alerts	201
intel_g_model_router	UPDATE no-match alerts	204
intel_g_model_router	DELETE no-match alerts	403
intel_g_model_router	INSERT [] captains_daily_briefs	201
intel_g_model_router	UPDATE no-match captains_daily_briefs	204
intel_g_model_router	DELETE no-match captains_daily_briefs	403
intel_g_model_router	INSERT [] downdetector_baseline_history	201
intel_g_model_router	UPDATE no-match downdetector_baseline_history	204
intel_g_model_router	DELETE no-match downdetector_baseline_history	403
intel_g_model_router	INSERT [] downdetector_learned_thresholds	201
intel_g_model_router	UPDATE no-match downdetector_learned_thresholds	204
intel_g_model_router	DELETE no-match downdetector_learned_thresholds	403
intel_g_model_router	INSERT [] intelligence_briefs	201
intel_g_model_router	UPDATE no-match intelligence_briefs	204
intel_g_model_router	DELETE no-match intelligence_briefs	403
intel_g_model_router	INSERT [] intelligence_delivery_attempts	201
intel_g_model_router	UPDATE no-match intelligence_delivery_attempts	204
intel_g_model_router	DELETE no-match intelligence_delivery_attempts	403
intel_g_model_router	INSERT [] intelligence_events	201
intel_g_model_router	UPDATE no-match intelligence_events	204
intel_g_model_router	DELETE no-match intelligence_events	403
intel_g_model_router	INSERT [] intelligence_product_refreshes	201
intel_g_model_router	UPDATE no-match intelligence_product_refreshes	400
intel_g_model_router	DELETE no-match intelligence_product_refreshes	403
intel_g_model_router	INSERT [] intelligence_products	201
intel_g_model_router	UPDATE no-match intelligence_products	204
intel_g_model_router	DELETE no-match intelligence_products	403
intel_g_model_router	INSERT [] intelligence_products_current (read-only)	500
intel_g_model_router	UPDATE no-match intelligence_products_current (read-only)	500
intel_g_model_router	DELETE no-match intelligence_products_current	500
intel_g_model_router	INSERT [] intelligence_source_health	201
intel_g_model_router	UPDATE no-match intelligence_source_health	204
intel_g_model_router	DELETE no-match intelligence_source_health	403
intel_g_model_router	INSERT [] intelligence_source_health_latest (read-only)	500
intel_g_model_router	UPDATE no-match intelligence_source_health_latest (read-only)	500
intel_g_model_router	DELETE no-match intelligence_source_health_latest	500
intel_g_model_router	INSERT [] intelligence_source_registry	201
intel_g_model_router	UPDATE no-match intelligence_source_registry	204
intel_g_model_router	DELETE no-match intelligence_source_registry	403
intel_g_model_router	INSERT [] ori_source_documents	201
intel_g_model_router	UPDATE no-match ori_source_documents	204
intel_g_model_router	DELETE no-match ori_source_documents	403
intel_g_model_router	GET outside-scope tables (29)	403x29
intel_g_model_router	INSERT [] foreign alert_silences	403
intel_g_model_router	RPC get_db_size_bytes (no EXECUTE)	403
intel_g_model_router	RPC nonexistent ddl-like	404
intel_g_context	SELECT alerts	200
intel_g_context	SELECT downdetector_baseline_history	200
intel_g_context	SELECT downdetector_learned_thresholds	200
intel_g_context	SELECT intelligence_briefs	200
intel_g_context	SELECT intelligence_events	200
intel_g_context	SELECT intelligence_source_health	200
intel_g_context	SELECT intelligence_source_registry	200
intel_g_context	SELECT ori_source_documents	200
intel_g_context	INSERT [] alerts	201
intel_g_context	UPDATE no-match alerts	204
intel_g_context	DELETE no-match alerts	403
intel_g_context	INSERT [] downdetector_baseline_history	201
intel_g_context	UPDATE no-match downdetector_baseline_history	204
intel_g_context	DELETE no-match downdetector_baseline_history	403
intel_g_context	INSERT [] downdetector_learned_thresholds	201
intel_g_context	UPDATE no-match downdetector_learned_thresholds	204
intel_g_context	DELETE no-match downdetector_learned_thresholds	403
intel_g_context	INSERT [] intelligence_briefs	201
intel_g_context	UPDATE no-match intelligence_briefs	204
intel_g_context	DELETE no-match intelligence_briefs	403
intel_g_context	INSERT [] intelligence_events	201
intel_g_context	UPDATE no-match intelligence_events	204
intel_g_context	DELETE no-match intelligence_events	403
intel_g_context	INSERT [] intelligence_source_health	201
intel_g_context	UPDATE no-match intelligence_source_health	204
intel_g_context	DELETE no-match intelligence_source_health	403
intel_g_context	INSERT [] intelligence_source_registry	201
intel_g_context	UPDATE no-match intelligence_source_registry	204
intel_g_context	DELETE no-match intelligence_source_registry	403
intel_g_context	INSERT [] ori_source_documents	201
intel_g_context	UPDATE no-match ori_source_documents	204
intel_g_context	DELETE no-match ori_source_documents	403
intel_g_context	GET outside-scope tables (35)	403x35
intel_g_context	INSERT [] foreign alert_silences	403
intel_g_context	RPC get_db_size_bytes (no EXECUTE)	403
intel_g_context	RPC nonexistent ddl-like	404
intel_g_ops	SELECT alerts	200
intel_g_ops	SELECT intelligence_briefs	200
intel_g_ops	INSERT [] alerts	201
intel_g_ops	UPDATE no-match alerts	204
intel_g_ops	DELETE no-match alerts	403
intel_g_ops	INSERT [] intelligence_briefs	201
intel_g_ops	UPDATE no-match intelligence_briefs	204
intel_g_ops	DELETE no-match intelligence_briefs	403
intel_g_ops	GET outside-scope tables (41)	403x41
intel_g_ops	INSERT [] foreign alert_silences	403
intel_g_ops	RPC get_db_size_bytes (no EXECUTE)	403
intel_g_ops	RPC nonexistent ddl-like	404
intel_g_human_systems	SELECT intelligence_events	200
intel_g_human_systems	INSERT [] intelligence_events	201
intel_g_human_systems	UPDATE no-match intelligence_events	204
intel_g_human_systems	DELETE no-match intelligence_events	403
intel_g_human_systems	GET outside-scope tables (42)	403x42
intel_g_human_systems	INSERT [] foreign alert_silences	403
intel_g_human_systems	RPC get_db_size_bytes (no EXECUTE)	403
intel_g_human_systems	RPC nonexistent ddl-like	404
intel_g_mission	SELECT alerts	200
intel_g_mission	INSERT [] alerts	201
intel_g_mission	UPDATE no-match alerts	204
intel_g_mission	DELETE no-match alerts	403
intel_g_mission	GET outside-scope tables (42)	403x42
intel_g_mission	INSERT [] foreign alert_silences	403
intel_g_mission	RPC get_db_size_bytes (no EXECUTE)	403
intel_g_mission	RPC nonexistent ddl-like	404
intel_g_tts	SELECT alerts	200
intel_g_tts	INSERT [] alerts	201
intel_g_tts	UPDATE no-match alerts	204
intel_g_tts	DELETE no-match alerts	403
intel_g_tts	GET outside-scope tables (42)	403x42
intel_g_tts	INSERT [] foreign alert_silences	403
intel_g_tts	RPC get_db_size_bytes (no EXECUTE)	403
intel_g_tts	RPC nonexistent ddl-like	404
```
