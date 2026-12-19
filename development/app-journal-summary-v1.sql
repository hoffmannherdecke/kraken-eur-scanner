-- Existing read-only app projection; no data changes, new tables or writer access.
-- Single MVCC snapshot for exact window counts and the 30 existing UI decisions.
create function public.krypto_app_journal_summary_v1(p_series_id text, p_at timestamptz)
returns jsonb
language sql stable security invoker
set search_path = ''
as $function$
with scoped as materialized (
  select event_id, candidate_id, pair, phase, result, source_known_at, received_at
  from public.v3_paper_event_receipts
  where series_id = p_series_id
    and source_known_at >= p_at - interval '24 hours'
    and received_at <= p_at
), counts as (
  select count(*) as events_count, count(distinct candidate_id) as candidate_count,
         count(*) filter (where phase = 'PAPER_FILL' and result = 'PAPER_FILLED') as fill_count,
         count(*) filter (where phase = 'PAPER_EXIT' and result = 'CLOSED') as exit_count,
         max(received_at) as latest_receipt
  from scoped
), recent as (
  select *
  from (
    select distinct on (candidate_id) *
    from scoped
    where phase in ('P4_VALIDATION','WAIT_RECHECK','WAIT_EXPIRY','WAIT_WATCH','PAPER_FILL','PAPER_EXIT')
    order by candidate_id, source_known_at desc, received_at desc, event_id asc
  ) by_candidate
  order by source_known_at desc, received_at desc, event_id asc
  limit 30
), decisions as (
  select coalesce(jsonb_agg(jsonb_build_object(
    'candidate_id', d.candidate_id, 'pair', d.pair, 'phase', d.phase, 'result', d.result,
    'source_known_at', d.source_known_at, 'received_at', d.received_at, 'reasons',
    coalesce((select jsonb_agg(reason order by ord)
              from (select reason, ord
                    from jsonb_array_elements(r.codes) with ordinality as x(reason, ord)
                    where jsonb_typeof(reason) = 'string'
                    order by ord limit 30) allowed), '[]'::jsonb)
  ) order by d.source_known_at desc, d.received_at desc, d.event_id asc), '[]'::jsonb) as rows
  from recent d
  left join lateral (
    select e.payload->'data'->'p4_reason_codes' as codes
    from public.v3_paper_event_receipts e
    where e.series_id = p_series_id and e.candidate_id = d.candidate_id
      and e.source_known_at >= p_at - interval '24 hours' and e.received_at <= p_at
      and jsonb_typeof(e.payload->'data'->'p4_reason_codes') = 'array'
    order by e.source_known_at desc, e.received_at desc, e.event_id asc
    limit 1
  ) r on true
)
select to_jsonb(counts) || jsonb_build_object('decisions', decisions.rows)
from counts cross join decisions;
$function$;
revoke all on function public.krypto_app_journal_summary_v1(text,timestamptz) from public, anon, authenticated;
grant execute on function public.krypto_app_journal_summary_v1(text,timestamptz) to service_role;
notify pgrst, 'reload schema';
