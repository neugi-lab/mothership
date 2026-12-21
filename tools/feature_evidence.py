#!/usr/bin/env python3
"""Local feature-evidence probe (no key, no spending).

Runs safe help/status CLI surfaces and import sweep, emits
JSON rows for the feature matrix. Live-model, physical, and
public-release rows stay explicitly unproven.
"""
import importlib
import json
import re
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SAFE_CLI = [
    ["--help"], ["--version"], ["doctor"], ["scan", "--help"],
    ["memory", "--help"], ["skill", "--help"],
    ["session", "--help"], ["claims", "--help"],
    ["ledger", "--help"], ["patterns", "status"],
    ["coding", "status"], ["proactive", "status"],
    ["domains", "status"], ["evolution", "status"],
    ["mcp", "status"], ["snap", "status"],
    ["budget", "--help"], ["settings", "list"],
    ["research", "--help"], ["tui", "--help"],
]
MODULES = [
    "injection_defense", "neugi_cli", "web_research",
    "mothership_app.app_server", "mothership_app.connect_ipc",
    "mothership_coding.repomap", "secret_scan",
    "package_check",
]


UI_PAGES = ["app.html", "editor.html", "feed.html", "index.html",
            "inspector.html", "memory.html", "meter.html",
            "v050.html", "workspace.html"]
UI_CSS = ["theme.css", "styles.css", "app-shell.css"]


def ui_scan(root=ROOT):
    """Static UI contract scan (no key, no browser).

    Colour literals live only in theme.css tokens (meta
    theme-color and the theme.js meta setter are the documented
    exceptions: neither can read a CSS variable). Focus,
    reduced-motion, font-inherit and coarse-pointer contracts
    must stay present in the shared sheets.
    """
    ui = root / "ui"
    texts = {name: (ui / name).read_text(encoding="utf-8",
                                         errors="replace")
             for name in UI_PAGES + UI_CSS}
    hex_bad = []
    rgba_bad = []
    for name, text in texts.items():
        if name == "theme.css":
            continue
        for line in text.splitlines():
            if "theme-color" in line:
                continue
            if re.search(r"#[0-9a-fA-F]{6}\b", line):
                hex_bad.append(name)
            if re.search(r"rgba?\(", line):
                rgba_bad.append(name)
    theme = texts["theme.css"]
    shell = texts["app-shell.css"]
    checks = {
        "hex only in theme tokens/meta": not hex_bad,
        "rgba only in theme tokens": not rgba_bad,
        "no transition:all": not any(
            re.search(r"transition:\s*all", x)
            for x in texts.values()),
        "global focus-visible": "a:focus-visible" in theme
            and "outline:2px solid var(--accent)" in theme,
        "reduced-motion contract":
            "@media(prefers-reduced-motion:reduce)" in theme,
        "controls inherit font":
            "select,input,textarea,button{font-family:inherit"
            in theme,
        "coarse-pointer 44px targets":
            "@media(pointer:coarse)" in theme
            and "@media(pointer:coarse)" in shell
            and "min-height:44px" in theme,
        "focus replacement for outline:none frames":
            ".drawer-url-row:focus-within" in theme
            and "#code:focus-visible" in theme,
        "every page loads theme.css": all(
            'href="theme.css"' in texts[n] for n in UI_PAGES),
        "mono stack tokenised": not any(
            "ui-monospace" in texts[n]
            for n in ("styles.css", "app-shell.css",
                      "workspace.html", "inspector.html",
                      "app.html")),
    }
    return [{"surface": "ui " + name, "ok": bool(ok)}
            for name, ok in checks.items()]


def probe():
    rows = []
    for args in SAFE_CLI:
        proc = subprocess.run(
            [sys.executable, "neugi_cli.py", *args],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60)
        rows.append({"surface": "cli " + " ".join(args),
                     "exit": proc.returncode,
                     "ok": proc.returncode == 0})
    for name in MODULES:
        try:
            importlib.import_module(name)
            rows.append({"surface": "import " + name,
                         "ok": True})
        except Exception as exc:
            rows.append({"surface": "import " + name,
                         "ok": False, "error": type(exc).__name__})
    rows.extend(ui_scan())
    return {
        "rows": rows,
        "passed": sum(1 for r in rows if r["ok"]),
        "total": len(rows),
        "unproven": [
            "live model key", "live TUN", "physical mic/ear",
            "Mac/Gatekeeper", "SmartScreen/signing",
            "AppContainer", "sandbox-exec",
            "real SearXNG instance", "real SCIP binary",
            "Windows reaudit on auditor machine"],
        "label": "PARTIAL: local evidence only",
    }


if __name__ == "__main__":
    print(json.dumps(probe(), indent=2, sort_keys=True))
