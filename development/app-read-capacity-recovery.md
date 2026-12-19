# App-GET capacity recovery — existing Edge Function v12

Incident 2026-12-19 19:44 UTC: authenticated GET 503 while the REST host read returned 200; exactly 6067 V3 receipts in the fixed 24h window (one active series, one host). The live index.ts explicitly throws beyond 5000. The independent database quota problem is not the cause of this 503.

Change: consume the exact initial count with progressive 1000-row pages (server clamping supported); stream summaries without keeping all receipt rows, preserve the original cutoff/ordering, exact counts, latest receipt and first 30 candidate decisions/reasons. Empty, duplicate, incomplete or oversized pages are checked; no fabricated data. Authentication, native accounting, trade history, finance, relay, Writer and schema unchanged.

## Deployment — only after independent review and merge
- Existing Pages head before change: 71806dd95540f103aef767daf85a3056652b1c0d. Use normal PR review/merge.
- Read back deployed `krypto-app-read` v12; preserve exact authenticated source/settings for rollback in the authorized deployment context, not GitHub. Verify index.ts SHA256 `d79e086d8098471560b3f5d767081f362f307c57f6d25c40a4eb26ae4f67289e`; unchanged accounting helper SHA256 `082fee0966c81a8ed7897e0ad8d33386b9e56d6c4f28947804620fba63754319`. Stop on drift.
- Apply `app-read-capacity-v12.patch` to exact live index.ts, verify resulting SHA256 `048c328597dab603c3e8d5c841fda0dc3184230f843edda0bdcf1426a8d3342b`. Add approved `app-journal-window-reader.mjs` (SHA256 `7691aabcca28c9e2b2d5586a243b8876c5bcb4fba8a1b651b93bf9d1f538c130`). Redeploy only the existing Edge Function, keep verify_jwt=false and existing own bearer authorization; no secrets or key hashes committed.
- Read back deployed files/settings, verify actual authenticated GET and exact counts against a contemporaneous original cloud query plus actual App display. Rollback by redeploying exact prior v12 files/config. No Writer action.
- `node --test development/app-journal-window-reader.test.mjs`: 7 tests passed; simulated authenticated original v12 GET with 6067 receipts returned 503, exact patched source returned 200 with all 6067, 3034 fixture candidates, 7 journal page requests and unchanged unauthorized 401. Syntax and exact patch replay PASS. Not a productive GET/approval proof.
