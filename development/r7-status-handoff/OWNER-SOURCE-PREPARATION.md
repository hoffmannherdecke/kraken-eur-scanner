# Owner: single-patch source preparation, no runtime installation

This is the already tested R7 read-only status handoff, combined into a single
patch for the existing R7 owner source worktree. No separate deployment lane.
The three affected paths are tools/minipc-watchdog.ps1,
tools/minipc_native_accounting_status.py and
tools/test_minipc_native_accounting_status.py. The added test remains adjacent
to its helper so its original tested import works without changes.
The patch is verified against the four original watchdog anchors; both added
files are byte-identical to their prior tested Git blobs. Forward apply and
reverse applicability were checked on the source fixture. Windows/full source
application and the actual existing owner's review/CI remain required.

Download the combined patch from the same commit as this instruction into
the existing owner's working directory (not the active runtime stage).
In the already authorized R7 source worktree, use the following:

~~~powershell
$Repo = (git rev-parse --show-toplevel).Trim()
if ($LASTEXITCODE -ne 0) { throw 'Existing owner source worktree required.' }
$Branch = (git -C $Repo symbolic-ref --short HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $Branch -in @('main','krypto-app-pages','work/app-r7-finance-overview-20261202')) { throw 'Use the existing authorized R7 owner branch.' }
if ($Repo -match '(?i)[\\/](Staging|Runtime|State)([\\/]|$)') { throw 'Not an owner source worktree.' }
$Head = (git -C $Repo rev-parse HEAD).Trim()
$Patch = (Resolve-Path -LiteralPath '.\minipc-watchdog-accounting-complete.patch').Path
$Paths = @('tools/minipc-watchdog.ps1','tools/minipc_native_accounting_status.py','tools/test_minipc_native_accounting_status.py')
if ((git -C $Repo hash-object -- $Patch).Trim() -cne 'ee95624565c7bd82e93e3f4b6260032af7f44723') { throw 'Wrong patch bytes.' }
if ((git -C $Repo hash-object -- $Paths[0]).Trim() -cne 'f8dfaa7d6d66df5244e3fc7e916c4ad0f1dba071') { throw 'Reviewed watchdog source changed.' }
if (@(git -C $Repo status --porcelain --untracked-files=all -- $Paths).Count -ne 0) { throw 'Target paths already modified.' }
git -C $Repo apply --check -- $Patch
if ($LASTEXITCODE -ne 0) { throw 'Patch check failed.' }
if ((git -C $Repo rev-parse HEAD).Trim() -cne $Head) { throw 'Owner HEAD changed.' }
git -C $Repo apply -- $Patch
if ($LASTEXITCODE -ne 0) { throw 'Patch not applied.' }
if ((git -C $Repo hash-object -- $Paths[1]).Trim() -cne 'deb2502c765b8cfaf4eac3280133c2e5e3cb3749') { throw 'Reader bytes differ.' }
if ((git -C $Repo hash-object -- $Paths[2]).Trim() -cne '1f925337f91d6b1cecc3ec5f4d3c22d92aff85c2') { throw 'Test bytes differ.' }
$Tokens=$null; $Errors=$null
[void][System.Management.Automation.Language.Parser]::ParseFile((Join-Path $Repo $Paths[0]),[ref]$Tokens,[ref]$Errors)
if ($Errors.Count -ne 0) { throw 'PowerShell syntax check failed.' }
git -C $Repo diff --check
if ($LASTEXITCODE -ne 0) { throw 'Source diff check failed.' }
'R7_ACCOUNTING_SOURCE_PREPARED_NOT_INSTALLED'
~~~

The block is source-only; it does not commit, create a branch, install a
watchdog, change a task, alter a strategy or start/restart a writer.
Use the existing owner Python, targeted integrated checks and mandatory
owner review/CI. Do not repeat valid development tests unnecessarily.
Use the existing status installation path and its existing serializer;
preserve paper_position_accounting if the serializer has a whitelist.
Do not start a competing R7 deployment while PR827/825/817 recovery is ongoing.
Confirm actual originalhost and Supabase source readback on the normal cadence.
Do not reconstruct historical equity; future values must be actual complete,
timestamped observations. The absence of older observations remains explicit.
