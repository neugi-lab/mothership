"""Eval / observability: hash-chained spans, redacted by default.

Generic tracing patterns, reimplemented.  Every span links to the
previous span's hash, so editing history breaks verification.
Attributes with secret-shaped keys are dropped (and the drop is
recorded) -- a trace must never become the place secrets leak.
Eval scores attach to a trace with the metric name and value; a
score without a trace is just a number someone typed.
"""
import statistics

from ._common import (SECRET_KEY_RE, JsonStore, PatternError, clean,
                      fingerprint, finite, now)

__all__ = ["TraceLedger"]


class TraceLedger:
    def __init__(self, path):
        self.store = JsonStore(path, "domain-traces")

    def start_trace(self, name, ts=None):
        item = {"id": self.store.next_id("trace"), "status": "open",
                "name": clean(name, "trace name", 200), "spans": [],
                "scores": [], "started_at": now(ts)}
        return self.store.put(item, "trace.start", ts=ts)

    def _sanitize(self, attrs):
        clean_attrs, dropped = {}, []
        for key, value in (attrs or {}).items():
            key = str(key)[:100]
            if SECRET_KEY_RE.search(key):
                dropped.append(key)
                continue
            if isinstance(value, (int, float)) \
                    and not isinstance(value, bool):
                clean_attrs[key] = finite(value, f"attr {key}")
            else:
                clean_attrs[key] = str(value)[:200]
        return clean_attrs, sorted(dropped)

    def span(self, trace_id, name, started_at, ended_at,
             status="ok", attrs=None, parent=None, ts=None):
        if status not in ("ok", "error"):
            raise PatternError("span status must be ok or error")
        start = finite(started_at, "started_at")
        end = finite(ended_at, "ended_at")
        if end < start:
            raise PatternError("span ends before it starts")
        item = self.store.get(trace_id)
        if item["status"] != "open":
            raise PatternError("trace is closed")
        clean_attrs, dropped = self._sanitize(attrs)
        prev = item["spans"][-1]["span_sha256"] if item["spans"] \
            else "0" * 64
        body = {"name": clean(name, "span name", 200),
                "parent": parent, "started_at": start,
                "ended_at": end, "duration_s": round(end - start, 6),
                "status": status, "attrs": clean_attrs,
                "dropped_secret_attrs": dropped,
                "prev_sha256": prev}
        body["span_sha256"] = fingerprint(body)
        item["spans"].append(body)
        self.store.put(item, "trace.span", ts=ts)
        return body

    def add_score(self, trace_id, metric, value, ts=None):
        item = self.store.get(trace_id)
        score = {"metric": clean(metric, "metric", 100),
                 "value": finite(value, "score value"),
                 "added_at": now(ts)}
        item["scores"].append(score)
        self.store.put(item, "trace.score", ts=ts)
        return score

    def close_trace(self, trace_id, ts=None):
        item = self.store.get(trace_id)
        item["status"] = "closed"
        item["closed_at"] = now(ts)
        return self.store.put(item, "trace.close", ts=ts)

    @staticmethod
    def verify_chain(item):
        prev = "0" * 64
        for span in item["spans"]:
            if span["prev_sha256"] != prev:
                return False
            body = {k: v for k, v in span.items()
                    if k != "span_sha256"}
            if fingerprint(body) != span["span_sha256"]:
                return False
            prev = span["span_sha256"]
        return True

    def summary(self, trace_id):
        item = self.store.get(trace_id)
        durations = sorted(s["duration_s"] for s in item["spans"])
        errors = sum(1 for s in item["spans"]
                     if s["status"] == "error")
        p95 = None
        if durations:
            index = min(len(durations) - 1,
                        int(0.95 * len(durations)))
            p95 = durations[index]
        return {"id": item["id"], "name": item["name"],
                "spans": len(durations), "errors": errors,
                "error_rate": round(errors / len(durations), 6)
                if durations else 0.0,
                "duration_s": round(sum(durations), 6),
                "p95_span_s": p95,
                "mean_span_s": round(statistics.fmean(durations), 6)
                if durations else None,
                "scores": item["scores"],
                "chain_valid": self.verify_chain(item)}

    def verify_audit(self):
        return self.store.audit.verify()
