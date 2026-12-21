#!/usr/bin/env python3
"""Physical-gate probe: report what this machine can prove.

Honest by construction: it detects platform/tools only and
never claims mic, ear/AEC, Gatekeeper, SmartScreen, signing,
AppContainer, or sandbox-exec passed. Those need real hardware,
certificates, and a human ear; docs/PHYSICAL-GATES.md is the
checklist. Exit 0 always (a probe, not a gate verdict).
"""
import json
import os
import platform
import shutil
import sys


def probe():
    system = platform.system()
    tools = {name: bool(shutil.which(name)) for name in (
        "codesign", "spctl", "xcrun", "signtool", "powershell",
        "pwsh", "sandbox-exec", "bwrap", "arecord", "ffmpeg",
        "scip", "scip-python", "searxng")}
    gates = {
        "mic": "needs real microphone + human transcript check",
        "ear_aec": "needs real speaker + human ear gate",
        "mac_gatekeeper": "needs real Mac + Developer ID + "
                          "notarization (docs/SIGNING.md)",
        "smartscreen_signing": "needs Authenticode identity + "
                               "real Windows download reputation",
        "appcontainer": "needs real Windows AppContainer run",
        "sandbox_exec": "needs real macOS sandbox-exec run",
        "live_tun_key": "needs owner TUN + real key, explicit "
                        "consent per host, cost cap",
        "searxng_real": "needs user SearXNG on loopback; "
                        "probe_searxng_local verifies it",
    }
    searxng = {"configured": bool(
        os.environ.get("NEUGI_SEARXNG_LOCAL_URL")),
        "proven": False,
        "note": "set NEUGI_SEARXNG_LOCAL_URL to a loopback "
                "instance and probe_searxng_local verifies"}
    if searxng["configured"]:
        try:
            sys.path.insert(0, str(__import__("pathlib").Path(
                __file__).resolve().parents[1]))
            from web_research import probe_searxng_local
            searxng["probe"] = probe_searxng_local(
                os.environ["NEUGI_SEARXNG_LOCAL_URL"])
            searxng["proven"] = bool(
                searxng["probe"].get("ok"))
        except Exception as exc:
            searxng["probe_error"] = type(exc).__name__
    scip = {"binary_present": bool(
        tools["scip"] or tools["scip-python"]),
        "proven": False,
        "note": "explicit human run_scip_index + index "
                "hash required; detection is not proof"}
    return {"platform": system, "python": sys.version.split()[0],
            "tools_present": tools,
            "searxng_real": searxng, "scip": scip,
            "gates_not_proven_here": gates,
            "label": "PARTIAL: probe only, no physical gate "
                     "is claimed passed by this output"}


if __name__ == "__main__":
    print(json.dumps(probe(), indent=2, sort_keys=True))
