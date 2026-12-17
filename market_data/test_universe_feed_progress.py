"""Offline regression of the original public Universe reconnect loop."""
import asyncio
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch


class UniverseProgressTests(unittest.TestCase):
    def run_feed(self, sequences, seconds=100):
        path = Path(__file__).resolve().parents[1] / "tools/minipc-kraken-universe-feed.py"
        spec = importlib.util.spec_from_file_location("universe_feed_fixture", path)
        feed = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(feed)
        clock = [1000.0]
        start = datetime(2026, 12, 17, tzinfo=timezone.utc)
        feed.time = types.SimpleNamespace(monotonic=lambda: clock[0])
        feed.utc_now = lambda: (start + timedelta(seconds=clock[0]-1000.0)).isoformat().replace("+00:00", "Z")
        feed.fetch_online_eur_universe = lambda: [{"symbol": "BTC/EUR"}]
        snapshot_times, connections = [], []
        atomic = feed.atomic_json

        def record(path, payload):
            if path.name == "kraken-eur-ticker-latest.json":
                snapshot_times.append(clock[0]-1000.0)
            atomic(path, payload)

        feed.atomic_json = record

        class Socket:
            async def __aenter__(self):
                self.sequence = iter(sequences[len(connections)])
                connections.append(self)
                return self

            async def __aexit__(self, *exc):
                return False

            async def send(self, payload):
                pass

            async def recv(self):
                delay, payload = next(self.sequence)
                clock[0] += delay
                return json.dumps(payload)

        async def thread(func):
            return func()

        async def sleep(seconds):
            clock[0] += seconds

        async def receive(coro, timeout):
            return await coro

        feed.asyncio = types.SimpleNamespace(to_thread=thread, wait_for=receive,
                                              sleep=sleep, TimeoutError=asyncio.TimeoutError,
                                              CancelledError=asyncio.CancelledError)
        client = types.ModuleType("websockets.asyncio.client")
        client.connect = lambda *a, **k: Socket()
        modules = {"websockets": types.ModuleType("websockets"),
                   "websockets.asyncio": types.ModuleType("websockets.asyncio"),
                   "websockets.asyncio.client": client}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sys.modules, modules):
            coroutine = feed.run_feed(Path(tmp), seconds, 900)
            # All I/O awaits are in-memory fixtures and complete synchronously.
            # Drive the coroutine without opening a real Windows event-loop socket.
            with self.assertRaises(StopIteration) as done:
                coroutine.send(None)
            result = done.exception.value
            hb = json.loads((Path(tmp) / "State/kraken-eur-universe-heartbeat.json").read_text())
            log = (Path(tmp) / "Logs/kraken-eur-universe.log").read_text()
        return result, hb, log, snapshot_times

    @staticmethod
    def tick(symbol="BTC/EUR"):
        return {"channel": "ticker", "type": "update", "data": [{"symbol": symbol, "bid": 1, "ask": 1.01, "last": 1}]}

    def test_control_frames_and_wrong_pair_cannot_keep_stalled_connection_alive(self):
        control = {"channel": "heartbeat"}
        result, hb, log, snapshots = self.run_feed([
            [(1, self.tick()), (0.5, self.tick()), (15, control), (15, self.tick("ETH/EUR")), (15, control)],
            [(10, self.tick())] * 6,
        ])
        self.assertEqual(result, 0)
        self.assertEqual(hb["connections_started"], 2)
        self.assertIn("no accepted ticker progress", log)
        self.assertEqual(hb["status"], "HEALTHY")
        self.assertEqual(snapshots[0], 1)
        self.assertGreaterEqual(snapshots[1], 61)  # stale snapshot not republished on recovery

    def test_accepted_ticker_progress_resets_timer(self):
        control = {"channel": "heartbeat"}
        result, hb, log, _ = self.run_feed([[(1, self.tick()), (20, control), (20, self.tick()),
                                             (20, control), (20, self.tick()), (20, control)]])
        self.assertEqual(result, 0)
        self.assertEqual(hb["connections_started"], 1)
        self.assertNotIn("reconnect TimeoutError", log)


if __name__ == "__main__":
    unittest.main()
