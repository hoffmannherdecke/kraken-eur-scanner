"""Physical host readiness script must never mutate 28h observer/V2R4, spend, or sync."""
import hashlib
import re
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/"tools/check-minipc-v3-physical-writer-readiness.ps1"

class PhysicalReadinessPolicyTests(unittest.TestCase):
    def assert_locked_pr515_native_stop_only(self, source):
        """Exactly two dormant Task cmdlet sites, and no reachable release entry."""
        name="function Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY("
        restore_name="function Invoke-V3Pr515PrecommitRestoreSOURCE_ONLY("
        boundary="# Native TaskScheduler disable may change exactly one XML field:"
        self.assertEqual(source.count(name),1)
        self.assertEqual(source.count(restore_name),1)
        pre, remainder=source.split(name,1)
        stop_locked, after_stop=remainder.split(restore_name,1)
        restore_locked, post=after_stop.split(boundary,1)
        dormant=name+stop_locked
        restore=restore_name+restore_locked
        outside=pre+boundary+post
        self.assertEqual(len(re.findall(r"(?m)^\s*Disable-ScheduledTask\b",dormant)),1)
        self.assertEqual(len(re.findall(r"(?m)^\s*Stop-ScheduledTask\b",dormant)),1)
        self.assertNotRegex(outside,r"(?m)^\s*(?:Disable|Stop|Start|Enable|Register)-ScheduledTask\b")
        self.assertNotRegex(dormant,r"(?m)^\s*(?:Start|Enable|Register)-ScheduledTask\b")
        self.assertIn("V3_PR515_NATIVE_STOP_SOURCE_UNCONDITIONALLY_LOCKED",dormant)
        self.assertIn("if(-not $OnlyOriginalArmed -and -not $isolatedRun){throw 'V3_PR515_NATIVE_STOP_SOURCE_UNCONDITIONALLY_LOCKED'}", dormant)
        self.assertIn("V3_PR661_COMPLETE_SESSION_PRODUCTION_RELEASE_LOCKED", dormant)
        self.assertIn("Test-V3Pr661HostedOperatorScope -Root $Root -Tasks $IsolatedTaskNames", dormant)
        self.assertIn("if($ExecuteOriginalhostArmedOnly -or $PreviewPreparedOriginalhostFence){",outside)
        self.assertIn("V3_PR515_ARMED_ONLY_OPERATOR_BLOB_PIN_MISMATCH",outside)
        self.assertIn("V3_PR515_ARMED_ONLY_ORIGINAL_INTAKE_PREFLIGHT_HOLD",outside)
        self.assertIn("-OnlyOriginalArmed",outside)
        self.assertLess(outside.index("V3_PR515_ARMED_ONLY_OPERATOR_BLOB_PIN_MISMATCH"),outside.index("Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY -Root"))
        self.assertLess(outside.index("V3_PR515_ARMED_ONLY_ORIGINAL_INTAKE_PREFLIGHT_HOLD"),outside.index("Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY -Root"))
        self.assertIn("V3_PRECAS_ARMED_NOT_ACKED_LEAVE_FENCE",dormant)
        armed_phase=dormant.split(" if((Test-Path -LiteralPath $fence)",1)[1]
        self.assertNotRegex(armed_phase,r"(?m)^\s*(?:Disable|Stop)-ScheduledTask\b")
        self.assertIn("V3_PRECAS_ARMED_NOT_ACKED_LEAVE_FENCE",armed_phase)
        self.assertIn("if($Execute){",outside)
        self.assertIn("V3_CUTOVER_EXECUTION_LOCKED",outside)
        self.assertEqual(len(re.findall(r"(?m)^\s*\$receipt=Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY\b",outside)),1)
        self.assertIn("$receipt.native_intake_tasks_changed_here -ne $false",outside)
        self.assertIn("V3_PR515_ARMED_ONLY_HANDOFF_NOT_ATTESTED_LEAVE_FENCE",outside)
        self.assertLess(outside.index("$completeWaitSnapshot=($waitSnapshotReadable"),outside.index("if($ExecuteOriginalhostArmedOnly -or $PreviewPreparedOriginalhostFence){"))
        self.assertIn("(-not $ExecuteOriginalhostArmedOnly) -and (-not $PreviewPreparedOriginalhostFence) -and",outside)
        self.assertLess(dormant.index("V3_PR515_ORIGINALHOST_ARMED_STAGE4_HANDOFF_SOURCE_V1"),dormant.index("V3_PR515_PHASE_B_EXTERNAL_SCHEDULER_CUSTODY_RELEASE_NOT_AUTHORIZED"))
        self.assertEqual(len(re.findall(r"(?m)^\s*Enable-ScheduledTask\b",restore)),1)
        self.assertEqual(len(re.findall(r"(?m)^\s*Start-ScheduledTask\b",restore)),1)
        self.assertNotRegex(restore,r"(?m)^\s*Remove-Item\b")
        self.assertEqual(restore.count("$archived=Invoke-V3Pr515NativeExclusiveFenceArchiveSOURCE_ONLY"),1)
        self.assertNotRegex(outside,r"(?m)^\s*(?:Enable|Start|Disable|Stop|Register)-ScheduledTask\b")
        self.assertNotRegex(outside,r"(?m)^\s*Remove-Item\b")
        self.assertIn("if(-not $isolatedRun -or $null -eq $SignedAbortPayload",restore)
        self.assertIn("Test-V3Pr661HostedOperatorScope -Root $Root -Tasks $IsolatedTaskNames",restore)
        self.assertIn("V3_PR515_PRECOMMIT_RESTORE_SOURCE_UNCONDITIONALLY_LOCKED",restore)
        self.assertIn("V3_PRECOMMIT_INDEPENDENT_CLOUD_CAS_AUTHORITY_NOT_WIRED",restore)
        self.assertLess(restore.index("V3_PRECOMMIT_INDEPENDENT_CLOUD_CAS_AUTHORITY_NOT_WIRED"),
                        restore.index("Enable-ScheduledTask"))
        self.assertLess(restore.index("Enable-ScheduledTask"),restore.index("Start-ScheduledTask"))
        self.assertLess(restore.index("Start-ScheduledTask"),restore.index("$archived=Invoke-V3Pr515NativeExclusiveFenceArchiveSOURCE_ONLY"))
        self.assertIn("Test-V3Pr515QuiescedRecoveryIdentity",restore)
        self.assertIn("Resolve-V3ScopedCutoverRecovery",restore)
        self.assertIn("QUIESCED",restore)
        self.assertIn("ARMED",restore)
        self.assertIn("[IO.File]::Replace",restore)
        self.assertNotIn("Invoke-RestMethod",restore)
        self.assertNotIn("Invoke-WebRequest",restore)
        self.assertNotRegex(restore,r"(?m)^\s*(?:Stop-Process|Register-ScheduledTask|Unregister-ScheduledTask)\b")
        self.assertNotRegex(outside,r"(?m)^\s*Invoke-V3Pr515PrecommitRestoreSOURCE_ONLY\b")


    def test_prepared_fence_preview_is_canonical_and_never_grants_release(self):
        source=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text("utf-8")
        self.assertEqual(source.count("function New-V3Pr515PreparedArmedMarker("),1)
        self.assertEqual(source.count("function Get-V3Pr515PreparedFenceSha256("),1)
        self.assertEqual(source.count("V3_PREPARED_FENCE_PIN_MISMATCH_BEFORE_WRITE"),1)
        self.assertEqual(source.count("V3_PREPARED_SHA_NOT_APPROVED_FOR_ARMING"),1)
        self.assertIn("if($PreviewPreparedOriginalhostFence){",source)
        self.assertIn("if($ExpectedPreparedFenceSha256){throw 'V3_PREVIEW_CANNOT_SELF_APPROVE'}",source)
        self.assertIn("status='UNAUTHENTICATED_READONLY_NO_MARKER_NO_RELEASE'",source)
        self.assertIn("independently_authorized=$false",source)
        self.assertIn("cloud_epoch_committed=$false",source)
        self.assertIn("issuer_inhibit_committed=$false",source)
        self.assertIn("marker_cancel_authorized=$false",source)
        self.assertIn("task_mutations=$false",source)
        self.assertIn("v3_paper_authorized=$false",source)
        self.assertIn("if($ExpectedPreparedFenceSha -cnotmatch '^[a-f0-9]{64}$'",source)
        self.assertLess(source.index("V3_PREPARED_FENCE_PIN_MISMATCH_BEFORE_WRITE"),
                        source.index("$temp=$fence+'.'+[guid]::NewGuid()"))
        self.assertIn("V3_PR515_PHASE_B_EXTERNAL_SCHEDULER_CUSTODY_RELEASE_NOT_AUTHORIZED",source)
        self.assertIn("V3_PR515_PRECOMMIT_RESTORE_SOURCE_UNCONDITIONALLY_LOCKED",source)

    def test_no_side_effect_commands_or_runtime_invocation(self):
        s=SCRIPT.read_text(encoding="utf-8")
        effective="\n".join(line for line in s.splitlines()
                            if not line.lstrip().startswith("#"))
        banned=(
            r"(?i)\b(?:Set-Content|Add-Content|Out-File|Tee-Object|"
            r"New-Item|Remove-Item|Move-Item|Copy-Item|Start-Process|"
            r"Start-ScheduledTask|Stop-ScheduledTask|Disable-ScheduledTask|"
            r"Set-ScheduledTask|Register-ScheduledTask|Unregister-ScheduledTask|"
            r"Invoke-RestMethod|Invoke-WebRequest|Invoke-Expression|"
            r"Invoke-Command|Enter-PSSession|Restart-Computer|"
            r"Set-ItemProperty|Set-Item|WriteAllText|"
            r"git\s+pull|git\s+fetch|git\s+checkout|"
            r"curl|wget|python\.exe|pip\.exe)\b"
        )
        # PR793 adds two fixed executable *path literals* solely for
        # hash/identity comparison. Keep the command ban for every other
        # token; never exempt an invocation or an arbitrary path.
        if "function Read-V3PostCasCimProcess(" in s:
            raw = SCRIPT.read_bytes()
            # V5 continuous readback omits only the two unrelated historical
            # roles. Reverse that exact read-only delta for the original byte
            # pin; the forbidden-effect scan still checks the current source.
            if b"[switch]$SkipHistoricalAftercare" in raw:
                param_delta = b" [string]$TradingRoot=(Join-Path $env:USERPROFILE 'Trading'),\n [switch]$SkipHistoricalAftercare\n"
                skip_delta = b" if($SkipHistoricalAftercare -and $name -in @('CryptoMiniPC-V2R4PaperLifecycle','CryptoMiniPC-V2R4PaperCloudSync')){continue}\n"
                self.assertEqual(raw.count(param_delta), 1)
                self.assertEqual(raw.count(skip_delta), 1)
                raw = raw.replace(param_delta, b" [string]$TradingRoot=(Join-Path $env:USERPROFILE 'Trading')\n", 1).replace(skip_delta, b"", 1)
            # R7 permits only the exact uint32 scheduler result widening
            # beyond the PR793 pinned reader. The executable-literal and
            # forbidden-effect checks below still inspect current source.
            widened = b"$record.last_task_result=[long]$oldInfo.LastTaskResult"
            if widened in raw:
                self.assertEqual(raw.count(widened), 1)
                raw = raw.replace(widened,
                    b"$record.last_task_result=[int]$oldInfo.LastTaskResult", 1)
            self.assertEqual(hashlib.sha256(raw).hexdigest(),
                             "596306defa076402aaad1a9e52c0af5b9420185ce3a0bcecdfc9e038229c9260")
            for literal in (
                r"$venv = 'C:\Users\ADMIN\Trading\Runtime\kraken-eur-scanner-venv\Scripts\python.exe'",
                r"$python = 'C:\Users\ADMIN\AppData\Local\Programs\Python\Python313\python.exe'",
            ):
                self.assertEqual(effective.count(literal), 1)
                effective = effective.replace(literal, "$fixed_identity_path = 'READ_ONLY_PIN'")
        self.assertIsNone(re.search(banned,effective))
        for marker in (
            "Get-ScheduledTask","Get-FileHash","Get-Content",
            "v3-canary-observer-28h-plan.json","v3-canary-observer-28h-heartbeat.json",
            "PAPER-V2R4-20261009T110135Z",
            "v3_paper_intake_receipt_stage_v1.py",
            "v3_paper_minipc_one_candidate_v1.py",
            "model_http_calls=0","filesystem_writes=$false",
            "new_v3_writer_started=$false","v2r4_changed=$false",
            "canary_manifest_valid_and_pinned=$canarySafe",
        ):
            self.assertIn(marker,s)
    def test_physical_task_evidence_never_mislabels_config_as_single_writer_proof(self):
        s=SCRIPT.read_text(encoding="utf-8")
        for marker in (
            "CryptoMiniPC-V2R4PaperCandidates",
            "CryptoMiniPC-V2R4PaperWait",
            "CryptoMiniPC-V2R4PaperLifecycle",
            "CryptoMiniPC-V2R4PaperCloudSync",
            "Get-ScheduledTaskInfo",
            "active_v2r4_host_runtime_count_is_config_files_not_processes=$true",
            "physical_v2r4_paper_task_readback=$v2r4PaperTasks",
            "physical_single_writer_cutover_dry_run_passed=$false",
            "physical_v2r4_intake_stop_ack_proven=$false",
            "physical_v3_writer_start_ack_proven=$false",
            "cloud_expected_predecessor_cas_verified=$false",
            "physical_task_name_scan_cannot_prove_absence_of_other_writers=$true",
        ):
            self.assertIn(marker,s)
        # No read-only Windows task query can return a physical or CAS
        # release token; this script only inventories original evidence.
        self.assertNotIn("physical_single_writer_cutover_dry_run_passed=$true",s)

    def test_fixed_28h_task_end_requires_real_schedule_and_cannot_claim_release(self):
        s=SCRIPT.read_text(encoding="utf-8")
        for marker in (
            "Get-ScheduledTaskInfo",
            "[System.Xml.XmlConvert]::ToTimeSpan",
            "[timespan]::FromHours(28)",
            "$taskActionMatchesPinnedObserver",
            "$taskState -in @('Ready','Disabled')",
            "$pinChecked -eq 9",
            "$pinMismatches.Count -eq 0",
            "canary_original_schedule_readback_status=$taskScheduleReadbackStatus",
            "canary_scheduler_end_candidate_for_independent_review=$canarySchedulerEndCandidate",
            "canary_physical_observer_end_ack_from_this_single_readback=$false",
            "canary_after_deadline_requires_independent_host_cloud_ack=$true",
        ):
            self.assertIn(marker,s)
        self.assertNotIn("canary_physical_observer_end_ack_from_this_single_readback=$true",s)
        self.assertNotIn("Start-ScheduledTask", "\n".join(
            line for line in s.splitlines() if not line.lstrip().startswith("#")))

    def test_script_has_no_secret_exfiltration_or_unbounded_scan(self):
        s=SCRIPT.read_text(encoding="utf-8")
        self.assertNotIn("Get-Content -LiteralPath $secret",s)
        self.assertNotIn("Secrets\\",s)
        self.assertIn("Select-Object -First 100",s)
        self.assertNotIn("Invoke-WebRequest",s)
        self.assertNotIn("Start-Job",s)
        self.assertIn("ConvertTo-Json -Depth 8",s)
        self.assertIn("new_cloud_sync_performed=$false",s)

    def test_four_real_tasks_expose_only_bounded_readonly_owner_evidence(self):
        s=SCRIPT.read_text(encoding="utf-8")
        # No new Task, process, secret, Cloud or runtime mutation pathways.
        for marker in (
            "'CryptoMiniPC-V2R4PaperCandidates'=@{script='v2r4-paper-local-runtime.py'",
            "'CryptoMiniPC-V2R4PaperWait'=@{script='wait_launcher.py'",
            "'CryptoMiniPC-V2R4PaperLifecycle'=@{script='v2r4-paper-local-runtime.py'",
            "'CryptoMiniPC-V2R4PaperCloudSync'=@{script='v2r4-paper-cloud-sync.py'",
            "action_count=$null",
            "$actions=@($oldTask.Actions)",
            "if($actions.Count -eq 1)",
            "documented_script_basename_hint_matches=$false",
            "$scriptTokens.Count -eq 1",
            "$oldTask.Principal.UserId",
            "$oldTask.Settings.RestartCount",
            "$oldTask.Settings.RestartInterval",
            "$oldTask.Settings.MultipleInstances",
            "$record.action_sha256=",
            "$role.heartbeat",
            "$role.max_age",
            "$age -ge -30",
            "physical_task_action_sha256_has_no_raw_arguments=$true",
            "physical_pr291_wait_launcher_basename_only_not_loaded_module_sha_proof=$true",
            "physical_supervisor_and_windows_rearm_fence_proven=$false",
            "physical_closed_old_series_followup_exit_relay_proven=$false",
        ):
            self.assertIn(marker,s)
        # SHA256 summarizes the command; raw args are not included in output.
        self.assertNotRegex(s,r"(?m)^\s*(?:args|arguments|raw_task_arguments)\s*=")
        self.assertNotIn("physical_supervisor_and_windows_rearm_fence_proven=$true",s)
        self.assertNotIn("physical_closed_old_series_followup_exit_relay_proven=$true",s)
        self.assertIn("evidence='PARTIAL_TASK_ACTION_AND_HEARTBEAT_READBACK_NOT_LIVE_SOURCE_OR_REARM_PROOF'",s)


    def test_v3_inactive_cutover_reads_current_pr326_wait_stage_only(self):
        script=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        self.assertIn("Staging\\v2r4-wait-pr326-isolated-c660ebb87a39",script)
        self.assertNotIn("Runtime\\v2r4-paper-stage-d8b35a8ec2e6",script)
        self.assertIn("OriginalStage=$cmd.Contains($oldStage)",script)
        self.assertIn("wait_closed_descendants_snapshot_only_no_stop_authority=$true",script)
        self.assertIn("v3_live_release_authorized=$false",script)
        self.assertIn("if($Execute){",script)
        self.assertIn("V3_CUTOVER_EXECUTION_LOCKED",script)


    def test_precas_originalhost_xml_backup_is_explicit_and_preserves_live_writers(self):
        """A real recovery backup is useful; it must never be mistaken for a cutover."""
        s=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        self.assertIn("[switch]$BackupOriginalIntake",s)
        self.assertIn("V3_PRECAS_NATIVE_XML_BACKUP_ONLY",s)
        self.assertIn("original Windows host required for recovery artifact",s)
        self.assertIn("original local administrator confirmation required",s)
        self.assertIn("Test-V3CutoverPreparationPolicy -Report $Report",s)
        self.assertIn("original independent snapshot/native task SHA mismatch",s)
        self.assertIn("original V2R4 fence or maintenance marker appeared",s)
        self.assertIn("OriginalIntakeXmlOnly",s)
        self.assertIn("CreateDirectory($folder,$secure)",s)
        self.assertIn("SetAccessRuleProtection($true,$false)",s)
        self.assertIn("[IO.FileMode]::CreateNew",s)
        self.assertIn("$handle.Flush($true)",s)
        self.assertIn("original native task changed during XML backup",s)
        self.assertIn("ORIGINAL_TASK_XML_BACKUP_ONLY_NOT_RELEASED",s)
        for fail_closed in (
            "v3_release_or_six_proofs_credited=0",
            "new_v3_writer_started=$false",
            "cloud_cas_invoked=$false",
            "scheduler_task_mutations=$false",
            "original_v2r4_changed=$false",
            "original_cloud_series_independently_checked=$false",
            "imported_or_loaded_v3_code_attested=$false",
        ):
            self.assertIn(fail_closed,s)
        self.assertLess(s.index("if($Execute){"),s.index("if($BackupOriginalIntake) {"))
        self.assertIn("V3_CUTOVER_EXECUTION_LOCKED",s)
        self.assert_locked_pr515_native_stop_only(s)
        self.assertNotIn("Invoke-RestMethod",s)
        self.assertNotIn("Invoke-WebRequest",s)

    def test_future_paper_release_sources_are_explicitly_hashed_without_claiming_pins(self):
        s=SCRIPT.read_text(encoding="utf-8")
        required=(
            "v3_paper_shared_candidate_intake_plan_v1.py",
            "v3_paper_existing_owner_source_bridge_v1.py",
            "v3_paper_intake_receipt_stage_v1.py",
            "v3_paper_signed_source_journal_stage_v1.py",
            "v3_paper_minipc_one_candidate_v1.py",
            "v3_paper_minipc_selective_tick_v1.py",
            "v3_paper_minipc_closed_1m_capture_v1.py",
            "v3_paper_wait_observer_v1.py",
            "v3_paper_minipc_followup_v1.py",
            "v3_paper_cloud_receipt_sync_v1.py",
            "minipc-runtime-supervisor.ps1",
            "v3-paper-evidence-relay",
        )
        for name in required:
            self.assertIn(name,s)
        self.assertIn("$v3ReleaseSourcePaths=@(",s)
        self.assertIn("Get-FileHash -LiteralPath $file -Algorithm SHA256",s)
        self.assertIn("future_v3_release_source_fingerprint_inventory=@($v3ReleaseSourceHashes)",s)
        self.assertIn("future_v3_release_source_files_all_readable=$v3ReleaseSourceHashComplete",s)
        self.assertIn("future_v3_release_source_hashes_compared_to_approved_release=$false",s)
        self.assertIn("future_v3_paper_writer_installed_by_this_check=$false",s)
        self.assertIn("future_v3_paper_single_writer_proven_by_this_check=$false",s)

    def test_bounded_next_writer_hash_inventory_never_touches_secrets_or_live_release(self):
        s=SCRIPT.read_text(encoding="utf-8")
        chunk=s.split("$v3ReleaseSourcePaths=@(",1)[1].split("\n)",1)[0]
        # Exactly twelve source files; none in Secrets/State or private runtime.
        self.assertEqual(chunk.count(".py'")+chunk.count(".ps1'")+chunk.count(".ts'"),12)
        for forbidden in ("Secrets", ".env", "Runtime", "State",
                          "paper_runtime_control.json","service_role"):
            self.assertNotIn(forbidden,chunk)
        self.assertNotIn("future_v3_release_source_hashes_compared_to_approved_release=$true",s)
        self.assertNotIn("future_v3_paper_writer_installed_by_this_check=$true",s)


    def test_original_v3_task_action_and_stage_sha_only_no_loaded_release_proof(self):
        s=SCRIPT.read_text(encoding="utf-8")
        for marker in (
            "native_task_action_sha256=$null",
            "native_task_launcher_file_sha256=$null",
            "native_task_python_executable_hint=$false",
            "native_task_stage_path_shape_match=$false",
            "native_task_loaded_module_independently_verified=$false",
            "Get-FileHash -LiteralPath $launchFile -Algorithm SHA256",
            "[BitConverter]::ToString($hasher.ComputeHash($data))",
            "v3_paper_minipc_native_launcher_v1.py",
        ):
            self.assertIn(marker,s)
        self.assertNotIn("native_task_loaded_module_independently_verified=$true",s)
        self.assertNotIn("native_task_launcher_file_sha256=$true",s)

    def test_native_task_python_parent_observation_remains_readonly_untrusted_hint(self):
        source=SCRIPT.read_text(encoding="utf-8")
        for marker in (
            "native_python_parent_process_observed=$false",
            "native_python_parent_matches_task_action_hint=$false",
            "native_powershell_process_token_is_system=$false",
            "native_runtime_identity_independently_verified=$false",
            'Get-CimInstance Win32_Process -Filter "ProcessId=$ProcessId" -ErrorAction Stop',
            'Read-V3PostCasCimProcess $PID $readEligible',
            'Read-V3PostCasCimProcess $parentId $readEligible',
            'Read-V3PostCasCimProcess $parentId ($priorParentMatch -and $venvMatch)',
            'native_process_read_failure=$null',
            "WindowsIdentity]::GetCurrent().User.Value",
            '$parentArgs.Contains($argsText)',
        ):
            self.assertIn(marker,source)
        self.assertNotIn("native_runtime_identity_independently_verified=$true",source)
        self.assertNotIn("native_task_loaded_module_independently_verified=$true",source)
        self.assertNotRegex(source,r"(?m)^\s*(?:native_raw_commandline|parent_args_raw)\s*=")

    def test_postcas_inventory_reuses_existing_supervisor_without_release_authority(self):
        s=SCRIPT.read_text(encoding="utf-8")
        for marker in (
            "V3_NATIVE_POSTCAS_LOCAL_INSPECTION_ONLY_V1",
            "Get-ScheduledTask -TaskName 'CryptoMiniPC-V3PaperSingleWriter'",
            "v3_paper_successor_readonly",
            "V3_PAPER_SUCCESSOR_SUPERVISOR_READONLY_OBSERVATION_V1",
            "original_supervisor_observation=[string]$peek.status",
            "physical_v3_postcas_local_inventory=$v3PostCas",
            "native_task_uses_old_readonly_launcher=$true",
            "old_intake_tasks_disabled=$false",
            "protected_old_aftercare_running=$false",
            "exact_loaded_source_sha_verified=$false",
            "old_python_process_tree_absent_verified=$false",
            "independent_cloud_cas_verified=$false",
            "six_external_e2e_proofs_verified=$false",
            "live_paper_activation_authorized=$false",
            "model_calls=0","cloud_writes=0","tasks_changed=0",
        ):
            self.assertIn(marker,s)
        self.assertNotIn("live_paper_activation_authorized=$true",s)
        self.assertNotIn("independent_cloud_cas_verified=$true",s)
        self.assertNotIn("six_external_e2e_proofs_verified=$true",s)
        self.assertNotIn("Start-ScheduledTask",s)
        self.assertNotIn("Enable-ScheduledTask",s)
        # The unchanged current pre-cutover source remains the authority.
        self.assertIn("new_v3_writer_started=$false",s)
        self.assertIn("v2r4_changed=$false",s)



    def test_pr515_precommit_recovery_needs_current_backup_and_independent_ack(self):
        """A legacy synthetic recovery proposal alone cannot green-light restore."""
        s=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        recovery=s.split("function Resolve-V3ScopedCutoverRecovery",1)[1].split(
            "# Exact adapter for the *actual*",1)[0]
        shared=s.split("function Test-V3Pr515FreshRecoveryIdentity",1)[1].split(
            "# A pure decision matrix.",1)[0]
        preview=s.split("function Read-V3Pr515FreshRecoveryPreview",1)[1].split(
            "if($Execute){",1)[0]
        for required in (
            "current_pr515_readonly_preview",
            "V3_PRECAS_PR515_FRESH_BACKUP_READONLY_COMPATIBILITY_V1",
            "COMPATIBLE_READONLY_NOT_RELEASED",
            "pr515_sha_pin_separately_verified -eq $true",
            "fresh_current_xml_after_quiesce_independently_checked -eq $true",
            "independent_cloud_precommit_cas_never_invoked_ack -eq $true",
            "independent_cloud_old_only_after_quiesce_ack -eq $true",
            "HOLD_CURRENT_PR515_BACKUP_OR_INDEPENDENT_CLOUD_ACK",
            "current_backup_and_external_cloud_proof_required=$true",
            "source_only_pr515_recovery_readback_not_authority=$true",
            "automatic_old_writer_rearm_allowed=$false",
            "operator_stop_disable_implemented=$false",
            "host_rollback_implemented=$false",
            "cloud_cas_executed=$false",
        ):
            self.assertIn(required,recovery+shared)
        self.assertIn("Test-V3Pr515QuiescedRecoveryIdentity -Before $current -After $poststop",recovery)
        self.assertIn("current_pr515_quiesced_readonly_preview",recovery)
        self.assertIn("current_poststop_disabled_xml_compatibility_required=$true",recovery)
        for required in (
            "current_backup_directory_leaf=$name",
            "pr515_source_sha256=$ExpectedCloudSha",
            "current_native_task_xml_sha256=@(",
            "current_backup_valid_while_intakes_running_only=(!$poststop)",
            "preview_is_not_poststop_or_independent_cloud_ack=(!$poststop)",
            "poststop_disabled_only_native_xml_recheck_pass=$poststop",
            "local_poststop_snapshot_is_not_independent_cloud_ack=$true",
            "external_sha_pin_independently_authenticated=$false",
        ):
            self.assertIn(required,preview)
        self.assertIn("V3_CUTOVER_EXECUTION_LOCKED",s)
        self.assertNotIn("Invoke-RestMethod",s)

    def test_locked_pr515_stop_requires_full_armed_no_network_ack_before_disable(self):
        """One local ARMED sample is only a fresh pre-disable hold, never CAS authority."""
        s=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        stop=s.split("function Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY",1)[1].split(
            "function Invoke-V3Pr515PrecommitRestoreSOURCE_ONLY",1)[0]
        wait=stop.split("$armed=$false",1)[1].split(
            "# Exactly these two native task mutations",1)[0]
        for required in (
            "[datetimeoffset]::TryParse",
            "$supervisorAt -gt $at",
            "$cloudAt -gt $at",
            "$supervisorAt -ge $now.AddSeconds(-180)",
            "$cloudAt -ge $now.AddSeconds(-180)",
            "$supervisorAt -le $now.AddSeconds(5)",
            "$cloudAt -le $now.AddSeconds(5)",
            "[math]::Abs(($supervisorAt-$cloudAt).TotalSeconds) -le 90",
            "MINIPC_RUNTIME_SUPERVISOR_V1",
            "V2R4_PAPER_CLOUD_SYNC_HEARTBEAT_V1",
            "V3_INTAKE_SUPERVISOR_REARM_BLOCKED",
            "$blocked.Count -eq 2",
            "Test-V3ScopedIntakeTaskSet -Names",
            "marker_present -eq $true",
            "v3_cloud_cas_or_release_authorized -eq $false",
            "PRECOMMIT_ORIGINAL",
            "V3_PRECOMMIT_NO_NETWORK_HOLD",
            "$c.paper_only -eq $true",
            "$c.order_api -eq $false",
            "$c.real_money_actions -eq $false",
            "$c.cloud_updated -eq $false",
            "$c.cloud_sync_intentionally_paused -eq $true",
            "@($s.restarted).Count -eq 0",
            "@($s.failed_restarts).Count -eq 0",
            "V3_PRECAS_ARMED_NOT_ACKED_LEAVE_FENCE",
        ):
            with self.subTest(required=required):
                self.assertIn(required,wait)
        self.assertLess(stop.index("$armed=$false"),
                        stop.index("V3_PRECAS_ARMED_NOT_ACKED_LEAVE_FENCE"))
        armed=stop.split(" if((Test-Path -LiteralPath $fence)",1)[1]
        self.assertNotRegex(armed,r"(?m)^\s*(?:Disable|Stop)-ScheduledTask\b")
        self.assertIn("Never automatically promote ARMED to QUIESCED",stop)
        self.assert_locked_pr515_native_stop_only(s)

    def test_pr515_two_distinct_armed_cycles_are_pure_and_fail_closed(self):
        s=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        source=s.split("function Test-V3Pr515ArmedTwoCycleSnapshots",1)[1].split(
            "# Only a PURE preview of ARMED -> QUIESCED.",1)[0]
        preview=s.split("function Get-V3Pr515ArmedToQuiescedReview",1)[1].split(
            "# A pure decision matrix.",1)[0]
        for term in (
            "V3_PR515_ARMED_TWO_CYCLE_ORIGINALHOST_INPUT_V1",
            "MINIPC_RUNTIME_SUPERVISOR_V1",
            "V2R4_PAPER_CLOUD_SYNC_HEARTBEAT_V1",
            "V3_INTAKE_SUPERVISOR_REARM_BLOCKED",
            "PRECOMMIT_ORIGINAL",
            "V3_PRECOMMIT_NO_NETWORK_HOLD",
            "$blocked.Count -ne 2",
            "$delta -ge 5",
            "$cloudDelta -ge 5",
        ):
            self.assertIn(term,source)
        self.assertIn("Test-V3Pr515ArmedTwoCycleSnapshots -Evidence $Receipt.original_armed_two_cycle_snapshots",preview)
        self.assertIn("two_cycle_caller_json_is_not_original_provenance=$true",preview)
        self.assertIn("marker_write_or_transition_authorized=$false",preview)
        self.assertIn("independent_cloud_cas_readback_performed=$false",preview)
        self.assert_locked_pr515_native_stop_only(s)

    def test_preinvoke_audit_source_review_preserves_all_native_and_cloud_locks(self):
        s=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        audit=s.split("function Get-V3CasPreinvokeAuditReview",1)[1].split(
            "# A pure decision matrix.",1)[0]
        for marker in (
            "V3_EXPERIMENTAL_CAS_PREINVOKE_AUDIT_REVIEW_INPUT_V1",
            "V3_CAS_PREINVOKE_AUDIT_SOURCE_POLICY_V1",
            "V3CAS-AUDIT-",
            "INDEPENDENT_PREINVOKE_COMMIT",
            "APPEND_ONLY_NO_DELETE",
            "EXCLUSIVE_RESTRICTED_CAS_EXECUTOR",
            "cas_rpc_execute_revoked_from_shared_service_role -ne $true",
            "durable_ack_required_before_rpc -ne $true",
            "unacknowledged_intent_fences_rpc -ne $true",
            "ledger_and_rpc_use_separate_transactions -ne $true",
            "startup_coverage_before_first_rpc_independently_reviewed -ne $true",
            "all_invocation_paths_covered_independently_reviewed -ne $true",
            "HOLD_ANY_CAS_ATTEMPT_OR_UNKNOWN",
            "HOLD_AUDIT_COVERAGE_OR_DURABILITY_INCOMPLETE",
            "REVIEW_ONLY_PREINVOKE_AUDIT_CONTRACT_COMPLETE_UNAUTHENTICATED",
            "original_audit_issuer_authenticated_here=$false",
            "append_only_proven_here=$false",
            "all_invocation_paths_proven_here=$false",
            "historical_cas_never_invoked_proven=$false",
            "cloud_cas_invoke_authorized=$false",
            "native_recovery_authorized=$false",
            "old_writer_auto_rearm_allowed=$false",
            "v3_paper_release_authorized=$false",
        ):
            self.assertIn(marker,audit)
        self.assertNotRegex(audit,r"(?m)^\s*(?:Set-Content|Remove-Item|Enable-ScheduledTask|Start-ScheduledTask|Invoke-RestMethod)\b")
        self.assertIn("V3_PRECOMMIT_INDEPENDENT_CLOUD_CAS_AUTHORITY_NOT_WIRED",s)
        self.assertIn("V3_PR515_PRECOMMIT_RESTORE_SOURCE_UNCONDITIONALLY_LOCKED",s)
        self.assertIn("V3_CUTOVER_EXECUTION_LOCKED",s)
        self.assert_locked_pr515_native_stop_only(s)
        doc=(ROOT/"docs/v3-paper-cas-preinvoke-attempt-audit-source-contract-20261025.md").read_text(encoding="utf-8")
        self.assertIn("PRECOMMIT_INDEPENDENT_CLOUD_CAS_AUTHORITY_NOT_WIRED",doc)
        self.assertIn("SOURCE REVIEW ONLY",doc)

    def test_production_cloud_current_inventory_never_certifies_historical_cas(self):
        """Original active series is not proof that no one ever invoked a CAS."""
        sql=(ROOT/"supabase/v3-paper-precommit-cloud-current-inventory-READONLY.sql").read_text(encoding="utf-8")
        code="\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
        self.assertEqual(code.lower().count("select\n"),1)
        for forbidden in ("insert", "update", "delete", "alter", "create", "drop",
                          "grant", "revoke", "truncate", "perform", "call", "execute"):
            self.assertNotRegex(code,r"(?i)\b"+forbidden+r"\b")
        for required in ("V3_PRECOMMIT_CURRENT_CLOUD_INVENTORY_V1",
                         "public.paper_series", "status='active'",
                         "PAPER-V2R4-20261009T110135Z",
                         "public.paper_technical_rotations",
                         "public.strategy_release_decisions",
                         "rotate_v2r4_to_v3_experimental_paper",
                         "paper_series_single_active_idx",
                         "false as historically_cas_never_invoked_proven",
                         "false as precommit_restore_authorized"):
            self.assertIn(required,code)
        source=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        validator=source.split("function Test-V3PrecommitCurrentCloudInventory",1)[1].split(
            "# A pure decision matrix.",1)[0]
        recovery=source.split("function Resolve-V3ScopedCutoverRecovery",1)[1].split(
            "# Exact adapter for the *actual*",1)[0]
        for required in ("V3_PRECOMMIT_CURRENT_CLOUD_INVENTORY_V1",
                         "historically_cas_never_invoked_proven -ne $false",
                         "precommit_restore_authorized -ne $false",
                         "active_series_count=1",
                         "exact_original_active_count=1",
                         "recorded_v3_series_count=0",
                         "recorded_v3_rotation_count=0",
                         "recorded_v3_release_decision_count=0",
                         "installed_v3_cas_function_count=0",
                         "valid_single_active_index_count=1",
                         "$age -le 180"):
            self.assertIn(required,validator)
        self.assertIn("Test-V3PrecommitCurrentCloudInventory -Inventory $Receipt.current_prod_cloud_inventory",recovery)
        self.assertIn("cloud_inventory_cannot_prove_historical_cas_never=$true",recovery)
        self.assertIn("automatic_old_writer_rearm_allowed=$false",recovery)
        self.assert_locked_pr515_native_stop_only(source)

    def test_pr515_quiesced_restore_join_and_armed_preview_are_pure_not_authority(self):
        s=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        join=s.split("function Test-V3Pr515QuiescedRecoveryIdentity",1)[1].split(
            "function Get-V3Pr515ArmedToQuiescedReview",1)[0]
        armed=s.split("function Get-V3Pr515ArmedToQuiescedReview",1)[1].split(
            "# A pure decision matrix.",1)[0]
        for term in (
            "V3_PRECAS_PR515_QUIESCED_READONLY_COMPATIBILITY_V1",
            "QUIESCED_NATIVE_SOURCE_MATCH_NOT_RELEASED",
            "poststop_disabled_only_native_xml_recheck_pass -eq $true",
            "local_poststop_snapshot_is_not_independent_cloud_ack -eq $true",
            "current_native_task_xml_sha256",
            "pr515_source_sha256",
            "two_distinct_supervisor_cycles_verified -eq $false",
            "independent_cloud_cas_never_invoked_verified -eq $false",
        ):
            self.assertIn(term,join)
        for term in (
            "REVIEW_SEPARATE_PHYSICAL_QUIESCED_TRANSITION_ONLY",
            "HOLD_ARMED_INDEPENDENT_ORIGINAL_PROOFS_REQUIRED",
            "BLOCK_INVALID_SCOPE_OR_CAS",
            "cloud_cas_invoked -ne $false",
            "current_original_intake_full_process_family_absent -eq $true",
            "current_pr515_cloudsync_armed_no_network_ack -eq $true",
            "independent_cas_never_invoked_after_stop -eq $true",
            "input_is_untrusted_synthetic_not_originalhost_ack=$true",
            "marker_write_or_transition_authorized=$false",
            "automatic_old_writer_rearm_allowed=$false",
            "cloud_cas_invoke_permitted=$false",
            "full_v3_e2e_proofs_credited=0",
        ):
            self.assertIn(term,armed)
        self.assert_locked_pr515_native_stop_only(s)
        self.assertNotIn("Invoke-RestMethod",s)
        self.assertNotIn("Invoke-WebRequest",s)

    def test_pr515_no_rearm_phase_contract_reuses_one_fresh_source_identity(self):
        """Stop/recovery planning stays offline, fail-closed and PR515 specific."""
        s=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        shared=s.split("function Test-V3Pr515FreshRecoveryIdentity",1)[1].split(
            "# A pure decision matrix.",1)[0]
        phase=s.split("function Get-V3SingleWriterFenceDryRunPlan",1)[1].split(
            "# Pure, externally signed",1)[0]
        for required in (
            "current_native_task_xml_sha256",
            "current_backup_valid_while_intakes_running_only -eq $true",
            "preview_is_not_poststop_or_independent_cloud_ack -eq $true",
            "pr515_source_sha256",
            "current_backup_directory_leaf",
            "external_sha_pin_independently_authenticated -eq $false",
        ):
            self.assertIn(required,shared)
        for required in (
            "Test-V3Pr515FreshRecoveryIdentity -Preview $Receipt.current_pr515_readonly_preview",
            "pr515_sha_pin_separately_verified -ne $true",
            "current_backup_original_xml_prestop_verified -ne $true",
            "CURRENT_PR515_ORIGINAL_BACKUP_IDENTITY_UNVERIFIED",
            "two_distinct_quiesced_supervisor_cycles_readback -ne $true",
            "pr515_cloudsync_precommit_no_network_hold_readback -ne $true",
            "current_backup_xml_after_quiesce_readback -ne $true",
            "independent_old_only_cloud_readback_after_quiesce -ne $true",
            "independent_cas_never_invoked_readback_after_quiesce -ne $true",
            "HOLD_PR515_QUIESCED_OR_CLOUD_ACK_INCOMPLETE",
            "REQUIRE_EFFECTIVE_PR515_CLOUDSYNC_SHA_AND_TWO_FRESH_BACKUP_XML_HASHES",
            "REQUIRE_TWO_DISTINCT_QUIESCED_SUPERVISOR_CYCLES_AND_PR515_CLOUDSYNC_PRECOMMIT_HOLD",
            "REQUIRE_FRESH_POSTSTOP_TASK_XML_AND_INDEPENDENT_CLOUD_CAS_NEVER_READBACK",
            "pre_cas_recovery_only_if_cas_never_attempted=$true",
            "step_implementation_present=$false",
            "cloud_cas_invoke_permitted=$false",
        ):
            self.assertIn(required,phase)
        self.assertIn("if($Execute){",s)
        self.assertIn("V3_CUTOVER_EXECUTION_LOCKED",s)
        self.assert_locked_pr515_native_stop_only(s)
        self.assertNotIn("Invoke-RestMethod",s)

    def test_pr515_quiesced_readback_is_separate_and_cannot_rearm(self):
        """The original scoped operator reads disabled Task XML without mutation."""
        s=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        for required in (
            "[switch]$PreviewPr515Quiesced",
            "[switch]$ExpectedQuiesced",
            "Test-V3Pr515DisabledOnlyXmlDifference",
            "Test-V3Pr515QuiescedLocalHold",
            "V3_PRECAS_PR515_QUIESCED_READONLY_COMPATIBILITY_V1",
            "QUIESCED_NATIVE_SOURCE_MATCH_NOT_RELEASED",
            "Native disabled Task changed beyond Enabled configuration",
            "Invalid or historical drill-only QUIESCED marker",
            "Native Supervisor or PR515 precommit no-network hold mismatch",
            "after_disable_enabled_only_native_xml_comparison=$poststop",
            "two_distinct_supervisor_cycles_verified=$false",
            "old_intake_pid_family_absence_independently_verified=$false",
            "independent_cloud_cas_never_invoked_verified=$false",
            "if($PreviewPr515Quiesced) {",
            "-ExpectedQuiesced",
        ):
            self.assertIn(required,s)
        self.assertLess(s.index("if($Execute){"),s.index("if($PreviewPr515Quiesced) {"))
        self.assertIn("V3_CUTOVER_EXECUTION_LOCKED",s)
        self.assert_locked_pr515_native_stop_only(s)
        self.assertNotIn("Invoke-RestMethod",s)
        self.assertNotIn("Invoke-WebRequest",s)
        self.assertNotIn("drill_only=$false",s)

    def test_pr515_armed_originalhost_poststop_mode_is_readonly_and_distinct(self):
        s=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        for required in (
            "[switch]$PreviewPr515Armed",
            "[switch]$ExpectedArmed",
            "V3_PRECAS_PR515_ARMED_POSTSTOP_READONLY_COMPATIBILITY_V1",
            "ARMED_DISABLED_NATIVE_SOURCE_MATCH_NOT_RELEASED",
            "single_local_supervisor_pr515_armed_observation_only=$ExpectedArmed.IsPresent",
            "Test-V3Pr515QuiescedLocalHold -Root $rootPath -ExpectedPhase $stage",
            "current_backup_valid_while_intakes_running_only=(!$poststop)",
            "poststop_disabled_only_native_xml_recheck_pass=$poststop",
            "if($PreviewPr515Armed) {",
            "-ExpectedArmed",
            "$modeCount -ne 1",
            "two_distinct_supervisor_cycles_verified=$false",
            "old_intake_pid_family_absence_independently_verified=$false",
            "independent_cloud_cas_never_invoked_verified=$false",
        ):
            self.assertIn(required,s)
        self.assertLess(s.index("if($Execute){"),s.index("if($PreviewPr515Armed) {"))
        self.assert_locked_pr515_native_stop_only(s)
        self.assertNotIn("Invoke-RestMethod",s)
        self.assertNotIn("Invoke-WebRequest",s)

    def test_pr515_fresh_native_backup_preview_fail_closed_and_never_cutover(self):
        """New PR515 preview compares current native XML and disk bytes only."""
        s=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        for required in (
            "[switch]$PreviewPr515PreCas",
            "OriginalBackupDirectory",
            "ExpectedPr515SourceSha256",
            "V3Paper-PreCAS-Backup-[a-f0-9]{32}",
            "V3_PRECAS_NATIVE_XML_BACKUP_ORIGINALHOST_V1",
            "ORIGINAL_TASK_XML_BACKUP_ONLY_NOT_RELEASED",
            "backup-manifest.json",
            "Get-Acl -LiteralPath $folder",
            "AreAccessRulesProtected",
            "S-1-5-18", "S-1-5-32-544",
            "original_v2r4_changed -ne $false",
            "cloud_cas_invoked -ne $false",
            "Get-V3OriginalNativeActionSha $task.Actions[0]",
            "Export-ScheduledTask -TaskName $role.name",
            "Test-V3FreshBackupFileBytes",
            "PR515-CloudSync-INACTIVE-20261022",
            "Get-FileHash -LiteralPath $cloudFile -Algorithm SHA256",
            "V3_PRECAS_PR515_FRESH_BACKUP_READONLY_COMPATIBILITY_V1",
            "COMPATIBLE_READONLY_NOT_RELEASED",
            "external_sha_pin_independently_authenticated=$false",
            "single_writer_pid_and_lock_proven=$false",
            "physical_task_restore_tested=$false",
            "scheduler_task_mutations=$false",
            "technical_release_proofs_credited=0",
        ):
            self.assertIn(required,s)
        # Reject any attempt to use this read-only report as old-intake stop,
        # a complete paper release or a substitute for the six proofs.
        self.assertIn("if($Execute){",s)
        self.assertIn("V3_CUTOVER_EXECUTION_LOCKED",s)
        self.assertIn("if($PreviewPr515PreCas) {",s)
        self.assertIn("if($BackupOriginalIntake) {",s)
        self.assertIn("$BackupOriginalIntake -or $Confirm -or",s)
        self.assertLess(s.index("if($Execute){"),s.index("if($PreviewPr515PreCas) {"))
        self.assert_locked_pr515_native_stop_only(s)
        self.assertNotIn("Invoke-RestMethod",s)
        self.assertNotIn("Invoke-WebRequest",s)
        self.assertNotIn("PR332-CloudSync-Vorher-",s)
        self.assertNotIn("drill_only=$false",s)



    def test_pr515_originalhost_two_cycle_preview_reads_host_but_cannot_release(self):
        """Real ARMED cycles are locally observed, never Cloud/CAS authority."""
        s=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        begin="function Read-V3Pr515ArmedTwoCycleOriginalHost("
        end="# This branch ONLY observes the current PR515 plus the new original Task XML."
        self.assertEqual(s.count(begin),1)
        observer=s.split(begin,1)[1].split(end,1)[0]
        for required in (
            "V3_PR515_ARMED_TWO_CYCLE_ORIGINALHOST_INPUT_V1",
            "V3_PR515_ORIGINALHOST_ARMED_TWO_CYCLE_LOCAL_READONLY_V1",
            "ARMED_TWO_ORIGINAL_LOCAL_CYCLES_OBSERVED_NOT_QUIESCED",
            "Get-FileHash -LiteralPath $fence -Algorithm SHA256",
            "Test-V3Pr515QuiescedLocalHold -Root $real -ExpectedPhase 'ARMED'",
            "Read-V3Pr515FreshRecoveryPreview -Report $Report",
            "Test-V3Pr515ArmedTwoCycleSnapshots -Evidence $input",
            "V3_ARMED_TWO_CYCLE_TIMEOUT_HOLD",
            "V3_ARMED_TWO_CYCLE_FENCE_CHANGED",
            "V3_ARMED_TWO_CYCLE_OLD_INTAKE_REARMED",
            "V3_ARMED_TWO_CYCLE_PR515",
        ):
            # Versioned tests accept either explicit PR515-source mismatch
            # or the independent original-host final reread check.
            if required == "V3_ARMED_TWO_CYCLE_PR515":
                self.assertIn("V3_ARMED_TWO_CYCLE_FINAL_PR515_SOURCE_CHANGED",observer)
            else:
                self.assertIn(required,observer)
        for forbidden in (
            r"(?m)^\s*(?:Disable|Stop|Enable|Start|Register|Unregister|Set)-ScheduledTask\b",
            r"(?m)^\s*(?:Remove|Copy|Move|Set|New|Add)-Item\b",
            r"(?m)^\s*(?:Invoke-RestMethod|Invoke-WebRequest|Invoke-Command)\b",
            r"\[IO\.File\]::(?:Move|Replace|WriteAllText)\(",
        ):
            self.assertNotRegex(observer,forbidden)
        self.assertIn("independent_cloud_cas_never_invoked_verified=$false",observer)
        self.assertIn("independent_cloud_old_only_verified=$false",observer)
        self.assertIn("fence_phase_promoted=$false",observer)
        self.assertIn("task_mutations_performed=$false",observer)
        self.assertIn("automatic_old_intake_rearm_allowed=$false",observer)
        self.assertIn("v3_paper_release_authorized=$false",observer)
        self.assertIn("technical_release_proofs_credited=0",observer)
        self.assertIn("[switch]$PreviewPr515ArmedTwoCycle",s)
        self.assertIn("[string]$ExpectedArmedFenceSha256=''",s)
        self.assertIn("(-not $PreviewPr515ArmedTwoCycle -and $ExpectedArmedFenceSha256)",s)
        self.assertIn("($PreviewPr515ArmedTwoCycle -and $ExpectedArmedFenceSha256 -cnotmatch",s)
        self.assertIn("$modeCount -ne 1",s)
        self.assertLess(s.index("if($Execute){"),s.index("if($PreviewPr515ArmedTwoCycle) {"))
        self.assertIn("V3_CUTOVER_EXECUTION_LOCKED",s)
        self.assert_locked_pr515_native_stop_only(s)


    def test_v3_existing_notebook_reader_current_cloud_snapshot_does_not_claim_never(self):
        notebook=(ROOT/"tools/v3-notebook-cas-audit-original-readonly-witness-INACTIVE.ps1").read_text(encoding="utf-8")
        for token in (
            "[switch]$PrecommitCloudInventory",
            "SET ROLE v3_cas_audit_reader;",
            "BEGIN TRANSACTION READ ONLY;",
            "v3_cas_audit.epoch_v1",
            "v3_cas_audit.intent_v1",
            "session_user",
            "current_user",
            "AUTHENTICATED_READER_CURRENT_EMPTY_NOT_HISTORICAL_NEVER",
            "V3_PRECOMMIT_READER_NONEMPTY_OR_UNVERIFIED_HOLD",
            "independent_tls_certificate_verified=$false",
            "independent_attempt_history_complete=$false",
            "historical_cas_never_proven=$false",
            "precommit_restore_authorized=$false",
            "v3_paper_release_authorized=$false",
            "V3_STAGE3_TWO_ORIGINAL_READONLY_AUDIT_SESSIONS_PASS_NO_CAS",
            "Remove-Item Env:\PGPASSWORD",
        ):
            self.assertIn(token,notebook)
        # Current SQL remains fixed/static: no dynamic caller SQL or extra
        # independent actor is introduced, and the original two-role smoke
        # remains the default.
        self.assertEqual(notebook.count("foreach ($check in $checks)"),1)
        self.assertEqual(notebook.count("catch {"),1)
        self.assertIn("if($PrecommitCloudInventory)",notebook)
        for forbidden in (
            "Start-ScheduledTask", "Enable-ScheduledTask", "Disable-ScheduledTask",
            "Invoke-RestMethod", "Invoke-WebRequest", "supabase db",
            "password='", "CAS_EXECUTE", "V3_PAPER_GO_LIVE",
        ):
            self.assertNotIn(forbidden,notebook)

    def test_v3_pr515_two_cloud_snapshot_join_is_pure_and_never_authorizes(self):
        source=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        mark="function Get-V3Pr515TwoSourceCloudSnapshotReview("
        end="# SOURCE ONLY: assess the evidence needed from the EXISTING exclusive CAS"
        self.assertEqual(source.count(mark),1)
        review=source.split(mark,1)[1].split(end,1)[0]
        for required in (
            "Test-V3PrecommitCurrentCloudInventory -Inventory $Cloud",
            "AUTHENTICATED_READER_CURRENT_EMPTY_NOT_HISTORICAL_NEVER",
            "$Reader.epoch_count -eq 0",
            "$Reader.intent_count -eq 0",
            "independent_tls_certificate_verified -eq $false",
            "independent_attempt_history_complete -eq $false",
            "historical_cas_never_proven -eq $false",
            "REVIEW_ONLY_CURRENT_OLD_ONLY_AND_READER_EMPTY_CAS_HISTORY_UNKNOWN",
            "HOLD_TWO_SOURCE_CLOUD_SNAPSHOT_DRIFT_OR_UNTRUSTED",
            "complete_historical_cas_never_proven=$false",
            "originalhost_quiesced_or_precommit_restore_authorized=$false",
            "native_rearm_or_cloud_cas_authorized=$false",
            "v3_paper_release_authorized=$false",
            "technical_release_proofs_credited=0",
        ):
            self.assertIn(required,review)
        self.assertNotRegex(review,r"(?m)^\s*(?:Enable|Disable|Start|Stop|Register)-ScheduledTask\b")
        self.assertNotRegex(review,r"(?m)^\s*(?:Invoke-RestMethod|Invoke-WebRequest|Remove-Item|Set-Content)\b")
        self.assert_locked_pr515_native_stop_only(source)


    def test_v3_precommit_reader_sanitized_hold_diagnostics_preserve_fail_closed(self):
        notebook=(ROOT/"tools/v3-notebook-cas-audit-original-readonly-witness-INACTIVE.ps1").read_text(encoding="utf-8")
        # Same original SQL/actor/default two-role gate, only categorized HOLD.
        self.assertEqual(notebook.count("foreach ($check in $checks)"),1)
        self.assertEqual(notebook.count("    catch {"),1)
        self.assertIn("if($PrecommitCloudInventory)",notebook)
        self.assertIn("READER_PRECOMMIT_HOLD_CLASS=$holdClass",notebook)
        for reason in (
            "LOCAL_READER_IDENTITY_OR_DPAPI", "POSTGRES_READONLY_QUERY_OR_CONNECTION",
            "CURRENT_JSON_DECODE", "CURRENT_IDENTITY_OR_SCHEMA",
            "CURRENT_UTC_FRESHNESS", "CURRENT_AUDIT_LEDGER_COUNTS",
            "CURRENT_READER_ROLE_ISOLATION", "CURRENT_NEGATIVE_AUTHORITY_FLAGS",
        ):
            self.assertIn(reason,notebook)
        self.assertEqual(notebook.count("throw 'V3_PRECOMMIT_READER_NONEMPTY_OR_UNVERIFIED_HOLD'"),5)
        self.assertIn("BEGIN TRANSACTION READ ONLY;",notebook)
        self.assertIn("independent_attempt_history_complete=$false",notebook)
        self.assertIn("v3_paper_release_authorized=$false",notebook)
        catch=notebook.split("    catch {",1)[1].split("    finally {",1)[0]
        paper_release = """if($PaperReleaseSignedCurrent){
            $reason=[string]$_.Exception.Message
            if($reason -cnotmatch '^V3_(PAPER_RELEASE_READER|PAPER_READER|NOTEBOOK_READER|STAGE3)_[A-Z0-9_]{1,90}$'){
                $reason='UNSPECIFIED'
            }
            Write-Output "READER_PAPER_RELEASE_HOLD_CLASS=$holdClass;REASON=$reason"
        }"""
        self.assertEqual(catch.count(paper_release), 1)
        for forbidden in ("Write-Output $output","Write-Output $_","Write-Error","Exception.Message"):
            self.assertNotIn(forbidden,catch.replace(paper_release, "", 1))
        self.assertEqual(catch.count("READER_PRECOMMIT_HOLD_CLASS="),1)
        self.assertNotIn("Invoke-RestMethod",notebook)
        self.assertNotIn("Start-ScheduledTask",notebook)

    def test_v3_future_durable_reader_reuses_original_actor_without_release(self):
        reader=(ROOT/"tools/v3-notebook-cas-audit-original-readonly-witness-INACTIVE.ps1").read_text(encoding="utf-8")
        for required in (
            "[switch]$PostcommitDurableIntent",
            "V3_READER_MODE_CONFLICT",
            "SET ROLE v3_cas_audit_reader;",
            "BEGIN TRANSACTION READ ONLY;",
            "V3_ORIGINAL_READER_DURABLE_PREINVOKE_INTENT_V1",
            "JOIN v3_cas_audit.intent_v1 i ON i.epoch_id=e.epoch_id",
            "(SELECT count(*) FROM v3_cas_audit.epoch_v1)=1",
            "(SELECT count(*) FROM v3_cas_audit.intent_v1)=1",
            "CURRENT_ONE_COMMITTED_PREINVOKE_INTENT_NOT_CAS_RELEASE",
            "historical_cas_never_proven=$false",
            "complete_cas_attempt_custody_proven=$false",
            "originalhost_authenticated_here=$false",
            "cloud_cas_authorized=$false",
            "precommit_restore_authorized=$false",
            "v3_paper_release_authorized=$false",
        ):
            self.assertIn(required,reader)
        self.assertEqual(reader.count("foreach ($check in $checks)"),1)
        self.assertEqual(reader.count("    catch {"),1)
        for forbidden in ("Invoke-RestMethod","Invoke-WebRequest",
                          "Start-ScheduledTask","Stop-ScheduledTask"):
            self.assertNotIn(forbidden,reader)

    def test_v3_pr515_postcommit_reader_exact_scope_join_is_pure(self):
        cutover=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        mark="function Get-V3Pr515DurableReaderIntentSourceReview("
        boundary="# SOURCE ONLY: assess the evidence needed from the EXISTING exclusive CAS"
        self.assertEqual(cutover.count(mark),1)
        review=cutover.split(mark,1)[1].split(boundary,1)[0]
        for expected in (
            "V3_ORIGINAL_READER_DURABLE_PREINVOKE_INTENT_V1",
            "V3_PR515_ORIGINAL_EXPECTED_PREINVOKE_SCOPE_V1",
            "REVIEW_ONLY_EXACT_COMMITTED_INTENT_MATCH_UNAUTHENTICATED_HERE",
            "externally_complete_attempt_history_proven=$false",
            "old_writer_auto_rearm_allowed=$false",
            "precommit_restore_authorized=$false",
            "cloud_cas_invoke_authorized=$false",
            "v3_paper_release_authorized=$false",
            "technical_release_proofs_credited=0",
        ):
            self.assertIn(expected,review)
        self.assertNotRegex(review,r"(?m)^\s*(?:Enable|Disable|Start|Stop|Register)-ScheduledTask\b")
        self.assertNotRegex(review,r"(?m)^\s*(?:Invoke-RestMethod|Invoke-WebRequest|Remove-Item|Set-Content)\b")
        self.assert_locked_pr515_native_stop_only(cutover)


    def test_pr515_separate_armed_to_quiesced_source_stays_hardlocked(self):
        s=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        begin="function Invoke-V3Pr515ArmedToQuiescedSOURCE_ONLY("
        end="# Current PR515 PRE-COMMIT manual recovery SOURCE ONLY."
        self.assertEqual(s.count(begin),1)
        body=s.split(begin,1)[1].split(end,1)[0]
        self.assertLess(body.index("throw 'V3_PR515_ARMED_TO_QUIESCED_SOURCE_UNCONDITIONALLY_LOCKED'"),
                        body.index("Read-V3Pr515ArmedTwoCycleOriginalHost"))
        self.assertLess(body.index("throw 'V3_PR515_QUIESCED_EXTERNAL_PID_AND_CAS_CUSTODY_NOT_WIRED'"),
                        body.index("[IO.File]::Replace($temp,$fence,$backup,$true)"))
        for token in (
            "V3_PR515_ORIGINALHOST_ARMED_TWO_CYCLE_LOCAL_READONLY_V1",
            "Get-FileHash -LiteralPath $fence -Algorithm SHA256",
            "Set-Acl -LiteralPath $temp -AclObject $acl",
            "Test-V3ScopedIntakeTaskSet -Names @($marker.task_names)",
            "V3_QUIESCED_NATIVE_INTAKE_REARMED",
            "V3_QUIESCED_AFTERCARE_NOT_RUNNING",
            "QUIESCED_LOCAL_ONLY_PENDING_INDEPENDENT_POSTSTOP_ACK",
            "external_cas_never_history_verified_here=$false",
            "automatic_old_writer_rearm_allowed=$false",
            "cloud_cas_invocation_authorized=$false",
            "v3_paper_release_authorized=$false",
        ):
            self.assertIn(token,body)
        for forbidden in ("Enable-ScheduledTask","Disable-ScheduledTask",
                          "Stop-ScheduledTask","Start-ScheduledTask",
                          "Invoke-RestMethod","Invoke-WebRequest"):
            self.assertNotIn(forbidden,body)
        self.assert_locked_pr515_native_stop_only(s)


    def test_pr515_original_supervisor_periodic_ready_is_not_release_authority(self):
        source=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        stop=source.split("function Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY(",1)[1].split(
            "# The exact future PR515 ARMED -> QUIESCED phase transition",1)[0]
        for required in (
            "Get-ScheduledTask -TaskName 'CryptoMiniPC-RuntimeSupervisor'",
            "$supervisorTask.State -notin @('Ready','Running')",
            "$supervisorTask.TaskPath -cne",
            "$supervisorTask.Principal.UserId -notin",
            "@($supervisorTask.Actions).Count -ne 1",
            "V3_PRECAS_SUPERVISOR_SCHEDULE_OR_OWNER_DRIFT",
            "V3_PRECAS_ARMED_NOT_ACKED_LEAVE_FENCE",
            "V3_INTAKE_SUPERVISOR_REARM_BLOCKED",
            "$supervisorAt -gt $at",
            "$cloudAt -gt $at",
            "V3_PR515_NATIVE_STOP_SOURCE_UNCONDITIONALLY_LOCKED",
        ):
            self.assertIn(required,stop,required)
        self.assertNotIn("V3_PRECAS_SUPERVISOR_NOT_RUNNING",stop)
        self.assertLess(stop.index("V3_PRECAS_SUPERVISOR_SCHEDULE_OR_OWNER_DRIFT"),
                        stop.index("V3_PRECAS_ARMED_NOT_ACKED_LEAVE_FENCE"))
        armed=stop.split(" if((Test-Path -LiteralPath $fence)",1)[1]
        self.assertNotRegex(armed,r"(?m)^\s*(?:Disable|Stop)-ScheduledTask\b")
        self.assert_locked_pr515_native_stop_only(source)

    def test_pr515_armed_stage4_phase_boundary_prevents_stop(self):
        source=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        stop=source.split("function Invoke-V3Pr515ScopedNativeStopSOURCE_ONLY(",1)[1].split(
            "# The exact future PR515 ARMED -> QUIESCED phase transition",1)[0]
        for token in (
            "V3_PR515_NATIVE_STOP_SOURCE_UNCONDITIONALLY_LOCKED",
            "V3_PRECAS_ARMED_NOT_ACKED_LEAVE_FENCE",
            "V3_PRECAS_ARMED_FENCE_FILE_DRIFT_LEAVE_FENCE",
            "V3_PRECAS_ARMED_FENCE_ACL_DRIFT_LEAVE_FENCE",
            "V3_PRECAS_ARMED_FENCE_CONTENT_DRIFT_LEAVE_FENCE",
            "V3_PRECAS_UNEXPECTED_NATIVE_INTAKE_STATE_LEAVE_FENCE",
            "V3_PR515_ORIGINALHOST_ARMED_STAGE4_HANDOFF_SOURCE_V1",
            "ARMED_FENCE_ACKED_AWAIT_INDEPENDENT_STAGE4_ISSUER_COMMIT",
            "original_fence_sha256=$armedFenceSha",
            "reviewed_repo_commit_sha=$ReviewedRepoSha",
            "reviewed_pr515_cloudsync_source_sha256=$ReviewedPr515Sha",
            "reviewed_v3_bundle_sha256=$ReviewedBundleSha",
            "reviewed_v3_strategy_sha256=$ReviewedStrategySha",
            "original_fence_phase='ARMED'",
            "supervisor_postmarker_armed_ack=$true",
            "pr515_cloudsync_postmarker_armed_ack=$true",
            "independent_stage4_epoch_committed_here=$false",
            "independent_issuer_inhibit_committed_here=$false",
            "independent_complete_attempt_history_attested_here=$false",
            "native_intake_tasks_changed_here=$false",
            "automatic_old_writer_rearm_allowed=$false",
            "V3_PR515_PHASE_B_EXTERNAL_SCHEDULER_CUSTODY_RELEASE_NOT_AUTHORIZED",
        ):
            self.assertIn(token,stop,token)
        self.assertLess(stop.index("V3_PRECAS_ARMED_NOT_ACKED_LEAVE_FENCE"),
                        stop.index("V3_PR515_ORIGINALHOST_ARMED_STAGE4_HANDOFF_SOURCE_V1"))
        self.assertLess(stop.index("return [pscustomobject]@{\n  kind='V3_PR515_ORIGINALHOST_ARMED_STAGE4_HANDOFF_SOURCE_V1'"),
                        stop.index("V3_PR515_PHASE_B_EXTERNAL_SCHEDULER_CUSTODY_RELEASE_NOT_AUTHORIZED"))
        # Match the actual command statements, not the earlier explanatory comments.
        native_disable=stop.index("\n  Disable-ScheduledTask -TaskName")
        native_stop=stop.index("\n  Stop-ScheduledTask -TaskName")
        self.assertLess(stop.index("V3_PR515_PHASE_B_EXTERNAL_SCHEDULER_CUSTODY_RELEASE_NOT_AUTHORIZED"),
                        stop.index("return Invoke-V3Pr661IssuerBoundIntakeStopSOURCE_ONLY"))
        self.assertLess(stop.index("V3_ISSUER_BOUND_NATIVE_STOP_PRODUCTION_RELEASE_HOLD"),
                        native_disable)
        self.assertLess(stop.index("V3_ISSUER_BOUND_NATIVE_STOP_SIGNATURE_OR_PIN_HOLD"),
                        native_disable)
        self.assertLess(native_disable,native_stop)
        self.assert_locked_pr515_native_stop_only(source)

    def test_pr515_signed_current_cas_join_includes_physical_armed_recovery_but_never_releases(self):
        source=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        signed=source.split("if($ReviewSignedCurrentCasCustody){",1)[1].split(
            "if(-not $ReviewSignedCurrentCasCustody -and",1)[0]
        self.assertIn("Get-V3Pr515SignedCasAndCloudSeriesReview -SignedCas $proof -Cloud $cloud",signed)
        self.assertIn("if([string]$phase.phase -ceq 'ARMED'){",signed)
        self.assertIn("Get-V3Pr515ArmedOnlyRecoveryReadback -Root $TradingRoot -ExpectedFenceSha256 $ExpectedCurrentFenceSha256",signed)
        self.assertIn("originalhost_armed_only_recovery",signed)
        self.assertIn("complete_attempt_unknown_custody_authenticated -NotePropertyValue $false",signed)
        self.assertIn("rollback_release_authorized -NotePropertyValue $false",signed)
        self.assertLess(signed.index("Get-V3Pr515SignedCasAndCloudSeriesReview"),
                        signed.index("Get-V3Pr515ArmedOnlyRecoveryReadback"))
        for forbidden in ("Enable-ScheduledTask", "Start-ScheduledTask",
                          "Disable-ScheduledTask", "Stop-ScheduledTask", "Remove-Item"):
            self.assertNotIn(forbidden,signed)
        self.assertIn("V3_PRECOMMIT_INDEPENDENT_CLOUD_CAS_AUTHORITY_NOT_WIRED",source)
        self.assert_locked_pr515_native_stop_only(source)

    def test_pr515_armed_only_recovery_review_keeps_restore_locked(self):
        source=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        helper=source.split("function Get-V3Pr515ArmedOnlyRecoveryReadback(",1)[1].split(
            "# The exact future PR515 ARMED -> QUIESCED phase transition",1)[0]
        for token in (
            "V3_PR515_ARMED_ONLY_RECOVERY_ORIGINALHOST_REVIEW_V1",
            "V3_PR515_ARMED_ONLY_FENCE_FILE_OR_SHA_HOLD",
            "V3_PR515_ARMED_ONLY_FENCE_ACL_HOLD",
            "V3_PR515_ARMED_ONLY_FOREIGN_FENCE_HOLD",
            "HOLD_ARMED_ONLY_RUNNING_INDEPENDENT_CAS_CUSTODY_REQUIRED",
            "HOLD_ARMED_NATIVE_STOP_RECOVERY_SEPARATE_GATES_REQUIRED",
            "HOLD_ARMED_MIXED_TASK_STATE_MANUAL_INCIDENT",
            "rollback_file_mutation_authorized=$false",
            "native_stop_or_restore_authorized=$false",
            "independent_complete_cas_attempt_history_authenticated=$false",
            "automatic_old_writer_rearm_allowed=$false",
        ):
            self.assertIn(token,helper,token)
        for forbidden in ("Enable-ScheduledTask","Start-ScheduledTask","Stop-ScheduledTask",
                          "Disable-ScheduledTask","Remove-Item","Invoke-RestMethod",
                          "Invoke-WebRequest","[IO.File]::WriteAllText"):
            self.assertNotIn(forbidden,helper)
        cli=source.split("if($ReviewOriginalhostArmedOnlyRecovery){",1)[1].split(
            "# ExecuteOriginalhostArmedOnly is the ONLY permitted mutation mode.",1)[0]
        self.assertIn("V3_PR515_ARMED_ONLY_RECOVERY_MODE_CONFLICT",cli)
        self.assertIn("Get-V3Pr515ArmedOnlyRecoveryReadback -Root $TradingRoot",cli)
        self.assertIn("$review|ConvertTo-Json -Compress -Depth 4",cli)
        self.assertIn("return",cli)
        self.assertIn("V3_PR515_PRECOMMIT_RESTORE_SOURCE_UNCONDITIONALLY_LOCKED",source)
        self.assertIn("V3_PRECOMMIT_INDEPENDENT_CLOUD_CAS_AUTHORITY_NOT_WIRED",source)
        self.assert_locked_pr515_native_stop_only(source)

    def test_pr515_armed_failure_manual_rescue_review_not_executable(self):
        source=(ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1").read_text(encoding="utf-8")
        helper=source.split("function Test-V3Pr515ArmedRecoveryIdentity(",1)[1].split(
            "# Pure SOURCE-ONLY comparison of two ORIGINAL Supervisor",1)[0]
        for token in (
            "Test-V3Pr515FreshRecoveryIdentity -Preview $Before",
            "V3_PRECAS_PR515_ARMED_POSTSTOP_READONLY_COMPATIBILITY_V1",
            "ARMED_DISABLED_NATIVE_SOURCE_MATCH_NOT_RELEASED",
            "poststop_disabled_only_native_xml_recheck_pass -eq $true",
            "independent_cloud_cas_never_invoked_verified -eq $false",
            "external_sha_pin_independently_authenticated -eq $false",
            "physical_task_restore_tested -eq $false",
            "scheduler_task_mutations -eq $false",
        ):
            self.assertIn(token,helper)
        review=source.split("function Resolve-V3ScopedCutoverRecovery(",1)[1].split(
            "# Exact adapter for the *actual* 15-Oct",1)[0]
        self.assertIn("HOLD_ARMED_PARTIAL_STOP_MANUAL_INCIDENT_NO_REARM",review)
        self.assertIn("HOLD_ARMED_UNAUTHENTICATED_EXTERNAL_CLOUD_CAS_CUSTODY",review)
        self.assertIn("HOLD_ARMED_CURRENT_BACKUP_OR_INDEPENDENT_CLOUD_ACK",review)
        self.assertIn("Test-V3Pr515ArmedRecoveryIdentity -Before $current -After $armed",review)
        # The first version had an unbound $marker: branch existed only in text.
        self.assertIn("$marker=[string]$Receipt.fence_marker_phase",review)
        self.assertIn("elseif($phase -eq 'ARMED' -and $marker -eq 'ARMED')",review)
        self.assertIn("elseif($phase -eq 'QUIESCED' -and $marker -ceq 'QUIESCED'",review)
        restore=source.split("function Invoke-V3Pr515PrecommitRestoreSOURCE_ONLY(",1)[1].split(
            "# Native TaskScheduler disable may change exactly one XML field:",1)[0]
        for required in (
            "$currentPhase=[string]$marker.phase",
            "$currentPhase -notin @('ARMED','QUIESCED')",
            "$RecoveryReceipt.fence_marker_phase -cne $currentPhase",
            "Test-V3Pr515ArmedRecoveryIdentity -Before $before -After $actual",
            "Test-V3Pr515QuiescedRecoveryIdentity -Before $before -After $actual",
            "PRE_CAS_ARMED_MANUAL_RESTORE_REVIEW_CANDIDATE_NOT_EXECUTABLE",
            "PRE_CAS_MANUAL_ROLLBACK_REVIEW_CANDIDATE",
            "if($currentPhase -ceq 'QUIESCED'){",
            "V3_PRECOMMIT_ARMED_FENCE_CHANGED_BEFORE_MANUAL_RECOVERY",
            "V3_PRECOMMIT_INDEPENDENT_CLOUD_CAS_AUTHORITY_NOT_WIRED",
        ):
            self.assertIn(required,restore)
        self.assertLess(
            restore.index("V3_PRECOMMIT_INDEPENDENT_CLOUD_CAS_AUTHORITY_NOT_WIRED"),
            restore.index("Enable-ScheduledTask")
        )
        self.assert_locked_pr515_native_stop_only(source)

        self.assertIn("Test-V3PrecommitCurrentCloudInventory -Inventory $Receipt.current_prod_cloud_inventory",review)
        self.assertIn("independent_cloud_precommit_cas_never_invoked_ack -eq $true",review)
        self.assertIn("automatic_old_writer_rearm_allowed=$false",review)
        self.assertIn("host_rollback_implemented=$false",review)
        for forbidden in ("Enable-ScheduledTask","Disable-ScheduledTask",
                          "Start-ScheduledTask","Stop-ScheduledTask"):
            self.assertNotIn(forbidden,review)
        self.assert_locked_pr515_native_stop_only(source)
        self.assertIn("V3_PR515_PRECOMMIT_RESTORE_SOURCE_UNCONDITIONALLY_LOCKED",source)
        self.assertIn("V3_PR515_QUIESCED_EXTERNAL_PID_AND_CAS_CUSTODY_NOT_WIRED",source)


OP=ROOT/"tools/minipc-v3-paper-cutover-operator-INACTIVE.ps1"
SQL=ROOT/"supabase/v3-cas-t0-private-reader-witness-INACTIVE.sql"

class ForwardT0CmsContract(unittest.TestCase):
    def test_exact_existing_host_function_and_single_dispatch(self):
        src = OP.read_text(encoding="utf-8")
        self.assertEqual(src.count("function Test-V3ForwardT0SignedCurrentCatalog("), 1)
        self.assertEqual(src.count("function Test-V3SignedNotebookPrecommitInventory("), 1)
        self.assertIn("if($crypto.crypto_signature_valid -ne $true){return [pscustomobject]$out}", src)
        start = src.index("function Test-V3SignedNotebookPrecommitInventory(")
        end = src.index("# A real Windows XML recovery artifact", start)
        caller = src[start:end]
        self.assertLess(caller.index("if($crypto.crypto_signature_valid"), caller.index("Test-V3ForwardT0SignedCurrentCatalog -RawJson"))
        self.assertIn("V3_CAS_FORWARD_T0_CURRENT_CATALOG_READONLY_V1", caller)
        self.assertIn("V3_CAS_READER_CURRENT_PRIVATE_AUDIT_SNAPSHOT_V1", caller)

    def test_cloud_fields_are_exactly_consumed_and_types_are_not_coerced(self):
        source = OP.read_text(encoding="utf-8")
        sql = SQL.read_text(encoding="utf-8")
        block = source.split("function Test-V3ForwardT0SignedCurrentCatalog(",1)[1].split(
            "# Only validates authentic CURRENT Notebook Reader data",1)[0]
        fields = (
            "kind observed_at_utc actor requested_role active_series_count "
            "original_active_series_count epoch_count intent_count attempt_count "
            "dispatch_unknown_count inhibit_count cas_rpc_count executor_can_login "
            "history_never_proven complete_attempt_unknown_custody_authenticated "
            "t0_authenticated armed_marker_cancel_authorized "
            "native_stop_restore_authorized cas_or_v3_paper_authorized"
        ).split()
        for field in fields:
            self.assertIn("'"+field+"'", block)
            self.assertIn("'"+field+"'", sql)
        for marker in (
            "V3_FORWARD_T0_SCHEMA_DRIFT",
            "V3_FORWARD_T0_DUPLICATE_FIELD",
            "V3_FORWARD_T0_UTC_FORMAT",
            "V3_FORWARD_T0_STALE_OR_ACTOR_DRIFT",
            "V3_FORWARD_T0_NONZERO_OR_WRONG_TYPE",
            "V3_FORWARD_T0_UNSAFE_AUTHORITY_FLAG",
            r"\s*:\s*0(?=\s*[,}])",
            r"\s*:\s*false(?=\s*[,}])",
        ):
            self.assertIn(marker, block)
        self.assertIn("$age -gt 120", block)

    def test_all_release_and_history_authorities_stay_negative(self):
        src = OP.read_text(encoding="utf-8")
        block = src.split("function Test-V3ForwardT0SignedCurrentCatalog(",1)[1].split(
            "# Only validates authentic CURRENT Notebook Reader data",1)[0]
        for flag in (
            "independent_notebook_key_custody_verified_here",
            "independent_cas_attempt_history_complete",
            "historical_cas_never_verified",
            "originalhost_t0_time_and_fence_bound",
            "native_stop_or_restore_authorized",
            "armed_marker_cancel_authorized",
            "cloud_cas_dispatch_authorized",
            "v3_paper_release_authorized",
        ):
            self.assertIn(flag+"=$false", block)
            self.assertNotIn(flag+"=$true", block)
        self.assertIn("SIGNED_CURRENT_FORWARD_T0_CATALOG_NOT_RELEASE",block)
        self.assertNotRegex(block, r"(?m)^\s*(?:Stop|Start|Enable|Disable|Register)-ScheduledTask\b")
        self.assertNotRegex(block, r"(?m)^\s*(?:Remove-Item|Invoke-RestMethod|Invoke-Command)\b")


if __name__=="__main__":
    unittest.main()
