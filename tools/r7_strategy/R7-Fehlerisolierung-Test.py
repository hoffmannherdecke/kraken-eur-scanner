"""Only the newly added observation and aftercare failure boundaries."""
import runpy
import sys
import tempfile
from pathlib import Path

here = Path(__file__).resolve().parent
hook = runpy.run_path(str(here/"R7-Paper-Nachbetrachtung.py"))
helpers = runpy.run_path(str(here/"R7-Paper-Sweep-Wiederanlauf.py"))
sys.dont_write_bytecode = True
sys.path.insert(0,sys.argv[1])
from paper_evaluator import v3_paper_position_protection_v1 as native
from paper_evaluator import v3_paper_minipc_closed_1m_capture_v1 as capture


def fail(*_):
    raise RuntimeError("fixture storage/evaluation failure")


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    scenario = helpers["Scenario"](root/"native",native,capture)
    scenario.add_fill("a","AAA")
    scenario.ack_all()
    kwargs = dict(series_id=helpers["SERIES"],journal=scenario.journal,
                  capture_dir=scenario.snapshots,ack_file=scenario.ack,
                  clock_now=lambda:scenario.now.isoformat(),
                  ticker=lambda _:{"bid":100,"ask":100.2},
                  authorize_candidate=lambda _:{"can_tick":True},
                  capture=fail,capture_budget_seconds=0,initial_budget_eur=500,
                  _capability=native._LOCKED_SWEEP_CAPABILITY)
    report = native.run_position_sweep(**kwargs,quote_observer=fail)
    assert report["position_checks_complete"] and report["quote_observation_failures"] == 1
    kwargs["ticker"] = lambda _:{"bid":90,"ask":90.2}
    report = hook["observed_sweep"](native,root/"missing",**kwargs)
    assert report["quote_observation_status"] == "UNAVAILABLE"
    assert report["new_receipts"] == 1 and not scenario.inventory()["positions"]
    assert hook["optional_aftercare"](fail)["status"] == "UNAVAILABLE"
print("PASS: observer storage error, unavailable observation directory, hard stop, aftercare error")
