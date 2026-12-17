"""Runtime safety gates and bounded local file-access retry for market data.

The market data collector is read-only. This explicit false constant records
that no live evaluation adapter is wired or permitted by this repository.
Changing it is not sufficient to enable trading: no order API exists here.
"""

import json
import sys
import time
import uuid

# Same bounded policy as the existing WS-shadow reader/writer.
WINDOWS_ACCESS_RETRY_DELAYS = (0.04, 0.08, 0.14, 0.24)


def retry_windows_file_access(operation):
    """Retry sharing/access contention, never JSON corruption or disk-full."""
    for delay in (*WINDOWS_ACCESS_RETRY_DELAYS, None):
        try:
            return operation()
        except OSError as exc:
            if not isinstance(exc, PermissionError) and getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            if delay is None:
                raise
            time.sleep(delay)


def atomic_json(path, payload):
    """Keep the original visible until a complete replacement succeeds."""
    retry_windows_file_access(lambda: path.parent.mkdir(parents=True, exist_ok=True))
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        serialized = json.dumps(payload, indent=2, sort_keys=True) + "\n"
        retry_windows_file_access(lambda: tmp.write_text(serialized, "utf-8"))
        retry_windows_file_access(lambda: tmp.replace(path))
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def record_local_io_error(stats, exc):
    """Expose publication failures without confusing them with source failures."""
    stats["local_io_errors"] = stats.get("local_io_errors", 0) + 1
    stats["last_local_io_error"] = f"{type(exc).__name__}: {str(exc)[:180]}"
    # First failure and powers of two: bounded diagnostic output during an outage.
    n = stats["local_io_errors"]
    if n & (n - 1) == 0:
        try:
            print("local_io_error " + stats["last_local_io_error"], file=sys.stderr, flush=True)
        except OSError:
            pass


def publish_local_status(path, payload, stats, writer=atomic_json):
    """Fail soft ONLY for replaceable observational data, not durable receipts."""
    try:
        writer(path, payload)
        return True
    except OSError as exc:
        record_local_io_error(stats, exc)
        return False


def append_local_log(path, line, stats):
    """Do not interrupt live network transport for a diagnostic log failure."""
    try:
        # Retry opening, not an already partially written record.
        with retry_windows_file_access(lambda: path.open("a", encoding="utf-8")) as handle:
            handle.write(line + "\n")
    except OSError as exc:
        record_local_io_error(stats, exc)

LIVE_EVALUATION_ENABLED = False
REAL_MONEY_ACTIONS_ENABLED = False


def require_live_evaluation_disabled():
    if LIVE_EVALUATION_ENABLED:
        raise RuntimeError("live evaluation must remain disabled in this release")


def require_real_money_actions_disabled():
    if REAL_MONEY_ACTIONS_ENABLED:
        raise RuntimeError("real-money actions must remain disabled in this release")
