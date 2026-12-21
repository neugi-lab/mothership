#!/usr/bin/env python3
"""External-gate probe: SearXNG, SCIP, live TUN/key status.

Honest by construction (docs/PHYSICAL-GATES.md): each gate
reports ``proven: false`` unless this run produced the real
evidence that gate requires.

- SearXNG: probed only when a loopback URL is given
  (``--searxng-url`` or ``NEUGI_SEARXNG_LOCAL_URL``), via
  ``web_research.probe_searxng_local``. No URL, no probe, no
  network. A loopback fixture answering JSON is not the
  user's real instance; a human witness still confirms that.
- SCIP: the binary is only detected on PATH. It runs solely
  under the explicit ``--run-scip`` flag (the human act),
  through ``mothership_coding.repomap.run_scip_index``;
  detection alone never proves the gate. Nothing is
  installed.
- Live TUN + key: environment presence only (booleans and
  counts, never values). Presence is not proof: that gate
  needs the owner's TUN, per-host fake-IP consent, a cost
  cap, and live chat + Frigate with a human witness. This
  probe makes no provider call and spends nothing.

No public network is touched: the only possible socket is
the loopback SearXNG probe the caller explicitly named.
Exit 0 always (a probe, not a gate verdict).
"""
import argparse
import json
import os
import pathlib
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

KEY_ENV_NAMES = ("SUBQ_API_KEY", "NVIDIA_API_KEY")
SEARXNG_ENV = "NEUGI_SEARXNG_LOCAL_URL"


def _searxng_gate(url, timeout, probe_fn):
    if not url:
        return {
            "configured": False, "proven": False, "probed": False,
            "note": "no loopback URL given (--searxng-url or "
                    + SEARXNG_ENV + "); nothing was probed and "
                    "no network was touched"}
    if probe_fn is None:
        from web_research import probe_searxng_local
        probe_fn = probe_searxng_local
    try:
        result = probe_fn(url, timeout=timeout)
    except Exception as exc:
        # Validation refuses non-loopback before any socket;
        # report the refusal, never fabricate health.
        return {
            "configured": True, "proven": False, "probed": False,
            "error": type(exc).__name__, "note": str(exc)}
    proven = bool(result.get("ok"))
    return {
        "configured": True, "proven": proven, "probed": True,
        "probe": result,
        "human_witness_required": True,
        "note": "loopback instance answered JSON; a human "
                "must confirm this is the user's real "
                "SearXNG, a fixture does not count"
                if proven else
                "loopback probe did not prove a usable "
                "SearXNG; see probe.note"}


def _scip_gate(root, run_scip, out_path, timeout, which,
               runner):
    which = which or shutil.which
    binary = which("scip-python") or which("scip")
    gate = {
        "binary_present": bool(binary),
        "binary": binary,
        "ran": False, "proven": False,
        "note": "detection is not proof; explicit --run-scip "
                "by a human plus the index hash is required"}
    if not run_scip:
        return gate
    if not binary:
        gate["note"] = ("--run-scip given but no SCIP indexer "
                        "on PATH; nothing installed, nothing "
                        "run, gate unproven")
        return gate
    from mothership_coding.repomap import run_scip_index
    result = run_scip_index(
        root, out_path=out_path, timeout=timeout,
        runner=runner, which=which)
    gate["ran"] = True
    gate["run"] = result
    gate["proven"] = bool(result.get("ok")
                          and result.get("sha256"))
    gate["note"] = ("explicit SCIP run produced an index; "
                    "hash recorded in run.sha256"
                    if gate["proven"] else
                    "explicit SCIP run produced no usable "
                    "index; gate unproven")
    return gate


def _live_tun_key_gate(env):
    present = {name: bool(str(env.get(name) or "").strip())
               for name in KEY_ENV_NAMES}
    try:
        from mothership_http_transport import (
            fake_ip_consent_hosts)
        consent_count = len(fake_ip_consent_hosts())
    except Exception:
        consent_count = 0
    return {
        "key_env_present": present,
        "any_key_present": any(present.values()),
        "searxng_env_configured": bool(
            str(env.get(SEARXNG_ENV) or "").strip()),
        "fake_ip_consent_hosts_count": consent_count,
        "proven": False,
        "note": "presence only, values never read into this "
                "output; no provider call made and nothing "
                "spent. Proof needs the owner TUN, a real "
                "key, per-host fake-IP consent for the exact "
                "host, a cost cap, and live chat + Frigate "
                "with a human witness. The consent count is "
                "this probe process's registry; the app "
                "loads the fake_ip_hosts setting itself"}


def probe(env=None, searxng_url=None, scip_root=None,
          run_scip=False, scip_out=None, timeout=5,
          scip_timeout=120, which=None, searxng_probe=None,
          scip_runner=None):
    env = os.environ if env is None else env
    url = searxng_url or str(env.get(SEARXNG_ENV) or "").strip()
    gates = {
        "searxng_real": _searxng_gate(
            url, timeout, searxng_probe),
        "scip": _scip_gate(
            scip_root or ROOT, run_scip, scip_out,
            scip_timeout, which, scip_runner),
        "live_tun_key": _live_tun_key_gate(env),
    }
    return {
        "gates": gates,
        "all_proven": all(g["proven"] for g in gates.values()),
        "label": "PARTIAL: external-gate probe only; a gate "
                 "is proven only where this run produced "
                 "its real evidence, and live TUN + key is "
                 "never proven by presence alone",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Probe SearXNG / SCIP / live TUN+key "
                    "gates honestly (JSON, proven=false "
                    "without real evidence).")
    parser.add_argument(
        "--searxng-url", default=None,
        help="loopback URL of your own SearXNG, e.g. "
             "http://127.0.0.1:8080 (default: "
             + SEARXNG_ENV + " env); omitted = not probed")
    parser.add_argument(
        "--scip-root", default=None,
        help="workspace root for a SCIP run (default: repo)")
    parser.add_argument(
        "--run-scip", action="store_true",
        help="explicit human act: actually run the SCIP "
             "indexer once; without this flag the binary is "
             "only detected, never run")
    parser.add_argument(
        "--scip-out", default=None,
        help="SCIP index output path inside --scip-root")
    parser.add_argument("--timeout", type=float, default=5,
                        help="SearXNG probe timeout seconds")
    args = parser.parse_args(argv)
    print(json.dumps(probe(
        searxng_url=args.searxng_url,
        scip_root=args.scip_root, run_scip=args.run_scip,
        scip_out=args.scip_out, timeout=args.timeout),
        indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
