"""Observe one existing run. Never submit, retry or change its idempotency key."""

import time


class ObservationTimeout(TimeoutError):
    pass


def wait_existing(client, run_id, *, timeout=14400, max_attempts=1, interval=5, observe=None):
    """A client deadline does not mean job failure; the caller preserves run_id.

    The acceptance test explicitly cancels unexpected engine retries. Production
    scheduling/recovery policy remains exclusively in PIF.
    """
    if not 1 <= timeout <= 86400 or not 1 <= max_attempts <= 100:
        raise ValueError("Invalid observation budget")
    deadline = time.monotonic() + timeout
    last = None
    while True:
        status = client.status(run_id)
        signature = status["state"], status.get("attempt", 0)
        if observe and signature != last:
            observe({"run_id": run_id, "state": signature[0], "attempt": signature[1]})
        last = signature
        if status["state"] in {"succeeded", "partially_succeeded", "failed", "cancelled", "expired"}:
            return status
        if status.get("attempt", 0) > max_attempts:
            client.cancel(run_id)
            raise RuntimeError("Unexpected retry cancelled; preserve the existing run evidence")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ObservationTimeout("Observer expired; inspect/resume this run_id, never resubmit it")
        time.sleep(min(interval, remaining))
