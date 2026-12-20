#!/usr/bin/env python3
"""Auto compaction, session resume, multi-pass audit (v0.7.3+).

Fundamental context-limit behaviour, honest by construction:

* Compaction never silently forgets. Older turns are folded into a
  deterministic extractive summary (decisions, open items, errors,
  first lines), oversized tool outputs are truncated head+tail with
  a SHA-256 of the original and an explicit omitted-char count,
  and the report states exactly what was folded, truncated, or
  dropped. Recent turns are kept verbatim.
* Resume rebuilds a seed conversation from a compaction summary
  plus the kept recent turns. The summary carries a SHA-256 over
  its own text; a tampered summary is refused, not trusted.
* Secret-shaped tokens are redacted before anything is folded,
  kept, summarised, or resumed (Turn 2 P1): a compaction summary
  or a resume seed must never carry a credential verbatim, even
  when the folded turn quoted one. Redaction is counted in the
  report, never silent.
* Multi-pass audit splits a corpus that exceeds one context
  window (or the ingest caps: 2,000 files / 12,000,000 chars)
  into passes, audits each pass, and merges findings through an
  evidence gate: a finding is kept only when its quote appears
  verbatim in the cited source. Files over the remaining budget
  are quarantined whole and reported, never truncated silently.

No model is called here. Summaries are extractive and labelled as
such; a model may rewrite them later, but the gate numbers below
never depend on a model claim.

CLI:
  python3 mothership_compaction.py compact SESSION.jsonl
      [--budget-tokens N] [--keep-recent N] [--out FILE]
  python3 mothership_compaction.py resume COMPACTED.json
  python3 mothership_compaction.py audit FOLDER
      [--pass-chars N] [--max-files N] [--max-chars N]
Exit 0 ok, 1 gate/quarantine findings need attention, 2 usage/IO.
"""
import argparse
import hashlib
import json
import pathlib
import re
import sys

INGEST_MAX_FILES = 2000
INGEST_MAX_CHARS = 12_000_000
# Savant-class window the audit must survive hitting.
CONTEXT_WINDOW_TOKENS = 4_000_000
DEFAULT_BUDGET_TOKENS = 200_000
TOOL_OUTPUT_CAP_CHARS = 4_000
_KEY_LINE = re.compile(
    r"(?i)\b(decision|decided|todo|fixme|hack|error|failed|"
    r"blocker|gate|verdict|next step|open item)\b")
_MARKER = re.compile(r"\b(TODO|FIXME|HACK|XXX)\b")

# Secret redaction (Turn 2 P1, Turn 3 corpus closure). The same
# shape set is kept in mothership_compaction, injection_defense
# and mothership_coding._common so each module stays standalone
# (no import cycle); keep the three copies in sync. Corpus:
# quoted-key JSON/dict assignments, Authorization Basic/Bearer/
# Digest/ApiKey, provider shapes incl. tvly-, Telegram/Discord
# token shapes, keyword-context PIN/OTP/CVV, Luhn-valid payment
# cards, seed/mnemonic phrases and unquoted multi-word
# passphrases. False-positive guards: a key name must end at
# the separator (token_count is not a token), cards must pass
# Luhn, bare Basic must base64-decode to user:password, and
# PIN/OTP/seed shapes need their keyword context.
# --- Canonical redaction core (dedup) ----------------------
# The adversarial redaction engine lives once in
# mothership_security_core.py; this module used to carry a
# byte-identical 7242-line copy. Names are re-exported here
# so this module's namespace/API is unchanged; the lane's
# own redact_secrets wrapper follows below.
from mothership_security_core import (  # noqa: F401
    _MASSIVE_LABEL, _SECRET_KEY, _V086_ASSIGN_STOP, _v086_assign_repl,
    _SECRET_PATTERNS, _CARD_CANDIDATE_RE, _BASIC_BARE_RE, _luhn_ok,
    _redact_cards_and_basic, _SKELETON, _ESCAPE_RE, _ENCODED_UNIT_RE,
    _decode_unit, _shadow_with_map, _LABEL_WORDS, _LABEL_RE,
    _GUARD_VALUE, _META_QUALIFIER, _ENCODING_WORDS, _DESCRIPTOR_WORDS,
    _PLACEHOLDER_VALUE, _COPULA, _POSSESSIVE, _OWNER_WORDS,
    _PROSE_BREAK, _SEPARATORS, _STRONG_SEPARATORS, _FILLER,
    _DIGIT_LABELS, _MULTIWORD_LABELS, _TOKEN_RE, _PLACEHOLDER_ANGLE,
    _PLACEHOLDER_TOKEN, _is_placeholder, _SHADOW_SEED_RE,
    _SHADOW_PROVIDER_RE, _SHADOW_AUTH_RE, _SHADOW_CLI_RE,
    _SHADOW_CLI2_RES, _is_secret_shaped, _is_digit_value,
    _structural_value_span, _shadow_pass, _SECRET_LABEL_RE,
    _ESCAPED_KEY_RE, _ESCAPED_BARE_RE, _escaped_key_pass,
    _PLACEHOLDER_SHIELD_RE, _DEFINITION_SHIELD_RE, _B64_TOKEN,
    _LABEL_TEXT_RE, _try_b64, _decode_candidates,
    _decoded_binds_secret, _decode_layer, _IBAN_GROUPED_RE,
    _iban_mod97_ok, _iban_grouped_pass, _ECHO_RE, _ECHO_MORPHEMES,
    _ECHO_GUARD, _echo_key_is_secret, _echo_pass, _BIDI_COPULA_RE,
    _bidi_copula_pass, _REVERSED_RE, _reversed_pass,
    _TEMPORAL_SHIELD_RE, _V081_INVISIBLE, _V081_BIDI, _V081_LABELS,
    _V081_LEET, _V081_FILLER, _V081_SEP_BETWEEN, _V081_PLACEHOLDER,
    _V081_STOP_TAIL, _v081_char_pat, _v081_label_regex, _V081_LABEL_RE,
    _V081_COPULA_RE, _V081_TOKEN_RE, _V081_VENDOR_RE, _V081_CLI_RE,
    _V081_CLI_ATTACHED_RE, _v081_strip_terminal, _v081_is_carrier,
    _v081_strip_carriers, _v081_value_span, _v081_label_pass,
    _v081_try_decode, _v081_decoded_is_secret, _v081_encoded_looking,
    _v081_encoding_pass, _v081_mapped_label_pass, _V082_TOKEN_RE,
    _V082_HOMOGLYPH_LABELS, _V082_MOJIBAKE_LABEL_RE, _V082_QP_FOLD_RE,
    _V082_LABEL_VALUE_RE, _v082_entropy_pass, _v082_pre,
    _v082_repeat_pass, _V083_LABEL_RE, _V083_STOP, _V083_QUAL,
    _v083_secret_shaped, _v083_pre, _v083_label_pass, _v083_post,
    _V084_LABEL, _V084_LABEL_RE, _V084_META, _V084_QUAL, _V084_STOPVAL,
    _v084_spans_apply, _v084_pre, _v084_label_pass, _v084_csv_pass,
    _v084_post, _v081_hardening, _V086_STOP, _V086_BENIGN_SUFFIX,
    _v086_key_is_secret, _v086_json_redact, _V086_TRIGGER_RE,
    _V086_ENCODED_RE, _V086_NEARMISS_RE, _v086_light, _V087_STRONG_RE,
    _V087_COPULA_RE, _V087_COOKIE_ATTR_RE, _v087_benign_shield,
    _V088_STRONG, _V088_WEAK, _V088_LABEL_RE, _V088_META, _V088_FUNC,
    _V088_VERB, _V088_TAIL, _V088_ANCHOR_WORDS, _V088_DEF_START,
    _v088_merge_spans, _v088_tok_low, _v088_is_chunk, _v088_label_pass,
    _v088_csv_pass, _v088_encoded_chunks, _v088_normalize_mangles,
    _v088_reverse_pass, _v088_cli_env_pass, _v088_encoded_bare,
    _v088_sse_delta, _v088_pass, _V089_DISCUSS_RE, _V089_DEF_RE,
    _v089_benign_shield, _V089_DECODE_CACHE, _v089_decode_label,
    _v089_decode_label_uncached, _v089_encoded_label_pass,
    _v089_csv_pass, _v089_entropy_pass, _v089_pass,
    _adversarial_redact, _v090_LEET, _v090__leet, _v090_LABEL_WORDS,
    _v090__benign_id, _v090__decode_tok, _v090__is_benign_tok,
    _v090_CHUNK_RE, _v090_CARRIER_WORDS, _v090__chunks, _v090__sep_ok,
    _v090__windows, _v090__joined, _v090__extend_span,
    _v090__shield_spans, _v090_META, _v090_META_DISCUSS,
    _v090_LABEL_RE, _v090__prose_shield_spans, _v090_shield,
    _v090_restore, _v090_VENDOR_RE, _v090__apply_spans,
    _v090_vendor_join_pass, _v090_propagation_pass,
    _v090_label_value_pass, _v090_encoded_pass, _v090_cookie_pass,
    _v090_csv_phrase_pass, _v090_segment_echo_pass, _v090_pre,
    _v090_entropy_pass, _v090_cli_pass, _v090_post, _v090_wrap,
    _V091_FORMAT_RE, _V091_STATUS, _V091_BENIGN_CANDIDATE,
    _V091_LABEL_RE, _V091_TAIL, _V091_CODE_WORDS, _v091_strip,
    _v091_benign_id_tok, _v091_candidate_ok, _V091_LABEL_WINDOW_RE,
    _v091_label_window_pass, _V091_STATUS_SHIELD_RE,
    _V091_CONTEXT_SHIELD_RE, _v091_shield_spans,
    _V092_DISCUSS_SHIELD_RE, _V092_INVISIBLE_RE, _v092_invisible_pass,
    _v091_status_shield, _v091_context_shield, _v091_restore,
    _V092_CHUNK_BENIGN, _v091_chunk_tokens_ok, _v091_chunk_pass,
    _v091_textual_pass, _V091_BENIGN_KEY_SEG, _V091_SECRET_KEY_WORDS,
    _v091_key_is_secret, _v091_key_shaped_secret, _v091_leaf,
    _v091_json, _v091_wrap, _V093_DICT, _V093_LABEL_WORDS,
    _V093_BENIGN_AFTER_LABEL, _V094_LABEL_WORDS, _V094_FUNC_WORDS,
    _v094_discussion_line, _v093_shield, _v093_chunk_shaped,
    _V093_STRONG_CACHE, _v093_chunk_strong,
    _v093_chunk_strong_uncached, _is_code_identifier, _v093_digit_benign,
    _v093_digit_mini_spans, _v093_chunk_pass, _v093_prefix_cookie_pass,
    _v093_wrap_piece, _v093_wrap, _v095_reserve_pass, _ansi_terminal_pass,
    _v096_prose_wrap, _base64,
    _binascii, _html, _unicodedata, _urlparse, _v090_base64,
    _v090_codecs, _v090_html, _v090_unquote)


def redact_secrets(text):
    """Return (redacted_text, replacement_count)."""
    if not isinstance(text, str):
        text = str(text)
    _count = [0]
    def _base(t):
        out, hits = _adversarial_redact(t, _base_redact_secrets)
        _count[0] = hits
        return out
    out = _ansi_terminal_pass(_v096_prose_wrap(text, lambda x: _v093_wrap(x, lambda y: _v091_wrap(y, _base))))
    return out, max(_count[0], out.count("[REDACTED]"))


def _base_redact_secrets(text):
    if not isinstance(text, str):
        text = str(text)
    count = 0
    for pattern, replacement in _SECRET_PATTERNS:
        text, hits = pattern.subn(replacement, text)
        count += hits
    text, hits = _redact_cards_and_basic(text)
    return text, count + hits


_SECRET_FIELD_RE = re.compile(
    r"(?i)^" + _SECRET_KEY + r"$")


def _sanitize(value):
    """Recursively redact every string in a message payload
    (role/name/tool_calls included, not only content).
    Key-aware (Turn 3): a dict field whose name is a secret
    label (api_key, pin, otp, ...) has its whole value
    replaced whatever its type, and dict keys themselves are
    redacted, so {"config": {"api_key": ...}}, {"pin": 482916}
    and a secret used as a key cannot leak verbatim.
    Returns (clean_value, redaction_count)."""
    if isinstance(value, str):
        if len(value) > 12000 and "\n" in value \
                and "```" not in value and "~~~" not in value:
            # Line-wise recipient view for large batches:
            # whole-blob redaction eats benign tails/headers
            # and repeated lines; cache identical lines.
            # Fenced code (v0.10.5) goes whole-blob instead:
            # line-wise redaction loses fence context and the
            # joined chunk pass eats CSS/code lines, while
            # _v093_wrap is fence-aware.
            cache, out, hits = {}, [], 0
            for line in value.split("\n"):
                if line not in cache:
                    cache[line] = redact_secrets(line)
                clean, n = cache[line]
                out.append(clean)
                hits += n
            joined = _v093_chunk_pass("\n".join(out))
            return joined, hits
        return redact_secrets(value)
    if isinstance(value, dict):
        clean, total = {}, 0
        for key, item in value.items():
            clean_key, hits = redact_secrets(str(key))
            total += hits
            if _SECRET_FIELD_RE.match(str(key).strip()):
                clean[clean_key] = "[REDACTED]"
                total += 1
                continue
            clean[clean_key], hits = _sanitize(item)
            total += hits
        return clean, total
    if isinstance(value, (list, tuple)):
        clean, total = [], 0
        for item in value:
            cleaned, hits = _sanitize(item)
            clean.append(cleaned)
            total += hits
        return clean, total
    return value, 0


def estimate_tokens(text):
    """Conservative chars/4 estimate, ceiling. Labelled estimate."""
    return -(-len(text) // 4)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def truncate_tool_output(text, cap=TOOL_OUTPUT_CAP_CHARS):
    """Head+tail truncation with proof of what was omitted.
    Redacts first, so direct callers cannot leak a secret via
    the kept head/tail; the proof hash covers the redacted
    text that actually ships."""
    text = redact_secrets(str(text))[0]
    if len(text) <= cap:
        return text, None
    head = cap // 2
    tail = cap - head
    omitted = len(text) - cap
    marker = (f"\n[... {omitted} chars omitted by compaction; "
              f"original sha256 {_sha(text)} ...]\n")
    return text[:head] + marker + text[-tail:], {
        "original_chars": len(text), "omitted_chars": omitted,
        "sha256": _sha(text)}


def _summarize_turns(turns):
    """Deterministic extractive summary of folded turns."""
    lines = []
    roles = {}
    for turn in turns:
        roles[turn.get("role", "?")] = roles.get(
            turn.get("role", "?"), 0) + 1
    lines.append(
        "Folded turns by role: " + ", ".join(
            f"{role}={count}" for role, count in sorted(roles.items())))
    kept = 0
    for turn in turns:
        content = str(turn.get("content", ""))
        for raw in content.splitlines():
            line = raw.strip()
            if line and _KEY_LINE.search(line) and kept < 60:
                lines.append(f"- [{turn.get('role', '?')}] "
                             f"{line[:240]}")
                kept += 1
    if kept == 0:
        for turn in turns[:10]:
            first = str(turn.get("content", "")).strip().splitlines()
            if first:
                lines.append(f"- [{turn.get('role', '?')}] "
                             f"{first[0][:240]}")
    return "\n".join(lines)


def should_compact(messages, budget_tokens=DEFAULT_BUDGET_TOKENS,
                   threshold=0.85):
    total = sum(estimate_tokens(str(m.get("content", "")))
                for m in messages)
    return total >= budget_tokens * threshold, total


def compact_messages(messages, budget_tokens=DEFAULT_BUDGET_TOKENS,
                     keep_recent=8, force=False):
    """Fold older turns until the estimate fits the budget.

    Returns dict with summary, kept messages, and an honest report.
    Recent turns are never folded; if even they exceed the budget,
    their tool outputs are truncated and that is reported too.
    """
    messages = [dict(m) for m in messages]
    # Turn 2 P1: redact before folding/keeping/truncating, so no
    # output of this function (summary, kept turns, truncated
    # tool output, report) can carry a secret verbatim.
    redactions = 0
    for index, message in enumerate(messages):
        messages[index], hits = _sanitize(message)
        messages[index]["content"] = str(
            messages[index].get("content", ""))
        redactions += hits
    before_chars = sum(len(str(m.get("content", "")))
                       for m in messages)
    before_tokens = estimate_tokens("x" * before_chars)
    needed, _ = should_compact(messages, budget_tokens)
    report = {
        "compacted": False, "budget_tokens": budget_tokens,
        "tokens_before_estimate": before_tokens,
        "chars_before": before_chars, "folded_turns": 0,
        "truncated_tool_outputs": [], "dropped_turns": 0,
        "summary_kind": "extractive-deterministic, no model call",
        "secret_redactions": redactions,
    }
    if not needed and not force:
        report["tokens_after_estimate"] = before_tokens
        report["chars_after"] = before_chars
        return {"summary": None, "messages": messages,
                "report": report}

    # Truncate oversized tool outputs first: cheapest saving,
    # loses the least meaning, and is fully reported.
    for index, message in enumerate(messages):
        if message.get("role") == "tool":
            new, info = truncate_tool_output(
                str(message.get("content", "")))
            if info:
                message["content"] = new
                report["truncated_tool_outputs"].append(
                    {"index": index, **info})

    keep_recent = max(0, min(keep_recent, len(messages)))
    older = messages[:len(messages) - keep_recent] if keep_recent \
        else list(messages)
    recent = messages[len(messages) - keep_recent:] if keep_recent \
        else []
    summary_text = _summarize_turns(older) if older else ""
    # If summary + recent still exceeds budget, fold more of the
    # recent window (oldest first) rather than failing silently.
    while recent and estimate_tokens(summary_text) + sum(
            estimate_tokens(str(m.get("content", "")))
            for m in recent) > budget_tokens:
        older.append(recent.pop(0))
        summary_text = _summarize_turns(older)
    after_chars = len(summary_text) + sum(
        len(str(m.get("content", ""))) for m in recent)
    report.update({
        "compacted": True, "folded_turns": len(older),
        "kept_recent_turns": len(recent),
        "chars_after": after_chars,
        "tokens_after_estimate": estimate_tokens("x" * after_chars),
        "fits_budget": estimate_tokens("x" * after_chars)
        <= budget_tokens,
    })
    summary = None
    if older:
        summary = {
            "role": "system",
            "content": ("[Compaction summary: "
                        f"{len(older)} older turns folded. "
                        "Extractive, no model call.]\n"
                        + summary_text),
            "folded_turns": len(older),
        }
        # v0.9.1 recipient view: re-redact the assembled
        # summary and kept turns; folding must never join
        # fragments into a value the per-turn pass missed
        # (bidi-split alpha values in a large batch).
        summary["content"] = _sanitize(
            _v091_strip(summary["content"]))[0]
        summary["sha256"] = _sha(summary["content"])
    recent = [{**m,
               "role": redact_secrets(
                   _v091_strip(str(m.get("role", "user"))))[0],
               "content": _sanitize(
                   _v091_strip(str(m.get("content", ""))))[0]}
              for m in recent]
    return {"summary": summary, "messages": recent,
            "report": report}


def resume_messages(compacted):
    """Seed conversation from a compaction result. Refuses a
    summary whose hash does not match its text."""
    if not isinstance(compacted, dict):
        raise ValueError("compacted payload must be an object")
    seed = []
    summary = compacted.get("summary")
    if summary is not None:
        content = str(summary.get("content", ""))
        if summary.get("sha256") != _sha(content):
            raise ValueError(
                "compaction summary hash mismatch; refusing resume")
        # Hash verified over the stored text first; the seed
        # itself is redacted so a pre-fix summary cannot smuggle
        # a credential into the resumed session.
        seed.append({"role": "system",
                     "content": _sanitize(
                         _v091_strip(content))[0]})
    for message in compacted.get("messages", []):
        seed.append({
            "role": redact_secrets(
                str(message.get("role", "user")))[0],
            "content": _sanitize(_v091_strip(
                str(message.get("content", ""))))[0]})
    return seed


def _default_extractor(path, text):
    findings = []
    for number, line in enumerate(text.splitlines(), 1):
        if _MARKER.search(line):
            findings.append({
                "path": path, "line": number,
                "quote": line.strip()[:300],
                "kind": "marker"})
    return findings


def multi_pass_audit(corpus, pass_chars=2_000_000,
                     max_files=INGEST_MAX_FILES,
                     max_chars=INGEST_MAX_CHARS, extractor=None):
    """Audit a corpus in passes under honest caps.

    ``corpus`` maps path -> text. Files beyond max_files, or that
    do not fit the remaining max_chars budget, are quarantined
    whole and reported. Findings merge through the evidence gate:
    quote must appear verbatim in the cited source.
    """
    extractor = extractor or _default_extractor
    quarantined = []
    accepted = []
    total_chars = 0
    for path in sorted(corpus):
        text = corpus[path]
        if len(accepted) >= max_files:
            quarantined.append({"path": path,
                                "reason": "over max_files cap",
                                "chars": len(text)})
            continue
        if total_chars + len(text) > max_chars:
            quarantined.append({
                "path": path,
                "reason": "over remaining max_chars budget; "
                          "quarantined whole, not truncated",
                "chars": len(text)})
            continue
        accepted.append(path)
        total_chars += len(text)

    passes = []
    current, current_chars = [], 0
    for path in accepted:
        size = len(corpus[path])
        if current and current_chars + size > pass_chars:
            passes.append(current)
            current, current_chars = [], 0
        current.append(path)
        current_chars += size
    if current:
        passes.append(current)

    findings, rejected, seen = [], [], set()
    for pass_number, paths in enumerate(passes, 1):
        for path in paths:
            for finding in extractor(path, corpus[path]):
                quote = str(finding.get("quote", ""))
                if not quote or quote not in corpus[path]:
                    rejected.append({
                        **finding, "pass": pass_number,
                        "quote": redact_secrets(quote)[0],
                        "reason": "quote not verbatim in source"})
                    continue
                key = (path, quote)
                if key in seen:
                    continue
                seen.add(key)
                findings.append({
                    **finding, "pass": pass_number,
                    "quote": redact_secrets(quote)[0]})
    return {
        "passes": len(passes),
        "pass_files": [len(p) for p in passes],
        "files_accepted": len(accepted),
        "chars_accepted": total_chars,
        "caps": {"max_files": max_files, "max_chars": max_chars,
                 "pass_chars": pass_chars,
                 "context_window_tokens": CONTEXT_WINDOW_TOKENS},
        "quarantined": quarantined,
        "findings": findings,
        "rejected_findings": rejected,
        "evidence_gate": "quote verbatim in cited source, "
                         "deduplicated across passes",
    }


def _read_jsonl(path):
    messages = []
    for line in pathlib.Path(path).read_text(
            encoding="utf-8").splitlines():
        if line.strip():
            messages.append(json.loads(line))
    return messages


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="MotherShip compaction, resume, multi-pass "
                    "audit. Honest caps, no model call.")
    sub = parser.add_subparsers(dest="command", required=True)
    compact = sub.add_parser("compact", help="compact a JSONL "
                             "session (role/content per line)")
    compact.add_argument("session")
    compact.add_argument("--budget-tokens", type=int,
                         default=DEFAULT_BUDGET_TOKENS)
    compact.add_argument("--keep-recent", type=int, default=8)
    compact.add_argument("--force", action="store_true")
    compact.add_argument("--out", default=None)
    resume = sub.add_parser("resume", help="print seed messages "
                            "from a compacted JSON file")
    resume.add_argument("compacted")
    audit = sub.add_parser("audit", help="multi-pass audit a "
                           "folder of text files")
    audit.add_argument("folder")
    audit.add_argument("--pass-chars", type=int, default=2_000_000)
    audit.add_argument("--max-files", type=int,
                       default=INGEST_MAX_FILES)
    audit.add_argument("--max-chars", type=int,
                       default=INGEST_MAX_CHARS)
    args = parser.parse_args(argv)
    try:
        if args.command == "compact":
            result = compact_messages(
                _read_jsonl(args.session),
                budget_tokens=args.budget_tokens,
                keep_recent=args.keep_recent, force=args.force)
            text = json.dumps(result, indent=1)
            if args.out:
                pathlib.Path(args.out).write_text(
                    text, encoding="utf-8", newline="\n")
            print(text)
            return 0 if result["report"].get(
                "fits_budget", True) else 1
        if args.command == "resume":
            payload = json.loads(pathlib.Path(
                args.compacted).read_text(encoding="utf-8"))
            print(json.dumps(resume_messages(payload), indent=1))
            return 0
        corpus = {}
        root = pathlib.Path(args.folder)
        for path in sorted(root.rglob("*")):
            if path.is_file():
                try:
                    corpus[str(path.relative_to(root))] = \
                        path.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    corpus[str(path.relative_to(root))] = ""
        result = multi_pass_audit(
            corpus, pass_chars=args.pass_chars,
            max_files=args.max_files, max_chars=args.max_chars)
        print(json.dumps(result, indent=1))
        return 1 if result["quarantined"] else 0
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
