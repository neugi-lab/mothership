#!/usr/bin/env python3
"""Generate a CycloneDX 1.5 JSON SBOM for this repository tree.

Standard library only, deterministic: the same tree produces
byte-identical output (components sorted by path, no wall-clock
timestamp unless --timestamp is passed, serial number derived
from the content hash). That makes the SBOM itself diffable and
hash-pinnable next to SHA256SUMS.

What goes in:
  - metadata.component: the product (name/version read from
    version.py, falling back to "unknown")
  - one "file" component per tracked-looking file in the tree,
    with its SHA-256 hash and size, excluding .git, __pycache__,
    virtualenvs, build output (target/, node_modules/, dist/
    at the repo root or under src-tauri/ only; a nested
    directory with the same name is shipped source) and the
    SBOM output file itself. SHA256SUMS is a file component
    like any other shipped file, so on an auditor package the
    file count equals the zip entry count.
  - one "library" component per declared third-party dependency
    found in src-tauri/Cargo.toml and src-tauri/package.json
    (the Python package declares no third-party dependencies;
    it runs on the standard library only)
  - a dependency graph entry linking the product to the
    declared libraries

What this is not: a vulnerability scan, a license audit, or a
build provenance attestation. It is an inventory. Signing and
provenance status live in docs/SIGNING.md.

Usage:
  python3 tools/sbom.py [--root DIR] [--out FILE] [--timestamp ISO]
  python3 tools/sbom.py --check FILE   # validate an existing SBOM
"""

import argparse
import hashlib
import json
import re
import sys
import uuid
from pathlib import Path

# Never shipped source, at any depth.
EXCLUDE_DIRS = {".git", "__pycache__", ".venv", "venv"}
# Build output only where a build actually writes it: the repo
# root or src-tauri/. A nested directory that merely shares the
# name is shipped source (examples/self-audit/target/ is the
# audit fixture), and excluding it silently dropped two files
# from the SBOM (auditor reaudit v7.1: 402 vs claimed 400).
BUILD_DIRS = {"target", "node_modules", "dist"}
BUILD_PARENTS = {(), ("src-tauri",)}
EXCLUDE_SUFFIXES = {".pyc", ".pyo"}


def product_version(root):
    version_file = root / "version.py"
    if version_file.is_file():
        match = re.search(r'__version__\s*=\s*"([^"]+)"',
                          version_file.read_text(encoding="utf-8"))
        if match:
            return match.group(1)
    return "unknown"


def declared_libraries(root):
    """Parse the two dependency manifests this repo actually has."""
    libraries = []
    cargo = root / "src-tauri" / "Cargo.toml"
    if cargo.is_file():
        section = None
        for line in cargo.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("["):
                section = stripped.strip("[]")
                continue
            if section in ("dependencies", "build-dependencies"):
                match = re.match(r'([A-Za-z0-9_-]+)\s*=\s*(.+)', stripped)
                if match:
                    name, spec = match.groups()
                    version = re.search(r'version\s*=\s*"([^"]+)"', spec)
                    libraries.append({
                        "type": "library",
                        "bom-ref": f"cargo:{name}",
                        "name": name,
                        "version": version.group(1) if version else spec,
                        "purl": f"pkg:cargo/{name}@"
                                f"{version.group(1) if version else 'unknown'}",
                        "properties": [
                            {"name": "mothership:manifest",
                             "value": "src-tauri/Cargo.toml"},
                            {"name": "mothership:scope", "value": section},
                        ],
                    })
    package = root / "src-tauri" / "package.json"
    if package.is_file():
        data = json.loads(package.read_text(encoding="utf-8"))
        for scope in ("dependencies", "devDependencies"):
            for name, spec in sorted(data.get(scope, {}).items()):
                libraries.append({
                    "type": "library",
                    "bom-ref": f"npm:{name}",
                    "name": name,
                    "version": spec,
                    "purl": f"pkg:npm/{name}@{spec}",
                    "properties": [
                        {"name": "mothership:manifest",
                         "value": "src-tauri/package.json"},
                        {"name": "mothership:scope", "value": scope},
                    ],
                })
    return sorted(libraries, key=lambda c: c["bom-ref"])


def file_components(root, out_path):
    components = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(root)
        if any(part in EXCLUDE_DIRS for part in relative.parts):
            continue
        if any(relative.parts[:len(parent) + 1] == parent + (name,)
               for parent in BUILD_PARENTS for name in BUILD_DIRS):
            continue
        if path.suffix in EXCLUDE_SUFFIXES:
            continue
        if out_path is not None and path.resolve() == out_path:
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        components.append({
            "type": "file",
            "bom-ref": f"file:{relative.as_posix()}",
            "name": relative.as_posix(),
            "hashes": [{"alg": "SHA-256", "content": digest}],
            "properties": [
                {"name": "mothership:size-bytes",
                 "value": str(path.stat().st_size)},
            ],
        })
    return components


def build_sbom(root, out_path=None, timestamp=None):
    version = product_version(root)
    libraries = declared_libraries(root)
    files = file_components(root, out_path)
    metadata = {
        "tools": [{
            "vendor": "NeuGI",
            "name": "tools/sbom.py",
            "version": version,
        }],
        "component": {
            "type": "application",
            "bom-ref": "mothership",
            "name": "NeuGI MotherShip",
            "version": version,
            "licenses": [{"license": {"id": "MIT"}}],
            "properties": [
                {"name": "mothership:python-dependencies",
                 "value": "standard library only; none declared"},
                {"name": "mothership:signing",
                 "value": "unsigned; see docs/SIGNING.md"},
            ],
        },
    }
    if timestamp:
        metadata["timestamp"] = timestamp
    sbom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": metadata,
        "components": libraries + files,
        "dependencies": [{
            "ref": "mothership",
            "dependsOn": [c["bom-ref"] for c in libraries],
        }],
    }
    # Serial number derived from content: identical tree, identical
    # SBOM, identical serial. No randomness, no clock.
    canonical = json.dumps(sbom, sort_keys=True).encode("utf-8")
    sbom["serialNumber"] = "urn:uuid:" + str(
        uuid.uuid5(uuid.NAMESPACE_URL,
                   "mothership-sbom:" + hashlib.sha256(canonical).hexdigest()))
    return sbom


def check_sbom(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    problems = []
    if data.get("bomFormat") != "CycloneDX":
        problems.append("bomFormat is not CycloneDX")
    if data.get("specVersion") not in ("1.4", "1.5", "1.6"):
        problems.append(f"unexpected specVersion {data.get('specVersion')!r}")
    components = data.get("components", [])
    refs = [c.get("bom-ref") for c in components]
    if len(refs) != len(set(refs)):
        problems.append("duplicate bom-ref values")
    for component in components:
        if component.get("type") == "file":
            hashes = component.get("hashes", [])
            if not hashes or len(hashes[0].get("content", "")) != 64:
                problems.append(f"file component without SHA-256: "
                                f"{component.get('name')}")
    return problems, len(components)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=str(
        Path(__file__).resolve().parent.parent))
    parser.add_argument("--out", help="write SBOM here (default: stdout)")
    parser.add_argument("--timestamp",
                        help="ISO 8601 timestamp to embed; omitted by "
                             "default so output is reproducible")
    parser.add_argument("--check", metavar="FILE",
                        help="validate an existing SBOM and exit")
    args = parser.parse_args(argv)

    if args.check:
        problems, count = check_sbom(args.check)
        if problems:
            for problem in problems:
                print(f"error: {problem}", file=sys.stderr)
            return 1
        print(f"ok: {args.check} is CycloneDX with {count} components")
        return 0

    root = Path(args.root).resolve()
    out_path = Path(args.out).resolve() if args.out else None
    sbom = build_sbom(root, out_path, args.timestamp)
    text = json.dumps(sbom, indent=2, sort_keys=True) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8", newline="\n")
        files = sum(1 for c in sbom["components"] if c["type"] == "file")
        libraries = sum(1 for c in sbom["components"]
                        if c["type"] == "library")
        print(f"wrote {args.out}: {files} file components, "
              f"{libraries} library components, "
              f"product version {sbom['metadata']['component']['version']}")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
