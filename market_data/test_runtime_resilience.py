import asyncio
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from market_data import runtime


def load_tool(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / "tools" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RuntimeResilienceTests(unittest.TestCase):
    def test_repeated_temporary_lock_keeps_original_until_atomic_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "heartbeat.json"
            runtime.atomic_json(p, {"old": True})
            original_replace = Path.replace
            calls = []

            def replace(source, target):
                calls.append(target)
                self.assertEqual(json.loads(p.read_text()), {"old": True})
                if len(calls) <= 3:
                    raise PermissionError("WinError 5")
                return original_replace(source, target)

            with patch.object(Path, "replace", replace), patch.object(runtime.time, "sleep"):
                runtime.atomic_json(p, {"new": True})
            self.assertEqual(len(calls), 4)
            self.assertEqual(json.loads(p.read_text()), {"new": True})

    def test_persistent_denial_is_visible_and_never_replaces_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "heartbeat.json"
            runtime.atomic_json(p, {"old": True})
            stats = {}
            with patch.object(Path, "replace", side_effect=PermissionError("persistent ACL")), patch.object(runtime.time, "sleep"):
                self.assertFalse(runtime.publish_local_status(p, {"new": True}, stats))
                with self.assertRaises(PermissionError):
                    runtime.atomic_json(p, {"new": True})
            self.assertEqual(stats["local_io_errors"], 1)
            self.assertEqual(json.loads(p.read_text()), {"old": True})

    def test_canary_preserves_transport_during_failed_heartbeat(self):
        canary = load_tool("minipc-kraken-canary")
        original = canary.atomic_json
        failures = [True, True]
        def writer(path, payload):
            if failures:
                failures.pop()
                raise PermissionError("WinError 5")
            return original(path, payload)

        async def stream(**callbacks):
            await callbacks["on_connection_start"](1)
            await callbacks["on_wire"]('{"channel":"book","data":[{}]}', 1)
            await callbacks["on_wire"]('{"channel":"trade","data":[{}]}', 1)

        with tempfile.TemporaryDirectory() as tmp, patch.object(canary, "atomic_json", writer), patch.object(canary, "run_kraken_v2_stream", stream):
            coro = canary.run_canary(Path(tmp), 20)
            # Fake transport callbacks complete synchronously, no live socket.
            with self.assertRaises(StopIteration) as done:
                coro.send(None)
            self.assertEqual(done.exception.value, 0)
            hb = json.loads((Path(tmp) / "State/kraken-canary-heartbeat.json").read_text())
            self.assertEqual(hb["gaps"], 0)
            self.assertEqual(hb["connections_started"], 1)
            self.assertEqual(hb["local_io_errors"], 2)

    def test_canary_control_frames_do_not_disguise_market_stall(self):
        canary = load_tool("minipc-kraken-canary")
        clock = [1000.0]
        async def stream(**callbacks):
            await callbacks["on_connection_start"](1)
            clock[0] += 46
            with self.assertRaises(TimeoutError) as stalled:
                await callbacks["on_wire"]('{"channel":"heartbeat"}', 1)
            await callbacks["on_gap"](1, stalled.exception)
            await callbacks["on_connection_start"](2)
            await callbacks["on_wire"]('{"channel":"book","data":[{}]}', 2)
        with tempfile.TemporaryDirectory() as tmp, patch.object(canary.time, "monotonic", lambda: clock[0]), patch.object(canary, "run_kraken_v2_stream", stream):
            with self.assertRaises(StopIteration) as done:
                canary.run_canary(Path(tmp), 60).send(None)
            self.assertEqual(done.exception.value, 0)
            hb = json.loads((Path(tmp) / "State/kraken-canary-heartbeat.json").read_text())
            self.assertEqual(hb["connections_started"], 2)
            self.assertEqual(hb["gaps"], 1)
            self.assertEqual(hb["book_events"], 1)

    def test_optional_drain_requires_exact_committed_fence_and_durable_cohort(self):
        import argparse
        tracker = load_tool("v2r4-ws-shadow-outcome-tracker")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "State"
            state.mkdir()
            marker = {"kind": "V3_EXPERIMENTAL_OLD_INTAKE_FENCE_V1", "phase": "CLOUD_COMMITTED",
                      "predecessor_series_id": "PAPER-V2R4-20261009T110135Z",
                      "proposed_successor_series_id": "PAPER-V3-20261124T140152Z",
                      "successor_task_name": "CryptoMiniPC-V3PaperSingleWriter",
                      "proposed_v3_repo_sha": "a"*40, "proposed_v3_strategy_sha256": "b"*64,
                      "proposed_v3_bundle_sha256": "c"*64, "paper_only": True, "orders_enabled": False,
                      "real_money_actions": False, "persistent_until_explicit_owner_release": True,
                      "task_names": ["CryptoMiniPC-V2R4PaperCandidates", "CryptoMiniPC-V2R4PaperWait"]}
            fence = state / "v3-experimental-paper-old-intake-fence.json"
            runtime.atomic_json(fence, marker)
            args = argparse.Namespace(trading_root=root, state=state/"cohort.json", outcome_dir=state/"outcomes",
                                      event_dir=state/"events", snapshot=state/"snapshot.json",
                                      outcome_ledger=root/"ledger.jsonl", heartbeat=state/"hb.json")
            with self.assertRaises(ValueError):
                tracker.run_once(args)
            runtime.atomic_json(args.state, tracker.load_state(args.state, tracker.utcnow()))
            with patch.object(tracker, "enroll_events") as enroll:
                tracker.run_once(args)
                enroll.assert_not_called()
            self.assertTrue(args.optional_drained)
            self.assertEqual(json.loads(args.heartbeat.read_text())["status"], "DRAINED_OPTIONAL")
            marker["phase"] = "ARMED"
            runtime.atomic_json(fence, marker)
            self.assertIsNone(tracker.committed_optional_drain(root))


if __name__ == "__main__":
    unittest.main()
