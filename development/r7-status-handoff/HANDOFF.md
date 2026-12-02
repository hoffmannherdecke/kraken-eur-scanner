# PR826 – native R7 accounting read-only status extension (source handoff)

Owner: existing V3 Fachowner #99; this is not a writer/release authorization or a second data producer. The original source is `run_position_sweep` in `paper_evaluator/v3_paper_position_protection_v1.py`: its returned `V3_NATIVE_POSITION_PROTECTION_CANDIDATE_V1` object includes `accounting = financial_snapshot(...)`, `checked_at_utc`, `series_id`, `pending_trade_acks`, `conflicts` and `open_positions_after`. The previously identified original host file is `Trading\State\v3-paper-position-protection.json`. Use that actual file; if its installed shape differs, stop and resolve the exact producer binding instead of guessing. The current reviewed watchdog blob is `f8dfaa7d6d66df5244e3fc7e916c4ad0f1dba071` (`tools/minipc-watchdog.ps1` on main).

## Executable owner integration

The three accompanying source/test files are ready to take over into the existing authorized owner lane. Do not copy the Pages branch into main or edit the immutable writer package. On the existing owner source worktree, obtain the exact three PR826 files (pin their handoff commit), copy `minipc_native_accounting_status.py` alongside the existing watchdog under `tools/`, copy `test_minipc_native_accounting_status.py` to its test location or run it beside the helper, then execute from the main worktree:

```powershell
# $Handoff is the directory holding the three reviewed PR826 files.
# $Repo is the owner's existing source worktree, NOT the running stage.
Set-Location -LiteralPath $Repo
$Patch=Join-Path $Handoff 'minipc-watchdog-accounting.patch'
git apply --check -- $Patch
if($LASTEXITCODE -ne 0){throw 'Exact watchdog contexts changed; reconcile only those anchors.'}
Copy-Item -LiteralPath (Join-Path $Handoff 'minipc_native_accounting_status.py') -Destination 'tools\minipc_native_accounting_status.py'
git apply -- $Patch
if($LASTEXITCODE -ne 0){throw 'Watchdog patch was not applied.'}
# Run the supplied focused test beside the exact helper using the existing Python.
& $Python -B (Join-Path $Handoff 'test_minipc_native_accounting_status.py')
if($LASTEXITCODE -ne 0){throw 'Focused reader tests failed.'}
$tokens=$null; $errors=$null
[void][System.Management.Automation.Language.Parser]::ParseFile((Join-Path $Repo 'tools\minipc-watchdog.ps1'),[ref]$tokens,[ref]$errors)
if($errors.Count -ne 0){throw 'PowerShell syntax check failed.'}
git diff --check
if($LASTEXITCODE -ne 0){throw 'Source diff check failed.'}
```

Use the existing required owner review/CI and authorized watchdog installation path; deploy the reviewed reader **alongside the actual installed watchdog script** (`$PSScriptRoot`), leaving all original writer tasks, stage bytes, entry and exit policy, budgets, fences, CMS, runtime and real-money locks unchanged. Do not start a second status task or restart the writer. Confirm the existing `CryptoMiniPC-StatusSync` preserves the added `paper_position_accounting` field in its existing payload. If it uses a whitelist, add only that field to the existing serializer in its owner scope. Do not publish a synthetic fixture to production.

## Data and acceptance

The patch captures the original report at the watchdog's existing cutoff, then uses the existing verified active task/fence/heartbeat binding and actual process start time. The reader verifies identity, freshness (existing App 150-second limit), same-series complete accounting, zero pending trade ACKs, open counts and capital conservation. It only forwards whitelisted finance data, never a new ledger or guessed budget. The native execution cost constants are parsed, not executed, from the exact stage selected by the bound active release SHA and verified against that stage's manifest. Missing or changed policy evidence leaves costs unknown. The projection preserves the original `checked_at_utc`; no fresh timestamps for stale data. `verified` denotes a validated original-host accounting observation, not an independent runtime authorization. A bounded child reader is the only added operation within the existing watchdog; failure yields null without changing existing health classification. Existing authentication, status transport and database schema are unchanged.

Historical net asset observations are not present in the native report. `history` remains null until actual complete timestamped observations exist. Do not reconstruct a curve from receipt counts, today's prices or illustrative balances.

The 10 Python reader tests passed in Python 3.13 using synthetic inputs; `git apply --check` and application passed on the four exact inspected watchdog context fragments. Windows/complete-source application, parser, actual owner CI and originalhost/Cloud readback remain required; no physical installation or writer change claimed.

Originalhost acceptance on the next normal status interval: current original `accounting.kind`, `complete=true`, `cloud_trade_ack_complete=true`, exact series/time, net P&L, purchase costs, remaining costs and cash released; match the actual original report against `minipc_status_current.payload.paper_position_accounting`. Do not export credentials or complete journal. Confirm the unchanged protected App endpoint returns the same bounded accounting under the existing access key and returns null for missing/stale/foreign or unreconciled inputs. PR826 release stays gated on real source and current browser readback. No artificial trade or restart.
