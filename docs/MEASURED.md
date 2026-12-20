# Measured, not promised: provenance

The numbers in the README "Measured, not promised" table come
from one recorded self-audit run on 19 December 2026, not from
a benchmark suite shipped in this repository. This page states
exactly what was measured, what was not, and how to run the
analogous check on your own codebase. If a number cannot be
reproduced from this repo, it says so here instead of implying
otherwise.

## The recorded run

- Target: a snapshot of this project's own codebase taken
  before the final release packaging. That snapshot is not in
  this repository, so the exact run cannot be replayed byte
  for byte from a clone.
- Shape: one Savant request carrying the codebase snapshot,
  no chunking and no RAG. The provider reported a prompt of
  1,071,526 tokens for that single request.
- Output: 4 findings. Each finding was checked against the
  source by hand before any fix was approved; the fix then
  went through the normal hash-bound approval flow.
- Verification: the affected test suite went from RED 0/6 to
  GREEN 6/6 after the approved fix. Those 6 tests were the
  suite slice covering the finding, not the whole test suite
  (the shipped suite is larger; run it with
  `python -m unittest discover -s tests`).
- The demo video is that run, time-lapsed. It is a recording,
  not a live guarantee of latency or of identical findings on
  a different codebase.

## What this does not claim

- Not a benchmark score, not a comparison against other
  tools, and not a promise that your codebase fits in one
  request or yields the same findings.
- Prompt size is provider-reported token accounting for that
  snapshot, not a property of the code in this repo.
- Findings were human-checked; "checked against source" does
  not mean every citation was machine-verified.

## Replay the shape offline (no key)

The exact run cannot be replayed, but its shape can.
[examples/self-audit/](../examples/self-audit/) is a fixture
built for that: a 35-line target with 4 planted bugs, 4
human-checked findings, an approved fix, and 6 tests that go
RED 0/6 to GREEN 6/6. It runs deterministically with no API
key and no network:

```sh
python3 examples/self-audit/run_fixture.py
# RED    0/6  (buggy target, as planted)
# AUDIT  findings: 4/4  (deterministic stand-in, no API key)
# GREEN  6/6  (after fix/ledger.py)
# verdict: PASS
```

The fixture's audit step is a deterministic stand-in written
for those planted bugs, not the model that produced the
recorded findings, and the fixture does not reproduce the
1,071,526-token prompt or the original snapshot. It proves
the verdict shape (findings, checked fix, tests as judge) is
replayable; the recorded numbers above remain a report of one
run, exactly as stated.

## Run the analogous check yourself

1. Install MotherShip and connect your own Savant key
   (see [USAGE.md](USAGE.md)). Nothing runs on a shared key.
2. Point it at a repository you own and ask for an audit of
   the whole tree in one request.
3. Compare the provider-reported prompt size, the findings,
   and the citations against your source before approving
   any fix.
4. Approve or reject the proposed fix on the approval card,
   then run your own test suite and record the before/after
   result.

That is the same shape as the recorded run: one request,
evidence-checked findings, hash-bound approval, tests as the
verdict.

## Resource usage stress run (Windows, v0.10.7, 20 December 2026)

A separate recorded run measured memory under concurrent load.
It is an audit observation on one machine, not a benchmark
suite shipped in this repository.

- Machine: Windows 10, 8 GB class, the external reaudit
  machine. Duration about 127 seconds.
- Concurrent workload: app server v0.10.7 (UI + loopback API
  with token); browser control over headless Chrome/CDP
  (start, 2 tabs, 12 iterations of snapshot and network reads
  across tabs); `scan --repo` over the full MotherShip repo
  (254 files, 118,119 lines); `fix` end to end (approval
  preview, edit, unit test PASS); `ingest` of a media/text
  bundle.
- Sampling: working set every 300 ms. Peak values: app
  server 55 MB, browser driver (Python) 21 MB, scan 63 MB,
  fix 13 MB, ingest 50 MB, subtotal without Chrome 162 MB
  (0.16 GB). Controlled Chrome (10 processes) measured
  646 MB (0.63 GB) after the load, largest single process
  peak 195 MB. Estimated total maximum about 0.8 GB.
- Minimum free RAM during load: 3,733 MB. Idle baselines:
  app server 54 MB (peak 69 MB), scan alone 64 MB.
- Behaviour: every workload finished without crash, OOM, or
  lock error. Scan exited 0, ingest wrote its bundle, the
  browser API answered 200 consistently, and `fix` completed
  with `Audit chain verified: True`. CPU contention slowed
  `fix` to 30.5 s versus about 6 s alone.
- Honesty notes: the sampler had a regex bug, so Chrome was
  not summed automatically during sampling; the Chrome figure
  was measured separately after the load, and the about
  0.8 GB total is a rough upper bound, not a sampled peak.
  The same run observed `tabs` returning `[]` once right
  after two `tab_open` calls (registry read race) while
  snapshot/network on the active tab stayed 200; that race
  was reproduced, root-caused, and fixed in v0.10.9 with
  regression tests. Numbers will differ on other machines,
  Chrome versions, and workloads; treat this as evidence the
  harness is light, not as a guaranteed ceiling.
