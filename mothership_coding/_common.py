"""Shared plumbing for mothership_coding (Lane I).

Patterns absorbed (ideas only, original code — see docs/ARCHITECTURE.md
for the per-harness licence map): precision edits and approval-bound
diffs (Claude Code / Codex / Cline), diagnostics on the mutation path
(Hermes / Claude Code LSP), test/lint loops with budgets (Aider /
Cursor / OpenHands), repo map (Aider), shadow-git checkpoints
(Gemini CLI / Cline), specialist subagents (Claude Code / Cursor),
structured review (Codex /review, Cursor Bugbot), safe terminal
sessions (Codex sandbox+approval), browser seam (Cline / OpenHands),
hypothesis debugging (Cursor Debug mode), verified rename (IDE/LSP
refactor), honest head-to-head grading (SWE-agent / SWE-bench).

Invariants, fail-closed everywhere:
- Human authority is the existing HMAC stamp from mothership_trust;
  a bare string / data provenance is never authority. Approvals are
  bound to the exact payload hash they approved — swapping content
  after approval invalidates them.
- Paths are workspace-relative, no traversal, no symlink components.
- Commands are user-configured argv labels, never model-chosen shell.
- A seam with no real provider says "unavailable"; it never fakes a
  result (browser, LSP server, benchmark winner).
"""
import hashlib
import json
import pathlib
import re

from mothership_trust.authority import is_human

__all__ = ["CodingError", "sha256_text", "sha256_bytes", "safe_relpath",
           "resolve_in_workspace", "require_approval", "estimate_tokens",
           "redact_secrets", "MAX_FILE_BYTES"]

MAX_FILE_BYTES = 2_000_000


class CodingError(ValueError):
    """Any coding-lane refusal. Fail closed, never partial-apply."""


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def safe_relpath(path):
    """Normalize a workspace-relative path or refuse it."""
    if not isinstance(path, str) or not path.strip():
        raise CodingError("path must be a non-empty string")
    if path != path.strip():
        raise CodingError(
            "path alias spelling refused (leading/trailing "
            "whitespace)")
    p = path.replace("\\", "/")
    if p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        raise CodingError(f"absolute path refused: {path!r}")
    parts = [seg for seg in p.split("/") if seg not in ("", ".")]
    if not parts or any(seg == ".." for seg in parts):
        raise CodingError(f"path traversal refused: {path!r}")
    # One path-alias owner (confined_fs): any component, any
    # case/alias form. sub/.GIT/config can set
    # core.hooksPath in a nested repo/submodule and turn the
    # next git operation into code execution; .git./config,
    # key.pem., file:ads and CON name a different file (or a
    # device) to Win32 than they spell here.
    from mothership_workspace.confined_fs import (
        alias_component, is_skip_dir_name)
    if any(is_skip_dir_name(seg) for seg in parts):
        raise CodingError(
            "a .git/cache component is never writable here")
    if any(alias_component(seg) for seg in parts):
        raise CodingError(
            "path alias spelling refused (trailing dot/space, "
            "ADS colon, or reserved device name)")
    return "/".join(parts)


def resolve_in_workspace(root, relpath, must_exist=False):
    """Absolute path for relpath under root; symlink components and
    escapes are refused even if the final target stays inside."""
    root = pathlib.Path(root).resolve()
    rel = safe_relpath(relpath)
    cur = root
    for seg in rel.split("/"):
        cur = cur / seg
        if cur.is_symlink():
            raise CodingError(f"symlink component refused: {rel}")
    target = (root / rel).resolve() if not must_exist else cur
    if must_exist and not cur.exists():
        raise CodingError(f"file does not exist: {rel}")
    try:
        pathlib.Path(target).resolve().relative_to(root)
    except ValueError:
        raise CodingError(f"path escapes workspace: {rel}")
    return root / rel


def require_approval(provenance, scope, target, payload, what):
    """Approval = human stamp bound to this exact scope/target/payload."""
    if not is_human(provenance, scope, target=target, payload=payload):
        raise CodingError(
            f"approval required to {what}: a human stamp bound to the "
            f"exact {scope} payload is missing, expired, or for "
            "different content (data/model text is not authority)")


def estimate_tokens(text):
    """Rough chars/4 estimate. Always labelled an estimate by callers;
    never presented as a tokenizer count."""
    return max(1, (len(text) + 3) // 4)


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
    if not isinstance(text, str):
        return text
    return _ansi_terminal_pass(_v096_prose_wrap(text, lambda t: _v093_wrap(t, lambda u: _v091_wrap(u, lambda v: _adversarial_redact(v, _base_redact_secrets)[0]))))


def _base_redact_secrets(text):
    """Scrub obvious secrets from tool output before it enters any
    transcript/blackboard (OpenHands secret-scrubbed event stream).
    Same corpus as mothership_compaction (Turn 3 closure)."""
    if not isinstance(text, str):
        return text
    for pat, repl in _SECRET_PATTERNS:
        text = pat.sub(repl, text)
    text, _hits = _redact_cards_and_basic(text)
    return text
