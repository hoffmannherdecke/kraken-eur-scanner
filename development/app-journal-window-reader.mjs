// Existing 24h app journal projection; no authentication or database mutations.
export async function appJournalWindow(read, seriesId, at, since, decisionPhases) {
  const filters = {
    select: "event_id,candidate_id,pair,phase,result,source_known_at,received_at,payload->data->p4_reason_codes",
    series_id: "eq." + seriesId,
    source_known_at: "gte." + since,
    received_at: "lte." + at,
    order: "source_known_at.desc,received_at.desc,event_id.asc",
    limit: "1000",
  };
  const first = await read("v3_paper_event_receipts", filters, true);
  if (!Number.isSafeInteger(first.total) || first.total < 0) throw Error("Invalid cloud journal count");
  const ids = new Set(), candidates = new Set(), last = new Map(), reasons = new Map();
  let fills = 0, exits = 0, latest = null;
  function consume(rows) {
    if (!Array.isArray(rows) || ids.size + rows.length > first.total) throw Error("Inconsistent cloud journal");
    for (const e of rows) {
      if (typeof e.event_id !== "string" || !e.event_id || ids.has(e.event_id)) throw Error("Inconsistent cloud journal");
      ids.add(e.event_id);
      candidates.add(e.candidate_id);
      if (!reasons.has(e.candidate_id) && Array.isArray(e.p4_reason_codes))
        reasons.set(e.candidate_id, e.p4_reason_codes.filter(r => typeof r === "string").slice(0, 30));
      if (decisionPhases.has(e.phase) && !last.has(e.candidate_id) && last.size < 30) last.set(e.candidate_id, e);
      if (e.phase === "PAPER_FILL" && e.result === "PAPER_FILLED") fills++;
      if (e.phase === "PAPER_EXIT" && e.result === "CLOSED") exits++;
      if (!latest || Date.parse(e.received_at) > Date.parse(latest)) latest = e.received_at;
    }
  }
  consume(first.rows);
  // Exact initial count and received_at cutoff make progress finite; the API
  // may return fewer than 1000 rows per page. Never drop or invent receipts.
  while (ids.size < first.total) {
    const next = await read("v3_paper_event_receipts", {...filters, offset: String(ids.size)});
    if (!Array.isArray(next.rows) || next.rows.length === 0) throw Error("Incomplete cloud journal");
    consume(next.rows);
  }
  return {
    events_count: ids.size, candidate_count: candidates.size, fill_count: fills,
    exit_count: exits, latest_receipt: latest,
    decisions: Array.from(last.values()).map(e => ({
      candidate_id: e.candidate_id, pair: e.pair, phase: e.phase, result: e.result,
      source_known_at: e.source_known_at, received_at: e.received_at,
      reasons: reasons.get(e.candidate_id) ?? [],
    })),
  };
}
