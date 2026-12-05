-- Generated from a schema-only dump of the live database by build_schema (see README). Do not edit by hand.
SET check_function_bodies = false;
--
-- PostgreSQL database dump
--


-- Dumped from database version 17.12 (Debian 17.12-1.pgdg12+1)
-- Dumped by pg_dump version 17.12 (Debian 17.12-1.pgdg12+1)


--
-- Name: public; Type: SCHEMA; Schema: -; Owner: -
--



--
-- Name: SCHEMA public; Type: COMMENT; Schema: -; Owner: -
--



--
-- Name: bulk_update_signal_scores(jsonb); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.bulk_update_signal_scores(p_rows jsonb) RETURNS integer
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog', 'public'
    AS $$
declare
  updated integer;
begin
  update intelligence_events ie
  set osint_confidence_level = coalesce(r.osint_confidence_level, ie.osint_confidence_level),
      criticality_score      = coalesce(r.criticality_score, ie.criticality_score),
      rank_score             = coalesce(r.rank_score, ie.rank_score)
  from jsonb_to_recordset(p_rows) as r(
    event_id uuid,
    osint_confidence_level text,
    criticality_score numeric,
    rank_score numeric
  )
  where ie.event_id = r.event_id
    and (ie.osint_confidence_level, ie.criticality_score, ie.rank_score)
        is distinct from (
          coalesce(r.osint_confidence_level, ie.osint_confidence_level),
          coalesce(r.criticality_score, ie.criticality_score),
          coalesce(r.rank_score, ie.rank_score)
        );
  get diagnostics updated = row_count;
  return updated;
end;
$$;


--
-- Name: count_uncorroborated_events(timestamp with time zone); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.count_uncorroborated_events(p_since timestamp with time zone) RETURNS bigint
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog', 'public'
    AS $$
  select count(*)
  from intelligence_events ie
  where ie.suppressed = false
    and ie.collected_at >= p_since
    and not exists (
      select 1 from signal_corroboration sc where sc.signal_id = ie.event_id
    );
$$;


--
-- Name: external_fetch_try_increment(text, date, date, integer); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.external_fetch_try_increment(p_provider text, p_billing_cycle_start date, p_billing_cycle_end date, p_ceiling integer) RETURNS TABLE(allowed boolean, result_call_count integer)
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'public'
    AS $$
declare
  v_count integer;
begin
  insert into external_fetch_usage (provider, billing_cycle_start, billing_cycle_end, call_count)
  values (p_provider, p_billing_cycle_start, p_billing_cycle_end, 0)
  on conflict (provider, billing_cycle_start) do nothing;

  select ef.call_count into v_count
  from external_fetch_usage ef
  where ef.provider = p_provider and ef.billing_cycle_start = p_billing_cycle_start
  for update;

  if v_count >= p_ceiling then
    return query select false, v_count;
    return;
  end if;

  update external_fetch_usage ef
  set call_count = ef.call_count + 1, updated_at = now()
  where ef.provider = p_provider and ef.billing_cycle_start = p_billing_cycle_start
  returning ef.call_count into v_count;

  return query select true, v_count;
end;
$$;


--
-- Name: FUNCTION external_fetch_try_increment(p_provider text, p_billing_cycle_start date, p_billing_cycle_end date, p_ceiling integer); Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON FUNCTION public.external_fetch_try_increment(p_provider text, p_billing_cycle_start date, p_billing_cycle_end date, p_ceiling integer) IS 'Atomic check-and-increment for external_fetch_usage. Returns exactly one row: allowed=false (call_count unchanged) if call_count >= p_ceiling for the given (provider, billing_cycle_start); otherwise increments and returns allowed=true, result_call_count=new count. Row-locked to be race-safe under concurrent callers.';


--
-- Name: get_db_size_bytes(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_db_size_bytes() RETURNS bigint
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO ''
    AS $$
  select pg_catalog.pg_database_size(pg_catalog.current_database());
$$;


--
-- Name: intelligence_delivery_attempts_guard(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.intelligence_delivery_attempts_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
declare
    oc jsonb;
    nc jsonb;
begin
    if tg_op = 'DELETE' then
        raise exception 'intelligence_delivery_attempts is append-only (DELETE refused)' using errcode = 'integrity_constraint_violation';
    end if;
    if (new.attempt_id, new.brief_table, new.brief_id, new.channel, new.content_hash, new.kind, new.attempt_no, new.chunks_total,
        new.planned_chunks, new.supersedes_attempt_id, new.authorised_by, new.started_at)
       is distinct from
       (old.attempt_id, old.brief_table, old.brief_id, old.channel, old.content_hash, old.kind, old.attempt_no, old.chunks_total,
        old.planned_chunks, old.supersedes_attempt_id, old.authorised_by, old.started_at) then
        raise exception 'intelligence_delivery_attempts: identity columns are immutable' using errcode = 'integrity_constraint_violation';
    end if;
    if old.state = 'finished' then
        if new.state <> 'finished' or new.finished_at is distinct from old.finished_at then
            raise exception 'intelligence_delivery_attempts: a finished attempt cannot be reopened' using errcode = 'integrity_constraint_violation';
        end if;
        if new.outcome is distinct from old.outcome and not (
               (old.outcome = 'UNKNOWN'     and new.outcome in ('UNCONFIRMED', 'PARTIAL', 'CONFIRMED'))
            or (old.outcome = 'UNCONFIRMED' and new.outcome in ('PARTIAL', 'CONFIRMED'))
            or (old.outcome = 'PARTIAL'     and new.outcome = 'CONFIRMED')) then
            raise exception 'intelligence_delivery_attempts: outcome % -> % is not a permitted forward transition', old.outcome, new.outcome
                using errcode = 'integrity_constraint_violation';
        end if;
    end if;
    if old.state = 'finished' and new.reason is distinct from old.reason
       and (old.reason is not null and (new.reason is null or left(new.reason, length(old.reason)) <> old.reason)) then
        raise exception 'intelligence_delivery_attempts: the reason of a finished attempt can only be appended to' using errcode = 'integrity_constraint_violation';
    end if;
    if jsonb_array_length(new.chunks) < jsonb_array_length(old.chunks) then
        raise exception 'intelligence_delivery_attempts: chunk history cannot shrink' using errcode = 'integrity_constraint_violation';
    end if;
    for oc in select e from jsonb_array_elements(old.chunks) e where e ->> 'state' = 'CONFIRMED' loop
        select e into nc from jsonb_array_elements(new.chunks) e
         where (e ->> 'index') = (oc ->> 'index') and e ->> 'state' = 'CONFIRMED'
           and (e ->> 'message_id') is not distinct from (oc ->> 'message_id') limit 1;
        if nc is null then
            raise exception 'intelligence_delivery_attempts: a CONFIRMED chunk cannot be altered or removed' using errcode = 'integrity_constraint_violation';
        end if;
    end loop;
    return new;
end $$;


--
-- Name: intelligence_delivery_attempts_no_truncate(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.intelligence_delivery_attempts_no_truncate() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
begin
    raise exception 'intelligence_delivery_attempts is append-only (TRUNCATE refused)' using errcode = 'integrity_constraint_violation';
end $$;


--
-- Name: intelligence_history_append_only(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.intelligence_history_append_only() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
begin
    raise exception '% is append-only (% refused)', tg_table_name, tg_op using errcode = 'integrity_constraint_violation';
end $$;


--
-- Name: intelligence_products_archive(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.intelligence_products_archive() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
begin
    insert into public.intelligence_products_revisions (
        archive_reason, source_id, product_key, generated_for, as_of, title, summary, sections, exceptions, body_md, created_at,
        generation_seq, reporting_date, reporting_date_basis, cadence, cadence_basis, content_hash, input_watermark,
        supersedes_id, change_summary, writer_version)
    values (lower(tg_op), old.id, old.product_key, old.generated_for, old.as_of, old.title, old.summary, old.sections,
        old.exceptions, old.body_md, old.created_at, old.generation_seq, old.reporting_date, old.reporting_date_basis,
        old.cadence, old.cadence_basis, old.content_hash, old.input_watermark, old.supersedes_id, old.change_summary,
        old.writer_version);
    if tg_op = 'DELETE' then return old; end if;
    return new;
end $$;


--
-- Name: intelligence_products_legacy_fill(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.intelligence_products_legacy_fill() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
declare
    legacy boolean;
begin
    if tg_op = 'INSERT' then
        legacy := coalesce(new.writer_version, 1) = 1;
    else
        legacy := new.change_summary is not distinct from old.change_summary
              and (new.as_of, new.title, new.summary, new.sections, new.exceptions, new.body_md)
                  is distinct from (old.as_of, old.title, old.summary, old.sections, old.exceptions, old.body_md);
    end if;
    if legacy then
        new.reporting_date       := (new.as_of at time zone 'Australia/Melbourne')::date;
        new.reporting_date_basis := 'as_of_melbourne_date';
        new.cadence              := 'unknown';
        new.cadence_basis        := 'legacy_unknown';
        new.content_hash         := null;
        new.input_watermark      := null;
        new.supersedes_id        := null;
        new.change_summary       := null;
        new.writer_version       := 1;
        if tg_op = 'UPDATE' and (new.title, new.summary, new.sections, new.exceptions, new.body_md)
                                is distinct from (old.title, old.summary, old.sections, old.exceptions, old.body_md) then
            new.generation_seq := old.generation_seq + 1;
        end if;
    end if;
    return new;
end $$;


--
-- Name: prune_intelligence_source_health(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.prune_intelligence_source_health() RETURNS void
    LANGUAGE sql SECURITY DEFINER
    SET search_path TO 'public'
    AS $$
  delete from public.intelligence_source_health
  where checked_at < now() - interval '30 days';
$$;


--
-- Name: set_intelligence_notes_updated_at(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.set_intelligence_notes_updated_at() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'public'
    AS $$
BEGIN
  NEW.updated_at = now();
  RETURN NEW;
END;
$$;




--
-- Name: alert_silences; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alert_silences (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    reason text NOT NULL,
    starts_at timestamp with time zone DEFAULT now() NOT NULL,
    ends_at timestamp with time zone NOT NULL,
    match_jurisdiction text,
    match_alert_type text,
    match_severity text,
    match_source_key text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT alert_silences_check CHECK ((ends_at > starts_at)),
    CONSTRAINT alert_silences_reason_check CHECK ((length(TRIM(BOTH FROM reason)) > 0))
);


--
-- Name: TABLE alert_silences; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.alert_silences IS 'Time-bounded suppression rules (core/platform/alert_silences.py). A silence matches an alert when every non-null match_* column equals the alert''s corresponding field; all-null matches everything (a deliberate full-mute window). Always has a required reason and end time — no open-ended/permanent silences, same discipline as Prometheus Alertmanager''s own silences.';


--
-- Name: alert_sites; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alert_sites (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    site_type text NOT NULL,
    name text NOT NULL,
    classification text,
    address text NOT NULL,
    suburb text NOT NULL,
    state text NOT NULL,
    postcode text NOT NULL,
    priority text NOT NULL,
    latitude double precision,
    longitude double precision,
    geocode_quality text DEFAULT 'none'::text NOT NULL,
    geocode_source text,
    active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT alert_sites_geocode_quality_check CHECK ((geocode_quality = ANY (ARRAY['address'::text, 'street'::text, 'suburb'::text, 'postcode'::text, 'none'::text]))),
    CONSTRAINT alert_sites_postcode_check CHECK ((postcode ~ '^[0-9]{4}$'::text)),
    CONSTRAINT alert_sites_priority_check CHECK ((priority = ANY (ARRAY['Tier 1'::text, 'Tier 2'::text, 'Tier 3'::text]))),
    CONSTRAINT alert_sites_site_type_check CHECK ((site_type = ANY (ARRAY['Branch'::text, 'Business Centre'::text, 'Specialist Hub'::text, 'Business Cash Hub'::text, 'ANZ Home'::text, 'Kiosk'::text, 'Office'::text, 'Other'::text]))),
    CONSTRAINT alert_sites_state_check CHECK ((state = ANY (ARRAY['NSW'::text, 'VIC'::text, 'QLD'::text, 'WA'::text, 'SA'::text, 'TAS'::text, 'NT'::text, 'ACT'::text])))
);


--
-- Name: TABLE alert_sites; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.alert_sites IS 'Own-site register for the Emergency Alert Hub. geocode_quality: address > street > suburb > postcode > none. Matching treats suburb/postcode centroids as coarse, never exact.';


--
-- Name: alert_sources; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alert_sources (
    source_key text NOT NULL,
    jurisdiction text NOT NULL,
    source_name text NOT NULL,
    source_type text NOT NULL,
    base_url text NOT NULL,
    feed_url text,
    active boolean DEFAULT true NOT NULL,
    fetch_interval_minutes integer NOT NULL,
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT alert_sources_jurisdiction_check CHECK ((jurisdiction = ANY (ARRAY['NSW'::text, 'VIC'::text, 'QLD'::text, 'WA'::text, 'SA'::text, 'TAS'::text, 'NT'::text, 'ACT'::text]))),
    CONSTRAINT alert_sources_source_type_check CHECK ((source_type = ANY (ARRAY['geojson'::text, 'json'::text, 'atom_cap'::text, 'georss'::text, 'scrape'::text])))
);


--
-- Name: TABLE alert_sources; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.alert_sources IS 'Explicit Tier 1 allowlist for the Emergency Alert Hub, one row per official AU state/territory/national source. Editable allowlist per the source brief — enable/disable via `active`, same soft-delete convention as domain_registry.active (migrations 0112/0117).';


--
-- Name: alerts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alerts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_key text NOT NULL,
    jurisdiction text NOT NULL,
    alert_type text DEFAULT 'other'::text NOT NULL,
    severity text DEFAULT 'unknown'::text NOT NULL,
    headline text NOT NULL,
    description text,
    location text,
    issued_at timestamp with time zone,
    updated_at_src timestamp with time zone,
    expiry timestamp with time zone,
    status text DEFAULT 'new'::text NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    canonical_url text,
    raw_text text,
    event_key text NOT NULL,
    latitude double precision,
    longitude double precision,
    first_seen_at timestamp with time zone DEFAULT now() NOT NULL,
    last_seen_at timestamp with time zone DEFAULT now() NOT NULL,
    emergency_email_sent_at timestamp with time zone,
    emergency_email_failed_at timestamp with time zone,
    emergency_email_failure_reason text,
    emergency_email_tier text,
    emergency_email_hash text,
    emergency_email_last_at timestamp with time zone,
    emergency_email_lifted_at timestamp with time zone,
    cap_urgency text,
    cap_certainty text,
    cap_severity text,
    cap_event text,
    CONSTRAINT alerts_alert_type_check CHECK ((alert_type = ANY (ARRAY['bushfire'::text, 'flood'::text, 'storm'::text, 'cyclone'::text, 'heatwave'::text, 'hazard_reduction'::text, 'structure_fire'::text, 'severe_weather'::text, 'tsunami'::text, 'thunderstorm_asthma'::text, 'other'::text]))),
    CONSTRAINT alerts_severity_check CHECK ((severity = ANY (ARRAY['emergency_warning'::text, 'watch_and_act'::text, 'advice'::text, 'unknown'::text]))),
    CONSTRAINT alerts_status_check CHECK ((status = ANY (ARRAY['new'::text, 'active'::text, 'updated'::text, 'superseded'::text, 'expired'::text, 'inactive'::text, 'errored'::text])))
);


--
-- Name: TABLE alerts; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.alerts IS 'Canonical Tier 1 emergency alert record. Dedup: canonical_url first (unique, nulls allowed for sources with no per-item URL), then (source_key, event_key). Lifecycle: new -> active -> updated -> superseded/expired -> inactive, or errored.';


--
-- Name: COLUMN alerts.emergency_email_sent_at; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.alerts.emergency_email_sent_at IS 'Set once an Emergency Warning-severity email notification has been sent for this alert (intelligence/emergency_alerts.py, core/notifications/resend_email.py). Persistent dedupe — survives job restarts, unlike an in-memory Map. Null means never notified.';


--
-- Name: COLUMN alerts.emergency_email_failed_at; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.alerts.emergency_email_failed_at IS 'Time of the most recent failed emergency email send for this alert (intelligence/emergency_alerts.py). Ignored once emergency_email_sent_at is set. Retried each run until emergency_email_sent_at is set.';


--
-- Name: COLUMN alerts.emergency_email_failure_reason; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.alerts.emergency_email_failure_reason IS 'Short reason the most recent emergency email send failed (e.g. "Resend rejected the send: HTTP 403 ..."). Ignored once emergency_email_sent_at is set.';


--
-- Name: COLUMN alerts.emergency_email_tier; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.alerts.emergency_email_tier IS 'Severity of the alert when it was last emailed (emergency_warning / watch_and_act / unknown for BOM high attention).';


--
-- Name: COLUMN alerts.emergency_email_hash; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.alerts.emergency_email_hash IS 'Fingerprint of headline+location+description at the last email; a different value means the wording changed.';


--
-- Name: COLUMN alerts.emergency_email_last_at; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.alerts.emergency_email_last_at IS 'When the last email (initial or update) went out; throttles update emails.';


--
-- Name: COLUMN alerts.emergency_email_lifted_at; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.alerts.emergency_email_lifted_at IS 'Set once the [LIFTED] notice has been sent (or silently, for alerts that predate this migration).';


--
-- Name: COLUMN alerts.cap_urgency; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.alerts.cap_urgency IS 'CAP <urgency> as given by the source (sa_cfs, vic_emergency warnings only; NULL elsewhere). Stored by default; set EMERGENCY_ALERTS_CAP_FIELDS=0 to stop writing it (only for a database without this column).';


--
-- Name: COLUMN alerts.cap_certainty; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.alerts.cap_certainty IS 'CAP <certainty> as given by the source (sa_cfs, vic_emergency warnings only; NULL elsewhere).';


--
-- Name: COLUMN alerts.cap_severity; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.alerts.cap_severity IS 'CAP <severity> as given by the source (sa_cfs, vic_emergency warnings only; NULL elsewhere). Often literally ''Unknown'' on SA CFS. Not the same thing as alerts.severity (the AWS tier).';


--
-- Name: COLUMN alerts.cap_event; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.alerts.cap_event IS 'CAP <event> as given by the source (sa_cfs, vic_emergency warnings only; NULL elsewhere).';


--
-- Name: brief_lessons_learned; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.brief_lessons_learned (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    brief_id uuid NOT NULL,
    lesson_text text NOT NULL,
    category text,
    recorded_by text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT brief_lessons_learned_category_check CHECK ((category = ANY (ARRAY['assumption'::text, 'surprise'::text, 'methodology_change'::text, 'other'::text])))
);


--
-- Name: TABLE brief_lessons_learned; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.brief_lessons_learned IS 'Phase A learning loop: Intelligence-Lead lessons captured against a published brief.';


--
-- Name: captains_daily_briefs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.captains_daily_briefs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    brief_type text NOT NULL,
    generated_at timestamp with time zone DEFAULT now() NOT NULL,
    brief_date date DEFAULT CURRENT_DATE NOT NULL,
    brief_text text NOT NULL,
    signals_count integer DEFAULT 0,
    health_snapshot jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    evidence_window_hours integer,
    collection_caveat text,
    production_status text,
    production_status_reasons jsonb,
    telegram_status text,
    telegram_at timestamp with time zone,
    delivery_disclosure text,
    CONSTRAINT captains_briefs_production_status_chk CHECK (((production_status IS NULL) OR (production_status = ANY (ARRAY['NORMAL'::text, 'DEGRADED'::text, 'FAILED'::text])))),
    CONSTRAINT captains_briefs_rollup_chk CHECK (((telegram_status IS NOT NULL) OR ((telegram_at IS NULL) AND (delivery_disclosure IS NULL)))),
    CONSTRAINT captains_briefs_telegram_status_chk CHECK (((telegram_status IS NULL) OR (telegram_status = ANY (ARRAY['CONFIRMED'::text, 'PARTIAL'::text, 'FAILED'::text, 'UNKNOWN'::text, 'UNCONFIRMED'::text])))),
    CONSTRAINT captains_daily_briefs_brief_type_check CHECK ((brief_type = ANY (ARRAY['morning'::text, 'midday'::text, 'eod'::text, 'weekly'::text, 'weekly_debrief'::text])))
);


--
-- Name: COLUMN captains_daily_briefs.evidence_window_hours; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.captains_daily_briefs.evidence_window_hours IS 'Lookback window (hours) actually used to gather signals for this brief. NULL for pre-migration rows and brief types that do not use a signals window (e.g. knowledge_ops).';


--
-- Name: COLUMN captains_daily_briefs.collection_caveat; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.captains_daily_briefs.collection_caveat IS 'Non-null only when the feeding collection job (e.g. intelligence_collection for the morning brief) showed a positive failure/staleness signal as of generation time — never fabricated as healthy when unknown.';


--
-- Name: content_signals; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.content_signals (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    event_id uuid NOT NULL,
    event_id_text text NOT NULL,
    source_name text,
    pillar_key text,
    pillar_name text,
    content_relevance double precision DEFAULT 0.0,
    captain_focus boolean DEFAULT false,
    rank_score double precision DEFAULT 0.0,
    suggested_angle text,
    scored_at timestamp with time zone DEFAULT now(),
    suppressed boolean DEFAULT false,
    raw_title text,
    raw_summary text,
    canonical_url text,
    collected_at timestamp with time zone,
    domain text DEFAULT 'operational'::text NOT NULL,
    CONSTRAINT content_signals_domain_check CHECK ((domain = ANY (ARRAY['health'::text, 'operational'::text])))
);


--
-- Name: TABLE content_signals; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.content_signals IS 'MSN-0202: content scoring overlay on intelligence_events. Asks "should the Captain write about this?" One row per intelligence event that passes content relevance threshold. Title/summary/url read from intelligence_events via event_id_text.';


--
-- Name: COLUMN content_signals.raw_title; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.content_signals.raw_title IS 'MSN-0202: denormalized from intelligence_events for resilient portal display.';


--
-- Name: COLUMN content_signals.raw_summary; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.content_signals.raw_summary IS 'MSN-0202: denormalized from intelligence_events for resilient portal display.';


--
-- Name: COLUMN content_signals.canonical_url; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.content_signals.canonical_url IS 'MSN-0202: denormalized from intelligence_events for resilient portal display.';


--
-- Name: COLUMN content_signals.collected_at; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.content_signals.collected_at IS 'MSN-0202: copied from intelligence_events.collected_at at score time.';


--
-- Name: COLUMN content_signals.domain; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.content_signals.domain IS 'Phase 1C: signal origin — health (from health_insights) or operational (from ORI intelligence_events). Drives the domain toggle in the Communications Workbench.';


--
-- Name: downdetector_baseline_history; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.downdetector_baseline_history (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_name text NOT NULL,
    sector text NOT NULL,
    status text NOT NULL,
    report_count integer,
    observed_at timestamp with time zone DEFAULT now() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT downdetector_baseline_history_sector_check CHECK ((sector = ANY (ARRAY['telecom'::text, 'banking'::text, 'government'::text, 'other'::text, 'energy'::text]))),
    CONSTRAINT downdetector_baseline_history_status_check CHECK ((status = ANY (ARRAY['no_problems'::text, 'possible_problems'::text, 'problems'::text])))
);


--
-- Name: TABLE downdetector_baseline_history; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.downdetector_baseline_history IS 'Every real Downdetector AU fetch (not just push-alert-qualifying ones) logs its parsed status tier + report count here -- the accumulation ledger intelligence/ingestion/downdetector_thresholds.py::recompute_all() reasons over to learn a per-source report-count threshold. report_count is nullable: the adapter''s prose-fallback parse path (page shape changed, aria-label pattern didn''t match) recovers status only, never fabricates a count. See migration 0121.';


--
-- Name: downdetector_learned_thresholds; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.downdetector_learned_thresholds (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_name text NOT NULL,
    sector text NOT NULL,
    threshold_value integer NOT NULL,
    threshold_source text NOT NULL,
    reasoning text,
    history_days_used integer,
    llm_provider text,
    computed_at timestamp with time zone DEFAULT now() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT downdetector_learned_thresholds_sector_check CHECK ((sector = ANY (ARRAY['telecom'::text, 'banking'::text, 'government'::text, 'other'::text, 'energy'::text]))),
    CONSTRAINT downdetector_learned_thresholds_threshold_source_check CHECK ((threshold_source = ANY (ARRAY['bootstrap_default_insufficient_history'::text, 'bootstrap_default_llm_unavailable'::text, 'bootstrap_default_after_llm_reject'::text, 'llm_learned'::text])))
);


--
-- Name: TABLE downdetector_learned_thresholds; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.downdetector_learned_thresholds IS 'Current per-source report-count floor for downdetector_adapter.py''s two-layer push-alert gate, replacing the flat _REPORT_COUNT_FLOOR=150 constant. One row per source, upserted nightly by recompute_all(). threshold_source records HOW the current value was reached (bootstrap default while history accumulates, LLM-learned once >= _MIN_HISTORY_DAYS of real observations exist, or a bootstrap fallback because the LLM was unavailable or its recommendation failed the sanity guard) -- always explicit, never a silent transition. See migration 0121.';


--
-- Name: emergency_alert_feed_state; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.emergency_alert_feed_state (
    source_key text NOT NULL,
    problem text,
    consecutive integer DEFAULT 0 NOT NULL,
    since timestamp with time zone,
    emailed_at timestamp with time zone,
    detail text,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT emergency_alert_feed_state_problem_check CHECK ((problem = ANY (ARRAY['failed'::text, 'stale'::text])))
);


--
-- Name: TABLE emergency_alert_feed_state; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.emergency_alert_feed_state IS 'Whether each alert source is currently down/quiet and whether a [FEED] email has been sent (intelligence/emergency_alerts.py). One row per source_key.';


--
-- Name: emergency_alert_source_integrity; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.emergency_alert_source_integrity (
    source_key text NOT NULL,
    checked_at timestamp with time zone DEFAULT now() NOT NULL,
    status text NOT NULL,
    items_seen integer DEFAULT 0 NOT NULL,
    accepted integer DEFAULT 0 NOT NULL,
    excluded jsonb DEFAULT '{}'::jsonb NOT NULL,
    invalid jsonb DEFAULT '{}'::jsonb NOT NULL,
    unmapped jsonb DEFAULT '{}'::jsonb NOT NULL,
    samples jsonb DEFAULT '{}'::jsonb NOT NULL,
    newest_item_at timestamp with time zone,
    warnings jsonb DEFAULT '[]'::jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT emergency_alert_source_integrity_status_check CHECK ((status = ANY (ARRAY['ok'::text, 'failed'::text])))
);


--
-- Name: TABLE emergency_alert_source_integrity; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.emergency_alert_source_integrity IS 'Latest drop-ledger result per alert source (intelligence/emergency_alerts.py). One row per source_key, overwritten each run.';


--
-- Name: emergency_alert_summary_state; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.emergency_alert_summary_state (
    id integer DEFAULT 1 NOT NULL,
    last_fingerprint text,
    last_sent_at timestamp with time zone,
    CONSTRAINT emergency_alert_summary_state_singleton CHECK ((id = 1))
);


--
-- Name: TABLE emergency_alert_summary_state; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.emergency_alert_summary_state IS 'Single-row state for the hourly Emergency Alert Hub summary email (intelligence/emergency_alert_summary.py). last_fingerprint is a hash of the current active-alert set (id+severity+status); the hourly job only calls the LLM and sends an email when this changes, so an unchanged hour is a cheap DB diff, not an LLM call.';


--
-- Name: external_fetch_usage; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.external_fetch_usage (
    provider text NOT NULL,
    billing_cycle_start date NOT NULL,
    billing_cycle_end date NOT NULL,
    call_count integer DEFAULT 0 NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: TABLE external_fetch_usage; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.external_fetch_usage IS 'Hard-cap usage counters for paid external fetch-path APIs (Firecrawl, Bright Data). One row per (provider, billing_cycle_start); incremented atomically by external_fetch_try_increment() before every real outbound call, success or failure. See intelligence/ingestion/external_fetch_budget.py.';


--
-- Name: incident_alert_sends; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.incident_alert_sends (
    id bigint NOT NULL,
    incident_key text NOT NULL,
    kind text NOT NULL,
    mode text NOT NULL,
    sent_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT incident_alert_sends_kind_check CHECK ((kind = ANY (ARRAY['alert'::text, 'restoration'::text]))),
    CONSTRAINT incident_alert_sends_mode_check CHECK ((mode = ANY (ARRAY['real'::text, 'dry'::text, 'test'::text])))
);


--
-- Name: incident_alert_sends_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.incident_alert_sends_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: incident_alert_sends_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.incident_alert_sends_id_seq OWNED BY public.incident_alert_sends.id;


--
-- Name: incident_alert_state; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.incident_alert_state (
    incident_key text NOT NULL,
    headline text NOT NULL,
    event_ids uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    alerted_at timestamp with time zone,
    restoration_sent_at timestamp with time zone,
    dry_alerted_at timestamp with time zone,
    dry_restoration_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    alert_claimed_at timestamp with time zone,
    alert_claim_token text,
    restoration_claimed_at timestamp with time zone,
    restoration_claim_token text,
    test_sent_at timestamp with time zone,
    test_claimed_at timestamp with time zone,
    test_claim_token text
);


--
-- Name: intelligence_briefs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.intelligence_briefs (
    brief_id uuid DEFAULT gen_random_uuid() NOT NULL,
    generated_at timestamp with time zone DEFAULT now() NOT NULL,
    period_start date NOT NULL,
    period_end date NOT NULL,
    sources_checked integer DEFAULT 0 NOT NULL,
    sources_available integer DEFAULT 0 NOT NULL,
    sources_failed integer DEFAULT 0 NOT NULL,
    sources_stale integer DEFAULT 0 NOT NULL,
    events_evaluated integer DEFAULT 0 NOT NULL,
    events_included integer DEFAULT 0 NOT NULL,
    events_suppressed integer DEFAULT 0 NOT NULL,
    executive_snapshot text,
    emerging_themes jsonb,
    forward_watch jsonb,
    cps230_implications jsonb,
    bottom_line text,
    top_events jsonb,
    overall_risk text,
    llm_used boolean DEFAULT false NOT NULL,
    provider_used text,
    confidence numeric(3,2),
    narrative_available boolean DEFAULT false NOT NULL,
    created_by text DEFAULT 'OR-Intelligence-Agent'::text NOT NULL,
    trigger_type text,
    approval_status text DEFAULT 'IN_REVIEW'::text NOT NULL,
    approval_audit jsonb DEFAULT '{}'::jsonb NOT NULL,
    signal_ids jsonb,
    published_at timestamp with time zone,
    morning_cycle_id text,
    coverage jsonb,
    comparison jsonb,
    domain_picture jsonb,
    known_unknowns jsonb,
    production_status text,
    production_status_reasons jsonb,
    telegram_status text,
    telegram_at timestamp with time zone,
    delivery_disclosure text,
    CONSTRAINT intel_briefs_production_status_chk CHECK (((production_status IS NULL) OR (production_status = ANY (ARRAY['NORMAL'::text, 'DEGRADED'::text, 'FAILED'::text])))),
    CONSTRAINT intel_briefs_rollup_chk CHECK (((telegram_status IS NOT NULL) OR ((telegram_at IS NULL) AND (delivery_disclosure IS NULL)))),
    CONSTRAINT intel_briefs_telegram_status_chk CHECK (((telegram_status IS NULL) OR (telegram_status = ANY (ARRAY['CONFIRMED'::text, 'PARTIAL'::text, 'FAILED'::text, 'UNKNOWN'::text, 'UNCONFIRMED'::text])))),
    CONSTRAINT intelligence_briefs_approval_status_check CHECK ((approval_status = ANY (ARRAY['IN_REVIEW'::text, 'QA_PASSED'::text, 'PUBLISHED'::text]))),
    CONSTRAINT intelligence_briefs_overall_risk_check CHECK ((overall_risk = ANY (ARRAY['GREEN'::text, 'AMBER'::text, 'RED'::text, 'UNKNOWN'::text]))),
    CONSTRAINT intelligence_briefs_trigger_type_check CHECK ((trigger_type = ANY (ARRAY['scheduled'::text, 'on_demand'::text, 'test'::text])))
);


--
-- Name: COLUMN intelligence_briefs.approval_status; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_briefs.approval_status IS 'Consolidated 3-state workflow (migration 0084, superseding the 0077 7-state ladder): IN_REVIEW -> QA_PASSED -> PUBLISHED. qa_pass() may be called by the automated QA agent (actor=system) or the Captain (actor=intelligence_lead); publish requires actor=executive_approver.';


--
-- Name: COLUMN intelligence_briefs.approval_audit; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_briefs.approval_audit IS 'Single {"qa": {status, approved_by, details}} entry per brief (migration 0084 consolidated the prior data_qa/factual_qa/analytical_qa 3-gate structure). Every transition also writes an audit_events row (category=''mutation'').';


--
-- Name: COLUMN intelligence_briefs.morning_cycle_id; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_briefs.morning_cycle_id IS 'AEST calendar date (YYYY-MM-DD) of the morning collection cycle this brief represents. Null for briefs generated before this uplift.';


--
-- Name: COLUMN intelligence_briefs.coverage; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_briefs.coverage IS 'Structured collection coverage / degraded-cutoff record for this brief''s morning cycle. Null for briefs generated before this uplift.';


--
-- Name: COLUMN intelligence_briefs.comparison; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_briefs.comparison IS 'Deterministic new/escalated/improved/unchanged/no-longer-material diff against the prior canonical brief. Null when there was no prior brief to compare against, or for briefs generated before this uplift.';


--
-- Name: COLUMN intelligence_briefs.domain_picture; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_briefs.domain_picture IS 'Deterministic grouping of this brief''s top_events by domain bucket. Null for briefs generated before this uplift.';


--
-- Name: COLUMN intelligence_briefs.known_unknowns; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_briefs.known_unknowns IS 'LLM-identified evidence gaps/uncertainty about this brief''s top events. Null (not fabricated as empty) when narrative generation did not run.';


--
-- Name: intelligence_delivery_attempts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.intelligence_delivery_attempts (
    attempt_id uuid NOT NULL,
    brief_table text NOT NULL,
    brief_id text NOT NULL,
    channel text NOT NULL,
    content_hash text NOT NULL,
    kind text NOT NULL,
    attempt_no integer NOT NULL,
    chunks_total integer DEFAULT 0 NOT NULL,
    planned_chunks jsonb DEFAULT '[]'::jsonb NOT NULL,
    chunks jsonb DEFAULT '[]'::jsonb NOT NULL,
    state text DEFAULT 'sending'::text NOT NULL,
    outcome text,
    supersedes_attempt_id uuid,
    authorised_by text,
    reason text,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    finished_at timestamp with time zone,
    CONSTRAINT intelligence_delivery_attempts_attempt_no_check CHECK ((attempt_no >= 1)),
    CONSTRAINT intelligence_delivery_attempts_brief_table_check CHECK ((brief_table = ANY (ARRAY['captains_daily_briefs'::text, 'intelligence_briefs'::text, 'ref'::text]))),
    CONSTRAINT intelligence_delivery_attempts_channel_check CHECK ((channel = 'telegram'::text)),
    CONSTRAINT intelligence_delivery_attempts_check CHECK ((((state = 'sending'::text) AND (outcome IS NULL)) OR ((state = 'finished'::text) AND (outcome IS NOT NULL)))),
    CONSTRAINT intelligence_delivery_attempts_check1 CHECK (((kind = 'PRIMARY'::text) OR ((supersedes_attempt_id IS NOT NULL) AND (authorised_by IS NOT NULL)))),
    CONSTRAINT intelligence_delivery_attempts_chunks_check CHECK ((jsonb_typeof(chunks) = 'array'::text)),
    CONSTRAINT intelligence_delivery_attempts_chunks_total_check CHECK ((chunks_total >= 0)),
    CONSTRAINT intelligence_delivery_attempts_kind_check CHECK ((kind = ANY (ARRAY['PRIMARY'::text, 'AUTHORISED_RECOVERY_RESEND'::text]))),
    CONSTRAINT intelligence_delivery_attempts_outcome_check CHECK (((outcome IS NULL) OR (outcome = ANY (ARRAY['CONFIRMED'::text, 'PARTIAL'::text, 'FAILED'::text, 'UNKNOWN'::text, 'UNCONFIRMED'::text])))),
    CONSTRAINT intelligence_delivery_attempts_planned_chunks_check CHECK ((jsonb_typeof(planned_chunks) = 'array'::text)),
    CONSTRAINT intelligence_delivery_attempts_state_check CHECK ((state = ANY (ARRAY['sending'::text, 'finished'::text])))
);


--
-- Name: intelligence_event_validation; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.intelligence_event_validation (
    validation_id uuid DEFAULT gen_random_uuid() NOT NULL,
    event_id uuid NOT NULL,
    source_id uuid NOT NULL,
    is_accurate boolean,
    validation_method text,
    validation_detail text,
    event_published_at timestamp with time zone NOT NULL,
    validated_at timestamp with time zone DEFAULT now(),
    validated_by text DEFAULT 'system'::text
);


--
-- Name: TABLE intelligence_event_validation; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.intelligence_event_validation IS 'Tracks validation of events from intelligence_events. Used to calculate accuracy_ratio and false_positive_rate for each source.';


--
-- Name: intelligence_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.intelligence_events (
    event_id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_id uuid NOT NULL,
    raw_title text NOT NULL,
    raw_summary text,
    canonical_url text,
    published_at timestamp with time zone,
    collected_at timestamp with time zone DEFAULT now() NOT NULL,
    event_type text,
    geography text,
    sector text,
    operational_relevance numeric(3,2) DEFAULT 0.00,
    customer_impact text,
    banking_relevance text,
    cps230_relevance boolean DEFAULT false NOT NULL,
    dependency_risk boolean DEFAULT false NOT NULL,
    confidence numeric(3,2) DEFAULT 0.50 NOT NULL,
    rank_score numeric(8,4) DEFAULT 0.0000,
    dedup_hash text,
    brief_id uuid,
    suppressed boolean DEFAULT false NOT NULL,
    suppression_reason text,
    actioned boolean DEFAULT false NOT NULL,
    actioned_decision_id text,
    actioned_at timestamp with time zone,
    source_document_id uuid,
    source_ref text,
    brief_date date,
    organisation text,
    regulatory_topic text,
    resilience_themes jsonb,
    watch_item_status text,
    executive_relevance text,
    enriched_summary text,
    signal_status text DEFAULT 'TO_COLLECT'::text NOT NULL,
    signal_owner text,
    source_tier integer,
    confidence_level text,
    verified_against jsonb,
    relevance_score numeric(3,1),
    score_breakdown jsonb,
    risk_rating text,
    score_override_reason text,
    analysis_summary text,
    services_affected jsonb,
    customers_affected text,
    canonical_signal_id uuid,
    cluster_similarity numeric(4,3),
    llm_score_breakdown jsonb,
    llm_relevance_score numeric(3,1),
    llm_risk_rating text,
    llm_provider text,
    score_method text DEFAULT 'heuristic'::text NOT NULL,
    score_provenance jsonb DEFAULT '{}'::jsonb NOT NULL,
    criticality_score numeric(3,2),
    affected_cves text[],
    osint_confidence_level text,
    mission_relevance text,
    relevance_reason text,
    novelty text,
    disposition text,
    disposition_reason text,
    human_feedback_reason text,
    human_feedback_note text,
    mission_config_version integer,
    publisher_domain text,
    publisher_family text,
    published_at_basis text,
    published_at_precision text,
    published_at_confidence text,
    published_at_label text,
    event_window_start timestamp with time zone,
    event_window_end timestamp with time zone,
    CONSTRAINT intelligence_events_banking_relevance_check CHECK ((banking_relevance = ANY (ARRAY['low'::text, 'medium'::text, 'high'::text]))),
    CONSTRAINT intelligence_events_confidence_level_check CHECK ((confidence_level = ANY (ARRAY['Confirmed'::text, 'Probable'::text, 'Emerging'::text, 'Unverified'::text]))),
    CONSTRAINT intelligence_events_customer_impact_check CHECK ((customer_impact = ANY (ARRAY['low'::text, 'medium'::text, 'high'::text]))),
    CONSTRAINT intelligence_events_disposition_check CHECK ((disposition = ANY (ARRAY['ESCALATE'::text, 'BRIEF'::text, 'WATCH'::text, 'REFERENCE'::text, 'SUPPRESS'::text]))),
    CONSTRAINT intelligence_events_event_type_check CHECK ((event_type = ANY (ARRAY['regulatory'::text, 'cyber'::text, 'technology_outage'::text, 'telecom_outage'::text, 'payments_disruption'::text, 'energy_disruption'::text, 'severe_weather'::text, 'transport_disruption'::text, 'physical_security'::text, 'third_party_disruption'::text, 'geopolitical'::text, 'supply_chain'::text, 'workforce'::text, 'seismic_event'::text, 'other'::text]))),
    CONSTRAINT intelligence_events_executive_relevance_check CHECK ((executive_relevance = ANY (ARRAY['high'::text, 'medium'::text, 'low'::text]))),
    CONSTRAINT intelligence_events_geography_check CHECK ((geography = ANY (ARRAY['AU'::text, 'APAC'::text, 'GLOBAL'::text]))),
    CONSTRAINT intelligence_events_human_feedback_reason_check CHECK ((human_feedback_reason = ANY (ARRAY['IRRELEVANT_TOPIC'::text, 'WRONG_POPULATION'::text, 'WRONG_GEOGRAPHY'::text, 'NO_OPERATIONAL_RELEVANCE'::text, 'TOO_GENERIC'::text, 'DUPLICATE'::text, 'ALREADY_KNOWN'::text, 'COMMENTARY_ONLY'::text, 'MARKETING_COMMERCIAL'::text, 'WEAK_EVIDENCE'::text, 'LOW_INFORMATION_VALUE'::text, 'OUT_OF_SCOPE'::text, 'OTHER'::text]))),
    CONSTRAINT intelligence_events_llm_risk_rating_check CHECK (((llm_risk_rating IS NULL) OR (llm_risk_rating = ANY (ARRAY['HIGH'::text, 'MEDIUM'::text, 'LOW'::text])))),
    CONSTRAINT intelligence_events_mission_relevance_check CHECK ((mission_relevance = ANY (ARRAY['RELEVANT'::text, 'LOW_CONFIDENCE'::text, 'NOT_RELEVANT'::text]))),
    CONSTRAINT intelligence_events_novelty_check CHECK ((novelty = ANY (ARRAY['NEW_DEVELOPMENT'::text, 'UPDATE'::text, 'DUPLICATE'::text, 'COMMENTARY'::text, 'BACKGROUND'::text]))),
    CONSTRAINT intelligence_events_osint_confidence_level_check CHECK ((osint_confidence_level = ANY (ARRAY['HIGH'::text, 'MEDIUM'::text, 'LOW'::text, 'UNKNOWN'::text]))),
    CONSTRAINT intelligence_events_pub_basis_chk CHECK (((published_at_basis IS NULL) OR (published_at_basis = ANY (ARRAY['feed'::text, 'feed_corrected_utc'::text, 'aggregator_claimed'::text, 'date_only'::text, 'collected_fallback'::text, 'unknown'::text])))),
    CONSTRAINT intelligence_events_pub_confidence_chk CHECK (((published_at_confidence IS NULL) OR (published_at_confidence = ANY (ARRAY['verified'::text, 'claimed'::text, 'feed'::text, 'unknown'::text])))),
    CONSTRAINT intelligence_events_pub_label_chk CHECK (((published_at_label IS NULL) OR (published_at_label = ANY (ARRAY['publication'::text, 'catalogue_addition'::text, 'event'::text])))),
    CONSTRAINT intelligence_events_pub_precision_chk CHECK (((published_at_precision IS NULL) OR (published_at_precision = ANY (ARRAY['second'::text, 'minute'::text, 'day'::text, 'unknown'::text])))),
    CONSTRAINT intelligence_events_risk_rating_check CHECK ((risk_rating = ANY (ARRAY['HIGH'::text, 'MEDIUM'::text, 'LOW'::text]))),
    CONSTRAINT intelligence_events_score_method_check CHECK ((score_method = ANY (ARRAY['heuristic'::text, 'llm'::text, 'blended'::text]))),
    CONSTRAINT intelligence_events_signal_status_check CHECK ((signal_status = ANY (ARRAY['TO_COLLECT'::text, 'SCORED'::text, 'VERIFYING'::text, 'VERIFIED'::text, 'READY_FOR_BRIEF'::text, 'IN_BRIEF'::text, 'ARCHIVED'::text, 'DUPLICATE'::text]))),
    CONSTRAINT intelligence_events_source_tier_check CHECK (((source_tier >= 1) AND (source_tier <= 4))),
    CONSTRAINT intelligence_events_watch_item_status_check CHECK ((watch_item_status = ANY (ARRAY['active_incident'::text, 'emerging'::text, 'monitoring'::text, 'regulatory_horizon'::text, 'closed'::text])))
);


--
-- Name: COLUMN intelligence_events.actioned; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.actioned IS 'True once this event has been surfaced as a proposed decision_record (intel->decision bridge).';


--
-- Name: COLUMN intelligence_events.actioned_decision_id; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.actioned_decision_id IS 'Convention FK to decision_records.id created from this event (write-back link).';


--
-- Name: COLUMN intelligence_events.actioned_at; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.actioned_at IS 'When the event was actioned into a proposed decision.';


--
-- Name: COLUMN intelligence_events.signal_status; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.signal_status IS 'Phase A signal lifecycle. TO_COLLECT->SCORED->VERIFYING->VERIFIED->READY_FOR_BRIEF->IN_BRIEF->ARCHIVED, or DUPLICATE.';


--
-- Name: COLUMN intelligence_events.source_tier; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.source_tier IS 'Auto-classified source authority tier 1-4 (source_tier_classifier.py). Unknown domains default to 4.';


--
-- Name: COLUMN intelligence_events.canonical_signal_id; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.canonical_signal_id IS 'Set on a near-duplicate signal, pointing at the retained canonical event. NULL for canonical/unclustered signals.';


--
-- Name: COLUMN intelligence_events.llm_score_breakdown; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.llm_score_breakdown IS 'Shadow-mode LLM path result: 10-dimension breakdown (Issue 14).';


--
-- Name: COLUMN intelligence_events.llm_relevance_score; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.llm_relevance_score IS 'Shadow-mode LLM path result: 1.0–5.0 overall relevance (Issue 14).';


--
-- Name: COLUMN intelligence_events.llm_risk_rating; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.llm_risk_rating IS 'Shadow-mode LLM path result: HIGH/MEDIUM/LOW (Issue 14).';


--
-- Name: COLUMN intelligence_events.llm_provider; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.llm_provider IS 'Which LLM provider generated this path (Issue 20 disclosure).';


--
-- Name: COLUMN intelligence_events.score_method; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.score_method IS 'Disclosure: which method is authoritative (heuristic/llm/blended). Currently always ''heuristic'' during Issue 14 shadow mode (Issue 20).';


--
-- Name: COLUMN intelligence_events.score_provenance; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.score_provenance IS 'Complete scoring provenance: when each path ran, whether they agree, version history for audit trail (Issue 20).';


--
-- Name: COLUMN intelligence_events.criticality_score; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.criticality_score IS 'Impact severity 0-1. No formula given in TECHNICAL_OSINT_WORKBENCH.md — computed as weighted blend of risk_rating + operational_relevance + banking_relevance + cps230_relevance boost (see backfill/validation job).';


--
-- Name: COLUMN intelligence_events.affected_cves; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.affected_cves IS 'Related CVE IDs. Schema-only — no extraction pipeline populates this yet.';


--
-- Name: COLUMN intelligence_events.osint_confidence_level; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.osint_confidence_level IS 'Source-tier + corroboration derived confidence per TECHNICAL_OSINT_WORKBENCH.md section 3. Distinct from confidence_level (Phase A workflow governance status) — do not conflate the two.';


--
-- Name: COLUMN intelligence_events.mission_relevance; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.mission_relevance IS 'OSINT mission Phase 4 relevance gate outcome. Distinct from confidence_level: an item can be RELEVANT + LOW confidence, or NOT_RELEVANT despite a credible source.';


--
-- Name: COLUMN intelligence_events.disposition; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.disposition IS 'Canonical cross-pipeline disposition (mission section 17). Computed from existing signal_status/suppressed/rank_score - does not replace them. Shadow-mode only until Phase 12 activation: does not yet gate visibility.';


--
-- Name: COLUMN intelligence_events.human_feedback_reason; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.human_feedback_reason IS 'Structured reason captured on human rejection/suppression (mission section 19). Shared vocabulary with health_signals.human_feedback_reason; free text goes in human_feedback_note.';


--
-- Name: COLUMN intelligence_events.publisher_domain; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.publisher_domain IS 'Display/diagnosis only. Never proof of independence (family/aggregator based).';


--
-- Name: COLUMN intelligence_events.published_at_precision; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.published_at_precision IS 'Exactness of published_at; separate from confidence. day + verified = explicit primary-source publication date.';


--
-- Name: COLUMN intelligence_events.published_at_confidence; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.published_at_confidence IS 'Trust that published_at is the PUBLICATION time. An event date must never be stored here (use event_window_*).';


--
-- Name: COLUMN intelligence_events.published_at_label; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.published_at_label IS 'Kind of date in published_at: publication | catalogue_addition | event. CISA KEV dateAdded is catalogue_addition: it dates the KEV entry, NOT the CVE disclosure, so it implies nothing about time since disclosure.';


--
-- Name: COLUMN intelligence_events.event_window_start; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_events.event_window_start IS 'When the EVENT is scheduled to start (e.g. maintenance window); not a publication time.';


--
-- Name: intelligence_incident_snapshots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.intelligence_incident_snapshots (
    incident_key text NOT NULL,
    headline text NOT NULL,
    tier text NOT NULL,
    restoration_status text NOT NULL,
    n_reports integer NOT NULL,
    why text NOT NULL,
    reports jsonb DEFAULT '[]'::jsonb NOT NULL,
    material_exception boolean DEFAULT false NOT NULL,
    snapshot_at timestamp with time zone NOT NULL,
    last_report_at timestamp with time zone,
    CONSTRAINT intelligence_incident_snapshots_tier_check CHECK ((tier = ANY (ARRAY['IMMEDIATE_ALERT'::text, 'SCHEDULED_BRIEF'::text, 'MONITOR'::text, 'CONTEXT'::text, 'REFERENCE_RETAIN'::text])))
);


--
-- Name: intelligence_ingestion_quality_daily; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.intelligence_ingestion_quality_daily WITH (security_invoker='true') AS
 SELECT date_trunc('day'::text, collected_at) AS day,
    count(*) AS discovered,
    count(*) FILTER (WHERE suppressed) AS suppressed,
    count(*) FILTER (WHERE (signal_status = 'DUPLICATE'::text)) AS deduplicated,
    count(*) FILTER (WHERE (mission_relevance = 'NOT_RELEVANT'::text)) AS not_relevant,
    count(*) FILTER (WHERE (mission_relevance = 'LOW_CONFIDENCE'::text)) AS low_confidence,
    count(*) FILTER (WHERE (mission_relevance = 'RELEVANT'::text)) AS relevant,
    count(*) FILTER (WHERE (disposition = 'ESCALATE'::text)) AS escalate,
    count(*) FILTER (WHERE (disposition = 'BRIEF'::text)) AS brief,
    count(*) FILTER (WHERE (disposition = 'WATCH'::text)) AS watch,
    count(*) FILTER (WHERE (disposition = 'REFERENCE'::text)) AS reference,
    count(*) FILTER (WHERE (disposition = 'SUPPRESS'::text)) AS suppress,
    count(*) FILTER (WHERE (human_feedback_reason IS NOT NULL)) AS human_overrides,
    count(*) FILTER (WHERE (signal_status <> 'TO_COLLECT'::text)) AS dedup_processed
   FROM public.intelligence_events
  GROUP BY (date_trunc('day'::text, collected_at))
  ORDER BY (date_trunc('day'::text, collected_at)) DESC;


--
-- Name: VIEW intelligence_ingestion_quality_daily; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON VIEW public.intelligence_ingestion_quality_daily IS 'OSINT mission Phase 26 observability. mission_relevance/disposition are populated only for rows scored after the 2026-09-05 Phase 4/6/8 rollout - older rows show NULL in those columns, not zero, until an explicit Phase 13 reprocessing pass (not yet run).';


--
-- Name: intelligence_notes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.intelligence_notes (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    title text,
    raw_content text NOT NULL,
    source text DEFAULT 'manual'::text NOT NULL,
    source_url text,
    tags text[] DEFAULT '{}'::text[] NOT NULL,
    status text DEFAULT 'CAPTURED'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    assigned_officers text[] DEFAULT '{}'::text[] NOT NULL,
    officer_findings jsonb DEFAULT '{}'::jsonb NOT NULL,
    triage_summary text,
    classification text,
    confidence_score numeric(3,2),
    strategic_alignment_score numeric(3,2),
    value_score numeric(3,2),
    urgency_score numeric(3,2),
    effort_score numeric(3,2),
    content_potential_score numeric(3,2),
    recommended_route text,
    routed_to_type text,
    routed_to_id text,
    routed_entity_type text,
    routed_at timestamp with time zone,
    routed_by text,
    metadata jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT intelligence_notes_confidence_score_check CHECK (((confidence_score >= (0)::numeric) AND (confidence_score <= (1)::numeric))),
    CONSTRAINT intelligence_notes_content_potential_score_check CHECK (((content_potential_score >= (0)::numeric) AND (content_potential_score <= (1)::numeric))),
    CONSTRAINT intelligence_notes_effort_score_check CHECK (((effort_score >= (0)::numeric) AND (effort_score <= (1)::numeric))),
    CONSTRAINT intelligence_notes_recommended_route_check CHECK ((recommended_route = ANY (ARRAY['captain'::text, 'xo'::text, 'number_one'::text, 'officer'::text, 'knowledge'::text, 'archive'::text]))),
    CONSTRAINT intelligence_notes_routed_to_type_check CHECK ((routed_to_type = ANY (ARRAY['mission'::text, 'decision'::text, 'lesson'::text, 'knowledge'::text, 'archived'::text]))),
    CONSTRAINT intelligence_notes_status_check CHECK ((status = ANY (ARRAY['CAPTURED'::text, 'OFFICER_REVIEW'::text, 'NUMBER_ONE_REVIEW'::text, 'READY_FOR_ROUTING'::text, 'ROUTED'::text, 'ARCHIVED'::text]))),
    CONSTRAINT intelligence_notes_strategic_alignment_score_check CHECK (((strategic_alignment_score >= (0)::numeric) AND (strategic_alignment_score <= (1)::numeric))),
    CONSTRAINT intelligence_notes_urgency_score_check CHECK (((urgency_score >= (0)::numeric) AND (urgency_score <= (1)::numeric))),
    CONSTRAINT intelligence_notes_value_score_check CHECK (((value_score >= (0)::numeric) AND (value_score <= (1)::numeric)))
);


--
-- Name: COLUMN intelligence_notes.routed_entity_type; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_notes.routed_entity_type IS 'WP1 route type executed: MISSION, BUILD_REQUEST, STRATEGIC_INITIATIVE, IMPROVEMENT, KNOWLEDGE_ARTICLE, RESEARCH_REQUEST, COMMUNICATION_OPPORTUNITY';


--
-- Name: COLUMN intelligence_notes.routed_at; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_notes.routed_at IS 'Timestamp when the artefact was created by the Route Execution Engine (WP1).';


--
-- Name: COLUMN intelligence_notes.routed_by; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_notes.routed_by IS 'Identity that triggered route execution — captain, system, or operator.';


--
-- Name: COLUMN intelligence_notes.metadata; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_notes.metadata IS 'MSN-0336: full provenance envelope when this note originated from a promoted captured_item -- captured_item_id, source_channel, captured_at, captured_by, promoted_at, promotion_reason. Empty {} for notes created directly (the existing Notebook web form, Slack /note-capture) -- those already have no promotion provenance to record.';


--
-- Name: intelligence_product_refreshes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.intelligence_product_refreshes (
    id bigint NOT NULL,
    refreshed_at timestamp with time zone DEFAULT now() NOT NULL,
    product_key text NOT NULL,
    cadence text NOT NULL,
    reporting_date date NOT NULL,
    as_of timestamp with time zone NOT NULL,
    outcome text NOT NULL,
    generation_id bigint,
    generation_seq integer,
    input_watermark jsonb,
    content_hash text,
    error_class text,
    writer_version integer,
    CONSTRAINT intelligence_product_refreshes_cadence_check CHECK ((cadence = ANY (ARRAY['daily'::text, 'weekly'::text, 'unknown'::text]))),
    CONSTRAINT intelligence_product_refreshes_outcome_check CHECK ((outcome = ANY (ARRAY['new_generation'::text, 'unchanged'::text, 'failed'::text]))),
    CONSTRAINT intelligence_product_refreshes_product_key_check CHECK ((product_key = ANY (ARRAY['recurring_provider'::text, 'systemic_risk'::text, 'forward_watch'::text])))
);


--
-- Name: intelligence_product_refreshes_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.intelligence_product_refreshes ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.intelligence_product_refreshes_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: intelligence_products; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.intelligence_products (
    product_key text NOT NULL,
    generated_for date NOT NULL,
    as_of timestamp with time zone NOT NULL,
    title text NOT NULL,
    summary text NOT NULL,
    sections jsonb NOT NULL,
    exceptions jsonb DEFAULT '[]'::jsonb NOT NULL,
    body_md text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    id bigint NOT NULL,
    generation_seq integer DEFAULT 1 NOT NULL,
    reporting_date date,
    reporting_date_basis text,
    cadence text,
    cadence_basis text,
    content_hash text,
    input_watermark jsonb,
    supersedes_id bigint,
    change_summary jsonb,
    writer_version integer DEFAULT 1 NOT NULL,
    CONSTRAINT intelligence_products_cadence_chk CHECK (((cadence IS NULL) OR (cadence = ANY (ARRAY['daily'::text, 'weekly'::text, 'unknown'::text])))),
    CONSTRAINT intelligence_products_product_key_check CHECK ((product_key = ANY (ARRAY['recurring_provider'::text, 'systemic_risk'::text, 'forward_watch'::text]))),
    CONSTRAINT intelligence_products_seq_chk CHECK ((generation_seq >= 1))
);


--
-- Name: intelligence_products_revisions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.intelligence_products_revisions (
    revision_id bigint NOT NULL,
    archived_at timestamp with time zone DEFAULT now() NOT NULL,
    archive_reason text NOT NULL,
    source_id bigint,
    product_key text NOT NULL,
    generated_for date NOT NULL,
    as_of timestamp with time zone NOT NULL,
    title text NOT NULL,
    summary text NOT NULL,
    sections jsonb NOT NULL,
    exceptions jsonb NOT NULL,
    body_md text NOT NULL,
    created_at timestamp with time zone NOT NULL,
    generation_seq integer,
    reporting_date date,
    reporting_date_basis text,
    cadence text,
    cadence_basis text,
    content_hash text,
    input_watermark jsonb,
    supersedes_id bigint,
    change_summary jsonb,
    writer_version integer,
    CONSTRAINT intelligence_products_revisions_archive_reason_check CHECK ((archive_reason = ANY (ARRAY['update'::text, 'delete'::text, 'rollback_export'::text])))
);


--
-- Name: intelligence_products_current; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.intelligence_products_current WITH (security_invoker='true') AS
 WITH gens AS (
         SELECT p.id,
            NULL::bigint AS revision_id,
            'live'::text AS source,
            p.product_key,
            p.cadence,
            p.cadence_basis,
            p.reporting_date,
            p.reporting_date_basis,
            p.generated_for,
            p.generation_seq,
            p.as_of,
            p.title,
            p.summary,
            p.sections,
            p.exceptions,
            p.body_md,
            p.content_hash,
            p.input_watermark,
            p.supersedes_id,
            p.change_summary,
            p.created_at
           FROM public.intelligence_products p
        UNION ALL
         SELECT NULL::bigint AS int8,
            r.revision_id,
            'archived'::text AS text,
            r.product_key,
            COALESCE(r.cadence, 'unknown'::text) AS "coalesce",
            r.cadence_basis,
            COALESCE(r.reporting_date, ((r.as_of AT TIME ZONE 'Australia/Melbourne'::text))::date) AS "coalesce",
            r.reporting_date_basis,
            r.generated_for,
            COALESCE(r.generation_seq, 1) AS "coalesce",
            r.as_of,
            r.title,
            r.summary,
            r.sections,
            r.exceptions,
            r.body_md,
            r.content_hash,
            r.input_watermark,
            r.supersedes_id,
            r.change_summary,
            r.created_at
           FROM public.intelligence_products_revisions r
          WHERE (r.archive_reason = ANY (ARRAY['update'::text, 'rollback_export'::text]))
        ), latest AS (
         SELECT DISTINCT ON (g.product_key, g.cadence) g.id,
            g.revision_id,
            g.source,
            g.product_key,
            g.cadence,
            g.cadence_basis,
            g.reporting_date,
            g.reporting_date_basis,
            g.generated_for,
            g.generation_seq,
            g.as_of,
            g.title,
            g.summary,
            g.sections,
            g.exceptions,
            g.body_md,
            g.content_hash,
            g.input_watermark,
            g.supersedes_id,
            g.change_summary,
            g.created_at
           FROM gens g
          ORDER BY g.product_key, g.cadence, g.as_of DESC, g.id DESC NULLS LAST, g.revision_id DESC NULLS LAST
        ), withref AS (
         SELECT l.id,
            l.revision_id,
            l.source,
            l.product_key,
            l.cadence,
            l.cadence_basis,
            l.reporting_date,
            l.reporting_date_basis,
            l.generated_for,
            l.generation_seq,
            l.as_of,
            l.title,
            l.summary,
            l.sections,
            l.exceptions,
            l.body_md,
            l.content_hash,
            l.input_watermark,
            l.supersedes_id,
            l.change_summary,
            l.created_at,
            GREATEST(l.as_of, r.as_of) AS last_refresh_as_of,
            r.outcome AS last_refresh_outcome,
            f.as_of AS last_failed_as_of
           FROM ((latest l
             LEFT JOIN LATERAL ( SELECT x.as_of,
                    x.outcome
                   FROM public.intelligence_product_refreshes x
                  WHERE ((x.product_key = l.product_key) AND (x.cadence = l.cadence) AND (x.outcome = ANY (ARRAY['new_generation'::text, 'unchanged'::text])))
                  ORDER BY x.as_of DESC, x.id DESC
                 LIMIT 1) r ON (true))
             LEFT JOIN LATERAL ( SELECT max(x.as_of) AS as_of
                   FROM public.intelligence_product_refreshes x
                  WHERE ((x.product_key = l.product_key) AND (x.cadence = l.cadence) AND (x.outcome = 'failed'::text))) f ON (true))
        )
 SELECT id,
    product_key,
    cadence,
    cadence_basis,
    reporting_date,
    reporting_date_basis,
    generated_for,
    generation_seq,
    as_of,
    title,
    summary,
    sections,
    exceptions,
    body_md,
    content_hash,
    input_watermark,
    supersedes_id,
    change_summary,
    created_at,
    last_refresh_as_of,
    last_refresh_outcome,
    last_failed_as_of,
    revision_id,
    source,
    (row_number() OVER (PARTITION BY product_key ORDER BY last_refresh_as_of DESC, (cadence = 'unknown'::text), cadence) = 1) AS is_latest_for_product
   FROM withref w;


--
-- Name: intelligence_products_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.intelligence_products ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.intelligence_products_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: intelligence_products_revisions_revision_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.intelligence_products_revisions ALTER COLUMN revision_id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.intelligence_products_revisions_revision_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: intelligence_source_health; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.intelligence_source_health (
    health_id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_id uuid NOT NULL,
    checked_at timestamp with time zone DEFAULT now() NOT NULL,
    status text NOT NULL,
    items_retrieved integer DEFAULT 0 NOT NULL,
    latency_ms integer,
    error_message text,
    http_status integer,
    content_valid boolean,
    content_validity_reason text,
    CONSTRAINT intelligence_source_health_status_check CHECK ((status = ANY (ARRAY['ok'::text, 'stale'::text, 'failed'::text, 'degraded'::text, 'skipped'::text])))
);


--
-- Name: COLUMN intelligence_source_health.content_valid; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_source_health.content_valid IS 'Orthogonal to status: whether the retrieved content is genuinely real (not generic site furniture, marketing boilerplate, a stale identical repeat, or a JS-template placeholder). NULL = not evaluated by this adapter type.';


--
-- Name: COLUMN intelligence_source_health.content_validity_reason; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_source_health.content_validity_reason IS 'Human-readable reason for the content_valid verdict — e.g. "fell back to generic link extraction" or "no-incident sentinel matched (real confirmed-quiet status)".';


--
-- Name: intelligence_source_health_latest; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.intelligence_source_health_latest WITH (security_invoker='true') AS
 SELECT DISTINCT ON (source_id) source_id,
    status,
    error_message,
    checked_at
   FROM public.intelligence_source_health
  ORDER BY source_id, checked_at DESC;


--
-- Name: intelligence_source_registry; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.intelligence_source_registry (
    source_id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_name text NOT NULL,
    category text NOT NULL,
    priority_rank integer NOT NULL,
    url text NOT NULL,
    rss_url text,
    api_endpoint text,
    source_type text NOT NULL,
    jurisdiction text NOT NULL,
    confidence_weight numeric(3,2) DEFAULT 0.80 NOT NULL,
    active boolean DEFAULT true NOT NULL,
    notes text,
    added_by text DEFAULT 'WP-ORI-2'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    source_type_label text,
    useful_life_days integer DEFAULT 14,
    terms_reviewed boolean DEFAULT false,
    content_source boolean DEFAULT false,
    source_ref text,
    content_expectation text DEFAULT 'continuous'::text NOT NULL,
    accuracy_ratio numeric(3,2) DEFAULT 0.50,
    false_positive_rate numeric(3,2) DEFAULT 0.20,
    reliability_score numeric(3,2) GENERATED ALWAYS AS (round(((confidence_weight * accuracy_ratio) * (1.0 - false_positive_rate)), 2)) STORED,
    reliability_tier text GENERATED ALWAYS AS (
CASE
    WHEN (((confidence_weight * accuracy_ratio) * (1.0 - false_positive_rate)) > 0.85) THEN 'TIER_1'::text
    WHEN (((confidence_weight * accuracy_ratio) * (1.0 - false_positive_rate)) > 0.70) THEN 'TIER_2'::text
    WHEN (((confidence_weight * accuracy_ratio) * (1.0 - false_positive_rate)) > 0.50) THEN 'TIER_3'::text
    ELSE 'TIER_4'::text
END) STORED,
    accuracy_sample_size integer DEFAULT 0,
    accuracy_last_updated timestamp with time zone,
    CONSTRAINT intelligence_source_registry_category_check CHECK ((category = ANY (ARRAY['regulatory'::text, 'emergency_management'::text, 'critical_infrastructure'::text, 'cloud_technology'::text, 'banking_payments'::text, 'transport'::text, 'media'::text, 'resilience_brief'::text, 'cybersecurity'::text, 'thought_leadership'::text, 'wellness'::text]))),
    CONSTRAINT intelligence_source_registry_confidence_weight_check CHECK (((confidence_weight >= (0)::numeric) AND (confidence_weight <= (1)::numeric))),
    CONSTRAINT intelligence_source_registry_content_expectation_check CHECK ((content_expectation = ANY (ARRAY['continuous'::text, 'intermittent'::text]))),
    CONSTRAINT intelligence_source_registry_jurisdiction_check CHECK ((jurisdiction = ANY (ARRAY['AU'::text, 'APAC'::text, 'GLOBAL'::text, 'US'::text, 'NZ'::text, 'SG'::text, 'UK'::text, 'EU'::text]))),
    CONSTRAINT intelligence_source_registry_priority_rank_check CHECK ((priority_rank >= 1)),
    CONSTRAINT intelligence_source_registry_source_type_check CHECK ((source_type = ANY (ARRAY['rss'::text, 'api'::text, 'scrape'::text, 'manual'::text, 'github_markdown'::text, 'downdetector'::text, 'browser'::text, 'changedetection'::text, 'uptime_kuma'::text])))
);


--
-- Name: COLUMN intelligence_source_registry.content_expectation; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_source_registry.content_expectation IS 'continuous: this source should reliably produce new items (news/regulatory feeds) — zero items is suspicious and should be flagged. intermittent: zero items is the expected, correct state most of the time (incident-only status feeds, e.g. cloud status RSS, "no current outages" status pages) — must not be flagged as degraded on that basis alone.';


--
-- Name: COLUMN intelligence_source_registry.accuracy_ratio; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_source_registry.accuracy_ratio IS 'Proportion of events from this source that were verified accurate (0.0–1.0). Auto-calculated daily from intelligence_event_validation. Default: 0.50 (unknown).';


--
-- Name: COLUMN intelligence_source_registry.false_positive_rate; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_source_registry.false_positive_rate IS 'Proportion of events from this source that were false positives (0.0–1.0). Auto-calculated daily from intelligence_event_validation. Default: 0.20 (conservative estimate).';


--
-- Name: COLUMN intelligence_source_registry.reliability_score; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_source_registry.reliability_score IS 'Composite SRS score = base_confidence × accuracy_ratio × (1 - fp_rate). Ranges 0.0–1.0. GENERATED ALWAYS AS (cannot be manually set).';


--
-- Name: COLUMN intelligence_source_registry.reliability_tier; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_source_registry.reliability_tier IS 'Auto-tier based on SRS: TIER_1=always use, TIER_2=secondary, TIER_3=de-emphasize, TIER_4=archive.';


--
-- Name: COLUMN intelligence_source_registry.accuracy_sample_size; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_source_registry.accuracy_sample_size IS 'Number of events used to calculate accuracy_ratio (need ≥10 for meaningful score).';


--
-- Name: COLUMN intelligence_source_registry.accuracy_last_updated; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.intelligence_source_registry.accuracy_last_updated IS 'Timestamp when accuracy_ratio and false_positive_rate were last computed.';


--
-- Name: ori_sector_activity; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.ori_sector_activity WITH (security_invoker='on') AS
 SELECT sector,
    count(*) AS events,
    count(DISTINCT brief_date) AS days_seen,
    max(brief_date) AS last_seen
   FROM public.intelligence_events
  WHERE ((source_document_id IS NOT NULL) AND (suppressed = false))
  GROUP BY sector;


--
-- Name: ori_source_documents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ori_source_documents (
    document_id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_id uuid NOT NULL,
    file_name text NOT NULL,
    file_path text NOT NULL,
    blob_url text NOT NULL,
    brief_date date NOT NULL,
    content_sha text NOT NULL,
    format_version text DEFAULT '0'::text NOT NULL,
    region text DEFAULT 'Australia'::text NOT NULL,
    classification text DEFAULT 'public'::text NOT NULL,
    raw_front_matter jsonb,
    raw_markdown text NOT NULL,
    parse_warnings jsonb,
    superseded_by uuid,
    ingested_at timestamp with time zone DEFAULT now() NOT NULL,
    ingested_by text DEFAULT 'ORI-GitHub-Adapter'::text NOT NULL,
    CONSTRAINT ori_source_documents_classification_check CHECK ((classification = ANY (ARRAY['public'::text, 'internal'::text, 'restricted'::text])))
);


--
-- Name: TABLE ori_source_documents; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.ori_source_documents IS 'Raw Daily Operational Resilience Briefs preserved verbatim with full GitHub attribution (blob_url, content_sha). One row per file version. Extracted records live in intelligence_events and reference document_id.';


--
-- Name: ori_theme_frequency; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.ori_theme_frequency WITH (security_invoker='on') AS
 SELECT theme.value AS theme,
    count(*) AS mentions,
    count(DISTINCT e.brief_date) AS days_seen,
    min(e.brief_date) AS first_seen,
    max(e.brief_date) AS last_seen
   FROM (public.intelligence_events e
     CROSS JOIN LATERAL jsonb_array_elements_text(COALESCE(e.resilience_themes, '[]'::jsonb)) theme(value))
  WHERE ((e.source_document_id IS NOT NULL) AND (e.suppressed = false))
  GROUP BY theme.value;


--
-- Name: VIEW ori_theme_frequency; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON VIEW public.ori_theme_frequency IS 'WP8 trend input — recurring resilience themes from the briefs digest.';


--
-- Name: ori_watch_items; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.ori_watch_items WITH (security_invoker='on') AS
 SELECT event_id,
    brief_date,
    raw_title,
    event_type,
    sector,
    organisation,
    regulatory_topic,
    resilience_themes,
    watch_item_status,
    executive_relevance,
    canonical_url,
    source_ref
   FROM public.intelligence_events
  WHERE ((source_document_id IS NOT NULL) AND (suppressed = false) AND (watch_item_status = ANY (ARRAY['active_incident'::text, 'emerging'::text, 'regulatory_horizon'::text])))
  ORDER BY
        CASE executive_relevance
            WHEN 'high'::text THEN 0
            WHEN 'medium'::text THEN 1
            ELSE 2
        END, brief_date DESC;


--
-- Name: signal_corroboration; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.signal_corroboration (
    corroboration_id uuid DEFAULT gen_random_uuid() NOT NULL,
    signal_id uuid NOT NULL,
    corroborating_signal_id uuid NOT NULL,
    overlap_type character varying(50) DEFAULT 'title_match'::character varying NOT NULL,
    title_word_overlap integer,
    confirmation_count integer,
    created_at timestamp with time zone DEFAULT now(),
    CONSTRAINT signal_corroboration_no_self CHECK ((signal_id <> corroborating_signal_id))
);


--
-- Name: TABLE signal_corroboration; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.signal_corroboration IS 'Persisted cross-signal corroboration (title-word overlap >= 2, same sector, within a ~3-day window). Replaces the technical workbench source-network route''s prior in-memory O(n^2) recompute-per-request.';


--
-- Name: signal_escalation_history; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.signal_escalation_history (
    escalation_id uuid DEFAULT gen_random_uuid() NOT NULL,
    signal_id uuid NOT NULL,
    probability character varying(10),
    impact character varying(10),
    confidence character varying(10),
    escalation_decision character varying(20),
    reason text,
    escalated_by character varying(50) DEFAULT 'system'::character varying,
    escalated_at timestamp with time zone DEFAULT now()
);


--
-- Name: TABLE signal_escalation_history; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.signal_escalation_history IS 'Audit trail of escalation decisions. Written by the daily validation job only when a signal''s escalation_decision changes from its last logged value — not on every threat-assessment page read.';


--
-- Name: source_registry_by_tier; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.source_registry_by_tier WITH (security_invoker='true') AS
 SELECT source_id,
    source_name,
    category,
    priority_rank,
    reliability_score,
    reliability_tier,
    accuracy_ratio,
    false_positive_rate,
    accuracy_sample_size,
    accuracy_last_updated,
    active
   FROM public.intelligence_source_registry
  WHERE (active = true)
  ORDER BY reliability_tier, reliability_score DESC;


--
-- Name: VIEW source_registry_by_tier; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON VIEW public.source_registry_by_tier IS 'Quick look at which active sources are TIER_1 (high-reliability) vs TIER_4 (unreliable).';


--
-- Name: source_reliability_snapshot; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.source_reliability_snapshot (
    snapshot_id uuid DEFAULT gen_random_uuid() NOT NULL,
    source_id uuid NOT NULL,
    reliability_score numeric(4,3) NOT NULL,
    reliability_tier text NOT NULL,
    accuracy_ratio numeric(3,2),
    false_positive_rate numeric(3,2),
    accuracy_sample_size integer,
    snapshotted_at timestamp with time zone DEFAULT now()
);


--
-- Name: TABLE source_reliability_snapshot; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.source_reliability_snapshot IS 'One row per source per daily validation-job run. Lets source-network report real 30-day trending instead of hardcoded placeholder data — until 30 days of history accumulate, trending reports insufficient_data honestly.';


--
-- Name: watchlist_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.watchlist_items (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    brief_id uuid NOT NULL,
    item_text text NOT NULL,
    query jsonb DEFAULT '{}'::jsonb NOT NULL,
    approved_by text,
    approved_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: TABLE watchlist_items; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.watchlist_items IS 'Phase A Stage 14: Intelligence-Lead-curated forward-watch items on a brief. query drives next-cycle materialisation matching.';


--
-- Name: watchlist_tracking; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.watchlist_tracking (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    watchlist_item_id uuid NOT NULL,
    event_id uuid,
    materialized boolean DEFAULT false NOT NULL,
    materialized_at timestamp with time zone,
    match_score numeric(4,3),
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: TABLE watchlist_tracking; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.watchlist_tracking IS 'Phase A post-brief automation: links a watchlist_item to the next-cycle signal that materialised its forward-watch prediction.';


--
-- Name: incident_alert_sends id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incident_alert_sends ALTER COLUMN id SET DEFAULT nextval('public.incident_alert_sends_id_seq'::regclass);


--
-- Name: alert_silences alert_silences_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alert_silences
    ADD CONSTRAINT alert_silences_pkey PRIMARY KEY (id);


--
-- Name: alert_sites alert_sites_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alert_sites
    ADD CONSTRAINT alert_sites_pkey PRIMARY KEY (id);


--
-- Name: alert_sources alert_sources_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alert_sources
    ADD CONSTRAINT alert_sources_pkey PRIMARY KEY (source_key);


--
-- Name: alerts alerts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alerts
    ADD CONSTRAINT alerts_pkey PRIMARY KEY (id);


--
-- Name: brief_lessons_learned brief_lessons_learned_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.brief_lessons_learned
    ADD CONSTRAINT brief_lessons_learned_pkey PRIMARY KEY (id);


--
-- Name: captains_daily_briefs captains_daily_briefs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.captains_daily_briefs
    ADD CONSTRAINT captains_daily_briefs_pkey PRIMARY KEY (id);


--
-- Name: content_signals content_signals_event_id_text_uq; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content_signals
    ADD CONSTRAINT content_signals_event_id_text_uq UNIQUE (event_id_text);


--
-- Name: content_signals content_signals_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content_signals
    ADD CONSTRAINT content_signals_pkey PRIMARY KEY (id);


--
-- Name: downdetector_baseline_history downdetector_baseline_history_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.downdetector_baseline_history
    ADD CONSTRAINT downdetector_baseline_history_pkey PRIMARY KEY (id);


--
-- Name: downdetector_learned_thresholds downdetector_learned_thresholds_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.downdetector_learned_thresholds
    ADD CONSTRAINT downdetector_learned_thresholds_pkey PRIMARY KEY (id);


--
-- Name: downdetector_learned_thresholds downdetector_learned_thresholds_source_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.downdetector_learned_thresholds
    ADD CONSTRAINT downdetector_learned_thresholds_source_name_key UNIQUE (source_name);


--
-- Name: emergency_alert_feed_state emergency_alert_feed_state_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.emergency_alert_feed_state
    ADD CONSTRAINT emergency_alert_feed_state_pkey PRIMARY KEY (source_key);


--
-- Name: emergency_alert_source_integrity emergency_alert_source_integrity_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.emergency_alert_source_integrity
    ADD CONSTRAINT emergency_alert_source_integrity_pkey PRIMARY KEY (source_key);


--
-- Name: emergency_alert_summary_state emergency_alert_summary_state_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.emergency_alert_summary_state
    ADD CONSTRAINT emergency_alert_summary_state_pkey PRIMARY KEY (id);


--
-- Name: external_fetch_usage external_fetch_usage_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.external_fetch_usage
    ADD CONSTRAINT external_fetch_usage_pkey PRIMARY KEY (provider, billing_cycle_start);


--
-- Name: incident_alert_sends incident_alert_sends_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incident_alert_sends
    ADD CONSTRAINT incident_alert_sends_pkey PRIMARY KEY (id);


--
-- Name: incident_alert_state incident_alert_state_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incident_alert_state
    ADD CONSTRAINT incident_alert_state_pkey PRIMARY KEY (incident_key);


--
-- Name: intelligence_briefs intelligence_briefs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_briefs
    ADD CONSTRAINT intelligence_briefs_pkey PRIMARY KEY (brief_id);


--
-- Name: intelligence_delivery_attempts intelligence_delivery_attempts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_delivery_attempts
    ADD CONSTRAINT intelligence_delivery_attempts_pkey PRIMARY KEY (attempt_id);


--
-- Name: intelligence_event_validation intelligence_event_validation_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_event_validation
    ADD CONSTRAINT intelligence_event_validation_pkey PRIMARY KEY (validation_id);


--
-- Name: intelligence_events intelligence_events_dedup_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_events
    ADD CONSTRAINT intelligence_events_dedup_hash_key UNIQUE (dedup_hash);


--
-- Name: intelligence_events intelligence_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_events
    ADD CONSTRAINT intelligence_events_pkey PRIMARY KEY (event_id);


--
-- Name: intelligence_incident_snapshots intelligence_incident_snapshots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_incident_snapshots
    ADD CONSTRAINT intelligence_incident_snapshots_pkey PRIMARY KEY (incident_key);


--
-- Name: intelligence_notes intelligence_notes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_notes
    ADD CONSTRAINT intelligence_notes_pkey PRIMARY KEY (id);


--
-- Name: intelligence_product_refreshes intelligence_product_refreshes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_product_refreshes
    ADD CONSTRAINT intelligence_product_refreshes_pkey PRIMARY KEY (id);


--
-- Name: intelligence_products intelligence_products_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_products
    ADD CONSTRAINT intelligence_products_pkey PRIMARY KEY (product_key, generated_for);


--
-- Name: intelligence_products_revisions intelligence_products_revisions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_products_revisions
    ADD CONSTRAINT intelligence_products_revisions_pkey PRIMARY KEY (revision_id);


--
-- Name: intelligence_source_health intelligence_source_health_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_source_health
    ADD CONSTRAINT intelligence_source_health_pkey PRIMARY KEY (health_id);


--
-- Name: intelligence_source_registry intelligence_source_registry_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_source_registry
    ADD CONSTRAINT intelligence_source_registry_pkey PRIMARY KEY (source_id);


--
-- Name: intelligence_source_registry intelligence_source_registry_source_ref_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_source_registry
    ADD CONSTRAINT intelligence_source_registry_source_ref_key UNIQUE (source_ref);


--
-- Name: ori_source_documents ori_source_documents_file_path_content_sha_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ori_source_documents
    ADD CONSTRAINT ori_source_documents_file_path_content_sha_key UNIQUE (file_path, content_sha);


--
-- Name: ori_source_documents ori_source_documents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ori_source_documents
    ADD CONSTRAINT ori_source_documents_pkey PRIMARY KEY (document_id);


--
-- Name: signal_corroboration signal_corroboration_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.signal_corroboration
    ADD CONSTRAINT signal_corroboration_pkey PRIMARY KEY (corroboration_id);


--
-- Name: signal_escalation_history signal_escalation_history_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.signal_escalation_history
    ADD CONSTRAINT signal_escalation_history_pkey PRIMARY KEY (escalation_id);


--
-- Name: source_reliability_snapshot source_reliability_snapshot_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_reliability_snapshot
    ADD CONSTRAINT source_reliability_snapshot_pkey PRIMARY KEY (snapshot_id);


--
-- Name: watchlist_items watchlist_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.watchlist_items
    ADD CONSTRAINT watchlist_items_pkey PRIMARY KEY (id);


--
-- Name: watchlist_tracking watchlist_tracking_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.watchlist_tracking
    ADD CONSTRAINT watchlist_tracking_pkey PRIMARY KEY (id);


--
-- Name: downdetector_baseline_history_source_observed_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX downdetector_baseline_history_source_observed_idx ON public.downdetector_baseline_history USING btree (source_name, observed_at DESC);


--
-- Name: idx_alert_silences_active_window; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_alert_silences_active_window ON public.alert_silences USING btree (starts_at, ends_at);


--
-- Name: idx_alert_sites_identity; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX idx_alert_sites_identity ON public.alert_sites USING btree (name, address, site_type);


--
-- Name: idx_alert_sites_postcode; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_alert_sites_postcode ON public.alert_sites USING btree (postcode) WHERE active;


--
-- Name: idx_alert_sites_state; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_alert_sites_state ON public.alert_sites USING btree (state) WHERE active;


--
-- Name: idx_alerts_canonical_url; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX idx_alerts_canonical_url ON public.alerts USING btree (canonical_url) WHERE (canonical_url IS NOT NULL);


--
-- Name: idx_alerts_event_key; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX idx_alerts_event_key ON public.alerts USING btree (source_key, event_key);


--
-- Name: idx_alerts_is_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_alerts_is_active ON public.alerts USING btree (is_active);


--
-- Name: idx_alerts_jurisdiction; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_alerts_jurisdiction ON public.alerts USING btree (jurisdiction);


--
-- Name: idx_alerts_last_seen_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_alerts_last_seen_at ON public.alerts USING btree (last_seen_at DESC);


--
-- Name: idx_alerts_severity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_alerts_severity ON public.alerts USING btree (severity);


--
-- Name: idx_cdb_brief_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_cdb_brief_date ON public.captains_daily_briefs USING btree (brief_date DESC);


--
-- Name: idx_cdb_generated_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_cdb_generated_at ON public.captains_daily_briefs USING btree (generated_at DESC);


--
-- Name: idx_content_signals_captain_focus; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_content_signals_captain_focus ON public.content_signals USING btree (captain_focus) WHERE (captain_focus = true);


--
-- Name: idx_content_signals_domain; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_content_signals_domain ON public.content_signals USING btree (domain, rank_score DESC);


--
-- Name: idx_content_signals_event_id_fk; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_content_signals_event_id_fk ON public.content_signals USING btree (event_id);


--
-- Name: idx_content_signals_pillar; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_content_signals_pillar ON public.content_signals USING btree (pillar_key);


--
-- Name: idx_content_signals_rank_score; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_content_signals_rank_score ON public.content_signals USING btree (rank_score DESC);


--
-- Name: idx_content_signals_scored_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_content_signals_scored_at ON public.content_signals USING btree (scored_at DESC);


--
-- Name: idx_ib_generated_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ib_generated_at ON public.intelligence_briefs USING btree (generated_at DESC);


--
-- Name: idx_ib_period; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ib_period ON public.intelligence_briefs USING btree (period_start, period_end);


--
-- Name: idx_ibriefs_approval_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ibriefs_approval_status ON public.intelligence_briefs USING btree (approval_status);


--
-- Name: idx_ie_brief_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ie_brief_id ON public.intelligence_events USING btree (brief_id);


--
-- Name: idx_ie_canonical_url; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ie_canonical_url ON public.intelligence_events USING btree (canonical_url) WHERE (canonical_url IS NOT NULL);


--
-- Name: idx_ie_collected_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ie_collected_at ON public.intelligence_events USING btree (collected_at DESC);


--
-- Name: idx_ie_dedup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ie_dedup ON public.intelligence_events USING btree (dedup_hash);


--
-- Name: idx_ie_event_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ie_event_type ON public.intelligence_events USING btree (event_type);


--
-- Name: idx_ie_exec_rel; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ie_exec_rel ON public.intelligence_events USING btree (executive_relevance);


--
-- Name: idx_ie_rank_score; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ie_rank_score ON public.intelligence_events USING btree (rank_score DESC);


--
-- Name: idx_ie_source_document; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ie_source_document ON public.intelligence_events USING btree (source_document_id);


--
-- Name: idx_ie_source_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ie_source_id ON public.intelligence_events USING btree (source_id);


--
-- Name: idx_ie_suppressed; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ie_suppressed ON public.intelligence_events USING btree (suppressed);


--
-- Name: idx_ie_themes_gin; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ie_themes_gin ON public.intelligence_events USING gin (resilience_themes);


--
-- Name: idx_ievents_canonical; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ievents_canonical ON public.intelligence_events USING btree (canonical_signal_id);


--
-- Name: idx_ievents_signal_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ievents_signal_status ON public.intelligence_events USING btree (signal_status);


--
-- Name: idx_intelligence_briefs_morning_cycle_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_intelligence_briefs_morning_cycle_id ON public.intelligence_briefs USING btree (morning_cycle_id);


--
-- Name: idx_intelligence_event_validation_accuracy; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_intelligence_event_validation_accuracy ON public.intelligence_event_validation USING btree (source_id, is_accurate);


--
-- Name: INDEX idx_intelligence_event_validation_accuracy; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON INDEX public.idx_intelligence_event_validation_accuracy IS 'Fast aggregation: true_positive and false_positive counts per source.';


--
-- Name: idx_intelligence_event_validation_event; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_intelligence_event_validation_event ON public.intelligence_event_validation USING btree (event_id);


--
-- Name: INDEX idx_intelligence_event_validation_event; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON INDEX public.idx_intelligence_event_validation_event IS 'Lookup: validation status of a specific event.';


--
-- Name: idx_intelligence_event_validation_source; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_intelligence_event_validation_source ON public.intelligence_event_validation USING btree (source_id, validated_at DESC);


--
-- Name: INDEX idx_intelligence_event_validation_source; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON INDEX public.idx_intelligence_event_validation_source IS 'Fast lookup: accuracy data for a source ordered by recency.';


--
-- Name: idx_intelligence_events_disposition; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_intelligence_events_disposition ON public.intelligence_events USING btree (disposition) WHERE (disposition IS NOT NULL);


--
-- Name: idx_intelligence_events_mission_relevance; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_intelligence_events_mission_relevance ON public.intelligence_events USING btree (mission_relevance) WHERE (mission_relevance IS NOT NULL);


--
-- Name: idx_intelligence_events_unactioned; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_intelligence_events_unactioned ON public.intelligence_events USING btree (rank_score DESC) WHERE ((actioned = false) AND (suppressed = false));


--
-- Name: idx_ish_checked_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ish_checked_at ON public.intelligence_source_health USING btree (checked_at DESC);


--
-- Name: idx_ish_source_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ish_source_id ON public.intelligence_source_health USING btree (source_id);


--
-- Name: idx_isr_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_isr_active ON public.intelligence_source_registry USING btree (active);


--
-- Name: idx_isr_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_isr_category ON public.intelligence_source_registry USING btree (category);


--
-- Name: idx_isr_priority; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_isr_priority ON public.intelligence_source_registry USING btree (priority_rank);


--
-- Name: idx_lessons_brief; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_lessons_brief ON public.brief_lessons_learned USING btree (brief_id);


--
-- Name: idx_ori_source_documents_superseded_by_fk; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_ori_source_documents_superseded_by_fk ON public.ori_source_documents USING btree (superseded_by);


--
-- Name: idx_osd_brief_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_osd_brief_date ON public.ori_source_documents USING btree (brief_date DESC);


--
-- Name: idx_osd_sha; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_osd_sha ON public.ori_source_documents USING btree (content_sha);


--
-- Name: idx_osd_source_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_osd_source_id ON public.ori_source_documents USING btree (source_id);


--
-- Name: idx_signal_corroboration_corroborating; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_signal_corroboration_corroborating ON public.signal_corroboration USING btree (corroborating_signal_id);


--
-- Name: idx_signal_corroboration_signal; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_signal_corroboration_signal ON public.signal_corroboration USING btree (signal_id, confirmation_count DESC);


--
-- Name: idx_signal_escalation_history_signal; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_signal_escalation_history_signal ON public.signal_escalation_history USING btree (signal_id, escalated_at DESC);


--
-- Name: idx_source_reliability_snapshot_source_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_source_reliability_snapshot_source_time ON public.source_reliability_snapshot USING btree (source_id, snapshotted_at DESC);


--
-- Name: idx_watchlist_items_brief; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_watchlist_items_brief ON public.watchlist_items USING btree (brief_id);


--
-- Name: idx_watchlist_track_event; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_watchlist_track_event ON public.watchlist_tracking USING btree (event_id);


--
-- Name: idx_watchlist_track_item; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_watchlist_track_item ON public.watchlist_tracking USING btree (watchlist_item_id);


--
-- Name: idx_watchlist_track_pending; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_watchlist_track_pending ON public.watchlist_tracking USING btree (materialized);


--
-- Name: incident_alert_sends_sent_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX incident_alert_sends_sent_at ON public.incident_alert_sends USING btree (mode, sent_at DESC);


--
-- Name: incident_alert_state_event_ids_gin; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX incident_alert_state_event_ids_gin ON public.incident_alert_state USING gin (event_ids);


--
-- Name: intel_delivery_attempt_no_uq; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX intel_delivery_attempt_no_uq ON public.intelligence_delivery_attempts USING btree (brief_table, brief_id, channel, content_hash, attempt_no);


--
-- Name: intel_delivery_brief_ix; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX intel_delivery_brief_ix ON public.intelligence_delivery_attempts USING btree (brief_table, brief_id, channel);


--
-- Name: intel_delivery_interrupted_ix; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX intel_delivery_interrupted_ix ON public.intelligence_delivery_attempts USING btree (started_at) WHERE (state = 'sending'::text);


--
-- Name: intel_delivery_one_confirmed_primary_uq; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX intel_delivery_one_confirmed_primary_uq ON public.intelligence_delivery_attempts USING btree (brief_table, brief_id, channel, content_hash) WHERE ((kind = 'PRIMARY'::text) AND (outcome = 'CONFIRMED'::text) AND (planned_chunks = '[]'::jsonb));


--
-- Name: intel_delivery_one_resend_uq; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX intel_delivery_one_resend_uq ON public.intelligence_delivery_attempts USING btree (brief_table, brief_id, channel, content_hash) WHERE (kind = 'AUTHORISED_RECOVERY_RESEND'::text);


--
-- Name: intelligence_incident_snapshots_snapshot_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX intelligence_incident_snapshots_snapshot_at ON public.intelligence_incident_snapshots USING btree (snapshot_at DESC);


--
-- Name: intelligence_notes_created_at_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX intelligence_notes_created_at_idx ON public.intelligence_notes USING btree (created_at DESC);


--
-- Name: intelligence_notes_status_idx; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX intelligence_notes_status_idx ON public.intelligence_notes USING btree (status);


--
-- Name: intelligence_product_refreshes_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX intelligence_product_refreshes_lookup ON public.intelligence_product_refreshes USING btree (product_key, cadence, as_of DESC);


--
-- Name: intelligence_delivery_attempts intelligence_delivery_attempts_guard_trg; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER intelligence_delivery_attempts_guard_trg BEFORE DELETE OR UPDATE ON public.intelligence_delivery_attempts FOR EACH ROW EXECUTE FUNCTION public.intelligence_delivery_attempts_guard();


--
-- Name: intelligence_delivery_attempts intelligence_delivery_attempts_no_truncate_trg; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER intelligence_delivery_attempts_no_truncate_trg BEFORE TRUNCATE ON public.intelligence_delivery_attempts FOR EACH STATEMENT EXECUTE FUNCTION public.intelligence_delivery_attempts_no_truncate();


--
-- Name: intelligence_notes intelligence_notes_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER intelligence_notes_updated_at BEFORE UPDATE ON public.intelligence_notes FOR EACH ROW EXECUTE FUNCTION public.set_intelligence_notes_updated_at();


--
-- Name: intelligence_product_refreshes intelligence_product_refreshes_append_only; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER intelligence_product_refreshes_append_only BEFORE DELETE OR UPDATE ON public.intelligence_product_refreshes FOR EACH ROW EXECUTE FUNCTION public.intelligence_history_append_only();


--
-- Name: intelligence_product_refreshes intelligence_product_refreshes_no_truncate; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER intelligence_product_refreshes_no_truncate BEFORE TRUNCATE ON public.intelligence_product_refreshes FOR EACH STATEMENT EXECUTE FUNCTION public.intelligence_history_append_only();


--
-- Name: intelligence_products intelligence_products_a_no_truncate; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER intelligence_products_a_no_truncate BEFORE TRUNCATE ON public.intelligence_products FOR EACH STATEMENT EXECUTE FUNCTION public.intelligence_history_append_only();


--
-- Name: intelligence_products intelligence_products_archive_del_trg; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER intelligence_products_archive_del_trg BEFORE DELETE ON public.intelligence_products FOR EACH ROW EXECUTE FUNCTION public.intelligence_products_archive();


--
-- Name: intelligence_products intelligence_products_archive_trg; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER intelligence_products_archive_trg BEFORE UPDATE ON public.intelligence_products FOR EACH ROW WHEN (((old.title IS DISTINCT FROM new.title) OR (old.summary IS DISTINCT FROM new.summary) OR (old.sections IS DISTINCT FROM new.sections) OR (old.exceptions IS DISTINCT FROM new.exceptions) OR (old.body_md IS DISTINCT FROM new.body_md))) EXECUTE FUNCTION public.intelligence_products_archive();


--
-- Name: intelligence_products intelligence_products_legacy_fill_trg; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER intelligence_products_legacy_fill_trg BEFORE INSERT OR UPDATE ON public.intelligence_products FOR EACH ROW EXECUTE FUNCTION public.intelligence_products_legacy_fill();


--
-- Name: intelligence_products_revisions intelligence_products_revisions_append_only; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER intelligence_products_revisions_append_only BEFORE DELETE OR UPDATE ON public.intelligence_products_revisions FOR EACH ROW EXECUTE FUNCTION public.intelligence_history_append_only();


--
-- Name: intelligence_products_revisions intelligence_products_revisions_no_truncate; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER intelligence_products_revisions_no_truncate BEFORE TRUNCATE ON public.intelligence_products_revisions FOR EACH STATEMENT EXECUTE FUNCTION public.intelligence_history_append_only();


--
-- Name: alerts alerts_source_key_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alerts
    ADD CONSTRAINT alerts_source_key_fkey FOREIGN KEY (source_key) REFERENCES public.alert_sources(source_key) ON DELETE CASCADE;


--
-- Name: brief_lessons_learned brief_lessons_learned_brief_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.brief_lessons_learned
    ADD CONSTRAINT brief_lessons_learned_brief_id_fkey FOREIGN KEY (brief_id) REFERENCES public.intelligence_briefs(brief_id) ON DELETE CASCADE;


--
-- Name: content_signals content_signals_event_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.content_signals
    ADD CONSTRAINT content_signals_event_id_fk FOREIGN KEY (event_id) REFERENCES public.intelligence_events(event_id) ON DELETE CASCADE NOT VALID;


--
-- Name: incident_alert_sends incident_alert_sends_incident_key_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.incident_alert_sends
    ADD CONSTRAINT incident_alert_sends_incident_key_fkey FOREIGN KEY (incident_key) REFERENCES public.incident_alert_state(incident_key) ON DELETE CASCADE;


--
-- Name: intelligence_delivery_attempts intelligence_delivery_attempts_supersedes_attempt_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_delivery_attempts
    ADD CONSTRAINT intelligence_delivery_attempts_supersedes_attempt_id_fkey FOREIGN KEY (supersedes_attempt_id) REFERENCES public.intelligence_delivery_attempts(attempt_id);


--
-- Name: intelligence_event_validation intelligence_event_validation_event_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_event_validation
    ADD CONSTRAINT intelligence_event_validation_event_id_fkey FOREIGN KEY (event_id) REFERENCES public.intelligence_events(event_id) ON DELETE CASCADE;


--
-- Name: intelligence_event_validation intelligence_event_validation_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_event_validation
    ADD CONSTRAINT intelligence_event_validation_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.intelligence_source_registry(source_id) ON DELETE CASCADE;


--
-- Name: intelligence_events intelligence_events_brief_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_events
    ADD CONSTRAINT intelligence_events_brief_id_fkey FOREIGN KEY (brief_id) REFERENCES public.intelligence_briefs(brief_id) ON DELETE SET NULL;


--
-- Name: intelligence_events intelligence_events_canonical_signal_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_events
    ADD CONSTRAINT intelligence_events_canonical_signal_id_fkey FOREIGN KEY (canonical_signal_id) REFERENCES public.intelligence_events(event_id);


--
-- Name: intelligence_events intelligence_events_source_document_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_events
    ADD CONSTRAINT intelligence_events_source_document_id_fkey FOREIGN KEY (source_document_id) REFERENCES public.ori_source_documents(document_id);


--
-- Name: intelligence_events intelligence_events_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_events
    ADD CONSTRAINT intelligence_events_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.intelligence_source_registry(source_id);


--
-- Name: intelligence_source_health intelligence_source_health_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intelligence_source_health
    ADD CONSTRAINT intelligence_source_health_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.intelligence_source_registry(source_id) ON DELETE CASCADE;


--
-- Name: ori_source_documents ori_source_documents_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ori_source_documents
    ADD CONSTRAINT ori_source_documents_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.intelligence_source_registry(source_id);


--
-- Name: ori_source_documents ori_source_documents_superseded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ori_source_documents
    ADD CONSTRAINT ori_source_documents_superseded_by_fkey FOREIGN KEY (superseded_by) REFERENCES public.ori_source_documents(document_id);


--
-- Name: signal_corroboration signal_corroboration_corroborating_signal_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.signal_corroboration
    ADD CONSTRAINT signal_corroboration_corroborating_signal_id_fkey FOREIGN KEY (corroborating_signal_id) REFERENCES public.intelligence_events(event_id) ON DELETE CASCADE;


--
-- Name: signal_corroboration signal_corroboration_signal_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.signal_corroboration
    ADD CONSTRAINT signal_corroboration_signal_id_fkey FOREIGN KEY (signal_id) REFERENCES public.intelligence_events(event_id) ON DELETE CASCADE;


--
-- Name: signal_escalation_history signal_escalation_history_signal_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.signal_escalation_history
    ADD CONSTRAINT signal_escalation_history_signal_id_fkey FOREIGN KEY (signal_id) REFERENCES public.intelligence_events(event_id) ON DELETE CASCADE;


--
-- Name: source_reliability_snapshot source_reliability_snapshot_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.source_reliability_snapshot
    ADD CONSTRAINT source_reliability_snapshot_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.intelligence_source_registry(source_id) ON DELETE CASCADE;


--
-- Name: watchlist_items watchlist_items_brief_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.watchlist_items
    ADD CONSTRAINT watchlist_items_brief_id_fkey FOREIGN KEY (brief_id) REFERENCES public.intelligence_briefs(brief_id) ON DELETE CASCADE;


--
-- Name: watchlist_tracking watchlist_tracking_event_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.watchlist_tracking
    ADD CONSTRAINT watchlist_tracking_event_id_fkey FOREIGN KEY (event_id) REFERENCES public.intelligence_events(event_id);


--
-- Name: watchlist_tracking watchlist_tracking_watchlist_item_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.watchlist_tracking
    ADD CONSTRAINT watchlist_tracking_watchlist_item_id_fkey FOREIGN KEY (watchlist_item_id) REFERENCES public.watchlist_items(id) ON DELETE CASCADE;


--
-- PostgreSQL database dump complete
--


