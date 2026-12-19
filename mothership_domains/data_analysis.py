"""Data-analysis notebook: cells whose results can go stale loudly.

Execution is a seam -- the host runs cells in its sandbox and hands
back output.  This module never eval/execs cell source.  What it
owns: a hash chain over cells, results bound to the exact cell hash
and dataset hash they were produced from, and automatic staleness
when a cell is edited (the classic notebook failure where an old
output silently outlives the code that made it).  Small descriptive
statistics are computed locally and deterministically.
"""
import math
import statistics

from ._common import (HEX64, JsonStore, PatternError, SEAM_LABEL,
                      clean, fingerprint, now, sha256_text)

__all__ = ["Notebook", "describe", "linear_slope"]


def _numbers(values, field="values"):
    if not isinstance(values, list) or not values:
        raise PatternError(f"{field} must be a non-empty list")
    out = []
    for value in values:
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or not math.isfinite(value):
            raise PatternError(f"{field} must be finite numbers")
        out.append(float(value))
    return out


def describe(values):
    nums = _numbers(values)
    return {"n": len(nums), "mean": statistics.fmean(nums),
            "median": statistics.median(nums),
            "stdev": statistics.pstdev(nums) if len(nums) > 1 else 0.0,
            "min": min(nums), "max": max(nums),
            "sum": math.fsum(nums)}


def linear_slope(xs, ys):
    x, y = _numbers(xs, "xs"), _numbers(ys, "ys")
    if len(x) != len(y) or len(x) < 2:
        raise PatternError("xs/ys need equal length >= 2")
    mx, my = statistics.fmean(x), statistics.fmean(y)
    denom = math.fsum((v - mx) ** 2 for v in x)
    if denom == 0:
        raise PatternError("xs have zero variance; slope undefined")
    slope = math.fsum((a - mx) * (b - my)
                      for a, b in zip(x, y)) / denom
    return {"slope": slope, "intercept": my - slope * mx, "n": len(x)}


class Notebook:
    def __init__(self, path):
        self.store = JsonStore(path, "domain-notebook")

    def create(self, title, dataset_ref, dataset_sha256, ts=None):
        if not HEX64.match(dataset_sha256 or ""):
            raise PatternError("dataset_sha256 must be 64 hex chars")
        item = {"id": self.store.next_id("notebook"),
                "status": "open", "title": clean(title, "title"),
                "dataset_ref": clean(dataset_ref, "dataset_ref", 500),
                "dataset_sha256": dataset_sha256, "cells": [],
                "execution": SEAM_LABEL, "created_at": now(ts)}
        return self.store.put(item, "notebook.create", ts=ts)

    def _cell_hash(self, prev_hash, kind, source):
        return sha256_text(f"{prev_hash}\n{kind}\n{source}")

    def add_cell(self, notebook_id, kind, source, ts=None):
        if kind not in ("code", "markdown"):
            raise PatternError("cell kind must be code or markdown")
        item = self.store.get(notebook_id)
        source = clean(source, "cell source", 20000)
        prev = item["cells"][-1]["cell_sha256"] if item["cells"] \
            else "0" * 64
        cell = {"index": len(item["cells"]), "kind": kind,
                "source": source, "prev_sha256": prev,
                "cell_sha256": self._cell_hash(prev, kind, source),
                "result": None, "added_at": now(ts)}
        item["cells"].append(cell)
        self.store.put(item, "notebook.cell", ts=ts)
        return cell

    def record_result(self, notebook_id, cell_index, cell_sha256,
                      dataset_sha256, output_text, metrics=None,
                      ts=None, execution_proof=None):
        item = self.store.get(notebook_id)
        if not (isinstance(cell_index, int)
                and 0 <= cell_index < len(item["cells"])):
            raise PatternError("cell_index out of range")
        cell = item["cells"][cell_index]
        if cell["kind"] != "code":
            raise PatternError("only code cells carry results")
        if cell_sha256 != cell["cell_sha256"]:
            raise PatternError(
                "result was produced by a different cell version; "
                "refusing to attach it (stale-output guard)")
        if dataset_sha256 != item["dataset_sha256"]:
            raise PatternError(
                "result dataset hash does not match the notebook pin")
        output_text = clean(output_text, "output_text", 20000)
        clean_metrics = {}
        for key, value in (metrics or {}).items():
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)) or not math.isfinite(value):
                raise PatternError("metrics must be finite numbers")
            clean_metrics[clean(str(key), "metric name", 100)] = \
                float(value)
        # P1-5: hashes bind labels, not execution. Without a
        # host execution proof (receipt hash of the sandbox run)
        # the result is recorded_unverified, never "verified".
        proof = None
        if execution_proof is not None:
            if not isinstance(execution_proof, dict) or not \
                    HEX64.match(str(
                        execution_proof.get("receipt_sha256")
                        or "")):
                raise PatternError(
                    "execution_proof needs a receipt_sha256 "
                    "(64 hex) from the host sandbox run")
            proof = {"receipt_sha256":
                     execution_proof["receipt_sha256"],
                     "executor": clean(
                         str(execution_proof.get("executor")
                             or "host"), "executor", 100)}
        cell["result"] = {
            "status": "verified" if proof
            else "recorded_unverified",
            "execution_proof": proof, "output_sha256":
            sha256_text(output_text), "output_chars": len(output_text),
            "metrics": clean_metrics, "recorded_at": now(ts)}
        self.store.put(item, "notebook.result", ts=ts)
        return cell["result"]

    def edit_cell(self, notebook_id, cell_index, source, ts=None):
        item = self.store.get(notebook_id)
        if not (isinstance(cell_index, int)
                and 0 <= cell_index < len(item["cells"])):
            raise PatternError("cell_index out of range")
        source = clean(source, "cell source", 20000)
        # Editing re-chains this and every later cell; their results
        # become stale instead of silently staying "verified".
        for cell in item["cells"][cell_index:]:
            if cell["index"] == cell_index:
                cell["source"] = source
            prev = item["cells"][cell["index"] - 1]["cell_sha256"] \
                if cell["index"] else "0" * 64
            cell["prev_sha256"] = prev
            cell["cell_sha256"] = self._cell_hash(
                prev, cell["kind"], cell["source"])
            if cell["result"]:
                cell["result"] = dict(cell["result"], status="stale")
        self.store.put(item, "notebook.edit", ts=ts)
        return item["cells"][cell_index]

    def summary(self, notebook_id):
        item = self.store.get(notebook_id)
        verified = [c["index"] for c in item["cells"]
                    if c["result"] and
                    c["result"]["status"] == "verified"]
        stale = [c["index"] for c in item["cells"]
                 if c["result"] and c["result"]["status"] == "stale"]
        unverified = [c["index"] for c in item["cells"]
                      if c["result"] and c["result"]["status"]
                      == "recorded_unverified"]
        return {"id": item["id"], "title": item["title"],
                "cells": len(item["cells"]), "verified": verified,
                "recorded_unverified": unverified,
                "stale": stale, "execution": SEAM_LABEL,
                "reproducibility_fingerprint": fingerprint({
                    "dataset": item["dataset_sha256"],
                    "cells": [c["cell_sha256"]
                              for c in item["cells"]]})}

    def verify_audit(self):
        return self.store.audit.verify()
