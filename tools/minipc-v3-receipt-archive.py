"""Canonical existing archive_operator.py V3 function.
Dependencies archive(), TARGETS, json and Counter belong to the existing operator.
No service or second scheduled task.
"""
def v3_daily_archive(conn, cap=20):
    # The protected migration is deliberately a separate gate.
    # This function never alters permissions, schema or the immutable trigger.
    ready = conn.execute("""SELECT
        has_table_privilege(current_user,'public.v3_paper_event_receipts','SELECT')
        AND has_column_privilege(current_user,'public.v3_paper_event_receipts','payload','UPDATE')
        AND to_regprocedure('public.v3_paper_archive_eligible_v1(text,text,text,timestamp with time zone,timestamp with time zone,jsonb)') IS NOT NULL""").fetchone()[0]
    if not ready:
        print('V3_RETENTION_PROTECTED_MIGRATION_PENDING',flush=True)
        return
    folders = tuple(p / 'V3-Receipts' for p in TARGETS)
    for folder in folders:
        folder.mkdir(exist_ok=True)
    total=0
    condition = """public.v3_paper_archive_eligible_v1(t.series_id,t.candidate_id,t.phase,t.source_known_at,t.received_at,t.payload)"""
    for _ in range(cap):
        rows=[r[0] for r in conn.execute(
            "SELECT row_to_json(t)::text FROM public.v3_paper_event_receipts t WHERE "+condition+
            " ORDER BY t.received_at,t.event_id LIMIT 1000").fetchall()]
        if not rows:
            break
        name=archive(rows, table='public.v3_paper_event_receipts', targets=folders,
                     prefix='v3-receipts-v1-', retention_days=7)
        digest=name[len('v3-receipts-v1-'):-len('.jsonl.gz')]
        with conn.transaction():
            changed=conn.execute("""
                UPDATE public.v3_paper_event_receipts t SET payload=jsonb_build_object(
                    'kind',t.payload->'kind','real_money_actions',false,'orders',false,
                    'archive_v1',jsonb_build_object('archive_sha256',%s::text,'original_content_sha256',t.content_sha256))
                FROM unnest(%s::text[]) a(raw)
                WHERE t.event_id=(json_populate_record(NULL::public.v3_paper_event_receipts,a.raw::json)).event_id
                  AND row_to_json(t)::text=a.raw AND """+condition+"""
                RETURNING t.event_id,t.content_sha256""",(digest,rows)).fetchall()
            expected=Counter((r['event_id'],r['content_sha256']) for r in (json.loads(row) for row in rows))
            if Counter(changed)!=expected:
                raise RuntimeError('V3_ARCHIVE_EXACT_TRANSITION_ROLLBACK')
        total+=len(rows)
        print('V3_ARCHIVE_DETAIL_COMPACTED',len(rows),name,flush=True)
    print('V3_ARCHIVE_DETAIL_TOTAL',total,flush=True)
