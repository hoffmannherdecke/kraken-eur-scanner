-- PROTECTED CHANGE CANDIDATE. Deploy only from reviewed, merged main.
-- Current writer, trade receipts, relay and PK stay unchanged.
-- Archive detail only after exact dual archive/restore; local operator performs that gate.
-- This does not claim that permanent identity/hash metadata is size-free.
BEGIN;
SET LOCAL lock_timeout = '250ms';
SET LOCAL statement_timeout = '30s';

DO $guard$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_trigger t
        JOIN pg_proc f ON f.oid=t.tgfoid
        JOIN pg_namespace n ON n.oid=f.pronamespace
        WHERE t.tgrelid='public.v3_paper_event_receipts'::regclass
          AND t.tgname='v3_paper_immutable_update_delete_guard'
          AND t.tgenabled='O' AND NOT t.tgisinternal
          AND n.nspname='public' AND f.proname='v3_paper_refuse_mutating_receipts'
          AND btrim(f.prosrc,E' \n\r\t')=E'BEGIN\n  RAISE EXCEPTION ''immutable V3 Paper event may not be updated/deleted'';\nEND;'
    ) THEN
        RAISE EXCEPTION 'V3 receipt immutable guard drift; stop';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_class WHERE oid='public.v3_paper_event_receipts'::regclass AND relrowsecurity) THEN
        RAISE EXCEPTION 'V3 receipt RLS state drift; stop';
    END IF;
    IF has_table_privilege('shadow_archive_operator','public.v3_paper_event_receipts','INSERT')
       OR has_table_privilege('shadow_archive_operator','public.v3_paper_event_receipts','DELETE')
       OR has_column_privilege('shadow_archive_operator','public.v3_paper_event_receipts','payload','UPDATE') THEN
        RAISE EXCEPTION 'Archive role privilege drift; stop';
    END IF;
END
$guard$;

-- SQL invoker: no SECURITY DEFINER, no bypass RLS.
CREATE FUNCTION public.v3_paper_archive_eligible_v1(
    p_series_id text, p_candidate_id text, p_phase text,
    p_source_known_at timestamptz, p_received_at timestamptz, p_payload jsonb
) RETURNS boolean
LANGUAGE sql STABLE
SET search_path TO ''
AS $eligible$
    SELECT coalesce(
        p_phase IN ('SCANNER_CAPTURE','SOURCE_INPUT','FULL_REVIEW_ELIGIBILITY',
                    'MODEL_REQUEST','MODEL_RESPONSE','P4_VALIDATION',
                    'WAIT_WATCH','WAIT_RECHECK','WAIT_EXPIRY',
                    'FOLLOWUP_6H','FOLLOWUP_24H','FOLLOWUP_72H')
        AND p_source_known_at < now() - interval '7 days'
        AND p_received_at < now() - interval '7 days'
        AND p_payload->>'kind' = 'V3_EXPERIMENTAL_PAPER_CANDIDATE_EVENT_V1'
        AND p_payload->'real_money_actions' = 'false'::jsonb
        AND p_payload->'orders' = 'false'::jsonb
        AND NOT (p_payload ? 'archive_v1')
        AND EXISTS (
            SELECT 1 FROM public.v3_paper_event_receipts t
            WHERE t.series_id=p_series_id AND t.candidate_id=p_candidate_id
              AND t.phase='FOLLOWUP_72H' AND t.result IN ('CENSORED','MATURE_COMPLETE')
              AND t.source_known_at < now() - interval '7 days'
              AND t.received_at < now() - interval '7 days'
        )
        AND NOT EXISTS (
            SELECT 1 FROM public.v3_paper_event_receipts t
            WHERE t.series_id=p_series_id AND t.candidate_id=p_candidate_id
              AND (left(t.phase,6)='PAPER_'
                   OR t.result IN ('BUY_SCOUT','PAPER_FILLED','PARTIALLY_CLOSED')
                   OR t.source_known_at >= now() - interval '7 days'
                   OR t.received_at >= now() - interval '7 days')
        ),false);
$eligible$;
REVOKE ALL ON FUNCTION public.v3_paper_archive_eligible_v1(text,text,text,timestamptz,timestamptz,jsonb)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.v3_paper_archive_eligible_v1(text,text,text,timestamptz,timestamptz,jsonb)
    TO shadow_archive_operator;

-- One exception for the existing restricted host archive role.
-- All other applications/roles remain immutable; DELETE is always rejected.
CREATE OR REPLACE FUNCTION public.v3_paper_refuse_mutating_receipts()
RETURNS trigger LANGUAGE plpgsql SET search_path TO ''
AS $immutable$
DECLARE
    archive_digest text;
    expected jsonb;
BEGIN
    IF TG_OP <> 'UPDATE' OR current_user <> 'shadow_archive_operator' THEN
        RAISE EXCEPTION 'immutable V3 Paper event may not be updated/deleted';
    END IF;
    IF NOT public.v3_paper_archive_eligible_v1(OLD.series_id,OLD.candidate_id,OLD.phase,
        OLD.source_known_at,OLD.received_at,OLD.payload) THEN
        RAISE EXCEPTION 'V3 archive eligibility hold';
    END IF;
    IF (to_jsonb(NEW)-'payload') IS DISTINCT FROM (to_jsonb(OLD)-'payload') THEN
        RAISE EXCEPTION 'immutable V3 receipt identity/metadata/hash changed';
    END IF;
    archive_digest := NEW.payload #>> '{archive_v1,archive_sha256}';
    IF archive_digest IS NULL OR archive_digest !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'V3 archive digest missing';
    END IF;
    expected := jsonb_build_object(
        'kind',OLD.payload->'kind','real_money_actions',false,'orders',false,
        'archive_v1',jsonb_build_object('archive_sha256',archive_digest,
                                        'original_content_sha256',OLD.content_sha256));
    IF NEW.payload IS DISTINCT FROM expected THEN
        RAISE EXCEPTION 'V3 archive transition is not the exact compact marker';
    END IF;
    RETURN NEW;
END;
$immutable$;

-- SELECT for the existing local restricted archive role only, necessary for
-- the all-receipt candidate guard and exact archival compare. No INSERT/DELETE.
-- UPDATE is column-specific; the trigger additionally enforces all invariants.
GRANT SELECT ON public.v3_paper_event_receipts TO shadow_archive_operator;
GRANT UPDATE (payload) ON public.v3_paper_event_receipts TO shadow_archive_operator;
CREATE POLICY v3_archive_operator_select_v1 ON public.v3_paper_event_receipts
    FOR SELECT TO shadow_archive_operator USING (true);
CREATE POLICY v3_archive_operator_compact_v1 ON public.v3_paper_event_receipts
    FOR UPDATE TO shadow_archive_operator
    USING (public.v3_paper_archive_eligible_v1(series_id,candidate_id,phase,source_known_at,received_at,payload))
    WITH CHECK (
        payload->>'kind'='V3_EXPERIMENTAL_PAPER_CANDIDATE_EVENT_V1'
        AND jsonb_typeof(payload->'archive_v1')='object'
        AND payload#>>'{archive_v1,original_content_sha256}'=content_sha256
    );
-- Make dead tuples reusable promptly after bounded archival updates; no table rewrite.
ALTER TABLE public.v3_paper_event_receipts SET (
    autovacuum_vacuum_scale_factor = 0.05,
    autovacuum_vacuum_threshold = 1000
);
COMMIT;
