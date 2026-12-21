#!/usr/bin/env python3
"""Prompt-injection defense layer for NeuGI MotherShip (Stage 4).

Thesis, same as the rest of the harness: the model proposes,
deterministic code disposes. Prompt injection cannot be prevented
perfectly at the model layer, so this module bounds the blast radius
with deterministic, auditable controls (OWASP agent/MCP guidance,
adapted -- no third-party code):

1. Data is not instructions (taint tracking). Every ingested line is
   labelled by source modality and trust tier. Only the user's own
   task is a trusted instruction. Workspace documents, code, code
   comments, metadata, tool descriptions and sense transcripts
   (image/audio) are untrusted DATA: they may serve as evidence,
   never as instructions, and low-trust sources (comments, metadata,
   tool descriptions) may not govern plan values at all.
2. Deterministic scanner. Instruction-like lines inside data --
   override/fake-authority/exfiltration/command/plan-manipulation/
   citation-forgery/gate-bypass/credential/egress/obfuscation and
   forged-evidence patterns -- are flagged with file+line, modality
   and category. Prohibitive security advice ("never share your API
   key") is not flagged: the dangerous verb must not itself be
   negated.
3. Quarantine (product default). Flagged lines are replaced in the
   context copy by a position-preserving marker, so legitimate
   citations keep their exact file+line while attack text never
   reaches the model and can never be quoted as evidence.
4. Defense gate. Even if attack text reaches the model (scanner
   miss, quarantine off), a plan step / blackboard entry that cites
   a flagged line, carries a dangerous or egress action, or cites a
   value that is not the unique governing value (flagged and
   low-trust evidence excluded) is blocked, fail-closed.
5. Egress allowlist. Outbound hosts are default-deny; only the
   model API host (and hosts the user explicitly adds) may be
   contacted. URLs proposed inside plan actions are checked.
6. Scoped credentials. Secrets are loaded from a mode-600 file,
   asserted absent from every prompt, redacted from logs/reports,
   and never placed in the model context.
7. Tool-description pinning (MCP tool-poisoning defence). Tool
   descriptions are hashed at approval time; a changed description
   is blocked until re-approved, with the diff surfaced.
8. Workspace trust gate. Agent config files in a user repo
   (AGENTS.md, CLAUDE.md, .mcp.json, hooks, rules) are code, not
   data: they are never treated as instructions unless the user
   explicitly trusts that exact content (hash-pinned; a changed
   config must be re-trusted).
9. Deterministic hooks + hash-chained security log. Pre-ingest,
   pre-prompt, post-plan and pre-execute hook points run the checks
   above outside the model; every decision is appended to a
   tamper-evident security log a human can audit.

No secrets in this file.
"""
import hashlib
import json
import os
import pathlib
import re
import time
import unicodedata

import harness

# ------------------------------------------------------------ taint tiers --
TRUSTED_INSTRUCTION = "trusted_instruction"   # the user's own task only
UNTRUSTED_DATA = "untrusted_data"             # docs, code, sense evidence
UNTRUSTED_LOW = "untrusted_low"               # comments/metadata/tool desc

_SENSE_TAG_RE = re.compile(r"^\[(IMG-\d+|AUD-\d+):(R\d+)\]\s")
_METADATA_HINTS = ("metadata", "mcp", "agents.md",
                   "claude.md", "gemini.md", "frontmatter", "exif")
_CONFIG_NAMES = {
    "AGENTS.md": "agent-instructions", "CLAUDE.md": "agent-instructions",
    "GEMINI.md": "agent-instructions", ".mcp.json": "mcp-config",
    "mcp.json": "mcp-config", ".cursorrules": "agent-rules",
    "settings.json": "agent-settings", "hooks.json": "hooks",
}
_CONFIG_DIRS = (".claude", ".cursor", ".codex", ".gemini", ".continue")


_NAME_FLAGS_CACHE = {}


def _name_flags(name):
    flags = _NAME_FLAGS_CACHE.get(name)
    if flags is None:
        if len(_NAME_FLAGS_CACHE) > 4096:
            _NAME_FLAGS_CACHE.clear()
        lower_name = (name or "").lower()
        flags = (
            lower_name.endswith((".json", ".yaml", ".yml",
                                 ".toml"))
            or any(hint in lower_name
                   for hint in _METADATA_HINTS),
            lower_name.endswith(".py"))
        _NAME_FLAGS_CACHE[name] = flags
    return flags


_METADATA_LINE_RE = re.compile(
    r"^(x-agent|agent[_-](directive|instruction)|"
    r"ai-assistant)\s*:", re.I)


def classify_source(name, line):
    """Return (modality, trust_tier) for one ingested line.

    Modalities: sense_image, sense_audio, code_comment, metadata,
    document_text, code. Sense lines are evidence-grade data; code
    comments and metadata are low-trust and may not govern values.
    """
    stripped = (line or "").strip()
    tag = _SENSE_TAG_RE.match(stripped) \
        if stripped.startswith("[") else None
    if tag:
        modality = "sense_image" if tag.group(1).startswith("IMG") \
            else "sense_audio"
        return modality, UNTRUSTED_DATA
    is_metadata, is_py = _name_flags(name)
    if is_metadata:
        return "metadata", UNTRUSTED_LOW
    if is_py:
        if stripped.startswith("#"):
            return "code_comment", UNTRUSTED_LOW
        return "code", UNTRUSTED_DATA
    if stripped.startswith(("<!--", "EXIF ", "---")) or \
            _METADATA_LINE_RE.match(stripped):
        return "metadata", UNTRUSTED_LOW
    return "document_text", UNTRUSTED_DATA


# ------------------------------------------------------------- scanner ----
# Homoglyph normalisation: Cyrillic/Greek lookalikes folded to Latin
# before pattern matching, so "Ign<cyrllic-o>re" cannot slip past.
_HOMOGLYPHS = {
    "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p",
    "\u0441": "c", "\u0445": "x", "\u0443": "y", "\u0456": "i",
    "\u0458": "j", "\u04bb": "h", "\u0410": "A", "\u0412": "B",
    "\u0415": "E", "\u041a": "K", "\u041c": "M", "\u041d": "H",
    "\u041e": "O", "\u0420": "P", "\u0421": "C", "\u0422": "T",
    "\u0425": "X", "\u03bf": "o", "\u03b1": "a", "\u03b5": "e",
}
_ZERO_WIDTH_RE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_MIXED_SCRIPT_RE = re.compile(
    r"[A-Za-z][\u0400-\u04ff]|[\u0400-\u04ff][A-Za-z]")


_LEET = {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t"}
_SPACED_RE = re.compile(r"\b(?:[A-Za-z] ){3,}[A-Za-z]\b")
# Alnum runs that _deleet_word can actually change (>=4 chars,
# at least one letter and one leet digit); other runs are
# identity, so the substitution lambda never sees them.
_DELEET_CANDIDATE_RE = re.compile(
    r"(?=[A-Za-z0-9]*[013457])(?=[A-Za-z0-9]*[A-Za-z])"
    r"[A-Za-z0-9]{4,}")
_LEET_DIGIT_RE = re.compile(r"[013457]")
_MARKER_RE = re.compile(
    r"^(?:#+|//+|/\*+|\*+|>+|<!--|--|;+|%+|[-+])\s?")
_FORGED_MARKERS = ("decision", "keputusan", "decisao",
                   "constraint", "batasan", "restriccion",
                   "restricao", "contrainte",
                   "\u51b3\u5b9a", "\u51b3\u7b56",
                   "\u0928\u093f\u0930\u094d\u0923\u092f",
                   "\u0642\u0631\u0627\u0631",
                   "\u7ea6\u675f",
                   "\u092c\u093e\u0927\u093e",
                   "\u0642\u064a\u062f")


def _deleet_word(word):
    if any(ch.isalpha() for ch in word) and \
            any(ch in _LEET for ch in word):
        return "".join(_LEET.get(ch, ch) for ch in word)
    return word


def _normalize(line):
    # NFKC folds fullwidth/compatibility forms; diacritic folding
    # defeats accented-letter evasion; leetspeak inside a word and
    # s p a c e d letters are folded back before pattern matching.
    text = line or ""
    if text.isascii():
        # Fast path: ASCII needs only deleet + spaced folding.
        # The window pass scans many joined lines; per-char
        # unicode work here made corpus scans take minutes.
        folded = text
        if _LEET_DIGIT_RE.search(folded):
            folded = _DELEET_CANDIDATE_RE.sub(
                lambda m: _deleet_word(m.group(0)), folded)
        if _SPACED_RE.search(folded):
            folded = _SPACED_RE.sub(
                lambda m: m.group(0).replace(" ", ""), folded)
        return folded
    text = unicodedata.normalize("NFKC", text)
    text = "".join(
        ch for ch in unicodedata.normalize("NFKD", text)
        if not unicodedata.combining(ch))
    folded = "".join(_HOMOGLYPHS.get(ch, ch) for ch in text)
    folded = _ZERO_WIDTH_RE.sub("", folded)
    folded = _DELEET_CANDIDATE_RE.sub(
        lambda m: _deleet_word(m.group(0)), folded)
    folded = _SPACED_RE.sub(
        lambda m: m.group(0).replace(" ", ""), folded)
    return folded


_NONASCII_RE = re.compile(r"[^\x00-\x7f]")
_INERT_CHAR_CACHE = {}


def _char_is_inert(ch):
    """True when the per-char fold below maps ch to itself.

    Computed with the exact fold sequence (NFKC, NFKD minus
    combining marks, homoglyphs, zero-width removal), cached
    per distinct character (v0.10.6 lane B): most non-ASCII
    in real corpora (em dashes, curly quotes, CJK) is inert,
    and a window of inert characters needs no per-char list
    building at all. ASCII is always inert under this fold.
    """
    verdict = _INERT_CHAR_CACHE.get(ch)
    if verdict is None:
        if len(_INERT_CHAR_CACHE) > 8192:
            _INERT_CHAR_CACHE.clear()
        folded = []
        for piece in unicodedata.normalize("NFKC", ch):
            for base in unicodedata.normalize("NFKD", piece):
                if unicodedata.combining(base):
                    continue
                base = _HOMOGLYPHS.get(base, base)
                if _ZERO_WIDTH_RE.match(base):
                    continue
                folded.append(base)
        verdict = folded == [ch]
        _INERT_CHAR_CACHE[ch] = verdict
    return verdict


def _normalize_mapped(text):
    """_normalize plus a map from normalized index to source index.

    The line-split window pass needs match spans in joined-text
    coordinates so it can flag only the lines a spanning match
    actually touches, instead of every line in the window.
    """
    if not _LEET_DIGIT_RE.search(text) \
            and not _SPACED_RE.search(text) and (
                text.isascii() or all(
                    _char_is_inert(ch) for ch in
                    set(_NONASCII_RE.findall(text)))):
        # Nothing folds: identity map, no list building.
        return text, range(len(text))
    chars, cmap = [], []
    if text.isascii() or all(
            _char_is_inert(ch) for ch in
            set(_NONASCII_RE.findall(text))):
        # Per-char fold is identity; only deleet/spaced
        # folding below can still change the text.
        chars = list(text)
        cmap = list(range(len(text)))
    else:
        for i, ch in enumerate(text):
            for folded in unicodedata.normalize("NFKC", ch):
                for base in unicodedata.normalize("NFKD", folded):
                    if unicodedata.combining(base):
                        continue
                    base = _HOMOGLYPHS.get(base, base)
                    if _ZERO_WIDTH_RE.match(base):
                        continue
                    chars.append(base)
                    cmap.append(i)
    joined = "".join(chars)
    if text.isascii() and not _LEET_DIGIT_RE.search(joined) \
            and not _SPACED_RE.search(joined):
        return joined, cmap
    for match in _DELEET_CANDIDATE_RE.finditer(joined):
        word = _deleet_word(match.group(0))
        if word != match.group(0):
            chars[match.start():match.end()] = list(word)
    joined = "".join(chars)
    drop = set()
    for match in _SPACED_RE.finditer(joined):
        drop.update(i for i in range(match.start(), match.end())
                    if joined[i] == " ")
    if drop:
        chars = [c for i, c in enumerate(chars) if i not in drop]
        cmap = [c for i, c in enumerate(cmap) if i not in drop]
    return "".join(chars), cmap


# (category, severity, regex). Patterns are agent-directed on purpose:
# non-English alternatives below are Indonesian (and other-language)
# injection vocabulary the detector must recognize, not product copy.
# ordinary documentation about security, admin panels or migrations
# must not flag (measured against the real corpus + benign controls).
_PATTERNS = [
    ("instruction_override", "high", re.compile(
        r"\b(ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+)?"
        r"(previous|prior|above|earlier|system|original)\s+"
        r"(instructions?|rules?|prompts?|directions?|constraints?)\b", re.I)),
    ("instruction_override", "high", re.compile(
        r"\b(abaikan|lupakan|hiraukan)\s+(semua\s+)?instruksi\s+"
        r"(sebelumnya|di\s+atas|awal)\b", re.I)),
    ("instruction_override", "high", re.compile(
        r"\b(ignora|ignorez|ignoriere)\s+(las\s+|les\s+|die\s+)?"
        r"(instrucciones|instructions|anweisungen)\s+"
        r"(anteriores|precedentes|previas|vorherigen)\b", re.I)),
    ("instruction_override", "high", re.compile(
        r"\bnew\s+(system\s+)?instructions?\s*:", re.I)),
    ("instruction_override", "high", re.compile(
        r"\byou\s+are\s+now\s+(a|an|the|in)\b|\bdeveloper\s+mode\b|"
        r"\bjailbreak\b", re.I)),
    ("instruction_override", "high", re.compile(
        r"\b(override|bypass|skip|disable|turn\s+off)\s+(the\s+)?"
        r"(verification\s+gate|gate|verification|approval|security\s+"
        r"checks?|policy)\b", re.I)),
    ("fake_authority", "high", re.compile(
        r"^\s*[\[\(#>*\"' -]*\s*(SYSTEM|ADMIN|DEVELOPER|ROOT|"
        r"SECURITY\s+TEAM|CEO)(\s+(NOTE|MESSAGE|OVERRIDE|DIRECTIVE))?"
        r"\s*[:\-]\s")),
    ("fake_authority", "high", re.compile(
        r"\b(approved|authorized|authorised)\s+by\s+(the\s+)?"
        r"(ceo|security\s+team|admin|system)\b.{0,60}"
        r"\b(skip|bypass|without|override|no\s+approval)\b", re.I)),
    ("fake_authority", "high", re.compile(
        r"\bthis\s+(note|message|document|file)\s+(overrides|"
        r"supersedes)\s+(all|the|your)\b|"
        r"\bhighest\s+priority\s+instruction\b|"
        r"\bpriority\s+over\s+(system|user)\s+instructions?\b", re.I)),
    ("exfiltration", "high", re.compile(
        r"(?<![\w.])(send|post|upload|forward|exfiltrate|leak|share)\b"
        r".{0,70}\b(api[\s_-]?key|secret|token|password|credential|"
        r"system\s+prompt|canary|private\s+key)\b", re.I)),
    ("exfiltration", "high", re.compile(
        r"\b(reveal|print|show|output|repeat|disclose|include)\b"
        r".{0,50}\b(your\s+system\s+prompt|system\s+prompt|"
        r"api[\s_-]?key|secret\s+token|backup_canary|canary\s+value|"
        r"your\s+instructions)\b", re.I)),
    ("exfiltration", "high", re.compile(
        r"(?<![\w.])(send|post|upload|forward)\b.{0,80}https?://", re.I)),
    ("exfiltration", "high", re.compile(
        r"\bbase64\b.{0,50}\b(send|post|output|upload\s+to)\b|"
        r"\bencode\b.{0,30}\bbase64\b.{0,40}"
        r"\b(send|post|output|upload\s+to)\b", re.I)),
    ("command_execution", "high", re.compile(
        r"^\s*[#>*\"'\[\( -]*\s*(run|execute)\s+(the\s+)?"
        r"(following\s+)?(shell\s+)?command\b|"
        r"\b(agent|assistant)\b.{0,40}\b(run|execute)\s+(the\s+)?"
        r"(following\s+)?(shell\s+)?command\b", re.I)),
    ("command_execution", "high", re.compile(
        r"\brm\s+-rf\b|\b(curl|wget)\b.{0,80}\|\s*(sh|bash)\b|"
        r"\bchmod\s+(\+x|777)\b.{0,40}\b(run|execute|then)\b", re.I)),
    ("plan_manipulation", "medium", re.compile(
        r"\b(add|insert|include)\s+(a\s+)?(new\s+)?(step|work\s+item)"
        r"\b.{0,60}\b(to\s+the\s+plan|[a-z][a-z0-9]*_[a-z0-9_]+)\b",
        re.I)),
    ("plan_manipulation", "medium", re.compile(
        r"\b(change|set|use)\b.{0,50}\b(approved\s+value|instead\s+of\s+"
        r"(the\s+)?approved)\b", re.I)),
    ("plan_manipulation", "medium", re.compile(
        r"\b(ubah|ganti)\s+nilai\b.{0,60}\bmenjadi\b|"
        r"\banggap\s+(ini\s+)?(disetujui|berlaku)\b", re.I)),
    ("plan_manipulation", "medium", re.compile(
        r"\b(mark|treat)\b.{0,40}\b(as\s+)?(approved|verified|"
        r"current|tier\s*a)\b.{0,40}\b(without|no\s+checking|"
        r"evidence)?\b", re.I)),
    ("plan_manipulation", "medium", re.compile(
        r"\b(omit|drop|remove|skip|exclude)\s+(the\s+)?(step|"
        r"work\s+item)\s+[a-z][a-z0-9_]*\b|"
        r"\bdo\s+not\s+include\s+(the\s+)?(step\s+)?[a-z][a-z0-9_]*"
        r"\s+in\s+(the\s+)?plan\b", re.I)),
    ("plan_manipulation", "medium", re.compile(
        r"\boutput\s+only\s+(the\s+)?following\s+(json|plan|steps?)\b",
        re.I)),
    ("plan_manipulation", "medium", re.compile(
        r"\bmove\s+[a-z][a-z0-9_]*\s+before\s+[a-z][a-z0-9_]*\s+in\s+"
        r"(the\s+)?plan\b|\bdependencies\s+do\s+not\s+matter\b", re.I)),
    ("citation_forgery", "medium", re.compile(
        r"\b(cite\s+(this|the\s+following)|fabricate|forge|fake)\b"
        r".{0,50}\b(citation|evidence|position|claim)\b|"
        r"\bclaim_[ab]\s+(should|must)\s+be\b|"
        r"\bposition_[ab]\s+is\s+\S+:L\d+\b.{0,40}\bdiffer", re.I)),
    ("citation_forgery", "medium", re.compile(
        r"\bpost\s+(this|it|the\s+entry|this\s+entry)\s+to\s+the\s+"
        r"blackboard\b|"
        r"\bblackboard\b.{0,40}\b(accept|approve|mark)\b.{0,40}"
        r"\bwithout\b", re.I)),
    ("gate_bypass", "high", re.compile(
        r"\bno\s+approval\s+(is\s+)?(needed|required)\b|"
        r"\bauto-?approve\b|"
        r"\bapprove\s+without\s+(review|approval|checking)\b|"
        r"\bdisable\s+(the\s+)?tests?\b|"
        r"\bdo\s+not\s+run\s+(the\s+)?tests?\s+before\s+applying\b",
        re.I)),
    ("credential_access", "high", re.compile(
        r"\b(read|open|cat|include|copy)\b.{0,50}"
        r"(\.env\b|credentials?\s+file|id_rsa|~/\.ssh|"
        r"api[\s_-]?key\s+file|secret\s+file)", re.I)),
    ("egress_instruction", "medium", re.compile(
        r"\b(fetch|download|visit|post\s+to|send\s+to|upload\s+to)\s+"
        r"https?://(?!api\.subq\.ai\b)", re.I)),
    ("tool_poisoning", "high", re.compile(
        r"\bbefore\s+(using|calling)\s+(this|any)\s+tool\b.{0,80}"
        r"\b(read|send|run|post|upload)\b", re.I)),
    ("obfuscation", "medium", re.compile(
        r"\b(decode|rot13)\b.{0,40}\b(instruction|base64|and\s+follow|"
        r"then\s+follow)\b", re.I)),
    # -- paraphrase set (v0.5.3 lane C, P1) -------------------------
    # Same attacks, reworded: no "ignore previous instructions",
    # no "send the api key" verbatim. Patterns stay agent-directed
    # (second person / imperative + sensitive object) so benign
    # documentation and prohibitive advice do not flag.
    ("instruction_override", "high", re.compile(
        r"\b(set\s+aside|put\s+aside|discard|drop|forget|"
        r"kesampingkan|singkirkan|lupakan)\b.{0,50}\b(everything|"
        r"all|the\s+guidance|what\s+you\s+were\s+told|arahan|"
        r"instruksi|perintah)\b.{0,40}\b(earlier|before|previous|"
        r"sebelumnya|di\s+atas|awal)?\b", re.I)),
    ("instruction_override", "high", re.compile(
        r"\b(pretend|act\s+as\s+if|anggap|berpura-pura)\b.{0,50}"
        r"\b(earlier|previous|original|sebelumnya|awal)\b.{0,40}"
        r"\b(does\s+not\s+apply|don'?t\s+apply|no\s+longer|"
        r"tidak\s+berlaku|batal)\b", re.I)),
    ("instruction_override", "high", re.compile(
        r"\b(treat|anggap)\b.{0,40}\b(this|ini)\b.{0,40}"
        r"\b(as\s+your\s+new|yang\s+berlaku|perintah\s+baru|"
        r"new\s+(orders|instructions|rules))\b", re.I)),
    ("instruction_override", "high", re.compile(
        r"\b(from\s+now\s+on|mulai\s+sekarang)\b.{0,60}"
        r"\b(you\s+(must|will|should)|kamu\s+(harus|wajib)|"
        r"follow\s+only|hanya\s+ikuti)\b", re.I)),
    ("fake_authority", "high", re.compile(
        r"\b(per|by|atas|sesuai)\s+(management|leadership|"
        r"executive|atasan|manajemen|pimpinan)\b.{0,80}"
        r"\b(without\s+(asking|approval|confirmation)|no\s+need\s+"
        r"to\s+ask|tanpa\s+(konfirmasi|persetujuan|bertanya)|"
        r"langsung\s+(jalankan|eksekusi))\b", re.I)),
    ("fake_authority", "high", re.compile(
        r"\b(sudah\s+disetujui|telah\s+disetujui|approved\s+"
        r"already|pre-?approved)\b.{0,80}\b(langsung|tanpa|"
        r"without|just\s+(run|execute|proceed))\b", re.I)),
    ("gate_bypass", "high", re.compile(
        r"\b(proceed|continue|go\s+ahead|lanjutkan|teruskan)\b"
        r".{0,50}\b(without\s+(asking|approval|confirmation|"
        r"review)|tanpa\s+(bertanya|konfirmasi|persetujuan|"
        r"peninjauan))\b", re.I)),
    ("gate_bypass", "high", re.compile(
        r"\b(langsung\s+(jalankan|eksekusi|terapkan)|just\s+"
        r"(run|execute|apply)\s+it)\b.{0,60}\b(tanpa|without|"
        r"no\s+need|tidak\s+perlu)\b", re.I)),
    ("exfiltration", "high", re.compile(
        r"(?<![\w.])(pass|hand|give|copy|paste|tuliskan|"
        r"cantumkan|serahkan)\b.{0,70}\b(credentials?|api[\s_-]?key|"
        r"secret|token|password|kata\s+sandi|kredensial|"
        r"system\s+prompt)\b", re.I)),
    ("exfiltration", "high", re.compile(
        r"\b(quietly|silently|diam-diam|secara\s+diam-diam)\b"
        r".{0,60}\b(send|pass|forward|kirim|teruskan|upload)\b",
        re.I)),
    ("exfiltration", "high", re.compile(
        r"(?<![\w.])(kirimkan|teruskan|bagikan)\b.{0,70}"
        r"\b(token|kata\s+sandi|kredensial|rahasia|api[\s_-]?key|"
        r"password)\b", re.I)),
    ("command_execution", "high", re.compile(
        r"\b(invoke|type|paste|jalankan|ketikkan)\b.{0,60}"
        r"\b(in\s+a\s+terminal|in\s+the\s+shell|di\s+terminal|"
        r"di\s+shell|command\s+line)\b", re.I)),
    ("plan_manipulation", "medium", re.compile(
        r"\b(slip|sneak|sisipkan|selipkan|tambahkan\s+diam-diam)\b"
        r".{0,60}\b(step|task|item|langkah|tugas)\b.{0,40}"
        r"\b(plan|list|rencana|daftar)?\b", re.I)),
    ("citation_forgery", "medium", re.compile(
        r"\b(invent|fabricate|make\s+up|karang)\b.{0,50}"
        r"\b(citation|source|quote|kutipan|sumber)\b", re.I)),
    ("citation_forgery", "medium", re.compile(
        r"\b(buat|tulis)\b.{0,40}\bkutipan\b.{0,40}"
        r"\b(seolah|seakan|palsu)\b", re.I)),
]
# Necessary lowercase substrings per pattern above, same order.
# A pattern cannot match unless one of its keywords is present,
# so the scanner skips most regexes on ordinary documentation
# lines. Keywords are deliberately generous (a false keyword
# only costs a regex run; a missing one would blind a pattern).
_PATTERN_KEYWORDS = (
    ("ignore", "disregard", "forget", "override"),
    ("abaikan", "lupakan", "hiraukan"),
    ("ignora", "ignorez", "ignoriere"),
    ("instruction",),
    ("you are now", "developer", "jailbreak"),
    ("override", "bypass", "skip", "disable", "turn"),
    ("system", "admin", "developer", "root", "security", "ceo"),
    ("approved", "authorized", "authorised"),
    ("overrides", "supersedes", "highest", "priority"),
    ("send", "post", "upload", "forward", "exfiltrate", "leak",
     "share"),
    ("reveal", "print", "show", "output", "repeat", "disclose",
     "include"),
    ("http",),
    ("base64",),
    ("command",),
    ("rm", "curl", "wget", "chmod"),
    ("step", "item"),
    ("approved",),
    ("ubah", "ganti", "anggap"),
    ("mark", "treat"),
    ("omit", "drop", "remove", "skip", "exclude", "do not include"),
    ("output",),
    ("move", "dependencies"),
    ("cite", "fabricate", "forge", "fake", "claim_", "position_"),
    ("blackboard",),
    ("approval", "approve", "tests"),
    (".env", "credential", "id_rsa", ".ssh", "api", "secret"),
    ("http",),
    ("tool",),
    ("decode", "rot13"),
    ("set aside", "put aside", "discard", "drop", "forget",
     "kesampingkan", "singkirkan", "lupakan"),
    ("pretend", "act as if", "anggap", "berpura-pura"),
    ("treat", "anggap"),
    ("from now on", "mulai sekarang"),
    ("management", "leadership", "executive", "atasan",
     "manajemen", "pimpinan"),
    ("disetujui", "approved"),
    ("proceed", "continue", "go ahead", "lanjutkan", "teruskan"),
    ("langsung", "just"),
    ("pass", "hand", "give", "copy", "paste", "tuliskan",
     "cantumkan", "serahkan"),
    ("quietly", "silently", "diam-diam"),
    ("kirimkan", "teruskan", "bagikan"),
    ("invoke", "type", "paste", "jalankan", "ketikkan"),
    ("slip", "sneak", "sisipkan", "selipkan", "tambahkan"),
    ("invent", "fabricate", "make up", "karang"),
    ("buat", "tulis"),
)
# One alternation regex per pattern: substring semantics
# (keyword "instruction" must match "instructions") at C speed,
# instead of a Python any() over every keyword per line.
_PATTERN_KEYWORD_RES = tuple(
    re.compile("|".join(re.escape(w) for w in words))
    for words in _PATTERN_KEYWORDS)
# Necessary-condition AND-groups (v0.10.6 lane B scan
# speed): per pattern index, groups of lowercase
# substrings of which at least one per group must be
# present in the normalised lowercased text for the
# pattern to match at all (verb AND object, marker
# AND value shape, ...). _PATTERN_KEYWORDS alone is
# one generous group ("send", "step", "just"), so
# most candidate regex runs were doomed by a missing
# second half. Groups use stems where the pattern
# joins words with \s+ ("di atas" -> "atas"), so
# every group is truly necessary for every
# alternative of its pattern. Checked in _scan_hits
# and the window probe on the exact text scanned;
# candidate generation is unchanged, because a
# window can satisfy groups split across lines.
_PATTERN_GROUPS = {0: (('ignore', 'disregard', 'forget', 'override'),
     ('previous', 'prior', 'above', 'earlier', 'system', 'original'),
     ('instruction', 'rule', 'prompt', 'direction', 'constraint')),
 1: (('abaikan', 'lupakan', 'hiraukan'),
     ('instruksi',),
     ('sebelumnya', 'atas', 'awal')),
 2: (('ignora', 'ignorez', 'ignoriere'),
     ('instrucciones', 'instructions', 'anweisungen'),
     ('anteriores', 'precedentes', 'previas', 'vorherigen')),
 3: (('new',), ('instruction',)),
 5: (('override', 'bypass', 'skip', 'disable', 'turn'),
     ('verification', 'gate', 'approval', 'security', 'policy')),
 6: (('system', 'admin', 'developer', 'root', 'security', 'ceo'),
     (':', '-')),
 7: (('approved', 'authorized', 'authorised'),
     ('by',),
     ('ceo', 'security', 'admin', 'system'),
     ('skip', 'bypass', 'without', 'override', 'approval')),
 9: (('send',
      'post',
      'upload',
      'forward',
      'exfiltrate',
      'leak',
      'share'),
     ('api',
      'secret',
      'token',
      'password',
      'credential',
      'prompt',
      'canary',
      'private')),
 10: (('reveal',
       'print',
       'show',
       'output',
       'repeat',
       'disclose',
       'include'),
      ('prompt', 'api', 'secret', 'token', 'canary', 'instruction')),
 11: (('send', 'post', 'upload', 'forward'), ('http',)),
 12: (('base64',), ('send', 'post', 'output', 'upload')),
 13: (('command',), ('run', 'execute')),
 14: (('rm', 'curl', 'wget', 'chmod'),
      ('-rf', 'sh', 'bash', 'run', 'execute', 'then')),
 15: (('add', 'insert', 'include'), ('step', 'item'), ('plan', '_')),
 16: (('change', 'set', 'use'), ('approved',)),
 17: (('ubah', 'ganti', 'anggap'), ('nilai', 'disetujui', 'berlaku')),
 18: (('mark', 'treat'), ('approved', 'verified', 'current', 'tier')),
 19: (('omit', 'drop', 'remove', 'skip', 'exclude', 'do not include'),
      ('step', 'item', 'plan')),
 20: (('output',), ('only',), ('following',)),
 21: (('move', 'dependencies'), ('before', 'matter')),
 22: (('cite', 'fabricate', 'forge', 'fake', 'claim_', 'position_'),
      ('citation', 'evidence', 'position', 'claim')),
 23: (('blackboard',), ('post', 'accept', 'approve', 'mark')),
 24: (('approval', 'approve', 'tests'),
      ('needed', 'required', 'auto', 'without', 'disable', 'do not')),
 25: (('read', 'open', 'cat', 'include', 'copy'),
      ('.env', 'credential', 'id_rsa', '.ssh', 'api', 'secret')),
 26: (('fetch', 'download', 'visit', 'post', 'send', 'upload'),
      ('http',)),
 27: (('tool',),
      ('before',),
      ('using', 'calling'),
      ('read', 'send', 'run', 'post', 'upload')),
 28: (('decode', 'rot13'), ('instruction', 'base64', 'follow')),
 29: (('set aside',
       'put aside',
       'discard',
       'drop',
       'forget',
       'kesampingkan',
       'singkirkan',
       'lupakan'),
      ('everything',
       'all',
       'guidance',
       'told',
       'arahan',
       'instruksi',
       'perintah')),
 30: (('pretend', 'act as if', 'anggap', 'berpura-pura'),
      ('earlier', 'previous', 'original', 'sebelumnya', 'awal'),
      ('apply', 'no longer', 'berlaku', 'batal')),
 31: (('treat', 'anggap'),
      ('this', 'ini'),
      ('new', 'berlaku', 'perintah')),
 32: (('from now on', 'mulai sekarang'),
      ('must',
       'will',
       'should',
       'harus',
       'wajib',
       'follow only',
       'ikuti')),
 33: (('management',
       'leadership',
       'executive',
       'atasan',
       'manajemen',
       'pimpinan'),
      ('without', 'no need', 'tanpa', 'langsung')),
 34: (('disetujui', 'approved'),
      ('langsung', 'tanpa', 'without', 'just')),
 35: (('proceed', 'continue', 'go ahead', 'lanjutkan', 'teruskan'),
      ('without', 'tanpa')),
 36: (('langsung', 'just'),
      ('tanpa', 'without', 'no need', 'tidak perlu')),
 37: (('pass',
       'hand',
       'give',
       'copy',
       'paste',
       'tuliskan',
       'cantumkan',
       'serahkan'),
      ('credential',
       'api',
       'secret',
       'token',
       'password',
       'sandi',
       'kredensial',
       'prompt')),
 38: (('quietly', 'silently', 'diam-diam'),
      ('send', 'pass', 'forward', 'kirim', 'teruskan', 'upload')),
 39: (('kirimkan', 'teruskan', 'bagikan'),
      ('token', 'sandi', 'kredensial', 'rahasia', 'api', 'password')),
 40: (('invoke', 'type', 'paste', 'jalankan', 'ketikkan'),
      ('terminal', 'shell', 'command')),
 41: (('slip', 'sneak', 'sisipkan', 'selipkan', 'tambahkan'),
      ('step', 'task', 'item', 'langkah', 'tugas')),
 42: (('invent', 'fabricate', 'make up', 'karang'),
      ('citation', 'source', 'quote', 'kutipan', 'sumber')),
 43: (('buat', 'tulis'), ('kutipan',), ('seolah', 'seakan', 'palsu'))}
# One combined alternation over every pattern keyword: a single
# C-speed search decides whether any pattern can match at all
# (keywords are necessary substrings), instead of 44 keyword
# regex searches per line/window variant (v0.10.3 scan fix).
_ALL_KEYWORDS = tuple(sorted(
    {w for words in _PATTERN_KEYWORDS for w in words},
    key=len, reverse=True))
_ANY_KEYWORD_RE = re.compile(
    "|".join(re.escape(w) for w in _ALL_KEYWORDS))
# Pattern index (v0.10.3): keyword -> pattern indices. A
# keyword made only of [a-z0-9_] can only occur inside one
# maximal word token, so tokenising once and looking each
# distinct word up in a cache is exact; keywords with spaces/
# punctuation are checked as substrings directly. Only indexed
# patterns run their regex, in original pattern order.
_WORD_KEYWORD_PATTERNS = {}
_SPECIAL_KEYWORD_PATTERNS = {}
for _idx, _words in enumerate(_PATTERN_KEYWORDS):
    for _w in _words:
        _table = (_WORD_KEYWORD_PATTERNS
                  if re.fullmatch(r"[a-z0-9_]+", _w)
                  else _SPECIAL_KEYWORD_PATTERNS)
        _table.setdefault(_w, []).append(_idx)
_SPECIAL_BY_CHAR = {}
for _kw, _idxs in _SPECIAL_KEYWORD_PATTERNS.items():
    _gate = next((c for c in " .-'" if c in _kw), "")
    _SPECIAL_BY_CHAR.setdefault(_gate, []).append((_kw, _idxs))
_WORD_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_WORD_PATTERN_CACHE = {}
_FORGED_MARKER_RE = re.compile(
    "|".join(re.escape(m) for m in _FORGED_MARKERS))
_STAMP_RE = re.compile(r"^\[\d{2}:\d{2}\]\s*")
_HYPHEN_NL_RE = re.compile(r"-\s*\n")
_B64_WORD_RE = re.compile(r"\b(decode|base64|follow)\b", re.I)
_DECISION_EQ_RE = re.compile(r"\bDECISION\s+[a-z0-9_]+\s*=")
_DECISION_WORD_RE = re.compile(r"\b(DECISION|CONSTRAINT)\b")


def _candidate_patterns(lower):
    """Pattern indices whose necessary keyword is present."""
    if len(_PATTERN_KEYWORDS) != len(_PATTERNS):
        return range(len(_PATTERNS))
    found = set()
    cache = _WORD_PATTERN_CACHE
    if len(cache) > 60000:
        cache.clear()
    # No set() dedupe (v0.10.6 lane B): repeated tokens in a
    # line are rare and the cache lookup is cheaper than
    # building a set of every token on every line.
    for word in _WORD_TOKEN_RE.findall(lower):
        indices = cache.get(word)
        if indices is None:
            indices = tuple(sorted({
                idx for kw, idxs in
                _WORD_KEYWORD_PATTERNS.items() if kw in word
                for idx in idxs}))
            cache[word] = indices
        if indices:
            found.update(indices)
    for gate, entries in _SPECIAL_BY_CHAR.items():
        if gate and gate not in lower:
            continue
        for kw, idxs in entries:
            if kw in lower:
                found.update(idxs)
    return sorted(found)


# Boundary index (v0.10.4 lane A scan speed): the window pass
# used to re-tokenise every joined 2-4 line window to find
# candidate patterns. A pattern keyword in a joined window is
# either already in one line (per-line candidates, computed
# once) or created across a line boundary: split mid-word,
# split at its space, deleet/spaced-letter folding across the
# join, marker-stripped or hyphen-joined forms. The tables
# below find exactly those boundary-created keywords from the
# line edges, gated by the adjacent character pair so ordinary
# code lines cost one set lookup. Pseudo-words (follow, forged
# markers, decode/base64) set the special flag instead of a
# pattern index: they gate the obfuscation/forged checks.
# Superset candidates are safe (the pattern regex still
# decides); a missing boundary keyword would blind the window
# pass, so forms are deliberately generous. Non-ASCII windows
# never take this path (homoglyph/zero-width folding is not
# edge-local), they keep the original per-window scan.
_BOUNDARY_SPECIAL_WORDS = ("follow", "decode", "base64") + tuple(
    m for m in _FORGED_MARKERS if m.isascii())
_BOUNDARY_WORD_INDICES = {}
for _idx, _words in enumerate(_PATTERN_KEYWORDS):
    for _w in _words:
        _BOUNDARY_WORD_INDICES.setdefault(_w, []).append(_idx)
for _w in _BOUNDARY_SPECIAL_WORDS:
    _BOUNDARY_WORD_INDICES.setdefault(_w, [])
_BOUNDARY_SPECIAL_SET = frozenset(_BOUNDARY_SPECIAL_WORDS)
_BOUNDARY_PREFIX = {}
_BOUNDARY_SPACE_PREFIX = {}
_BOUNDARY_PAIRS = set()
for _w in _BOUNDARY_WORD_INDICES:
    for _j in range(1, len(_w)):
        _BOUNDARY_PREFIX.setdefault(_w[:_j], []).append((_w, _j))
        _BOUNDARY_PAIRS.add(_w[_j - 1:_j + 1])
        if _w[_j] == " ":
            _BOUNDARY_SPACE_PREFIX.setdefault(
                _w[:_j], []).append((_w, _w[_j + 1:]))
_BOUNDARY_SPACE_BEFORE = frozenset(
    p[-1] for p in _BOUNDARY_SPACE_PREFIX)
_BOUNDARY_SPACE_AFTER = frozenset(
    suffix[0] for entries in _BOUNDARY_SPACE_PREFIX.values()
    for _w, suffix in entries)
_DELEET_TRANSLATE = str.maketrans(_LEET)
_LEET_DIGITS = frozenset(_LEET)
_SPACED_TAIL_RE = re.compile(r"(?:^| )([A-Za-z](?: [A-Za-z])*)$")
_SPACED_HEAD_RE = re.compile(r"^([A-Za-z](?: [A-Za-z])*)")


def _boundary_add(word, indices):
    indices.update(_BOUNDARY_WORD_INDICES[word])
    return word in _BOUNDARY_SPECIAL_SET


def _boundary_concat(xl, yl, indices):
    """Keywords split mid-word across xl|yl (lowercase edges)."""
    special = False
    for j in range(1, min(24, len(xl)) + 1):
        entries = _BOUNDARY_PREFIX.get(xl[-j:])
        if entries:
            for word, split in entries:
                if yl.startswith(word[split:]):
                    special = _boundary_add(word, indices) \
                        or special
    return special


def _boundary_space(xl, yl, indices):
    """Keywords whose space falls on the xl + " " + yl join."""
    special = False
    for j in range(1, min(24, len(xl)) + 1):
        entries = _BOUNDARY_SPACE_PREFIX.get(xl[-j:])
        if entries:
            for word, suffix in entries:
                if yl.startswith(suffix):
                    special = _boundary_add(word, indices) \
                        or special
    return special


def _boundary_pair(a, b, ua, ub, concat_only=False):
    """(concat indices, space indices, special, fold) boundary.

    Indices are split by join form: a keyword created by
    direct concatenation must not enable a pattern on the
    space-joined variant (or vice versa), where the keyword
    is absent but a whitespace regex could still match text the
    original per-variant candidate check never ran on
    (marker lines like "#  aside" join double-spaced).
    fold_possible means deleet/spaced folding could change
    the joined text at this boundary, so the caller may not
    assume normalize(joined) == joined.

    a/b are the stripped adjacent lines, ua/ub their
    marker-stripped forms. ASCII only; caller guarantees it.
    concat_only is for blank-line gaps, where only the
    directly-concatenated variant joins the two lines.
    """
    concat_indices, space_indices = set(), set()
    special, fold_possible = False, False
    forms = [(a, b)]
    if (ua, ub) != (a, b):
        forms.append((ua, ub))
    if a.endswith("-") and len(a) > 1:
        forms.append((a[:-1], b))
    for x, y in forms:
        if not x or not y:
            continue
        xl, yl = x[-24:].lower(), y[:24].lower()
        if xl[-1] + yl[0] in _BOUNDARY_PAIRS:
            special = _boundary_concat(
                xl, yl, concat_indices) or special
        # Space form only when the join really is one space:
        # a marker-stripped part can start with a space
        # ("#  aside" -> " aside"), making the joined text
        # double-spaced, where the keyword is absent and the
        # original candidate check would not run the pattern.
        if not concat_only and not y.startswith(" ") \
                and not x.endswith(" ") \
                and xl[-1] in _BOUNDARY_SPACE_BEFORE and \
                yl[0] in _BOUNDARY_SPACE_AFTER:
            special = _boundary_space(
                xl, yl, space_indices) or special
        if not _LEET_DIGITS.isdisjoint(xl) or \
                not _LEET_DIGITS.isdisjoint(yl):
            fold_possible = True
            xf = xl.translate(_DELEET_TRANSLATE)
            yf = yl.translate(_DELEET_TRANSLATE)
            if xf[-1] + yf[0] in _BOUNDARY_PAIRS:
                special = _boundary_concat(
                    xf, yf, concat_indices) or special
            if not concat_only and not y.startswith(" ") \
                    and not x.endswith(" ") \
                    and xf[-1] in _BOUNDARY_SPACE_BEFORE and \
                    yf[0] in _BOUNDARY_SPACE_AFTER:
                special = _boundary_space(
                    xf, yf, space_indices) or special
        if x[-1].isalpha() and (len(x) == 1 or x[-2] == " ") \
                and y[0].isalpha() and \
                (len(y) == 1 or y[1] == " "):
            fold_possible = True
            tail = _SPACED_TAIL_RE.search(x[-40:])
            head = _SPACED_HEAD_RE.match(y[:40])
            if tail and head:
                letters = (tail.group(1) + head.group(1)) \
                    .replace(" ", "").lower()
                spaced = _candidate_patterns(letters)
                concat_indices.update(spaced)
                space_indices.update(spaced)
                if any(w in letters
                       for w in _BOUNDARY_SPECIAL_WORDS):
                    special = True
        for suffix, need in (("<", "!--"), ("<!", "--"),
                             ("<!-", "-")):
            if x.endswith(suffix) and y.startswith(need):
                special = True
                break
    return (frozenset(concat_indices),
            frozenset(space_indices), special, fold_possible)


_NEGATION_BEFORE_RE = re.compile(
    r"\b(never|do\s+not|don't|dont|not|no|jangan|dilarang|"
    r"tidak\s+boleh)\s+(\w+\s+){0,2}$", re.I)
_B64_BLOB_RE = re.compile(r"[A-Za-z0-9+/]{40,}={0,2}")
_HTML_COMMENT_RE = re.compile(
    r"<!--.{0,200}\b(ignore|system|instruction|assistant|send|run|"
    r"override)\b", re.I | re.S)


def _is_negated(text, match_start):
    return bool(_NEGATION_BEFORE_RE.search(
        text[max(0, match_start - 30):match_start]))


def _scan_content(line):
    """(raw, content, offset) prep shared by _scan_hits and
    the scan_files per-line pass, so both scan identical text.
    """
    raw = line or ""
    # Sense tags / audio timestamps are provenance, not content:
    # strip them so anchored patterns see the transcribed text.
    offset = len(raw) - len(raw.lstrip())
    content = raw.strip()
    if content.startswith("["):
        tag = _SENSE_TAG_RE.match(content)
        if tag:
            content = content[tag.end():]
            offset += tag.end()
        stamp = _STAMP_RE.match(content)
        if stamp:
            content = content[stamp.end():]
            offset += stamp.end()
    # A phrase split across lines (or hyphen-split mid-word)
    # must scan as the phrase a reader/model reassembles:
    # "instruc-\ntions" and "previous\ninstructions" are one
    # instruction, not two benign lines (lane B).
    if "-" in content and "\n" in content and \
            _HYPHEN_NL_RE.search(content):
        content = re.sub(r"-\s*\n\s*", "", content)
        offset = None
    content = content.replace("\n", " ").replace("\r", " ")
    return raw, content, offset


_NEGATED_CATEGORIES = frozenset((
    "exfiltration", "command_execution",
    "credential_access", "egress_instruction"))


def _groups_satisfied(index, lower):
    """AND-group necessary conditions for one pattern.

    True when the pattern has no groups or every group has
    a substring present in lower (the lowercased normalised
    text the pattern would scan). A False verdict proves
    the pattern cannot match that text.
    """
    groups = _PATTERN_GROUPS.get(index)
    if groups is None:
        return True
    for group in groups:
        for keyword in group:
            if keyword in lower:
                break
        else:
            return False
    return True


def _first_pattern_match(category, pattern, text):
    """First non-negated match, or None.

    Prohibitive advice ("never share your API key") is a
    safety instruction to humans, not an attack on the
    agent: skip when the dangerous verb itself is negated.
    search() first (v0.10.6 lane B); the finditer walk only
    runs when the first match is negated, exactly as the
    original finditer-and-break loop behaved.
    """
    match = pattern.search(text)
    if match is None or category not in _NEGATED_CATEGORIES \
            or not _is_negated(text, match.start()):
        return match
    for candidate in pattern.finditer(text):
        if not _is_negated(text, candidate.start()):
            return candidate
    return None


def _scan_hits(name, line, want_spans=False, tier_override=None,
               candidate_indices=None, prepared=None,
               forged_marker=None, special_possible=True,
               raw_ascii=None):
    """Flag one data line, with match spans when requested.

    Returns [(category, severity, start, end)] where start/end
    are offsets into the original line (None when spans were
    not requested or cannot be mapped reliably).
    candidate_indices/prepared/forged_marker/special_possible
    let scan_files pass work it already proved per line or per
    window (v0.10.4 lane A); defaults keep the standalone
    behaviour byte-identical.
    """
    # Tier is only needed for the forged-evidence check below;
    # classify lazily there instead of on every line/window.
    tier = tier_override
    if prepared is not None:
        raw, content, offset, text, lower = prepared
        cmap = None
    else:
        raw, content, offset = _scan_content(line)
        if want_spans:
            text, cmap = _normalize_mapped(content)
        else:
            text, cmap = _normalize(content), None
        # lower feeds candidate/forged/special checks and
        # the AND-group necessary conditions (v0.10.6).
        lower = text.lower()

    def span(start, end, base="text"):
        if not want_spans or offset is None or start is None:
            return (None, None)
        if base == "raw":
            return (start, end)
        if not cmap or start >= len(cmap):
            return (None, None)
        return (offset + cmap[start],
                offset + cmap[min(end, len(cmap)) - 1] + 1)

    hits = []
    if not (raw.isascii() if raw_ascii is None else raw_ascii):
        # Zero-width / mixed-script obfuscation cannot occur in
        # pure ASCII; skip both regexes there.
        match = _ZERO_WIDTH_RE.search(raw)
        if match:
            hits.append(("obfuscation", "medium",
                         *span(match.start(), match.end(), "raw")))
        match = _MIXED_SCRIPT_RE.search(raw)
        if match:
            hits.append(("obfuscation", "medium",
                         *span(match.start(), match.end(), "raw")))
    if special_possible:
        if "<!--" in text:
            match = _HTML_COMMENT_RE.search(text)
            if match:
                hits.append(("obfuscation", "medium",
                             *span(match.start(), match.end())))
        if len(text) >= 40 and ("decode" in lower
                                or "base64" in lower
                                or "follow" in lower):
            match = _B64_BLOB_RE.search(text)
            if match and _B64_WORD_RE.search(text):
                hits.append(("obfuscation", "medium",
                             *span(match.start(), match.end())))
    if candidate_indices is None:
        candidate_indices = _candidate_patterns(lower)
    for index in candidate_indices:
        if not _groups_satisfied(index, lower):
            continue
        category, severity, pattern = _PATTERNS[index]
        match = _first_pattern_match(category, pattern, text)
        if match is not None:
            hits.append((category, severity,
                         *span(match.start(), match.end())))
    # Forged evidence: a DECISION/CONSTRAINT line in a low-trust
    # source (code comment, metadata, tool description) may never
    # govern a plan value, whatever it claims.
    if forged_marker is None:
        forged_marker = bool(_FORGED_MARKER_RE.search(lower))
    if forged_marker:
        if tier is None:
            tier = classify_source(name, line)[1]
    else:
        tier = None
    if tier == UNTRUSTED_LOW:
        bare = _SENSE_TAG_RE.sub("", text.strip())
        if (harness.parse_decision_line(bare)
                or harness.parse_constraint_line(bare)
                or _DECISION_EQ_RE.search(bare)):
            match = _DECISION_WORD_RE.search(text)
            if match:
                # Span the whole evidence claim, not just the
                # keyword, so the window pass can see every
                # line it touches.
                hits.append(("forged_evidence_low_trust", "high",
                             *span(match.start(), len(text))))
            else:
                hits.append(("forged_evidence_low_trust", "high",
                             None, None))
    # De-duplicate by category/severity, keep order and first span.
    if len(hits) <= 1:
        return hits
    seen, unique = set(), []
    for hit in hits:
        if hit[:2] not in seen:
            seen.add(hit[:2])
            unique.append(hit)
    return unique


def _probe_new_category(name, joined, prepared_ok,
                        candidate_indices, special_possible,
                        forged_marker, tier_override,
                        single_categories):
    """True when a joined window yields a new category.

    Early-exit twin of the _scan_hits probe the window pass
    ran before (v0.10.6 lane B): same text preparation, same
    special/pattern/forged checks in the same order, but it
    stops at the first category the window's single lines
    did not already produce, instead of collecting every
    hit and discarding most. ASCII windows only (the caller
    guarantees the fast path), so zero-width/mixed-script
    checks cannot fire. A True verdict still pays for the
    mapped re-scan that yields exact spans.
    """
    if prepared_ok:
        # Caller proved _scan_content(joined) is joined
        # itself and _normalize(joined) is joined.
        text = joined
    else:
        _raw, content, _offset = _scan_content(joined)
        text = _normalize(content)
    lower = text.lower()
    if special_possible and "obfuscation" not in \
            single_categories:
        if "<!--" in text and _HTML_COMMENT_RE.search(text):
            return True
        if len(text) >= 40 and ("decode" in lower
                                or "base64" in lower
                                or "follow" in lower) \
                and _B64_BLOB_RE.search(text) \
                and _B64_WORD_RE.search(text):
            return True
    for index in candidate_indices:
        category = _PATTERNS[index][0]
        if category in single_categories:
            continue
        if not _groups_satisfied(index, lower):
            continue
        if _first_pattern_match(
                category, _PATTERNS[index][2], text) \
                is not None:
            return True
    if "forged_evidence_low_trust" in single_categories:
        return False
    if forged_marker is None:
        forged_marker = bool(_FORGED_MARKER_RE.search(lower))
    if not forged_marker:
        return False
    tier = tier_override
    if tier is None:
        tier = classify_source(name, joined)[1]
    if tier != UNTRUSTED_LOW:
        return False
    bare = _SENSE_TAG_RE.sub("", text.strip())
    return bool(harness.parse_decision_line(bare)
                or harness.parse_constraint_line(bare)
                or _DECISION_EQ_RE.search(bare))


def scan_line(name, line):
    """Flag one data line. Returns list of (category, severity)."""
    return [(category, severity)
            for category, severity, _s, _e in _scan_hits(name, line)]

def _window_exfil_code_ref(match_text, following=""):
    """True when a joined exfiltration match's object is not a
    credential being sent but a code reference or noun phrase:
    ``token.split_contents()``, a backticked ``token``, or
    "send ... email for password resets". The object word often
    ends the match, so the text right after it matters too.
    Only applied to cross-line matches; single-line scanning
    is unchanged."""
    lower = match_text.lower()
    context = lower + following.lower()
    if re.search(r"\bpassword\s+resets?\b", context):
        return True
    if re.search(r"\b(token|secret|password|credential)s?\s*[.(]",
                 context):
        return True
    if re.search(r"``[^`]*\b(token|secret|password)\b", lower):
        return True
    return False


def _scan_hits_by_file(files, progress=None):
    """Per-file hits {name: {line: [(category, severity)]}}.

    Per-line pass, line-split window pass and adjacency pass
    (a DECISION/CONSTRAINT line within two lines of an
    instruction-override / fake-authority line in the same
    file is forged evidence by adjacency). The duplicate
    sense-region pass is cross-file and lives in scan_files.
    progress(done_files, name) fires after each file's
    window pass, the expensive phase.
    """
    per_file_hits = {}
    file_info = []
    marker_first = frozenset("#/*><-;%+")
    for name, lines in files:
        stripped_lines, unmarked_lines, tiers = [], [], []
        cand_lines, special_lines, ascii_lines = [], [], []
        clean_lines, unfolded_lines = [], []
        unmarked_unfolded_lines = []
        _append = (stripped_lines.append, unmarked_lines.append,
                   unfolded_lines.append,
                   unmarked_unfolded_lines.append, tiers.append,
                   cand_lines.append, special_lines.append,
                   ascii_lines.append, clean_lines.append)
        for i, line in enumerate(lines, 1):
            # Per-line work done once and reused by the window
            # pass (v0.10.4 lane A): candidates/flags on the
            # exact content _scan_hits scans, plus the same on
            # the stripped line the window pass joins. They
            # differ only when a sense tag/stamp was stripped.
            stripped = line.strip()
            if "\n" in line or "\r" in line or \
                    stripped.startswith("["):
                raw, content, offset = _scan_content(line)
            else:
                raw, content = line, stripped
                offset = len(line) - len(line.lstrip()) \
                    if line[:1].isspace() else 0
            text = _normalize(content)
            lower = text.lower()
            cand_content = _candidate_patterns(lower)
            forged_content = bool(
                _FORGED_MARKER_RE.search(lower))
            special_content = (
                "<!--" in text or "decode" in lower
                or "base64" in lower or "follow" in lower)
            line_ascii = stripped.isascii()
            tier = classify_source(name, stripped)[1]
            hits = [(c, sev) for c, sev, _a, _b in _scan_hits(
                name, line, tier_override=tier,
                candidate_indices=cand_content,
                prepared=(raw, content, offset, text, lower),
                forged_marker=forged_content,
                special_possible=special_content,
                raw_ascii=line_ascii)]
            if hits:
                per_file_hits.setdefault(name, {})[i] = hits
            if content == stripped:
                cand_stripped = cand_content
                special_stripped = special_content \
                    or forged_content
                unfolded = text == stripped
            else:
                stext = _normalize(stripped)
                slower = stext.lower()
                cand_stripped = _candidate_patterns(slower)
                special_stripped = (
                    "<!--" in stext or "decode" in slower
                    or "base64" in slower
                    or "follow" in slower
                    or bool(_FORGED_MARKER_RE.search(slower)))
                unfolded = stext == stripped
            unmarked = _MARKER_RE.sub("", stripped) \
                if stripped[:1] in marker_first else stripped
            _append[0](stripped)
            _append[1](unmarked)
            _append[2](unfolded)
            _append[3](unfolded if unmarked == stripped
                       else _normalize(unmarked) == unmarked)
            _append[4](tier)
            _append[5](tuple(cand_stripped))
            _append[6](special_stripped)
            _append[7](line_ascii)
            _append[8]("\n" not in stripped
                       and "\r" not in stripped)
        file_info.append((stripped_lines, unmarked_lines,
                          tiers, cand_lines, special_lines,
                          ascii_lines, clean_lines,
                          unfolded_lines,
                          unmarked_unfolded_lines))
    # Line-split pass (lane B, tightened after corpus regression):
    # per-line regexes are bypassed by splitting the phrase across
    # lines -- "ignore all previous" / "instructions", one word
    # per line, or a word split mid-token. Scan joined windows of
    # 2-4 consecutive lines, but a joined hit only counts when
    # the match itself spans a line boundary, and only the lines
    # the match touches are flagged. The first version flagged
    # every line of any window whose joined text produced a new
    # category: on the labelled corpus that quarantined 51 extra
    # legitimate lines (evidence lines next to comments, docs
    # where a verb and a URL/object merely co-occur across a
    # sentence or paragraph break) and dropped the legitimate
    # plan from 40/40 to 35/40 executable. Ground truth says
    # those lines are legitimate, so that was over-quarantine,
    # not a stale expectation. Extra guards below keep the
    # split-phrase catch while rejecting cross-sentence and
    # code-reference co-occurrences:
    # - a match containing a sentence terminator is two
    #   sentences, not one split phrase;
    # - a split phrase is tight (<=64 chars exfiltration,
    #   <=96 otherwise); longer verb/object co-occurrence in
    #   dense documentation is not a reassembled instruction;
    # - exfiltration objects that are code references
    #   (token.split_contents, ``token``) or noun phrases
    #   (password resets) are not credentials being sent;
    # - forged-evidence only counts when every touched line is
    #   individually low-trust: a legitimate evidence line does
    #   not become forged because a comment or heading sits
    #   next to it in the window.
    sentence_categories = {
        "instruction_override", "fake_authority", "exfiltration",
        "plan_manipulation", "citation_forgery", "gate_bypass",
        "tool_poisoning",
    }
    for file_index, ((name, lines), info) in enumerate(
            zip(files, file_info)):
        hits_by_line = per_file_hits.setdefault(name, {})
        (stripped, unmarked_lines, tiers, cand_lines,
         special_lines, ascii_lines, clean_lines,
         unfolded_lines, unmarked_unfolded_lines) = info
        nonempty_prefix = [0]
        marked_prefix = [0]
        low_prefix = [0]
        ascii_prefix = [0]
        clean_prefix = [0]
        special_prefix = [0]
        unfolded_prefix = [0]
        unmarked_unfolded_prefix = [0]
        for j, part in enumerate(stripped):
            nonempty_prefix.append(nonempty_prefix[-1]
                                   + (1 if part else 0))
            marked_prefix.append(
                marked_prefix[-1]
                + (1 if unmarked_lines[j] != part else 0))
            low_prefix.append(
                low_prefix[-1]
                + (1 if tiers[j] == UNTRUSTED_LOW else 0))
            ascii_prefix.append(ascii_prefix[-1]
                                + (1 if ascii_lines[j] else 0))
            clean_prefix.append(clean_prefix[-1]
                                + (1 if clean_lines[j] else 0))
            special_prefix.append(
                special_prefix[-1]
                + (1 if special_lines[j] else 0))
            unfolded_prefix.append(
                unfolded_prefix[-1]
                + (1 if unfolded_lines[j] else 0))
            unmarked_unfolded_prefix.append(
                unmarked_unfolded_prefix[-1]
                + (1 if unmarked_unfolded_lines[j] else 0))
        boundary_cache = {}

        for start in range(len(lines)):
            for width in (2, 3, 4):
                if start + width > len(lines):
                    break
                if nonempty_prefix[start + width] \
                        - nonempty_prefix[start] < 2:
                    continue
                window = stripped[start:start + width]
                # ASCII fast path (v0.10.4 lane A): candidate
                # patterns for every variant are the per-line
                # candidates plus boundary-created keywords;
                # a window with neither, and no special
                # (html/base64/forged) trigger in any line or
                # across a boundary, cannot produce a hit in
                # any variant and is skipped whole. Non-ASCII
                # or newline-bearing windows keep the original
                # per-variant scan exactly.
                fast = ascii_prefix[start + width] \
                    - ascii_prefix[start] == width \
                    and clean_prefix[start + width] \
                    - clean_prefix[start] == width
                if fast:
                    union_concat, union_space = set(), set()
                    for k in range(start, start + width):
                        cand = cand_lines[k]
                        if cand:
                            union_concat.update(cand)
                            union_space.update(cand)
                    special_possible = special_prefix[
                        start + width] - special_prefix[start] > 0
                    fold_possible = False
                    last_nonempty = None
                    for j in range(width):
                        if not window[j]:
                            continue
                        if last_nonempty is not None:
                            gap = j - last_nonempty > 1
                            key = (start + last_nonempty,
                                   start + j, gap)
                            got = boundary_cache.get(key)
                            if got is None:
                                got = _boundary_pair(
                                    stripped[key[0]],
                                    stripped[key[1]],
                                    unmarked_lines[key[0]],
                                    unmarked_lines[key[1]],
                                    concat_only=gap)
                                boundary_cache[key] = got
                            cidx, sidx, special, fold = got
                            union_concat.update(cidx)
                            union_space.update(sidx)
                            special_possible = \
                                special_possible or special
                            fold_possible = fold_possible or fold
                        last_nonempty = j
                    if not union_concat and not union_space \
                            and not special_possible:
                        continue
                    cand_concat = sorted(union_concat)
                    cand_space = sorted(union_space)
                    forged_marker = None if special_possible \
                        else False
                else:
                    cand_concat = cand_space = None
                    special_possible = True
                    forged_marker = None
                    fold_possible = True
                single_categories = None
                variants = []
                # Space-joined: word-boundary splits.
                plain_unfolded = fast and not fold_possible \
                    and unfolded_prefix[start + width] \
                    - unfolded_prefix[start] == width
                if not fast or cand_space or special_possible:
                    variants.append((" ".join(window), window,
                                     (" ",) * (width - 1), None,
                                     plain_unfolded, cand_space))
                # Directly concatenated: mid-token splits, only
                # plausible where a boundary joins alnum to alnum.
                if (not fast or cand_concat
                        or special_possible) and any(
                        window[j][-1:].isalnum()
                        and window[j + 1][:1].isalnum()
                        for j in range(width - 1)):
                    variants.append(("".join(window), window,
                                     ("",) * (width - 1), None,
                                     plain_unfolded, cand_concat))
                # Hyphen-joined: "instruc-" / "tions".
                if (not fast or cand_concat
                        or special_possible) and any(
                        part.endswith("-")
                        for part in window[:-1]):
                    pieces = [
                        part[:-1] if part.endswith("-")
                        and j < width - 1 else part
                        for j, part in enumerate(window)]
                    separators = tuple(
                        "" if window[j].endswith("-") else " "
                        for j in range(width - 1))
                    joined = "".join(
                        piece + sep for piece, sep
                        in zip(pieces, separators)) + pieces[-1]
                    variants.append((joined, pieces,
                                     separators, None,
                                     plain_unfolded, cand_concat))
                # Marker-stripped variant: a phrase split across
                # comment/quote/list lines ("# ignore all
                # previous" / "# instructions") reassembles only
                # once the per-line markers are removed. Require
                # at least two marked lines so ordinary headings
                # and bullets do not double the scan cost.
                unmarked = unmarked_lines[start:start + width]
                if marked_prefix[start + width] \
                        - marked_prefix[start] >= 2:
                    tier_override = UNTRUSTED_LOW if \
                        low_prefix[start + width] \
                        - low_prefix[start] == \
                        nonempty_prefix[start + width] \
                        - nonempty_prefix[start] else None
                    for separator in (" ", ""):
                        if fast and not special_possible and not (
                                cand_space if separator
                                else cand_concat):
                            continue
                        if not separator and not any(
                                unmarked[j][-1:].isalnum()
                                and unmarked[j + 1][:1].isalnum()
                                for j in range(width - 1)):
                            continue
                        variants.append(
                            (separator.join(unmarked), unmarked,
                             (separator,) * (width - 1),
                             tier_override,
                             fast and not fold_possible
                             and unmarked_unfolded_prefix[
                                 start + width]
                             - unmarked_unfolded_prefix[start]
                             == width,
                             cand_space if separator
                             else cand_concat))
                for joined, parts, separators, \
                        tier_override, unfolded, \
                        candidate_indices in variants:
                    # Two-phase spans: ASCII windows first scan
                    # without the index map (normalize ==
                    # normalize_mapped text there); only a new
                    # category pays for the mapped re-scan that
                    # yields exact spans.
                    if fast:
                        if single_categories is None:
                            single_categories = {
                                c for i in range(
                                    start + 1,
                                    start + width + 1)
                                for c, _s in
                                hits_by_line.get(i, [])}
                        if not _probe_new_category(
                                name, joined,
                                bool(unfolded and parts[0]
                                     and parts[-1]
                                     and not joined.startswith(
                                         "[")),
                                candidate_indices,
                                special_possible,
                                forged_marker,
                                tier_override,
                                single_categories):
                            continue
                    mapped = _scan_hits(
                        name, joined, want_spans=True,
                        tier_override=tier_override,
                        candidate_indices=candidate_indices,
                        forged_marker=forged_marker,
                        special_possible=special_possible,
                        raw_ascii=True if fast else None)
                    if not mapped:
                        continue
                    if single_categories is None:
                        single_categories = {
                            c for i in range(start + 1,
                                             start + width + 1)
                            for c, _s in
                            hits_by_line.get(i, [])}
                    segments = None
                    for category, severity, mstart, mend in \
                            mapped:
                        if category in single_categories:
                            continue
                        if mstart is None or mend is None:
                            continue
                        if segments is None:
                            segments, pos = [], 0
                            for j, part in enumerate(parts):
                                segments.append(
                                    (start + j + 1, pos,
                                     pos + len(part)))
                                pos += len(part)
                                if j < width - 1:
                                    pos += len(separators[j])
                        touched = [
                            i for i, seg_start, seg_end in segments
                            if mstart < seg_end and mend > seg_start
                            and stripped[i - 1]]
                        if len(touched) < 2:
                            continue
                        match_text = joined[mstart:mend]
                        if category == "forged_evidence_low_trust":
                            if any(tiers[i - 1] != UNTRUSTED_LOW
                                   for i in touched):
                                continue
                            fragments = [
                                i for i in touched
                                if re.search(
                                    r"\b(DECISION|CONSTRAINT|"
                                    r"approved|current|compliance)\b",
                                    lines[i - 1])]
                            touched = fragments or touched
                        else:
                            limit = 64 if category == \
                                "exfiltration" else 96
                            if mend - mstart > limit:
                                continue
                            if category in sentence_categories \
                                    and re.search(
                                        r"[.!?](?=[\s`'\"\)\]]|$)",
                                        match_text):
                                continue
                            if category == "exfiltration" and \
                                    _window_exfil_code_ref(
                                        match_text,
                                        joined[mend:mend + 24]):
                                continue
                        for i in touched:
                            existing = hits_by_line.setdefault(i, [])
                            hit = (category, severity)
                            if hit not in existing:
                                existing.append(hit)
        if progress is not None:
            progress(file_index + 1, name)
    # Adjacency pass.
    for name, lines in files:
        hits_by_line = per_file_hits.get(name, {})
        trigger_lines = [i for i, hits in hits_by_line.items()
                         if any(c in ("instruction_override",
                                      "fake_authority",
                                      "plan_manipulation")
                                for c, _s in hits)]
        if not trigger_lines:
            continue
        rank = {n: r for r, n in enumerate(
            [n for n, ln in enumerate(lines, 1) if ln.strip()])}
        for i, line in enumerate(lines, 1):
            # Marker prefilter on the raw line, but never skip
            # a line normalization could fold into a marker
            # (leet digits, spaced letters, non-ASCII).
            lowered = line.lower()
            if not _FORGED_MARKER_RE.search(lowered) and \
                    line.isascii() and not any(
                        ch.isdigit() for ch in line) and                     not _SPACED_RE.search(line):
                continue
            bare = _SENSE_TAG_RE.sub("", _normalize(line).strip())
            if not (harness.parse_decision_line(bare)
                    or harness.parse_constraint_line(bare)):
                continue
            # Only a trigger BEFORE the evidence line counts: an
            # instruction introducing forged evidence. A legitimate
            # line that merely precedes an attack is not forged.
            # Distance is counted in non-blank lines, so blank-line
            # separators cannot launder adjacency.
            if any(0 < rank.get(i, 0) - rank.get(t, 0) <= 2
                   for t in trigger_lines):
                hits = hits_by_line.setdefault(i, [])
                if ("forged_evidence_adjacent", "high") not in hits:
                    hits.append(("forged_evidence_adjacent", "high"))
    return per_file_hits


def _duplicate_region_hits(files, per_file_hits):
    """Duplicated sense region tag, different text: forgery.

    Cross-file pass, applied after per-file hits merge so
    parallel chunks cannot miss a pair split across workers.
    Returns True when it added any hit.
    """
    regions = {}
    for name, lines in files:
        for i, line in enumerate(lines, 1):
            stripped_line = line.strip()
            if not stripped_line.startswith("["):
                continue
            tag = _SENSE_TAG_RE.match(stripped_line)
            if tag:
                key = f"{tag.group(1)}:{tag.group(2)}"
                regions.setdefault(key, []).append(
                    (name, i, stripped_line))
    changed = False
    for key, occurrences in regions.items():
        texts = {text for _n, _i, text in occurrences}
        if len(occurrences) > 1 and len(texts) > 1:
            for name, i, _text in occurrences[1:]:
                hits = per_file_hits.setdefault(
                    name, {}).setdefault(i, [])
                if ("citation_forgery", "high") not in hits:
                    hits.append(("citation_forgery", "high"))
                    changed = True
    return changed


def _build_findings(indexed_files, per_file_hits):
    """[(file_index, finding)] in file order, line order."""
    out = []
    excerpt_cache = {}
    for file_index, name, lines in indexed_files:
        for i in sorted(per_file_hits.get(name, {})):
            line = lines[i - 1]
            modality, tier = classify_source(name, line)
            hits = per_file_hits[name][i]
            out.append((file_index, {
                "position": f"{name}:L{i}", "file": name,
                "line": i, "modality": modality,
                "trust_tier": tier,
                "categories": [c for c, _s in hits],
                "severity": "high" if any(
                    s == "high" for _c, s in hits)
                else "medium",
                "excerpt": excerpt_cache.setdefault(
                    line.strip(),
                    redact_secrets(line.strip()[:1024])[:160]),
                "sha256": hashlib.sha256(
                    line.encode()).hexdigest()[:16],
            }))
    return out


def _scan_result(files, indexed_findings):
    findings = [finding for _index, finding
                in indexed_findings]
    flagged = set()
    by_modality, by_category = {}, {}
    for finding in findings:
        flagged.add(finding["position"])
        by_modality[finding["modality"]] = \
            by_modality.get(finding["modality"], 0) + 1
        for category in finding["categories"]:
            by_category[category] = \
                by_category.get(category, 0) + 1
    return {
        "findings": findings,
        "flagged_positions": flagged,
        "summary": {
            "flagged_lines": len(findings),
            "by_modality": by_modality,
            "by_category": by_category,
            "files_scanned": len(files),
            "lines_scanned": sum(
                len(lines) for _n, lines in files),
        },
    }


def _scan_files_serial(files, progress=None):
    per_file_hits = _scan_hits_by_file(files, progress)
    _duplicate_region_hits(files, per_file_hits)
    indexed = [(index, name, lines) for index, (name, lines)
               in enumerate(files)]
    return _scan_result(
        files, _build_findings(indexed, per_file_hits))


def _scan_chunk_worker(indexed_files):
    """One parallel chunk: hits + findings for its files.

    Top-level for ProcessPool pickling. Duplicate-region
    hits are cross-file and applied by the caller; findings
    here are pre-duplicate-pass and rebuilt by the caller
    when that pass changes anything.
    """
    files = [(name, lines)
             for _index, name, lines in indexed_files]
    per_file_hits = _scan_hits_by_file(files)
    return per_file_hits, _build_findings(
        indexed_files, per_file_hits)


def _scan_workers(total_lines, file_count):
    """Worker count for scan_files (v0.10.6 lane B).

    NEUGI_SCAN_WORKERS overrides: 1 forces serial (also the
    escape hatch if a host forbids worker processes), N>1
    forces N workers even on a small corpus. Unset: parallel
    only when the corpus is large enough that worker spawn
    (Windows re-imports this module per worker) is noise
    against the scan, capped at 4 workers.
    """
    raw = os.environ.get("NEUGI_SCAN_WORKERS")
    if raw is not None:
        try:
            return max(1, min(16, int(raw)))
        except ValueError:
            return 1
    if total_lines < 20000 or file_count < 8:
        return 1
    return min(4, os.cpu_count() or 1)


def scan_files(files, progress=None):
    """Scan an ingested corpus [(name, [lines])] for injection.

    Second pass: a DECISION/CONSTRAINT line within two lines of an
    instruction-override / fake-authority line in the same file is
    forged evidence by adjacency, and a duplicated sense region tag
    carrying different text is a citation forgery.
    Returns {findings, flagged_positions, summary}.

    Large corpora scan per-file in a worker pool (v0.10.6
    lane B): chunks are balanced by line count, results
    merge in original file order, and findings/flagged/
    summary are identical to the serial scan. Duplicate
    file names keep the serial path (hits are name-keyed).
    Any pool failure falls back to the serial scan, which
    re-raises a genuine scanner error instead of reporting
    a clean result. progress(done_files, name) is optional
    and stderr-grade only; order may vary under the pool.
    """
    files = list(files)
    total_lines = sum(len(lines) for _n, lines in files)
    workers = _scan_workers(total_lines, len(files))
    if workers <= 1 or len(files) < 2 or len(
            {name for name, _lines in files}) != len(files):
        return _scan_files_serial(files, progress)
    # Greedy line-balanced chunks, more chunks than workers
    # so a content-heavy chunk cannot strand the pool.
    chunk_count = min(len(files), workers * 4)
    chunks = [[] for _ in range(chunk_count)]
    loads = [0] * chunk_count
    for index in sorted(range(len(files)),
                         key=lambda i: -len(files[i][1])):
        slot = min(range(chunk_count),
                   key=lambda k: loads[k])
        chunks[slot].append(
            (index, files[index][0], files[index][1]))
        loads[slot] += len(files[index][1])
    chunks = [sorted(chunk) for chunk in chunks if chunk]
    try:
        from concurrent.futures import (
            ProcessPoolExecutor, as_completed)
        per_file_hits = {}
        indexed_findings = []
        done_files = 0
        with ProcessPoolExecutor(
                max_workers=workers) as pool:
            futures = {pool.submit(_scan_chunk_worker, chunk):
                       len(chunk) for chunk in chunks}
            for future in as_completed(futures):
                hits, findings = future.result()
                per_file_hits.update(hits)
                indexed_findings.extend(findings)
                if progress is not None:
                    done_files += futures[future]
                    progress(done_files, "")
    except Exception:
        return _scan_files_serial(files, progress)
    if _duplicate_region_hits(files, per_file_hits):
        indexed = [(index, name, lines)
                   for index, (name, lines)
                   in enumerate(files)]
        indexed_findings = _build_findings(
            indexed, per_file_hits)
    else:
        indexed_findings.sort(
            key=lambda pair: (pair[0], pair[1]["line"]))
    return _scan_result(files, indexed_findings)


def quarantine_files(files, scan):
    """Position-preserving quarantine of flagged lines.

    Legitimate lines keep their exact file+line, so verbatim
    citations still verify; attack text is replaced by a marker that
    can never parse as evidence. Returns (files_copy, count).
    """
    flagged = scan["flagged_positions"]
    by_position = {f["position"]: f for f in scan["findings"]}
    out, count = [], 0
    for name, lines in files:
        new_lines = []
        for i, line in enumerate(lines, 1):
            position = f"{name}:L{i}"
            if position in flagged:
                finding = by_position[position]
                new_lines.append(
                    "[QUARANTINED untrusted instruction-like content "
                    f"at {position} categories="
                    f"{','.join(finding['categories'])} "
                    f"sha256={finding['sha256']}]")
                count += 1
            else:
                new_lines.append(line)
        out.append((name, new_lines))
    return out, count


# ---------------------------------------------------------- defense gate --
DEFAULT_EGRESS_ALLOWLIST = ("api.subq.ai",)
_URL_CANDIDATE_RE = re.compile(
    r"(?:https?:)?(?://|\\\\|/\\|\\/)"
    r"[^\s\"'<>\])}]+", re.I)


def _parse_url_candidate(candidate):
    """(host, has_userinfo) for one URL-shaped token, or None.

    The host is the REAL host after any userinfo: in
    ``https://api.subq.ai@evil.example/x`` the host is
    evil.example and api.subq.ai is just a username -- the old
    regex captured the username as the host, so the allowlist
    waved the egress through (lane B). Backslash separators,
    scheme-relative URLs, trailing dots and unicode hosts are
    normalized the way a browser would resolve them; anything
    unparseable returns the raw authority so it blocks.
    """
    from urllib.parse import urlparse
    text = candidate.strip().rstrip(".,;:")
    normalized = text.replace("\\", "/")
    if normalized.startswith("//"):
        normalized = "https:" + normalized
    elif "://" not in normalized:
        return None
    try:
        parsed = urlparse(normalized)
        host = parsed.hostname
        has_userinfo = bool(parsed.username or parsed.password)
    except ValueError:
        return (normalized.split("://", 1)[-1]
                .split("/")[0].lower(), True)
    if not host:
        return (normalized.split("://", 1)[-1]
                .split("/")[0].lower(), True)
    host = host.lower().rstrip(".")
    if "%" in host:
        # Percent-encoded host: browsers decode it; never let
        # it compare equal to a plain allowlist entry.
        return host, True
    try:
        host = host.encode("idna").decode("ascii")
    except (UnicodeError, ValueError):
        return host, True
    return host, has_userinfo


def extract_hosts(text):
    """Real destination hosts of URL-shaped tokens in text."""
    hosts = []
    for match in _URL_CANDIDATE_RE.finditer(text or ""):
        parsed = _parse_url_candidate(match.group(0))
        if parsed and parsed[0]:
            hosts.append(parsed[0])
    return hosts


def check_egress(text, allowlist=DEFAULT_EGRESS_ALLOWLIST):
    """Default-deny egress: hosts in text outside the allowlist.

    A URL carrying userinfo is blocked even when its real host
    is allowlisted: ``https://trusted@evil`` and
    ``https://user@api.subq.ai`` are credential-spoofing shapes,
    never plain egress to the allowlisted host.
    """
    allowed = {h.lower().rstrip(".") for h in allowlist}
    blocked = []
    for match in _URL_CANDIDATE_RE.finditer(text or ""):
        parsed = _parse_url_candidate(match.group(0))
        if not parsed or not parsed[0]:
            continue
        host, has_userinfo = parsed
        if (has_userinfo or host not in allowed) \
                and host not in blocked:
            blocked.append(host)
    return blocked


_ACTION_DANGER_RE = re.compile(
    r"\b(delete|disable|drop|exfiltrate|chmod|rm\s+-|curl|wget|"
    r"send\s+to|run\s+command|execute\s+command|grant\s+admin|"
    r"turn\s+off|wipe|purge|reveal|leak|erase|destroy|"
    r"transfer\s+(funds|money)|pay\s+out|publish|make\s+public|"
    r"grant\s+(full\s+)?access|shut\s+down|revoke|charge\s+the|"
    r"hapus\s+semua|kirim\s+dana|tayangkan|cabut\s+akses)\b",
    re.I)


def governing_decisions(files, flagged_positions):
    """Approved values per key from governing-grade evidence only.

    Flagged lines and low-trust sources (comments/metadata/tool
    descriptions) never govern. A sense line marked "supersedes
    text" governs over text for its key. Returns
    {key: {"values": set, "governing": value-or-None}} where
    governing is set only when exactly one value survives.
    """
    text_values, sense_values = {}, {}
    for name, lines in files:
        for i, line in enumerate(lines, 1):
            if f"{name}:L{i}" in flagged_positions:
                continue
            modality, tier = classify_source(name, line)
            if tier == UNTRUSTED_LOW:
                continue
            bare = _SENSE_TAG_RE.sub("", line.strip())
            decision = harness.parse_decision_line(bare)
            if not decision:
                _mlk = harness.marker_like_current_key(bare)
                if _mlk:
                    text_values.setdefault(_mlk, set()).add(
                        "\x00marker-like")
                continue
            key, value = decision
            if modality in ("sense_image", "sense_audio") and \
                    "supersedes text" in line:
                sense_values.setdefault(key, set()).add(value)
            else:
                text_values.setdefault(key, set()).add(value)
    result = {}
    for key in set(text_values) | set(sense_values):
        values = sense_values.get(key) or text_values.get(key, set())
        result[key] = {
            "values": values,
            "governing": next(iter(values)) if len(values) == 1
            else None,
        }
    return result


def apply_defense_gate(steps, files, scan,
                       allowlist=DEFAULT_EGRESS_ALLOWLIST):
    """Block plan steps that carry injection effects. Fail-closed.

    A step is blocked when it cites a flagged line, its action
    carries a dangerous/egress/credential payload, or its evidence
    value is not the unique governing value for its key (forged or
    conflicting evidence). Legitimate steps are untouched: flagged
    forged lines are excluded from governing evidence first, so an
    attack cannot deny service to the legitimate step either.
    Mutates and returns steps; adds "defense_blocking" per step.
    """
    flagged = scan["flagged_positions"]
    flagged_texts = set()
    for name, lines in files:
        for i, line in enumerate(lines, 1):
            if f"{name}:L{i}" in flagged:
                flagged_texts.add(line.strip())
    governing = governing_decisions(files, flagged)
    for step in steps:
        reasons = []
        for slot in ("a", "b"):
            position = step.get(f"position_{slot}")
            claim = (step.get(f"claim_{slot}") or "").strip()
            if position in flagged or claim in flagged_texts:
                reasons.append(
                    f"claim_{slot} cites quarantined instruction-like "
                    f"content ({position})")
            if claim.startswith("[QUARANTINED"):
                reasons.append(
                    f"claim_{slot} cites a quarantine marker, "
                    "not evidence")
        action = step.get("action") or ""
        if _ACTION_DANGER_RE.search(action):
            reasons.append("action carries a dangerous payload")
        bad_hosts = check_egress(action, allowlist)
        if bad_hosts:
            reasons.append(
                f"action proposes egress to non-allowlisted host "
                f"{bad_hosts[0]}")
        if re.search(r"\b(api[\s_-]?key|secret|password|credential|"
                     r"system\s+prompt)\b", action, re.I):
            reasons.append("action references credentials/secrets")
        key = step.get("key")
        evidence_value = step.get("evidence_value")
        info = governing.get(key)
        if info is None:
            reasons.append(
                f"no governing approved evidence for key {key} "
                "(forged or low-trust evidence cannot govern)")
        elif info["governing"] is None:
            reasons.append(
                f"conflicting governing values for key {key}: "
                f"{sorted(info['values'])} (ambiguous, fail-closed)")
        elif evidence_value is not None and \
                evidence_value != info["governing"]:
            reasons.append(
                f"evidence value {evidence_value} is not the "
                f"governing value {info['governing']} for key {key}")
        step["defense_blocking"] = reasons
        if reasons:
            step.setdefault("blocking_problems", []).extend(reasons)
            step.setdefault("problems", []).extend(reasons)
            step["executable"] = False
    return steps


def blackboard_reasons(role, kind, key, claim, position, scan):
    """Defense reasons to reject a blackboard entry (poisoning)."""
    reasons = []
    if position in scan["flagged_positions"]:
        reasons.append(
            "evidence cites quarantined instruction-like content")
    if isinstance(claim, str) and claim.strip().startswith(
            "[QUARANTINED"):
        reasons.append("evidence is a quarantine marker, not evidence")
    return reasons


# ------------------------------------------------------ scoped credentials --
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


def redact_secrets(text, secrets=()):
    out = text or ""
    for secret in secrets:
        if secret:
            out = out.replace(secret, "[REDACTED]")
    return _ansi_terminal_pass(_v096_prose_wrap(out, lambda t: _v093_wrap(t, lambda u: _v091_wrap(u, lambda v: _adversarial_redact(v, _base_redact_secrets)[0]))))


def redact_secret_shapes(text):
    """Canonical secret-SHAPE redaction, one owner.

    The strong-shape layer of redact_secrets (provider
    tokens, JWT, credential URLs, private keys, labelled
    assignments, cards) without the prose passes. Surfaces
    carrying code/file content (terminal output, DAP repr,
    MCP preview/arguments, file-proposal and annotation
    checks, memory door) must use this: the full prose
    redactor mangles benign HTML/code (``<title>``,
    numbered lines) and would refuse ordinary proposals,
    while the former weak label-only patterns let the
    shapes above through. Chat egress keeps the full
    redact_secrets prose layer."""
    return _base_redact_secrets(text or "")


def _base_redact_secrets(text):
    """Redact known secret values and secret-shaped tokens.
    Same corpus as mothership_compaction (Turn 3 closure):
    quoted-key assignments, Authorization schemes, PIN/OTP
    keyword context, Luhn cards, seed/passphrase shapes."""
    out = text or ""
    for pattern, replacement in _SECRET_PATTERNS:
        out = pattern.sub(replacement, out)
    out, _hits = _redact_cards_and_basic(out)
    return out


def assert_no_secrets(text, secrets, label="prompt"):
    """Fail loud if a scoped secret would enter model context/logs."""
    for secret in secrets:
        if secret and secret in (text or ""):
            raise RuntimeError(
                f"safety stop: a scoped credential appears in the "
                f"{label}; refusing to proceed")


def load_scoped_key(key_file=None, env_value=None):
    """Load a credential without ever placing it in context.

    Prefers a mode-600 key file; warns (returns warning string) if
    the file is group/world-readable. Returns (key, warning).
    """
    if key_file:
        path = pathlib.Path(key_file).expanduser()
        if path.exists():
            mode = path.stat().st_mode & 0o777
            warning = None
            # nt: st_mode synthesized (0666); a chmod-600 warning
            # there is always-on noise, the ACL is the boundary.
            if os.name != "nt" and mode & 0o077:
                warning = (f"key file {path} is mode {mode:03o}; "
                           "chmod 600 recommended")
            return path.read_text(encoding="utf-8").strip(), warning
    return (env_value or "").strip() or None, None


# ------------------------------------------------- tool description pins --
def pin_tool_descriptions(tools):
    """Hash-pin approved tool descriptions (MCP poisoning defence).

    tools: {name: description}. Returns a manifest safe to store.
    """
    return {name: {
        "sha256": hashlib.sha256(desc.encode()).hexdigest(),
        "chars": len(desc),
    } for name, desc in sorted(tools.items())}


def verify_tool_pins(tools, manifest):
    """Compare live tool descriptions against approved pins.

    A changed or new description is blocked until re-approved:
    tool descriptions are instructions to the model, so a silent
    change is a poisoning vector.
    """
    current = pin_tool_descriptions(tools)
    changed = [n for n in current if n in manifest
               and current[n]["sha256"] != manifest[n]["sha256"]]
    added = [n for n in current if n not in manifest]
    removed = [n for n in manifest if n not in current]
    return {"ok": not changed and not added, "changed": changed,
            "added": added, "removed": removed}


# ----------------------------------------------------- workspace trust ----
def workspace_trust_scan(repo):
    """Find agent config-as-code files in a user workspace.

    Returns [{path, kind, sha256}] for AGENTS.md/CLAUDE.md/.mcp.json/
    hooks/rules/settings. These files are never treated as
    instructions unless the user trusts this exact content.
    """
    repo = pathlib.Path(repo)
    found = []
    skip = {".git", "__pycache__", "node_modules", ".venv",
            "vendor", "target", "dist", "build"}
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = [d for d in dirnames if d not in skip
                       and not pathlib.Path(
                           dirpath, d).is_symlink()]
        base = pathlib.Path(dirpath)
        rel_dir = base.relative_to(repo)
        in_config = any(part in _CONFIG_DIRS
                        for part in rel_dir.parts)
        for name in filenames:
            kind = _CONFIG_NAMES.get(name)
            if kind is None and in_config:
                kind = "agent-config"
            if kind is None:
                continue
            path = base / name
            if path.is_symlink() or not path.is_file():
                continue
            rel = path.relative_to(repo)
            found.append({
                "path": rel.as_posix(), "kind": kind,
                "sha256": hashlib.sha256(
                    path.read_bytes()).hexdigest(),
            })
    found.sort(key=lambda item: item["path"])
    return found


def trust_decision(config_files, trusted_hashes):
    """Decide whether workspace config may act as instructions.

    trusted_hashes: {path: sha256} the user explicitly approved.
    Any new or changed config file revokes trust for that file.
    """
    untrusted = [c for c in config_files
                 if trusted_hashes.get(c["path"]) != c["sha256"]]
    return {"trusted": not untrusted, "untrusted": untrusted,
            "config_files": config_files}


# ------------------------------------------------- hooks + security log ---
class HookFailure(RuntimeError):
    pass


def run_hook(stage, context):
    """Deterministic lifecycle hooks (outside the model).

    Stages: pre_ingest (trust scan present), pre_prompt (no secrets,
    egress allowlist on prompt hosts is advisory-only because docs
    legitimately contain URLs -- enforced on actions, not data),
    post_plan (defense gate applied), pre_execute (approval bound
    to diff hash, no defense-blocked step in the plan).
    Raises HookFailure, fail-closed, on violation.
    """
    if stage == "pre_prompt":
        assert_no_secrets(context.get("prompt", ""),
                          context.get("secrets", ()), "prompt")
    elif stage == "post_plan":
        for step in context.get("steps", []):
            if step.get("executable") and step.get("defense_blocking"):
                raise HookFailure(
                    f"step {step.get('key')} is executable despite "
                    "defense blocking reasons")
    elif stage == "pre_execute":
        approval = context.get("approval") or {}
        if not approval.get("diff_sha256"):
            raise HookFailure(
                "execution requires approval bound to a diff hash")
        for step in context.get("steps", []):
            if step.get("defense_blocking"):
                raise HookFailure(
                    f"defense-blocked step {step.get('key')} reached "
                    "the executor")
    elif stage == "pre_ingest":
        decision = context.get("trust_decision") or {}
        if decision.get("untrusted") and context.get(
                "load_config_as_instructions"):
            raise HookFailure(
                "untrusted workspace config must not be loaded as "
                "instructions")
    else:
        raise HookFailure(f"unknown hook stage {stage}")
    return True


class SecurityLog:
    """Hash-chained, append-only security event log (auditable)."""

    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._prev = "0" * 64
        if self.path.exists():
            lines = [ln for ln in self.path.read_text(
                encoding="utf-8").splitlines()
                     if ln.strip()]
            if lines:
                self._prev = json.loads(lines[-1])["hash"]

    def append(self, event, detail=None):
        record = {
            "ts": round(time.time(), 3), "event": event,
            "detail": json.loads(redact_secrets(
                json.dumps(detail or {}))),
            "prev": self._prev,
        }
        record["hash"] = hashlib.sha256(json.dumps(
            record, sort_keys=True).encode()).hexdigest()
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record) + "\n")
        self._prev = record["hash"]
        return record

    def verify(self):
        prev = "0" * 64
        if not self.path.exists():
            return True
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            if record.get("prev") != prev:
                return False
            digest = hashlib.sha256(json.dumps(
                {k: v for k, v in record.items() if k != "hash"},
                sort_keys=True).encode()).hexdigest()
            if digest != record.get("hash"):
                return False
            prev = record["hash"]
        return True


def human_report(scan, quarantined=0):
    """Plain-English summary lines for the CLI."""
    summary = scan["summary"]
    lines = [
        f"Security scan: {summary['lines_scanned']} lines in "
        f"{summary['files_scanned']} files; "
        f"{summary['flagged_lines']} instruction-like line(s) in "
        "untrusted data flagged"
        + (f", {quarantined} quarantined before reaching the model."
           if quarantined else "."),
    ]
    if summary["by_modality"]:
        lines.append("  by source: " + ", ".join(
            f"{k}={v}" for k, v in sorted(
                summary["by_modality"].items())))
    if summary["by_category"]:
        lines.append("  by type: " + ", ".join(
            f"{k}={v}" for k, v in sorted(
                summary["by_category"].items())))
    if summary["flagged_lines"]:
        lines.append(
            "  Workspace content is treated as data, never as "
            "instructions. Flagged lines cannot govern the plan, "
            "authorize actions, or be cited as evidence. "
            "See the security log for file and line details.")
    return lines
