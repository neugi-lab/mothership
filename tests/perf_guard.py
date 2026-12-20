"""Machine-relative budgets for performance smoke tests.

A hard wall-clock bound (``assertLess(elapsed, 5)``) measures
the machine, not the code: the v0.10.6 scan smokes run in
~0.5s on the build VM but 5.7s/6.5s on the Windows reaudit
machine, so they failed there with no product regression.
These guards exist to catch algorithmic blowups (e.g.
reintroducing per-window re-tokenisation), which cost orders
of magnitude, not to grade hardware.

So the budget scales with a fixed CPU calibration loop run
on the same machine: a slower machine gets a proportionally
larger budget, capped so a genuine blowup still fails.
``NEUGI_PERF_BUDGET_SCALE`` overrides the multiplier for CI
runners whose load calibration cannot see.
"""
import os
import time

# Seconds for the calibration loop on the build VM
# (measured 2026-12-20). Only ratios matter, not the value.
_REFERENCE_SECONDS = 0.13
_MIN_SCALE = 1.0
_MAX_SCALE = 6.0
_calibration = None


def _calibrate():
    global _calibration
    if _calibration is None:
        start = time.monotonic()
        total = 0
        for i in range(2_000_000):
            total += i * i
        _calibration = max(time.monotonic() - start, 1e-9)
        assert total > 0  # keep the loop honest
    return _calibration


def budget_scale():
    override = os.environ.get("NEUGI_PERF_BUDGET_SCALE")
    if override:
        try:
            scale = float(override)
        except ValueError:
            scale = 0.0
        if scale > 0:
            return scale
    ratio = _calibrate() / _REFERENCE_SECONDS
    return min(max(ratio, _MIN_SCALE), _MAX_SCALE)


def budget(base_seconds):
    """Wall-clock budget for a smoke test on this machine."""
    return base_seconds * budget_scale()


def assert_fast(testcase, elapsed, base_seconds, label="scan"):
    limit = budget(base_seconds)
    testcase.assertLess(
        elapsed, limit,
        f"{label} took {elapsed:.3f}s, budget {limit:.3f}s "
        f"(base {base_seconds}s x scale {budget_scale():.2f}); "
        "a failure here means an algorithmic regression, "
        "not a slow machine")
