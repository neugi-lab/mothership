"""Token / cost / latency meter with a user budget cap (Stage 5).

Freehand-style visible meter: every model call is recorded per role
and per provider with its real reported usage, wall latency, cache
status and prompt-cache tokens when the provider reports them. Cost
is shown only when it is known: provider-reported cost first, then a
labelled estimate from a user-set price, otherwise "unknown" — never
an invented number. Free providers report cost 0 and are labelled
free.

The user may set a token and/or cost budget. At 80% the meter warns
in plain human language; at 100% it warns loudly, and with
budget_action="stop" the next call is refused fail-closed before it
is made.
"""
import math


def _valid_count(value):
    return isinstance(value, int) and not isinstance(value, bool) \
        and value >= 0


def cached_tokens(usage):
    """Prompt-cache tokens if the provider reports them, else None."""
    details = (usage or {}).get("prompt_tokens_details") or {}
    value = details.get("cached_tokens")
    return value if isinstance(value, int) else None


class BudgetExceeded(RuntimeError):
    """Raised before a call that would run past a hard budget cap."""


class Meter:
    def __init__(self, budget_tokens=None, budget_cost_usd=None,
                 price_per_1k_tokens_usd=None, budget_action="warn"):
        # Fail closed on nonsense budgets (v0.5.9 P1-1): NaN/inf/
        # negative caps and typo'd actions used to disable the cap.
        if budget_action not in ("warn", "stop"):
            raise ValueError("budget_action must be 'warn' or 'stop'")
        for name, value in (("budget_tokens", budget_tokens),
                            ("budget_cost_usd", budget_cost_usd),
                            ("price_per_1k_tokens_usd",
                             price_per_1k_tokens_usd)):
            if value is not None and (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value < 0):
                raise ValueError(f"{name} must be finite and >= 0")
        self.budget_tokens = budget_tokens
        self.budget_cost_usd = budget_cost_usd
        self.price_per_1k = price_per_1k_tokens_usd
        self.budget_action = budget_action
        self.calls = []

    def record(self, role, provider, model, usage=None, latency_s=None,
               cache_hit=False, kind=None):
        usage = usage or {}
        # Provider usage is untrusted (v0.5.9 P1-1): negative or
        # non-finite counts are unknown, never a budget reset.
        def count(key):
            value = usage.get(key)
            return value if _valid_count(value) else None
        total = count("total_tokens")
        if total is None and (count("prompt_tokens") is not None
                              or count("completion_tokens") is not None):
            total = (count("prompt_tokens") or 0) + \
                (count("completion_tokens") or 0)
        cost, cost_source = None, "unknown"
        raw_cost = usage.get("cost")
        if isinstance(raw_cost, (int, float)) \
                and not isinstance(raw_cost, bool) \
                and math.isfinite(raw_cost) and raw_cost >= 0:
            cost, cost_source = float(usage["cost"]), "provider-reported"
        elif total is not None and self.price_per_1k is not None:
            cost = total / 1000.0 * self.price_per_1k
            cost_source = "estimate (your price setting)"
        entry = {
            "role": role, "kind": kind, "provider": provider,
            "model": model,
            "prompt_tokens": count("prompt_tokens"),
            "completion_tokens": count("completion_tokens"),
            "total_tokens": total,
            "cached_prompt_tokens": cached_tokens(usage),
            "cost_usd": cost, "cost_source": cost_source,
            "latency_s": latency_s, "cache_hit": bool(cache_hit),
        }
        self.calls.append(entry)
        return entry

    def totals(self):
        def bucket(calls):
            tokens = [c["total_tokens"] for c in calls
                      if c["total_tokens"] is not None]
            costs = [c["cost_usd"] for c in calls
                     if c["cost_usd"] is not None]
            latencies = [c["latency_s"] for c in calls
                         if c["latency_s"] is not None]
            return {
                "calls": len(calls),
                "cache_hits": sum(1 for c in calls if c["cache_hit"]),
                "total_tokens": sum(tokens) if tokens else None,
                "cost_usd": round(sum(costs), 6) if costs else None,
                "cost_known_calls": len(costs),
                "latency_s": round(sum(latencies), 2)
                if latencies else None,
                "cached_prompt_tokens": sum(
                    c["cached_prompt_tokens"] for c in calls
                    if c["cached_prompt_tokens"] is not None)
                if any(c["cached_prompt_tokens"] is not None
                       for c in calls) else None,
            }
        by_role, by_provider = {}, {}
        for call in self.calls:
            by_role.setdefault(call["role"], []).append(call)
            by_provider.setdefault(call["provider"], []).append(call)
        return {
            "overall": bucket(self.calls),
            "by_role": {k: bucket(v) for k, v in sorted(by_role.items())},
            "by_provider": {k: bucket(v)
                            for k, v in sorted(by_provider.items())},
            "budget_tokens": self.budget_tokens,
            "budget_cost_usd": self.budget_cost_usd,
        }

    def warnings(self):
        """Plain-language budget warnings (80% and 100% thresholds)."""
        totals = self.totals()["overall"]
        messages = []
        if self.budget_tokens is not None and self.budget_tokens > 0 \
                and totals["total_tokens"] is not None:
            used, cap = totals["total_tokens"], self.budget_tokens
            pct = used / cap * 100
            if used >= cap:
                messages.append(
                    f"Heads up: this run has used {used:,} tokens, "
                    f"which is at or over your {cap:,}-token budget "
                    f"({pct:.0f}%).")
            elif pct >= 80:
                messages.append(
                    f"Heads up: this run has used {used:,} of your "
                    f"{cap:,}-token budget ({pct:.0f}%).")
        if self.budget_cost_usd is not None and self.budget_cost_usd > 0 \
                and totals["cost_usd"] is not None:
            used, cap = totals["cost_usd"], self.budget_cost_usd
            pct = used / cap * 100 if cap else 100
            if used >= cap:
                messages.append(
                    f"Heads up: this run has cost about ${used:.4f}, "
                    f"which is at or over your ${cap:.2f} budget "
                    f"({pct:.0f}%).")
            elif pct >= 80:
                messages.append(
                    f"Heads up: this run has cost about ${used:.4f} "
                    f"of your ${cap:.2f} budget ({pct:.0f}%).")
        return messages

    def check_before_call(self, estimated_tokens=None):
        """Fail-closed gate when budget_action='stop' and cap is hit.

        With 'warn' this never raises; the warnings are for display.
        """
        if self.budget_action != "stop":
            return
        totals = self.totals()["overall"]
        used = totals["total_tokens"] or 0
        # Unknown usage with a stop cap fails closed: a call whose
        # cost/tokens the provider did not report cannot prove it
        # stayed inside the cap (v0.5.9 P1-1). Budget 0 means stop.
        if self.budget_tokens is not None and (
                totals["total_tokens"] is None and totals["calls"]
                or used >= self.budget_tokens
                or used + (estimated_tokens or 0)
                > self.budget_tokens):
            raise BudgetExceeded(
                f"Budget stop: {used:,} tokens already used and your "
                f"cap is {self.budget_tokens:,}. No further model "
                "call was made. Raise --budget-tokens or set "
                "budget_action to 'warn' to continue.")
        if self.budget_cost_usd is not None and (
                totals["cost_known_calls"] < totals["calls"]
                or (totals["cost_usd"] is not None
                    and totals["cost_usd"] >= self.budget_cost_usd)):
            raise BudgetExceeded(
                f"Budget stop: about ${totals['cost_usd']:.4f} "
                f"already spent and your cap is "
                f"${self.budget_cost_usd:.2f}. No further model "
                "call was made.")

    def human_lines(self):
        """CLI/UI display lines: per role, per provider, budget."""
        totals = self.totals()
        overall = totals["overall"]

        def fmt(bucket):
            tokens = (f"{bucket['total_tokens']:,} tokens"
                      if bucket["total_tokens"] is not None
                      else "tokens unknown")
            if bucket["cost_usd"] is None:
                cost = "cost unknown"
            elif bucket["cost_known_calls"] < bucket["calls"]:
                cost = (f"${bucket['cost_usd']:.4f} known + "
                        "unknown for the rest")
            else:
                cost = f"${bucket['cost_usd']:.4f}"
            latency = (f"{bucket['latency_s']}s"
                       if bucket["latency_s"] is not None else "?s")
            cached = (f", {bucket['cached_prompt_tokens']:,} "
                      "prompt-cached"
                      if bucket["cached_prompt_tokens"] else "")
            hits = (f", {bucket['cache_hits']} cache hit(s)"
                    if bucket["cache_hits"] else "")
            return (f"{bucket['calls']} call(s), {tokens}, {cost}, "
                    f"{latency}{cached}{hits}")

        lines = [f"Meter: {fmt(overall)}"]
        for role, bucket in totals["by_role"].items():
            lines.append(f"  role {role}: {fmt(bucket)}")
        for provider, bucket in totals["by_provider"].items():
            lines.append(f"  provider {provider}: {fmt(bucket)}")
        lines.extend(self.warnings())
        return lines

    def export(self):
        return {"schema": "neugi-meter/v1", "calls": self.calls,
                "totals": self.totals(), "warnings": self.warnings()}
