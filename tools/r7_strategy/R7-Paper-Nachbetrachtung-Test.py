"""New integration test: native sweep -> observation -> snapshot -> economic report."""
import hashlib
import json
import runpy
import sys
import tempfile
import zipfile
from datetime import timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent


def growing_quote_inventory(adapter, compare, hook, native, trial, archive, root, start, series):
    """The actual 26 Dec inventory shape, including the 905 local/archive overlap."""
    source = root / "large-local"
    source.mkdir()
    original = root / "large-original.zip"
    augmented = root / "large-augmented.zip"
    output = root / "large-report"
    output.mkdir()
    def raw_quote(n):
        at = (start + timedelta(seconds=n)).isoformat()
        return adapter["encode"]({"kind":"R7_ACCEPTED_SWEEP_QUOTE_V1","series_id":series,
            "candidate_id":f"scale-{n % 128:03}","pair":"CCC/EUR","at_utc":at,
            "observed_at_utc":at,"bid":100,"ask":100.2})
    with zipfile.ZipFile(archive) as base, zipfile.ZipFile(original, "w", zipfile.ZIP_DEFLATED) as saved:
        manifest = json.loads(base.read("manifest.json"))
        for member in base.infolist():
            if member.filename != "manifest.json":
                saved.writestr(member.filename, base.read(member))
        for n in range(3746):
            raw = raw_quote(n)
            saved.writestr("quotes/"+hashlib.sha256(raw).hexdigest()+".quote", raw)
        saved.writestr("manifest.json", adapter["encode"](dict(manifest, quote_count=3746)))
    for n in range(3746-905, 47969):
        raw = raw_quote(n)
        (source/(hashlib.sha256(raw).hexdigest()+".quote")).write_bytes(raw)
    assert len(list(source.glob("*.quote"))) == 45128
    from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as capture
    limits = hook["retention_window_for_inventory"](root, source, native)
    assert limits["capture_files"] == 45128 and limits["maximum_utilization"] > 1
    assert limits["capture_retention_hours"] == capture.MIN_LOCAL_CAPTURE_RETENTION_HOURS
    checks = []
    catalog = capture.OriginalCaptureCatalog(source)
    catalog.build(checkpoint=lambda: checks.append(1), recent_since=start)
    assert not list(catalog.paths(start,start+timedelta(days=1),"CCC/EUR"))
    assert 0 < len(checks) < 400, len(checks)
    adapter["augment"](original, source, augmented)
    expected = adapter["_quote_records"](adapter["archived_quote_blobs"](augmented), series)["candidates"]
    assert sum(map(len, expected.values())) == 47969
    assert len(expected) == 128
    with adapter["quote_index"](root/"large-index.sqlite") as index:
        index.load(adapter["archived_quote_blobs"](augmented), series)
        assert index.fingerprint() == compare["fingerprint"](expected)
        assert index.get("scale-042") == expected["scale-042"]
        assert index.get("missing", []) == []
    # The full aftercare consumer must also publish a report with all six
    # horizons, without a second archive/retirement authority.
    configured_trial = dict(trial, observation_retention={"minimum_hours":72,"maximum_case_reports":1})
    from unittest.mock import patch
    with patch.dict(hook["evaluate_aftercare"].__globals__, {
        "retain_completed_quotes":lambda *a, **k: (_ for _ in ()).throw(AssertionError("parallel quote retention"))
    }):
        result = hook["evaluate_aftercare"](native, configured_trial, original, source, source, output,
                                            30, latest_only=True, unified_retention=True)
        doc = json.loads(result.read_bytes())
        assert doc["decision_quotes_sha256"] == compare["fingerprint"](expected)
        assert set(doc["horizon_results"]) == {"30","60","120","360","1440","4320"}
        assert hook["evaluate_aftercare"](native, configured_trial, original, source, source, output,
                                          30, latest_only=True, unified_retention=True) == result
        assert len(list(source.glob("*.quote"))) == 45128
    # Keep hash, per-record size, timestamp conflict and witness rules intact.
    raw = raw_quote(0)
    row = json.loads(raw)
    witness = adapter["encode"](dict(row, comparison_input={"witness":1}))
    def blob(data):
        return hashlib.sha256(data).hexdigest(), data
    with adapter["quote_index"](root/"conflict-index.sqlite") as index:
        index.load([blob(witness), blob(raw)], series)
        assert index.get(row["candidate_id"])[0]["comparison_input"] == {"witness":1}
        for invalid in [blob(adapter["encode"](dict(row,bid=99))),
                        blob(adapter["encode"](dict(row,comparison_input={"witness":2}))),
                        ("0"*64, raw), blob(b"x"*4097), blob(adapter["encode"](dict(row,series_id="foreign")))]:
            try:
                index.load([invalid], series)
            except ValueError:
                pass
            else:
                raise AssertionError("Invalid quote accepted")
    # Duplicate filename with different local bytes is not silently discarded.
    duplicate = source/(hashlib.sha256(raw_quote(3745)).hexdigest()+".quote")
    duplicate.write_bytes(raw_quote(3746))
    try:
        adapter["augment"](original, source, root/"bad-overlap.zip")
    except ValueError as exc:
        assert str(exc) == "Active and archived original quote bytes differ"
    else:
        raise AssertionError("Conflicting local/archive overlap accepted")
    print("47969_DISTINCT_45128_LOCAL_3746_ARCHIVED_QUOTES_SIX_HORIZONS_AND_INTEGRITY_PASS")


def main():
    hook = runpy.run_path(str(HERE/"R7-Paper-Nachbetrachtung.py"))
    compare = runpy.run_path(str(HERE/"R7-Originaldaten-Vergleich-v2.py"))
    helpers = runpy.run_path(str(HERE/"R7-Paper-Sweep-Wiederanlauf.py"))
    trial = compare["read_trial"](HERE/"R7-Parametervergleich-P1-P2-v1.json")
    root = Path(sys.argv[1])
    module = root/"paper_evaluator"/"v3_paper_position_protection_v1.py"
    raw = module.read_bytes().replace(b"\r\n",b"\n")
    trial["native_position_module_git_blob"] = hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()
    native = hook["native_from"](root,trial)
    from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as capture

    start,series = helpers["START"],helpers["SERIES"]
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        # Actual legacy format from the retained 15 Dec original: no case ZIP
        # digest. It must not abort unrelated economics or invent quote bytes.
        legacy = root / "legacy"
        legacy.mkdir()
        adapter = runpy.run_path(str(HERE/"R7-Paper-Beobachtung.py"))
        wanted = "1" * 64
        old = adapter["encode"]({"kind":"R7_PAPER_WIRKUNGSFALL_V1", "series_id":series,
                                 "case":{"case_id":"legacy"}, "retired_quote_sha256":[wanted]})
        (legacy / ("R7-Wirkungsfall-"+hashlib.sha256(old).hexdigest()+".json")).write_bytes(old)
        missing = {}
        assert list(hook["retained_quote_blobs"](adapter, legacy, series, {"legacy"}, missing=missing)) == []
        assert missing == {"legacy":1}
        missing.clear()
        assert list(hook["retained_quote_blobs"](adapter, legacy, series, {"legacy"}, available={wanted}, missing=missing)) == []
        assert missing == {}
        scenario = helpers["Scenario"](root/"native",native,capture)
        scenario.add_fill("fixture","CCC")
        for end in range(5,31,5):
            observed_at = start + timedelta(minutes=end)
            rows = [[int((start+timedelta(minutes=i)).timestamp()),100,100.5,99.5,100,100,1]
                    for i in range(end-5,end)]
            capture.capture_public_1m(pair="CCC/EUR",altname="CCCEUR",outdir=scenario.snapshots,
                                      loader=lambda _:{"error":[],"result":{"CCCEUR":rows}},
                                      clock=lambda:observed_at)
        scenario.ack_all()
        observed = root/"observed"
        observed.mkdir()

        for minute in range(1,31):
            scenario.now = start+timedelta(minutes=minute)
            bid = 100 if minute < 21 else 110 if minute < 30 else 99
            hook["observed_sweep"](native,observed,series_id=series,
                journal=scenario.journal,capture_dir=scenario.snapshots,ack_file=scenario.ack,
                clock_now=lambda:scenario.now.isoformat(),
                ticker=lambda _:{"bid":bid,"ask":bid+0.2,"observed_at_utc":scenario.now.isoformat()},
                authorize_candidate=lambda _:{"can_tick":True},capture=lambda **_:None,
                capture_budget_seconds=0,initial_budget_eur=500,
                _capability=native._LOCKED_SWEEP_CAPABILITY)

        archive = root/"original.zip"
        ack_bytes = scenario.ack.read_bytes()
        manifest = {"runtime":{"repo_sha":trial["source_commit"],"series_id":series},
                    "packet_position_execution_contract_count":0,
                    "original_sha256":{"ack":hashlib.sha256(ack_bytes).hexdigest()},
                    "journal_count":1,"capture_count":0}
        with zipfile.ZipFile(archive,"w") as z:
            z.writestr("manifest.json",json.dumps(manifest))
            z.writestr("ack.json",ack_bytes)
            for path in scenario.journal.glob("*.json"):
                z.write(path,"journal/"+path.name)

        report_args = (native,trial,archive,observed,scenario.snapshots,root,30)
        adapter = runpy.run_path(str(HERE/"R7-Paper-Beobachtung.py"))
        growing_quote_inventory(adapter, compare, hook, native, trial, archive, root, start, series)
        replay_probe_values = []
        evaluate_aftercare = hook["evaluate_aftercare"]
        def replay_probe(*args, **kwargs):
            augmented = root/"retention-probe-augmented.zip"
            augmented.unlink(missing_ok=True)
            adapter["augment"](args[2],args[4],augmented)
            evidence_manifest,grouped,bars,acks,_ = compare["read_evidence"](
                augmented,trial,isolate_candle_conflicts=True)
            series_id = evidence_manifest["runtime"]["series_id"]
            tape = adapter["quote_tape"](args[3],series_id)
            replay_probe_values.append((grouped,bars,acks,evidence_manifest.get("conflicting_original_candles"),tape))
            return evaluate_aftercare(*args, **kwargs)
        hook["evaluate_native_aftercare"].__globals__["evaluate_aftercare"] = replay_probe
        report = hook["evaluate_aftercare"](*report_args)
        assert hook["evaluate_aftercare"](*report_args) == report
        direct_args = (native,trial,manifest["runtime"],scenario.journal,scenario.ack,
                       observed,scenario.snapshots,root,30)
        direct = hook["evaluate_native_aftercare"](*direct_args)
        assert direct == report
        original_replay_value = json.loads(report.read_bytes())
        baseline_grouped, baseline_bars, baseline_acks, baseline_conflicts, baseline_tape = replay_probe_values[-1]
        # A new read timestamp alone must not repeat all six economic replays.
        cache_output = root / "timestamp-cache"; cache_output.mkdir()
        first_identity = dict(manifest["runtime"], sampled_at_utc=start.isoformat())
        next_identity = dict(first_identity, sampled_at_utc=(start+timedelta(minutes=30)).isoformat())
        cached_path = hook["evaluate_native_aftercare"](native,trial,first_identity,scenario.journal,
            scenario.ack,observed,scenario.snapshots,cache_output,30,latest_only=True)
        initial_cached = json.loads(cached_path.read_bytes())
        replay_api = hook["components"]("R7-Paper-Wirtschaftsreplay.py")
        original_observations = replay_api["observations"]
        def fail_replay(*args, **kwargs):
            raise AssertionError("unchanged original evidence replays solely because of read clock")
        replay_api["observations"] = fail_replay
        try:
            cached_again = hook["evaluate_native_aftercare"](native,trial,next_identity,scenario.journal,
                scenario.ack,observed,scenario.snapshots,cache_output,30,latest_only=True)
            repeated_cached = json.loads(cached_again.read_bytes())
            assert repeated_cached["runtime_identity_at_report"] == next_identity
            assert repeated_cached["horizon_results"] == initial_cached["horizon_results"]
        finally:
            replay_api["observations"] = original_observations
        # All other identity fields still force a replay, even with no new prices.
        changed_identity = dict(next_identity, strategy_sha256="f"*64)
        replay_calls = []
        def count_replay(*args, **kwargs):
            replay_calls.append(True)
            return original_observations(*args, **kwargs)
        replay_api["observations"] = count_replay
        try:
            hook["evaluate_native_aftercare"](native,trial,changed_identity,scenario.journal,
                scenario.ack,observed,scenario.snapshots,cache_output,30,latest_only=True)
            assert len(replay_calls) == len(hook["HORIZONS"])
        finally:
            replay_api["observations"] = original_observations
        inventory_archive = root / "inventory-archive"
        inventory_archive.mkdir()
        # Real concurrent immutable publications/ACK extensions using the
        # native fixture. The background work sees a fixed generation, not
        # a moving live directory; the next pass picks up the extension.
        parallel = helpers["Scenario"](root/"concurrent-originals",native,capture)
        parallel.add_fill("before","AAA"); parallel.ack_all()
        parallel_archive = root/"concurrent-archive"; parallel_archive.mkdir()
        namespace = hook["archive_original_inventory"].__globals__
        previous_checkpoint = namespace["_background_checkpoint"]
        previous_evaluate = namespace["evaluate_aftercare"]
        selected = {path.name:path.read_bytes() for path in parallel.journal.glob("*.json")}
        selected_ack = parallel.ack.read_bytes()
        injected = [False]
        def append_during_replay():
            if not injected[0]:
                injected[0] = True
                parallel.add_fill("during-replay","BBB"); parallel.ack_all()
        def inspect_replay(_native,_trial,archive,*args,**kwargs):
            with zipfile.ZipFile(archive) as z:
                assert z.read("ack.json") == selected_ack
                assert {name[8:]:z.read(name) for name in z.namelist() if name.startswith("journal/")} == selected
            return "CONSISTENT_CHECKPOINT"
        try:
            namespace["_background_checkpoint"] = append_during_replay
            namespace["evaluate_aftercare"] = inspect_replay
            assert hook["evaluate_native_aftercare"](native,trial,manifest["runtime"],parallel.journal,
                parallel.ack,observed,parallel.snapshots,root,30) == "CONSISTENT_CHECKPOINT"
            assert injected[0] and len(list(parallel.journal.glob("*.json"))) > len(selected)
            before_archive = {name:path.read_bytes() for name,path in hook["_original_files"](parallel.journal,parallel.ack,parallel.snapshots).items()}
            injected[0] = False
            def append_during_archive():
                if not injected[0]:
                    injected[0] = True
                    parallel.add_fill("during-archive","DDD"); parallel.ack_all()
                    # An interrupted atomic-publication temp is not an original.
                    (parallel.journal/".v3-original-interrupted.tmp").write_bytes(b"not published")
            namespace["_background_checkpoint"] = append_during_archive
            checkpoint = hook["archive_original_inventory"](parallel.journal,parallel.ack,parallel.snapshots,parallel_archive)
            assert dict(hook["verified_original_inventory"](checkpoint)) == before_archive
            namespace["_background_checkpoint"] = previous_checkpoint
            hook["archive_original_inventory"](parallel.journal,parallel.ack,parallel.snapshots,parallel_archive)
            restored = root/"parallel-restored"
            hook["restore_original_inventory"](parallel_archive,restored)
            assert native.position_inventory(restored/"journal",series,restored/"ack.json") == native.position_inventory(parallel.journal,series,parallel.ack)
            # A real ACK regression is never accepted as harmless append.
            valid_ack = parallel.ack.read_bytes()
            injected[0] = False
            def lose_ack():
                if not injected[0]:
                    injected[0] = True
                    parallel.ack.write_bytes(selected_ack)
            namespace["_background_checkpoint"] = lose_ack
            manifests_before = set(parallel_archive.glob("*.json"))
            try:
                hook["archive_original_inventory"](parallel.journal,parallel.ack,parallel.snapshots,parallel_archive)
            except ValueError as exc:
                assert "monotone progress changed" in str(exc), exc
            else:
                raise AssertionError("ACK regression accepted")
            assert set(parallel_archive.glob("*.json")) == manifests_before
            parallel.ack.write_bytes(valid_ack)
        finally:
            namespace["_background_checkpoint"] = previous_checkpoint
            namespace["evaluate_aftercare"] = previous_evaluate

        source = (scenario.journal, scenario.ack, scenario.snapshots)
        # A real original inventory includes the writer's non-JSON lock.
        # Preserve its bytes for restoration without treating it as a receipt.
        (source[0] / ".v3-existing-owner-cycle.lock").write_bytes(b"\x00")
        original_files = {name: path.read_bytes() for name, path in hook["_original_files"](*source).items()}
        namespace = hook["archive_original_inventory"].__globals__
        publish = namespace["publish_report"]

        def fail_manifest(path, raw):
            if path.suffix == ".json":
                raise OSError("simulated manifest publication failure")
            publish(path, raw)

        namespace["publish_report"] = fail_manifest
        try:
            hook["archive_original_inventory"](*source, inventory_archive)
        except OSError as exc:
            assert str(exc) == "simulated manifest publication failure"
        else:
            raise AssertionError("Incomplete inventory publication accepted")
        finally:
            namespace["publish_report"] = publish
        assert not list(inventory_archive.glob("*.json"))
        assert original_files == {name: path.read_bytes() for name, path in hook["_original_files"](*source).items()}
        inventory_manifest = hook["archive_original_inventory"](*source, inventory_archive)
        assert hook["archive_original_inventory"](*source, inventory_archive) == inventory_manifest
        restored = root / "restored"
        hook["restore_original_inventory"](inventory_manifest, restored)
        recovered = (restored / "journal", restored / "ack.json", restored / "capture_dir")
        originals = hook["_original_files"](*source)
        restored_files = hook["_original_files"](*recovered)
        assert originals.keys() == restored_files.keys()
        assert all(path.read_bytes() == restored_files[name].read_bytes() for name, path in originals.items())
        baseline = native.position_inventory(source[0], series, source[1])
        native.configure_original_inventory_archive(root/"missing-mistral-originals")
        unavailable = native.position_inventory(source[0], series, source[1])
        assert unavailable["positions"] == baseline["positions"]
        assert unavailable["original_history_available"] is False
        assert native.financial_snapshot(unavailable, 500)["complete"] is False
        native.configure_original_inventory_archive(None)
        recovered_inventory = native.position_inventory(recovered[0], series, recovered[1])
        assert recovered_inventory == baseline
        archived_only_journal = root / "archived-only-journal"
        archived_only_journal.mkdir()
        native.configure_original_inventory_archive(inventory_archive)
        try:
            archive_backed_inventory = native.position_inventory(
                archived_only_journal, series, root / "archived-only-ack.json")
            assert archive_backed_inventory == baseline
        finally:
            native.configure_original_inventory_archive(None)
        # A hash-verified but malformed JSON receipt is still an integrity
        # failure; classification must not weaken the actual journal guard.
        bad_archive = root / "bad-receipt-archive"
        bad_archive.mkdir()
        bad_receipt = source[0] / ("f" * 64 + ".json")
        bad_receipt.write_bytes(b"\x00")
        try:
            hook["archive_original_inventory"](*source, bad_archive)
            native.configure_original_inventory_archive(bad_archive)
            try:
                native.position_inventory(archived_only_journal, series, root / "archived-only-ack.json")
            except json.JSONDecodeError:
                pass
            else:
                raise AssertionError("Malformed archived JSON receipt accepted")
        finally:
            native.configure_original_inventory_archive(None)
            bad_receipt.unlink()
        prior_cache = native._ORIGINAL_INVENTORY_CACHE
        verified_reader = native._read_verified_archived_originals
        verification_calls = {"count":0}
        def count_archive_verification(directory, **kwargs):
            verification_calls["count"] += 1
            yield from verified_reader(directory, **kwargs)
        native._read_verified_archived_originals = count_archive_verification
        try:
            native._ORIGINAL_INVENTORY_CACHE = None
            native.configure_original_inventory_archive(inventory_archive, defer_cache_miss=True)
            cold_local = native.position_inventory(source[0], series, source[1])
            assert cold_local["positions"] == baseline["positions"]
            assert cold_local["original_history_available"] is False
            assert verification_calls["count"] == 0
            native.configure_original_inventory_archive(inventory_archive, defer_cache_miss=False)
            warmed = native.position_inventory(source[0], series, source[1])
            assert warmed == baseline
            assert verification_calls["count"] == 1
            native.configure_original_inventory_archive(inventory_archive, defer_cache_miss=True)
            archive_signature = native._archive_directory_signature
            def unavailable_remote_metadata(_):
                raise AssertionError("Owner touched unavailable Mistral metadata")
            native._archive_directory_signature = unavailable_remote_metadata
            try:
                cached = native.position_inventory(source[0], series, source[1])
            finally:
                native._archive_directory_signature = archive_signature
            assert cached == baseline
            assert verification_calls["count"] == 1
        finally:
            native._read_verified_archived_originals = verified_reader
            native._ORIGINAL_INVENTORY_CACHE = prior_cache
            native.configure_original_inventory_archive(None)
        # Test the very same production 512-MiB boundary with a scaled limit:
        # exact fit, one byte over, no partial cache, local protection and recovery.
        assert native.MAX_ARCHIVE_POSITION_CACHE_BYTES == 512 * 1024 * 1024
        prior_limit = native.MAX_ARCHIVE_POSITION_CACHE_BYTES
        prior_cache = native._ORIGINAL_INVENTORY_CACHE
        try:
            native._ORIGINAL_INVENTORY_CACHE = None
            native.configure_original_inventory_archive(inventory_archive, defer_cache_miss=True)
            snapshot = native.prepare_original_inventory_archive(inventory_archive)
            used = sum(len(raw) + 128 for _, raw in snapshot)
            assert native.original_inventory_cache_usage()["archive_position_cache_bytes"] == used
            native.MAX_ARCHIVE_POSITION_CACHE_BYTES = used
            native._ORIGINAL_INVENTORY_CACHE = None
            assert native.prepare_original_inventory_archive(inventory_archive) == snapshot
            native.MAX_ARCHIVE_POSITION_CACHE_BYTES = used - 1
            native._ORIGINAL_INVENTORY_CACHE = None
            try:
                native.prepare_original_inventory_archive(inventory_archive)
            except native.ArchivePositionCacheCapacityDeferred:
                pass
            else:
                raise AssertionError("Over-capacity cache published")
            assert native._ORIGINAL_INVENTORY_CACHE is None
            cold = native.position_inventory(source[0], series, source[1])
            assert cold["positions"] == baseline["positions"]
            assert cold["original_history_available"] is False
            native.MAX_ARCHIVE_POSITION_CACHE_BYTES = prior_limit
            assert native.prepare_original_inventory_archive(inventory_archive) == snapshot
            assert native.position_inventory(source[0], series, source[1]) == baseline
        finally:
            native.MAX_ARCHIVE_POSITION_CACHE_BYTES = prior_limit
            native._ORIGINAL_INVENTORY_CACHE = prior_cache
            native.configure_original_inventory_archive(None)
        delta_capture_item = json.loads(next(source[2].glob("*.json")).read_bytes())
        delta_capture_item["captured_at_utc"] = (
            hook["components"]("R7-Paper-Beobachtung.py")["instant"](
                delta_capture_item["captured_at_utc"]) + timedelta(days=1)).isoformat()
        delta_capture = json.dumps(delta_capture_item,sort_keys=True,
                                   separators=(",",":")).encode()
        delta_capture_path = source[2] / (hashlib.sha256(delta_capture).hexdigest()+".json")
        delta_capture_path.write_bytes(delta_capture)
        hook["archive_original_inventory"](*source, inventory_archive)
        original_read_bytes = Path.read_bytes
        zip_reads = []
        def count_partition_reads(path):
            if path.suffix == ".zip":
                zip_reads.append(path.name)
            return original_read_bytes(path)
        Path.read_bytes = count_partition_reads
        try:
            native.configure_original_inventory_archive(inventory_archive, defer_cache_miss=True)
            native.prepare_original_inventory_archive(inventory_archive)
            native.position_inventory(source[0], series, source[1])
        finally:
            Path.read_bytes = original_read_bytes
            native.configure_original_inventory_archive(None)
        assert len(zip_reads) == 1, zip_reads
        assert native.financial_snapshot(recovered_inventory, 500) == native.financial_snapshot(baseline, 500)
        recovered_args = (native, trial, manifest["runtime"], *recovered[:2], observed, recovered[2], root, 30)
        assert hook["evaluate_native_aftercare"](*recovered_args) == report
        active_journal = root / "active-journal"
        active_capture = root / "active-capture"
        active_journal.mkdir()
        active_capture.mkdir()
        split_args = (native, trial, manifest["runtime"], active_journal, scenario.ack,
                      observed, active_capture, root, 30)
        split = json.loads(hook["evaluate_native_aftercare"](
            *split_args, original_inventory=inventory_manifest).read_bytes())
        baseline_report = json.loads(report.read_bytes())
        assert split["verified_supplemental_snapshots"] == 0
        assert all(split[key] == value for key, value in baseline_report.items()
                   if key != "verified_supplemental_snapshots")
        duplicate = next(scenario.journal.glob("*.json"))
        shadow = active_journal / duplicate.name
        shadow.write_bytes(duplicate.read_bytes())
        assert json.loads(hook["evaluate_native_aftercare"](
            *split_args, original_inventory=inventory_manifest).read_bytes()) == split
        shadow.write_bytes(duplicate.read_bytes() + b"\n")
        try:
            hook["evaluate_native_aftercare"](*split_args, original_inventory=inventory_manifest)
        except ValueError as exc:
            assert str(exc) == "Active and archived original journal bytes differ"
        else:
            raise AssertionError("Replay accepted conflicting active and archived original bytes")
        selected_digest = json.loads(inventory_manifest.read_bytes())["parts"][0]["sha256"]
        partition = inventory_archive / f"R7-Originalbestand-{selected_digest}.zip"
        partition.write_bytes(partition.read_bytes() + b"corrupt")
        refused = root / "refused"
        try:
            hook["restore_original_inventory"](inventory_manifest, refused)
        except ValueError as exc:
            assert str(exc) == "Original partition digest mismatch"
        else:
            raise AssertionError("Restore accepted corrupted inventory partition")
        assert not refused.exists()
        doc = json.loads(report.read_bytes())
        assert doc["verified_supplemental_snapshots"] > 0
        assert doc["economic_report"]["complete_cases"] == 1,doc["observations"]
        case = doc["observations"]["cases"][0]
        assert case["quote_quality"]["counts"]["over_120s"] == 0
        assert case["quote_quality"]["storage_complete"] == "UNPROVEN_WITHOUT_SWEEP_TIMELINE"
        assert set(case["early_floor_sensitivity"]) == {"P1_EARLY", "P2_EARLY"}
        assert doc["structure_price_diagnostic"]["productive_execution_bid_unchanged"] is True
        assert all(v["quote_path_sha256"] == case["quote_path_sha256"]
                   for v in case["early_floor_sensitivity"].values())
        arms = doc["observations"]["cases"][0]["arms"]
        assert arms["A"]["exit_reason"] == "HORIZON_MARK"
        assert arms["P1"]["partial_count"] == 1
        assert arms["P1"]["remaining_qty"] == 0
        assert arms["P2"]["partial_count"] == 1

        automatic = json.loads(hook["evaluate_aftercare"](*report_args,latest_only=True).read_bytes())
        assert set(automatic["horizon_results"]) == {"30","60","120","360","1440","4320"}
        assert automatic["horizon_results"]["30"]["economic_report"] == doc["economic_report"]
        assert automatic["runtime_identity_at_report"] == manifest["runtime"]
        assert automatic["original_case_events"][case["case_id"]]
        assert automatic["journal_phase_counts"]["PAPER_FILL:PAPER_FILLED"]["acked"] == 1
        actual = automatic["actual_case_economics"][case["case_id"]]
        assert actual["status"] == "ACKED_OPEN",actual
        assert actual["remaining_cost_eur"] > 0 and actual["observed_mark_count"] == 30
        assert actual["capital_eur_minutes"] > 0 and actual["observed_peak_net_eur"] > 0
        assert actual["peak_completeness"] == "NOT_ASSUMED_FROM_OBSERVED_QUOTES"

        # Exact verified generation: six previous comparisons, zero new
        # economic comparisons or report changes on a subsequent identical run.
        from unittest.mock import patch
        replay_component = hook["components"]("R7-Paper-Wirtschaftsreplay.py")
        compare_impl = replay_component["observations"]
        compare_calls = []
        first_case_inputs = []
        def count_compare(*args, **kwargs):
            compare_calls.append(1)
            result = compare_impl(*args, **kwargs)
            if args[-1] == timedelta(minutes=30):
                first_case_inputs[:] = [(args, kwargs, result)]
            return result
        with patch.dict(replay_component,{"observations":count_compare}):
            hook["evaluate_aftercare"].__globals__["_AFTERCARE_RESULT_CACHE"] = None
            first=hook["evaluate_aftercare"](*report_args,latest_only=True)
            first_bytes=first.read_bytes()
            assert len(compare_calls)==6, compare_calls
            second=hook["evaluate_aftercare"](*report_args,latest_only=True)
            assert second.read_bytes()==first_bytes and len(compare_calls)==6, compare_calls
        print("ECONOMICS_UNCHANGED_GENERATION_COMPARISONS_6_TO_0_PASS")
        # An unrelated candidate changes the report generation but must not
        # replay an already verified actual fill. A changed quote must replay.
        args, kwargs, old_cases = first_case_inputs[0]
        changed = list(args)
        changed[2] = {**args[2], "unrelated-fixture": []}
        previous = old_cases["cases"]
        replay_calls = []
        replay_impl = compare_impl.__globals__["replay"]
        def count_replay(*a, **k):
            replay_calls.append(1)
            return replay_impl(*a, **k)
        with patch.dict(compare_impl.__globals__, {"replay":count_replay}):
            reused = compare_impl(*changed, **{**kwargs, "previous_cases":previous})
            assert reused == old_cases and not replay_calls, replay_calls
            changed[5] = {cid:[dict(row) for row in rows] for cid,rows in args[5].items()}
            first_quote = changed[5][previous[0]["case_id"]][0]
            first_quote["ask"] *= 1.00001
            compare_impl(*changed, **{**kwargs, "previous_cases":previous})
            assert replay_calls, "changed original quote reused stale replay"
        print("ECONOMICS_UNRELATED_CASE_REPLAY_ZERO_CHANGED_CASE_REPLAY_PASS")


        # Use the exact archive/quote fixture bytes and an acknowledged terminal
        # receipt. Failed archive publication must leave original quotes intact.
        adapter = runpy.run_path(str(HERE/"R7-Paper-Beobachtung.py"))
        capture_dir = root/"retirement"
        capture_dir.mkdir()
        augmented = root/"retire.zip"
        quote = next(observed.glob("*.json")).read_bytes()
        quote_name = hashlib.sha256(quote).hexdigest()+".quote"
        quote_path = capture_dir/quote_name
        quote_path.write_bytes(quote)
        cid = json.loads(quote)["candidate_id"]
        records = [(path.stem,json.loads(path.read_bytes())) for path in scenario.journal.glob("*.json")]
        fill_row = next(row for _,row in records if row["phase"] == "PAPER_FILL")
        terminal = {**fill_row,"phase":"PAPER_EXIT","result":"CLOSED",
                    "event_key":"TERMINAL","known_at_utc":(start+timedelta(minutes=30)).isoformat()}
        terminal_id = hashlib.sha256("|".join(terminal[k] for k in ("series_id","candidate_id","phase","event_key")).encode()).hexdigest()
        fill_cost = fill_row["data"]["paper_entry_qty"]*fill_row["data"]["paper_entry_ask_eur"]+fill_row["data"]["paper_entry_fee_eur"]
        terminal["data"] = {"position_net_pnl_eur":2.0}
        records.append((terminal_id,terminal))
        quote_rows = [json.loads(path.read_bytes()) for path in observed.glob("*.json")]
        quote_rows.sort(key=lambda row:row["at_utc"])
        actual = hook["actual_case_economics"](native,adapter,records,{eid for eid,_ in records},quote_rows)
        assert actual["status"] == "ACKED_CLOSED" and actual["realized_net_eur"] == 2.0
        assert abs(actual["capital_eur_minutes"] - fill_cost*30) < 1e-8
        assert actual["observed_peak_giveback_lower_bound_eur"] > 0
        assert all(value is None for value in actual["post_exit_quotes"].values())
        assert hook["actual_case_economics"](native,adapter,records,set(),quote_rows)["status"] == "PENDING_TRADE_ACK"
        with zipfile.ZipFile(augmented,"w") as z:
            z.writestr("manifest.json",json.dumps(manifest))
            z.writestr("ack.json",ack_bytes)
            for eid,row in records:
                z.writestr("journal/"+eid+".json",adapter["encode"](row))
            z.writestr("quotes/"+quote_name,quote)
        retention = {"minimum_hours":72,"maximum_case_reports":2}
        args = (adapter,augmented,{cid:records},{terminal_id},doc["observations"],root,
                capture_dir,series,retention,start+timedelta(days=8))
        namespace = hook["retain_completed_quotes"].__globals__
        original_publish = namespace["publish_report"]
        def fail_publish(path,raw):
            raise OSError("simulated unavailable Mistral")
        namespace["publish_report"] = fail_publish
        try:
            hook["retain_completed_quotes"](*args)
        except OSError:
            pass
        else:
            raise AssertionError("Unavailable archive accepted")
        finally:
            namespace["publish_report"] = original_publish
        assert quote_path.read_bytes() == quote
        replay_args = (native, trial, archive, capture_dir, capture_dir, root, 30)
        before_retirement = json.loads(hook["evaluate_aftercare"](*replay_args).read_bytes())
        hook["retain_completed_quotes"](*args)
        assert not quote_path.exists()
        case_report = json.loads(next(root.glob("R7-Wirkungsfall-*.json")).read_bytes())
        original_path = root/("R7-Originalfall-"+case_report["original_archive_sha256"]+".zip")
        assert hashlib.sha256(original_path.read_bytes()).hexdigest() == case_report["original_archive_sha256"]
        with zipfile.ZipFile(original_path) as archived:
            assert archived.read("quotes/"+quote_name) == quote
            assert archived.read("ack.json") == ack_bytes
            assert json.loads(archived.read("journal/"+terminal_id+".json")) == terminal
        after_retirement = json.loads(hook["evaluate_aftercare"](*replay_args).read_bytes())
        assert after_retirement == before_retirement
        saved = original_path.read_bytes()
        original_path.write_bytes(saved[:-1] + bytes([saved[-1] ^ 1]))
        try:
            hook["evaluate_aftercare"](*replay_args)
        except ValueError as exc:
            assert str(exc) == "Retained archive digest mismatch"
        else:
            raise AssertionError("Replay accepted corrupted original archive")
        finally:
            original_path.write_bytes(saved)
        quote_path.write_bytes(quote)
        capped = (*args[:-2],{"minimum_hours":72,"maximum_case_reports":1},args[-1])
        try:
            hook["retain_completed_quotes"](*capped)
        except OSError:
            pass
        else:
            raise AssertionError("Archive capacity failure not reported")
        assert quote_path.read_bytes() == quote

        # A candidate with no fill still has witnessed original candle evidence.
        unfilled = {**fill_row,"candidate_id":"not-filled","phase":"SCANNER_CAPTURE","result":"SEEN","event_key":"FIRST"}
        unfilled_id = hashlib.sha256("|".join(unfilled[k] for k in ("series_id","candidate_id","phase","event_key")).encode()).hexdigest()
        unfilled_archive = root/"unfilled.zip"
        with zipfile.ZipFile(unfilled_archive,"w") as z:
            z.writestr("manifest.json",json.dumps(manifest))
            z.writestr("ack.json",ack_bytes)
            z.writestr("journal/"+unfilled_id+".json",adapter["encode"](unfilled))
        unfilled_report = json.loads(hook["evaluate_aftercare"](native,trial,unfilled_archive,observed,scenario.snapshots,root,30,latest_only=True).read_bytes())
        windows = unfilled_report["candidate_price_windows"]["not-filled"]["windows"]
        assert windows["30"]["status"] == "COMPLETE" and windows["30"]["close_to_close_pct"] == 0
        assert windows["60"]["status"] == "INCOMPLETE" and windows["60"]["close_to_close_pct"] is None
        assert unfilled_report["actual_case_economics"] == {}

        # Two valid hash-bound originals for the same closed minute disagree.
        # Keep both originals, exclude that minute permanently (even if a third
        # copy agrees), and still publish actual economics and unrelated cases.
        disputed_start = start + timedelta(minutes=10)
        snapshots = scenario.snapshots
        original_path = next(p for p in snapshots.glob("*.json") if any(
            row["start_at_utc"] == disputed_start.isoformat()
            for row in json.loads(p.read_bytes()).get("closed_bars", [])))
        original_bytes = original_path.read_bytes()
        conflicting = json.loads(original_bytes)
        next(row for row in conflicting["closed_bars"]
             if row["start_at_utc"] == disputed_start.isoformat())["close"] = 100.1
        conflict_bytes = adapter["encode"](conflicting)
        conflict_path = snapshots/(hashlib.sha256(conflict_bytes).hexdigest()+".json")
        conflict_path.write_bytes(conflict_bytes)
        duplicate = json.loads(original_bytes)
        duplicate["captured_at_utc"] = (start+timedelta(minutes=15, seconds=1)).isoformat()
        duplicate_bytes = adapter["encode"](duplicate)
        duplicate_path = snapshots/(hashlib.sha256(duplicate_bytes).hexdigest()+".json")
        duplicate_path.write_bytes(duplicate_bytes)
        conflict_report = json.loads(hook["evaluate_aftercare"](*report_args,latest_only=True).read_bytes())
        assert conflict_report["conflicting_original_candles"] == {"CCC/EUR":[disputed_start.isoformat()]}
        assert conflict_report["economic_report"]["complete_cases"] == 0
        assert conflict_report["observations"]["cases"][0]["exclusion"] == "CONFLICTING_ORIGINAL_CANDLES"
        assert conflict_report["actual_case_economics"][case["case_id"]]["status"] == "ACKED_OPEN"
        unfilled_conflict = json.loads(hook["evaluate_aftercare"](
            native,trial,unfilled_archive,observed,snapshots,root,30,latest_only=True).read_bytes())
        window = unfilled_conflict["candidate_price_windows"]["not-filled"]["windows"]["30"]
        assert window["status"] == "INCOMPLETE" and window["conflicting_minutes"] == 1
        assert window["original_minutes"] == 29 and window["close_to_close_pct"] is None
        probe = root/"conflict-probe.zip"
        adapter["augment"](archive,snapshots,probe)
        try:
            compare["read_evidence"](probe,trial)
        except ValueError as exc:
            assert str(exc) == "Conflicting original candles"
        else:
            raise AssertionError("Strict original reader accepted conflict")
        assert original_path.read_bytes() == original_bytes
        assert conflict_path.read_bytes() == conflict_bytes
        assert duplicate_path.read_bytes() == duplicate_bytes
        conflict_path.unlink()
        duplicate_path.unlink()

        gap = next(path for path in observed.glob("*.json")
                   if json.loads(path.read_bytes())["at_utc"] == (start+timedelta(minutes=4)).isoformat())
        gap.unlink()
        incomplete = json.loads(hook["evaluate_aftercare"](*report_args).read_bytes())
        assert incomplete["economic_report"]["complete_cases"] == 0
        assert incomplete["observations"]["cases"][0]["exclusion"] == "QUOTE_COVERAGE_GAP_OVER_60_SECONDS"
        quality = incomplete["observations"]["cases"][0]["quote_quality"]
        assert quality["counts"]["over_60_to_65s"] == 0
        assert quality["counts"]["over_65_to_120s"] == 1
        assert quality["gaps"][0]["decision_coverage"] == "UNVERIFIED_NO_SWEEP_TIMELINE"

        # Quality diagnostics never convert an unverified missing decision into
        # continuous coverage, nor relax production quote freshness.
        replay_api = runpy.run_path(str(HERE/"R7-Paper-Wirtschaftsreplay.py"))
        def qr(seconds, observed_age=1):
            at = start + timedelta(seconds=seconds)
            return {"at_utc":at.isoformat(),
                    "observed_at_utc":(at-timedelta(seconds=observed_age)).isoformat(),
                    "bid":100.0,"ask":100.1,"pair":"CCC/EUR"}
        tape = [qr(20), qr(82), qr(212)]
        transitions = [("receipt",{"phase":"PAPER_STOP_UPDATE",
                                   "known_at_utc":(start+timedelta(seconds=150)).isoformat()})]
        diagnosis = replay_api["quote_quality"](native,tape,start,timedelta(minutes=4),
                                                  "CCC/EUR",transitions)
        assert diagnosis["counts"]["over_60_to_65s"] == 1
        assert diagnosis["counts"]["over_120s"] == 1
        assert diagnosis["gaps"][1]["decision_coverage"] == "MISSING_RECORDED_TRADE_QUOTE"
        assert diagnosis["writer_interruption"] == "UNPROVEN_WITHOUT_HOST_PROGRESS"
        assert replay_api["check_quotes"](native,tape,start,timedelta(minutes=4),"CCC/EUR")[1] == "QUOTE_COVERAGE_GAP_OVER_60_SECONDS"
        stale = replay_api["quote_quality"](native,[qr(20,61)],start,
                                              timedelta(minutes=4),"CCC/EUR")
        assert stale["invalid_quotes"] == ["ValueError"]
        shadow_state = {"qty":50.0,"cost":50.3,"initial_stop":0.98,"stop":0.98,
                        "last_transition_at":start,"protection_sequence":0}
        early_at = start + timedelta(minutes=5)
        assert replay_api["early_cost_floor"](native,shadow_state,{"bid":1.04},early_at,0.25)
        assert abs(shadow_state["stop"] - 50.3/(50*(1-native.SLIPPAGE)*(1-native.FEE))) < 1e-10
        assert shadow_state["stop"] > 0.98 and shadow_state["stop"] < 1.04
        assert not replay_api["early_cost_floor"](native,shadow_state,{"bid":1.10},early_at+timedelta(seconds=1),0.25)

        # A Bid-only structure break can be caused by spread alone; the
        # Mid comparison is a non-trading diagnostic and never weakens stops.
        basis = replay_api["structure_bid_mid_diagnostic"]({"bid":99.9,"ask":100.1},[100])
        assert basis == {"bid_below_trade_low":True,"mid_below_trade_low":False,
                         "bid_only_possible_spread_exit":True}
        basis2 = replay_api["structure_bid_mid_diagnostic"]({"bid":99.7,"ask":99.9},[100])
        assert basis2["mid_below_trade_low"] is True
        assert basis2["bid_only_possible_spread_exit"] is False

        # A synthetic contract tests the exact native field schema only.
        contract = dict(kind="V3_POSITION_EXECUTION_CONTRACT_V1",series_id=series,
                        strategy_fingerprint_sha256="a"*64,
                        initial_budget_eur=500,effective_from_utc=start.isoformat(),
                        existing_positions_policy="ORIGINAL_STOP_ONLY",stage2_policy=None)
        for profile in ("P1","P2"):
            checked = hook["parameter_check"](native,trial,{**contract,"exit_policy":trial["exit_policies"][profile]},
                                               series,"a"*64,profile)
            assert checked["policy_sha256"] == compare["fingerprint"](trial["exit_policies"][profile])
        try:
            hook["parameter_check"](native,trial,{**contract,"exit_policy":trial["exit_policies"]["P1"]},
                                    series,"a"*64,"P2")
        except ValueError:
            pass
        else:
            raise AssertionError("Mismatched profile accepted")
        retention_archive = root / "retention-archive"
        retention_archive.mkdir()
        retention_window = hook["retention_window_for_inventory"](
            source[0], source[2], native)
        assert retention_window["retention_days"] == 365, retention_window
        assert retention_window["journal_files"] == len(list(source[0].glob("*.json")))
        assert retention_window["capture_files"] == sum(1 for p in source[2].iterdir() if p.suffix in (".json",".quote"))
        prior_journal_limit = native.MAX_JOURNAL_FILES
        try:
            native.MAX_JOURNAL_FILES = max(1, retention_window["journal_files"])
            pressured = hook["retention_window_for_inventory"](
                source[0], source[2], native)
            assert pressured["retention_days"] == 90, pressured
        finally:
            native.MAX_JOURNAL_FILES = prior_journal_limit
        # Pressure regression: use a tiny capacity threshold, a real closed
        # and a real open position, young final evidence and a pending ACK.
        # The production pressure checkpoint must never rely on a successful
        # active inventory fold or a quiet writer.
        from unittest.mock import patch
        from contextlib import contextmanager
        from paper_evaluator.v3_paper_minipc_selective_tick_v1 import _one_canary_owner
        native.configure_original_inventory_archive(None)
        pressure_case = helpers["Scenario"](root/"pressure-case", native, capture)
        pressure_case.add_fill("pressure-closed", "PRSA")
        pressure_case.add_fill("pressure-open", "PRSB")
        pressure_case.ack_all()
        pressure_case.now = start+timedelta(minutes=5)
        pressure_case.quotes = {"PRSAEUR":(90,0), "PRSBEUR":(100,0)}
        pressure_case.sweep()
        def pressure_receipt(cid, pair, phase, result, event_key, at, data):
            native.store_receipt_explicitly(pressure_case.journal, native.make_receipt(
                series_id=series, revision=native.REVISION, candidate_id=cid,
                pair=pair, event_time_utc=start.isoformat(), known_at_utc=at.isoformat(),
                phase=phase, result=result, event_key=event_key, data=data))
        for hrs in (6,24,72):
            pressure_receipt("pressure-closed", "PRSA/EUR", f"FOLLOWUP_{hrs}H",
                "CENSORED", f"NOBUY{hrs}H", start+timedelta(hours=hrs),
                {"censor_reason":"TEST_FIXTURE"})
        pressure_case.ack_all()
        pressure_receipt("pressure-pending", "PRSC/EUR", "SCANNER_CAPTURE",
                         "SEEN", "FIRST", start, {})
        pressure_archive = root/"pressure-archive"; pressure_archive.mkdir()
        original_fold = native.position_inventory
        with patch.object(native, "MAX_JOURNAL_FILES", 2):
            pressure_before = pressure_case.inventory()
            assert len(list(pressure_case.journal.glob("*.json"))) > native.MAX_JOURNAL_FILES
            assert set(pressure_before["positions"]) == {"pressure-open"}
            assert set(pressure_before["closed"]) == {"pressure-closed"}
            assert len(pressure_before["pending_event_ids"]) == 1
            targets = hook["retention_window_for_inventory"](pressure_case.journal, pressure_case.snapshots, native)
            assert targets["journal_target_files"] == 1
            def blocked_live_fold(path, *args, **kwargs):
                assert path != pressure_case.journal, "pressure recovery must not depend on active fold"
                return original_fold(path, *args, **kwargs)
            @contextmanager
            def unrelated_progress():
                # Simulate another normal candidate's receipt while the
                # verified pressure snapshot is being prepared.
                pressure_receipt("pressure-new", "PRSD/EUR", "SCANNER_CAPTURE",
                                 "SEEN", "FIRST", start+timedelta(days=4), {})
                with _one_canary_owner(pressure_case.journal):
                    yield
            with patch.object(native, "position_inventory", side_effect=blocked_live_fold):
                result = hook["maintain_original_inventory"](native, pressure_case.journal,
                    pressure_case.ack, pressure_case.snapshots, pressure_archive,
                    now=start+timedelta(days=4), retention_days=90,
                    journal_target_files=1, retirement_guard=unrelated_progress)
            assert result["retired_files"] == 5, result
            pressure_after = pressure_case.inventory()
            assert pressure_after["positions"] == pressure_before["positions"]
            assert pressure_after["accounting"] == pressure_before["accounting"]
            assert pressure_after["acked"] == pressure_before["acked"]
            assert pressure_after["conflicts"] == pressure_before["conflicts"] == {}
            assert len(pressure_after["pending_event_ids"]) == 2
            assert all(json.loads(p.read_bytes())["candidate_id"] != "pressure-closed"
                       for p in pressure_case.journal.glob("*.json"))
        native.configure_original_inventory_archive(None)
        print("OVER_CAPACITY_INDEPENDENT_VERIFIED_PRESSURE_RETIREMENT_PASS")
        failed_retention_archive = root / "failed-retention-archive"
        failed_retention_archive.mkdir()
        before_failed_retention = {name:path.read_bytes() for name,path in hook["_original_files"](*source).items()}
        namespace = hook["maintain_original_inventory"].__globals__
        publish = namespace["publish_report"]
        def fail_retention_manifest(path,raw):
            if path.suffix == ".json":
                raise OSError("simulated Mistral publication outage")
            publish(path,raw)
        namespace["publish_report"] = fail_retention_manifest
        try:
            hook["maintain_original_inventory"](native,*source,failed_retention_archive,
                now=start+timedelta(days=1000),retention_days=365)
        except OSError as exc:
            assert str(exc) == "simulated Mistral publication outage"
        else:
            raise AssertionError("Retirement proceeded without a published manifest")
        finally:
            namespace["publish_report"] = publish
        assert before_failed_retention == {name:path.read_bytes() for name,path in hook["_original_files"](*source).items()}
        # Both existing native archive warmups must use the exact same
        # background checkpoint; abort at either before any local retirement.
        hook["archive_original_inventory"](*source, failed_retention_archive)
        original_prepare = native.prepare_original_inventory_archive
        original_fold = native.position_inventory
        checkpoint = lambda: None
        original_checkpoint = namespace["_background_checkpoint"]
        try:
            namespace["_background_checkpoint"] = checkpoint
            for fail_at in (1, 2):
                warm_calls = []
                def interrupt_warm(directory, **kwargs):
                    assert kwargs["checkpoint"] is checkpoint
                    warm_calls.append(directory)
                    if len(warm_calls) == fail_at:
                        raise MemoryError("simulated background resource pressure")
                    return original_prepare(directory, **kwargs)
                def checked_fold(*args, **kwargs):
                    assert kwargs["checkpoint"] is checkpoint
                    return original_fold(*args, **kwargs)
                native.prepare_original_inventory_archive = interrupt_warm
                native.position_inventory = checked_fold
                try:
                    hook["maintain_original_inventory"](native, *source, failed_retention_archive,
                        now=start+timedelta(days=1000), retention_days=365)
                except MemoryError:
                    pass
                else:
                    raise AssertionError("Retirement continued after resource deferral")
                assert len(warm_calls) == fail_at
                assert before_failed_retention == {name:path.read_bytes() for name,path in hook["_original_files"](*source).items()}
        finally:
            namespace["_background_checkpoint"] = original_checkpoint
            native.prepare_original_inventory_archive = original_prepare
            native.position_inventory = original_fold
            native.configure_original_inventory_archive(None)
        latest_local_replay = hook["evaluate_native_aftercare"](
            native, trial, manifest["runtime"], source[0], source[1], observed,
            source[2], root, 30)
        latest_local_value = json.loads(latest_local_replay.read_bytes())
        baseline_grouped, baseline_bars, baseline_acks, baseline_conflicts, baseline_tape = replay_probe_values[-1]
        before_retirement = {name: path.read_bytes() for name, path in hook["_original_files"](*source).items()}
        restore_impl = hook["restore_original_inventory"]
        from contextlib import contextmanager
        from paper_evaluator.v3_paper_minipc_selective_tick_v1 import _one_canary_owner
        @contextmanager
        def busy_writer():
            raise ValueError("ANOTHER_CANARY_OWNER_RUNNING_FAIL_CLOSED")
            yield
        deferred = hook["maintain_original_inventory"](
            native, *source, retention_archive, now=start+timedelta(days=1000),
            retention_days=365, retirement_guard=busy_writer)
        assert deferred["status"] == "VERIFIED_CHECKPOINT_RETIREMENT_DEFERRED"
        assert before_retirement == {name:path.read_bytes() for name,path in hook["_original_files"](*source).items()}
        # Power loss after the first actual closed fill unlink, before ACK
        # compaction; no productive runtime is touched, only this fixture.
        from paper_evaluator.v3_paper_cloud_receipt_sync_v1 import batch
        native.configure_original_inventory_archive(None)
        crash = helpers["Scenario"](root/"retirement-crash",native,capture)
        crash.add_fill("closed-recovery","CRAA")
        crash.add_fill("open-survivor","OPNN")
        crash.ack_all()
        crash.now=start+timedelta(minutes=5)
        crash.quotes={"CRAAEUR":(90,0),"OPNNEUR":(100,0)}
        crash.sweep()
        for hrs in (6,24,72):
            receipt=native.make_receipt(series_id=series,revision=native.REVISION,
                candidate_id="closed-recovery",pair="CRAA/EUR",event_time_utc=start.isoformat(),
                known_at_utc=(start+timedelta(hours=hrs,minutes=60)).isoformat(),
                phase=f"FOLLOWUP_{hrs}H",result="CENSORED",
                data={"censor_reason":"CENSORED_NO_CONTIGUOUS_CLOSED_KRAKEN_1M_PATH"})
            native.store_receipt_explicitly(crash.journal,receipt)
        crash.ack_all()
        crash_source=(crash.journal,crash.ack,crash.snapshots)
        (crash.journal/".v3-existing-owner-cycle.lock").write_bytes(b"\0")
        crash_archive=root/"crash-archive"
        crash_archive.mkdir()
        crash_baseline=crash.inventory()
        assert "closed-recovery" in crash_baseline["closed"],crash_baseline
        assert "closed-recovery" not in crash_baseline["research_pending"],crash_baseline
        assert "open-survivor" in crash_baseline["positions"],crash_baseline
        assert not crash_baseline["conflicts"],crash_baseline
        crash_ack=crash.ack.read_bytes()
        real_unlink=Path.unlink
        interrupted=[]
        def interrupted_unlink(path,*args,**kwargs):
            if path.parent==crash.journal and path.suffix==".json" and not interrupted:
                row=json.loads(path.read_bytes())
                assert row["phase"]=="PAPER_FILL" and row["candidate_id"]=="closed-recovery",row
                real_unlink(path,*args,**kwargs)
                interrupted.append(row["candidate_id"])
                raise OSError("simulated power loss after verified fill retirement")
            return real_unlink(path,*args,**kwargs)
        try:
            with patch.object(Path,"unlink",new=interrupted_unlink):
                hook["maintain_original_inventory"](native,*crash_source,crash_archive,
                    now=start+timedelta(days=1000),retention_days=365,retirement_guard=lambda:_one_canary_owner(crash.journal))
        except OSError as exc:
            assert "simulated power loss" in str(exc), exc
        else:
            raise AssertionError("no fill retirement interruption exercised")
        assert interrupted and crash.ack.read_bytes()==crash_ack
        native.configure_original_inventory_archive(None)
        local_after_loss=crash.inventory()
        assert interrupted[0] not in local_after_loss["positions"]
        assert "open-survivor" in local_after_loss["positions"]
        assert not batch(crash.journal,series,set(json.loads(crash_ack)["acked"]))
        hook["_RESTORE_VERIFIED_MANIFESTS"].clear()
        native.configure_original_inventory_archive(crash_archive)
        assert crash.inventory()==crash_baseline
        recovered=hook["maintain_original_inventory"](native,*crash_source,crash_archive,
            now=start+timedelta(days=1001),retention_days=365,retirement_guard=lambda:_one_canary_owner(crash.journal))
        assert recovered["status"]=="VERIFIED_ORIGINALS_RETIRED",recovered
        assert crash.inventory()==crash_baseline
        hook["_RESTORE_VERIFIED_MANIFESTS"].clear()
        cold=hook["maintain_original_inventory"](native,*crash_source,crash_archive,
            now=start+timedelta(days=1002),retention_days=365,retirement_guard=lambda:_one_canary_owner(crash.journal))
        assert cold["status"]=="VERIFIED_ORIGINALS_RETIRED",cold
        assert crash.inventory()==crash_baseline
        assert not batch(crash.journal,series,set(json.loads(crash.ack.read_bytes())["acked"]))
        crash_restored=root/"crash-restored"
        restore_impl(crash_archive,crash_restored)
        assert set(json.loads(crash_ack)["acked"]) <= set(json.loads((crash_restored/"ack.json").read_bytes())["acked"])
        print("RETIREMENT_INTERRUPTION_AND_COLD_ACK_RESTORE_PASS")
        native.configure_original_inventory_archive(retention_archive)
        retired = hook["maintain_original_inventory"](
            native, *source, retention_archive,
            now=start+timedelta(days=1000), retention_days=365,
            retirement_guard=lambda:_one_canary_owner(source[0]))
        assert retired["status"] == "VERIFIED_ORIGINALS_RETIRED"
        assert all((str(retention_archive.resolve()), p.name) in hook["_RESTORE_VERIFIED_MANIFESTS"]
                   for p in retention_archive.glob("R7-Originalbestand-*.json"))
        retained_originals = dict(hook["verified_original_inventory"](retention_archive / Path(retired["manifest"]).name))
        assert sum(name.startswith("capture_dir/") for name in retained_originals) == sum(
            name.startswith("capture_dir/") for name in before_retirement)
        after_retirement = hook["_original_files"](*source)
        assert len(after_retirement) < len(before_retirement)
        native.configure_original_inventory_archive(retention_archive)
        assert native.position_inventory(source[0], series, source[1]) == baseline
        native.configure_original_inventory_archive(None)
        probe_count = len(replay_probe_values)
        retained_replay = hook["evaluate_native_aftercare"](
            native, trial, manifest["runtime"], source[0], source[1], observed,
            source[2], root, 30, original_inventory=retention_archive)
        assert len(replay_probe_values) == probe_count + 1
        assert replay_probe_values[-1] == (baseline_grouped,baseline_bars,baseline_acks,baseline_conflicts,baseline_tape), {
            "grouped":replay_probe_values[-1][0] == baseline_grouped,
            "bars":replay_probe_values[-1][1] == baseline_bars,
            "acks":replay_probe_values[-1][2] == baseline_acks,
            "conflicts":replay_probe_values[-1][3] == baseline_conflicts,
            "tape":replay_probe_values[-1][4] == baseline_tape}
        retained_value, original_value = json.loads(retained_replay.read_bytes()), latest_local_value
        assert retained_value["journal_evidence_sha256"] == original_value["journal_evidence_sha256"]
        assert retained_value["economic_report"] == original_value["economic_report"]
        # Cold restore following successful ACK compaction: archived superset
        # of originals/ACKs is valid, neither duplicate relay nor lost position.
        hook["_RESTORE_VERIFIED_MANIFESTS"].clear()
        cold=hook["maintain_original_inventory"](native,*source,retention_archive,
            now=start+timedelta(days=1001),retention_days=365,retirement_guard=lambda:_one_canary_owner(source[0]))
        assert cold["status"]=="VERIFIED_ORIGINALS_RETIRED",cold
        assert native.position_inventory(source[0],series,source[1])==baseline
        assert not batch(source[0],series,set(json.loads(source[1].read_bytes())["acked"]))
        first_manifest_count = len(list(retention_archive.glob("R7-Originalbestand-*.json")))
        restore_calls = []
        def count_restore(target, destination):
            restore_calls.append("directory" if Path(target).is_dir() else Path(target).name)
            return restore_impl(target, destination)
        hook["restore_original_inventory"] = count_restore
        second_retention = hook["maintain_original_inventory"](
            native, *source, retention_archive,
            now=start+timedelta(days=1001), retention_days=365)
        assert second_retention["status"] == "VERIFIED_ORIGINALS_RETIRED"
        assert "directory" not in restore_calls and all(x.endswith(".json") for x in restore_calls), restore_calls
        second_restore_count = len(restore_calls)
        second_manifest_count = len(list(retention_archive.glob("R7-Originalbestand-*.json")))
        assert second_manifest_count <= first_manifest_count + 1
        hook["maintain_original_inventory"](
            native, *source, retention_archive,
            now=start+timedelta(days=1002), retention_days=365)
        assert len(restore_calls) == second_restore_count, restore_calls
        assert len(list(retention_archive.glob("R7-Originalbestand-*.json"))) == second_manifest_count
        full_restore = root/"full-retention-restore"
        restore_impl(retention_archive,full_restore)
        hook["restore_original_inventory"] = restore_impl
        native.configure_original_inventory_archive(retention_archive)
        assert native.position_inventory(full_restore/"journal",series,full_restore/"ack.json") == baseline
        native.configure_original_inventory_archive(None)
        print(json.dumps({"native_git_blob":trial["native_position_module_git_blob"],
                          "complete_synthetic_cases":doc["economic_report"]["complete_cases"],
                          "native_observations_to_replay":"PASS",
                          "aftercare_idempotent":"PASS","native_aftercare_without_manual_export":"PASS","gap_excluded":"PASS","native_parameter_contract":"PASS",
                          "profile_mismatch_rejected":"PASS","automatic_six_horizons":"PASS","archive_before_retirement":"PASS","active_retention_inventory_equivalence":"PASS","archive_backed_economic_replay":"PASS","incremental_archive_and_repeated_retention":"PASS","actual_economics_ack_and_capital":"PASS","unfilled_candidate_original_windows":"PASS"},indent=2))


if __name__ == "__main__":
    main()
