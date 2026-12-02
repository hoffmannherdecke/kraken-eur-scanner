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
        report = hook["evaluate_aftercare"](*report_args)
        assert hook["evaluate_aftercare"](*report_args) == report
        direct_args = (native,trial,manifest["runtime"],scenario.journal,scenario.ack,
                       observed,scenario.snapshots,root,30)
        direct = hook["evaluate_native_aftercare"](*direct_args)
        assert direct == report
        doc = json.loads(report.read_bytes())
        assert doc["verified_supplemental_snapshots"] > 0
        assert doc["economic_report"]["complete_cases"] == 1,doc["observations"]
        arms = doc["observations"]["cases"][0]["arms"]
        assert arms["A"]["exit_reason"] == "HORIZON_MARK"
        assert arms["P1"]["partial_count"] == 1
        assert arms["P1"]["remaining_qty"] == 0
        assert arms["P2"]["partial_count"] == 1

        gap = next(path for path in observed.glob("*.json")
                   if json.loads(path.read_bytes())["at_utc"] == (start+timedelta(minutes=4)).isoformat())
        gap.unlink()
        incomplete = json.loads(hook["evaluate_aftercare"](*report_args).read_bytes())
        assert incomplete["economic_report"]["complete_cases"] == 0
        assert incomplete["observations"]["cases"][0]["exclusion"] == "QUOTE_COVERAGE_GAP_OVER_60_SECONDS"

        # A synthetic contract tests the exact native field schema only.
        contract = dict(kind="V3_POSITION_EXECUTION_CONTRACT_V1",series_id=series,
                        strategy_fingerprint_sha256="a"*64,owner_strategy_decision_sha256="b"*64,
                        economic_evidence_sha256="c"*64,budget_source_sha256="d"*64,
                        explicit_owner_strategy_decision="APPROVED_PAPER_EXIT_PARAMETERS_AND_BUDGET",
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
        print(json.dumps({"native_git_blob":trial["native_position_module_git_blob"],
                          "complete_synthetic_cases":doc["economic_report"]["complete_cases"],
                          "native_observations_to_replay":"PASS",
                          "aftercare_idempotent":"PASS","native_aftercare_without_manual_export":"PASS","gap_excluded":"PASS","native_parameter_contract":"PASS",
                          "profile_mismatch_rejected":"PASS"},indent=2))


if __name__ == "__main__":
    main()
